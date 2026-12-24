"""Broad count readers must preserve restrictions even without specialist asks."""
from dataclasses import replace

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve
from rulekit.kernel.patterns import match_ask


@pytest.fixture(scope="module")
def registry():
    return load_project("projects/curated").registry


_SALES = ("John sells 2 more than twice the number of boxes Mira sells in 1 day. "
          "If Mira sells 4 boxes of chocolate per day, how many boxes does John sell ")


@pytest.mark.parametrize("specialist,story", [
    ("ask/stated-activity-rate", _SALES + "per month?"),
    ("ask/how-many-attribute-partition-there", "There are 8 apples. How many red apples are there?"),
    ("ask/stated-calibrated-output",
     "Nora produces 2 liters. How many liters does Nora produce for each kilogram of clay?"),
])
def test_specialist_decline_survives_removal(registry, specialist, story):
    s = solve(story, registry)
    assert match_ask(s.question, registry, store=s.store)[0].id == specialist
    assert not s.answer.committed
    reduced = replace(registry, asks=tuple(a for a in registry.asks if a.id != specialist))
    assert not solve(story, reduced).answer.committed


@pytest.mark.parametrize("basis", [
    "per kilogram of clay", "for every kilogram of clay", "from each kilogram of clay",
    "from a kilogram of clay", "per hour", "per day", "for each batch", "monthly",
])
def test_plain_amount_is_not_a_rate(registry, basis):
    text = "Nora produces 2 liters. How many liters does Nora produce"
    assert solve(text + "?", registry).value == 2
    assert not solve(f"{text} {basis}?", registry).answer.committed


@pytest.mark.parametrize("item,restriction", [
    ("apples", "that are red"), ("books", "about birds"), ("pencils", "for Leo"),
])
def test_existential_subset(registry, item, restriction):
    text = f"There are 8 {item}. How many {item} are there"
    assert solve(text + "?", registry).value == 8
    assert not solve(f"{text} {restriction}?", registry).answer.committed


def test_rate_basis(registry):
    assert solve(_SALES + "per day?", registry).value == 10
    assert not solve(_SALES + "monthly?", registry).answer.committed


@pytest.mark.parametrize("marker", ["in the beginning", "originally"])
def test_unclaimed_opening_cannot_use_current_balance(registry, marker):
    text = f"Nadia found 8 shells and had 20 shells left. How many shells did Nadia have {marker}?"
    result = solve(text, registry)
    assert result.value == 12
    target = match_ask(result.question, registry, store=result.store)[0].id
    reduced = replace(registry, asks=tuple(a for a in registry.asks if a.id != target))
    assert not solve(text, reduced).answer.committed


@pytest.mark.parametrize("alternative", [
    "How many dollars did Leo pay on Thursday?",
    "How many dollars does Bira pay on Thursday?",
    "How many euros did Bira pay on Thursday?",
    "How many dollars did Bira pay on Monday?",
])
def test_payment_needs_its_own_actor_time_and_currency(registry, alternative):
    account = ("Bira owed 30 dollars. Bira paid 10 dollars of it on Tuesday "
               "and 6 dollars of it on Thursday. ")
    result = solve(account + "How many dollars did Bira pay on Thursday?", registry)
    assert result.value == 6
    assert result.answer.proof.steps[0].evidence[0].time == "thursday"
    assert not solve(account + alternative, registry).answer.committed


def test_same_day_competing_payments_cannot_be_selected_by_value(registry):
    account = ("Bira owed 30 dollars. Bira paid 6 dollars of it on Thursday "
               "and 6 dollars of it on Thursday. ")
    assert not solve(account + "How many dollars did Bira pay on Thursday?", registry).answer.committed
