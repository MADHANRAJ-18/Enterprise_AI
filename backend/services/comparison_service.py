from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException, status

from database.chunk_repository import get_chunks
from database.supabase_client import BUCKET_NAME, get_supabase
from models.document import DocumentScope
from processing.loaders import LoadedDocument, load_document
from schemas.comparison import (
    ChangedFactItem,
    ComparisonEvidence,
    ComparisonItem,
    DocumentComparisonResponse,
    DocumentMetadataSummary,
)
from services.claim_verification import (
    extract_numbers_from_text,
    extract_years_from_text,
    split_into_sentences,
)
from services.document_service import _get_user_company_id, get_document
from services.llm_service import get_llm_service

logger = logging.getLogger(__name__)

_COMPARISON_SYSTEM_PROMPT = """You are an Enterprise Document Comparison Specialist.
Your task is to produce a structured, factual, evidence-grounded comparison between Document A and Document B.

CRITICAL RULES:
1. Rely ONLY on the provided document excerpts. Never invent facts, numbers, dates, or citations.
2. Distinguish:
   - "similarities": concepts, requirements, or policies present in BOTH documents with equivalent meaning.
   - "differences": topics present in both, but where the terms, rules, scope, or conditions differ.
   - "added_in_b": content, obligations, or provisions present in Document B that are NOT found in Document A.
   - "absent_in_b": content, obligations, or provisions present in Document A that were NOT found in Document B.
   - "changed_facts": specific changed facts, figures, monetary amounts, deadlines, dates, obligations, or metrics.
   - "unreliable_sections": sections where alignment is ambiguous, text was truncated, or comparison is uncertain.
3. For added/removed items: describe the absent side as "Not found in [Document Name]", never claim absolute non-existence beyond the text.
4. For every claim, provide an exact verbatim quotation ("quote_a" and/or "quote_b") from the document text to serve as verified evidence.
5. CONCISENESS & COMPLETENESS:
   - Provide up to 5 key similarities.
   - Provide up to 6 key differences.
   - Provide up to 5 key additions in B.
   - Provide up to 5 key omissions in B.
   - Provide up to 6 key changed facts, metrics, or obligations.
   - Keep quotations short and focused (1-2 sentences).
   - Ensure the JSON response is completely closed and valid.
6. You MUST return ONLY a single valid JSON object with no markdown wrapping, no backticks, matching this exact schema:
{
  "executive_summary": "High-level objective summary comparing both documents",
  "similarities": [
    {"title": "...", "description": "...", "category": "...", "quote_a": "verbatim text from A", "quote_b": "verbatim text from B"}
  ],
  "differences": [
    {"title": "...", "description": "...", "category": "...", "quote_a": "verbatim text from A", "quote_b": "verbatim text from B"}
  ],
  "added_in_b": [
    {"title": "...", "description": "...", "category": "...", "quote_b": "verbatim text from B"}
  ],
  "absent_in_b": [
    {"title": "...", "description": "...", "category": "...", "quote_a": "verbatim text from A"}
  ],
  "changed_facts": [
    {
      "topic": "...",
      "aspect": "...",
      "doc_a_value": "...",
      "doc_b_value": "...",
      "change_type": "numeric" | "date" | "obligation" | "condition" | "terminology",
      "quote_a": "verbatim excerpt from A",
      "quote_b": "verbatim excerpt from B"
    }
  ],
  "unreliable_sections": [
    {"title": "...", "description": "..."}
  ]
}
"""


def _download_document_content(storage_path: str) -> bytes:
    supabase = get_supabase()
    response = supabase.storage.from_(BUCKET_NAME).download(storage_path)
    if not response:
        raise RuntimeError(f"Could not download file at '{storage_path}'")
    return response


def _get_document_chunks_or_extract(
    doc_id: str, doc_meta: Dict[str, Any]
) -> List[Dict[str, Any]]:
    # 1. Try fetching existing chunks from database
    chunks = get_chunks(doc_id, limit=600)
    if chunks:
        return chunks

    # 2. If not pre-indexed, extract text dynamically using loaders
    storage_path = str(doc_meta.get("storage_path", ""))
    file_type = str(doc_meta.get("file_type", "PDF"))
    if not storage_path:
        return []

    try:
        file_bytes = _download_document_content(storage_path)
        loaded: LoadedDocument = load_document(file_bytes, file_type)
        if not loaded.full_text.strip():
            return []

        # Create virtual chunks per page
        virtual_chunks = []
        if loaded.pages:
            # pyrefly: ignore[not-iterable]
            for page_num, page_text in loaded.pages:
                if page_text.strip():
                    virtual_chunks.append({
                        "document_id": doc_id,
                        "chunk_index": len(virtual_chunks),
                        "chunk_text": page_text.strip(),
                        "page_number": page_num,
                        "file_name": doc_meta.get("file_name", "document"),
                    })
        else:
            virtual_chunks.append({
                "document_id": doc_id,
                "chunk_index": 0,
                "chunk_text": loaded.full_text.strip(),
                "page_number": 1,
                "file_name": doc_meta.get("file_name", "document"),
            })
        return virtual_chunks
    except Exception as exc:
        logger.warning("Dynamic text extraction failed for doc %s: %s", doc_id, exc)
        return []


def _find_best_evidence_span(
    quote: str,
    chunks: List[Dict[str, Any]],
    document_id: str,
    file_name: str,
) -> Optional[ComparisonEvidence]:
    if not quote or not quote.strip() or not chunks:
        return None

    clean_quote = quote.strip()
    clean_quote_lower = clean_quote.lower()
    quote_words = set(re.findall(r"\b[a-zA-Z0-9]{3,}\b", clean_quote_lower))
    quote_nums = extract_numbers_from_text(clean_quote)

    best_chunk = None
    best_score = 0.0

    for c in chunks:
        text = str(c.get("chunk_text", ""))
        text_lower = text.lower()

        # Exact substring match
        if clean_quote_lower in text_lower:
            return ComparisonEvidence(
                document_id=document_id,
                file_name=file_name,
                page_number=c.get("page_number") or 1,
                chunk_id=str(c.get("id") or f"{document_id}::chunk_{c.get('chunk_index', 0)}"),
                text_preview=clean_quote[:280],
            )

        # Word overlap and numerical matching
        chunk_words = set(re.findall(r"\b[a-zA-Z0-9]{3,}\b", text_lower))
        overlap = len(quote_words.intersection(chunk_words))
        score = float(overlap)

        if quote_nums:
            chunk_nums = extract_numbers_from_text(text)
            if quote_nums.intersection(chunk_nums):
                score += 5.0

        if score > best_score:
            best_score = score
            best_chunk = c

    # Require at least modest confidence to verify
    if best_chunk and best_score >= max(2.0, len(quote_words) * 0.3):
        return ComparisonEvidence(
            document_id=document_id,
            file_name=file_name,
            page_number=best_chunk.get("page_number") or 1,
            chunk_id=str(
                best_chunk.get("id")
                or f"{document_id}::chunk_{best_chunk.get('chunk_index', 0)}"
            ),
            text_preview=clean_quote[:280],
        )

    return None


def _format_context_for_prompt(
    doc_name: str, chunks: List[Dict[str, Any]], max_chars: int = 14000
) -> str:
    parts = []
    current_len = 0
    for c in chunks:
        page_num = c.get("page_number", 1)
        text = str(c.get("chunk_text", "")).strip()
        block = f"[Page {page_num}]: {text}"
        if current_len + len(block) > max_chars:
            parts.append("... [Additional text truncated to respect token limits] ...")
            break
        parts.append(block)
        current_len += len(block)
    return "\n\n".join(parts)


def _parse_or_repair_comparison_json(raw_text: str) -> dict:
    clean = raw_text.strip()
    if "```json" in clean:
        clean = clean.split("```json", 1)[1].split("```", 1)[0].strip()
    elif "```" in clean:
        clean = clean.split("```", 1)[1].split("```", 1)[0].strip()

    # 1. Direct JSON parse
    try:
        data = json.loads(clean)
        if isinstance(data, dict):
            return data
    except Exception:
        pass

    # 2. Try closing truncated JSON backwards from last object or array boundary
    for cut in range(len(clean), 0, -1):
        if clean[cut - 1] in ("}", "]"):
            sub = clean[:cut]
            opens_sq = sub.count("[") - sub.count("]")
            opens_cu = sub.count("{") - sub.count("}")
            candidate = sub + ("]" * max(0, opens_sq)) + ("}" * max(0, opens_cu))
            try:
                data = json.loads(candidate)
                if isinstance(data, dict):
                    logger.info("Successfully repaired truncated comparison JSON at char %d", cut)
                    return data
            except Exception:
                continue

    # 3. Regex extraction fallback
    exec_summary = ""
    exec_match = re.search(r'"executive_summary"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"', clean, re.DOTALL)
    if exec_match:
        try:
            exec_summary = exec_match.group(1).encode("utf-8").decode("unicode_escape", errors="ignore")
        except Exception:
            exec_summary = exec_match.group(1)
    else:
        unclosed = re.search(r'"executive_summary"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)', clean, re.DOTALL)
        if unclosed:
            try:
                exec_summary = unclosed.group(1).encode("utf-8").decode("unicode_escape", errors="ignore")
            except Exception:
                exec_summary = unclosed.group(1)

    return {
        "executive_summary": exec_summary.strip() or "Comparison synthesis completed.",
        "similarities": [],
        "differences": [],
        "added_in_b": [],
        "absent_in_b": [],
        "changed_facts": [],
        "unreliable_sections": [
            {
                "title": "Truncated Model Output",
                "description": "The model response was unusually long and required automatic synthesis recovery.",
            }
        ],
    }


async def compare_documents(
    doc_a_id: str,
    doc_b_id: str,
    user_id: str,
) -> DocumentComparisonResponse:
    start_time = time.perf_counter()

    # 1. Validation: Prevent comparing a document with itself
    if doc_a_id == doc_b_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot compare a document with itself. Please select two distinct documents.",
        )

    # 2. Authentication and Authorization on BOTH documents
    doc_a = await get_document(doc_a_id, user_id)
    doc_b = await get_document(doc_b_id, user_id)

    # Verify company isolation for company scope documents
    user_company = _get_user_company_id(user_id)
    for doc in (doc_a, doc_b):
        if doc.get("scope") == DocumentScope.COMPANY.value:
            doc_company = doc.get("company_id")
            # pyrefly: ignore[unnecessary-type-conversion]
            if doc_company and user_company and str(doc_company) != str(user_company):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Access denied: document belongs to another company.",
                )

    # 3. Retrieve chunks or text for both documents
    chunks_a = _get_document_chunks_or_extract(doc_a_id, doc_a)
    chunks_b = _get_document_chunks_or_extract(doc_b_id, doc_b)

    if not chunks_a:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"No text could be retrieved or extracted from Document A ('{doc_a.get('file_name', 'Doc A')}').",
        )
    if not chunks_b:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"No text could be retrieved or extracted from Document B ('{doc_b.get('file_name', 'Doc B')}').",
        )

    name_a = doc_a.get("file_name", "Document A")
    name_b = doc_b.get("file_name", "Document B")

    # 4. Format context for comparison
    context_a = _format_context_for_prompt(name_a, chunks_a)
    context_b = _format_context_for_prompt(name_b, chunks_b)

    user_prompt = f"""Compare the following two documents thoroughly and objectively:

=== DOCUMENT A: {name_a} ===
{context_a}
=== END DOCUMENT A ===

=== DOCUMENT B: {name_b} ===
{context_b}
=== END DOCUMENT B ===

Produce the comparison analysis as a single JSON object conforming to your instructions.
"""

    # 5. Call LLM (uses Groq or configured LLM through get_llm_service)
    llm = get_llm_service()
    try:
        llm_response = await llm.generate(
            user_prompt=user_prompt,
            system_prompt=_COMPARISON_SYSTEM_PROMPT,
            json_mode=True,
        )
        raw_content = llm_response.content.strip()
    except Exception as exc:
        logger.error("Comparison LLM execution failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The language model encountered an error while analyzing the documents. Please try again.",
        )

    # 6. Parse structured JSON from model with automatic truncation repair
    parsed = _parse_or_repair_comparison_json(raw_content)

    # 7. Grounding and Claim-Level Evidence Verification
    similarities: List[ComparisonItem] = []
    for item in parsed.get("similarities", []):
        quote_a = item.get("quote_a", "")
        quote_b = item.get("quote_b", "")
        ev_a = _find_best_evidence_span(quote_a, chunks_a, doc_a_id, name_a)
        ev_b = _find_best_evidence_span(quote_b, chunks_b, doc_b_id, name_b)
        similarities.append(
            ComparisonItem(
                title=str(item.get("title", "Similarity")),
                description=str(item.get("description", "")),
                category=str(item.get("category", "General")),
                evidence_a=ev_a,
                evidence_b=ev_b,
            )
        )

    differences: List[ComparisonItem] = []
    for item in parsed.get("differences", []):
        quote_a = item.get("quote_a", "")
        quote_b = item.get("quote_b", "")
        ev_a = _find_best_evidence_span(quote_a, chunks_a, doc_a_id, name_a)
        ev_b = _find_best_evidence_span(quote_b, chunks_b, doc_b_id, name_b)
        differences.append(
            ComparisonItem(
                title=str(item.get("title", "Difference")),
                description=str(item.get("description", "")),
                category=str(item.get("category", "General")),
                evidence_a=ev_a,
                evidence_b=ev_b,
            )
        )

    added_in_b: List[ComparisonItem] = []
    for item in parsed.get("added_in_b", []):
        quote_b = item.get("quote_b", "")
        ev_b = _find_best_evidence_span(quote_b, chunks_b, doc_b_id, name_b)
        added_in_b.append(
            ComparisonItem(
                title=str(item.get("title", "New in Document B")),
                description=str(item.get("description", "")),
                category=str(item.get("category", "Additions")),
                evidence_a=None,
                evidence_b=ev_b,
            )
        )

    absent_in_b: List[ComparisonItem] = []
    for item in parsed.get("absent_in_b", []):
        quote_a = item.get("quote_a", "")
        ev_a = _find_best_evidence_span(quote_a, chunks_a, doc_a_id, name_a)
        absent_in_b.append(
            ComparisonItem(
                title=str(item.get("title", "Removed from Document B")),
                description=str(item.get("description", "")),
                category=str(item.get("category", "Omissions")),
                evidence_a=ev_a,
                evidence_b=None,
            )
        )

    changed_facts: List[ChangedFactItem] = []
    for item in parsed.get("changed_facts", []):
        quote_a = item.get("quote_a", "")
        quote_b = item.get("quote_b", "")
        ev_a = _find_best_evidence_span(quote_a, chunks_a, doc_a_id, name_a)
        ev_b = _find_best_evidence_span(quote_b, chunks_b, doc_b_id, name_b)
        changed_facts.append(
            ChangedFactItem(
                topic=str(item.get("topic", "Fact")),
                aspect=str(item.get("aspect", "Value Change")),
                doc_a_value=str(item.get("doc_a_value", "N/A")),
                doc_b_value=str(item.get("doc_b_value", "N/A")),
                change_type=str(item.get("change_type", "condition")),
                evidence_a=ev_a,
                evidence_b=ev_b,
            )
        )

    unreliable_sections: List[ComparisonItem] = []
    for item in parsed.get("unreliable_sections", []):
        unreliable_sections.append(
            ComparisonItem(
                title=str(item.get("title", "Uncertain Section")),
                description=str(item.get("description", "")),
                category="Uncertain",
                evidence_a=None,
                evidence_b=None,
            )
        )

    elapsed_ms = int((time.perf_counter() - start_time) * 1000)

    return DocumentComparisonResponse(
        success=True,
        document_a=DocumentMetadataSummary(
            id=doc_a_id,
            file_name=name_a,
            file_type=doc_a.get("file_type", "PDF"),
            category=doc_a.get("category", "General"),
            scope=doc_a.get("scope", "workspace"),
            total_chunks=len(chunks_a),
        ),
        document_b=DocumentMetadataSummary(
            id=doc_b_id,
            file_name=name_b,
            file_type=doc_b.get("file_type", "PDF"),
            category=doc_b.get("category", "General"),
            scope=doc_b.get("scope", "workspace"),
            total_chunks=len(chunks_b),
        ),
        executive_summary=str(parsed.get("executive_summary", "")).strip(),
        similarities=similarities,
        differences=differences,
        added_in_b=added_in_b,
        absent_in_b=absent_in_b,
        changed_facts=changed_facts,
        unreliable_sections=unreliable_sections,
        processing_time_ms=elapsed_ms,
    )
