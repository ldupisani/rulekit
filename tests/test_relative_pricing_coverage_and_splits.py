"""Phase 3: relative/sum-fractional pricing, coverage deductions, shared splits, and weekday prices."""

from dataclasses import replace
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_candidate
from rulekit.kernel.engine import solve

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def project():
    return load_project(REPO / "projects/curated")


@pytest.mark.parametrize(
    "text,expected",
    [
        # 3A: Service charges + proportional & flat coverage (coordinated and separate, decline on malformed)
        (
            "Owen's dog bit him. "
            "His doctor's visit cost $400 and insurance covered 75%. "
            "His dog's visit cost $140 and his pet insurance covered $70. "
            "How much did Owen pay?",
            170.0,
        ),
        (
            "Nora's procedure cost $400. Her policy covered 60%. "
            "Nora's exam cost $100. Her subsidy covered $40. "
            "How much did Nora pay?",
            220.0,
        ),
        (
            "Nora's exam cost $100 and insurance covered $150. How much did Nora pay?",
            None,
        ),
        (
            "Owen's doctor's visits $400 and insurance covered 75%. "
            "His dog's visit cost $140 and his pet insurance covered $70. "
            "How much did Owen pay?",
            None,
        ),
        # 3B: Relative & sum-fractional basket pricing (equative, comparative, verbal, declines)
        (
            "Nora bought some food for her trip: a bottle of juice, a sandwich, and a bottle of milk. "
            "The sandwich was for $6, and the juice was twice as expensive. "
            "The bottle of milk cost was 50% of the total cost of the sandwich and juice. "
            "How much did Nora pay for her food?",
            27.0,
        ),
        (
            "Nora bought some food for her trip: a bottle of juice, a sandwich, and a bottle of milk. "
            "The sandwich was for $6. The juice was twice as expensive as the sandwich. "
            "The bottle of milk cost 50% of the total cost of the sandwich and juice. "
            "How much did Nora pay for her food?",
            27.0,
        ),
        (
            "Nora bought some food for her trip: a bottle of juice, a sandwich, and a bottle of milk. "
            "The sandwich was for $6, and the juice was two times more expensive. "
            "The bottle of milk cost was 50% of the total cost of the sandwich and juice. "
            "How much did Nora pay for her food?",
            27.0,
        ),
        (
            "Nora bought some food for her trip: a bottle of juice, a sandwich, a bottle of milk, and an apple. "
            "The sandwich was for $6, and the juice was twice as expensive. "
            "The bottle of milk cost was 50% of the total cost of the sandwich and juice. "
            "How much did Nora pay for her food?",
            None,
        ),
        # 3C: Shared cost splits + sole individual expenses
        (
            "Owen throws a block party and splits the cost with 3 other people. "
            "They buy 80 pounds of burgers at $4 per pound. "
            "They also buy $40 of condiments and propane for the party. "
            "Owen also buys all the alcohol which costs $150. "
            "How much did Owen spend altogether?",
            240.0,
        ),
        (
            "Owen splits the cost among 4 people. "
            "They buy 80 pounds of burgers at $4 per pound. "
            "They also buy $40 of condiments and propane. "
            "Owen buys the alcohol that costs $150. "
            "How much did Owen spend?",
            240.0,
        ),
        # 3D: Weekday-indexed relative unit prices + venue visits
        (
            "Movie tickets cost $5 each on a Monday, twice as much on a Wednesday, "
            "and five times as much as Monday on a Saturday. "
            "If Owen goes to the movie theater on Wednesday and Saturday, how much does he spend?",
            35.0,
        ),
        (
            "Tickets cost $6 on Monday. Tickets cost twice as much on Wednesday. "
            "Tickets cost three times as much as Monday on Friday. "
            "If Clara visits the museum on Monday, Wednesday, and Friday, how much does she spend?",
            36.0,
        ),
        (
            "Tickets cost $6 on Monday. Tickets cost twice as much on Wednesday. "
            "If Clara visits the museum on Friday, how much does she spend?",
            None,
        ),
    ],
)
def test_relative_pricing_coverage_and_splits(project, text, expected):
    result = solve(text, project.registry)
    if expected is None:
        assert not result.answer.committed, f"unexpected commit {result.value} for {text}"
    else:
        assert result.value == pytest.approx(expected), result.answer.reason


def test_times_more_expensive_disclosure_and_ordinary_clarification(project):
    text = (
        "Nora bought some food for her trip: a bottle of juice, a sandwich, and a bottle of milk. "
        "The sandwich was for $6, and the juice was two times more expensive. "
        "The bottle of milk cost was 50% of the total cost of the sandwich and juice. "
        "How much did Nora pay for her food?"
    )
    wp = solve(text, project.registry)
    assert wp.value == pytest.approx(27.0)
    assert [a.id for a in wp.answer.assumptions] == ["times-more-expensive-as-multiple"]

    ordinary = replace(project.registry, assumption_reading="ordinary")
    ord_res = solve(text, ordinary)
    assert not ord_res.answer.committed
    assert ord_res.answer.clarification is not None


@pytest.mark.parametrize(
    "rule_id",
    [
        "arithmetic/covered-service-charge",
        "arithmetic/coverage-percent",
        "arithmetic/coverage-flat",
        "arithmetic/item-copular-price",
        "arithmetic/item-relative-cost-equative",
        "arithmetic/item-relative-cost-comparative",
        "arithmetic/item-verb-fraction-of-pair-cost",
        "arithmetic/cost-split-with-others",
        "arithmetic/cost-split-among-total",
        "arithmetic/sole-purchase-which-costs",
        "arithmetic/weekday-base-unit-price",
        "arithmetic/weekday-relative-price-continuation",
        "arithmetic/weekday-relative-price-standalone",
        "arithmetic/weekday-venue-visit-single",
        "arithmetic/weekday-venue-visit-list",
    ],
)
def test_phase3_rules_generate_cleanly(project, rule_id):
    for seed in (1, 7):
        cand = generate_candidate(project, rule_id=rule_id, seed=seed, generation_mode="strict")
        assert cand.clean_reading, f"{rule_id} seed={seed}: {cand.text!r} defs={cand.deficiencies}"
