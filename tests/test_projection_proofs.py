"""Evidence, assumptions and independent replay for quantitative projections."""
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction

import pytest

from rulekit.data.project import load_project
from rulekit.generation.ask_generation import _answer_json
from rulekit.generation.ask_verification import AskVerification, verified_ask_review
from rulekit.generation.proof_checks import proof_issue, proof_record, requires_projection
from rulekit.generation.reviews import replay_ask_review
from rulekit.kernel.engine import solve
from rulekit.kernel.evaluate import ArithmeticLog
from rulekit.kernel.rate_calculation import apply_ratio, convert_units
from rulekit.kernel.resource_equations import resource_residual
from rulekit.numeric import ExactNumber, exact_value
from rulekit.server.api import _semantic_json


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


RATE = (
    "Nora earns $40 a day and works for 5 hours. "
    "Nora has the option of working hard to make a bonus of an additional $16 a day, "
    "but the work results in a 2-hour longer workday. "
)
ELECTION = "How much does Nora earn per hour if she decides to earn the bonus?"
SHARE = (
    "6 children collected 4 boxes of apples. 4 boxes each had 3 bags, with each bag having 5 apples. "
)
POLICY = "How many apples would each child get if they divide them equally among themselves?"
PLAN = (
    "Mira works for $10 an hour and 15 hours a week. It's been a week since she started working. "
    "She saved all her money because she wants to purchase a desk for $100. "
)
PURCHASE = "How much money will she have left after she purchases the desk?"


def projection(project, text, expected):
    result = solve(text, project.registry, retain_ask=True, tracing=False)
    assert result.answer.exact_value == expected
    assert result.value == float(Fraction(expected))
    record = proof_record(result.answer)
    assert record == _answer_json(result.answer)[0]["proof"]
    ask, query, _ = result.matched_ask(project.registry)
    assert proof_issue(result, dict(target_ask=ask.id, query=query, answer=dict(proof=record))) is None
    return result, {s["rule"]: s["conclusion"] for s in record}


@pytest.mark.parametrize("pronoun", ["he", "she"])
def test_unchanged_hourly_rate_requires_both_adjustments(project, pronoun):
    result, steps = projection(project, RATE + ELECTION.replace("she", pronoun), "8")
    assert steps["adjusted-compensation"]["value"] == 56
    assert steps["adjusted-duration"]["value"] == 7
    assert steps["adjusted-unit-rate"]["per"] == "hour"
    condition = steps["work-adjustment"]
    assert condition["reference_same"] == "Nora"
    assert (condition["role"], condition["status"]) == ("goal", "intended")
    assert condition["question"] == 2
    assert all(f.provenance.sentence < 2 for s in result.answer.proof.steps for f in s.evidence)
    _, changed = projection(project, RATE.replace("$16", "$12") + ELECTION, "52/7")
    assert changed["adjusted-unit-rate"]["value_exact"] == "52/7"


def test_explicit_extra_work_does_not_invent_an_election(project):
    text = ("Nora earns $48 a day and works for 6 hours. She earns an extra $12 a day and works "
            "2 hours longer. How much does Nora earn per hour with the bonus?")
    _, steps = projection(project, text, "15/2")
    assert "clause" not in steps["work-adjustment"]


@pytest.mark.parametrize("phrase, scope, assumption, expected", [
    ("4 boxes each had 3 bags", "distributive", "", "10"),
    ("4 boxes had 3 bags", "distributive", "uniform-outer-contents", "10"),
    ("4 boxes had 3 bags in total", "collective", "", "5/2"),
])
def test_population_and_collection_are_distinct_occurrences(project, phrase, scope, assumption, expected):
    text = SHARE.replace("4 boxes each had 3 bags", phrase) + POLICY
    result, steps = projection(project, text, expected)
    facts = proof_record(result.answer)[-1]["facts"]
    assert [(f["sentence"], f["kind"]) for f in facts[:2]] == [
        (0, "nested-population"), (0, "nested-total")]
    assert facts[0]["position"] != facts[1]["position"]
    assert steps["inner-containers"]["scope"] == scope
    assert steps["inner-containers"]["assumption"] == assumption
    policy = steps["sharing-policy"]
    assert policy["reference_group"] == policy["reference_self"] == "6 children"
    assert policy["reference_again"] == "apples"
    assert policy["role"] == "policy" and policy["status"] == "hypothetical"


def test_partition_remainder_uses_total_and_counted_partition(project):
    text = ("A group of 8 workers collected 7 boxes of apples. 3 boxes each had 4 baskets, "
            "with each basket having 6 apples, while the remaining boxes each had 2 baskets, "
            "with each basket having 5 apples. How many apples would each worker get if "
            "they divide them equally amongst themselves?")
    result, steps = projection(project, text, "14")
    assert steps["partition-coverage"]["remainder"] == 4
    assert steps["collection-contents"]["value"] == 112
    parts = [s for s in proof_record(result.answer) if s["rule"] == "inner-containers"]
    assert [s["conclusion"]["value"] for s in parts] == [12, 8]
    assert parts[-1]["sources"] == [0, 1, 1]


@pytest.mark.parametrize("period, weeks, expected", [("week", 1, "50"), ("month", 4, "500")])
def test_retained_earnings_and_hypothetical_purchase(project, period, weeks, expected):
    result, steps = projection(project, PLAN.replace("a week since", f"a {period} since") + PURCHASE, expected)
    span = steps["elapsed-work-periods"]
    assert span["value"] == weeks
    assert span["assumption"] == ("undated-work-budget-weeks" if weeks == 4 else "")
    assert steps["retained-earnings"]["value"] == weeks * 150
    event = steps["planned-purchase"]
    assert event["role"] == "event" and event["status"] == "hypothetical"
    assert event["item"] == "desk" and event["reference_actor"] == "Mira"
    assert event["currency"] == "dollar"
    assert all(f.provenance.sentence != event["question"] for f in result.answer.proof.steps[-1].evidence)


def test_stated_holding_does_not_require_a_schedule(project):
    text = "Lena has $150. A desk costs $40. How much money will Lena have left after she purchases a desk?"
    result = solve(text, project.registry, retain_ask=True)
    assert result.value == 110
    assert not requires_projection(result.matched_ask(project.registry)[1], result.store.facts)


@pytest.mark.parametrize("text, expected", [(RATE + ELECTION, "8"), (SHARE + POLICY, "10"),
                                            (PLAN + PURCHASE, "50")])
def test_designer_cross_links_projections_to_observed_facts(project, text, expected):
    result, _ = projection(project, text, expected)
    semantic = _semantic_json(result, result.matched_ask(project.registry))
    proof = semantic["proof"]
    assert proof["query"]["kind"] == "quantitative-projection"
    assert proof["steps"][-1]["conclusion"]["fields"]["value_exact"] == expected
    ids = {f["id"] for s in proof["steps"] for f in s["evidence"]}
    assert None not in ids and ids <= {f["id"] for f in semantic["facts"]}


@pytest.mark.parametrize("text", [
    RATE.replace("Nora has", "Mira has") + ELECTION,
    RATE + ELECTION.replace("Nora", "Mira"),
    SHARE.replace("4 boxes each", "3 boxes each") + POLICY,
    SHARE.replace("3 bags", "3 bags in total") + POLICY,
    PLAN + PURCHASE.replace("desk", "chair"),
    PLAN + PURCHASE.replace("she purchases", "Nora purchases"),
])
def test_scope_conflicts_have_no_positive_trace(project, text):
    result = solve(text, project.registry)
    assert not result.answer.committed
    assert not result.answer.proof or result.answer.proof.query.kind != "quantitative-projection"


def test_exact_resource_and_rate_operands_survive_intermediate_steps(project):
    log = ArithmeticLog()
    deposit = apply_ratio(4, 7, 9, log, source="deposit")
    balance = resource_residual([9], [deposit, 2], log, source="balance")
    assert exact_value(balance) == "13/7"
    assert log.entries[-1].env["allocated_0"].ratio == Fraction(36, 7)
    third = ExactNumber(Fraction(1, 3))
    assert exact_value(apply_ratio(third, 1, 3, log, source="pay")) == "1"
    assert exact_value(convert_units(third, "hour", "minute", project.registry, log, source="time")) == "20"
    count = len(log.entries)
    unlogged = convert_units(third, "hour", "minute", project.registry, log, source="time", record=False)
    assert exact_value(unlogged) == "20" and len(log.entries) == count
    assert exact_value(resource_residual([1], [0.1], log, source="approximate")) is None


def test_same_answer_with_missing_or_changed_evidence_fails_replay(project):
    check = AskVerification(kind="synthetic", expected=10, expected_exact="10", expected_assumptions=[],
                            source="Four groups of three bags of five apples, shared six ways.")
    draft = verified_ask_review(project, "ask/nested-equal-distribution-pronoun",
                                SHARE + POLICY, POLICY, check)
    original = draft.model_dump(mode="json")
    assert replay_ask_review(project, original)["status"] == "current"
    for issue, mutate in [
        ("awaiting_proof", lambda a: a.pop("proof")),
        ("incomplete", lambda a: a["proof"].pop(-2)),
        ("incomplete", lambda a: a["proof"][0]["facts"].clear()),
        ("changed", lambda a: a["proof"][0]["facts"][0].update(kind="nested-total")),
        ("changed", lambda a: a["proof"][-2]["conclusion"].update(status="asserted")),
        ("changed", lambda a: a["proof"][-2]["conclusion"].update(reference_group="other")),
        ("changed", lambda a: a["proof"][-1]["conclusion"].update(value_exact="9")),
    ]:
        altered = deepcopy(original)
        mutate(altered["ask_scenario"]["answer"])
        replay = replay_ask_review(project, altered)
        assert replay["status"] == "regressed" and replay["proof_status"] == issue


def test_live_trace_must_cite_the_actual_occurrence(project):
    result, _ = projection(project, RATE + ELECTION, "8")
    proof = result.answer.proof
    scenario = dict(target_ask=dict(proof.query.fields)["ask"],
                    query=result.matched_ask(project.registry)[1])
    first = proof.steps[0]
    clone = replace(first.evidence[0])
    result.answer.proof = replace(proof, steps=(replace(first, evidence=(clone,)), *proof.steps[1:]))
    assert proof_issue(result, scenario) == "incomplete"
