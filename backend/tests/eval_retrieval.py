from __future__ import annotations

import sys
import os
import json
import threading
from typing import List, Dict, Optional, Tuple, Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from processing.bm25_index import BM25Index, tokenize


EVAL_QUERIES = [
    {
        "query":        "What is the company remote work policy?",
        "type":         "semantic",
        "relevant_ids": ["company_doc::chunk_0"],
    },
    {
        "query":        "What are the rules for working from home?",
        "type":         "semantic",
        "relevant_ids": ["company_doc::chunk_0"],
    },
    {
        "query":        "API-GW-17",
        "type":         "exact_keyword",
        "relevant_ids": ["tech_doc::chunk_0"],
    },
    {
        "query":        "What is the warranty period for AX-450?",
        "type":         "exact_keyword",
        "relevant_ids": ["product_doc::chunk_0"],
    },
    {
        "query":        "ISO-27001 compliance requirements",
        "type":         "exact_keyword",
        "relevant_ids": ["security_doc::chunk_0"],
    },
    {
        "query":        "AX-450 warranty period for enterprise customers",
        "type":         "mixed",
        "relevant_ids": ["product_doc::chunk_0"],
    },
]

EVAL_CORPUS: List[Dict[str, Any]] = [
    {
        "document_id": "company_doc",
        "chunks": [
            {
                "chunk_index": 0,
                "chunk_text": "The company remote work policy allows employees to work from home up to 3 days per week subject to manager approval.",
                "file_name":  "remote_work_policy.pdf",
                "category":   "HR",
                "page_number": 1,
                "scope":      "company",
                "user_id":    None,
            }
        ],
    },
    {
        "document_id": "tech_doc",
        "chunks": [
            {
                "chunk_index": 0,
                "chunk_text": "The API-GW-17 gateway component is responsible for routing all inbound API requests to downstream microservices.",
                "file_name":  "api_gateway_spec.pdf",
                "category":   "Engineering",
                "page_number": 5,
                "scope":      "company",
                "user_id":    None,
            }
        ],
    },
    {
        "document_id": "product_doc",
        "chunks": [
            {
                "chunk_index": 0,
                "chunk_text": "The AX-450 device comes with a standard 2-year warranty. Enterprise customers receive an extended 5-year warranty.",
                "file_name":  "ax450_datasheet.pdf",
                "category":   "Product",
                "page_number": 2,
                "scope":      "company",
                "user_id":    None,
            }
        ],
    },
    {
        "document_id": "security_doc",
        "chunks": [
            {
                "chunk_index": 0,
                "chunk_text": "ISO-27001 compliance requires annual audits, documented risk assessments, and an information security management system.",
                "file_name":  "iso_compliance.pdf",
                "category":   "Security",
                "page_number": 1,
                "scope":      "company",
                "user_id":    None,
            }
        ],
    },
]


def _build_fresh_bm25() -> BM25Index:
    idx = BM25Index.__new__(BM25Index)
    idx._lock   = threading.Lock()
    idx._corpus = []
    idx._bm25   = None
    for entry in EVAL_CORPUS:
        idx.add_document(entry["document_id"], entry["chunks"])
    return idx


def _recall_at_k(retrieved_ids: List[str], relevant_ids: List[str], k: int) -> float:
    top_k = set(retrieved_ids[:k])
    relevant = set(relevant_ids)
    if not relevant:
        return 0.0
    return len(top_k & relevant) / len(relevant)


def _mrr(retrieved_ids: List[str], relevant_ids: List[str]) -> float:
    relevant = set(relevant_ids)
    for rank, cid in enumerate(retrieved_ids, start=1):
        if cid in relevant:
            return 1.0 / rank
    return 0.0


def eval_bm25_only(queries: List[Dict], k: int = 5) -> Dict[str, Any]:
    idx = _build_fresh_bm25()
    recall_sum = 0.0
    mrr_sum    = 0.0
    details    = []

    for q in queries:
        raw = idx.search(q["query"], top_k=k, scope="company")
        retrieved_ids = [c.chunk_id for c, _ in raw]
        rec = _recall_at_k(retrieved_ids, q["relevant_ids"], k)
        mrr = _mrr(retrieved_ids, q["relevant_ids"])
        recall_sum += rec
        mrr_sum    += mrr
        details.append({
            "query":         q["query"],
            "type":          q["type"],
            "recall_at_k":   rec,
            "mrr":           mrr,
            "retrieved_ids": retrieved_ids,
        })

    n = len(queries)
    return {
        "mode":         "bm25_only",
        "recall_at_k":  round(recall_sum / n, 4) if n else 0.0,
        "mrr":          round(mrr_sum / n, 4) if n else 0.0,
        "details":      details,
    }


def print_report(report: Dict[str, Any]) -> None:
    print(f"\n{'='*60}")
    print(f"Mode: {report['mode'].upper()}")
    print(f"Recall@K:  {report['recall_at_k']:.4f}")
    print(f"MRR:       {report['mrr']:.4f}")
    print(f"{'='*60}")
    for d in report["details"]:
        hit = "[HIT]" if d["recall_at_k"] > 0 else "[---]"
        print(f"  {hit}  [{d['type']:14}] {d['query'][:55]}")
        print(f"         Recall={d['recall_at_k']:.2f}  MRR={d['mrr']:.2f}  Retrieved: {d['retrieved_ids']}")
    print()


if __name__ == "__main__":
    bm25_report = eval_bm25_only(EVAL_QUERIES, k=5)
    print_report(bm25_report)

    summary = {
        "bm25_recall@5": bm25_report["recall_at_k"],
        "bm25_mrr":      bm25_report["mrr"],
        "note": (
            "Dense (BGE) and full Hybrid recall require the FastEmbed model to be loaded. "
            "Run with a live RetrieverService instance to compare all three modes."
        ),
    }
    print("Summary:")
    print(json.dumps(summary, indent=2))
