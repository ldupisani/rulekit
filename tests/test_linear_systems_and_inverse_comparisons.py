"""Phase 5: ratio+combined linear systems, reversible partition pipelines, and labeled-cohort dimension comparisons."""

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
        # 5A: Ratio + combined linear systems (both orderings, both targets, modal vs indicative, declines)
        (
            "Owen delivers 4 times as many parcels as letters. "
            "Owen delivers 25 letters and parcels combined. "
            "How many letters does Owen deliver?",
            5.0,
        ),
        (
            "Owen delivers 4 times as many parcels as letters. "
            "Owen delivers 25 parcels and letters combined. "
            "How many parcels does Owen deliver?",
            20.0,
        ),
        (
            "Nora needs to bake 3 times as many cookies as muffins. "
            "If she needs to bake 24 muffins and cookies combined, how many muffins does she need to bake?",
            6.0,
        ),
        (
            "Nora needs to bake 3 times as many cookies as muffins. "
            "If she needs to bake 24 muffins and cookies combined, how many muffins does she bake?",
            6.0,
        ),
        (
            "Nora needs to bake 3 times as many cookies as muffins. "
            "If she needs to bake 25 muffins and cookies combined, how many muffins does she need to bake?",
            None,
        ),
        # 5B: Reversible partition pipelines (chained VP vs standalone sentences, declines)
        (
            "A young girl pours 20 blue coins and 16 yellow coins into a bowl. "
            "She divides the total into 3 equal parts, removes some coins from each part, "
            "and doubles the rest to have 8 coins in each part now. "
            "How many coins were removed from each part?",
            8.0,
        ),
        (
            "Owen pours 15 red marbles and 9 green marbles into a jar. "
            "He divides the total into 4 equal piles. "
            "He removes some marbles from each pile. "
            "He triples the rest to have 9 marbles in each pile. "
            "How many marbles were removed from each pile?",
            3.0,
        ),
        (
            "Owen pours 10 red marbles and 8 green marbles into a jar. "
            "He divides the total into 3 equal piles. "
            "He removes some marbles from each pile. "
            "He doubles the rest to have 16 marbles in each pile. "
            "How many marbles were removed from each pile?",
            None,
        ),
        (
            "Owen pours 10 red marbles and 9 green marbles into a jar. "
            "He divides the total into 3 equal piles. "
            "He removes some marbles from each pile. "
            "He doubles the rest to have 6 marbles in each pile. "
            "How many marbles were removed from each pile?",
            None,
        ),
        # 5C: Forward & inverse percentage dimension comparisons on labeled cohorts
        (
            "Nora planted roses from two different seed packets. "
            "She found that the roses from Packet A were 25% taller than the roses from Packet B. "
            "If the roses from Packet A were 100 inches tall, how tall were the roses from Packet B?",
            80.0,
        ),
        (
            "The roses from Packet A were 25% taller than the roses from Packet B. "
            "The roses from Packet B were 80 inches tall. "
            "How tall were the roses from Packet A?",
            100.0,
        ),
        (
            "The apples from Box A were 25% lighter than the apples from Box B. "
            "If the apples from Box A were 15 pounds heavy, how heavy were the apples from Box B?",
            20.0,
        ),
        (
            "The sunflowers from Packet A were 20% heavier than the sunflowers from Packet B. "
            "If the sunflowers from Packet A were 120 inches tall, how tall were the sunflowers from Packet B?",
            None,
        ),
    ],
)
def test_linear_systems_and_inverse_comparisons(project, text, expected):
    result = solve(text, project.registry)
    if expected is None:
        assert not result.answer.committed, f"unexpected commit {result.value} for {text}"
    else:
        assert result.value == pytest.approx(expected), result.answer.reason


def test_stated_need_fulfilled_disclosure_and_ordinary_clarification(project):
    text = (
        "Nora needs to bake 3 times as many cookies as muffins. "
        "If she needs to bake 24 muffins and cookies combined, how many muffins does she bake?"
    )
    wp = solve(text, project.registry)
    assert wp.value == pytest.approx(6.0)
    assert [a.id for a in wp.answer.assumptions] == ["stated-need-fulfilled"]

    # Modal ask commits unconditionally even under ordinary reading.
    modal_q = (
        "Nora needs to bake 3 times as many cookies as muffins. "
        "If she needs to bake 24 muffins and cookies combined, how many muffins does she need to bake?"
    )
    ordinary = replace(project.registry, assumption_reading="ordinary")
    modal_res = solve(modal_q, ordinary)
    assert modal_res.value == pytest.approx(6.0)
    assert modal_res.answer.assumptions == ()

    # Indicative ask under ordinary reading declines with a clarification prompt.
    ord_res = solve(text, ordinary)
    assert not ord_res.answer.committed
    assert ord_res.answer.clarification is not None


@pytest.mark.parametrize(
    "rule_id",
    [
        "arithmetic/item-ratio-actual",
        "arithmetic/item-ratio-modal",
        "arithmetic/combined-two-items-actual",
        "arithmetic/combined-two-items-modal",
        "arithmetic/combined-container-pour",
        "arithmetic/equal-parts-division",
        "arithmetic/unknown-removal-per-part",
        "arithmetic/scale-remainder-to-target",
        "arithmetic/cohort-source-introduction",
        "arithmetic/labeled-cohort-percent-comparison",
        "arithmetic/labeled-cohort-dimension-value",
    ],
)
def test_phase5_rules_generate_cleanly(project, rule_id):
    for seed in (1, 7):
        cand = generate_candidate(project, rule_id=rule_id, seed=seed, generation_mode="strict")
        assert cand.clean_reading, f"{rule_id} seed={seed}: {cand.sentence!r} defs={cand.deficiencies}"
