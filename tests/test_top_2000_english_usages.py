"""Phase 5 tests: geometry, commerce, logic class-inclusion, and passive-agent usages."""
from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario, generate_candidate
from rulekit.kernel.engine import solve

CURATED = Path("projects/curated")
FOLIO = Path("projects/folio")


@pytest.fixture(scope="module")
def curated_proj():
    return load_project(CURATED)


@pytest.fixture(scope="module")
def curated_reg(curated_proj):
    return curated_proj.registry


@pytest.fixture(scope="module")
def folio_reg():
    return load_project(FOLIO).registry


@pytest.mark.parametrize(
    "text,expected",
    [
        # Rectangle perimeter & area preservation
        ("The plot is 5 meters by 8 meters. What is the perimeter of the plot?", 26.0),
        ("The floor is 4 yards by 7 yards. What is the perimeter of the floor?", 22.0),
        ("The plot is 5 meters by 8 meters. What is the area of the plot?", 40.0),
        # Circle diameter <-> radius
        ("A circle has a diameter of 10 inches. What is the radius of the circle?", 5.0),
        ("A circle has a radius of 5 inches. What is the diameter of the circle?", 10.0),
        ("The circle has a diameter of 12 meters. What is the radius of the circle?", 6.0),
        ("The circle has a radius of 4 centimeters. What is the diameter of the circle?", 8.0),
        # Standalone item + flat coupon
        ("A shirt costs 20 dollars. Tom used a 5 dollar coupon on the shirt. How much did Tom pay for the shirt?", 15.0),
        ("A jacket costs 45 dollars. Ana used a 10 dollar coupon on the jacket. How much did Ana pay for the jacket?", 35.0),
        # Standalone item + flat tip (word and symbol forms)
        ("Tom paid 20 dollars for a meal. Tom left a 4 dollar tip. How much did Tom pay in total?", 24.0),
        ("Tom paid 20 dollars for a meal. Tom left a $4 tip. How much did Tom pay in total?", 24.0),
        ("Ana paid 12 dollars for a sandwich. Ana left a 3 dollar tip. How much did Ana pay in total?", 15.0),
        # General acquisition summary (earned + received bonus) vs specific verb ask
        ("Tom earned 500 dollars and received a 50 dollar bonus. How many dollars did Tom get?", 550.0),
        ("Ana earned 300 dollars and received a 25 dollar bonus. How many dollars did Ana get?", 325.0),
        ("Ana earned 300 dollars and received a 25 dollar bonus. How many dollars did Ana receive?", 25.0),
    ],
)
def test_phase5_geometry_and_commerce(curated_reg, text: str, expected: float) -> None:
    res = solve(text, curated_reg)
    assert res.answer.committed, f"Expected {expected}, got decline: {res.answer} (defs={res.deficiencies()})"
    assert res.answer.value == pytest.approx(expected), f"Expected {expected}, got {res.answer}"


@pytest.mark.parametrize(
    "text,expected_kind,expected_value",
    [
        # Direct class-inclusion yes/no/undetermined asks
        ("No bird is a mammal. Every robin is a bird. Is a robin a mammal?", "verdict", "no"),
        ("Every robin is a bird. Every bird is an animal. Is a robin an animal?", "verdict", "yes"),
        ("Every robin is a bird. Is a robin a fish?", "verdict", "undetermined"),
        ("No bird is a fish. Every sparrow is a bird. Is a sparrow a fish?", "verdict", "no"),
        # Passive-agent actor questions
        ("The bridge was designed by Mary. Who designed the bridge?", "text", "Mary"),
        ("The letter was written by Tom. Who wrote the letter?", "text", "Tom"),
    ],
)
def test_phase5_logic_and_passive_agent(
    curated_reg, text: str, expected_kind: str, expected_value: str
) -> None:
    res = solve(text, curated_reg)
    assert res.answer.kind == expected_kind, f"Expected {expected_kind}, got {res.answer}"
    assert res.answer.value == expected_value, f"Expected {expected_value!r}, got {res.answer}"


@pytest.mark.parametrize(
    "text",
    [
        # Missing premises or mismatched shapes
        ("What is the perimeter of the plot?"),
        ("What is the radius of the circle?"),
        ("The plot is 5 meters by 8 meters. What is the perimeter of the floor?"),
        ("A circle has a diameter of 10 inches. What is the perimeter of the circle?"),
        # Wrong buyer, missing item price, or coupon exceeding price
        ("A shirt costs 20 dollars. Nora has a 5 dollar coupon. How much did Tom pay for the shirt?"),
        ("A shirt costs 5 dollars. Tom has a 20 dollar coupon. How much did Tom pay for the shirt?"),
        ("Tom has a 5 dollar coupon. How much did Tom pay for the shirt?"),
        # Wrong tipper or missing meal price
        ("A meal costs 20 dollars. Nora left a 4 dollar tip. How much did Tom pay in total?"),
        ("Tom left a 4 dollar tip. How much did Tom pay in total?"),
    ],
)
def test_phase5_decline_boundaries(curated_reg, text: str) -> None:
    res = solve(text, curated_reg)
    assert not res.answer.committed, f"Unexpected commit {res.answer} for: {text}"


def test_phase5_logic_ask_isolated_from_folio(folio_reg) -> None:
    res = solve("No bird is a mammal. Every robin is a bird. Is a robin a mammal?", folio_reg)
    assert not res.answer.committed, f"FOLIO must stay isolated from packs/logic: {res.answer}"


def test_phase5_new_rules_and_asks_clean_generation(curated_proj) -> None:
    for rule_id in (
        "arithmetic/stated-circle-measure",
        "arithmetic/stated-flat-coupon",
        "arithmetic/stated-flat-tip",
    ):
        for seed in (1, 7, 19):
            cand = generate_candidate(curated_proj, rule_id=rule_id, seed=seed)
            assert cand.target_status == "matched" and cand.clean_reading and not cand.deficiencies, (rule_id, cand)
    for ask_id in (
        "ask/what-is-shape-perimeter",
        "ask/what-is-circle-measure",
        "ask/logic-is-class-a-class",
    ):
        for seed in (1, 7, 19):
            scen = generate_ask_scenario(
                curated_proj,
                ask_id=ask_id,
                seed=seed,
                scenario_mode="answerable",
            )
            assert scen.answer["committed"], (ask_id, scen)
