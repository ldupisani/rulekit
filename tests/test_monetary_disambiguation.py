"""Financial context must belong to the amount being interpreted."""

from dataclasses import replace

import pytest

from rulekit.kernel.engine import solve
from rulekit.kernel.facts import FactStore
from rulekit.kernel.measures import _resolve_measure
from rulekit.kernel.model import AccountEntry, Expenditure, Price, Provenance, Quantity


@pytest.mark.parametrize("other", [
    "Mary bought a book for 5 dollars.",
    "Mary spent 5 pounds.",
    "Mary earned 5 pounds.",
    "Mary bought a book for 5 pounds.",
    "A book costs 5 pounds.",
])
def test_an_unrelated_transaction_cannot_interpret_a_holding(registry, other):
    result = solve(f"Sam has 3 pounds. {other} How much money does Sam have?", registry)
    assert not result.answer.committed
    assert "ambiguous" in result.answer.reason
    assert any(
        decision.source == "answer/resolve-measure" and decision.reason == "filtered-out"
        for decision in result.log.journal.observations
    )


@pytest.mark.parametrize("transaction, expected", [
    ("He spent 5 pounds.", 15),
    ("Sam paid 5 pounds.", 15),
    ("Sam earned 5 pounds.", 25),
    ("Sam bought a book for 5 pounds.", 15),
    ("He bought a book for 5 pounds.", 15),
    ("Sam bought 2 books for 3 pounds each.", 14),
    ("Sam bought 3 books for 5 pounds each. Sam bought 1 book for 5 pounds.", 0),
    ("Sam bought a book for 5 dollars.", None),
    ("Sam spent 5 dollars.", None),
    ("Sam spent 5 pounds yesterday.", None),
    ("Sam bought a book for 5 pounds yesterday.", None),
    ("Sam will spend 5 pounds.", None),
    ("Sam will buy a book for 5 pounds.", None),
    ("Sam can spend 5 pounds.", None),
    ("Sam could buy 2 books for 3 pounds each.", None),
    ("Sam paid 2 pounds. Sam will buy a book for 5 pounds.", None),
    ("Sam spent 2 pounds yesterday. Sam spent 1 pound.", None),
    ("Sam spent 2 pounds. Sam spent 1 pound.", 17),
    ("Mary paid 5 pounds.", None),
    ("Mary bought a book for 5 dollars.", None),
    ("Mary bought a book for 5 pounds.", None),
])
def test_balance_requires_its_own_currency_evidence(registry, transaction, expected):
    result = solve(f"Sam has 20 pounds. {transaction} How much money does Sam have left?", registry)
    assert result.value == expected
    assert result.answer.committed == (expected is not None)
    # A local interpretation must leave the original holding unchanged.
    opening, = [q for q in result.store.by_kind(Quantity) if q.provenance.sentence == 0]
    assert opening.measure_sub_sense is None


def test_a_combined_ask_needs_support_for_every_holder(registry):
    story = "Sam has 20 pounds. Sam spent 2 pounds. Mary has 3 pounds."
    assert solve(f"{story} How much money does Sam have?", registry).value == 18
    assert not solve(f"{story} How much money does Mary have?", registry).answer.committed
    assert not solve(f"{story} How much money do they have altogether?", registry).answer.committed
    assert solve(f"{story} How much did Sam spend?", registry).value == 2


@pytest.mark.parametrize("transaction", [
    "Sam spent 5 pounds.",
    "Sam bought a book for 5 pounds.",
])
def test_an_explicit_denomination_is_a_constraint(registry, transaction):
    story = f"Sam has 20 dollars. {transaction}"
    assert solve(f"{story} How much did Sam spend?", registry).value == 5
    assert solve(f"{story} How many pounds did Sam spend?", registry).value == 5
    assert not solve(f"{story} How many dollars did Sam spend?", registry).answer.committed
    assert not solve(f"{story} How much money does Sam have left?", registry).answer.committed


def test_price_and_mass_keep_their_own_readings(registry):
    purchase = solve("Sam bought a book for 5 pounds. How much did Sam pay?", registry)
    assert purchase.value == 5
    price, = purchase.store.by_kind(Price)
    assert price.measure == "pound"
    assert solve("Sam has 3 dollars. Mary weighs 2 pounds. How much money does Sam have?",
                 registry).value == 3
    assert solve("Sam weighs 20 pounds. Sam paid 5 pounds. How much did Sam pay?",
                 registry).value == 5
    exchange = solve("Sam bought a book for 5 pounds of flour. How much did Sam pay?", registry)
    assert not exchange.answer.committed
    assert not exchange.store.by_kind(Price)


def test_price_requires_one_matching_purchase_occurrence(registry):
    holding = Quantity(Provenance("opening", 0), "sam", "pound", 20)
    source = Provenance("purchase", 1)
    book = Quantity(source, "sam", "book", 1, "buy", occurrence=1)
    price = Price(source, "book", 5, occurrence=1, measure="pound")

    def resolve(*purchases):
        return _resolve_measure("money", FactStore([holding, price, *purchases]), registry, entity="sam")

    assert resolve(book) == "pound"
    assert resolve(replace(book, occurrence=2)) is None
    assert resolve(replace(book, measure_qualifier="blue")) is None
    assert resolve(book, replace(book, entity="mary", entity_ref=None)) is None


def test_account_or_unattached_cost_cannot_identify_cash(registry):
    opening = Quantity(Provenance("opening", 0), "sam", "pound", 20)
    source = Provenance("purchase", 1)
    for evidence in (
        AccountEntry(source, "limit", 0, entity="sam", measure="pound", value=50),
        Price(source, "book", 5, measure="pound"),
        Expenditure(source, "mary", "book", "buy", 5, "pound"),
    ):
        store = FactStore([opening, evidence])
        assert _resolve_measure("money", store, registry, entity="sam") is None


def test_same_head_requires_matching_identity_time_and_assumption_scope(registry):
    holding = Quantity(Provenance("opening", 0), "friend", "pound", 20, owner="sam")
    payment = Quantity(Provenance("payment", 1), "friend", "pound", 3, "pay",
                       occurrence=1, owner="sam", measure_sub_sense="currency")

    def resolve(event):
        return _resolve_measure("currency", FactStore([holding, event]), registry, entity="friend")

    assert resolve(payment) == "pound"
    assert resolve(replace(payment, owner="mary", entity_ref=None)) is None
    assert resolve(replace(payment, time="yesterday")) is None
    assert resolve(replace(payment, provenance=replace(payment.provenance, assumption=True))) is None
