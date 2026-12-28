"""Phase 4 binary-1024/SI unit conversions, multipliers, periodic rates, and distributive 'apiece' tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def curated_reg():
    return load_project(ROOT / "projects/curated").registry


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Binary-1024 byte & bit conversions (direct & narrative)
        ("Convert 2 bytes to bits.", 16.0),
        ("Convert 2 kilobytes to bytes.", 2048.0),
        ("Convert 2 petabytes to terabytes.", 2048.0),
        ("Convert 2 exabytes to petabytes.", 2048.0),
        ("Convert 2 kilobits to bits.", 2048.0),
        ("Convert 2 megabits to kilobits.", 2048.0),
        ("Convert 2 gigabits to megabits.", 2048.0),
        ("Convert 2 terabits to gigabits.", 2048.0),
        ("The code uses 2 bytes. How many bits does the code use?", 16.0),
        ("The file is 2 kilobytes. How many bytes is the file?", 2048.0),
        ("The server holds 2 petabytes. How many terabytes does the server hold?", 2048.0),
        ("The center holds 2 exabytes. How many petabytes does the center hold?", 2048.0),
        ("The packet is 2 kilobits. How many bits is the packet?", 2048.0),
        # SI sub-multiples & physical unit conversions (direct & narrative)
        ("Convert 2 meters to nanometers.", 2000000000.0),
        ("Convert 2 volts to millivolts.", 2000.0),
        ("Convert 2 amps to milliamps.", 2000.0),
        ("Convert 2 kilopascals to pascals.", 2000.0),
        ("The delay was 2 milliseconds. How many microseconds was the delay?", 2000.0),
        ("The strand is 2 micrometers wide. How many nanometers wide is the strand?", 2000.0),
        ("The grain weighs 2 micrograms. How many nanograms does the grain weigh?", 2000.0),
        ("The plant makes 2 gigawatts. How many megawatts does the plant make?", 2000.0),
        ("The grid uses 2 terawatts. How many gigawatts does the grid use?", 2000.0),
        ("The bulb uses 2 watts. How many milliwatts does the bulb use?", 2000.0),
        ("The tone is 2 kilohertz. How many hertz is the tone?", 2000.0),
        ("The radio runs at 2 megahertz. How many kilohertz does the radio run at?", 2000.0),
        ("The clock runs at 2 gigahertz. How many megahertz does the clock run at?", 2000.0),
        ("The line carries 2 kilovolts. How many volts does the line carry?", 2000.0),
        ("The cell gives 2 volts. How many millivolts does the cell give?", 2000.0),
        ("The wire carries 2 amps. How many milliamps does the wire carry?", 2000.0),
        ("The gauge reads 2 kilopascals. How many pascals does the gauge read?", 2000.0),
        ("The motor used 2 kilojoules. How many joules did the motor use?", 2000.0),
        ("The bag weighs 2 pounds. How many ounces does the bag weigh?", 32.0),
        # Zero synonyms & multipliers
        ("Ciro has nought apples. How many apples does Ciro have?", 0.0),
        ("Ciro has nil apples. How many apples does Ciro have?", 0.0),
        ("Ciro has 4 apples. Nora has septuple as many apples as Ciro. How many apples does Nora have?", 28.0),
        ("Ciro has 4 apples. Nora has octuple as many apples as Ciro. How many apples does Nora have?", 32.0),
        ("Ciro has 4 apples. Nora has nonuple as many apples as Ciro. How many apples does Nora have?", 36.0),
        ("Ciro has 4 apples. Nora has decuple as many apples as Ciro. How many apples does Nora have?", 40.0),
        ("Ciro had 10 apples. His apples increased elevenfold. How many apples does Ciro have?", 110.0),
        ("Ciro had 10 apples. His apples increased twelvefold. How many apples does Ciro have?", 120.0),
        ("Ciro had 10 apples. His apples increased twentyfold. How many apples does Ciro have?", 200.0),
        ("Ciro had 10 apples. His apples increased fiftyfold. How many apples does Ciro have?", 500.0),
        ("Ciro had 10 apples. His apples increased millionfold. How many apples does Ciro have?", 10000000.0),
        # Periodic adverbs
        ("Ciro saves 10 dollars biennially for 6 years. How many dollars does Ciro save?", 30.0),
        ("Ciro saves 10 dollars triennially for 9 years. How many dollars does Ciro save?", 30.0),
        ("Ciro saves 10 dollars decennially for 30 years. How many dollars does Ciro save?", 30.0),
        ("Ciro saves 10 dollars semimonthly for 3 months. How many dollars does Ciro save?", 60.0),
        ("Ciro saves 10 dollars semiweekly for 4 weeks. How many dollars does Ciro save?", 80.0),
        ("Nora earns 100 dollars biennially for 4 years. How many dollars does Nora earn?", 200.0),
        ("Nora earns 50 dollars semimonthly for 2 months. How many dollars does Nora earn?", 200.0),
        ("Nora earns 50 dollars semiweekly for 3 weeks. How many dollars does Nora earn?", 300.0),
        # Distributive 'apiece'
        ("Ciro bought 4 books for 5 dollars apiece. How many dollars did Ciro spend?", 20.0),
        ("Books cost 5 dollars apiece. Ciro bought 4 books. How many dollars did Ciro spend?", 20.0),
        ("Ciro and Nora bought 4 apples apiece. How many apples did they buy in total?", 8.0),
    ],
)
def test_phase4_conversions_multipliers_rates_and_apiece(curated_reg, text, expected):
    res = solve(text, curated_reg)
    assert res.answer.committed, (text, res.answer.reason)
    assert abs(float(res.answer.value) - expected) < 1e-6, (text, res.answer.value, expected)
    if expected == 2000000000.0:
        assert res.answer.value == 2000000000.0


@pytest.mark.parametrize(
    "text",
    [
        # Indivisible multi-year spans MUST decline
        "Ciro saves 10 dollars biennially for 5 years. How many dollars does Ciro save?",
        "Ciro saves 10 dollars triennially for 5 years. How many dollars does Ciro save?",
        "Ciro saves 10 dollars decennially for 15 years. How many dollars does Ciro save?",
        # Incompatible unit family MUST decline
        "The wire carries 2 amps. How many volts does the wire carry?",
        "The radio runs at 2 megahertz. How many bytes does the radio run at?",
        # Unmatched subject or tense MUST decline
        "The radio runs at 2 megahertz. How many kilohertz does the clock run at?",
        "The delay was 2 milliseconds. How many microseconds is the delay?",
    ],
)
def test_phase4_decline_boundaries(curated_reg, text):
    res = solve(text, curated_reg)
    assert not res.answer.committed, (text, res.answer.value, res.answer.reason)
