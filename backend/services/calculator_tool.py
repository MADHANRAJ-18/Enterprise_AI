from __future__ import annotations

import ast
import math
import operator
import logging

from typing import Any, Callable, Dict, Optional, Tuple, Type, Union

logger = logging.getLogger(__name__)

_MAX_EXPRESSION_LENGTH = 1000

_SAFE_OPERATORS: Dict[Type[ast.operator], Callable[..., Any]] = {
    ast.Add:      operator.add,
    ast.Sub:      operator.sub,
    ast.Mult:     operator.mul,
    ast.Div:      operator.truediv,
    ast.Pow:      operator.pow,
    ast.Mod:      operator.mod,
    ast.FloorDiv: operator.floordiv,
}

_SAFE_UNARY: Dict[Type[ast.unaryop], Callable[..., Any]] = {
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

_SAFE_FUNCTIONS: Dict[str, Callable[..., Any]] = {
    "abs":   abs,
    "round": round,
    "sqrt":  math.sqrt,
    "ceil":  math.ceil,
    "floor": math.floor,
    "log":   math.log,
    "log10": math.log10,
    "log2":  math.log2,
    "exp":   math.exp,
    "pow":   math.pow,
    "min":   min,
    "max":   max,
    "sum":   sum,
}

_SAFE_NAMES: Dict[str, Any] = {
    "pi":  math.pi,
    "e":   math.e,
    "inf": math.inf,
}

_BLOCKED_PATTERNS = [
    "import", "exec", "eval", "open", "__",
    "os.", "sys.", "subprocess", "shutil",
    "compile", "globals", "locals", "vars",
    "getattr", "setattr", "delattr", "hasattr",
    "input", "print", "exit", "quit",
    "lambda", "def ", "class ",
    "select", "drop", "insert", "update", "delete",
    "curl", "wget", "http", "ftp",
]


class CalculatorError(Exception):
    pass


def _eval_node(node: ast.AST) -> Union[int, float]:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)):
            return node.value
        raise CalculatorError(f"Unsupported constant type: {type(node.value).__name__}")

    if isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type not in _SAFE_OPERATORS:
            raise CalculatorError(f"Unsupported binary operator: {op_type.__name__}")
        left  = _eval_node(node.left)
        right = _eval_node(node.right)
        fn = _SAFE_OPERATORS[op_type]
        if op_type in (ast.Div, ast.FloorDiv) and right == 0:
            raise CalculatorError("Division by zero is not allowed")
        if op_type is ast.Pow and abs(right) > 1000:
            raise CalculatorError("Exponent magnitude exceeds maximum of 1000")
        return fn(left, right)

    if isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type not in _SAFE_UNARY:
            raise CalculatorError(f"Unsupported unary operator: {op_type.__name__}")
        operand = _eval_node(node.operand)
        return _SAFE_UNARY[op_type](operand)

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise CalculatorError("Only built-in math function calls are allowed")
        fn_name = node.func.id
        if fn_name not in _SAFE_FUNCTIONS:
            raise CalculatorError(
                f"Function '{fn_name}' is not allowed. "
                f"Permitted: {sorted(_SAFE_FUNCTIONS)}"
            )
        fn = _SAFE_FUNCTIONS[fn_name]
        args = [_eval_node(a) for a in node.args]
        try:
            return fn(*args)
        except TypeError as exc:
            raise CalculatorError(f"Invalid arguments for '{fn_name}': {exc}") from exc
        except (ValueError, ZeroDivisionError) as exc:
            raise CalculatorError(str(exc)) from exc

    if isinstance(node, ast.Name):
        name = node.id
        if name not in _SAFE_NAMES:
            raise CalculatorError(
                f"Variable '{name}' is not allowed. "
                f"Permitted: {sorted(_SAFE_NAMES)}"
            )
        return _SAFE_NAMES[name]

    raise CalculatorError(
        f"Unsupported expression element: {type(node).__name__}. "
        "Only arithmetic expressions and approved math functions are allowed."
    )


def safe_evaluate(expression: str) -> Tuple[Union[int, float], str]:
    if not expression or not expression.strip():
        raise CalculatorError("Expression cannot be empty")

    expression = expression.strip()

    if len(expression) > _MAX_EXPRESSION_LENGTH:
        raise CalculatorError(
            f"Expression too long ({len(expression)} chars). "
            f"Maximum allowed: {_MAX_EXPRESSION_LENGTH}"
        )

    expr_lower = expression.lower()
    for pattern in _BLOCKED_PATTERNS:
        if pattern in expr_lower:
            raise CalculatorError(
                f"Expression contains disallowed keyword or pattern. "
                "Only mathematical expressions are permitted."
            )

    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise CalculatorError(f"Invalid mathematical expression: {exc.msg}") from exc

    result = _eval_node(tree.body)

    if not isinstance(result, (int, float)):
        raise CalculatorError(f"Result must be a number, got: {type(result).__name__}")

    if math.isnan(result):
        raise CalculatorError("Calculation produced NaN (not a number)")

    if math.isinf(result):
        raise CalculatorError("Calculation produced an infinite result")

    return result, expression


def calculate(expression: str) -> dict:
    try:
        result, normalized_expr = safe_evaluate(expression)

        if isinstance(result, float) and result == int(result):
            result = int(result)
        elif isinstance(result, float):
            result = round(result, 10)

        logger.info("Calculator: '%s' = %s", normalized_expr, result)

        return {
            "expression": normalized_expr,
            "result":     result,
            "error":      None,
        }

    except CalculatorError as exc:
        logger.warning("Calculator error for '%s': %s", expression, exc)
        return {
            "expression": expression,
            "result":     None,
            "error":      str(exc),
        }

    except Exception as exc:
        logger.error("Unexpected calculator error for '%s': %s", expression, exc)
        return {
            "expression": expression,
            "result":     None,
            "error":      "An unexpected error occurred during calculation.",
        }
