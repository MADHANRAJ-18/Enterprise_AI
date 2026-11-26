from __future__ import annotations

import math
import sys
import os
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.calculator_tool import calculate, safe_evaluate, CalculatorError


class TestBasicArithmetic:
    def test_addition(self):
        r = calculate("2 + 3")
        assert r["result"] == 5
        assert r["error"] is None

    def test_subtraction(self):
        r = calculate("10 - 4")
        assert r["result"] == 6
        assert r["error"] is None

    def test_multiplication(self):
        r = calculate("7 * 6")
        assert r["result"] == 42
        assert r["error"] is None

    def test_division(self):
        r = calculate("100 / 4")
        assert r["result"] == 25
        assert r["error"] is None

    def test_exponent(self):
        r = calculate("2 ** 10")
        assert r["result"] == 1024
        assert r["error"] is None

    def test_modulo(self):
        r = calculate("17 % 5")
        assert r["result"] == 2
        assert r["error"] is None

    def test_floor_division(self):
        r = calculate("17 // 5")
        assert r["result"] == 3
        assert r["error"] is None


class TestPercentageCalculations:
    def test_percentage_of_value(self):
        r = calculate("(15/100)*250000")
        assert r["result"] == 37500
        assert r["error"] is None

    def test_percentage_increase(self):
        r = calculate("((85000000-72000000)/72000000)*100")
        assert r["error"] is None
        assert abs(r["result"] - 18.0555) < 0.01

    def test_percentage_of_employees(self):
        r = calculate("(18/100)*450")
        assert r["result"] == 81
        assert r["error"] is None


class TestParentheses:
    def test_nested_parentheses(self):
        r = calculate("(2 + 3) * (4 + 6)")
        assert r["result"] == 50

    def test_complex_expression(self):
        r = calculate("((100 + 200) / 3) * 2")
        assert abs(r["result"] - 200.0) < 0.01


class TestDecimalNumbers:
    def test_decimal_input(self):
        r = calculate("1.5 * 2.5")
        assert r["result"] == 3.75

    def test_decimal_division(self):
        r = calculate("5.5 / 2")
        assert r["result"] == 2.75

    def test_decimal_percentage(self):
        r = calculate("8.5 * 10000000")
        assert r["result"] == 85000000


class TestLargeNumbers:
    def test_crore_calculation(self):
        r = calculate("12 * 10000000")
        assert r["result"] == 120000000
        assert r["error"] is None

    def test_revenue_per_employee(self):
        r = calculate("120000000 / 600")
        assert r["result"] == 200000
        assert r["error"] is None

    def test_annual_from_monthly(self):
        r = calculate("240000 * 12")
        assert r["result"] == 2880000
        assert r["error"] is None

    def test_difference_large(self):
        r = calculate("85000000 - 72000000")
        assert r["result"] == 13000000


class TestMathFunctions:
    def test_abs(self):
        r = calculate("abs(-42)")
        assert r["result"] == 42

    def test_round(self):
        r = calculate("round(3.7)")
        assert r["result"] == 4

    def test_sqrt(self):
        r = calculate("sqrt(144)")
        assert r["result"] == 12

    def test_ceil(self):
        r = calculate("ceil(4.2)")
        assert r["result"] == 5

    def test_floor(self):
        r = calculate("floor(4.9)")
        assert r["result"] == 4

    def test_pow_function(self):
        r = calculate("pow(2, 8)")
        assert r["result"] == 256

    def test_min_max(self):
        assert calculate("min(10, 20, 5)")["result"] == 5
        assert calculate("max(10, 20, 5)")["result"] == 20

    def test_log10(self):
        r = calculate("log10(1000)")
        assert abs(r["result"] - 3.0) < 0.0001

    def test_constants(self):
        r = calculate("round(pi)")
        assert r["result"] == 3


class TestErrorHandling:
    def test_division_by_zero(self):
        r = calculate("100 / 0")
        assert r["result"] is None
        assert "zero" in r["error"].lower()

    def test_floor_div_by_zero(self):
        r = calculate("100 // 0")
        assert r["result"] is None
        assert "zero" in r["error"].lower()

    def test_invalid_expression(self):
        r = calculate("2 * * 3")
        assert r["result"] is None
        assert r["error"] is not None

    def test_empty_expression(self):
        r = calculate("")
        assert r["result"] is None
        assert r["error"] is not None

    def test_unsupported_operator(self):
        with pytest.raises(CalculatorError):
            safe_evaluate("x if True else y")

    def test_exponent_too_large(self):
        r = calculate("2 ** 1001")
        assert r["result"] is None
        assert r["error"] is not None

    def test_invalid_function(self):
        r = calculate("unknown(5)")
        assert r["result"] is None
        assert r["error"] is not None

    def test_unknown_variable(self):
        r = calculate("x + 5")
        assert r["result"] is None
        assert r["error"] is not None

    def test_extremely_long_expression(self):
        r = calculate("1+" * 600 + "0")
        assert r["result"] is None
        assert r["error"] is not None


class TestSecurity:
    def test_blocks_import(self):
        r = calculate("import os")
        assert r["result"] is None
        assert r["error"] is not None

    def test_blocks_exec(self):
        r = calculate("exec('print(1)')")
        assert r["result"] is None
        assert r["error"] is not None

    def test_blocks_eval(self):
        r = calculate("eval('1+1')")
        assert r["result"] is None
        assert r["error"] is not None

    def test_blocks_dunder(self):
        r = calculate("__import__('os')")
        assert r["result"] is None
        assert r["error"] is not None

    def test_blocks_open(self):
        r = calculate("open('/etc/passwd')")
        assert r["result"] is None
        assert r["error"] is not None

    def test_blocks_lambda(self):
        r = calculate("(lambda: 5)()")
        assert r["result"] is None
        assert r["error"] is not None

    def test_blocks_subprocess(self):
        r = calculate("subprocess.run('ls')")
        assert r["result"] is None
        assert r["error"] is not None

    def test_blocks_list_comprehension(self):
        result = calculate("[x for x in range(10)]")
        assert result["result"] is None

    def test_allows_nested_math(self):
        r = calculate("sqrt(pow(3, 2) + pow(4, 2))")
        assert r["result"] == 5.0
        assert r["error"] is None


class TestGraphStateRouting:
    def test_heuristic_calc_only(self):
        from agents.coordinator import _heuristic_classify
        intent, scope = _heuristic_classify("What is 15% of 250000?")
        assert intent == "calculation"
        assert scope == "none"

    def test_heuristic_no_calc_for_policy(self):
        from agents.coordinator import _heuristic_classify
        intent, scope = _heuristic_classify("What is the company leave policy?")
        assert intent != "calculation"

    def test_heuristic_calc_with_company_ref(self):
        from agents.coordinator import _heuristic_classify
        intent, scope = _heuristic_classify("What is the percentage increase in company revenue from Q3 to Q4?")
        assert intent == "calculation"

    def test_route_skip_rag_for_none_scope(self):
        from graph.workflow import route_after_coordinator, ROUTE_SKIP_RAG, ROUTE_RETRIEVAL
        state_calc_none = {"intent": "calculation", "retrieval_scope": "none"}
        assert route_after_coordinator(state_calc_none) == ROUTE_SKIP_RAG

    def test_route_retrieval_for_calc_with_company(self):
        from graph.workflow import route_after_coordinator, ROUTE_RETRIEVAL
        state_calc_company = {"intent": "calculation", "retrieval_scope": "company"}
        assert route_after_coordinator(state_calc_company) == ROUTE_RETRIEVAL

    def test_route_qa_after_retrieval(self):
        from graph.workflow import route_after_retrieval, ROUTE_QA
        state_qa = {"intent": "question_answering"}
        assert route_after_retrieval(state_qa) == ROUTE_QA

    def test_route_calc_after_retrieval(self):
        from graph.workflow import route_after_retrieval, ROUTE_CALC
        state_calc = {"intent": "calculation"}
        assert route_after_retrieval(state_calc) == ROUTE_CALC

    def test_calc_result_in_state(self):
        from services.calculator_tool import calculate
        r = calculate("(15/100)*250000")
        assert r["result"] == 37500
        assert r["expression"] is not None
        assert r["error"] is None

    def test_calculator_error_preserved_in_state(self):
        from services.calculator_tool import calculate
        r = calculate("1/0")
        assert r["result"] is None
        assert r["error"] is not None
        assert r["expression"] is not None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
