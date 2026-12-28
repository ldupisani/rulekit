"""Check the evidence plans independently of both the solver and review archive."""

from math import sqrt
from pathlib import Path
import re

import pytest
from pydantic import ValidationError

from rulekit.data.project import load_project
from rulekit.data.schemas import ScenarioPlan, ScenarioStep
from rulekit.generation import GenerationError, generate_ask_scenario
from rulekit.generation.ask_verification import AskVerification, verify_ask
from rulekit.kernel.engine import solve
from rulekit.validation.generation_coverage import SEEDS, _question_read


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/curated"))


# Count forms, including the imperative alternative for a physical property.
# Earlier plans for the same kinds have independent tests in test_scoped_ask_plans.
FAMILIES = {
    "job-quote": 3, "formula-operands": 4,
    "evaporation": 26, "explicit-recovery": 13,
    "batch-disposal": 12, "equal-distribution": 2, "joint-application": 1, "occupant-absence": 1,
    "work-specification": 2, "work-count": 2, "carry-shortfall": 3,
    "period-definition": 7, "opening-schedule": 1,
    "payment-horizon": 8, "relative-budget": 6, "budget": 1, "allocated-expense": 1,
    "bonus-election": 1, "sale-of-output": 1, "planned-purchase": 1,
}


def _calculation(kind, text):
    """Calculate from the written operands. No plan variables or projected facts."""
    n = [int(v) for v in re.findall(r"\d+", text)]
    if kind == "job-quote":
        if "square of side" in text:
            return n[0] ** 2 * n[1]
        x, y, price = n
        return (x * y if "per square" in text else 2 * (x + y)) * price
    if kind == "formula-operands":
        if "electron" in text:
            joules = n[0] * 1.602176634e-19
            return 1e9 * 6.62607015e-34 / sqrt(2 * 9.1093837015e-31 * joules)
        return n[0] / n[1]
    if kind in {"evaporation", "explicit-recovery"}:
        return n[0] * n[1] / 100
    if kind == "batch-disposal":
        a, x, y, b, u, v = n
        return a * (y - x) / y + b * (v - u) / v
    if kind == "equal-distribution":
        people, boxes, described, bags, contents = n
        assert boxes == described
        return boxes * bags * contents / people
    if kind == "joint-application":
        return 100 - n[0] - n[1] + n[2]
    if kind == "occupant-absence":
        return (n[0] - 1) * n[1]
    if kind == "work-specification":
        return n[1] * n[2] / n[0] * (60 if "How many minutes" in text else 1)
    if kind == "work-count":
        return n[1] / n[0]
    if kind == "carry-shortfall":
        return n[0] + (n[0] - n[1])
    if kind == "period-definition":
        days = 5 if "five-day" in text else n[1]
        return n[0] * days * (3 if "twice" in text else 1)
    if kind == "opening-schedule":
        return n[0] * ((5 if "Monday to Friday" in text else 6) + n[1] / 100)
    if kind == "payment-horizon":
        price, payment, down, months = n
        return price - price * down / 100 - payment * months
    if kind == "relative-budget":
        return 2 * sum(n)
    if kind == "budget":
        return n[1] // n[0]
    if kind == "allocated-expense":
        _, first, second, receipt, spent = n
        return receipt * first / second - spent
    if kind == "bonus-election":
        return (n[0] + n[2]) / (n[1] + n[3])
    if kind == "sale-of-output":
        return n[0] * n[1] * n[2]
    if kind == "planned-purchase":
        return n[0] * n[1] - n[2]
    raise AssertionError(kind)


def _assumptions(kind, text):
    if kind == "job-quote" and " by " in text:
        return ["rectangular-costing-site", "shared-axis-length-unit"]
    return {
        "evaporation": ["aqueous-component-retention"],
        "payment-horizon": ["closed-finance-charges"],
        "carry-shortfall": ["daily-goal-with-carryover"],
    }.get(kind, [])


@pytest.mark.parametrize("kind", FAMILIES)
def test_linked_question_inputs(project, kind):
    forms = [a for a in project.registry.ask_forms
             if a.local_evidence and a.local_evidence[0].kind == kind
             and a.id not in {"ask/composite-output-counted-duration-with-extent",
                              "ask/composite-output-duration", "ask/physics-quantity-change",
                              "ask/physics-quantity-imperative", "ask/scheduled-activity-duration-enclosing-period-nominal"}]
    assert len(forms) == FAMILIES[kind]
    for ask in forms:
        values = set()
        plan = ask.generation.scenario
        for seed in (*SEEDS, 83):
            case = generate_ask_scenario(project, ask_id=ask.id, ask_form=ask.question_form,
                                         scenario_mode="answerable", seed=seed, reference_year=2026,
                                         max_attempts=1, max_search_attempts=max(1, len(plan.steps)))
            assert case.minimal and case.search_attempts == max(1, len(plan.steps))
            assert len(case.premises) == sum(not step.attachment for step in plan.steps)
            expected = _calculation(kind, case.text)
            values.add(expected)
            assert case.answer["value"] == pytest.approx(expected), case.text
            if seed != SEEDS[0]:
                continue
            result = solve(case.text, project.registry, retain_ask=True, reference_year=2026)
            selected, query, _ = result.matched_ask(project.registry)
            assert (selected.id, selected.question_form, query) == (ask.id, ask.question_form, case.query)
            assert [a.id for a in result.answer.assumptions] == _assumptions(kind, case.text)
            attached = [s.rule for s in plan.steps if s.attachment]
            if attached:
                clause, = result.question_frame.clauses
                assert [clause.reader] == attached and clause.kind == "Rate"
                assert result.assumptions and all(result.question_frame.owns(f.provenance) for f in result.facts())
                assert not solve(case.text, project.registry.without_rule(clause.reader)).answer.committed
            else:
                assert [c.kind for c in result.question_frame.clauses] == [kind]
            if case.premises:
                controls = [case.question]
            else:
                if not attached:
                    assert not result.premises and not result.facts()
                control = re.sub(r"\b(?:meters?|seconds|eV)\b", "grams", case.text, count=1)
                assert control != case.text
                controls = [control]
            check = AskVerification(kind="synthetic", source="calculated from generated operands",
                                    expected=expected, declines=controls)
            assert verify_ask(project.registry, result, case.to_json(), check) is None
        assert len(values) > 1, ask.id


@pytest.mark.parametrize("who,subject,asked,expected", [
    ("doctors", "doctors", "do the doctors", 16),
    ("doctor", "doctor", "does the doctor", 16),
    ("doctors", "doctors", "does the doctor", None),
    ("doctor", "doctors", "does the doctor", None),
    ("doctors", "doctor", "do the doctors", None),
    ("doctor", "doctor", "does the nurse", None),
])
def test_disposal_preserves_participant_scope(project, who, subject, asked, expected):
    text = (f"The {who} collected 40 pages. The {subject} confirmed that three fifths of those were useful. "
            f"How many pages {asked} have remaining after discarding useful pages?")
    result = solve(text, project.registry)
    assert result.value == expected
    assert result.answer.committed == (expected is not None)


@pytest.mark.parametrize("predicate,expected", [
    ("prints", 12), ("can print", 12), ("should print", None), ("must print", None), ("may print", None),
])
def test_obligation_does_not_supply_throughput(project, predicate, expected):
    text = (f"Sam {predicate} 30 pages every minute. "
            "How many minutes would it take Sam to print 12 books that are 30 pages each?")
    assert solve(text, project.registry).value == expected


def test_a_modal_target_requires_matching_scope(project):
    premise = "Sam should buy 8 pears every 2 days. "
    for aux, amount in [("should", 8), ("does", None), ("can", None), ("must", None)]:
        text = premise + f"How many pears {aux} Sam buy in 2 days?"
        assert solve(text, project.registry).value == amount
    assert not solve(premise + "How long will it take Sam to buy 16 pears?", project.registry).answer.committed


def test_plan_sources_and_failure_report(project):
    with pytest.raises(ValidationError):
        ScenarioPlan(question={}, self_contained=True, operands=["@width"])
    with pytest.raises(ValidationError):
        ScenarioStep(fold=["@buyer", "paid", "$5"], facts=["Quantity"], requires=["share"])
    target = "ask/mixture-component-after-solvent-removal"
    with pytest.raises(GenerationError) as exc:
        generate_ask_scenario(project, ask_id=target, seed=17, scenario_mode="answerable",
                              max_attempts=1, max_search_attempts=2,
                              locked_bindings={"component": "resin"})
    report, = exc.value.diagnostics
    assert report["used"] == report["limit"] == 2 and report["exhausted"]
    failure, = report["failures"]
    assert failure["rules"] == ["arithmetic/measured-mixture-sample", "arithmetic/mixture-component-share"]
    assert failure["stage"] == "question" and "locked" in failure["reason"]
    case = generate_ask_scenario(project, ask_id=target, seed=17, scenario_mode="answerable",
                                 locked_bindings={"component": "salt"})
    assert "brine" in case.text and "sugar" not in case.text


@pytest.mark.parametrize("target", ["ask/how-long-take-span", "ask/how-many-timeunit-take-span"])
def test_dummy_it_needs_no_invented_antecedent(project, target):
    case = generate_ask_scenario(project, ask_id=target, scenario_mode="ask_only", seed=29)
    result, selected = _question_read(project, case)
    assert selected and not result.question.deficiencies() and not result.answer.committed


@pytest.mark.parametrize("kind", [
    "bonus-election", "carry-shortfall", "equal-distribution", "payment-horizon", "planned-purchase",
])
def test_references_and_factual_support_are_independent(project, kind):
    for ask in project.registry.ask_forms:
        if not any(spec.kind == kind for spec in ask.local_evidence):
            continue
        reduced = project.registry.without_ask(ask.id)
        for seed in SEEDS:
            params = dict(ask_id=ask.id, ask_form=ask.question_form, seed=seed, reference_year=2026)
            case = generate_ask_scenario(project, scenario_mode="answerable", **params)
            assert case.question_status == dict(reader=ask.id, unresolved_references=[], answered=True)
            assert not solve(case.text, reduced).answer.committed
            premises = [p["sentence"] for p in case.premises]
            for i in range(len(premises)):
                shorter = " ".join([*premises[:i], *premises[i+1:], case.question])
                assert not solve(shorter, project.registry).answer.committed
            bare = solve(case.question, project.registry)
            assert not bare.answer.committed
            assert bare.question_status()["reader"] == ask.id
            if ask.generation.context_required:
                assert bare.question_status()["unresolved_references"]
                with pytest.raises(GenerationError):
                    generate_ask_scenario(project, scenario_mode="ask_only", **params)
            else:
                for mode in ("ask_only", "missing_evidence"):
                    unsupported = generate_ask_scenario(project, scenario_mode=mode, **params)
                    assert not unsupported.premises
                    assert unsupported.question_status == dict(
                        reader=ask.id, unresolved_references=[], answered=False)
                    result, retained = _question_read(project, unsupported)
                    assert retained and not result.deficiencies()
