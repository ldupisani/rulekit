"""Phase 4 tests: coin/mass/time conversions, periodic rates, metric decreases, and math asks."""
from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario, generate_candidate
from rulekit.kernel.engine import solve

CURATED = Path("projects/curated")


@pytest.fixture(scope="module")
def curated_proj():
    return load_project(CURATED)


@pytest.fixture(scope="module")
def curated_reg(curated_proj):
    return curated_proj.registry


@pytest.mark.parametrize(
    "text,expected",
    [
        # Coin conversions
        ("Tom has 3 dimes. How many cents does Tom have?", 30.0),
        ("Tom has 4 nickels. How many cents does Tom have?", 20.0),
        ("Tom has 15 pennies. How many cents does Tom have?", 15.0),
        # Mass conversion (ton -> pound, mass sub-sense)
        ("Tom bought 2 tons of sand. How many pounds of sand did Tom buy?", 4000.0),
        # Calendar-duration conversions
        ("Tom waited 3 decades. How many years did Tom wait?", 30.0),
        ("Tom waited 2 centuries. How many years did Tom wait?", 200.0),
        # Multiplicative scaling
        ("Tom had 5 stamps. He quadrupled his stamps. How many stamps does Tom have?", 20.0),
        # Periodic frequency & currency rates
        ("Tom earns 8 dollars hourly for 5 hours. How many dollars does Tom earn?", 40.0),
        ("Tom saves 1000 dollars annually for 3 years. How many dollars does Tom save?", 3000.0),
        ("Tom earns 8 dollars an hour for 5 hours. How many dollars does Tom earn?", 40.0),
        # Possessed metric decreases (intransitive + transitive)
        ("Tom had 100 dollars. His balance decreased by 20 dollars. How many dollars does Tom have?", 80.0),
        ("Tom had 100 dollars. He decreased his balance by 20 dollars. How many dollars does Tom have?", 80.0),
        ("Tom had 100 dollars. He reduced his balance by 15 dollars. How many dollars does Tom have?", 85.0),
        # Inline math asks: sum & multiplied by
        ("What is the sum of 4, 5, and 6?", 15.0),
        ("What is 6 multiplied by 4?", 24.0),
    ],
)
def test_phase4_conversions_rates_and_math(curated_reg, text: str, expected: float) -> None:
    res = solve(text, curated_reg)
    assert res.answer.committed, f"Expected {expected}, got decline: {res.answer} (defs={res.deficiencies()})"
    assert res.answer.value == pytest.approx(expected), f"Expected {expected}, got {res.answer}"


@pytest.mark.parametrize(
    "text",
    [
        # Physical coin counts must never be synthesized from currency totals or other coins
        ("Tom has 12 dollars. How many nickels does Tom have?"),
        ("Tom has 3 dimes. How many nickels does Tom have?"),
        # Strict sub-sense boundary: currency pounds must never convert to tons or ounces
        ("Tom has 3 pounds. How many ounces does Tom have?"),
        ("Tom paid 4000 pounds. How many tons did Tom pay?"),
        # Human review boundaries preserved
        ("Mary is quadruple as old as Tom. Tom is 5 years old. How old is Mary?"),
        ("Mary has quadruple as many apples as Tom. Tom has 5 apples. How many apples does Mary have?"),
        # Uncounted decrease still declines (never stale 100)
        ("Tom had 100 dollars. Tom's balance decreased. How many dollars does Tom have?"),
    ],
)
def test_phase4_decline_boundaries(curated_reg, text: str) -> None:
    res = solve(text, curated_reg)
    assert not res.answer.committed, f"Unexpected commit {res.answer} for: {text}"


def test_phase4_new_rules_clean_generation(curated_proj) -> None:
    for rule_id in (
        "arithmetic/currency-rate-over-explicit-duration",
        "arithmetic/periodic-adverb-rate-over-duration",
        "arithmetic/periodic-adverb-accumulation-rate",
        "arithmetic/possessed-metric-decrease",
        "arithmetic/actor-metric-decrease",
    ):
        for seed in (1, 17, 29):
            cand = generate_candidate(curated_proj, rule_id=rule_id, seed=seed)
            assert cand.target_status == "matched" and cand.clean_reading and not cand.deficiencies, (rule_id, cand)
    for seed in (1, 17, 29):
        scen = generate_ask_scenario(
            curated_proj,
            ask_id="ask/arith-multiplied-by",
            seed=seed,
            scenario_mode="ask_only",
        )
        assert scen.answer["kind"] == "number" and scen.answer["value"] is not None, scen
