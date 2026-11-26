import sys
import os
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from typing import Dict, Any, List

from schemas.agent_state import RetrievedChunk, make_initial_state
from services.claim_verification import (
    select_evidence_spans_for_query,
    verify_and_filter_claims,
    extract_chunk_spans,
    extract_numbers_from_text,
    detect_financial_entities,
)
from graph.workflow import get_workflow, reset_workflow


SAMPLE_FINANCIAL_CHUNK: Dict[str, Any] = {
    "document_id": "doc-acme-2025-uuid",
    "file_name": "Acme_Corp_FY2025_Financial_Report.pdf",
    "page": 1,
    "page_number": 1,
    "chunk_id": "doc-acme-2025-uuid::chunk_0",
    "chunk_index": 0,
    "score": 0.94,
    "scope": "company",
    "content": (
        "Acme Corp Financial Report FY2025.\n"
        "In fiscal year 2024, total revenue was $100 million.\n"
        "In fiscal year 2025, total revenue was $120 million.\n"
        "Net income for fiscal year 2025 reached $25 million.\n"
        "Operating expenses for 2025 were $60 million.\n"
        "At the end of fiscal year 2025, ending cash was $18 million."
    ),
    "chunk_text": (
        "Acme Corp Financial Report FY2025.\n"
        "In fiscal year 2024, total revenue was $100 million.\n"
        "In fiscal year 2025, total revenue was $120 million.\n"
        "Net income for fiscal year 2025 reached $25 million.\n"
        "Operating expenses for 2025 were $60 million.\n"
        "At the end of fiscal year 2025, ending cash was $18 million."
    ),
}


class TestEvidenceSelection:
    def test_select_spans_for_2025_revenue(self):
        spans = select_evidence_spans_for_query("What is the 2025 revenue?", [SAMPLE_FINANCIAL_CHUNK])
        assert len(spans) > 0
        top_span = spans[0].text
        assert "revenue was $120 million" in top_span
        assert "2025" in top_span
        # Ensure unrelated metrics are not top selected span
        assert "operating expenses" not in top_span.lower()
        assert "ending cash" not in top_span.lower()

    def test_select_spans_for_percentage_increase(self):
        spans = select_evidence_spans_for_query(
            "What is the percentage increase in revenue from 2024 to 2025?",
            [SAMPLE_FINANCIAL_CHUNK],
        )
        span_texts = [s.text for s in spans]
        combined = " ".join(span_texts)
        assert "$100 million" in combined
        assert "$120 million" in combined

    def test_select_spans_for_net_income(self):
        spans = select_evidence_spans_for_query("What is the 2025 net income?", [SAMPLE_FINANCIAL_CHUNK])
        assert len(spans) > 0
        top_span = spans[0].text
        assert "net income" in top_span.lower()
        assert "$25 million" in top_span

    def test_select_spans_for_ending_cash(self):
        spans = select_evidence_spans_for_query("What was ending cash for 2025?", [SAMPLE_FINANCIAL_CHUNK])
        assert len(spans) > 0
        top_span = spans[0].text
        assert "ending cash" in top_span.lower()
        assert "$18 million" in top_span

    def test_select_spans_for_comparison(self):
        spans = select_evidence_spans_for_query(
            "Compare the 2025 revenue and net income",
            [SAMPLE_FINANCIAL_CHUNK],
        )
        span_texts = [s.text.lower() for s in spans]
        combined = " ".join(span_texts)
        assert "revenue was $120 million" in combined
        assert "net income" in combined


class TestRegressionFinancialFigures:
    """
    Core regression tests verifying:
    1. 2025 revenue
    2. percentage increase from 2024 to 2025
    3. 2025 net income
    4. ending cash
    5. comparisons of revenue and net income
    And verifying answers contain NO unrelated financial figures and all citations support claims.
    """

    def test_regression_2025_revenue(self):
        query = "What is the 2025 revenue?"
        noisy_raw_answer = (
            "In fiscal year 2025, total revenue was $120 million. "
            "Operating expenses for 2025 were $60 million. "
            "At the end of fiscal year 2025, ending cash was $18 million."
        )

        res = verify_and_filter_claims(
            answer_text=noisy_raw_answer,
            query=query,
            chunks=[SAMPLE_FINANCIAL_CHUNK],
        )

        # 1. Verified answer must contain 2025 revenue
        assert "$120 million" in res.verified_answer
        # 2. Must contain NO unrelated financial figures
        assert "$60 million" not in res.verified_answer
        assert "$18 million" not in res.verified_answer
        assert "$25 million" not in res.verified_answer
        assert "operating expenses" not in res.verified_answer.lower()
        assert "ending cash" not in res.verified_answer.lower()

        # 3. Citation checks
        assert len(res.citations) == 1
        cit = res.citations[0]
        assert cit["document_id"] == "doc-acme-2025-uuid"
        assert cit["file_name"] == "Acme_Corp_FY2025_Financial_Report.pdf"
        assert cit["page_number"] == 1
        assert cit["chunk_id"] == "doc-acme-2025-uuid::chunk_0"
        assert "revenue was $120 million" in cit["source_text"]
        # Raw chunk not returned as source_text
        assert "operating expenses" not in cit["source_text"].lower()

    def test_regression_percentage_increase_from_2024_to_2025(self):
        query = "What is the percentage increase in revenue from 2024 to 2025?"
        calc_expression = "((120 - 100) / 100) * 100"
        calc_result = 20.0
        noisy_raw_answer = (
            "Revenue increased by 20% from $100 million in 2024 to $120 million in 2025. "
            "Net income for fiscal year 2025 reached $25 million."
        )

        res = verify_and_filter_claims(
            answer_text=noisy_raw_answer,
            query=query,
            chunks=[SAMPLE_FINANCIAL_CHUNK],
            calc_expression=calc_expression,
            calc_result=calc_result,
        )

        # 1. Verified answer contains derived percentage and source revenue values
        assert "20%" in res.verified_answer
        assert "$100 million" in res.verified_answer
        assert "$120 million" in res.verified_answer

        # 2. Must contain NO unrelated financial figures
        assert "$25 million" not in res.verified_answer
        assert "net income" not in res.verified_answer.lower()
        assert "$60 million" not in res.verified_answer
        assert "$18 million" not in res.verified_answer

        # 3. For derived numerical answers, retains citations to ALL source values used in calculation
        assert len(res.citations) >= 1
        all_spans = []
        for cit in res.citations:
            assert cit["document_id"] == "doc-acme-2025-uuid"
            assert cit["file_name"] == "Acme_Corp_FY2025_Financial_Report.pdf"
            for span in cit["evidence_spans"]:
                all_spans.append(span["text"])

        combined_evidence = " ".join(all_spans)
        assert "$100 million" in combined_evidence  # 2024 source value
        assert "$120 million" in combined_evidence  # 2025 source value
        assert "net income" not in combined_evidence.lower()

    def test_regression_2025_net_income(self):
        query = "What is the 2025 net income?"
        noisy_raw_answer = (
            "Net income for fiscal year 2025 reached $25 million. "
            "Total revenue in 2025 was $120 million. "
            "Ending cash was $18 million."
        )

        res = verify_and_filter_claims(
            answer_text=noisy_raw_answer,
            query=query,
            chunks=[SAMPLE_FINANCIAL_CHUNK],
        )

        # 1. Verified answer contains 2025 net income
        assert "$25 million" in res.verified_answer
        # 2. Must contain NO unrelated financial figures
        assert "$120 million" not in res.verified_answer
        assert "$18 million" not in res.verified_answer
        assert "$60 million" not in res.verified_answer
        assert "$100 million" not in res.verified_answer

        # 3. Citation supports only the associated claim
        assert len(res.citations) == 1
        cit = res.citations[0]
        assert "net income for fiscal year 2025 reached $25 million" in cit["source_text"].lower()
        assert "$120 million" not in cit["source_text"]

    def test_regression_ending_cash(self):
        query = "What was the ending cash for 2025?"
        noisy_raw_answer = (
            "At the end of fiscal year 2025, ending cash was $18 million. "
            "Operating expenses for 2025 were $60 million. "
            "Total revenue was $120 million."
        )

        res = verify_and_filter_claims(
            answer_text=noisy_raw_answer,
            query=query,
            chunks=[SAMPLE_FINANCIAL_CHUNK],
        )

        # 1. Verified answer contains ending cash
        assert "$18 million" in res.verified_answer
        # 2. Must contain NO unrelated financial figures
        assert "$60 million" not in res.verified_answer
        assert "$120 million" not in res.verified_answer
        assert "$25 million" not in res.verified_answer

        # 3. Citation supports only ending cash
        assert len(res.citations) == 1
        cit = res.citations[0]
        assert "ending cash was $18 million" in cit["source_text"].lower()
        assert "$60 million" not in cit["source_text"]

    def test_regression_comparisons_of_revenue_and_net_income(self):
        query = "Compare the 2025 revenue and net income"
        noisy_raw_answer = (
            "In fiscal year 2025, total revenue was $120 million. "
            "Net income for fiscal year 2025 reached $25 million. "
            "At the end of fiscal year 2025, ending cash was $18 million."
        )

        res = verify_and_filter_claims(
            answer_text=noisy_raw_answer,
            query=query,
            chunks=[SAMPLE_FINANCIAL_CHUNK],
        )

        # 1. Both requested figures are present
        assert "$120 million" in res.verified_answer
        assert "$25 million" in res.verified_answer
        # 2. Unrelated figure (ending cash) is omitted
        assert "$18 million" not in res.verified_answer
        assert "ending cash" not in res.verified_answer.lower()

        # 3. Citations support both revenue and net income claims
        assert len(res.citations) == 1
        cit = res.citations[0]
        spans = [s["text"].lower() for s in cit["evidence_spans"]]
        combined_spans = " ".join(spans)
        assert "$120 million" in combined_spans
        assert "$25 million" in combined_spans
        assert "$18 million" not in combined_spans


class TestClaimIntegrityAndUnsupportedClaims:
    def test_unsupported_claims_are_omitted(self):
        query = "What is the projected 2026 revenue?"
        unsupported_answer = "In 2026, projected revenue is $150 million."

        res = verify_and_filter_claims(
            answer_text=unsupported_answer,
            query=query,
            chunks=[SAMPLE_FINANCIAL_CHUNK],
        )

        # $150 million does not exist in evidence, so claim must be omitted / qualified
        assert "$150 million" not in res.verified_answer
        assert res.citations == []
        assert len(res.omitted_claims) >= 1

    def test_metadata_preservation_on_every_citation(self):
        query = "What is the 2025 revenue?"
        answer = "In fiscal year 2025, total revenue was $120 million."

        res = verify_and_filter_claims(
            answer_text=answer,
            query=query,
            chunks=[SAMPLE_FINANCIAL_CHUNK],
        )

        assert len(res.citations) == 1
        cit = res.citations[0]
        assert cit["document_id"] == "doc-acme-2025-uuid"
        assert cit["file_name"] == "Acme_Corp_FY2025_Financial_Report.pdf"
        assert cit["page_number"] == 1
        assert cit["chunk_id"] == "doc-acme-2025-uuid::chunk_0"
        assert cit["source_index"] == 1


class TestWorkflowEndToEnd:
    @pytest.mark.asyncio
    async def test_workflow_generates_verified_citations(self):
        reset_workflow()
        workflow = get_workflow()

        initial_state = make_initial_state(
            user_id="user-123",
            company_id="company-456",
            user_query="What is the 2025 revenue?",
        )

        # Inject retrieved chunk to simulate retrieval output
        chunk = RetrievedChunk(
            content=SAMPLE_FINANCIAL_CHUNK["content"],
            document_id=SAMPLE_FINANCIAL_CHUNK["document_id"],
            file_name=SAMPLE_FINANCIAL_CHUNK["file_name"],
            page=SAMPLE_FINANCIAL_CHUNK["page"],
            chunk_id=SAMPLE_FINANCIAL_CHUNK["chunk_id"],
            scope=SAMPLE_FINANCIAL_CHUNK["scope"],
            score=SAMPLE_FINANCIAL_CHUNK["score"],
            category="financial",
            user_id="user-123",
        )

        from schemas.agent_state import AgentState
        from agents.citation import citation_node

        state_with_answer: AgentState = {
            **initial_state,
            "retrieved_chunks": [chunk],
            "final_answer": (
                "In fiscal year 2025, total revenue was $120 million. "
                "Operating expenses for 2025 were $60 million."
            ),
        }

        final_state = await citation_node(state_with_answer)

        # Final answer is verified and irrelevant opex is stripped
        final_answer = final_state.get("final_answer")
        assert final_answer is not None
        assert "$120 million" in final_answer
        assert "$60 million" not in final_answer
        assert "operating expenses" not in final_answer.lower()

        # Citations are properly attached and contain exact evidence
        citations = final_state.get("citations") or []
        assert len(citations) == 1
        cit = citations[0]
        assert cit["document_id"] == "doc-acme-2025-uuid"
        assert cit["file_name"] == "Acme_Corp_FY2025_Financial_Report.pdf"
        source_text = cit.get("source_text")
        assert source_text is not None
        assert "revenue was $120 million" in source_text
        claims = final_state.get("claims")
        assert claims is not None
        assert len(claims) >= 1


class TestSummarizationContextAndPrompt:
    def test_is_summary_query_detection(self):
        from services.prompt_builder import is_summary_query

        assert is_summary_query("Summarize the uploaded documents") is True
        assert is_summary_query("summarize the document") is True
        assert is_summary_query("Give me a detailed summary of the policy") is True
        assert is_summary_query("Overview of the employee handbook") is True
        assert is_summary_query("What is this document about?") is True
        assert is_summary_query("Outline of the security guidelines") is True

        # Narrow questions must NOT be detected as general summaries
        assert is_summary_query("What is the 2025 revenue?") is False
        assert is_summary_query("What is the percentage increase in revenue from 2024 to 2025?") is False
        assert is_summary_query("What was ending cash for 2025?") is False
        assert is_summary_query("What is the 2025 net income?") is False

    def test_prompt_builder_summary_uses_full_context(self):
        from services.prompt_builder import get_prompt_builder, SUMMARY_SYSTEM_PROMPT
        from processing.vector_store import SearchResult

        builder = get_prompt_builder()
        chunk = SearchResult(
            vector_id=0,
            score=0.95,
            document_id="doc-security-123",
            chunk_index=0,
            file_name="Information_Security_Policy_NovaTech.pdf",
            page_number=1,
            category="policy",
            chunk_text=(
                "NovaTech Information Security Policy.\n"
                "1. Remote Work: Employees must always connect via company VPN when outside the office.\n"
                "2. Passwords: Passwords must be at least 12 characters and include numbers and symbols.\n"
                "3. Incident Reporting: Any suspected security breach must be reported to IT within one hour.\n"
                "4. Device Encryption: All company-issued laptops must have full-disk encryption enabled.\n"
                "5. Data Classification: Confidential data cannot be copied to unapproved storage devices.\n"
                "6. Access Control: Role-based access control is strictly enforced on all internal repositories."
            ),
        )

        context, prompt = builder.build([chunk], "Summarize the uploaded documents")

        # Full context should be passed, not reduced to 3-5 isolated spans
        assert prompt == SUMMARY_SYSTEM_PROMPT
        assert "Device Encryption" in context
        assert "Data Classification" in context
        assert "Access Control" in context
        assert "Remote Work" in context

    def test_prompt_builder_qa_keeps_evidence_span_isolation(self):
        from services.prompt_builder import get_prompt_builder, RAG_SYSTEM_PROMPT
        from processing.vector_store import SearchResult

        builder = get_prompt_builder()
        chunk = SearchResult(
            vector_id=1,
            score=SAMPLE_FINANCIAL_CHUNK["score"],
            document_id=SAMPLE_FINANCIAL_CHUNK["document_id"],
            chunk_index=SAMPLE_FINANCIAL_CHUNK["chunk_index"],
            file_name=SAMPLE_FINANCIAL_CHUNK["file_name"],
            page_number=SAMPLE_FINANCIAL_CHUNK["page_number"],
            category="financial",
            chunk_text=SAMPLE_FINANCIAL_CHUNK["chunk_text"],
        )

        context, prompt = builder.build([chunk], "What is the 2025 revenue?")

        assert prompt == RAG_SYSTEM_PROMPT
        assert "revenue was $120 million" in context
        # Unrelated figures should not appear in the isolated evidence context
        assert "operating expenses" not in context.lower()
        assert "ending cash" not in context.lower()

    def test_verify_and_filter_claims_preserves_summary_formatting(self):
        answer = (
            "Based on the provided documents, here is the summary:\n\n"
            "- Remote Work: Use the company VPN when working remotely.\n"
            "- Passwords: Passwords must be at least 12 characters with MFA enabled.\n"
            "- Incident Reporting: Report any security incident within one hour."
        )

        res = verify_and_filter_claims(
            answer_text=answer,
            query="Summarize the uploaded documents",
            chunks=[SAMPLE_FINANCIAL_CHUNK],
        )

        # Formatting with bullet points must be preserved
        assert "- Remote Work" in res.verified_answer
        assert "- Passwords" in res.verified_answer
        assert "\n" in res.verified_answer
