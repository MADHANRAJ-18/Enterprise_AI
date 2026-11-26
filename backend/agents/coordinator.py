from __future__ import annotations

import logging

import re

from typing import Optional

from graph.state import AgentState, append_to_path, append_error

logger = logging.getLogger(__name__)

_SUMMARIZE_KEYWORDS = {

    "summarize", "summarise", "summary", "summarization",

    "overview", "brief", "tldr", "tl;dr", "highlight",

    "key points", "main points", "outline",

}

_CONVERSATIONAL_KEYWORDS = {
    "hi", "hello", "hey", "heya", "hola", "hi there", "hello there",
    "good morning", "good afternoon", "good evening", "howdy",
    "thanks", "thank you", "bye", "goodbye", "who are you", "what can you do",
    "help", "sup", "yo", "how are you", "what are you", "what is this",
    "nice to meet you", "greetings"
}

_COMPARISON_KEYWORDS = {

    "compare", "comparison", "contrast", "difference", "differences",

    "similarities", "versus", "vs", "vs.", "which is better",

    "how do they differ", "side by side",

}

_GAP_KEYWORDS = {

    "gap", "gaps", "gap analysis", "deviation", "deviations",

    "comply", "compliance", "compliant", "follows", "adheres",

    "standard", "standards", "check if", "audit", "against",

    "my project", "my work", "my document", "my doc",

}

_WORKSPACE_KEYWORDS = {

    "my project", "my document", "my doc", "my file", "my work",

    "my notes", "my report", "my draft", "my workspace",

    "i uploaded", "i have uploaded", "i shared",

}

_COMPANY_KEYWORDS = {

    "company", "company policy", "company standard", "company guideline",

    "organization", "organisation", "enterprise", "corporate",

    "hr", "handbook", "policy", "policies", "guidelines", "procedure",

    "our leave", "our vacation", "our benefits", "architecture guide",

}

_CALCULATION_KEYWORDS = {

    "calculate", "calculation", "how much is", "what is",

    "percent", "percentage", "% of", "how many",

    "add", "subtract", "multiply", "divide",

    "sum of", "total of", "difference between",

    "average", "ratio", "per employee", "per month",

    "annual cost", "monthly cost", "revenue per",

    "increase from", "decrease from", "growth",

    "+ ", "- ", "* ", "/ ",

}

_COORD_SYSTEM_PROMPT = """You are a routing classifier for an Enterprise Knowledge Assistant.
Classify the user query into EXACTLY ONE intent and ONE scope.

INTENT options:
- conversational      : greetings, pleasantries, or general assistant introductions (hi, hello, who are you)
- question_answering  : direct factual question needing a specific answer
- summarization       : request to summarize one or more documents
- comparison          : request to compare multiple documents or policies
- gap_analysis        : compare employee workspace documents against company standards
- calculation         : query requires arithmetic or mathematical computation (percentages, totals, differences, averages, ratios)

SCOPE options:
- company    : query is about shared company knowledge (policies, guidelines, standards)
- workspace  : query is about the employee's own private documents/projects
- both       : query requires BOTH company knowledge AND employee workspace (typical for gap_analysis)
- none       : no document context is needed (e.g., greetings or pure arithmetic from user-supplied numbers)

Reply ONLY in this exact JSON format (no markdown, no explanation):
{"intent": "<intent>", "scope": "<scope>"}"""

async def coordinator_node(state: AgentState) -> AgentState:
    query = state.get("user_query", "").strip()

    logger.info("Coordinator: classifying query=%r", query[:80])

    state = append_to_path(state, "coordinator")

    if not query:
        state = append_error(state, "Coordinator: empty user_query")

        return {**state, "intent": "question_answering", "retrieval_scope": "company"}

    # Fast-path heuristic classification avoids an expensive extra LLM call
    intent, scope = _heuristic_classify(query)

    if intent == "gap_analysis" and scope != "both":
        scope = "both"

    logger.info("Coordinator: intent=%s | scope=%s (fast heuristic)", intent, scope)

    return {**state, "intent": intent, "retrieval_scope": scope}

async def _llm_classify(

    query: str,

    history: list,

) -> tuple[Optional[str], Optional[str]]:
    try:
        import json

        from services.llm_service import get_llm_service

        llm = get_llm_service()

        history_ctx = ""

        if history:
            recent = history[-4:]

            turns = [f"{t['role'].upper()}: {t['content'][:200]}" for t in recent]

            history_ctx = "\nPrior conversation context:\n" + "\n".join(turns) + "\n"

        prompt = (

            f"{history_ctx}"

            f"User query: {query}\n\n"

            "Classify the intent and scope. Reply only with the JSON."

        )

        result = await llm.generate(

            user_prompt=prompt,

            system_prompt=_COORD_SYSTEM_PROMPT,

        )

        text = result.content.strip()

        text = re.sub(r"```(?:json)?", "", text).strip().strip("`")

        parsed = json.loads(text)

        intent = parsed.get("intent", "").strip().lower()

        scope  = parsed.get("scope", "").strip().lower()

        valid_intents = {"conversational", "question_answering", "summarization", "comparison", "gap_analysis", "calculation"}

        valid_scopes  = {"company", "workspace", "both", "none"}

        if intent in valid_intents and scope in valid_scopes:
            return intent, scope

        logger.warning("Coordinator LLM returned invalid values: intent=%r scope=%r", intent, scope)

        return None, None

    except Exception as exc:
        logger.warning("Coordinator LLM classification failed: %s", exc)

        return None, None

def _heuristic_classify(query: str) -> tuple[str, str]:
    q = query.lower()
    norm_q = q.strip().strip("!?.,")

    has_workspace = any(kw in q for kw in _WORKSPACE_KEYWORDS)

    has_company   = any(kw in q for kw in _COMPANY_KEYWORDS)

    has_compare   = any(kw in q for kw in _COMPARISON_KEYWORDS)

    has_gap       = any(kw in q for kw in _GAP_KEYWORDS)

    import re as _re
    has_summarize = (
        any(kw in q for kw in _SUMMARIZE_KEYWORDS)
        or bool(_re.search(r'\bsumm?[aeiou]*r[a-z]*\b', q))
        or "explain the document" in q
        or "about the document" in q
    )

    has_calc      = any(kw in q for kw in _CALCULATION_KEYWORDS)
    has_numbers   = bool(_re.search(r'\d+', q))

    is_conversational_phrase = (
        norm_q in _CONVERSATIONAL_KEYWORDS
        or len(norm_q) <= 2
        or any(norm_q.startswith(g) for g in ["hi ", "hello ", "hey ", "good morning", "good afternoon", "good evening"])
    )

    is_conversational = (
        is_conversational_phrase
        and not has_summarize
        and not has_compare
        and not has_calc
        and not has_numbers
        and not has_company
        and not has_workspace
    )

    is_gap_analysis = (

        (has_workspace and has_company)

        or (has_gap and has_compare and (has_workspace or has_company))

        or (has_gap and has_workspace and has_company)

    )

    is_calculation = (

        has_calc and has_numbers

        and not is_gap_analysis

        and not has_compare

        and not has_summarize

    )

    if is_conversational:
        intent = "conversational"

    elif is_gap_analysis:
        intent = "gap_analysis"

    elif has_compare:
        intent = "comparison"

    elif has_summarize:
        intent = "summarization"

    elif is_calculation:
        intent = "calculation"

    else:
        intent = "question_answering"

    if intent == "conversational":
        scope = "none"

    elif intent == "gap_analysis":
        scope = "both"

    elif has_workspace and has_company:
        scope = "both"

    elif has_workspace:
        scope = "workspace"

    elif intent == "calculation" and not has_company:
        scope = "none"

    else:
        scope = "company"

    return intent, scope
