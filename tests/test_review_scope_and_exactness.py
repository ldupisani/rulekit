"""Commitment requires a local role, a definite capacity and a supported scope."""
import pytest

from rulekit.kernel.engine import solve
from rulekit.kernel.model import Quantity


@pytest.mark.parametrize("text,expected", [
    ("There were 50 installments by my vacation. How many installments does my vacation have?", None),
    ("There are 9 books by my vacation. How many books does my vacation have?", None),
    ("There are 12 marbles in the box. How many marbles are in the box?", 12),
    ("There are 12 marbles near the box. How many marbles are in the box?", None),
])
def test_time_boundary_cannot_become_holder(registry, text, expected):
    result = solve(text, registry)
    assert result.value == expected
    assert all(q.entity != "vacation" for q in result.store.by_kind(Quantity))


@pytest.mark.parametrize("first,second", [
    ("can", "can"), ("may", "should"), ("might", "can"), ("can", "must"), ("could", "can"),
])
def test_booking_requires_established_capacity(registry, first, second):
    result = solve("Mira is booking rooms for a group of 19 guests. Each room has three beds, "
                   f"which {first} fit two guests each, and a couch, which {second} fit one guest. "
                   "How many rooms does Mira need to book?", registry)
    assert result.value == (3 if first == second == "can" else None)


@pytest.mark.parametrize("text,measure,value", [
    ("The administration collects 1 backpack with 17 blades and 50 canteens with 9 seats each.",
     "backpack", 1),
    ("Mira has 3 cars with 4 wheels each.", "car", 3),
    ("Maria gave 6 buttons each to 4 students.", "button", 24),
])
def test_each_does_not_promote_a_component_to_recipient(registry, text, measure, value):
    result = solve(text, registry)
    assert [q.value for q in result.store.by_kind(Quantity) if q.measure == measure] == [value]



@pytest.mark.parametrize("recipients,expected", [
    ("each to 3 students", [12]),
    ("to each of the 3 students", [12]),
    ("each to 3 students and 4 workers", []),
    ("each to 3 students, 4 workers and 5 teachers", []),
])
def test_a_partial_recipient_list_cannot_supply_the_multiplier(registry, recipients, expected):
    result = solve(f"Mira gave 4 buttons {recipients}.", registry)
    assert [q.value for q in result.store.by_kind(Quantity) if q.measure == "button"] == expected
