"""Commands and direct questions share the curated science calculations."""

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve
from rulekit.kernel.patterns import match_ask


@pytest.fixture(scope="module")
def reg():
    return load_project("projects/curated").registry


@pytest.mark.parametrize("opening,punctuation,form", [
    ("What is", "?", "default"),
    ("Calculate", ".", "imperative"),
    ("Compute", "?", "imperative"),
    ("Determine", ".", "imperative"),
])
@pytest.mark.parametrize("target,ask_id,value", [
    ("the speed of an object that travels 75 meters in 5 seconds", "ask/physics-quantity", 15),
    ("the power if 88 joules of work is done over 4 seconds", "ask/physics-quantity", 22),
    ("the cost of 2 moles of NaCl at $2 per gram", "ask/chem-cost-of-moles", 233.76),
    ("the cost of 3 moles of H2O at $1 per gram", "ask/chem-cost-of-moles", 54.045),
    ("the price of 2 moles of NaCl at $2 per gram", "ask/chem-cost-of-moles", 233.76),
])
def test_science_forms_share_a_typed_query(reg, opening, punctuation, form, target, ask_id, value):
    result = solve(f"{opening} {target}{punctuation}", reg)
    assert result.value == pytest.approx(value), result.answer.reason
    assert not result.deficiencies()
    ask, _, _ = match_ask(result.question, reg, store=result.store)
    assert (ask.id, ask.question_form) == (ask_id, form)


@pytest.mark.parametrize("text, value", [
    ("Calculate the value of the speed of an object that travels 75 meters in 5 seconds.", 15),
    ("Compute the value of the power if 88 joules of work is done over 4 seconds.", 22),
])
def test_explicit_value_complement_has_its_own_command(reg, text, value):
    result = solve(text, reg)
    assert result.value == value and not result.deficiencies()
    ask, _, _ = match_ask(result.question, reg, store=result.store)
    assert ask.id == "ask/physics-quantity-imperative"


@pytest.mark.parametrize("text", [
    "Compute the speed of an object that travels in 5 seconds.",
    "Calculate the speed of an object that travels 75 meters in 5 seconds and 3 minutes?",
    "Estimate the speed of an object that travels 75 meters in 5 seconds?",
    "Do not compute the speed of an object that travels 75 meters in 5 seconds.",
    "Determine the cost of 2 moles of NaCl?",
    "Compute the cost of 2 moles of Xx2O at $2 per gram.",
    "Calculate the cost of 2 moles of NaCl at $2 per liter.",
    "Compute the balance of 2 moles of NaCl at $2 per gram.",
    "Determine the molar mass of CO2?",
    "Calculate the weight of 4 moles of H2S?",
])
def test_commands_require_complete_unambiguous_supported_queries(reg, text):
    assert not solve(text, reg).answer.committed
