from __future__ import annotations

import re
import logging
from typing import List, Dict, Any, Optional, Tuple, Set
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

KNOWN_FINANCIAL_ENTITIES = {
    "revenue": ["revenue", "sales", "turnover", "top-line", "top line"],
    "net_income": ["net income", "net profit", "profit", "earnings", "bottom line"],
    "operating_expenses": ["operating expenses", "operating expense", "opex", "operating expenditure", "operating cost"],
    "ending_cash": ["ending cash", "cash balance", "cash and cash equivalents", "cash on hand", "cash equivalents"],
    "headcount": ["headcount", "employee count", "employees", "staff", "workforce"],
    "gross_margin": ["gross margin", "gross profit"],
}


@dataclass
class EvidenceSpanMatch:
    text: str
    document_id: str
    file_name: str
    page_number: Optional[int]
    chunk_id: str
    chunk_index: int
    score: float = 1.0


@dataclass
class VerifiedClaim:
    claim_text: str
    is_supported: bool
    is_relevant: bool
    evidence_spans: List[EvidenceSpanMatch] = field(default_factory=list)
    qualification: Optional[str] = None
    derived_from_calc: bool = False
    values_used: List[float] = field(default_factory=list)


@dataclass
class ClaimVerificationResult:
    original_answer: str
    verified_answer: str
    claims: List[VerifiedClaim]
    omitted_claims: List[str]
    citations: List[Dict[str, Any]]


def split_into_sentences(text: str) -> List[str]:
    if not text or not text.strip():
        return []
    cleaned = text.strip()
    raw_lines = cleaned.splitlines()
    sentences: List[str] = []

    for line in raw_lines:
        line = line.strip()
        if not line:
            continue
        line_sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'\-])", line)
        for s in line_sentences:
            s_clean = s.strip()
            if s_clean:
                sentences.append(s_clean)
    return sentences


def extract_numbers_from_text(text: str) -> Set[float]:
    numbers: Set[float] = set()
    if not text:
        return numbers

    # 1. Matches like $120 million, 120M, 120 billion
    scaled_patterns = [
        (r"(?:\$|€|£|₹)?\s*([0-9]+(?:\.[0-9]+)?)\s*(?:billion|bn)\b", 1_000_000_000.0),
        (r"(?:\$|€|£|₹)?\s*([0-9]+(?:\.[0-9]+)?)\s*(?:million|m)\b", 1_000_000.0),
        (r"(?:\$|€|£|₹)?\s*([0-9]+(?:\.[0-9]+)?)\s*(?:thousand|k)\b", 1_000.0),
    ]
    for pat, scale in scaled_patterns:
        for m in re.finditer(pat, text, re.IGNORECASE):
            try:
                val = float(m.group(1))
                numbers.add(val)
                numbers.add(val * scale)
            except ValueError:
                pass

    # 2. Comma separated numbers like 120,000,000 or $120,000
    for m in re.finditer(r"(?:\$|€|£|₹)?\s*([0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?)", text):
        clean_num = m.group(1).replace(",", "")
        try:
            val = float(clean_num)
            numbers.add(val)
        except ValueError:
            pass

    # 3. Percentages like 20% or 20.0%
    for m in re.finditer(r"([0-9]+(?:\.[0-9]+)?)\s*%", text):
        try:
            val = float(m.group(1))
            numbers.add(val)
        except ValueError:
            pass

    # 4. Standalone numbers (excluding years 1900-2099 to avoid year collision with financial metrics)
    for m in re.finditer(r"\b([0-9]+(?:\.[0-9]+)?)\b", text):
        try:
            val = float(m.group(1))
            if not (1900 <= val <= 2099 and val.is_integer()):
                numbers.add(val)
        except ValueError:
            pass

    return numbers


def extract_years_from_text(text: str) -> Set[str]:
    years = set(re.findall(r"\b(20[1-3][0-9]|19[8-9][0-9])\b", text))
    return years


def detect_financial_entities(text: str) -> Set[str]:
    text_lower = text.lower()
    found: Set[str] = set()
    for entity, keywords in KNOWN_FINANCIAL_ENTITIES.items():
        for kw in keywords:
            if re.search(r"\b" + re.escape(kw) + r"\b", text_lower):
                found.add(entity)
                break
    return found


def extract_chunk_spans(chunk: Any) -> List[EvidenceSpanMatch]:
    doc_id = str(getattr(chunk, "document_id", "") or (chunk.get("document_id", "") if isinstance(chunk, dict) else ""))
    file_name = str(getattr(chunk, "file_name", "") or (chunk.get("file_name", "") if isinstance(chunk, dict) else "Document"))
    page_num = getattr(chunk, "page_number", None)
    if page_num is None and isinstance(chunk, dict):
        page_num = chunk.get("page") or chunk.get("page_number")
    chunk_id = str(getattr(chunk, "chunk_id", "") or (chunk.get("chunk_id", "") if isinstance(chunk, dict) else f"{doc_id}::chunk_0"))
    chunk_idx = getattr(chunk, "chunk_index", 0)
    if isinstance(chunk, dict):
        chunk_idx = chunk.get("chunk_index", 0)

    content = getattr(chunk, "chunk_text", "") or getattr(chunk, "full_text", "") or ""
    if not content and isinstance(chunk, dict):
        content = chunk.get("content", "") or chunk.get("chunk_text", "")

    sentences = split_into_sentences(content)
    if not sentences and content.strip():
        sentences = [content.strip()]

    matches: List[EvidenceSpanMatch] = []
    for s in sentences:
        if len(s.strip()) >= 5:
            matches.append(
                EvidenceSpanMatch(
                    text=s.strip(),
                    document_id=doc_id,
                    file_name=file_name,
                    page_number=page_num,
                    chunk_id=chunk_id,
                    chunk_index=chunk_idx,
                )
            )
    return matches


def select_evidence_spans_for_query(query: str, chunks: List[Any], max_spans: int = 5) -> List[EvidenceSpanMatch]:
    if not chunks:
        return []

    all_spans: List[EvidenceSpanMatch] = []
    for c in chunks:
        all_spans.extend(extract_chunk_spans(c))

    if not all_spans:
        return []

    query_entities = detect_financial_entities(query)
    query_years = extract_years_from_text(query)
    query_words = set(re.findall(r"\b[a-zA-Z0-9]{3,}\b", query.lower()))

    scored_spans: List[Tuple[float, EvidenceSpanMatch]] = []
    for span in all_spans:
        span_text_lower = span.text.lower()
        span_entities = detect_financial_entities(span.text)
        span_years = extract_years_from_text(span.text)
        span_words = set(re.findall(r"\b[a-zA-Z0-9]{3,}\b", span_text_lower))

        score = 0.0

        # Entity match scoring
        if query_entities:
            matched_entities = query_entities.intersection(span_entities)
            unmatched_entities = span_entities - query_entities
            if matched_entities:
                score += 5.0 * len(matched_entities)
            if unmatched_entities and not matched_entities:
                score -= 4.0 * len(unmatched_entities)
        else:
            word_overlap = query_words.intersection(span_words)
            score += len(word_overlap) * 1.0

        # Year match scoring
        if query_years:
            if query_years.intersection(span_years):
                score += 3.0
            elif span_years and not query_years.intersection(span_years):
                # mentions a different year when query explicitly asked for a specific year
                if not any(k in query.lower() for k in ["increase", "growth", "difference", "compare", "from", "to", "between"]):
                    score -= 2.0

        # Number density bonus
        if any(c.isdigit() for c in span.text):
            score += 0.5

        if score > 0:
            scored_spans.append((score, span))

    scored_spans.sort(key=lambda x: x[0], reverse=True)

    selected: List[EvidenceSpanMatch] = []
    seen_texts: Set[str] = set()
    for _, span in scored_spans:
        if span.text.lower() not in seen_texts:
            seen_texts.add(span.text.lower())
            selected.append(span)
            if len(selected) >= max_spans:
                break

    if not selected:
        return all_spans[:max_spans]

    return selected


def _check_claim_relevance(
    claim_text: str,
    query_entities: Set[str],
    query_years: Set[str],
    is_calc_query: bool,
    is_summary: bool = False,
) -> bool:
    if is_summary:
        return True

    claim_entities = detect_financial_entities(claim_text)
    if not claim_entities:
        return True

    if not query_entities:
        return True

    # Check if the claim introduces financial entities that were not requested in the query
    unsolicited = claim_entities - query_entities
    if unsolicited and not (claim_entities.intersection(query_entities)):
        return False

    return True


def _find_supporting_spans(
    claim_text: str,
    all_spans: List[EvidenceSpanMatch],
    query_entities: Set[str],
) -> List[EvidenceSpanMatch]:
    claim_nums = extract_numbers_from_text(claim_text)
    claim_years = extract_years_from_text(claim_text)
    claim_entities = detect_financial_entities(claim_text)
    claim_words = set(re.findall(r"\b[a-zA-Z]{3,}\b", claim_text.lower()))

    matching_spans: List[EvidenceSpanMatch] = []

    for span in all_spans:
        span_nums = extract_numbers_from_text(span.text)
        span_years = extract_years_from_text(span.text)
        span_entities = detect_financial_entities(span.text)
        span_words = set(re.findall(r"\b[a-zA-Z]{3,}\b", span.text.lower()))

        # If claim contains financial numbers, the supporting span MUST contain the relevant number
        num_overlap = claim_nums.intersection(span_nums) if claim_nums else set()
        if claim_nums and not num_overlap:
            continue

        # If claim mentions a year, supporting span should match year
        if claim_years:
            if not claim_years.intersection(span_years):
                continue

        # Entity overlap
        if claim_entities:
            if not claim_entities.intersection(span_entities):
                continue

        # Lexical word overlap
        word_overlap = claim_words.intersection(span_words)
        if len(word_overlap) >= 2 or bool(num_overlap):
            matching_spans.append(span)

    return matching_spans


def _find_calc_operand_spans(
    calc_expression: str,
    all_spans: List[EvidenceSpanMatch],
    query_entities: Set[str],
) -> Tuple[List[EvidenceSpanMatch], List[float]]:
    expr_numbers = list(dict.fromkeys([float(x) for x in re.findall(r"\b([0-9]+(?:\.[0-9]+)?)\b", calc_expression)]))

    found_spans: List[EvidenceSpanMatch] = []
    matched_operands: List[float] = []
    seen_span_texts: Set[str] = set()

    for op in expr_numbers:
        for span in all_spans:
            span_nums = extract_numbers_from_text(span.text)
            if op in span_nums or any(abs(n - op) < 0.001 for n in span_nums):
                span_entities = detect_financial_entities(span.text)
                if not query_entities or not span_entities or span_entities.intersection(query_entities):
                    if span.text.lower() not in seen_span_texts:
                        seen_span_texts.add(span.text.lower())
                        found_spans.append(span)
                        matched_operands.append(op)
                        break

    return found_spans, matched_operands


def verify_and_filter_claims(
    answer_text: str,
    query: str,
    chunks: List[Any],
    calc_expression: Optional[str] = None,
    calc_result: Optional[Any] = None,
) -> ClaimVerificationResult:
    if not answer_text or not answer_text.strip():
        return ClaimVerificationResult(
            original_answer="",
            verified_answer="",
            claims=[],
            omitted_claims=[],
            citations=[],
        )

    all_spans: List[EvidenceSpanMatch] = []
    for c in chunks:
        all_spans.extend(extract_chunk_spans(c))

    query_entities = detect_financial_entities(query)
    query_years = extract_years_from_text(query)
    is_calc_query = bool(
        calc_result is not None
        or any(k in query.lower() for k in ["percent", "percentage", "increase", "decrease", "growth", "difference", "calculate", "sum", "total", "ratio"])
    )

    try:
        from services.prompt_builder import is_summary_query
        is_summary = is_summary_query(query)
    except Exception:
        is_summary = False

    sentences = split_into_sentences(answer_text)
    verified_claims: List[VerifiedClaim] = []
    omitted_sentences: List[str] = []

    # If this was a derived calculation, find operand source spans upfront
    calc_spans: List[EvidenceSpanMatch] = []
    calc_operands: List[float] = []
    if is_calc_query and calc_expression:
        calc_spans, calc_operands = _find_calc_operand_spans(calc_expression, all_spans, query_entities)

    for sentence in sentences:
        # Check relevance: does this sentence introduce an unrequested financial entity?
        is_relevant = _check_claim_relevance(sentence, query_entities, query_years, is_calc_query, is_summary=is_summary)
        if not is_relevant:
            logger.info("Claim verification: omitting sentence with unrelated financial figures: %r", sentence[:80])
            omitted_sentences.append(sentence)
            continue

        # Check if sentence is a derived calculation statement
        sentence_nums = extract_numbers_from_text(sentence)
        is_calc_claim = False
        supporting_spans: List[EvidenceSpanMatch] = []

        if calc_result is not None:
            calc_val = None
            try:
                calc_val = float(calc_result)
            except (ValueError, TypeError):
                pass

            if calc_val is not None:
                if calc_val in sentence_nums or any(abs(n - calc_val) < 0.01 for n in sentence_nums):
                    is_calc_claim = True
                    # Derived numerical answer must retain citations to all source values used in calculation
                    supporting_spans = list(calc_spans)

        if not is_calc_claim:
            supporting_spans = _find_supporting_spans(sentence, all_spans, query_entities)
        else:
            direct_spans = _find_supporting_spans(sentence, all_spans, query_entities)
            for ds in direct_spans:
                if not any(s.text == ds.text for s in supporting_spans):
                    supporting_spans.append(ds)

        # Check if statement is purely conversational or transitional without facts
        has_facts = bool(sentence_nums or detect_financial_entities(sentence))

        if has_facts and not supporting_spans and not is_summary:
            # An asserted factual/numerical claim that has no supporting evidence span in retrieved chunks
            logger.warning("Claim verification: factual claim has no supporting evidence: %r", sentence[:80])
            omitted_sentences.append(sentence)
            continue

        is_supported = bool(supporting_spans) or (not has_facts)
        verified_claims.append(
            VerifiedClaim(
                claim_text=sentence,
                is_supported=is_supported,
                is_relevant=is_relevant,
                evidence_spans=supporting_spans,
                derived_from_calc=is_calc_claim,
                values_used=calc_operands if is_calc_claim else list(sentence_nums),
            )
        )

    # Reconstruct verified answer
    verified_sentences = [vc.claim_text for vc in verified_claims]
    if not verified_sentences:
        if omitted_sentences:
            verified_answer = "The provided documents do not contain the specific requested figures."
        else:
            verified_answer = answer_text
    elif not omitted_sentences:
        # If no sentences were omitted, preserve the exact original formatting (newlines, bullet points, headers)
        verified_answer = answer_text
    else:
        # Some sentences were omitted - clean them from answer_text while preserving line breaks
        cleaned_text = answer_text
        for o_sent in omitted_sentences:
            cleaned_text = cleaned_text.replace(o_sent, "")
        cleaned_lines = [line.strip() for line in cleaned_text.splitlines() if line.strip()]
        verified_answer = "\n".join(cleaned_lines) if cleaned_lines else " ".join(verified_sentences)

    # Build unique, claim-grounded citations
    citation_map: Dict[str, Dict[str, Any]] = {}
    source_idx = 1

    for vc in verified_claims:
        for span in vc.evidence_spans:
            key = f"{span.document_id}::p{span.page_number}::c{span.chunk_index}"
            if key not in citation_map:
                citation_map[key] = {
                    "source_index": source_idx,
                    "document_id": span.document_id,
                    "file_name": span.file_name,
                    "page": span.page_number,
                    "page_number": span.page_number,
                    "chunk_id": span.chunk_id,
                    "scope": "company",
                    "score": span.score,
                    "full_text": span.text,
                    "text_preview": span.text[:300].strip(),
                    "source_text": span.text,
                    "evidence_spans": [{"text": span.text, "score": span.score}],
                }
                source_idx += 1
            else:
                existing = citation_map[key]
                existing_spans = existing.setdefault("evidence_spans", [])
                if not any(s.get("text") == span.text for s in existing_spans):
                    existing_spans.append({"text": span.text, "score": span.score})
                    existing["source_text"] += f"\n{span.text}"

    citations = list(citation_map.values())

    return ClaimVerificationResult(
        original_answer=answer_text,
        verified_answer=verified_answer,
        claims=verified_claims,
        omitted_claims=omitted_sentences,
        citations=citations,
    )
