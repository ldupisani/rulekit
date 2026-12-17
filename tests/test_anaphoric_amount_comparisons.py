"""An implicit amount needs a unique compatible comparison in earlier discourse."""

import pytest

from rulekit.kernel.engine import solve
from rulekit.kernel.model import Quantity, Relation


RULE = "arithmetic/anaphoric-multiplier-standard-as-much"


def _john_quantities(result):
    return [
        (q.verb, q.measure, q.value)
        for q in result.store.by_kind(Quantity)
        if q.entity == "john"
    ]


@pytest.mark.parametrize(
    "premises, question, verb, measure",
    [
        ("Mary paid 4 dollars. John paid thrice as much.",
         "How much did John pay?", "pay", "dollar"),
        ("Mary paid 4 dollars. John pays three times as much.",
         "How much does John pay?", "pay", "dollar"),
        ("Mary owns 4 dollars. John has thrice as much.",
         "How many dollars does John have?", "have", "dollar"),
        ("Mary earned 4 dollars. John earned thrice as much.",
         "How many dollars did John earn?", "earn", "dollar"),
        ("Mary drank 4 liters. John drank three times as much.",
         "How many liters did John drink?", "drink", "liter"),
        ("Mary spent 4 hours. John spent thrice as much.",
         "How many hours did John spend?", "spend", "hour"),
    ],
)
def test_implicit_amount_retains_action_and_unit(registry, premises, question, verb, measure):
    result = solve(f"{premises} {question}", registry)
    assert result.value == 12
    assert _john_quantities(result) == [(verb, measure, 12)]
    assert not result.deficiencies() and not result.store.collisions


@pytest.mark.parametrize(
    "opening",
    [
        "",
        "Mary has 4 books.",
        "Mary walked 4 miles.",
        "Mary paid 4 hours.",
        "Mary wanted 4 dollars.",
        "Mary earned 4 dollars.",
        "Mary paid 4 dollars. Dena paid 2 dollars.",
        "Mary paid 4 dollars. Dena paid 4 dollars.",
    ],
)
def test_payment_needs_one_compatible_antecedent(registry, opening):
    result = solve(f"{opening} John paid thrice as much. How much did John pay?", registry)
    assert any(r.provenance.source == RULE for r in result.store.by_kind(Relation))
    assert not _john_quantities(result)
    assert not result.answer.committed


def test_implicit_amount_filters_before_arbitration(registry):
    text = (
        "Mary paid 4 dollars. Dena earned 3 dollars. Fia has 7 books. "
        "John paid thrice as much. How much did John pay?"
    )
    result = solve(text, registry)
    assert result.value == solve(text, registry, tracing=False).value == 12
    observation = next(
        o for o in result.log.journal.observations if o.source == "relation-anaphor-quantity"
    )
    assert observation.winner == "mary·dollar"
    assert {c.key: c.eliminated_by for c in observation.candidates} == {
        "mary·dollar": None,
        "dena·dollar": "filter:compatible_action",
        "fia·book": "filter:compatible_measure",
    }


@pytest.mark.parametrize("item", ["books", "chickens", "cakes", "glasses"])
def test_object_counts_require_as_many(registry, item):
    text = f"Mary has 4 {item}. John has thrice as much. How many {item} does John have?"
    amount = solve(text, registry)
    assert not _john_quantities(amount)
    assert not amount.answer.committed
    count = solve(text.replace("as much", "as many"), registry)
    assert _john_quantities(count) == [("have", registry.plural_to_singular[item], 12)]
    assert count.value == 12


@pytest.mark.parametrize(
    "action, unit",
    [("drank", "dollars"), ("spent", "gallons"), ("earned", "liters")],
)
def test_action_restricts_the_inherited_unit(registry, action, unit):
    result = solve(f"Mary {action} 4 {unit}. John {action} thrice as much.", registry)
    assert any(q.entity == "mary" for q in result.store.by_kind(Quantity))
    assert any(r.provenance.source == RULE for r in result.store.by_kind(Relation))
    assert not _john_quantities(result)


def test_desire_does_not_assert_an_actual_amount(registry):
    result = solve("Mary paid 4 dollars. John wanted thrice as much.", registry)
    assert not any(r.provenance.source == RULE for r in result.store.by_kind(Relation))
    assert not _john_quantities(result)
