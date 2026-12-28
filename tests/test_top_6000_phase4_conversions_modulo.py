"""Top-6000 Phase 4: affine temperature, integer modulo, IEC/SI/imperial/calendar
conversions, large scales, -fold multipliers, and multi-year periodic rates.

SYNTHETIC ONLY (constitution rule 3).
"""

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def reg():
    return load_project(Path("projects/curated")).registry


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Convert 0 celsius to fahrenheit.", 32.0),
        ("Convert 100 celsius to fahrenheit.", 212.0),
        ("Convert 212 fahrenheit to celsius.", 100.0),
        ("Convert 32 fahrenheit to celsius.", 0.0),
        ("Convert 0 celsius to kelvin.", 273.15),
        ("Convert 100 celsius to kelvin.", 373.15),
        ("Convert 300 kelvin to celsius.", 26.85),
        ("Convert 273.15 kelvin to celsius.", 0.0),
        ("Convert 100 degrees celsius to fahrenheit.", 212.0),
        ("Convert 212 degrees fahrenheit to celsius.", 100.0),
    ],
)
def test_affine_temperature_scale_unit_asks(reg, text, expected):
    ans = solve(text, reg).answer
    assert ans.kind == "number", f"{text!r} -> {ans}"
    assert ans.value == pytest.approx(expected)


@pytest.mark.parametrize(
    "text",
    [
        "Convert 100 fahrenheit to kelvin.",
        "Convert 300 kelvin to fahrenheit.",
        "Convert 100 celsius to celsius.",
        "Convert 100 degrees Fahrenheit to Kelvin.",
    ],
)
def test_affine_temperature_declines(reg, text):
    ans = solve(text, reg).answer
    assert ans.kind == "decline", f"{text!r} unexpectedly committed: {ans}"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("What is 17 modulo 5?", 2.0),
        ("What is 24 modulo 6?", 0.0),
        ("What is 31 modulo 7?", 3.0),
        ("What is 100 modulo 9?", 1.0),
    ],
)
def test_integer_modulo(reg, text, expected):
    ans = solve(text, reg).answer
    assert ans.kind == "number", f"{text!r} -> {ans}"
    assert ans.value == pytest.approx(expected)


@pytest.mark.parametrize(
    "text",
    [
        "What is 17 modulo 0?",
        "What is 17 modulo -5?",
        "What is 17.5 modulo 5?",
        "What is 17 modulo 2.5?",
    ],
)
def test_integer_modulo_declines(reg, text):
    ans = solve(text, reg).answer
    assert ans.kind == "decline", f"{text!r} unexpectedly committed: {ans}"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # IEC binary storage
        ("How many bytes are in 2 kibibytes?", 2048.0),
        ("How many kibibytes are in 3 mebibytes?", 3072.0),
        ("How many mebibytes are in 4 gibibytes?", 4096.0),
        ("How many gibibytes are in 2 tebibytes?", 2048.0),
        ("Convert 2 mebibytes to bytes.", 2097152.0),
        # SI sub/super-multiples
        ("How many decimeters are in 5 meters?", 50.0),
        ("How many centimeters are in 3 decimeters?", 30.0),
        ("How many meters are in 4 decameters?", 40.0),
        ("How many meters are in 3 hectometers?", 300.0),
        ("How many decigrams are in 6 grams?", 60.0),
        ("How many centigrams are in 4 decigrams?", 40.0),
        ("How many grams are in 5 hectograms?", 500.0),
        ("How many kilograms are in 3 megagrams?", 3000.0),
        ("How many kilojoules are in 2 megajoules?", 2000.0),
        ("How many megajoules are in 3 gigajoules?", 3000.0),
        ("How many millijoules are in 4 joules?", 4000.0),
        ("How many microamps are in 5 milliamps?", 5000.0),
        ("How many amps are in 3 kiloamps?", 3000.0),
        ("How many microvolts are in 2 millivolts?", 2000.0),
        ("How many kilovolts are in 4 megavolts?", 4000.0),
        ("How many ohms are in 5 kilohms?", 5000.0),
        ("How many kilohms are in 2 megohms?", 2000.0),
        ("How many gigahertz are in 3 terahertz?", 3000.0),
        ("How many millibars are in 5 kilopascals?", 50.0),
        ("How many pascals are in 4 millibars?", 400.0),
        # Imperial / gem / dry volume
        ("How many feet are in 5 fathoms?", 30.0),
        ("How many yards are in 2 furlongs?", 440.0),
        ("How many furlongs are in 3 miles?", 24.0),
        ("How many grams are in 10 carats?", 2.0),
        ("How many milligrams are in 5 carats?", 1000.0),
        ("How many pecks are in 6 bushels?", 24.0),
        # Fixed calendar spans
        ("How many months are in 3 trimesters?", 9.0),
        ("How many years are in 4 bienniums?", 8.0),
        ("How many years are in 2 biennia?", 4.0),
        ("How many years are in 3 trienniums?", 9.0),
        ("How many years are in 2 lustrums?", 10.0),
        ("How many years are in 3 lustra?", 15.0),
        # Resistance entity-state conversion
        ("The resistor has 2 kilohms. How many ohms does the resistor have?", 2000.0),
    ],
)
def test_phase4_unit_conversions(reg, text, expected):
    ans = solve(text, reg).answer
    assert ans.kind == "number", f"{text!r} -> {ans}"
    assert ans.value == pytest.approx(expected)


@pytest.mark.parametrize(
    "text",
    [
        # Semester is institution-dependent and intentionally unfixed.
        "How many months are in 2 semesters?",
        "Convert 2 semesters to months.",
        "How many weeks are in 2 semesters?",
    ],
)
def test_semester_remains_unfixed(reg, text):
    ans = solve(text, reg).answer
    assert ans.kind == "decline", f"{text!r} unexpectedly committed: {ans}"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Tom had 10 apples. His apples increased thirtyfold. How many apples does Tom have?", 300.0),
        ("Tom had 5 apples. His apples increased fortyfold. How many apples does Tom have?", 200.0),
        ("Tom had 2 apples. His apples increased sixtyfold. How many apples does Tom have?", 120.0),
        ("Tom had 3 apples. His apples increased seventyfold. How many apples does Tom have?", 210.0),
        ("Tom had 4 apples. His apples increased eightyfold. How many apples does Tom have?", 320.0),
        ("Tom had 2 apples. His apples increased ninetyfold. How many apples does Tom have?", 180.0),
        ("Tom had 2 apples. His apples increased billionfold. How many apples does Tom have?", 2e9),
    ],
)
def test_fold_multiplier_adverbs(reg, text, expected):
    ans = solve(text, reg).answer
    assert ans.kind == "number", f"{text!r} -> {ans}"
    assert ans.value == pytest.approx(expected)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Tom pays 100 dollars quadrennially for 12 years. How many dollars does Tom pay?", 300.0),
        ("Tom pays 100 dollars quinquennially for 15 years. How many dollars does Tom pay?", 300.0),
        ("Tom pays 50 dollars centennially for 200 years. How many dollars does Tom pay?", 100.0),
    ],
)
def test_multiyear_periodic_rates(reg, text, expected):
    ans = solve(text, reg).answer
    assert ans.kind == "number", f"{text!r} -> {ans}"
    assert ans.value == pytest.approx(expected)


@pytest.mark.parametrize(
    "text",
    [
        "Tom pays 100 dollars quadrennially for 6 years. How many dollars does Tom pay?",
        "Tom pays 100 dollars quinquennially for 7 years. How many dollars does Tom pay?",
        "Tom pays 50 dollars centennially for 150 years. How many dollars does Tom pay?",
    ],
)
def test_multiyear_periodic_rates_indivisible_span_declines(reg, text):
    ans = solve(text, reg).answer
    assert ans.kind == "decline", f"{text!r} unexpectedly committed: {ans}"


@pytest.mark.parametrize(
    ("scale", "expected"),
    [
        ("octillion", 2e27),
        ("nonillion", 2e30),
        ("decillion", 2e33),
        ("undecillion", 2e36),
        ("googol", 2e100),
    ],
)
def test_large_scales_parse_and_compute(reg, scale, expected):
    text = f"Tom has 2 {scale} stars. How many stars does Tom have?"
    ans = solve(text, reg).answer
    assert ans.kind == "number", f"{text!r} -> {ans}"
    assert ans.value == pytest.approx(expected)
