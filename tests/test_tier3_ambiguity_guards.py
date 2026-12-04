"""Synthetic positive and negative boundary tests for Tier 3 ambiguity guards."""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.document import run_document
from rulekit.kernel.engine import analyze, solve


@pytest.fixture(scope="module")
def reg():
    return load_project(Path("projects/curated")).registry


def _matched_rules(sentence: str, reg) -> set[str]:
    doc = run_document([analyze(sentence, reg)], reg)
    return {r.match.rule.id for r in doc.rule_results[0]}


def test_unrealized_infinitival_goal_does_not_commit_as_actual_event(reg) -> None:
    res = solve("Alice wants to sell 9 apples. How many apples did Alice sell?", reg)
    assert not res.answer.committed


def test_flat_off_discount_requires_currency_before_explicit_object(reg) -> None:
    assert "arithmetic/discount-flat-off" not in _matched_rules(
        "Alice took 3 off the shelf.", reg
    )
    assert "arithmetic/discount-flat-off" in _matched_rules(
        "Alice gets $6 off the price.", reg
    )
    assert "arithmetic/discount-flat-off" in _matched_rules(
        "Alice gets 6 off.", reg
    )


@pytest.mark.parametrize(
    "sentence",
    [
        "Alice does not get $6 off the price.",
        "Alice did not get 20% off the bill.",
        "They do not have 10 apples in total.",
    ],
)
def test_negated_discounts_and_totals_do_not_match_positive_rules(
    reg, sentence: str
) -> None:
    matched = _matched_rules(sentence, reg)
    assert not any(
        rid.startswith(("arithmetic/discount-", "arithmetic/group-total-"))
        for rid in matched
    ), (sentence, matched)


def test_itemized_price_quote_requires_each_for_plural_but_allows_singular_one(
    reg,
) -> None:
    # Plural bare quote without 'each' or 'in total' is ambiguous and declines
    assert not _matched_rules("Items: 4 cakes costing $3.", reg)
    assert _matched_rules("Items: 4 cakes costing $3 each.", reg)
    assert _matched_rules("Items: 4 cakes costing $3 in total.", reg)
    # Singular count of 1 has no unit-vs-total ambiguity
    assert _matched_rules("Items: 1 platter of spaghetti costing $3.", reg)


def test_reflexive_comparisons_and_mismatched_age_units_decline(reg) -> None:
    assert not _matched_rules("Bob has 3 more apples than Bob.", reg)
    assert not _matched_rules("In 5 months Alice will be 10 years old.", reg)
    assert _matched_rules("In 5 years Alice will be 10 years old.", reg)
