from __future__ import annotations

import re
import logging

from typing import Optional

from graph.state import AgentState, append_to_path, append_error

from services.calculator_tool import calculate

logger = logging.getLogger(__name__)

_CALC_EXTRACTION_SYSTEM_PROMPT = """You are a mathematical expression extractor for an Enterprise AI assistant.

Your task is to extract a single, clean mathematical expression from the user's query and any retrieved document context.

Rules:
1. Extract ONLY numerical values from the provided context or query — do NOT invent values.
2. Output a single bare arithmetic expression using only: numbers, operators (+, -, *, /, **, %), parentheses, and approved functions (abs, round, sqrt, ceil, floor, log, log10, pow, min, max).
3. Do NOT output Python code, variable names, or text explanations.
4. Do NOT include units, currency symbols, commas in numbers, or whitespace.
5. If a value is given as a percentage (e.g., 15%), convert it to decimal in the expression as needed.
6. If the required values are not available, output exactly: CANNOT_EXTRACT

Examples:
- "What is 15% of 250000?" → (15/100)*250000
- "Difference between 85000000 and 72000000?" → 85000000-72000000
- "Percentage increase from 72000000 to 85000000?" → ((85000000-72000000)/72000000)*100
- "120000000 divided by 600?" → 120000000/600
- "Annual cost if monthly is 240000?" → 240000*12
- "What is the company leave policy?" → CANNOT_EXTRACT
"""


async def calculator_node(state: AgentState) -> AgentState:
    query       = state.get("user_query", "").strip()
    intent      = state.get("intent", "")
    chunks      = state.get("retrieved_chunks", [])

    state = append_to_path(state, "calculator")

    logger.info("Calculator node: query=%r | intent=%s | chunks=%d", query[:80], intent, len(chunks))

    expression = await _extract_expression(query, chunks, state.get("conversation_history", []))

    if not expression or expression.strip().upper() == "CANNOT_EXTRACT":
        msg = "Calculator: could not extract a mathematical expression from the query and context"
        logger.warning(msg)
        state = append_error(state, msg)
        return {
            **state,
            "calc_expression": None,
            "calc_result":     None,
            "calc_error":      "Could not extract a computable mathematical expression. Please provide specific numeric values.",
            "tool_used":       "calculator",
        }

    expression = _normalise_expression(expression)

    result_dict = calculate(expression)

    if result_dict["error"]:
        logger.warning("Calculator execution error: %s", result_dict["error"])
        return {
            **state,
            "calc_expression": expression,
            "calc_result":     None,
            "calc_error":      result_dict["error"],
            "tool_used":       "calculator",
        }

    logger.info("Calculator result: %s = %s", expression, result_dict["result"])

    return {
        **state,
        "calc_expression": result_dict["expression"],
        "calc_result":     result_dict["result"],
        "calc_error":      None,
        "tool_used":       "calculator",
    }


async def _extract_expression(
    query: str,
    chunks: list,
    history: list,
) -> Optional[str]:
    context_parts = []

    if chunks:
        for i, chunk in enumerate(chunks[:3], 1):
            context_parts.append(f"[Source {i}] {chunk.get('content', '')[:500]}")

    context_str = "\n\n".join(context_parts) if context_parts else ""

    prompt_parts = [f"User query: {query}"]

    if context_str.strip():
        prompt_parts.append(f"Retrieved context:\n{context_str}")

    prompt_parts.append("Extract the mathematical expression or output CANNOT_EXTRACT:")

    prompt = "\n\n".join(prompt_parts)

    try:
        from services.llm_service import get_llm_service

        llm = get_llm_service()

        result = await llm.generate(
            user_prompt=prompt,
            system_prompt=_CALC_EXTRACTION_SYSTEM_PROMPT,
        )

        raw = result.content.strip()

        raw = re.sub(r"```[a-z]*", "", raw).strip().strip("`").strip()

        return raw

    except Exception as exc:
        logger.warning("Calculator: LLM expression extraction failed: %s", exc)
        return None


def _normalise_expression(expression: str) -> str:
    expression = expression.strip()
    expression = re.sub(r"[,\s]", "", expression)
    expression = expression.replace("^", "**")
    expression = expression.replace("×", "*")
    expression = expression.replace("÷", "/")
    return expression
