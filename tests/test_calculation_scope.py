"""A named value and a question-local argument have different lifetimes."""

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def reg():
    return load_project(Path("projects/curated")).registry


def test_named_axes_reused(reg):
    story = "A rectangle has width 5 and length 12. "
    for prop, value in [("area", 60), ("diagonal", 13), ("perimeter", 34), ("width", 5)]:
        result = solve(story + f"What is the {prop} of the rectangle?", reg)
        assert result.value == value and not result.deficiencies()
        assert result.answer.proof.steps[-1].evidence[0].provenance.sentence == 0
    for changed in [
        story + story,
        story.replace("width", "length"),
        story.replace("rectangle", "circle"),
        "",
    ]:
        assert not solve(changed + "What is the diagonal of the rectangle?", reg).answer.committed


def test_motion_roles(reg):
    story = "An object travels 72 meters in 9 seconds. "
    for unit, value in [("meters", 72), ("seconds", 9)]:
        assert solve(story + f"How many {unit} does the object travel?", reg).value == value
    assert not solve(story + "How many meters does the car travel?", reg).answer.committed


@pytest.mark.parametrize(
    "text,want",
    [
        ("The message is 'A. B!'. How many characters are in the message?", 5),
        ("The text is 'Book'. Convert the text to uppercase.", "BOOK"),
        ("The list contains 8, 2, 8, and 6. What is the mode of the list?", 8),
        ("The numbers are 1, 2, and 4. What is the geometric mean of the numbers?", 2),
        ("The value changed from 80 to 60. What is the percentage decrease?", 25),
        ("The value changed from 80 to 60. What is the signed change in the value?", -20),
        ("Let u = 8. Let v = 4. What is u minus v?", 4),
        ("Simplify the ratio 18:24.", "3:4"),
        ("What is the prime factorization of 18?", "2 × 3^2"),
        ("Convert hexadecimal FE to decimal.", 254),
        ("Convert 102 from binary to decimal.", None),
        ("The numbers are 2, 2, 4, 4. What is the mode of the numbers?", None),
        ("Let x = 1. Let x = 1. What is x?", None),
        ("The text is 'Let x = 4.'. What is x?", None),
    ],
)
def test_named_and_direct_values(reg, text, want):
    result = solve(text, reg)
    assert result.value == want, result.answer.reason


@pytest.mark.parametrize(
    "text,want",
    [
        ("How many months are between 2020-03-03 and 2021-04-03?", 13),
        ("What date is 1 day after 2024-02-28?", "2024-02-29"),
        ("What time is 20 minutes before 12:10 AM?", "11:50 PM (-1 d)"),
        ("Convert 17:60 to 12-hour format.", None),
        ("Convert 25 miles per hour to kilometers per hour", 40.2336),
        ("The angle is 27.5 degrees. Convert the angle to degrees minutes seconds.", "27° 30′ 0″"),
        ("What is the slope of the line through (1,4) and (1,7)?", None),
        ("Point A is (2,4). Point B is (6,8). What is the midpoint of A and B?", "(4, 6)"),
    ],
)
def test_reference_frames(reg, text, want):
    result = solve(text, reg)
    assert result.value == want, result.answer.reason


@pytest.mark.parametrize(
    "text,want",
    [
        (
            "A sample contains 44 grams of water. The molar mass of the water is 22 g/mol. How many moles of water are in the sample?",
            2,
        ),
        (
            "A sample contains 44 grams of water. The molar mass of the glucose is 22 g/mol. How many moles of water are in the sample?",
            None,
        ),
        ("How many moles are in 44 grams of water given a molar mass of 0 g/mol?", None),
        ("What is the force on a 4 kg object accelerating from 14 to 6 m/s in 2 seconds?", -16),
        ("What is the maximum heart rate for a 36 year old?", None),
        ("What is the final concentration when 70 mL of 3 M solution is diluted to 280 mL?", 0.75),
    ],
)
def test_science_roles(reg, text, want):
    result = solve(text, reg)
    assert result.value == want, result.answer.reason


def test_costing_chain(reg):
    result = solve("If 6 apples cost $7, how much do 4 apples cost?", reg)
    assert result.answer.exact_value == "14/3"
    assert result.answer.assumptions[0].scope
    assert not solve("If 6 apples cost $7, how much do 4 oranges cost?", reg).answer.committed
    assert solve("What is the cost of 200 yards at $6 per km?", reg).value == pytest.approx(1.09728)
    assert (
        solve(
            "A dinner bill is $90. Add a 10% tip and split it among 3 people. How much each?",
            reg,
        ).value
        == 33
    )
    assert not solve(
        "How much to fill a cube with a side of 4 at $7 per cubic meter?", reg
    ).answer.committed


@pytest.mark.parametrize(
    "text,want",
    [
        ("Let B = {3, 9, 3}. What is the cardinality of B?", 2),
        ("Let B = {3, 9}. Is 3 an element of B?", "yes"),
        ("What is the probability of rolling a sum of 6 with two dice?", 5 / 36),
        ("Is (P AND Q) a contradiction?", "no"),
        ("Evaluate R XOR S when R is true and S is false.", "yes"),
        ("The formula is (P AND Q). P is true. What is the truth value of the formula?", None),
        (
            "Of 9 students, 7 passed math, 8 passed history, and 3 passed both. How many passed neither subject?",
            None,
        ),
        ("What is the allele frequency of 12 out of 5 alleles?", None),
    ],
)
def test_finite_scopes(reg, text, want):
    result = solve(text, reg)
    assert result.value == want, result.answer.reason


@pytest.mark.parametrize(
    "question, expected",
    [
        ("How much to fill a cube with a side of 2 at $7 per cubic meter?", 56),
        ("What is the maximum heart rate for a 36 year old?", 184),
    ],
)
def test_require_confirmation_and_expire_on_change(reg, question, expected):
    pending = solve(question, reg).answer
    assert pending.clarification and not pending.committed
    choice = pending.clarification.options[0].id
    confirmed = solve(question, reg, interpretation=choice).answer
    assert confirmed.value == expected and confirmed.assumptions[0].origin == "confirmed"
    assert not solve(
        question.replace("2", "4").replace("36", "37"), reg, interpretation=choice
    ).answer.committed


@pytest.mark.parametrize(
    "claim,ask,value",
    [
        ("a rectangle has width 3 and length 9", "what is the area of the rectangle", 27),
        ("the numbers are 4, 6, and 8", "what is the mean of the numbers", 6),
        ("the text is 'A light'", "how many characters are in the text", 7),
    ],
)
def test_assertion_and_scoped_forms(reg, claim, ask, value):
    statement = solve(claim + ". " + ask + "?", reg)
    assert statement.value == value
    for text in [f"If {claim}, {ask}?", f"{ask} if {claim}?"]:
        r = solve(text, reg)
        assert r.value == value and len(r.assumptions) == 1
        (premise,) = r.facts()
        assert r.question_frame.owns(premise.provenance)
        assert r.question_frame.source[premise.start : premise.end] == claim
        assert not solve(text, reg.without_rule(premise.provenance.source)).answer.committed
        assert not solve(text, reg.without_ask(r._reader)).answer.committed
    assert not solve(ask + "?", reg).answer.committed


def test_generated_calculations(reg):
    from rulekit.generation.ask_coverage import AskCoverage

    cases = AskCoverage.read(Path("projects/curated")).calculations
    assert set(cases) == set(reg.notation.readers)
    for family, case in cases.items():
        for story, question, reuse in case.examples():
            for ask in (question, reuse):
                text = story + " " + ask
                r = solve(text, reg)
                assert r._reader == reg.notation.readers[family].id, text
                assert r.answer.committed and not r.deficiencies(), (
                    text,
                    r.answer.reason,
                    r.deficiencies(),
                )
                assert r.answer.proof.steps[-1].evidence, text
                assert not solve(ask, reg).answer.committed


@pytest.mark.parametrize(
    "story,ask,want",
    [
        ("Let g(z) = z^2 + 9z.", "What is the derivative of g?", "2z + 9"),
        ("Let g(z) = z^2 + 9z.", "What is the derivative of h?", None),
        ("Let g(z) = z^2 + 9z.", "What is the limit of g as x approaches 0?", None),
        ("", "What is the derivative of g?", None),
        ("", "What is the derivative of y with respect to y?", "1"),
        ("", "What is the integral of x^3 from 0 to 1?", 0.25),
        ("", "What is the derivative of x^1000?", None),
        ("", "What is the derivative of f(x).__class__?", None),
        ("", "Solve the system x + y = 8 and x - y = 4.", "x = 6, y = 2"),
        ("", "Solve the system x + y = 8 and x + y = 4.", None),
        ("", "What is the order of the element 3 in Z_9?", 3),
        ("", "Is {∅, {1}} a topology on {1, 2}?", "no"),
        ("", "What is the interior of {1} in the topology {∅, {1}} on {1, 2}?", None),
        (
            "Let X = {2, 4}. Let T = {∅, {4}, {2, 4}} be the topology on X. Let B = {2}.",
            "Is B open in X?",
            "no",
        ),
    ],
)
def test_structural_domains(reg, story, ask, want):
    result = solve((story + " " + ask).strip(), reg)
    assert result.value == want, result.answer.reason


@pytest.mark.parametrize(
    "story, question",
    [
        ("The temperature is 15 miles.", "What is the temperature?"),
        ("The length is 3 meters per hour.", "What is the length?"),
        ("The length is 3 seconds.", "What is the length?"),
        (
            "A machine costs $50. Its salvage value is $30.",
            "What is the salvage value of the computer?",
        ),
        ("An investment grew from $20 to $40 over 2 years.", "How many payments are there?"),
        (
            "The floor is 3 meters by 5 meters. Tiling the wall costs $8 per square meter.",
            "How much does it cost to tile the floor?",
        ),
        (
            "The floor is 3 meters by 5 meters. Tiling the floor costs $8 per square meter.",
            "How much does it cost to fence the floor?",
        ),
        ("The price is $40. An 8% tax applies to the discounted price.", "What is the total?"),
        ("There are 7 distinct items.", "How many people are there?"),
        ("A fair coin is flipped twice.", "What is the probability of two heads?"),
        (
            "In a group of 12 people, 7 like coffee and 5 like tea, and 2 like both.",
            "How many passed neither subject?",
        ),
        (
            "An object has a mass of 2 kg. It accelerates at 4 m/s^2. It accelerates at 4 m/s^2.",
            "What is the net force on the object?",
        ),
        ("Let X = {8}. Let T = {∅, {8}} be the topology on X. Let T = {8}.", "Is T open in X?"),
    ],
)
def test_no_cross_domain_or_identity_leaks(reg, story, question):
    result = solve(story + " " + question, reg)
    assert not result.answer.committed, result.answer


def test_controlled_dimensions_have_one_local_owner(reg):
    for link in ("if it has", "that has"):
        r = solve(f"What is the area of a rectangle {link} length 4 and width 9?", reg)
        assert r.value == 36
        (source,) = r.facts()
        assert r.question_frame.owns(source.provenance)
        (clause,) = r.question_frame.clauses
        assert dict(clause.borrowed) == {"owner": "rectangle"}
    assert (
        solve("If a rectangle has width 9 and length 4, what is the area of it?", reg).value == 36
    )
    assert not solve(
        "What is the area of a rectangle if a circle has radius 9?", reg
    ).answer.committed


def test_literal_fidelity_and_structured_outputs(reg):
    text = r"$\frac{1}{2}$"
    assert solve(f"Reverse '{text}'.", reg).value == text[::-1]
    assert solve("What time is 30 minutes after 23:50?", reg).answer.structured == {
        "kind": "clock",
        "minutes": 20,
        "day_offset": 1,
    }
    result = solve(
        "A dinner bill is $100. Three people split the total equally. How much each?",
        reg,
    )
    assert result.answer.exact_value == "100/3"
    payment = result.answer.structured
    assert (
        sum(payment[t + "_cents"] * payment[t + "_count"] for t in ("lower", "upper"))
        == payment["total_cents"]
        == 10000
    )
    assert solve("Let X = {8}. Let T = {∅, {8}}. Is T a topology on X?", reg).value == "yes"
    assert not solve(
        "What is the pH of a solution with a hydrogen ion concentration of 0.01 m?", reg
    ).answer.committed


def test_compact_and_expanded_readers_agree_on_direction(reg):
    question = "What is the percent decrease from 400 to 300?"
    result = solve(question, reg)
    assert result._reader == "ask/arith-percent-change"
    assert result.value == 25
    assert (
        solve("The value changed from 400 to 300. What is the percentage decrease?", reg).value
        == 25
    )
    assert (
        solve("The value changed from 400 to 300. What is the percentage change?", reg).value == -25
    )
    assert not solve("What is the percent decrease from 56 to 84?", reg).answer.committed


def test_calendar_and_coordinate_ownership(reg):
    for text, reader, expected in [
        ("How many months are between 2024-03-18 and 2025-07-18?", "calendar-span-between", 16),
        ("How many months are between 2024-03-18 and 2025-07-21?", "calendar-span-between", None),
        ("What is the slope between (2,5) and (4,11)?", "coord-slope-between", 3),
    ]:
        result = solve(text, reg)
        assert result._reader == "ask/" + reader and result.value == expected


def test_anonymous_sides_are_retained_in_order(reg):
    story = "The floor is 7 feet by 24 feet."
    (source,) = [
        f
        for f in solve(story, reg).facts()
        if f.provenance.source == "arithmetic/stated-rectangle-dimensions"
    ]
    assert (source.per_member, source.content_count, source.value) == (7, 24, 168)


def test_billing_and_conversion_precision(reg):
    compact = solve("What is 13% off $92 then 7% tax?", reg)
    stated = solve(
        "The price is $92. A 13% discount applies. A 7% tax applies to the discounted price. "
        "What is the final price?",
        reg,
    )
    assert compact.value == stated.value == pytest.approx(85.6428)
    assert compact.answer.exact_value == stated.answer.exact_value == "214107/2500"
    assert [step.conclusion.kind for step in compact.answer.proof.steps] == [
        "original",
        "discount",
        "subtotal",
        "tax",
        "total",
    ]
    converted = solve("The length is 29 centimeters. How many inches is the length?", reg)
    assert converted.value == pytest.approx(29 / 2.54)
    assert converted.answer.exact_value is None


def test_final_rounding_is_shared_and_inspectable(reg):
    import math

    direct = solve("What is the circumference of a circle with radius 13.25?", reg)
    named = solve("A circle has radius 13.25. What is the circumference of the circle?", reg)
    assert direct.value == named.value == round(26.5 * math.pi, 2)
    for result in [direct, named]:
        assert result.answer.structured["unrounded"] == pytest.approx(26.5 * math.pi)


def test_typed_syntax_has_one_ordinary_source_and_match(reg):
    from rulekit.kernel.operands import Declaration

    story = "The list contains 6, 3, 6."
    (source,) = solve(story, reg).facts()
    assert isinstance(source, Declaration)
    for ask, value, reader in [
        ("What is the mean?", 5, "ask/what-is-the-statistic"),
        ("What is its mean?", 5, "ask/calculation-statistics"),
        ("What is the mode of the list?", 6, "ask/calculation-statistics"),
    ]:
        result = solve(f"{story} {ask}", reg, retain_ask=True)
        assert result.value == value and result._reader == reader
        assert result.facts() == [source]
        (hit,) = result.document.rule_results[0]
        assert hit.match.rule in reg.rules
        assert hit.match.rule.id == source.provenance.source
        assert source in hit.facts
        assert not solve(ask, reg).answer.committed
    assert not solve(f"{story} {story} What is the mean?", reg).answer.committed


def test_mixed_document_keeps_independent_source_and_offsets(reg):
    prefix = "Mia has 6 apples. "
    statement = "The numbers are 7, 4, and 7."
    result = solve(prefix + statement + " How many apples does Mia have?", reg)
    assert result.value == 6
    row = result.premises[1].declaration
    assert row.provenance.sentence == 1 and not row.provenance.assumption
    assert (prefix + statement)[row.start : row.end] == statement[:-1]
    assert row.fields == solve(statement, reg).premises[0].declaration.fields
    assert not solve(prefix + statement + " What is their mean?", reg).answer.committed


@pytest.mark.parametrize("tracing", [False, True])
def test_motion_supplier_is_scoped_to_one_preceding_subject(reg, tracing):
    body = "A car has a mass of 5 kg. "
    motion = "It accelerates at 3 m/s^2. "
    ask = "What is the force on the car?"
    result = solve(body + motion + ask, reg, tracing=tracing)
    assert result.value == 15
    if tracing:
        assert any(
            o.source == "calculation/motion" and o.outcome == "bound"
            for o in result.log.journal.observations
        )
    assert solve(body + motion.replace("It", "The car") + ask, reg, tracing=tracing).value == 15
    for story in [
        motion + body + ask,
        body + body + motion + ask,
        body + motion.replace("It", "The bus") + ask,
        body + motion + ask.replace("car", "bus"),
        body.replace("A car", "An object") + motion + ask,
    ]:
        assert not solve(story, reg, tracing=tracing).answer.committed, story


def test_unit_quote_survives_both_questions(reg):
    from rulekit.kernel.model import Price

    quote = "A hat costs $8. "
    buy = solve(quote + "How much did Mira pay for 3 hats?", reg)
    discount = solve(quote + "The hat is 25% off. What is the discounted price?", reg)
    assert buy.value == 24 and discount.value == 6
    for result in (buy, discount):
        (price,) = result.store.by_kind(Price)
        assert price.item == "hat" and price.value == 8
        assert not result.premises[0].declaration
    assert not solve(
        quote + "The book is 25% off. What is the discounted price?", reg
    ).answer.committed


@pytest.mark.parametrize(
    "statement,ask,amount,reader",
    [
        ("There are 8 distinct items.", "How many items are there?", 8, "ask/how-many-there"),
        (
            "The length is 8 meters.",
            "How many centimeters is the length?",
            800,
            "ask/how-many-units-is-entity",
        ),
        (
            "A person weighs 66 kg and is 1.65 m tall.",
            "How tall is the person?",
            1.65,
            "ask/stated-axis-extent",
        ),
    ],
)
def test_shared_measurement_survives_reader_removal(reg, statement, ask, amount, reader):
    text = f"{statement} {ask}"
    primary = solve(text, reg)
    alternate = solve(text, reg.without_ask(primary._reader))
    assert primary.value == alternate.value == amount
    assert alternate._reader == reader
    assert primary.facts() == alternate.facts()


def test_quoted_sentence_boundary_and_typed_budget(reg):
    message = "A.  B?  C!"
    result = solve(f"The message is '{message}'. How many characters are in the message?", reg)
    assert result.value == len(message)
    assert len(result.premises) == 1
    assert not solve(
        "The numbers are 1, 2, 3 and unexpected words. What is their mean?", reg
    ).answer.committed
    assert not solve(
        "The numbers are " + "1, " * 98 + "2. What is their mean?", reg
    ).answer.committed


@pytest.mark.parametrize("op,forward,reverse", [
    ("plus", "20", "20"), ("times", "91", "91"),
    ("minus", "6", "-6"), ("divided by", "13/7", "7/13"),
])
def test_exact_labelled_operands_follow_question_order(reg, op, forward, reverse):
    left, right = "Let u = 13. ", "Let v = 7. "
    question = f"What is u {op} v?"
    assert solve(right + left + question, reg).answer.exact_value == forward
    assert solve(left + right + f"What is v {op} u?", reg).answer.exact_value == reverse
    for incomplete in (left, right, left + left + right, left + right + "Let v = 12. "):
        assert not solve(incomplete + question, reg).answer.committed
    if op == "divided by":
        assert not solve(left + "Let v = 0. " + question, reg).answer.committed


def test_product_preserves_tuple_roles_and_unique_declarations(reg):
    from itertools import product

    story = "Let A = {2, 7}. Let B = {3, 7}. "
    for order, first, second in [("A and B", "27", "37"), ("B and A", "37", "27")]:
        question = f"What is the Cartesian product of {order}?"
        result = solve(story + question, reg).answer
        assert result.structured == dict(kind="set", members=[
            dict(kind="tuple", items=list(pair)) for pair in product(first, second)])
        assert not solve(story + "Let A = {5}. " + question, reg).answer.committed
        assert not solve(story + question.replace("B", "C"), reg).answer.committed


@pytest.mark.parametrize("expression,rendered,truth", [
    ("u or not u", "¬(u ∨ ¬u)", "yes"), ("u and v", "¬(u ∧ v)", "no"),
])
def test_whole_formula_has_one_referent(reg, expression, rendered, truth):
    story = f"The formula is ({expression}). "
    for ask, expected in [("What is the negation of the formula?", rendered),
                          ("Is the formula a tautology?", truth)]:
        assert solve(story + ask, reg).value == expected
        assert not solve("The formula is (q and r). " + story + ask, reg).answer.committed


def test_savings_recurrence_distinguishes_missing_opening_from_missing_rate(reg):
    from fractions import Fraction

    opening = "I start with $350. "
    deposits = "I save $120 at the end of each month for 3 years. "
    rate = "The nominal annual interest rate is 6%, compounded monthly. "
    ask = "How much will I have after 3 years?"
    for principal, prefix in [(350, opening), (0, "")]:
        value = Fraction(principal)
        for _ in range(36):
            value += value * Fraction(6, 1200)
            value += 120
        answer = solve(prefix + deposits + rate + ask, reg).answer
        assert answer.exact_value == str(value)
        assert [a.id for a in answer.assumptions] == ([] if prefix else ["initial-zero"])
    for story in (opening + deposits, opening + rate, opening + deposits.replace("I save", "You save") + rate,
                  opening + deposits + rate.replace("monthly", "annually"), opening * 2 + deposits + rate):
        assert not solve(story + ask, reg).answer.committed
    full = opening + deposits + rate
    for changed in (ask.replace("will I", "will you"), ask.replace("3 years", "4 years")):
        assert not solve(full + changed, reg).answer.committed


@pytest.mark.parametrize("start", ["2031-12-30", "2032-02-28", "2033-02-28"])
def test_calendar_input_belongs_to_the_current_question(reg, start):
    from datetime import date, timedelta

    for offset in (3, 4, 5, 6):
        question = f"What date is {offset} days after the date?"
        text = f"The date is {start}. " + question
        assert solve(text, reg).value == str(date.fromisoformat(start) + timedelta(days=offset))
        assert not solve("The date is 2029-07-08. " + text, reg).answer.committed
        assert not solve(question, reg).answer.committed


@pytest.mark.parametrize("local,statement,question,value", [
    ("What is the perimeter of a rectangle if it has length 17 and width 4?",
     "A rectangle has length 17 and width 4.", "Find the perimeter of the rectangle.", 42),
    ("What is the area of a square that has side 13?",
     "A square has side 13.", "Find the area of the square.", 169),
    ("What is the pressure on that area if a 60 kg mass accelerates at 6 m/s^2 over an area of 9 m^2?",
     "A 60 kg mass accelerates at 6 m/s^2 over an area of 9 m^2.", "What is the pressure on that area?", 40),
    ("How many are in A union B if set A has 60 elements, set B has 15 elements, and there are 3 elements in both sets?",
     "Set A has 60 elements. Set B has 15 elements. There are 3 elements in both sets.",
     "How many are in A union B?", 60 + 15 - 3),
    ("What is the pace per kilometer if you run 6 km in 60 minutes?",
     "You run 6 km in 60 minutes.", "What is your pace per kilometer?", 10),
    ("What is the pressure of an ideal gas if 6 mol of helium gas occupies 50 dm³ at 320 K?",
     "6 mol of helium gas occupies 50 dm³ at 320 K.", "What is the pressure of the gas using the ideal gas law?",
     6 * 8.31446261815324 * 320 / 0.05),
    ("What is the chance it does not rain if there is a 60 percent chance of rain?",
     "There is a 60 percent chance of rain.", "What is the chance it does not rain?", 40),
    ("How much do 17 books cost if 4 books cost $28?",
     "4 books cost $28.", "How much do 17 books cost?", 119),
])
def test_local_calculation_inputs_can_be_asserted_separately(reg, local, statement, question, value):
    scoped = solve(local, reg, retain_ask=True)
    asserted = solve(f"{statement} {question}", reg, retain_ask=True)
    assert scoped.value == pytest.approx(value)
    assert asserted.value == pytest.approx(value)
    assert scoped.answer.exact_value == asserted.answer.exact_value
    assert scoped._reader == asserted._reader
    sources = [c.reader for c in scoped.question_frame.clauses if c.reader != scoped._reader]
    assert sources and sources == [f.provenance.source for f in asserted.store.facts]
    assert all(not f.provenance.assumption for f in asserted.store.facts)
    assert not solve(question, reg).answer.committed
    for source in set(sources):
        reduced = reg.without_rule(source)
        assert not solve(local, reduced).answer.committed
        assert not solve(f"{statement} {question}", reduced).answer.committed
