"""A total belongs to its grammatical holder or to an identified group."""

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_candidate
from rulekit.kernel.engine import solve
from rulekit.kernel.model import GroupTotal, Quantity


COMPARISON = "Cato has twice as many envelopes as Dena."
QUESTION = "How many envelopes does Cato have?"


@pytest.mark.parametrize("modifier", ["", "combined "])
def test_named_total_is_one_holding(registry, modifier):
    result = solve(f"{COMPARISON} Dena has a {modifier}total of 3 envelopes. {QUESTION}", registry)
    assert result.value == 6
    assert not result.store.by_kind(GroupTotal)
    assert sorted((q.entity, q.value) for q in result.store.by_kind(Quantity)) == [
        ("cato", 6), ("dena", 3),
    ]
    assert not result.deficiencies()


@pytest.mark.parametrize("subject", ["The pair has", "They have", "Together they have"])
def test_identified_pair_carries_its_reference_into_the_sum(registry, subject):
    result = solve(f"{COMPARISON} {subject} a total of 3 envelopes. {QUESTION}", registry)
    assert result.value == 2
    total, = result.store.by_kind(GroupTotal)
    assert total.members == ("cato", "dena")
    assert any(u.features.get("referent_group") == total.members for u in result.premises[1].units)
    assert any(o.source == "total-participants" and o.outcome == "bound"
               for o in result.log.journal.observations)
    assert not result.deficiencies() and result.store.clean


@pytest.mark.parametrize("subject", ["They have", "The pair has"])
@pytest.mark.parametrize("opening, following", [
    ("", ""),
    ("", COMPARISON),
    ("Cato has twice as many books as Dena.", ""),
    (f"{COMPARISON} Mary has twice as many envelopes as John.", ""),
    (f"{COMPARISON} Mary owns 2 books.", ""),
])
def test_no_guessing_the_members_of_a_total(registry, subject, opening, following):
    result = solve(f"{opening} {subject} a total of 3 envelopes. {following} {QUESTION}", registry)
    assert not result.answer.committed
    assert not result.store.by_kind(GroupTotal)


@pytest.mark.parametrize("phrase", [
    "Total of 3 envelopes.",
    "They do not have a total of 3 envelopes.",
    "The pair has a total of 3 red envelopes.",
    "They have a total of 3 envelopes each.",
    "Cato or Dena have a total of 3 envelopes.",
])
def test_total_requires_a_complete_shared_count(registry, phrase):
    result = solve(f"{COMPARISON} {phrase} {QUESTION}", registry)
    assert not result.store.by_kind(GroupTotal)
    assert not result.answer.committed


@pytest.mark.parametrize("names, members, expected", [
    ("Dena and Cato", ("dena", "cato"), 2),
    ("Cato and Mary", ("cato", "mary"), None),
    ("Cato, Dena and Mary", ("cato", "dena", "mary"), None),
])
def test_named_members_only_supply_their_own_sum(registry, names, members, expected):
    result = solve(f"{names} have a total of 3 envelopes. {COMPARISON} {QUESTION}", registry)
    assert result.value == expected
    total, = result.store.by_kind(GroupTotal)
    assert total.members == members


def test_same_members_conflict_even_in_different_orders(registry):
    result = solve("Cato and Dena have a total of 8 books. "
                   "Dena and Cato have a total of 9 books.", registry)
    assert not result.store.clean
    assert not result.store.by_kind(GroupTotal)


def test_pair_total_accepts_an_offset_in_a_different_domain(registry):
    result = solve("Cato has 2 more apples than Dena. The pair has a total of 8 apples. "
                   "How many apples does Dena have?", registry)
    assert result.value == 3


@pytest.mark.parametrize("rule", [
    "group-total-of", "pronominal-group-total-of",
    "coordinated-group-total-of", "individual-total-of",
])
def test_holding_total_generation_preserves_the_holder(rule):
    project = load_project(Path("projects/curated"))
    for seed in (0, 1, 6):
        candidate = generate_candidate(
            project, rule_id=f"arithmetic/{rule}", seed=seed, generation_mode="strict",
        )
        assert candidate.target_status == "matched" and candidate.clean_reading
        assert not candidate.deficiencies and not candidate.collisions
        totals = [f["fields"] for f in candidate.facts if f["type"] == "GroupTotal"]
        counts = [f["fields"] for f in candidate.facts if f["type"] == "Quantity"]
        if rule == "individual-total-of":
            assert not totals and len(counts) == 1
            continue
        total, = totals
        assert len(set(total["members"])) == 2
        if rule != "coordinated-group-total-of":
            assert {q["entity"] for q in counts} == set(total["members"])
            assert all(q["value"] > 0 and float(q["value"]).is_integer() for q in counts)
            assert sum(q["value"] for q in counts) == total["value"]
