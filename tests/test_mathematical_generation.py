"""Exercise mathematical projections through the same surfaces as the Designer."""

from dataclasses import replace
from shutil import copy2

import pytest

from rulekit.data.notation_plans import compile_plans
from rulekit.data.project import load_project
from rulekit.data.schemas import NotationPlan
from rulekit.generation import GenerationError, generate_ask_scenario
from rulekit.generation.ask_verification import AskVerification, verified_ask_review
from rulekit.generation.calculations import _verified
from rulekit.generation.math_properties import accepts
from rulekit.kernel.calculations.capabilities import CAPABILITIES, inventory
from rulekit.kernel.engine import solve
from rulekit.server.api import AskGenerationBody, ServerState, build_router


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


@pytest.fixture(scope="module")
def reg(project):
    return project.registry


def test_inventory_separates_form_from_projection(reg):
    rows = {row["operation"]: row for row in inventory(reg.notation)}
    assert set(rows) == set(CAPABILITIES)
    assert all(row["forms"] and row["paths"] for row in rows.values())
    for op in ("second", "integral", "degree", "critical", "limit", "taylor"):
        assert {path["scope"] for path in rows[op]["paths"]} == {
            "inline",
            "declared",
            "conditional",
        }
    assert rows["term"]["forms"] == rows["initialValue"]["forms"] == rows["value"]["forms"]
    assert rows["solve"]["forms"] == rows["rearrange"]["forms"]


def test_reject_a_misleading_plan_before_sampling(reg):
    grammar = reg.notation
    spec = NotationPlan(
        question=dict(action="value", fn="a", point=2),
        expected_operation="term",
        steps=[dict(function=dict(fn="a", variable="x", expr="x^2"))],
    )
    with pytest.raises(ValueError, match="incompatible mathematical evidence"):
        dict(compile_plans(grammar, {"calculus": [spec]}))
    with pytest.raises(ValueError, match="Invalid mathematical operation"):
        dict(
            compile_plans(
                grammar, {"calculus": [spec.model_copy(update={"expected_operation": "degree"})]}
            )
        )


def test_identical_surface_and_scalar_cannot_mask_the_wrong_source(project, reg):
    from rulekit.generation.ask_verification import compare_readings

    q = "What is y(3)?"
    forms = set()
    readings = {}
    for story, op in [
        ("Let y(t) = 2t + 2.", "value"),
        ("Let y(0) = 1 and y(n+1) = 2y(n) for every nonnegative integer n.", "term"),
        ("Let y be a function of t with y′(t) = -2y(t) and y(0) = 3.", "initialValue"),
    ]:
        text = story + " " + q
        r = solve(text, reg, retain_ask=True)
        readings[op] = r
        forms.add(r.matched_ask(reg)[0].question_form)
        assert r.answer.calculation_operation == op
        if op != "initialValue":
            assert r.value == 8
        else:
            assert r.answer.exact_value == "3*exp(-6)"
    assert len(forms) == 1 and not solve(q, reg).answer.committed
    function, term = readings["value"], readings["term"]
    contrast = compare_readings(function, function.matched_ask(reg), term, term.matched_ask(reg))
    assert contrast.status == "conflict" and "calculation_operation" in contrast.differences
    bad = AskVerification(
        kind="synthetic",
        source="One doubling at each successive index.",
        expected=8,
        expected_operation="value",
    )
    with pytest.raises(ValueError, match="executed mathematical operation"):
        verified_ask_review(
            project,
            "ask/calculation-calculus",
            "Let y(0) = 1 and y(n+1) = 2y(n) for every nonnegative integer n. " + q,
            q,
            bad,
        )


def test_designer_pins_a_path_without_instructing_the_solver(project, reg):
    endpoints = {r.path: r.endpoint for r in build_router(ServerState(project.root)).routes}
    inventory_rows = endpoints["/api/explore/mathematics"]()["operations"]
    value = next(r for r in inventory_rows if r["operation"] == "value")
    args = dict(
        ask_id=value["readers"][0], ask_form=value["forms"][0], seed=13, scenario_mode="answerable"
    )
    for op in ("value", "term", "initialValue"):
        path = op + ".declared"
        sample = endpoints["/api/generation/ask"](AskGenerationBody(**args, generation_path=path))
        assert sample["answer"]["operation"] == op
        assert sample["target_bindings"]["action"] == "value"
        assert solve(sample["text"], reg).answer.calculation_operation == op
        assert not solve(sample["question"], reg).answer.committed
    with pytest.raises(GenerationError):
        generate_ask_scenario(project, **args, generation_path="term.inline")


def test_operation_report_keeps_fresh_and_verified_evidence_separate(project, tmp_path):
    from rulekit.generation.mathematics_coverage import operation_coverage

    isolated = replace(project, root=tmp_path)
    copy2(project.root / "generation.yaml", tmp_path / "generation.yaml")
    report = operation_coverage(isolated, "ask/calculation-algebra")
    paths = [p for row in report["operations"] for p in row["paths"]]
    assert all(p["fresh"] and p["verified_review"] is None for p in paths)
    for operation in ("solve", "rearrange"):
        declared = next(p for p in paths if p["generation_path"] == operation + ".declared")
        assert declared["compatible"] == 0 and not declared["reviewed"]
        inline = next(p for p in paths if p["generation_path"] == operation + ".inline")
        assert inline["compatible"] is None


def test_generated_property_is_checked_after_reading_and_during_review_matching(
    project, reg, tmp_path
):
    from rulekit.generation.composition import composition_coverage
    from rulekit.generation.reviews import append_review
    from rulekit.generation.sample import retest_candidate
    from rulekit.generation.workbench import build_review_record_from_candidate

    target = "ask/calculation-calculus"
    plan = next(
        p for p in reg.notation.generation["calculus"] if p.generation_path == "limit.declared"
    )
    q = "What is the limit of f as x approaches 0?"
    isolated = replace(project, root=tmp_path)
    copy2(project.root / "generation.yaml", tmp_path / "generation.yaml")
    for expr, valid in (("x^2 + 6", False), ("(x^2 + 6*x)/x", True)):
        text = "Let f(x) = " + expr + "."
        case = retest_candidate(
            isolated, rule_id="calculation/function", sentence=text, seed=0, origin="reading"
        )
        result = solve(text + " " + q, reg, retain_ask=True)
        assert result.value == 6
        assert bool(_verified(isolated, target, plan, [case.to_json()], result)) == valid
        append_review(
            isolated,
            build_review_record_from_candidate(
                case.to_json(),
                verdict="valid",
                interpretation_judgment="correct",
                naturalness="acceptable",
            ),
        )
        row = next(r for r in composition_coverage(isolated, target) if r["operation"] == "limit")
        assert row["combinations"] == int(valid)
        assert row["trials"][0]["answered"] == valid
        assert not row["trials"][0].get("verified_review")


@pytest.mark.parametrize(
    "path,fields",
    [
        ("second.declared", {"expr": "x^2-x^2+4"}),
        ("taylor.declared", {"expr": "exp(2*x)"}),
        ("limit.declared", {"expr": "1/x"}),
        ("rearrange.declared", {"lhs": "a*x^2", "rhs": "b"}),
    ],
)
def test_operand_checks_reject_mathematically_different_inputs(reg, path, fields):
    plan = next(
        p
        for family in ("calculus", "algebra")
        for p in reg.notation.generation[family]
        if p.generation_path == path
    )
    assert not accepts(reg, plan.math_property, dict(variable="x", point="0"), fields)


def test_polynomial_boundaries(reg):
    assert solve("What is the degree of 8?", reg).value == 0
    assert solve("What is the degree of z^4 - z^4 + z^2?", reg).value == 2
    zero = solve("What is the degree of z^2 - z^2?", reg).answer
    assert not zero.committed and "zero polynomial" in zero.reason
    for expr in ("t^3 + 3t", "4t + 8"):
        a = solve(f"What are the critical points of {expr}?", reg).answer
        assert a.value == "EmptySet" and a.structured == {"kind": "stationary-points", "points": []}
    assert solve("What are the critical points of t^3?", reg).value == "(0, 0)"
    assert solve("What are the critical points of t^3 - 3t?", reg).value == "(-1, 2), (1, -2)"


def test_punctured_domain_and_taylor_remainder(reg):
    source = "Let g(t) = (t^2 - 9)/(t - 3). "
    assert solve(source + "What is the limit of g as t approaches 3?", reg).value == 6
    assert solve(source + "What is g(3)?", reg).answer.structured["kind"] == "undefined"
    for f, expected in [
        ("sin", "-(1/6)t^3 + t"),
        ("cos", "-(1/2)t^2 + 1"),
        ("exp", "(1/6)t^3 + (1/2)t^2 + t + 1"),
    ]:
        story = f"Let h(t) = {f}(t). "
        q = "What is the Taylor series of h around 0 to order 3?"
        assert solve(story + q, reg).value == expected + " + O(t^4)"
        assert not solve(q, reg).answer.committed


def test_branch_completeness_and_target_identity(reg):
    for variable, coefficient in (("x", "a"), ("a", "x")):
        r = solve(f"Solve a*x + 2 = b for {variable}.", reg).answer
        assert r.calculation_operation == "rearrange"
        assert r.structured["cases"] == [
            [f"{coefficient} != 0", f"(b - 2)/{coefficient}"],
            [f"{coefficient} = 0 and b - 2 = 0", "Reals"],
            [f"{coefficient} = 0 and b - 2 != 0", "EmptySet"],
        ]
    assert solve("Solve x + a = b for x.", reg).answer.calculation_operation == "solve"


@pytest.mark.parametrize(
    "text",
    [
        "What is the degree of x^2 + t^3?",
        "What is the integral of 1/x?",
        "What are the critical points of t^4 - 2t^2?",
        "What are the critical points of x-x?",
        "What is the Taylor series of exp(x) around 1 to order 3?",
        "What is the Taylor series of sin(x) around 0 to order 13?",
        "Let f(t) = t^3. What is the second derivative of f with respect to z?",
        "Let f(x) = x^3. Let f(x) = x^2. What is the second derivative of f?",
        "What is the second derivative of f if g(x) = x^3?",
        "Let b(0) = 2 and b(n+1) = 3b(n) for every nonnegative integer n. What is b(1.5)?",
        "Let b(0) = 2 and b(n+1) = 3b(n) for every nonnegative integer n. What is b(101)?",
        "Let b(0) = 2 and b(n+1) = 3b(n) for every nonnegative integer n. What is B(3)?",
        "Let b(t) = t^2. Let b(0) = 2 and b(n+1) = 3b(n) for every nonnegative integer n. What is b(3)?",
        "Let y be a function of t with y′(t) = -2y(t) and y(0) = 3. What is Y(3)?",
        "Solve a*x^2 = b for x.",
    ],
)
def test_no_invented_declaration_branch_or_extension(reg, text):
    assert not solve(text, reg).answer.committed
