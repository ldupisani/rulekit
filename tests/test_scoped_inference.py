"""Synthetic contrasts for defeasible readings and the evidence that defeats them."""
from dataclasses import replace

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.answer import assumption_records
from rulekit.kernel.engine import solve
from rulekit.kernel.model import BatchEvidence, ProportionalBaseEvidence


@pytest.fixture(scope="module")
def reg():
    return load_project("projects/curated").registry


@pytest.fixture(scope="module")
def ordinary(reg):
    return replace(reg, assumption_reading="ordinary", purchase_reading="ordinary")


BALANCE = "Mira had $20. She bought 2 books for $3 each. "
LEFT = "How much money does Mira have left?"
BOOKS = "Mira bought 2 books for $3 each. "
CHANGE = "How much change did Mira get?"
BASKET = ("For $90 Mira bought 3 books for $8 each and 2 balls for $15 each. "
          "Mira also bought 6 hats, all at the same price. How much did each hat cost?")
BUDGET = ("Mira bought a hat for $30 with a budget of $180. Mira bought a coat for $40. "
          "Mira bought shoes. Mira has $35 left from her budget. How much did Mira pay for the shoes?")
GROUP = "Mira has 3 books. Leo has 4 books. The library has 100 books. "
OBSERVATION = "20% of fish are at the surface and the rest are below the surface. Anna counts 6 fish at the surface. "
SUPPLY = ("2 teams of 3 people shared a house for 4 days. Each person uses 1 blanket per day. "
          "The truck can hold 10 blankets per load. How many loads will it take to transport all the blankets?")
EXPENSES = ("Mira spent 50% of her monthly income on rent and utilities. Her salary was recently increased "
            "by $300 so now her rent and utilities only amount to 25% of her monthly income. "
            "How much was her old monthly income?")


@pytest.mark.parametrize("text,value,ids", [
    (BOOKS + "She paid $10. " + CHANGE, 4, ["single-purchase-tender"]),
    ("Mira received $12. How much money does Mira have?", 12, ["zero-opening-balance"]),
    (BASKET, 6, ["purchase-total-includes-continuation"]),
    (BUDGET, 75, ["complete-budget-expenses"]),
    ("Omar buys 4 kites. The total cost of Omar's items is $40. How much does each kite cost?",
     10, ["complete-purchase-list", "uniform-lot-price"]),
    (EXPENSES, 300, ["unchanged-expense-amount", "income-increase-applies-to-base"]),
    (OBSERVATION + "How many fish are below the surface?", 24, ["complete-visible-count"]),
    (SUPPLY, 3, ["distinct-supply-per-period"]),
])
def test_question_local_interpretation(reg, ordinary, text, value, ids):
    result = solve(text, reg)
    assert result.value == value and result.answer.proof
    assert [a.id for a in result.answer.assumptions] == ids
    for record in assumption_records(result.answer):
        assert record["origin"] == "assumed"
        scope = record["scope"]
        assert scope["question"] == result.question.sentence_index
        assert {s["sentence"] for s in scope["sources"]} == set(record["sentences"])
    for policy, review in ((ordinary, None), (reg, "review-assumptions")):
        pending = solve(text, policy, interpretation=review).answer
        assert not pending.committed and pending.clarification.options
        choice = pending.clarification.options[0].id
        confirmed = solve(text, policy, interpretation=choice)
        assert confirmed.value == value and confirmed.answer.proof
        assert [a.id for a in confirmed.answer.assumptions] == ids
        assert all(a.origin == "confirmed" for a in confirmed.answer.assumptions)
        assert confirmed.store.facts == result.store.facts
        digit = next(ch for ch in text if ch.isdigit())
        changed = text.replace(digit, "8" if digit == "9" else "9", 1)
        assert changed != text
        assert not solve(changed, ordinary, interpretation=choice).answer.committed


def test_payment_identity_keeps_both_sources(ordinary):
    result = solve(BALANCE + "She paid $6 for the books. " + LEFT, ordinary)
    assert result.value == 14 and not result.answer.assumptions
    step = result.answer.proof.steps[0]
    assert step.rule == "payment-settles-purchase"
    assert {f.provenance.sentence for f in step.evidence} == {1, 2}
    assert solve(BALANCE + "She paid $6 for a snack. " + LEFT, ordinary).value == 8


@pytest.mark.parametrize("text", [
    BALANCE + "She paid $10 for the books. " + LEFT,
    BALANCE + "She paid $6. " + LEFT,
    BOOKS + "She paid $10 for a snack. " + CHANGE,
    BOOKS + "She paid $10 yesterday. " + CHANGE,
    BOOKS + "She gave Leo $10. " + CHANGE,
    BOOKS + "She paid $10. She bought a pen for $2. " + CHANGE,
    "Mira had some money. Mira received $12. How much money does Mira have?",
    "Mira ate 3 apples. She bought 5 apples. How many apples does Mira have?",
    "Mira had 1 apple. She ate 3 apples. She bought 5 apples. How many apples does Mira have?",
    "Mira spent $4. She received $12. " + LEFT,
    BASKET.replace("$90", "$54"),
    EXPENSES.replace("her rent and utilities only", "her food and utilities only"),
    EXPENSES.replace("salary", "weekly salary"),
])
def test_incompatible_evidence_cannot_be_confirmed(reg, text):
    for choice in (None, "confirm-assumptions/invalid"):
        assert not solve(text, reg, interpretation=choice).answer.committed


def test_purpose_is_separate_from_site_and_hypothetical_tender(reg):
    result = solve("Mira bought 3 books for school for $2 each. "
                   "If she paid with a $20 bill, how much change will she get back?", reg)
    assert result.value == 14 and result.answer.assumptions
    sources = result.answer.assumptions[0].scope.sources
    assert {s.sentence for s in sources if s.conditional} == {1}
    assert all(not s.site for s in sources)


def test_receipt_recall_independent_of_initial_balance(ordinary):
    for opening in ("", "Mira had some money. ", "Mira had $8. "):
        direct = solve(opening + "Mira received $12. How much money did Mira receive?", ordinary)
        assert direct.value == 12 and not direct.answer.assumptions
    assert solve("Mira had $8. Mira received $12. How much money does Mira have?", ordinary).value == 20


@pytest.mark.parametrize("ask,values", [
    ("How many books do they have in total?", [7, 107]),
    ("What is the average number of books they have?", [3.5, 107 / 3]),
])
def test_rival_rosters_select_numerator_and_denominator(reg, ask, values):
    answer = solve(GROUP + ask, reg).answer
    assert not answer.committed
    choices = answer.clarification.options
    assert [solve(GROUP + ask, reg, interpretation=c.id).value for c in choices] == pytest.approx(values)
    assert not solve(GROUP.replace("Leo", "Anna") + ask, reg, interpretation=choices[0].id).answer.committed
    assert solve(GROUP + "How many books do Mira and Leo have in total?", reg).value == 7


def test_scoped_observation_does_not_close_the_population(ordinary):
    ask = "How many fish does Anna count at the surface?"
    for question in (ask, "How many fish does Anna count?"):
        direct = solve(OBSERVATION + question, ordinary)
        assert direct.value == 6 and not direct.answer.assumptions
        assert [r.kind for r in direct.answer.proof.steps[0].evidence] == ["census-count"]
        assert len(direct.store.by_kind(BatchEvidence)) == 2
    for question in (ask.replace("Anna", "Mira"), ask.replace("at", "below"), ask.replace("fish", "birds"),
                     ask.replace("surface?", "surface yesterday?"), "Anna counts 6 fish at the surface. " + ask):
        assert not solve(OBSERVATION + question, ordinary).answer.committed


def test_reuse_and_replacement_have_distinct_physical_counts(ordinary):
    pending = solve(SUPPLY, ordinary).answer
    assert [solve(SUPPLY, ordinary, interpretation=o.id).value for o in pending.clarification.options] == [3, 1]
    for surface, value in [("1 new blanket per day", 3), ("the same blanket every day", 1)]:
        direct = solve(SUPPLY.replace("1 blanket per day", surface), ordinary)
        assert direct.value == value and not direct.answer.assumptions


def test_later_share_is_evidence_and_constancy_is_an_interpretation(reg):
    result = solve(EXPENSES, reg)
    assert {r.kind for r in result.store.by_kind(ProportionalBaseEvidence)} == {
        "prior-share", "base-increase", "later-share",
    }
    assert result.answer.assumptions[0].sentences == (0, 1)


@pytest.mark.parametrize("stem,expected", [
    ("Mira bought 5 apples today. She ate 3 apples yesterday.", None),
    ("Mira bought 5 apples yesterday. She ate 3 apples today.", 2),
    ("Mira ate 3 apples today. She bought 5 apples yesterday.", 2),
    ("Mira bought 5 apples. She ate 3 apples yesterday.", None),
])
def test_event_times_belong_to_their_predicates(reg, stem, expected):
    result = solve(stem + " How many apples does Mira have?", reg)
    assert result.value == expected
    if expected is not None:
        scope = result.answer.assumptions[0].scope
        assert {s.period for s in scope.sources if s.kind == "Quantity"} == {"today", "yesterday"}


@pytest.mark.parametrize("stem", [
    "Mira paid $6 for the books.",
    "Mira bought 2 books for $3 each. She paid $6 for the books.",
])
def test_payment_amount_is_directly_recallable(ordinary, stem):
    result = solve(stem + " How much did Mira pay for the books?", ordinary)
    assert result.value == 6 and not result.answer.assumptions
    step = result.answer.proof.steps[0]
    assert step.rule == "inference/stated-value" and step.evidence[0].basis == "payment"


def test_story_date_is_part_of_confirmation(ordinary):
    from datetime import date
    text = BOOKS + "She paid $10. " + CHANGE
    request = solve(text, ordinary, reference_date=date(2028, 7, 5)).answer.clarification
    option = request.options[0]
    assert solve(text, ordinary, reference_date=date(2028, 7, 5), interpretation=option.id).value == 4
    assert not solve(text, ordinary, reference_date=date(2028, 7, 6), interpretation=option.id).answer.committed


def test_calendar_choice_only_if_the_duration_changes(ordinary):
    text = ("Nora feeds milk to the cats in January and February. She gives them 1/4 cup of milk "
            "in the morning and 3/4 cup of milk in the afternoon. How many cups of milk will she need for both months?")
    pending = solve(text, ordinary).answer
    assert not pending.committed
    results = [solve(text, ordinary, interpretation=o.id) for o in pending.clarification.options]
    assert [r.value for r in results] == [59, 60]
    assert all(r.answer.assumptions[0].origin == "confirmed" for r in results)
    direct = solve(text.replace("January and February", "April and May"), ordinary)
    assert direct.value == 61 and not direct.answer.assumptions


def test_withdrawal_after_a_purchase_cannot_spend_a_later_receipt(reg):
    opening = "Mira had $10. She bought 2 books for $4 each. "
    assert not solve(opening + "She spent $5. She received $10. " + LEFT, reg).answer.committed
    assert solve(opening + "She received $10. She spent $5. " + LEFT, reg).value == 7
    assert not solve(opening + "She spent $5 yesterday. She received $10 today. " + LEFT, reg).answer.committed
