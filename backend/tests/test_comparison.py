from __future__ import annotations

import os
import sys
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import HTTPException
from schemas.comparison import (
    DocumentComparisonRequest,
    DocumentComparisonResponse,
    ComparisonItem,
    ChangedFactItem,
)
from services.comparison_service import compare_documents, _find_best_evidence_span


@pytest.fixture
def mock_docs():
    doc_a = {
        "id": "doc-a-111",
        "file_name": "Employee_Handbook_2024.pdf",
        "file_type": "PDF",
        "category": "HR",
        "scope": "workspace",
        "user_id": "user-123",
        "company_id": "company-xyz",
    }
    doc_b = {
        "id": "doc-b-222",
        "file_name": "Employee_Handbook_2025.pdf",
        "file_type": "PDF",
        "category": "HR",
        "scope": "workspace",
        "user_id": "user-123",
        "company_id": "company-xyz",
    }
    return doc_a, doc_b


@pytest.fixture
def mock_chunks():
    chunks_a = [
        {
            "id": "chunk-a-1",
            "document_id": "doc-a-111",
            "chunk_index": 0,
            "page_number": 1,
            "chunk_text": "Employees receive 15 days of paid time off per calendar year. Core working hours are 9:00 AM to 5:00 PM.",
        },
        {
            "id": "chunk-a-2",
            "document_id": "doc-a-111",
            "chunk_index": 1,
            "page_number": 2,
            "chunk_text": "Employees must submit expense reimbursement receipts within 60 days of purchase.",
        },
    ]
    chunks_b = [
        {
            "id": "chunk-b-1",
            "document_id": "doc-b-222",
            "chunk_index": 0,
            "page_number": 1,
            "chunk_text": "Employees receive 20 days of paid time off per calendar year. Core working hours are 9:00 AM to 5:00 PM.",
        },
        {
            "id": "chunk-b-2",
            "document_id": "doc-b-222",
            "chunk_index": 1,
            "page_number": 2,
            "chunk_text": "Employees are eligible for a $500 annual home office equipment stipend. Expense reimbursement receipts must be submitted within 30 days.",
        },
    ]
    return chunks_a, chunks_b


class TestDocumentComparisonValidation:
    @pytest.mark.asyncio
    async def test_identical_document_ids_rejected(self):
        with pytest.raises(HTTPException) as exc_info:
            await compare_documents(
                doc_a_id="same-id",
                doc_b_id="same-id",
                user_id="user-123",
            )
        assert exc_info.value.status_code == 400
        assert "Cannot compare a document with itself" in exc_info.value.detail

    @pytest.mark.asyncio
    async def test_unauthorized_private_document_access(self, mock_docs):
        doc_a, doc_b = mock_docs
        with patch("services.comparison_service.get_document") as mock_get_doc:
            mock_get_doc.side_effect = HTTPException(
                status_code=403, detail="Access denied to private workspace document."
            )
            with pytest.raises(HTTPException) as exc_info:
                await compare_documents(
                    doc_a_id="doc-a-111",
                    doc_b_id="doc-b-222",
                    user_id="intruder-999",
                )
            assert exc_info.value.status_code == 403

    @pytest.mark.asyncio
    async def test_cross_company_isolation_denied(self, mock_docs):
        doc_a, doc_b = mock_docs
        doc_a["scope"] = "company"
        doc_a["company_id"] = "company-AAA"
        doc_b["scope"] = "company"
        doc_b["company_id"] = "company-BBB"

        with patch("services.comparison_service.get_document") as mock_get_doc:
            mock_get_doc.side_effect = lambda doc_id, uid: doc_a if doc_id == doc_a["id"] else doc_b
            with patch("services.comparison_service._get_user_company_id", return_value="company-AAA"):
                with pytest.raises(HTTPException) as exc_info:
                    await compare_documents(
                        doc_a_id=doc_a["id"],
                        doc_b_id=doc_b["id"],
                        user_id="user-123",
                    )
                assert exc_info.value.status_code == 403
                assert "another company" in exc_info.value.detail

    @pytest.mark.asyncio
    async def test_missing_document_returns_404(self):
        with patch("services.comparison_service.get_document") as mock_get_doc:
            mock_get_doc.side_effect = HTTPException(status_code=404, detail="Document not found.")
            with pytest.raises(HTTPException) as exc_info:
                await compare_documents(
                    doc_a_id="nonexistent-1",
                    doc_b_id="nonexistent-2",
                    user_id="user-123",
                )
            assert exc_info.value.status_code == 404

    @pytest.mark.asyncio
    async def test_empty_document_text_raises_422(self, mock_docs):
        doc_a, doc_b = mock_docs
        with patch("services.comparison_service.get_document", side_effect=lambda doc_id, uid: doc_a if doc_id == doc_a["id"] else doc_b):
            with patch("services.comparison_service._get_user_company_id", return_value="company-xyz"):
                with patch("services.comparison_service._get_document_chunks_or_extract", return_value=[]):
                    with pytest.raises(HTTPException) as exc_info:
                        await compare_documents(
                            doc_a_id=doc_a["id"],
                            doc_b_id=doc_b["id"],
                            user_id="user-123",
                        )
                    assert exc_info.value.status_code == 422
                    assert "No text could be retrieved" in exc_info.value.detail


class TestEvidenceSpanGrounding:
    def test_exact_evidence_span_found(self, mock_chunks):
        chunks_a, _ = mock_chunks
        evidence = _find_best_evidence_span(
            quote="15 days of paid time off per calendar year",
            chunks=chunks_a,
            document_id="doc-a-111",
            file_name="Employee_Handbook_2024.pdf",
        )
        assert evidence is not None
        assert evidence.document_id == "doc-a-111"
        assert evidence.page_number == 1
        assert "15 days" in evidence.text_preview

    def test_hallucinated_quote_not_verified(self, mock_chunks):
        chunks_a, _ = mock_chunks
        evidence = _find_best_evidence_span(
            quote="Quantum computing algorithms are strictly prohibited",
            chunks=chunks_a,
            document_id="doc-a-111",
            file_name="Employee_Handbook_2024.pdf",
        )
        assert evidence is None


class TestFullComparisonWorkflow:
    @pytest.mark.asyncio
    async def test_successful_comparison_execution(self, mock_docs, mock_chunks):
        doc_a, doc_b = mock_docs
        chunks_a, chunks_b = mock_chunks

        fake_llm_json = """{
            "executive_summary": "Document B updates the 2024 handbook with increased PTO, faster expense deadlines, and a new home office stipend.",
            "similarities": [
                {
                    "title": "Core Working Hours",
                    "description": "Both handbooks require standard core working hours from 9 AM to 5 PM.",
                    "category": "Hours",
                    "quote_a": "Core working hours are 9:00 AM to 5:00 PM.",
                    "quote_b": "Core working hours are 9:00 AM to 5:00 PM."
                }
            ],
            "differences": [
                {
                    "title": "Expense Submission Deadline",
                    "description": "Deadline for reimbursement was shortened from 60 days to 30 days.",
                    "category": "Expenses",
                    "quote_a": "Employees must submit expense reimbursement receipts within 60 days",
                    "quote_b": "Expense reimbursement receipts must be submitted within 30 days"
                }
            ],
            "added_in_b": [
                {
                    "title": "Home Office Equipment Stipend",
                    "description": "New $500 annual allowance for home office setups.",
                    "category": "Benefits",
                    "quote_b": "$500 annual home office equipment stipend"
                }
            ],
            "absent_in_b": [],
            "changed_facts": [
                {
                    "topic": "Paid Time Off",
                    "aspect": "Annual PTO days",
                    "doc_a_value": "15 days",
                    "doc_b_value": "20 days",
                    "change_type": "numeric",
                    "quote_a": "Employees receive 15 days of paid time off",
                    "quote_b": "Employees receive 20 days of paid time off"
                }
            ],
            "unreliable_sections": []
        }"""

        mock_llm_response = MagicMock()
        mock_llm_response.content = fake_llm_json

        mock_llm_svc = MagicMock()
        mock_llm_svc.generate = AsyncMock(return_value=mock_llm_response)

        with patch("services.comparison_service.get_document", side_effect=lambda doc_id, uid: doc_a if doc_id == doc_a["id"] else doc_b):
            with patch("services.comparison_service._get_user_company_id", return_value="company-xyz"):
                with patch("services.comparison_service._get_document_chunks_or_extract", side_effect=lambda doc_id, meta: chunks_a if doc_id == doc_a["id"] else chunks_b):
                    with patch("services.comparison_service.get_llm_service", return_value=mock_llm_svc):
                        result: DocumentComparisonResponse = await compare_documents(
                            doc_a_id="doc-a-111",
                            doc_b_id="doc-b-222",
                            user_id="user-123",
                        )

        assert result.success is True
        assert result.document_a.file_name == "Employee_Handbook_2024.pdf"
        assert result.document_b.file_name == "Employee_Handbook_2025.pdf"
        assert len(result.similarities) == 1
        assert len(result.differences) == 1
        assert len(result.added_in_b) == 1
        assert len(result.changed_facts) == 1

        # Check evidence grounding
        sim = result.similarities[0]
        assert sim.evidence_a is not None
        assert sim.evidence_b is not None
        assert sim.evidence_a.document_id == "doc-a-111"
        assert sim.evidence_b.document_id == "doc-b-222"

        changed = result.changed_facts[0]
        assert changed.change_type == "numeric"
        assert changed.doc_a_value == "15 days"
        assert changed.doc_b_value == "20 days"
        assert changed.evidence_a is not None
        assert changed.evidence_b is not None

    @pytest.mark.asyncio
    async def test_comparison_json_repair_handles_truncated_output(self, mock_docs, mock_chunks):
        from services.comparison_service import _parse_or_repair_comparison_json

        # Incomplete / cut off JSON
        truncated = '{"executive_summary": "Both documents are sales reports...", "similarities": [{"title": "Format", "quote_a": "A", "quote_b": "B"}'
        parsed = _parse_or_repair_comparison_json(truncated)
        assert parsed["executive_summary"].startswith("Both documents are sales reports")

        # Heavily truncated JSON cutting off in string
        raw_cut = '{"executive_summary": "Incomplete summary text cut here'
        parsed_cut = _parse_or_repair_comparison_json(raw_cut)
        assert "Incomplete summary text cut here" in parsed_cut["executive_summary"]

