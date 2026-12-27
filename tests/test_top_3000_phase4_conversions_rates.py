"""Phase 4 tests: Unit, time & temperature conversions, multipliers & periodic rates."""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def curated_reg():
    return load_project(ROOT / "projects" / "curated").registry


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # 4.1 Multiplicative unit & time conversions
        ("How many milligrams are in 5 grams?", 5000.0),
        ("The coin weighs 5 grams. How many milligrams does the coin weigh?", 5000.0),
        ("The stick is 4 centimeters long. How many millimeters long is the stick?", 40.0),
        ("How many teaspoons are in 3 tablespoons?", 9.0),
        ("Tom has 3 tablespoons of sugar. How many teaspoons of sugar does Tom have?", 9.0),
        ("How many days are in 2 fortnights?", 28.0),
        ("Tom traveled for 2 fortnights. How many days did Tom travel?", 28.0),
        ("How many years are in 2 millennia?", 2000.0),
        ("The temple stood for 2 millennia. How many years did the temple stand?", 2000.0),
        ("How many watts are in 3 kilowatts?", 3000.0),
        ("The motor uses 3 kilowatts of power. How many watts does the motor use?", 3000.0),
        ("How many acres are in 2 hectares?", 4.9421076294),
        # 4.2 Temperature recall and affine conversions
        ("The water is 20 degrees celsius. What is the temperature in celsius?", 20.0),
        ("Convert 0 degrees Celsius to Fahrenheit.", 32.0),
        ("The water is 0 degrees celsius. What is the temperature in fahrenheit?", 32.0),
        ("The water is 100 degrees Celsius. What is the temperature in Fahrenheit?", 212.0),
        ("The gas is 0 degrees celsius. What is the temperature in kelvin?", 273.15),
        ("The room is 68 degrees fahrenheit. What is the temperature in celsius?", 20.0),
        ("The room is 68 degrees Fahrenheit. What is the temperature in Celsius?", 20.0),
        ("The sample is 300 kelvin. What is the temperature in celsius?", 26.85),
        # 4.3 Multipliers & periodic rates
        ("Tom had 5 stamps. He quintupled his stamps. How many stamps does Tom have?", 25.0),
        ("Tom has 5 apples. Mary has quintuple as many apples as Tom. How many apples does Mary have?", 25.0),
        ("Tom had 5 apples. His apples increased twofold. How many apples does Tom have?", 10.0),
        ("Tom had 5 apples. His apples increased threefold. How many apples does Tom have?", 15.0),
        ("Tom had 5 apples. His apples increased fourfold. How many apples does Tom have?", 20.0),
        ("Tom had 5 apples. His apples increased tenfold. How many apples does Tom have?", 50.0),
        ("Tom had 5 apples. His apples grew twofold. How many apples does Tom have?", 10.0),
        ("Tom earns 100 dollars biweekly for 8 weeks. How many dollars does Tom earn?", 400.0),
        ("Tom earns 100 dollars quarterly for 1 year. How many dollars does Tom earn?", 400.0),
        ("Tom earns 100 dollars quarterly for 2 years. How many dollars does Tom earn?", 800.0),
        ("Tom takes 4 courses each semester for 6 semesters. How many courses does Tom take?", 24.0),
        ("Tom pays 50 dollars per installment for 6 installments. How many dollars does Tom pay?", 300.0),
    ],
)
def test_phase4_conversions_multipliers_and_rates(curated_reg, text: str, expected: float):
    result = solve(text, curated_reg)
    assert result.answer.committed, f"Expected commit ({expected}) for {text!r}, got: {result.answer}"
    assert result.answer.kind == "number"
    assert float(result.answer.value) == pytest.approx(expected, rel=1e-4, abs=1e-4)


@pytest.mark.parametrize(
    "text",
    [
        # Invalid physical temperatures (negative Kelvin)
        "The sample is -5 kelvin. What is the temperature in celsius?",
        "The sample is -300 degrees celsius. What is the temperature in kelvin?",
        # Competing / missing temperatures
        "What is the temperature in fahrenheit?",
        "The water is 20 degrees celsius. The room is 25 degrees celsius. What is the temperature in fahrenheit?",
        # Quintuple age boundary (predeterminer_multiplier)
        "Tom is 5 years old. Mary is quintuple as old as Tom. How old is Mary?",
        # Fold increase without prior base holding
        "His apples increased twofold. How many apples does Tom have?",
        # Biweekly non-divisible / mismatched spans
        "Tom earns 100 dollars biweekly for 5 weeks. How many dollars does Tom earn?",
        "Tom earns 100 dollars biweekly for 8 days. How many dollars does Tom earn?",
        # Quarterly mismatched span
        "Tom earns 100 dollars quarterly for 4 weeks. How many dollars does Tom earn?",
        # Mismatched unit dimensions
        "How many grams are in 3 meters?",
        "How many watts are in 3 grams?",
    ],
)
def test_phase4_decline_boundaries(curated_reg, text: str):
    result = solve(text, curated_reg)
    assert not result.answer.committed, f"Expected decline for {text!r}, got: {result.answer}"


def test_phase4_defensive_consumer_guards(curated_reg):
    from rulekit.kernel.consumers import ConsumerContext
    from rulekit.kernel.consumers.single_entity import single_entity
    from rulekit.kernel.consumers.temperature import temperature_convert
    from rulekit.kernel.evaluate import ArithmeticLog
    from rulekit.kernel.facts import FactStore
    from rulekit.kernel.model import BatchEvidence, Provenance

    def _ctx(facts, query):
        return ConsumerContext(
            query=query,
            store=FactStore(facts=facts),
            reg=curated_reg,
            question=None,
            log=ArithmeticLog(),
            match=None,
            ask=None,
        )

    prov = Provenance(source="unit-test", sentence=0)
    # temperature-convert defensive branches
    assert "no stated temperature available" in temperature_convert(_ctx([], {"to": "fahrenheit"})).reason
    t1 = BatchEvidence(provenance=prov, kind="stated-temperature", entity="water", measure="celsius", value=0.0, position=0)
    t2 = BatchEvidence(provenance=Provenance(source="unit-test", sentence=1), kind="stated-temperature", entity="room", measure="celsius", value=20.0, position=0)
    assert "multiple stated temperatures compete" in temperature_convert(_ctx([t1, t2], {"to": "fahrenheit"})).reason
    t_neg_k = BatchEvidence(provenance=prov, kind="stated-temperature", entity="gas", measure="kelvin", value=-5.0, position=0)
    assert "below the physical minimum" in temperature_convert(_ctx([t_neg_k], {"to": "celsius"})).reason
    assert temperature_convert(_ctx([t1], {"to": "celsius"})).value == 0
    from dataclasses import replace
    from rulekit.kernel.model import Quantity

    unknown = replace(t1, measure="unlicensed")
    assert "licensed temperature" in temperature_convert(_ctx([unknown], {"to": "celsius"})).reason
    opening = Quantity(prov, "tom", "stamp", 5, "have")
    change = BatchEvidence(Provenance("test", 1, modal=True), kind="multiplicative-holding-scale",
                           entity="tom", measure="stamp", value=0, position=1, verb="double")
    assert "same actual owner" in single_entity(
        _ctx([opening, change], {"entity": "tom", "measure": "stamp", "verb": "have"})
    ).reason
    t_f = BatchEvidence(provenance=prov, kind="stated-temperature", entity="water", measure="fahrenheit", value=32.0, position=0)
    assert "no known temperature conversion" in temperature_convert(_ctx([t_f], {"to": "kelvin"})).reason
    t_cold_c = BatchEvidence(provenance=prov, kind="stated-temperature", entity="gas", measure="celsius", value=-300.0, position=0)
    assert "converted temperature" in temperature_convert(_ctx([t_cold_c], {"to": "kelvin"})).reason

    # periodic-scaled-rate defensive branches
    r_bi = BatchEvidence(provenance=prov, kind="periodic-scaled-rate", entity="tom", measure="dollar", value=100.0, verb="earn", marker="biweekly", content_count=5.0, position=0)
    assert "exact multiple" in single_entity(_ctx([r_bi], {"entity": "tom", "measure": "dollar", "verb": "earn"})).reason
    assert "one matching rate" in single_entity(_ctx([r_bi], {"entity": "mary", "measure": "dollar", "verb": "earn"})).reason
    r_q0 = BatchEvidence(provenance=prov, kind="periodic-scaled-rate", entity="tom", measure="dollar", value=100.0, verb="earn", marker="quarterly", content_count=0.0, position=0)
    assert "positive duration span" in single_entity(_ctx([r_q0], {"entity": "tom", "measure": "dollar", "verb": "earn"})).reason
    r_unk = BatchEvidence(provenance=prov, kind="periodic-scaled-rate", entity="tom", measure="dollar", value=100.0, verb="earn", marker="unknown", content_count=2.0, position=0)
    assert "no period scaling declared" in single_entity(_ctx([r_unk], {"entity": "tom", "measure": "dollar", "verb": "earn"})).reason

