"""Synthetic positive and decline boundary tests for reviewed premise rules."""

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


@pytest.mark.parametrize(
    "rule_id,good_sentence,bad_sentences",
    [
        (
            "arithmetic/container-three-axis-dimensions",
            "The tank is 4 meters long, 3 meters wide and 2 meters high.",
            [
                "Tank is 4 meters long, 3 meters wide and 2 meters high.",
                "The tank were 4 meters long, 3 meters wide and 2 meters high.",
            ],
        ),
        (
            "arithmetic/partial-ordinal-section",
            "The woman listens to 5 minutes of the first track of the series.",
            [
                "The woman listens to 5 minutes of first tracks of series.",
                "The woman listens to 5 minutes of the first track of series.",
                "The woman listen to 5 minutes of the first track of the series.",
            ],
        ),
        (
            "arithmetic/measured-resource-removal-length-counted-purpose",
            "The tailor uses 12 yards of ribbon for 4 dresses.",
            [
                "The tailor use 12 yards of ribbon for 4 dresses.",
                "The tailor uses 12 yards of food for 4 cakes.",
            ],
        ),
        (
            "arithmetic/budget-allocation-opening",
            "Aven has a budget of $120.",
            [
                "Aven owns a budget of $120.",
                "Aven has budget of $120.",
                "Aven have a budget of $120.",
            ],
        ),
        (
            "arithmetic/itemized-payer-groups-with-members",
            "Three teams of 4 players each purchased the following:",
            [
                "Three teams of 4 players each purchased following:",
                "Three shops of 4 visitors each purchased the following:",
            ],
        ),
        (
            "arithmetic/collected-components-each-each",
            "Aven collected 3 cars with 4 wheels each and 2 bicycles with 2 wheels each.",
            [
                "Aven paints 3 sisters with 4 pieces each and 2 sparrows with 5 blades each.",
                "Aven collected 3 beetles with 4 wheels each and 2 crabs with 2 blades each.",
            ],
        ),
        (
            "arithmetic/shared-stock-mixed-roster",
            "The teacher shared them with her 3 friends and her sister, Aven.",
            [
                "The monkey shared them with its 3 owners and its lady, Aven.",
                "The teacher shared them with her 3 friends and her lady, Aven.",
            ],
        ),
        (
            "arithmetic/mixture-proportional-withdrawal",
            "The baker removes 4 quarts of brine from the jar.",
            [
                "The iguana removes 4 quarts of brine from the jar.",
                "The baker removes 4 quarts of brine in the jar.",
            ],
        ),
        (
            "arithmetic/budget-purpose-fraction-money",
            "Aven paid two thirds of the balance for rent.",
            [
                "Aven paid eighteen thirds of the balance for rent.",
                "Aven paid two thirds of balance for rent.",
            ],
        ),
    ],
)
def test_reviewed_premise_rules_accept_valid_and_reject_defective_surfaces(
    reg, rule_id, good_sentence, bad_sentences
):
    assert rule_id in _matched_rules(good_sentence, reg), good_sentence
    for bad in bad_sentences:
        assert rule_id not in _matched_rules(bad, reg), (rule_id, bad)


def test_budget_allocation_proper_fraction_and_referential_money_solve(reg):
    valid = (
        "Aven has a budget of $90. "
        "Aven spent a third of the money on food and the rest on rent. "
        "How much did Aven spend on rent?"
    )
    assert solve(valid, reg).value == 60
    improper = valid.replace("a third", "four thirds")
    assert not solve(improper, reg).answer.committed
    bare_money = valid.replace("of the money", "of money")
    assert not solve(bare_money, reg).answer.committed
