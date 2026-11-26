from __future__ import annotations

import logging

from typing import List

from graph.state import AgentState, RetrievedChunk, Citation, append_to_path, chunks_to_citations

logger = logging.getLogger(__name__)

async def citation_node(state: AgentState) -> AgentState:
    state = append_to_path(state, "citation")

    chunks: List[RetrievedChunk] = state.get("retrieved_chunks", [])
    if not chunks:
        logger.info("Citation: no chunks — returning empty citations")
        return {**state, "citations": []}

    raw_ans = state.get("final_answer") or state.get("summary") or state.get("comparison_result") or ""
    answer_text: str = str(raw_ans) if not isinstance(raw_ans, str) else raw_ans

    if not answer_text.strip():
        logger.info("Citation: empty answer — returning empty citations")
        return {**state, "citations": [], "claims": []}

    from services.claim_verification import verify_and_filter_claims
    verification = verify_and_filter_claims(
        answer_text=answer_text,
        query=state.get("user_query", ""),
        chunks=chunks,
        calc_expression=state.get("calc_expression"),
        calc_result=state.get("calc_result"),
    )

    verified_answer = verification.verified_answer
    raw_citations = verification.citations

    citations: List[Citation] = [
        Citation(
            source_index=c["source_index"],
            document_id=c["document_id"],
            file_name=c["file_name"],
            page=c.get("page") or c.get("page_number"),
            page_number=c.get("page_number") or c.get("page"),
            chunk_id=c["chunk_id"],
            scope=c.get("scope", "company"),
            score=c.get("score", 0.0),
            full_text=c.get("full_text"),
            text_preview=c.get("text_preview"),
            source_text=c.get("source_text"),
            evidence_spans=c.get("evidence_spans") or [],
        )
        for c in raw_citations
    ]

    claims_payload = [
        {
            "claim": vc.claim_text,
            "is_supported": vc.is_supported,
            "is_relevant": vc.is_relevant,
            "derived_from_calc": vc.derived_from_calc,
            "values_used": vc.values_used,
            "evidence_spans": [
                {
                    "text": s.text,
                    "document_id": s.document_id,
                    "file_name": s.file_name,
                    "page_number": s.page_number,
                    "chunk_id": s.chunk_id,
                }
                for s in vc.evidence_spans
            ],
        }
        for vc in verification.claims
    ]

    logger.info(
        "Citation: verified %d claims (omitted %d) -> %d grounded citations",
        len(verification.claims), len(verification.omitted_claims), len(citations),
    )

    return {
        **state,
        "final_answer": verified_answer,
        "citations": citations,
        "claims": claims_payload,
    }
