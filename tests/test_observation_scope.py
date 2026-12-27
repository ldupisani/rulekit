"""Synthetic contrasts for scoped observations, assumptions and their questions."""
from dataclasses import replace
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation.ask_generation import _answer_json
from rulekit.generation.reviews import ask_changes
from rulekit.kernel.engine import solve
from rulekit.kernel.model import BatchEvidence, Quantity


@pytest.fixture(scope="module")
def reg():
    return load_project(Path("projects/curated")).registry


BILL = "Mira had 100 dollars. Nora billed Mira 40 dollars. "
BALANCE = "How many dollars does Mira have left?"
PRICE = "A ticket costs 50 dollars. There is a 5 dollar surcharge. "
STOCK = "Mira had 5 apples. Her apples increased twofold. "
PRODUCE = "Mira has 10 apples. 3 of the apples are rotten. "
RATE = "Mira earns 100 dollars biweekly for 8 weeks. "


@pytest.mark.parametrize("text,expected", [
    (BILL + "How many dollars did Mira pay?", None),
    (BILL + "How many dollars did Mira have at first?", 100),
    (BILL + "Mira has not paid. " + BALANCE, 100),
    (BILL + "Mira paid 40 dollars. " + BALANCE, 60),
    (BILL + "Mira paid 40 dollars. How many dollars did Mira pay?", 40),
    (BILL + "Mira paid 30 dollars. " + BALANCE, None),
    (BILL + "Mira paid Tova 40 dollars. " + BALANCE, None),
    (BILL + "Nora billed Mira 30 dollars. " + BALANCE, None),
    (BILL + "Mira has paid. " + BALANCE, None),
    (PRICE + "How much does the ticket cost before the surcharge?", 50),
    ("A ticket costs 50 dollars. There was a 5 dollar surcharge. How much does the ticket cost?", None),
    ("A ticket cost 50 dollars. There is a 5 dollar surcharge. How much does the ticket cost?", None),
    (STOCK + "How many apples did Mira have at first?", 5),
    (STOCK + "How many apples does Mira have now?", 10),
    (STOCK + "How many apples did Mira have?", None),
    ("Mira had 5 apples. Nora had 6 apples. Her apples increased twofold. How many apples does Mira have?", None),
    ("Mira earned 100 dollars quarterly for 2 years. How many dollars does Mira earn?", None),
    ("Mira earns 100 dollars biweekly for 5 weeks. How many dollars does Mira earn biweekly?", 100),
    ("Mira earns 100 dollars biweekly for 5 weeks. How many dollars does Mira earn?", None),
    (RATE + "How many dollars does Mira earn every 3 weeks?", None),
    (RATE + "How many dollars does Mira earn every 2 months?", None),
    (PRODUCE + "How many apples are not rotten?", 7),
    (PRODUCE + "2 of the apples are green. How many fresh apples does Mira have?", None),
    ("Mira had 10 apples. 3 of the apples were rotten. How many good apples does Mira have?", None),
    ("The motor used 3 kilowatts of power. The motor uses 2 kilowatts of power. How many watts does the motor use?", 2000),
    ("The coin weighed 5 grams. The coin weighs 4 grams. How many milligrams does the coin weigh?", 4000),
    ("The motor uses 3 kilowatts of power. The motor uses 2 kilowatts of power. How many watts does the motor use?", None),
    ("Mira traveled for 2 fortnights. Mira travels for 1 fortnight. How many days did Mira travel?", 28),
    ("The temple stood for 2 millennia. The temple stands for 1 millennium. How many years did the temple stand?", 2000),
    ("The rope is 4 centimeters long. How many millimeters tall is the rope?", None),
    ("The rope was 4 centimeters long. How many millimeters long is the rope?", None),
    ("The room was 68 degrees Fahrenheit. The room is 86 degrees Fahrenheit. What is the temperature in Celsius?", 30),
    ("The room was 68 degrees Fahrenheit. The room is 86 degrees Fahrenheit. What was the temperature in Celsius?", 20),
    ("A regular hexagon had sides of 4 inches. What is the perimeter of the hexagon?", None),
    ("A right triangle has legs of 3 inches and 4 inches. A right triangle has legs of 5 inches and 12 inches. What is the hypotenuse?", None),
    ("The motor drawn 5 watts of power. How many watts did the motor draw?", None),
    ("Mira ridden for 3 days. How many hours did Mira ride?", None),
    ("Mira had 5 apples. Her apples grown twofold. How many apples does Mira have?", None),
    ("Mira gotten a 200 dollar stipend every month for 4 months. How many dollars does Mira receive?", None),
])
def test_scoped_contrasts(reg, text, expected):
    result = solve(text, reg)
    assert result.value == expected, result.answer


def test_obligation_is_not_a_debit(reg):
    result = solve(BILL + BALANCE, reg)
    charge, = result.store.by_kind(BatchEvidence)
    assert charge.kind == "monetary-obligation"
    assert charge.provenance.attribution.actor.head == "nora"
    assert charge.entity_ref.head == "mira"
    assert [q.value for q in result.store.by_kind(Quantity)] == [100]


@pytest.mark.parametrize("text,condition,amount", [
    (BILL + "Mira paid 40 dollars. " + BALANCE, "charge-settlement", 60),
    (PRICE + "How much does the ticket cost?", "surcharge-on-quoted-item", 55),
    (PRODUCE + "How many good apples does Mira have?", "binary-produce-quality", 7),
    (RATE + "How many dollars does Mira earn every 2 weeks?", "recurring-interval", 100),
])
def test_assumptions_are_local_to_the_answer(reg, text, condition, amount):
    ordinary = replace(reg, assumption_reading="ordinary")
    pending = solve(text, ordinary).answer
    assert not pending.committed
    choice, = pending.clarification.options
    confirmed = solve(text, ordinary, interpretation=choice.id).answer
    assert confirmed.value == amount
    assumption, = confirmed.assumptions
    assert (assumption.id, assumption.origin) == (condition, "confirmed")
    assert not solve(text.replace("Mira", "Nora").replace("50 dollars", "70 dollars"),
                     ordinary, interpretation=choice.id).answer.committed


def test_scale_membership_required_at_read_time(reg):
    result = solve("The room is 20 degrees Fia. What is the temperature in Fahrenheit?", reg)
    assert not result.answer.committed
    assert not result.store.by_kind(BatchEvidence)


def test_single_axis_reader_preserves_measurement(reg):
    text = "The ribbon is 4 centimeters long. How many millimeters long is the ribbon?"
    result = solve(text, reg, retain_ask=True)
    assert result.value == 40
    assert result.matched_ask(reg)[0].id == "ask/stated-axis-extent"
    assert not solve(text, reg.without_ask("ask/stated-axis-extent")).answer.committed


@pytest.mark.parametrize("connector", [" and ", ", and ", ", ", " but ", ", but "])
def test_clause_boundary_preserves_internal_coordination(reg, connector):
    story = "A right triangle has legs of 3 inches and 4 inches" + connector + "Tova did 2 chores."
    result = solve(story + " What is the hypotenuse?", reg)
    assert len(result.premises) == 2 and result.value == 5
    assert any(q.entity == "tova" and q.measure == "chore" for q in result.store.by_kind(Quantity))


def test_contrast_does_not_supply_an_antecedent(reg):
    text = "Mira had 5 apples. Tova did 2 chores but her apples increased twofold. How many apples does Mira have?"
    assert not solve(text, reg).answer.committed


def test_rounded_length_and_exact_quotient(reg):
    hyp = solve("A right triangle has legs of 1 inch and 1 inch. What is the hypotenuse?", reg).answer
    assert hyp.value == 1.41 and hyp.exact_value is None
    assert "≈" in hyp.reason and "inch" in hyp.reason
    for operator in ("and", "divided by"):
        for x, y in ((5, 3), (3, 5)):
            result = solve(f"What is the quotient of {x} {operator} {y}?", reg, retain_ask=True)
            assert result.answer.exact_value == f"{x}/{y}"
            record, _ = _answer_json(result.answer)
            assert record["exact_value"] == result.answer.exact_value
            record["exact_value"] = "1/2"
            query = result.matched_ask(reg)[1]
            assert "the reviewed exact value changed" in ask_changes(
                query, result.answer, {"query": query, "answer": record}
            )


def test_complete_contrastive_relation_keeps_its_local_bindings(reg):
    text = ("Beth takes 5 minutes more than Alice to wash her car "
            "but Carl can wash his car 2 minutes more quickly than Beth. "
            "How many minutes longer does Beth take to wash her car than Alice?")
    result = solve(text, reg)
    assert len(result.premises) == 1 and result.value == 5
    assert any(f.provenance.source == "arithmetic/compared-personal-task-durations"
               for f in result.facts())


@pytest.fixture(scope="module")
def coverage():
    from rulekit.generation.ask_coverage import AskCoverage

    return AskCoverage.read(Path("projects/curated"))


@pytest.mark.parametrize("source", [
    "stated-temperature-scale", "stated-temperature-degrees-named-scale",
    "biweekly-adverb-rate-over-weeks", "quarterly-adverb-rate-over-years",
    "periodic-course-enrollment-rate", "per-installment-rate-over-count",
    "periodic-income-resource-receipt", "possessed-measure-fold-increase",
    "finite-motion-duration", "finite-structure-duration", "stated-power-consumption",
    "stated-right-triangle-legs", "stated-regular-polygon-side",
    "existential-flat-surcharge", "monetary-charge-or-penalty",
])
def test_independent_contrast_preserves_both_questions_and_time(reg, source, coverage):
    rule = "arithmetic/" + source
    example = next(rules[rule][0] for rules in coverage.targets.values() if rule in rules)
    story = example.premise.removesuffix(".") + " but Tova did 2 chores. "
    first = solve(story + example.question, reg)
    assert first.value == example.expect
    assert any(f.provenance.source == rule for f in first.facts())
    assert solve(story + "How many chores did Tova do?", reg).value == 2
    assert not solve(story + "How many chores does Tova do?", reg).answer.committed


def test_payment_needs_the_correct_creditor_and_scope(reg):
    assert solve(BILL + "Mira paid 40 dollars to Nora. " + BALANCE, reg).value == 60
    for detail in ("to Tova", "for books", "yesterday"):
        assert not solve(BILL + f"Mira paid 40 dollars {detail}. " + BALANCE, reg).answer.committed


@pytest.mark.parametrize("prefix", ["", BILL])
def test_payment_question_requires_the_actual_recipient(reg, prefix):
    story = prefix + "Mira paid 40 dollars to Tova. "
    assert solve(story + "How many dollars did Mira pay to Tova?", reg).value == 40
    assert not solve(story + "How many dollars did Mira pay to Nora?", reg).answer.committed
    assert not solve(prefix + "Mira paid 40 dollars. How many dollars did Mira pay to Nora?", reg).answer.committed


@pytest.mark.parametrize("text,expected", [
    ("A regular pentagon had sides of 2 inches. A regular pentagon has sides of 3 inches. "
     "What is the perimeter of the pentagon?", 15),
    ("A right triangle had legs of 3 inches and 4 inches. A right triangle has legs of 5 inches and 12 inches. "
     "What is the hypotenuse?", 13),
])
def test_geometry_selects_the_requested_observation_before_calculation(reg, text, expected):
    assert solve(text, reg).value == expected
