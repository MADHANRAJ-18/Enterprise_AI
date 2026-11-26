from __future__ import annotations

import logging

import os

from typing import List, Optional

from graph.state import AgentState, RetrievedChunk, append_to_path, append_error

logger = logging.getLogger(__name__)

_CHUNK_MAX = int(os.getenv("RAG_CHUNK_MAX_CHARS", "1500"))

_CTX_MAX   = int(os.getenv("RAG_MAX_CONTEXT_CHARS", "12000"))

_QA_SYSTEM_PROMPT = (

    "You are an Enterprise AI Knowledge Assistant. "

    "Answer the employee's question using ONLY the provided document context. "

    "Rules:\n"

    "1. Answer ONLY from the provided [Source N] context — no outside knowledge.\n"

    "2. If the answer is not in the context, say: "

    "'I could not find a relevant answer in the uploaded documents.'\n"

    "3. Be concise, professional, and well-structured.\n"

    "4. Do NOT add inline [Source N] labels — citations are shown separately.\n"
    "5. Never fabricate document facts.\n"
    "6. Answer ONLY the specific question asked. Do not include unrelated financial figures, background metrics, or unsolicited facts present in the excerpts."
)

_SUMMARY_SYSTEM_PROMPT = (
    "You are an Enterprise AI Knowledge Assistant. "
    "Provide a comprehensive, detailed, and well-structured summary based on the provided document context. "
    "Rules:\n"
    "1. Provide a thorough and detailed summary that covers all major sections, policies, requirements, and key findings.\n"
    "2. Organize your response clearly with descriptive section headers and detailed bullet points.\n"
    "3. Eliminate redundancy while preserving important details and context.\n"
    "4. Base your summary strictly on the provided documents — do not fabricate facts.\n"
    "5. Provide a rich and complete overview so the user understands the full document content."
)

_COMPARISON_ANSWER_PROMPT = (
    "You are an Enterprise AI Knowledge Assistant. "
    "Present the following comparison or gap analysis result clearly and professionally. "
    "Rules:\n"
    "1. Present the analysis as-is — do not add outside knowledge.\n"
    "2. Keep the structure (headers, bullets) from the analysis.\n"
    "3. Add a brief one-sentence executive summary at the top.\n"
    "4. Do not repeat the full original summaries — reference them briefly only.\n"
    "5. Maintain a professional, constructive tone."
)

_NO_DOCS_ANSWER = (
    "I could not find relevant information in the uploaded documents to answer your question.\n\n"
    "**Suggestions:**\n"
    "- Ensure the relevant documents have been uploaded and processed.\n"
    "- Try rephrasing your question with more specific keywords.\n"
    "- Check that you are searching in the correct scope "
    "(company documents vs. your private workspace)."
)

_CALC_ANSWER_SYSTEM_PROMPT = (
    "You are an Enterprise AI Knowledge Assistant. "
    "Present the provided calculation result as a clear, professional, and concise answer. "
    "Rules:\n"
    "1. State the calculation and result clearly.\n"
    "2. If retrieved document context was used for values, mention the source document name.\n"
    "3. Do NOT fabricate values — use only what is provided.\n"
    "4. Keep the response concise and professional.\n"
    "5. If there was a calculation error, explain it clearly and ask the user for clarification.\n"
    "6. Do not include unrelated figures or metrics that were not part of the calculation."
)

_CONVERSATIONAL_KEYWORDS = {
    "hi", "hello", "hey", "heya", "hola", "hi there", "hello there",
    "good morning", "good afternoon", "good evening", "howdy",
    "thanks", "thank you", "bye", "goodbye", "who are you", "what can you do",
    "help", "sup", "yo", "how are you", "what are you", "what is this",
    "nice to meet you", "greetings"
}

_CONVERSATIONAL_SYSTEM_PROMPT = (
    "You are an intelligent Enterprise AI Knowledge Assistant. "
    "Respond warmly, politely, and concisely to the user's greeting or conversational message. "
    "Introduce yourself briefly and let the user know you can help search internal company documents, "
    "summarize reports, compare policies, analyze financial data, or perform calculations. "
    "Keep your response natural, helpful, and concise (2-3 sentences)."
)

def _is_conversational(query: str) -> bool:
    q = query.strip().lower().strip("!?.,")
    if q in _CONVERSATIONAL_KEYWORDS or len(q) <= 2:
        return True
    return any(q.startswith(g) for g in ["hi ", "hello ", "hey ", "good morning", "good afternoon", "good evening"])

async def _answer_conversational(
    query: str,
    history: List[dict],
) -> str:
    try:
        from services.llm_service import get_llm_service
        llm = get_llm_service()
        llm_history = _format_history(history)
        result = await llm.generate(
            user_prompt=query,
            system_prompt=_CONVERSATIONAL_SYSTEM_PROMPT,
            conversation_history=llm_history,
        )
        return result.content.strip()
    except Exception as exc:
        logger.warning("Conversational answer generation failed: %s", exc)
        return (
            "Hello! I am your Enterprise AI Assistant. "
            "I'm here to help you search internal company knowledge, summarize documents, compare policies, "
            "and answer any questions based on your organization's files. How can I assist you today?"
        )

async def answer_node(state: AgentState) -> AgentState:
    intent             = state.get("intent", "question_answering")

    query              = state.get("user_query", "")

    retrieved_chunks   = state.get("retrieved_chunks", [])

    summaries          = state.get("summaries", [])

    comparison_result  = state.get("comparison_result")

    gap_analysis       = state.get("gap_analysis")

    conversation_history = state.get("conversation_history", [])

    state = append_to_path(state, "answer")

    logger.info(

        "Answer: intent=%s | chunks=%d | summaries=%d | has_comparison=%s",

        intent, len(retrieved_chunks), len(summaries), bool(comparison_result),

    )

    try:
        if intent == "conversational" or (not retrieved_chunks and _is_conversational(query)):
            final_answer = await _answer_conversational(
                query=query,
                history=conversation_history,
            )

        elif intent in ("comparison", "gap_analysis"):
            final_answer = await _answer_comparison(

                query, intent, comparison_result or gap_analysis,

                summaries, conversation_history,

            )

        elif intent == "summarization":
            if not summaries:
                final_answer = _NO_DOCS_ANSWER

            else:
                final_answer = await _answer_summarization(

                    query, summaries, conversation_history,

                )

        elif intent == "calculation":
            final_answer = await _answer_calculation(

                query=query,

                calc_expression=state.get("calc_expression"),

                calc_result=state.get("calc_result"),

                calc_error=state.get("calc_error"),

                retrieved_chunks=retrieved_chunks,

                history=conversation_history,

            )

        else:
            if not retrieved_chunks:
                logger.info("Answer: no retrieved chunks — returning no-docs message")

                final_answer = _NO_DOCS_ANSWER

            else:
                final_answer = await _answer_qa(

                    query, retrieved_chunks, conversation_history,

                )

    except Exception as exc:
        msg = f"Answer generation failed: {exc}"

        logger.error(msg)

        state = append_error(state, msg)

        final_answer = (
            "An error occurred while generating the answer. "
            "Please try again or contact support if the issue persists."
        )

    if retrieved_chunks and final_answer and not final_answer.startswith("An error occurred") and final_answer != _NO_DOCS_ANSWER:
        try:
            from services.claim_verification import verify_and_filter_claims
            verification = verify_and_filter_claims(
                answer_text=final_answer,
                query=query,
                chunks=retrieved_chunks,
                calc_expression=state.get("calc_expression"),
                calc_result=state.get("calc_result"),
            )
            final_answer = verification.verified_answer
        except Exception as ver_err:
            logger.warning("Answer node claim verification warning: %s", ver_err)

    logger.info("Answer: generated %d chars", len(final_answer))

    return {**state, "final_answer": final_answer}

async def _answer_qa(
    query: str,
    chunks: List[RetrievedChunk],
    history: List[dict],
) -> str:
    context = _format_chunks_as_context(chunks, query=query)

    llm_history = _format_history(history)

    from services.prompt_builder import is_summary_query
    from services.llm_service import get_llm_service

    llm = get_llm_service()
    system_prompt = _SUMMARY_SYSTEM_PROMPT if is_summary_query(query) else _QA_SYSTEM_PROMPT

    result = await llm.generate(
        user_prompt=query,
        context=context,
        system_prompt=system_prompt,
        conversation_history=llm_history,
    )

    return result.content.strip()

async def _answer_calculation(
    query: str,
    calc_expression: Optional[str],
    calc_result: object,
    calc_error: Optional[str],
    retrieved_chunks: List[RetrievedChunk],
    history: List[dict],
) -> str:
    if calc_error:
        prompt = (
            f"User query: \"{query}\"\n\n"
            f"Calculation error: {calc_error}\n\n"
            "Explain this error clearly and ask the user to provide the specific numeric values needed."
        )
    else:
        source_context = ""
        if retrieved_chunks:
            source_names = list({c["file_name"] for c in retrieved_chunks[:3]})
            source_context = f"\nSource documents used for values: {', '.join(source_names)}"

        prompt = (
            f"User query: \"{query}\"\n\n"
            f"Expression computed: {calc_expression}\n"
            f"Result: {calc_result}{source_context}\n\n"
            "Present this result as a clear, concise professional answer."
        )

    llm_history = _format_history(history)

    from services.llm_service import get_llm_service

    llm = get_llm_service()

    result = await llm.generate(
        user_prompt=prompt,
        system_prompt=_CALC_ANSWER_SYSTEM_PROMPT,
        conversation_history=llm_history,
    )

    return result.content.strip()


async def _answer_summarization(

    query: str,

    summaries: List[str],

    history: List[dict],

) -> str:
    combined = "\n\n---\n\n".join(

        f"Summary {i}:\n{s.strip()}" for i, s in enumerate(summaries, 1)

    )

    prompt = (

        f"User request: \"{query}\"\n\n"

        "Combine the following document summaries into one unified response:\n\n"

        f"{combined}"

    )

    llm_history = _format_history(history)

    from services.llm_service import get_llm_service

    llm = get_llm_service()

    result = await llm.generate(

        user_prompt=prompt,

        system_prompt=_SUMMARY_SYSTEM_PROMPT,

        conversation_history=llm_history,

    )

    return result.content.strip()

async def _answer_comparison(

    query: str,

    intent: str,

    analysis: Optional[str],

    summaries: List[str],

    history: List[dict],

) -> str:
    if not analysis:
        if summaries:
            return await _answer_summarization(query, summaries, history)

        return _NO_DOCS_ANSWER

    prompt = (

        f"User's original request: \"{query}\"\n\n"

        f"{'Gap Analysis' if intent == 'gap_analysis' else 'Comparison'} Result:\n\n"

        f"{analysis}"

    )

    llm_history = _format_history(history)

    from services.llm_service import get_llm_service

    llm = get_llm_service()

    result = await llm.generate(

        user_prompt=prompt,

        system_prompt=_COMPARISON_ANSWER_PROMPT,

        conversation_history=llm_history,

    )

    return result.content.strip()

def _format_chunks_as_context(chunks: List[RetrievedChunk], query: Optional[str] = None) -> str:
    sections: List[str] = []
    total = 0

    from services.prompt_builder import is_summary_query
    if query and not is_summary_query(query):
        try:
            from services.claim_verification import select_evidence_spans_for_query
            selected_spans = select_evidence_spans_for_query(query, chunks, max_spans=5)
            if selected_spans:
                for i, span in enumerate(selected_spans, 1):
                    page_info = f", page {span.page_number}" if span.page_number else ""
                    header = f"[Source {i}] {span.file_name}{page_info}"
                    section = f"{header}\n{span.text}"
                    if total + len(section) > _CTX_MAX and sections:
                        break
                    sections.append(section)
                    total += len(section)
                return "\n\n".join(sections)
        except Exception as sel_err:
            logger.warning("Evidence selection in format_chunks fallback: %s", sel_err)

    for i, chunk in enumerate(chunks, 1):
        page_info = f", page {chunk['page']}" if chunk.get("page") else ""
        header = f"[Source {i}] {chunk['file_name']}{page_info}"
        text = chunk["content"].strip()
        if len(text) > _CHUNK_MAX:
            text = text[:_CHUNK_MAX] + "…"
        section = f"{header}\n{text}"
        if total + len(section) > _CTX_MAX and sections:
            break
        sections.append(section)
        total += len(section)

    return "\n\n".join(sections)

def _format_history(history: List[dict]) -> List[dict]:
    if not history:
        return []

    formatted = []

    for turn in history:
        role    = turn.get("role", "user")

        content = turn.get("content", "")

        if not content:
            continue

        if role == "assistant":
            role = "model"

        formatted.append({"role": role, "parts": [content]})

    return formatted
