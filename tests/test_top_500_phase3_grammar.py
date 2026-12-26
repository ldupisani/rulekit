"""Phase 3 Top-500 core grammar: reflexives, indefinites, concessives, temporal numerals, holding preservation."""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def curated():
    return load_project(Path("projects/curated")).registry


# 3.1 Reflexive clause-local binding
def test_phase3_reflexive_binds_cleanly_no_deficiency(curated) -> None:
    res = solve("Tom bought 4 apples for himself. How many apples did Tom buy?", curated)
    assert res.answer.kind == "number"
    assert res.answer.value == 4.0
    assert not res.deficiencies()


def test_phase3_reflexive_binds_local_subject_with_prior_entity(curated) -> None:
    res = solve("Mary has 5 apples. Tom bought 4 apples for himself. How many apples did Tom buy?", curated)
    assert res.answer.kind == "number"
    assert res.answer.value == 4.0
    assert not res.deficiencies()


@pytest.mark.parametrize(
    "text",
    [
        "I made the cake myself.",
        "Mary built the box herself.",
        "The boys carried the books themselves.",
    ],
)
def test_phase3_reflexive_declaratives_clean(curated, text: str) -> None:
    res = solve(text, curated)
    assert not res.deficiencies()


# 3.2 Indefinite pronouns: clean parse + zero bogus named-entity fold
@pytest.mark.parametrize(
    "text",
    [
        "Someone bought 5 apples.",
        "Tom did not see anyone.",
        "Everything in the box is heavy.",
        "Nobody bought 5 apples.",
        "Everyone in the room is happy.",
    ],
)
def test_phase3_indefinite_pronouns_no_refers_deficiency(curated, text: str) -> None:
    res = solve(text, curated)
    assert not res.deficiencies()


@pytest.mark.parametrize(
    "text",
    [
        "Someone bought 5 apples. How many apples did Tom buy?",
        "Nobody bought 5 apples. How many apples did Tom buy?",
        "Tom has 5 apples. Someone bought 3 apples. How many apples does Tom have?",
        "Tom has 5 apples. Nobody bought 3 apples. How many apples does Tom have?",
    ],
)
def test_phase3_indefinite_pronoun_never_binds_to_prior_entity(curated, text: str) -> None:
    from rulekit.kernel.model import Quantity

    res = solve(text, curated)
    assert res.answer.kind == "decline"
    # Never fold an indefinite pronoun into a bogus named entity or attach its count to Tom.
    assert not any(
        isinstance(f, Quantity) and (f.entity in ("someone", "nobody") or f.value == 3.0)
        for f in res.document.store.facts
    )


# 3.3 Fronted concessive clauses & bare temporal numerals
def test_phase3_fronted_concessive_binds_subject(curated) -> None:
    res = solve("Although Tom wanted 10 apples, he bought 4 apples. How many apples did Tom buy?", curated)
    assert res.answer.kind == "number"
    assert res.answer.value == 4.0
    assert not res.deficiencies()


@pytest.mark.parametrize(
    "text",
    [
        "Tom worked until 5 o'clock.",
        "Tom has lived in Rome since 2020.",
    ],
)
def test_phase3_bare_temporal_numerals_clean(curated, text: str) -> None:
    res = solve(text, curated)
    assert not res.deficiencies()


# 3.4 Non-destructive holding-preserving actions vs conservative cut decline
@pytest.mark.parametrize(
    "text,expected",
    [
        ("Tom had 10 apples. He washed 3 apples. How many apples does Tom have left?", 10.0),
        ("Tom had 10 apples. He cleaned 4 apples. How many apples does Tom have left?", 10.0),
        ("Tom had 10 apples. He checked 5 apples. How many apples does Tom have left?", 10.0),
        ("Tom had 10 apples. He washed 3 apples and ate 2 apples. How many apples does Tom have left?", 8.0),
    ],
)
def test_phase3_holding_preserving_actions(curated, text: str, expected: float) -> None:
    res = solve(text, curated)
    assert res.answer.kind == "number"
    assert res.answer.value == expected


@pytest.mark.parametrize(
    "text",
    [
        "Tom had 10 apples. He cut 3 apples. How many apples does Tom have left?",
        "Tom washed 3 apples. How many apples does Tom have?",
    ],
)
def test_phase3_holding_preserving_decline_boundaries(curated, text: str) -> None:
    res = solve(text, curated)
    assert res.answer.kind == "decline"
