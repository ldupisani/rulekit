"""Phase 5 & end-to-end Top-4000 English usage tests.

Covers collective count nouns (trio/quartet/quintet/octet), regular polygon and
equilateral triangle perimeters, commercial adjustments (allowance/retainer/
honorarium/gratuity/markup/markdown), defective complement partitions, and
strict scenario generation for all new Phase 5 rules and asks.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation.ask_generation import generate_ask_scenario
from rulekit.generation.sample import generate_candidate
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def reg():
    return load_project(Path("projects/curated")).registry


# ---------------------------------------------------------------------------
# 5.1 Collective count nouns (trio=3, quartet=4, quintet=5, octet=8)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text,expected",
    [
        ("Mira bought a trio of apples. How many apples did Mira buy?", 3),
        ("Mira bought 2 trios of apples. How many apples did Mira buy?", 6),
        ("Mira bought a quartet of books. How many books did Mira buy?", 4),
        ("Mira bought 3 quartets of chairs. How many chairs did Mira buy?", 12),
        ("Mira has a quintet of violins. How many violins does Mira have?", 5),
        ("Mira has 2 quintets of violins. How many violins does Mira have?", 10),
        ("The hall has an octet of singers. How many singers are in the hall?", 8),
        ("The hall has 2 octets of singers. How many singers are in the hall?", 16),
        # Composes cleanly with subsequent events
        ("Mira bought 2 trios of apples. Mira ate 2 apples. How many apples does Mira have?", 4),
        # Negative controls: wrong entity / vague collectives must decline
        ("Mira bought a trio of apples. How many apples did Nora buy?", None),
        ("Mira had 10 coins. Mira found a handful of coins. How many coins does Mira have?", None),
        ("Mira has 10 books. Mira found a multitude of books. How many books does Mira have?", None),
    ],
)
def test_collective_count_nouns(reg, text, expected):
    res = solve(text, reg)
    assert res.value == expected, res.answer


# ---------------------------------------------------------------------------
# 5.2 Geometry: regular heptagon/nonagon/decagon & equilateral triangle
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text,expected",
    [
        ("An equilateral triangle has a side of 6 meters. What is the perimeter of the triangle?", 18),
        ("A regular heptagon has a side of 4 meters. What is the perimeter of the heptagon?", 28),
        ("A regular nonagon has a side of 4 meters. What is the perimeter of the nonagon?", 36),
        ("A regular decagon has a side of 4 meters. What is the perimeter of the decagon?", 40),
        ("A regular pentagon has a side of 5 meters. What is the perimeter of the pentagon?", 25),
        ("A regular heptagon has sides of 4 meters. What is the perimeter of the heptagon?", 28),
        # Negative controls: unqualified shapes and tense mismatches must decline
        ("A triangle has a side of 6 meters. What is the perimeter of the triangle?", None),
        ("A heptagon has a side of 4 meters. What is the perimeter of the heptagon?", None),
        ("An equilateral triangle had a side of 6 meters. What is the perimeter of the triangle?", None),
        ("A regular heptagon had a side of 4 meters. What is the perimeter of the heptagon?", None),
        ("An equilateral triangle has a side of 6 meters. What is the perimeter of the hexagon?", None),
    ],
)
def test_geometry_regular_polygons_and_equilateral_triangle(reg, text, expected):
    res = solve(text, reg)
    assert res.value == expected, res.answer


# ---------------------------------------------------------------------------
# 5.3 Commerce: allowance, retainer, honorarium, gratuity, markup, markdown
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text,expected",
    [
        ("Mira receives a 20 dollar allowance each week for 3 weeks. How many dollars does Mira receive?", 60),
        ("Mira receives a 200 dollar retainer each month for 3 months. How many dollars does Mira receive?", 600),
        ("Mira receives a 200 dollar honorarium each month for 3 months. How many dollars does Mira receive?", 600),
        ("A lamp costs 50 dollars. There is a 5 dollar markup. How much does the lamp cost?", 55),
        ("A meal costs 50 dollars. There is an 8 dollar gratuity. How much does the meal cost?", 58),
        ("Mira bought a meal for 50 dollars. There was an 8 dollar gratuity. How much did the meal cost?", 58),
        ("A lamp costs 50 dollars. Mira received a 5 dollar markdown. How much did Mira pay for the lamp?", 45),
        # Negative controls: temporal deixis, competing quotes, missing quotes
        ("Mira bought a meal for 50 dollars. There is an 8 dollar gratuity. How much did the meal cost?", None),
        ("A lamp costs 50 dollars. A coat costs 40 dollars. There is a 5 dollar markup. How much does the lamp cost?", None),
        ("There is a 5 dollar markup. How much does the lamp cost?", None),
        ("A lamp costs 50 dollars. Mira received a 5 dollar markdown. How much did Nora pay for the lamp?", None),
    ],
)
def test_commerce_adjustments_and_income_resources(reg, text, expected):
    res = solve(text, reg)
    assert res.value == expected, res.answer


# ---------------------------------------------------------------------------
# 5.4 Defect complement partitions (defective vs rotten vs color/tense)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text,expected",
    [
        ("Mira bought 10 plates. 3 of them are defective. How many good plates does Mira have?", 7),
        ("Mira has 10 plates. 3 of them are defective. How many good plates does Mira have?", 7),
        ("Mira has 10 plates. 3 plates are defective. How many good plates does Mira have?", 7),
        ("Mira has 10 plates. 3 of the plates are defective. How many good plates does Mira have?", 7),
        ("Mira has 10 apples. 3 apples are rotten. How many good apples does Mira have?", 7),
        ("Mira has 10 apples. 3 apples are rotten. How many fresh apples does Mira have?", 7),
        # Negative controls: produce-specific 'fresh', non-defect colors, tense mismatch, multiple events
        ("Mira bought 10 plates. 3 of them are defective. How many fresh plates does Mira have?", None),
        ("Mira bought 10 plates. 3 of them are blue. How many good plates does Mira have?", None),
        ("Mira bought 10 plates. 3 of them were defective. How many good plates does Mira have?", None),
        ("Mira had 10 plates. 3 of them were defective. How many good plates does Mira have?", None),
        ("Mira has 10 plates. 3 plates are rotten. How many good plates does Mira have?", None),
        ("Mira bought 10 plates. Mira sold 2 plates. 3 of them are defective. How many good plates does Mira have?", None),
        ("Mira has 10 plates. 3 plates are defective. How many good plates does Nora have?", None),
        # External event cause (storm) destroying items must not leave a stale opening count
        ("The farm had 10 barns. The storm razed 3 barns. How many barns does the farm have?", None),
        ("The farm had 10 barns. The farm razed 3 barns. How many barns does the farm have?", 7),
    ],
)
def test_defective_complement_partitions(reg, text, expected):
    res = solve(text, reg)
    assert res.value == expected, res.answer


# ---------------------------------------------------------------------------
# 5.5 Scenario generation check for new Phase 5 ask
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "rule_id",
    [
        "arithmetic/collective-partitive-acquisition-singular",
        "arithmetic/collective-partitive-acquisition-counted",
        "arithmetic/collective-partitive-holding-singular",
        "arithmetic/collective-partitive-holding-counted",
        "arithmetic/counted-item-defect-partition",
        "arithmetic/stated-regular-polygon-singular-side",
        "arithmetic/stated-equilateral-triangle-side",
        "arithmetic/existential-flat-tip",
    ],
)
def test_phase5_new_premise_rules_generate_cleanly(rule_id):
    project = load_project(Path("projects/curated"))
    for seed in (1, 3, 7):
        gen = generate_candidate(project, rule_id=rule_id, seed=seed)
        assert gen.target_status == "matched", (rule_id, seed, gen)


def test_triangle_perimeter_ask_generates_clean_answerable_scenario():
    project = load_project(Path("projects/curated"))
    cand = generate_ask_scenario(
        project,
        ask_id="ask/what-is-triangle-perimeter",
        seed=1,
        scenario_mode="answerable",
    )
    assert cand.answer is not None and cand.answer.get("kind") == "number", cand
    assert cand.answer.get("value", 0) > 0, cand
