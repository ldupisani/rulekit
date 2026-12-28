"""Phase 5 end-to-end Top-5000 English usages tests: collectives, geometry, defect partitions, and commerce."""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario, generate_candidate
from rulekit.kernel.engine import solve

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def curated():
    return load_project(ROOT / "projects/curated")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # 5.1 Collectives (duo=2, dyad=2, tetrad=4, ream=500; quire stays declined!)
        ("Ciro bought a duo of apples. How many apples did Ciro buy?", 2.0),
        ("Ciro bought 3 duos of apples. How many apples did Ciro buy?", 6.0),
        ("Ciro has a dyad of coins. How many coins does Ciro have?", 2.0),
        ("Ciro has a tetrad of chairs. How many chairs does Ciro have?", 4.0),
        ("Ciro bought a ream of sheets. How many sheets did Ciro buy?", 500.0),
        ("Ciro bought 2 reams of sheets. How many sheets did Ciro buy?", 1000.0),
        # 5.2 Geometry (dodecagon=12, rhombus=4, square=4)
        ("A regular dodecagon has a side of 4 meters. What is the perimeter of the dodecagon?", 48.0),
        ("A rhombus has a side of 5 meters. What is the perimeter of the rhombus?", 20.0),
        ("A square has a side of 5 meters. What is the perimeter of the square?", 20.0),
        ("A rhombus has side length 5 meters. What is its perimeter?", 20.0),
        ("A square has side length 6 meters. What is its perimeter?", 24.0),
        # 5.3 Defect & spoilage complement partitions
        ("Ciro bought 10 plates. 3 of them are faulty. How many good plates does Ciro have?", 7.0),
        ("Ciro bought 10 plates. 3 of them are flawed. How many good plates does Ciro have?", 7.0),
        ("Ciro bought 10 apples. 3 of them are spoiled. How many fresh apples does Ciro have?", 7.0),
        ("Ciro bought 10 loaves. 3 of them are moldy. How many good loaves does Ciro have?", 7.0),
        ("Ciro bought 10 bagels. 3 of them are stale. How many fresh bagels does Ciro have?", 7.0),
        ("Ciro bought 10 mugs. 3 of them are cracked. How many intact mugs does Ciro have?", 7.0),
        ("Ciro bought 10 bowls. 3 of them are chipped. How many undamaged bowls does Ciro have?", 7.0),
        ("Ciro bought 10 cartons. 3 of them are expired. How many good cartons does Ciro have?", 7.0),
        ("Ciro bought 10 cartons. 3 cartons are expired. How many good cartons does Ciro have?", 7.0),
        ("Ciro bought 10 batteries. 3 of them are unusable. How many good batteries does Ciro have?", 7.0),
        # 5.4 Commercial adjustments (copay, toll, payout, bounty, downpayment, sponsor)
        ("The visit costs 50 dollars. There is a 15 dollar copay. How much does the visit cost?", 65.0),
        ("The trip costs 50 dollars. There is a 5 dollar toll. How much does the trip cost?", 55.0),
        ("Ciro had 100 dollars. Ciro received a 20 dollar payout. How many dollars does Ciro have?", 120.0),
        ("Ciro had 100 dollars. Ciro received a 20 dollar bounty. How many dollars does Ciro have?", 120.0),
        ("The bike costs 100 dollars. Ciro paid a 20 dollar downpayment. How much does Ciro still owe?", 80.0),
        ("Ciro had 100 dollars. Nora sponsored Ciro with 20 dollars. How many dollars does Ciro have?", 120.0),
        ("Ciro had 100 dollars. Nora bankrolled Ciro with 50 dollars. How many dollars does Ciro have?", 150.0),
    ],
)
def test_phase5_collectives_geometry_defects_and_commerce(curated, text, expected):
    res = solve(text, curated.registry)
    assert res.answer.committed, (text, res.answer.reason)
    assert abs(float(res.answer.value) - expected) < 1e-6, (text, res.answer.value, expected)


@pytest.mark.parametrize(
    "text",
    [
        # Ambiguous paper collective (24 vs 25 sheets) MUST remain declined
        "Ciro bought a quire of sheets. How many sheets did Ciro buy?",
        "Ciro bought 2 quires of sheets. How many sheets did Ciro buy?",
        # Non-equilateral shapes MUST NOT compute 4*side
        "A rectangle has a side of 5 meters. What is the perimeter of the rectangle?",
        "A parallelogram has a side of 5 meters. What is the perimeter of the parallelogram?",
        "A trapezoid has a side of 5 meters. What is the perimeter of the trapezoid?",
        # Competing shapes MUST decline anaphoric 'its perimeter'
        "A rhombus has a side of 5 meters. A square has a side of 4 meters. What is its perimeter?",
        # Non-defect color subset MUST NOT answer 'good' complement
        "Ciro bought 10 plates. 3 of them are blue. How many good plates does Ciro have?",
        # Definite singular price MUST NOT generalize to plural unit price
        "The mug costs 5 dollars. Nora bought 6 mugs. How much did Nora pay in all?",
        # Uncounted price mutation MUST invalidate definite-item-cost
        "The shirt cost 50 dollars. The price rocketed. How much does the shirt cost?",
        "The shirt costs 50 dollars. The price rockets. How much does the shirt cost?",
        # Downpayment exceeding item cost or wrong borrower MUST decline
        "The bike costs 100 dollars. Ciro paid a 120 dollar downpayment. How much does Ciro still owe?",
        "The bike costs 100 dollars. Ciro paid a 20 dollar downpayment. How much does Nora still owe?",
    ],
)
def test_phase5_precision_decline_boundaries(curated, text):
    res = solve(text, curated.registry)
    assert not res.answer.committed, (text, res.answer.value, res.answer.reason)


@pytest.mark.parametrize(
    "rule_id",
    [
        "arithmetic/stated-inherently-equilateral-polygon-side",
        "arithmetic/stated-inherently-equilateral-polygon-side-length",
        "arithmetic/definite-item-cost",
        "arithmetic/financial-sponsorship-transfer",
    ],
)
def test_phase5_new_premise_rules_generate_cleanly(curated, rule_id):
    for seed in range(1, 4):
        cand = generate_candidate(curated, rule_id=rule_id, seed=seed)
        assert not cand.deficiencies, (rule_id, seed, cand.sentence, cand.deficiencies)
        assert not cand.collisions, (rule_id, seed, cand.sentence, cand.collisions)


@pytest.mark.parametrize(
    "ask_id",
    [
        "ask/what-is-equilateral-quadrilateral-perimeter",
        "ask/what-is-its-polygon-perimeter",
    ],
)
def test_phase5_new_asks_generate_cleanly(curated, ask_id):
    for seed in range(1, 4):
        cand = generate_ask_scenario(curated, ask_id=ask_id, seed=seed, scenario_mode="answerable")
        assert cand.answer["committed"], (ask_id, seed, cand.text, cand.answer)
