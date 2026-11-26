from __future__ import annotations

import os
import re
import json
import logging
import threading

from dataclasses import dataclass, field
from typing import List, Dict, Optional, Any, Tuple

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

BM25_INDEX_PATH = os.getenv("BM25_INDEX_PATH", "faiss_index")
BM25_META_FILE  = os.path.join(BM25_INDEX_PATH, "bm25_corpus.json")

_TECH_COMPOUND = re.compile(r"[A-Za-z0-9]+(?:[-._][A-Za-z0-9]+)+")
_PLAIN_WORD    = re.compile(r"[A-Za-z]{2,}")
_NUMBER        = re.compile(r"[0-9]+(?:\.[0-9]+)?")


def tokenize(text: str) -> List[str]:
    tokens: List[str] = []
    for m in _TECH_COMPOUND.finditer(text):
        raw = m.group()
        tokens.append(raw.lower())
        tokens.append(raw)
    remainder = _TECH_COMPOUND.sub(" ", text)
    for m in _PLAIN_WORD.finditer(remainder):
        tokens.append(m.group().lower())
    for m in _NUMBER.finditer(remainder):
        tokens.append(m.group())
    return tokens


@dataclass
class BM25Chunk:
    chunk_id:    str
    document_id: str
    chunk_index: int
    chunk_text:  str
    file_name:   str
    category:    str
    page_number: Optional[int]
    scope:       str
    user_id:     Optional[str]
    tokens:      List[str] = field(default_factory=list)


class BM25Index:
    def __init__(self) -> None:
        self._lock   = threading.Lock()
        self._corpus: List[BM25Chunk] = []
        self._bm25   = None
        self._load_if_exists()

    def add_document(
        self,
        document_id: str,
        chunk_metadata: List[Dict[str, Any]],
    ) -> None:
        with self._lock:
            self._corpus = [c for c in self._corpus if c.document_id != document_id]

            for meta in chunk_metadata:
                chunk_index = meta.get("chunk_index", 0)
                chunk_text  = meta.get("chunk_text", "")
                chunk = BM25Chunk(
                    chunk_id    = f"{document_id}::chunk_{chunk_index}",
                    document_id = document_id,
                    chunk_index = chunk_index,
                    chunk_text  = chunk_text,
                    file_name   = meta.get("file_name", ""),
                    category    = meta.get("category", ""),
                    page_number = meta.get("page_number"),
                    scope       = meta.get("scope", "company"),
                    user_id     = meta.get("user_id"),
                    tokens      = tokenize(chunk_text),
                )
                self._corpus.append(chunk)

            self._bm25 = None

        self._persist()
        logger.info(
            "BM25: indexed %d chunks for doc %s (corpus_size=%d)",
            len(chunk_metadata), document_id, len(self._corpus),
        )

    def remove_document(self, document_id: str) -> int:
        with self._lock:
            before = len(self._corpus)
            self._corpus = [c for c in self._corpus if c.document_id != document_id]
            removed = before - len(self._corpus)
            if removed > 0:
                self._bm25 = None

        if removed > 0:
            self._persist()
        logger.info("BM25: removed %d chunks for doc %s", removed, document_id)
        return removed

    def search(
        self,
        query: str,
        top_k: int = 20,
        scope: Optional[str] = None,
        user_id: Optional[str] = None,
        document_ids: Optional[List[str]] = None,
    ) -> List[Tuple[BM25Chunk, float]]:
        with self._lock:
            corpus_snapshot = list(self._corpus)
            bm25 = self._get_or_build_bm25(corpus_snapshot)

        if not corpus_snapshot or bm25 is None:
            return []

        query_tokens = tokenize(query)
        if not query_tokens:
            return []

        try:
            scores = bm25.get_scores(query_tokens)
        except Exception as exc:
            logger.error("BM25 scoring error: %s", exc)
            return []

        indexed_scores = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)

        results: List[Tuple[BM25Chunk, float]] = []
        for idx, score in indexed_scores:
            if score < 0.0:
                break
            if idx >= len(corpus_snapshot):
                continue
            chunk = corpus_snapshot[idx]

            if document_ids is not None and chunk.document_id not in document_ids:
                continue

            if scope == "company" and chunk.scope != "company":
                continue

            if scope == "workspace":
                if chunk.scope != "workspace":
                    continue
                if user_id and chunk.user_id != user_id:
                    continue

            results.append((chunk, float(score)))
            if len(results) >= top_k:
                break

        return results

    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            doc_ids = {c.document_id for c in self._corpus}
            return {
                "total_chunks":    len(self._corpus),
                "total_documents": len(doc_ids),
                "index_built":     self._bm25 is not None,
                "index_path":      BM25_META_FILE,
            }

    def _get_or_build_bm25(self, corpus: List[BM25Chunk]):
        if self._bm25 is not None:
            return self._bm25
        if not corpus:
            return None
        try:
            # pyrefly: ignore [missing-import]
            from rank_bm25 import BM25Plus
        except ImportError:
            logger.error("rank-bm25 is not installed. Run: pip install rank-bm25")
            return None
        tokenized = [c.tokens if c.tokens else ["__empty__"] for c in corpus]
        self._bm25 = BM25Plus(tokenized)
        logger.info("BM25: model built over %d chunks", len(corpus))
        return self._bm25

    def _persist(self) -> None:
        try:
            os.makedirs(BM25_INDEX_PATH, exist_ok=True)
            with self._lock:
                data = [
                    {
                        "chunk_id":    c.chunk_id,
                        "document_id": c.document_id,
                        "chunk_index": c.chunk_index,
                        "chunk_text":  c.chunk_text,
                        "file_name":   c.file_name,
                        "category":    c.category,
                        "page_number": c.page_number,
                        "scope":       c.scope,
                        "user_id":     c.user_id,
                        "tokens":      c.tokens,
                    }
                    for c in self._corpus
                ]
            with open(BM25_META_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f)
        except Exception as exc:
            logger.error("BM25: failed to persist corpus: %s", exc)

    def _load_if_exists(self) -> None:
        if not os.path.exists(BM25_META_FILE):
            logger.info("BM25: no existing corpus — starting fresh")
            return
        try:
            with open(BM25_META_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._corpus = [
                BM25Chunk(
                    chunk_id    = d["chunk_id"],
                    document_id = d["document_id"],
                    chunk_index = d["chunk_index"],
                    chunk_text  = d["chunk_text"],
                    file_name   = d.get("file_name", ""),
                    category    = d.get("category", ""),
                    page_number = d.get("page_number"),
                    scope       = d.get("scope", "company"),
                    user_id     = d.get("user_id"),
                    tokens      = d.get("tokens") or tokenize(d["chunk_text"]),
                )
                for d in data
            ]
            logger.info(
                "BM25: corpus loaded — %d chunks, %d documents",
                len(self._corpus),
                len({c.document_id for c in self._corpus}),
            )
        except Exception as exc:
            logger.warning("BM25: failed to load corpus (%s) — starting fresh", exc)
            self._corpus = []


_bm25_instance: Optional[BM25Index] = None


def get_bm25_index() -> BM25Index:
    global _bm25_instance
    if _bm25_instance is None:
        _bm25_instance = BM25Index()
    return _bm25_instance


def reset_bm25_index() -> None:
    global _bm25_instance
    _bm25_instance = None
