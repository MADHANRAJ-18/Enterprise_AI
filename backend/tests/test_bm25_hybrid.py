from __future__ import annotations

import sys
import os
import asyncio
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from processing.bm25_index import BM25Index, tokenize, reset_bm25_index


def _make_chunk(
    doc_id: str,
    idx: int,
    text: str,
    scope: str = "company",
    # pyrefly: ignore[bad-function-definition]
    user_id: str = None,
    file_name: str = "doc.pdf",
    # pyrefly: ignore[bad-function-definition]
    page_number: int = None,
) -> dict:
    return {
        "chunk_index": idx,
        "chunk_text":  text,
        "file_name":   file_name,
        "category":    "General",
        "page_number": page_number,
        "scope":       scope,
        "user_id":     user_id,
    }


class TestTokenizer:
    def test_plain_words(self):
        tokens = tokenize("what is the remote work policy")
        assert "remote" in tokens
        assert "work" in tokens
        assert "policy" in tokens

    def test_hyphenated_identifier_preserved(self):
        tokens = tokenize("API-GW-17 specification")
        lowered = [t.lower() for t in tokens]
        assert "api-gw-17" in lowered

    def test_dotted_version_preserved(self):
        tokens = tokenize("upgrade to version v2.3")
        lowered = [t.lower() for t in tokens]
        assert any("v2.3" in t or "v2" in t for t in lowered)

    def test_iso_identifier_preserved(self):
        tokens = tokenize("ISO-27001 compliance requirements")
        lowered = [t.lower() for t in tokens]
        assert "iso-27001" in lowered

    def test_part_number_preserved(self):
        tokens = tokenize("The product AX-450 comes with a warranty")
        lowered = [t.lower() for t in tokens]
        assert "ax-450" in lowered

    def test_empty_text(self):
        tokens = tokenize("")
        assert tokens == []


class TestBM25IndexCoreCrud:
    def _fresh(self):
        idx = BM25Index.__new__(BM25Index)
        import threading
        idx._lock   = threading.Lock()
        idx._corpus = []
        idx._bm25   = None
        return idx

    def test_add_and_retrieve_by_exact_keyword(self):
        idx = self._fresh()
        idx.add_document("doc1", [_make_chunk("doc1", 0, "The API-GW-17 gateway handles routing")])
        results = idx.search("API-GW-17", top_k=5)
        assert len(results) == 1
        assert results[0][0].chunk_id == "doc1::chunk_0"

    def test_add_multiple_chunks_and_search(self):
        idx = self._fresh()
        chunks = [
            _make_chunk("doc1", 0, "Remote work policy allows employees to work from home"),
            _make_chunk("doc1", 1, "AX-450 device specifications and warranty details"),
            _make_chunk("doc1", 2, "ISO-27001 security compliance requirements"),
        ]
        idx.add_document("doc1", chunks)
        results = idx.search("AX-450", top_k=5)
        chunk_ids = [r[0].chunk_id for r in results]
        assert "doc1::chunk_1" in chunk_ids

    def test_acronym_retrieval(self):
        idx = self._fresh()
        idx.add_document("doc1", [_make_chunk("doc1", 0, "EBITDA growth for Q4 exceeded expectations")])
        results = idx.search("EBITDA", top_k=5)
        assert len(results) == 1

    def test_part_number_retrieval(self):
        idx = self._fresh()
        idx.add_document("doc1", [_make_chunk("doc1", 0, "The AX-450 unit ships within 3 days")])
        results = idx.search("AX-450", top_k=5)
        assert len(results) == 1
        assert results[0][0].document_id == "doc1"

    def test_version_number_retrieval(self):
        idx = self._fresh()
        idx.add_document("doc1", [_make_chunk("doc1", 0, "Release notes for firmware v2.3 patch")])
        results = idx.search("v2.3", top_k=5)
        assert len(results) == 1

    def test_zero_score_chunks_excluded(self):
        idx = self._fresh()
        idx.add_document("doc1", [
            _make_chunk("doc1", 0, "The cat sat on the mat"),
            _make_chunk("doc1", 1, "AX-450 warranty terms"),
        ])
        results = idx.search("AX-450", top_k=5)
        chunk_ids = [r[0].chunk_id for r in results]
        assert "doc1::chunk_1" in chunk_ids


class TestBM25IndexRemoveDocument:
    def _fresh(self):
        idx = BM25Index.__new__(BM25Index)
        import threading
        idx._lock   = threading.Lock()
        idx._corpus = []
        idx._bm25   = None
        return idx

    def test_deleted_document_disappears_from_search(self):
        idx = self._fresh()
        idx.add_document("doc1", [_make_chunk("doc1", 0, "AX-450 warranty information")])
        idx.add_document("doc2", [_make_chunk("doc2", 0, "Remote work policy details")])
        idx.remove_document("doc1")
        results = idx.search("AX-450", top_k=5)
        doc_ids = [r[0].document_id for r in results]
        assert "doc1" not in doc_ids

    def test_remove_nonexistent_returns_zero(self):
        idx = self._fresh()
        removed = idx.remove_document("ghost-doc-id")
        assert removed == 0

    def test_updated_document_replaces_old_chunks(self):
        idx = self._fresh()
        idx.add_document("doc1", [_make_chunk("doc1", 0, "Old API-GW-17 documentation")])
        idx.add_document("doc1", [_make_chunk("doc1", 0, "New AX-450 documentation")])
        all_texts = [c.chunk_text for c in idx._corpus if c.document_id == "doc1"]
        assert all("API-GW-17" not in t for t in all_texts)
        results_new = idx.search("AX-450", top_k=5)
        assert len(results_new) == 1


class TestBM25PermissionFiltering:
    def _fresh(self):
        idx = BM25Index.__new__(BM25Index)
        import threading
        idx._lock   = threading.Lock()
        idx._corpus = []
        idx._bm25   = None
        return idx

    def test_workspace_scope_filters_by_user(self):
        idx = self._fresh()
        idx.add_document("doc_alice", [
            _make_chunk("doc_alice", 0, "Alice private workspace policy", scope="workspace", user_id="alice")
        ])
        idx.add_document("doc_bob", [
            _make_chunk("doc_bob", 0, "Bob private workspace policy", scope="workspace", user_id="bob")
        ])
        results = idx.search("private workspace policy", top_k=10, scope="workspace", user_id="alice")
        doc_ids = [r[0].document_id for r in results]
        assert "doc_alice" in doc_ids
        assert "doc_bob" not in doc_ids

    def test_company_scope_excludes_workspace_chunks(self):
        idx = self._fresh()
        idx.add_document("company_doc", [
            _make_chunk("company_doc", 0, "Company remote work policy", scope="company")
        ])
        idx.add_document("private_doc", [
            _make_chunk("private_doc", 0, "Remote work notes personal", scope="workspace", user_id="alice")
        ])
        results = idx.search("remote work", top_k=10, scope="company")
        doc_ids = [r[0].document_id for r in results]
        assert "company_doc" in doc_ids
        assert "private_doc" not in doc_ids

    def test_workspace_scope_excludes_company_chunks(self):
        idx = self._fresh()
        idx.add_document("company_doc", [
            _make_chunk("company_doc", 0, "Company AX-450 manual", scope="company")
        ])
        idx.add_document("personal_doc", [
            _make_chunk("personal_doc", 0, "Personal AX-450 notes", scope="workspace", user_id="alice")
        ])
        results = idx.search("AX-450", top_k=10, scope="workspace", user_id="alice")
        doc_ids = [r[0].document_id for r in results]
        assert "company_doc" not in doc_ids
        assert "personal_doc" in doc_ids


class TestRRFFusion:
    def test_rrf_combines_scores(self):
        from services.retriever_service import _rrf_fuse
        from processing.vector_store import SearchResult
        from processing.bm25_index import BM25Chunk

        dense = [
            SearchResult(
                vector_id=1, score=0.9, document_id="doc1",
                chunk_index=0, chunk_text="API-GW-17 routing", file_name="a.pdf",
                category="", page_number=1, scope="company", user_id=None
            )
        ]
        sparse_chunk = BM25Chunk(
            chunk_id="doc2::chunk_0", document_id="doc2", chunk_index=0,
            chunk_text="AX-450 warranty", file_name="b.pdf", category="",
            page_number=None, scope="company", user_id=None, tokens=[]
        )
        sparse = [(sparse_chunk, 5.2)]

        fused = _rrf_fuse(dense, sparse, final_k=5)
        assert len(fused) == 2
        chunk_ids = [r.chunk_id for r in fused]
        assert "doc1::chunk_0" in chunk_ids
        assert "doc2::chunk_0" in chunk_ids

    def test_rrf_chunk_in_both_gets_higher_score(self):
        from services.retriever_service import _rrf_fuse
        from processing.vector_store import SearchResult
        from processing.bm25_index import BM25Chunk

        shared_chunk = SearchResult(
            vector_id=1, score=0.85, document_id="doc1",
            chunk_index=0, chunk_text="AX-450 warranty policy", file_name="a.pdf",
            category="", page_number=1, scope="company", user_id=None
        )
        dense_only = SearchResult(
            vector_id=2, score=0.6, document_id="doc2",
            chunk_index=0, chunk_text="General policy info", file_name="b.pdf",
            category="", page_number=1, scope="company", user_id=None
        )
        sparse_shared = BM25Chunk(
            chunk_id="doc1::chunk_0", document_id="doc1", chunk_index=0,
            chunk_text="AX-450 warranty policy", file_name="a.pdf",
            category="", page_number=1, scope="company", user_id=None, tokens=[]
        )

        fused = _rrf_fuse([shared_chunk, dense_only], [(sparse_shared, 8.0)], final_k=5)
        scores = {r.chunk_id: r.score for r in fused}
        assert scores["doc1::chunk_0"] > scores["doc2::chunk_0"]

    def test_rrf_deduplicates_chunks(self):
        from services.retriever_service import _rrf_fuse
        from processing.vector_store import SearchResult
        from processing.bm25_index import BM25Chunk

        chunk_a = SearchResult(
            vector_id=1, score=0.9, document_id="doc1",
            chunk_index=0, chunk_text="text", file_name="a.pdf",
            category="", page_number=None, scope="company", user_id=None
        )
        sparse_a = BM25Chunk(
            chunk_id="doc1::chunk_0", document_id="doc1", chunk_index=0,
            chunk_text="text", file_name="a.pdf", category="",
            page_number=None, scope="company", user_id=None, tokens=[]
        )
        fused = _rrf_fuse([chunk_a], [(sparse_a, 4.0)], final_k=10)
        ids = [r.chunk_id for r in fused]
        assert len(ids) == len(set(ids))

    def test_rrf_final_k_is_respected(self):
        from services.retriever_service import _rrf_fuse
        from processing.vector_store import SearchResult

        dense = [
            SearchResult(
                vector_id=i, score=0.9 - i * 0.01, document_id=f"doc{i}",
                chunk_index=0, chunk_text=f"text {i}", file_name="a.pdf",
                category="", page_number=None, scope="company", user_id=None
            )
            for i in range(20)
        ]
        fused = _rrf_fuse(dense, [], final_k=5)
        assert len(fused) <= 5


class TestBM25Stats:
    def _fresh(self):
        idx = BM25Index.__new__(BM25Index)
        import threading
        idx._lock   = threading.Lock()
        idx._corpus = []
        idx._bm25   = None
        return idx

    def test_stats_reflects_corpus(self):
        idx = self._fresh()
        idx.add_document("d1", [_make_chunk("d1", 0, "hello"), _make_chunk("d1", 1, "world")])
        stats = idx.get_stats()
        assert stats["total_chunks"] == 2
        assert stats["total_documents"] == 1

    def test_stats_after_remove(self):
        idx = self._fresh()
        idx.add_document("d1", [_make_chunk("d1", 0, "hello")])
        idx.add_document("d2", [_make_chunk("d2", 0, "world")])
        idx.remove_document("d1")
        stats = idx.get_stats()
        assert stats["total_documents"] == 1


class TestDocumentIdFiltering:
    def _fresh(self):
        idx = BM25Index.__new__(BM25Index)
        import threading
        idx._lock   = threading.Lock()
        idx._corpus = []
        idx._bm25   = None
        return idx

    def test_document_ids_filter_applied(self):
        idx = self._fresh()
        idx.add_document("doc1", [_make_chunk("doc1", 0, "AX-450 specs and warranty")])
        idx.add_document("doc2", [_make_chunk("doc2", 0, "AX-450 shipping details")])
        results = idx.search("AX-450", top_k=10, document_ids=["doc1"])
        doc_ids = [r[0].document_id for r in results]
        assert all(d == "doc1" for d in doc_ids)


class TestCitationMetadata:
    def _fresh(self):
        idx = BM25Index.__new__(BM25Index)
        import threading
        idx._lock   = threading.Lock()
        idx._corpus = []
        idx._bm25   = None
        return idx

    def test_all_citation_fields_preserved(self):
        idx = self._fresh()
        meta = _make_chunk("doc1", 3, "ISO-27001 audit checklist", scope="company",
                           file_name="compliance.pdf", page_number=7)
        idx.add_document("doc1", [meta])
        results = idx.search("ISO-27001", top_k=5)
        assert len(results) == 1
        chunk = results[0][0]
        assert chunk.chunk_id      == "doc1::chunk_3"
        assert chunk.document_id   == "doc1"
        assert chunk.file_name     == "compliance.pdf"
        assert chunk.page_number   == 7
        assert chunk.scope         == "company"
        assert chunk.chunk_text    == "ISO-27001 audit checklist"
