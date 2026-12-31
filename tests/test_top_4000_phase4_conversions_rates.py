"""Phase 4 tests: SI & binary-1024 conversions, multipliers, and periodic rates."""

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario, generate_candidate
from rulekit.kernel.engine import solve

CURATED = Path("projects/curated")


@pytest.fixture(scope="module")
def curated():
    return load_project(CURATED)


@pytest.mark.parametrize(
    "text,expected",
    [
        # Imperative & direct SI conversions
        ("Convert 2 seconds to milliseconds.", 2000.0),
        ("Convert 3 milliseconds to nanoseconds.", 3000000.0),
        ("Convert 2 milligrams to micrograms.", 2000.0),
        ("Convert 3 liters to centiliters.", 300.0),
        ("Convert 3 liters to deciliters.", 30.0),
        ("Convert 2 megawatts to kilowatts.", 2000.0),
        # Binary-1024 computational storage conversions (single & multi-hop)
        ("Convert 2 kilobytes to bytes.", 2048.0),
        ("Convert 2 megabytes to kilobytes.", 2048.0),
        ("Convert 3 gigabytes to megabytes.", 3072.0),
        ("Convert 2 terabytes to gigabytes.", 2048.0),
        ("How many bytes are in 1 megabyte?", 1048576.0),
        ("How many megabytes are in 2 terabytes?", 2097152.0),
        # Context-bound physical & data-storage conversions
        ("The race lasted 3 seconds. How many milliseconds did the race last?", 3000.0),
        ("The motor uses 2 megawatts. How many kilowatts does the motor use?", 2000.0),
        ("The coin weighs 2 milligrams. How many micrograms does the coin weigh?", 2000.0),
        ("The bottle holds 3 liters of water. How many centiliters of water does the bottle hold?", 300.0),
        ("The bottle holds 3 liters of water. How many deciliters of water does the bottle hold?", 30.0),
        ("The drive holds 2 gigabytes. How many megabytes does the drive hold?", 2048.0),
        ("The server stores 3 terabytes. How many gigabytes does the server store?", 3072.0),
        # Multipliers (sextuple & fivefold-thousandfold)
        ("Tom has 4 apples. Mary has sextuple as many apples as Tom. How many apples does Mary have?", 24.0),
        ("Tom had 10 apples. His apples increased fivefold. How many apples does Tom have?", 50.0),
        ("Tom had 10 apples. His apples increased sixfold. How many apples does Tom have?", 60.0),
        ("Tom had 10 apples. His apples increased sevenfold. How many apples does Tom have?", 70.0),
        ("Tom had 10 apples. His apples increased eightfold. How many apples does Tom have?", 80.0),
        ("Tom had 10 apples. His apples increased ninefold. How many apples does Tom have?", 90.0),
        ("Tom had 10 apples. His apples increased hundredfold. How many apples does Tom have?", 1000.0),
        ("Tom had 10 apples. His apples increased thousandfold. How many apples does Tom have?", 10000.0),
        # Periodic rates (biannually=2x/yr, semiannually=2x/yr, fortnightly=every 2 weeks, nightly=1x/day)
        ("Tom saves 10 dollars biannually for 3 years. How many dollars does Tom save?", 60.0),
        ("Tom saves 10 dollars semiannually for 2 years. How many dollars does Tom save?", 40.0),
        ("Tom earns 50 dollars biannually for 2 years. How many dollars does Tom earn?", 200.0),
        ("Tom saves 10 dollars fortnightly for 6 weeks. How many dollars does Tom save?", 30.0),
        ("Tom earns 50 dollars fortnightly for 4 weeks. How many dollars does Tom earn?", 100.0),
        ("Tom reads 5 pages nightly for 5 days. How many pages does Tom read?", 25.0),
    ],
)
def test_phase4_conversions_multipliers_and_rates(curated, text, expected):
    res = solve(text, curated.registry)
    assert res.answer.committed and res.answer.value == pytest.approx(expected), (text, res.answer)


@pytest.mark.parametrize(
    "text",
    [
        # Indivisible week span for fortnightly must decline
        "Tom saves 10 dollars fortnightly for 5 weeks. How many dollars does Tom save?",
        # Biennial / biennially is distinct from biannually (every 2 years, not 2x/year)
        "Tom saves 10 dollars biennially for 3 years. How many dollars does Tom save?",
        # Cross-dimension conversion must decline
        "Convert 2 gigabytes to meters.",
    ],
)
def test_phase4_decline_boundaries(curated, text):
    res = solve(text, curated.registry)
    assert not res.answer.committed, (text, res.answer)


@pytest.mark.parametrize(
    "rule_id",
    [
        "arithmetic/biweekly-adverb-accumulation-over-weeks",
        "arithmetic/subannual-adverb-accumulation-over-years",
        "arithmetic/finite-event-duration",
        "arithmetic/stated-data-storage-capacity",
    ],
)
def test_phase4_new_premise_rules_generate_cleanly(curated, rule_id):
    for seed in (1, 3, 7):
        gen = generate_candidate(curated, rule_id=rule_id, seed=seed)
        assert gen.target_status == "matched", (rule_id, seed, gen)


@pytest.mark.parametrize(
    "ask_id",
    [
        "ask/how-many-measure-units-does-entity-verb",
        "ask/how-many-duration-units-did-event-last",
    ],
)
def test_phase4_new_ask_scenarios_generate_cleanly(curated, ask_id):
    cand = generate_ask_scenario(curated, ask_id=ask_id, seed=1, scenario_mode="answerable")
    assert cand.answer is not None and cand.answer.get("kind") == "number", cand
