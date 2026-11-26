from __future__ import annotations

import os

import logging

from typing import List, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from processing.vector_store import SearchResult

logger = logging.getLogger(__name__)

CHUNK_MAX_CHARS = int(os.getenv("RAG_CHUNK_MAX_CHARS", "1500"))

MAX_CONTEXT_CHARS = int(os.getenv("RAG_MAX_CONTEXT_CHARS", "12000"))

RAG_SYSTEM_PROMPT = (
    "You are an Enterprise AI Knowledge Assistant. "
    "Your job is to answer employee questions accurately using the provided document excerpts. "
    "Rules:\n"
    "1. Answer ONLY based on the provided context. Do not use outside knowledge.\n"
    "2. If the context does not contain the answer, say clearly: "
    "'I could not find a relevant answer in the uploaded documents.'\n"
    "3. Be concise, professional, and well-structured. Use bullet points when listing items.\n"
    "4. Add inline citations like [Source 1], [Source 2] immediately after statements or facts drawn from specific documents. Only cite sources that you actually used in your answer.\n"
    "5. Never make up information or hallucinate facts.\n"
    "6. Answer ONLY the specific question asked. Do not include unrelated financial figures or unsolicited background metrics."
)

SUMMARY_SYSTEM_PROMPT = (
    "You are an Enterprise AI Knowledge Assistant. "
    "Your job is to provide a comprehensive, well-structured, and detailed summary of the provided document excerpts. "
    "Rules:\n"
    "1. Provide a thorough and detailed summary that covers all major sections, policies, requirements, and findings present in the context.\n"
    "2. Structure your response clearly with a brief introduction, descriptive section headers (using markdown bold or headings), and detailed bullet points explaining each key point.\n"
    "3. Add inline citations like [Source 1], [Source 2] immediately after key statements, requirements, or facts drawn from specific documents.\n"
    "4. Answer ONLY based on the provided document context — do not use outside knowledge or fabricate facts.\n"
    "5. Provide a rich, detailed, and informative overview rather than a brief or superficial outline so the employee gets a complete understanding of the document(s)."
)

FALLBACK_SYSTEM_PROMPT = (
    "You are an Enterprise AI Knowledge Assistant. "
    "No relevant documents were found for the user's question. "
    "Politely inform the user that no matching information was found in the uploaded documents, "
    "and suggest they upload relevant documents or rephrase their question. "
    "Do not answer from general knowledge — only reference the knowledge base."
)

DEFAULT_ASSISTANT_PROMPT = (
    "You are an Enterprise AI Knowledge Assistant. "
    "You help employees find accurate information from company documents, "
    "policies, and knowledge bases. "
    "Be concise, professional, friendly, and helpful."
)

def is_summary_query(query: Optional[str]) -> bool:
    if not query:
        return False
    q = query.strip().lower()
    summary_indicators = [
        "summarize", "summarise", "summary", "summaries",
        "overview", "outline", "synopsis", "abstract",
        "key takeaways", "key points", "main points",
        "tldr", "tl;dr", "brief summary", "detailed summary",
        "what is this document about", "what are these documents about",
        "what does this document cover", "what do these documents cover",
        "brief me on", "give me a breakdown", "walk me through",
        "explain the document", "explain the uploaded",
    ]
    if not any(term in q for term in summary_indicators):
        return False

    # Narrow financial figure questions should use span-level evidence selection
    # e.g., "Summarize 2025 revenue" is asking specifically for 2025 revenue
    try:
        from services.claim_verification import detect_financial_entities
        entities = detect_financial_entities(query)
        years = [yr for yr in ["2020", "2021", "2022", "2023", "2024", "2025", "2026", "2027"] if yr in q]
        if entities and (years or len(q.split()) <= 5):
            return False
    except Exception:
        pass

    return True

class PromptBuilder:
    def build(
        self,
        chunks: "List[SearchResult]",
        query: str,
    ) -> tuple[str, str]:
        if not chunks:
            from services.retriever_service import CONVERSATIONAL_QUERIES

            norm_q = query.strip().lower().strip("!?.,")

            if norm_q in CONVERSATIONAL_QUERIES or len(norm_q) <= 2:
                logger.info("PromptBuilder: conversational query — using default assistant prompt")
                return "", DEFAULT_ASSISTANT_PROMPT

            logger.info("PromptBuilder: no chunks — using fallback prompt")
            return "", FALLBACK_SYSTEM_PROMPT

        is_summary = is_summary_query(query)
        context_str = self._format_context(chunks, query=query, is_summary=is_summary)
        chosen_prompt = SUMMARY_SYSTEM_PROMPT if is_summary else RAG_SYSTEM_PROMPT

        logger.info(
            "PromptBuilder: built context from %d chunks (%d chars, is_summary=%s)",
            len(chunks), len(context_str), is_summary,
        )

        return context_str, chosen_prompt

    def build_search_summary(self, chunks: "List[SearchResult]") -> str:
        lines = []

        for i, chunk in enumerate(chunks, 1):
            page = f" p.{chunk.page_number}" if chunk.page_number else ""
            lines.append(
                f"  [{i}] {chunk.file_name}{page} "
                f"(chunk {chunk.chunk_index}, score={chunk.score:.3f})"
            )

        return "\n".join(lines) if lines else "  (no chunks)"

    def _format_context(
        self,
        chunks: "List[SearchResult]",
        query: Optional[str] = None,
        is_summary: bool = False,
    ) -> str:
        sections: List[str] = []
        total_chars = 0

        # For targeted queries (not broad summarization), select precise evidence spans
        # to prevent unsolicited figures/metrics from polluting the context
        if query and not is_summary:
            try:
                from services.claim_verification import select_evidence_spans_for_query
                selected_spans = select_evidence_spans_for_query(query, chunks, max_spans=5)
                if selected_spans:
                    for i, span in enumerate(selected_spans, 1):
                        page_info = f", page {span.page_number}" if span.page_number else ""
                        header = f"[Source {i}] {span.file_name}{page_info}"
                        section = f"{header}\n{span.text}"
                        if total_chars + len(section) > MAX_CONTEXT_CHARS and sections:
                            break
                        sections.append(section)
                        total_chars += len(section)
                    return "\n\n".join(sections)
            except Exception as e:
                logger.warning("PromptBuilder evidence selection fallback: %s", e)

        # For summarization queries or fallback: pass full chunk texts
        for i, chunk in enumerate(chunks, 1):
            page_info = f", page {chunk.page_number}" if chunk.page_number else ""

            header = f"[Source {i}] {chunk.file_name}{page_info}"

            text = chunk.chunk_text.strip()

            if len(text) > CHUNK_MAX_CHARS:
                text = text[:CHUNK_MAX_CHARS] + "…"

            section = f"{header}\n{text}"

            section_chars = len(section)

            if total_chars + section_chars > MAX_CONTEXT_CHARS and sections:
                logger.warning(
                    "Context cap reached at chunk %d/%d (%d chars). Truncating.",
                    i, len(chunks), total_chars,
                )
                break

            sections.append(section)

            total_chars += section_chars

        return "\n\n".join(sections)

    def chunk_to_citation_label(self, chunk_index_1based: int) -> str:
        return f"[Source {chunk_index_1based}]"

_builder_instance: Optional[PromptBuilder] = None

def get_prompt_builder() -> PromptBuilder:
    global _builder_instance

    if _builder_instance is None:
        _builder_instance = PromptBuilder()

    return _builder_instance
