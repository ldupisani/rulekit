"""Review-led subject boundary for leading GroupTotal premises.

Synthetic examples pin the general split: named/action subjects retain scoped
totals, while existential ``there`` requires an agreeing copula and emits an
unscoped holding total.
"""

import json
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import (
    GenerationError,
    generate_candidate,
    retest_candidate,
)
from rulekit.generation.reviews import review_path
from rulekit.kernel.engine import solve
from rulekit.kernel.model import GroupTotal


ROOT = Path(__file__).resolve().parents[1]
CURATED = ROOT / "projects" / "curated"
REVIEW_ID = "rev-f18095e000a9418b"
SCOPED_RULES = {
    "arithmetic/group-total-leading",
    "arithmetic/group-total-leading-marker",
}
EXISTENTIAL_RULES = {
    "arithmetic/group-total-leading-existential",
    "arithmetic/group-total-leading-marker-existential",
}
BOUNDARY_RULES = SCOPED_RULES | EXISTENTIAL_RULES


def _matches(text: str, registry) -> set[str]:
    result = solve(text, registry)
    return {
        match.match.rule.id
        for matches in result.document.rule_results.values()
        for match in matches
    }


def _totals(text: str, registry) -> list[GroupTotal]:
    return solve(text, registry).store.by_kind(GroupTotal)


def test_review_evidence_is_preserved_and_now_retests_absent() -> None:
    project = load_project(CURATED)
    history = [
        json.loads(line)
        for line in review_path(project).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    review = next(
        item for item in history if item["id"] == REVIEW_ID
    )

    assert review["sentence"] == "Altogether there drops 2 coins."
    assert review["verdict"] == "invalid"
    assert review["target_rule"] == (
        "arithmetic/group-total-leading-marker"
    )

    retest = retest_candidate(
        project,
        rule_id=review["target_rule"],
        sentence=review["sentence"],
        seed=review["seed"],
        requested_bindings=review["requested_bindings"],
    )
    assert retest.target_status == "absent"
    assert not (BOUNDARY_RULES & _matches(review["sentence"], project.registry))
    assert not any(fact["type"] == "GroupTotal" for fact in retest.facts)


@pytest.mark.parametrize(
    ("text", "rule_id", "scope", "verb"),
    [
        (
            "In total Mira sold 12 coins.",
            "arithmetic/group-total-leading",
            "mira",
            "sell",
        ),
        (
            "Together Mira sold 12 coins.",
            "arithmetic/group-total-leading-marker",
            "mira",
            "sell",
        ),
        (
            "Total blue has 40 birds.",
            "arithmetic/group-total-leading-marker",
            "blue",
            "have",
        ),
    ],
)
def test_action_and_named_group_totals_remain_scoped(
    text: str, rule_id: str, scope: str, verb: str
) -> None:
    project = load_project(CURATED)
    totals = _totals(text, project.registry)

    assert _matches(text, project.registry) & BOUNDARY_RULES == {rule_id}
    assert len(totals) == 1
    assert totals[0].scope == scope
    assert totals[0].verb == verb


@pytest.mark.parametrize(
    ("text", "rule_id", "measure", "value"),
    [
        (
            "In total there are 12 coins.",
            "arithmetic/group-total-leading-existential",
            "coin",
            12,
        ),
        (
            "Altogether there is 1 coin.",
            "arithmetic/group-total-leading-marker-existential",
            "coin",
            1,
        ),
        (
            "Combined there were 8 birds.",
            "arithmetic/group-total-leading-marker-existential",
            "bird",
            8,
        ),
    ],
)
def test_existential_group_totals_are_unscoped_holdings(
    text: str, rule_id: str, measure: str, value: float
) -> None:
    project = load_project(CURATED)
    totals = _totals(text, project.registry)

    assert _matches(text, project.registry) & BOUNDARY_RULES == {rule_id}
    assert len(totals) == 1
    assert totals[0].measure == measure
    assert totals[0].value == value
    assert totals[0].scope is None
    assert totals[0].verb == "have"


@pytest.mark.parametrize(
    "text",
    [
        "In total there is 2 coins.",
        "In total there are 1 coin.",
        "Together there drops 2 coins.",
        "Average there are 2 coins.",
    ],
)
def test_existential_total_requires_agreement_copula_and_totality_marker(
    text: str,
) -> None:
    registry = load_project(CURATED).registry

    assert not (BOUNDARY_RULES & _matches(text, registry))
    assert not _totals(text, registry)


def test_group_total_subject_rules_are_available(curated_availability) -> None:
    assert all(curated_availability[rule_id].supported for rule_id in BOUNDARY_RULES)


@pytest.mark.parametrize("rule_id", sorted(EXISTENTIAL_RULES))
def test_existential_rules_generate_agreeing_unscoped_totals(
    rule_id: str,
) -> None:
    project = load_project(CURATED)

    for seed in range(24):
        candidate = generate_candidate(project, rule_id=rule_id, seed=seed)
        assert candidate.target_status == "matched"
        assert candidate.generator_version == "g7-structural-context"
        assert candidate.requested_bindings["verb"] in {
            "is",
            "are",
            "was",
            "were",
        }
        fact = next(
            fact for fact in candidate.facts if fact["type"] == "GroupTotal"
        )
        assert "scope" not in fact["fields"]
        assert fact["fields"]["verb"] == "have"
        assert not candidate.sentence.startswith("Average ")


@pytest.mark.parametrize("rule_id", sorted(SCOPED_RULES))
def test_scoped_generator_cannot_bind_existential_there(
    rule_id: str,
) -> None:
    project = load_project(CURATED)

    with pytest.raises(GenerationError):
        generate_candidate(
            project,
            rule_id=rule_id,
            seed=91,
            max_attempts=1,
            locked_bindings={"who": "there"},
        )

    with pytest.raises(GenerationError):
        generate_candidate(
            project, rule_id=rule_id, seed=91, max_attempts=1,
            locked_bindings={"who": "they", "verb": "sold", "item": "2 coins"},
        )


@pytest.mark.parametrize("prefix", ["In total", "Together"])
def test_pending_total_cannot_supply_members(prefix, full_registry):
    text = f"{prefix} they sold 12 coins."
    assert not _totals(text, full_registry)
    result = solve(f"Mira sold 4 more coins than Leo. {text} How many coins did Mira sell?", full_registry)
    total, = result.store.by_kind(GroupTotal)
    assert total.identifies_pair("mira", "leo")
    assert result.value == 8


@pytest.mark.parametrize("clause", [
    "appreciative repaid 16 texts", "academic booked 12 sciences", "appreciative keeps 90 footballs",
    "appreciative saves 4 bears", "academic purchases 30 snacks", "student bought 12 books",
    "Mira repaid 16 texts", "Mira booked 12 sciences", "Mira purchases 30 sciences",
    "she has 12 books", "Mira keeps 3 sciences", "Mira saves 3 sciences",
])
def test_scoped_total_requires_referent_and_matching_action(clause, full_registry):
    for prefix in ("In total", "Altogether", "Combined"):
        assert not _totals(f"{prefix} {clause}.", full_registry)


@pytest.mark.parametrize("clause", [
    "Mira booked 12 rooms", "the student repaid 16 dollars", "the crew bought 10 books",
    "Mira keeps 3 books", "Mira saves 3 dollars", "the student purchases 30 snacks",
])
def test_fronted_total_neighbors(clause, full_registry):
    total, = _totals(f"In total {clause}.", full_registry)
    assert total.scope and not total.members


@pytest.mark.parametrize("tail", ["red books", "books in Paris", "books at the park",
                                  "books this week", "books on Monday", "books each"])
def test_restricted_total_cannot_supply_unqualified_pair(tail, full_registry):
    for clause in (f"In total they have 12 {tail}", f"Altogether they have 12 {tail}",
                   f"In total there are 12 {tail}"):
        result = solve(f"Dena has 4 more books than Fia. {clause}. How many books does Dena have?", full_registry)
        assert not result.answer.committed
        assert all(t.restricted for t in result.store.by_kind(GroupTotal))


@pytest.mark.parametrize("suffix", ["in Paris", "in London", "this week", "this month",
                                    "at the park", "on Monday", "that are red", "about birds", "for Leo"])
def test_ask_cannot_ignore_a_restriction(suffix, full_registry):
    for premise, ask in [
        ("Dena has 8 books.", "does Dena have"),
        ("Dena bought 8 books.", "did Dena buy"),
        ("Dena has 4 more books than Fia. In total they have 12 books.", "does Dena have"),
        ("Dena has 4 more books than Fia. They have 12 books in total.", "does Dena have"),
    ]:
        assert not solve(f"{premise} How many books {ask} {suffix}?", full_registry).answer.committed


def test_existential_perspective_must_agree_with_comparison(full_registry):
    for marker in ("Altogether", "In total"):
        text = f"Dena has 4 more books than Fia. {marker} there were 12 books."
        assert not solve(f"{text} How many books does Dena have?", full_registry).answer.committed
