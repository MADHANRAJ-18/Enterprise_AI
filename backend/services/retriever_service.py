from __future__ import annotations

import os
import time
import logging
import asyncio

from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any, Tuple

from dotenv import load_dotenv

load_dotenv()

from processing.embedder import get_embedder
from processing.vector_store import get_vector_store, SearchResult

logger = logging.getLogger(__name__)

DEFAULT_TOP_K                = int(os.getenv("RAG_TOP_K", "5"))
DEFAULT_SIMILARITY_THRESHOLD = float(os.getenv("RAG_SIMILARITY_THRESHOLD", "0.3"))
MAX_CHUNKS_PER_DOC           = int(os.getenv("RAG_MAX_CHUNKS_PER_DOC", "3"))

HYBRID_RETRIEVAL_ENABLED = os.getenv("HYBRID_RETRIEVAL_ENABLED", "true").lower() == "true"
DENSE_CANDIDATE_K        = int(os.getenv("DENSE_CANDIDATE_K", "20"))
SPARSE_CANDIDATE_K       = int(os.getenv("SPARSE_CANDIDATE_K", "20"))
RRF_K                    = int(os.getenv("RRF_K", "60"))
RETRIEVAL_DEBUG          = os.getenv("RETRIEVAL_DEBUG", "false").lower() == "true"

CONVERSATIONAL_QUERIES = {
    "hi", "hello", "hey", "heya", "hola", "hi there", "hello there",
    "good morning", "good afternoon", "good evening", "howdy",
    "thanks", "thank you", "bye", "goodbye", "who are you", "what can you do",
    "help", "sup", "yo"
}


@dataclass
class RetrievalResult:
    query:             str
    chunks:            List[SearchResult]
    total_found:       int
    retrieval_time:    float
    used_fallback:     bool  = False
    embedding_model:   str   = ""
    retrieval_scope:   str   = "company"

    @property
    def has_results(self) -> bool:
        return len(self.chunks) > 0

    def log_summary(self) -> None:
        logger.info(
            "Retrieval: query=%r | scope=%s | found=%d | returned=%d | threshold=%.2f | time=%.3fs",
            self.query[:60],
            self.retrieval_scope,
            self.total_found,
            len(self.chunks),
            DEFAULT_SIMILARITY_THRESHOLD,
            self.retrieval_time,
        )


def _rrf_fuse(
    dense_results: List[SearchResult],
    sparse_results: List[Tuple[Any, float]],
    final_k: int,
    rrf_k: int = RRF_K,
) -> List[SearchResult]:
    scores: Dict[str, float] = {}
    meta_map: Dict[str, SearchResult] = {}
    debug_map: Dict[str, Dict[str, Any]] = {}

    for rank, result in enumerate(dense_results, start=1):
        cid = result.chunk_id
        contribution = 1.0 / (rrf_k + rank)
        scores[cid] = scores.get(cid, 0.0) + contribution
        meta_map[cid] = result
        if RETRIEVAL_DEBUG:
            debug_map.setdefault(cid, {"dense_rank": None, "bm25_rank": None})
            debug_map[cid]["dense_rank"] = rank

    for rank, (bm25_chunk, _raw_score) in enumerate(sparse_results, start=1):
        cid = bm25_chunk.chunk_id
        contribution = 1.0 / (rrf_k + rank)
        scores[cid] = scores.get(cid, 0.0) + contribution
        if RETRIEVAL_DEBUG:
            debug_map.setdefault(cid, {"dense_rank": None, "bm25_rank": None})
            debug_map[cid]["bm25_rank"] = rank

        if cid not in meta_map:
            meta_map[cid] = SearchResult(
                vector_id=  -1,
                score=      contribution,
                document_id=bm25_chunk.document_id,
                chunk_index=bm25_chunk.chunk_index,
                chunk_text= bm25_chunk.chunk_text,
                file_name=  bm25_chunk.file_name,
                category=   bm25_chunk.category,
                page_number=bm25_chunk.page_number,
                scope=      bm25_chunk.scope,
                user_id=    bm25_chunk.user_id,
            )

    ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)

    if RETRIEVAL_DEBUG:
        for final_rank, (cid, rrf_score) in enumerate(ranked[:final_k], start=1):
            info = debug_map.get(cid, {})
            logger.debug(
                "RRF chunk=%s | dense_rank=%s | bm25_rank=%s | rrf_score=%.4f | final_rank=%d",
                cid[:40],
                info.get("dense_rank", "—"),
                info.get("bm25_rank", "—"),
                rrf_score,
                final_rank,
            )

    final: List[SearchResult] = []
    for cid, rrf_score in ranked[:final_k]:
        result = meta_map[cid]
        result.score = rrf_score
        final.append(result)

    return final


class RetrieverService:
    def __init__(self) -> None:
        self._embedder     = get_embedder()
        self._vector_store = get_vector_store()

        logger.info(
            "RetrieverService initialised: embedder=%s | index_vectors=%d | hybrid=%s",
            self._embedder._model_name,
            self._vector_store.get_stats()["total_vectors"],
            HYBRID_RETRIEVAL_ENABLED,
        )

    async def retrieve(
        self,
        query: str,
        top_k: int = DEFAULT_TOP_K,
        similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
        document_ids: Optional[List[str]] = None,
        scope: str = "company",
        user_id: Optional[str] = None,
        company_id: Optional[str] = None,
    ) -> RetrievalResult:
        if not query or not query.strip():
            raise ValueError("query cannot be empty.")

        start = time.perf_counter()
        normalized_q = query.strip().lower().strip("!?.,")

        if normalized_q in CONVERSATIONAL_QUERIES or len(normalized_q) <= 2:
            logger.info(
                "Retrieval fast path: skipped search for conversational query %r",
                query[:30],
            )
            return RetrievalResult(
                query=query.strip(),
                chunks=[],
                total_found=0,
                retrieval_time=round(time.perf_counter() - start, 3),
                used_fallback=False,
                embedding_model=self._embedder._model_name,
                retrieval_scope=scope,
            )

        if HYBRID_RETRIEVAL_ENABLED:
            return await self._retrieve_hybrid(
                query=query,
                top_k=top_k,
                similarity_threshold=similarity_threshold,
                document_ids=document_ids,
                scope=scope,
                user_id=user_id,
                start=start,
            )

        return await self._retrieve_dense_only(
            query=query,
            top_k=top_k,
            similarity_threshold=similarity_threshold,
            document_ids=document_ids,
            scope=scope,
            user_id=user_id,
            start=start,
        )

    async def _retrieve_hybrid(
        self,
        query: str,
        top_k: int,
        similarity_threshold: float,
        document_ids: Optional[List[str]],
        scope: str,
        user_id: Optional[str],
        start: float,
    ) -> RetrievalResult:
        dense_task  = asyncio.ensure_future(
            self._dense_search(query, DENSE_CANDIDATE_K, similarity_threshold, document_ids, scope, user_id)
        )
        sparse_task = asyncio.ensure_future(
            self._sparse_search(query, SPARSE_CANDIDATE_K, scope, user_id, document_ids)
        )

        dense_results,  dense_ok  = await dense_task
        sparse_results, sparse_ok = await sparse_task

        if not dense_ok:
            logger.warning("Hybrid: dense search failed — falling back to BM25-only")
        if not sparse_ok:
            logger.warning("Hybrid: BM25 search failed — falling back to dense-only")

        if not dense_ok and not sparse_ok:
            raise RuntimeError("Both dense and BM25 retrieval failed.")

        if dense_ok and sparse_ok:
            fused = _rrf_fuse(dense_results, sparse_results, final_k=top_k * 4)
        elif dense_ok:
            fused = dense_results[: top_k * 4]
        else:
            fused = [
                SearchResult(
                    vector_id=  -1,
                    score=      score,
                    document_id=c.document_id,
                    chunk_index=c.chunk_index,
                    chunk_text= c.chunk_text,
                    file_name=  c.file_name,
                    category=   c.category,
                    page_number=c.page_number,
                    scope=      c.scope,
                    user_id=    c.user_id,
                )
                for c, score in sparse_results[: top_k * 4]
            ]

        if MAX_CHUNKS_PER_DOC > 0 and not document_ids:
            fused = self._cap_per_document(fused, MAX_CHUNKS_PER_DOC)

        final_chunks = fused[:top_k]

        retrieval_time = round(time.perf_counter() - start, 3)
        result = RetrievalResult(
            query=query.strip(),
            chunks=final_chunks,
            total_found=len(fused),
            retrieval_time=retrieval_time,
            used_fallback=len(final_chunks) == 0,
            embedding_model=self._embedder._model_name,
            retrieval_scope=scope,
        )
        result.log_summary()
        return result

    async def _retrieve_dense_only(
        self,
        query: str,
        top_k: int,
        similarity_threshold: float,
        document_ids: Optional[List[str]],
        scope: str,
        user_id: Optional[str],
        start: float,
    ) -> RetrievalResult:
        try:
            query_embedding = await asyncio.get_event_loop().run_in_executor(
                None, lambda: self._embedder.embed_query(query.strip())
            )
        except Exception as exc:
            logger.error("Query embedding failed: %s", exc)
            raise RuntimeError(f"Failed to embed query: {exc}") from exc

        fetch_k = min(top_k * 4, 50)

        try:
            raw_results = await self._run_vector_search(
                query_embedding, fetch_k, document_ids, scope, user_id
            )
        except Exception as exc:
            logger.error("FAISS search failed: %s", exc)
            raise RuntimeError(f"Vector search failed: {exc}") from exc

        filtered = [r for r in raw_results if r.score >= similarity_threshold]
        total_found = len(filtered)

        if MAX_CHUNKS_PER_DOC > 0 and not document_ids:
            filtered = self._cap_per_document(filtered, MAX_CHUNKS_PER_DOC)

        final_chunks = filtered[:top_k]
        retrieval_time = round(time.perf_counter() - start, 3)

        result = RetrievalResult(
            query=query.strip(),
            chunks=final_chunks,
            total_found=total_found,
            retrieval_time=retrieval_time,
            used_fallback=len(final_chunks) == 0,
            embedding_model=self._embedder._model_name,
            retrieval_scope=scope,
        )
        result.log_summary()
        return result

    async def _dense_search(
        self,
        query: str,
        fetch_k: int,
        similarity_threshold: float,
        document_ids: Optional[List[str]],
        scope: str,
        user_id: Optional[str],
    ) -> Tuple[List[SearchResult], bool]:
        try:
            query_embedding = await asyncio.get_event_loop().run_in_executor(
                None, lambda: self._embedder.embed_query(query.strip())
            )
            raw = await self._run_vector_search(query_embedding, fetch_k, document_ids, scope, user_id)
            filtered = [r for r in raw if r.score >= similarity_threshold]
            return filtered, True
        except Exception as exc:
            logger.error("Dense search error: %s", exc)
            return [], False

    async def _sparse_search(
        self,
        query: str,
        fetch_k: int,
        scope: str,
        user_id: Optional[str],
        document_ids: Optional[List[str]],
    ) -> Tuple[List[Tuple[Any, float]], bool]:
        try:
            from processing.bm25_index import get_bm25_index
            bm25 = get_bm25_index()
            results = await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: bm25.search(
                    query=query,
                    top_k=fetch_k,
                    scope=scope,
                    user_id=user_id,
                    document_ids=document_ids,
                ),
            )
            return results, True
        except Exception as exc:
            logger.error("BM25 search error: %s", exc)
            return [], False

    async def _run_vector_search(
        self,
        query_embedding,
        fetch_k: int,
        document_ids: Optional[List[str]],
        scope: str,
        user_id: Optional[str],
    ) -> List[SearchResult]:
        if document_ids:
            raw_results: List[SearchResult] = []
            for doc_id in document_ids:
                doc_results = await asyncio.get_event_loop().run_in_executor(
                    None,
                    lambda d=doc_id: self._vector_store.search(
                        query_embedding, k=fetch_k, filter_doc_id=d
                    ),
                )
                raw_results.extend(doc_results)
            raw_results.sort(key=lambda r: r.score, reverse=True)
            return raw_results[:fetch_k]

        detected_ids = self._vector_store.find_document_ids_by_filename(
            query_embedding if isinstance(query_embedding, str) else ""
        )
        if not document_ids:
            detected_ids = []

        return await asyncio.get_event_loop().run_in_executor(
            None,
            lambda: self._vector_store.search_scoped(
                query_embedding,
                scope=scope,
                user_id=user_id,
                k=fetch_k,
            ),
        )

    async def health_check(self) -> dict:
        results: dict = {}

        try:
            start = time.perf_counter()
            await asyncio.get_event_loop().run_in_executor(
                None, lambda: self._embedder.embed_query("health check")
            )
            results["embedder"] = {
                "status":     "healthy",
                "model":      self._embedder._model_name,
                "latency_ms": int((time.perf_counter() - start) * 1000),
            }
        except Exception as exc:
            results["embedder"] = {"status": "unhealthy", "error": str(exc)}

        try:
            stats = self._vector_store.get_stats()
            results["vector_store"] = {
                "status":    "healthy",
                "vectors":   stats["total_vectors"],
                "documents": stats["total_documents"],
            }
        except Exception as exc:
            results["vector_store"] = {"status": "unhealthy", "error": str(exc)}

        try:
            from processing.bm25_index import get_bm25_index
            bm25_stats = get_bm25_index().get_stats()
            results["bm25_index"] = {
                "status":    "healthy",
                "chunks":    bm25_stats["total_chunks"],
                "documents": bm25_stats["total_documents"],
                "hybrid_enabled": HYBRID_RETRIEVAL_ENABLED,
            }
        except Exception as exc:
            results["bm25_index"] = {"status": "unhealthy", "error": str(exc)}

        return results

    @staticmethod
    def _cap_per_document(
        chunks: List[SearchResult],
        max_per_doc: int,
    ) -> List[SearchResult]:
        doc_counts: dict[str, int] = {}
        out: List[SearchResult] = []
        for chunk in chunks:
            count = doc_counts.get(chunk.document_id, 0)
            if count < max_per_doc:
                out.append(chunk)
                doc_counts[chunk.document_id] = count + 1
        return out


_retriever_instance: Optional[RetrieverService] = None


def get_retriever_service() -> RetrieverService:
    global _retriever_instance
    if _retriever_instance is None:
        _retriever_instance = RetrieverService()
    return _retriever_instance


def reset_retriever_service() -> None:
    global _retriever_instance
    _retriever_instance = None


