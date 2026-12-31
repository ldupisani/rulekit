"""A denied rate or unit price is not evidence for the amount it names."""
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve
from rulekit.kernel.model import Price, Rate


@pytest.fixture(scope="module")
def registry():
    return load_project(Path("projects/curated")).registry


def facts(registry, text, kind):
    return solve(text, registry).store.by_kind(kind)


@pytest.mark.parametrize("premise,question", [
    ("Mira {} $15 per hour.", "How much does Mira earn in 4 hours?"),
    ("Mira {} $15 per hour.", "How many hours does it take Mira to earn $60?"),
    ("Mira {} $15 per hour. Mira works 4 hours.", "How much does Mira earn?"),
])
@pytest.mark.parametrize("verb,known", [
    ("earns", True), ("usually earns", True), ("barely earns", True),
    ("does not earn", False), ("doesn't earn", False), ("did not earn", False), ("never earns", False),
    ("no longer earns", False), ("rarely earns", False), ("seldom earns", False), ("hardly ever earns", False),
])
def test_only_an_affirmed_wage_supports_a_calculation(registry, premise, question, verb, known):
    text = premise.format(verb)
    assert bool(facts(registry, text, Rate)) is known
    assert solve(f"{text} {question}", registry).answer.committed is known


@pytest.mark.parametrize("affirmed,denied,question,value", [
    ("The machine makes 6 toys per hour.", "The machine does not make 6 toys per hour.",
     "How many toys does the machine make in 3 hours?", 18),
    ("Aven rakes 4 lawns per week.", "Aven never rakes 4 lawns per week.",
     "How many lawns does Aven rake per week?", 4),
    ("Aven ran 24 miles in 6 days.", "Aven did not run 24 miles in 6 days.",
     "How many miles did Aven run in 3 days?", 12),
    ("Lena read 30 pages in 5 hours.", "Lena did not read 30 pages in 5 hours.",
     "How long will it take Lena to read 12 pages?", 2),
])
def test_denied_output_and_interval_rates_decline(registry, affirmed, denied, question, value):
    assert solve(f"{affirmed} {question}", registry).value == pytest.approx(value)
    assert not solve(f"{denied} {question}", registry).answer.committed


@pytest.mark.parametrize("price,known", [
    ("The mugs cost $4 each.", True), ("The mugs are $4 each.", True), ("A mug costs $4.", True),
    ("The mugs do not cost $4 each.", False), ("The mugs never cost $4 each.", False),
    ("The mugs are not $4 each.", False), ("A mug does not cost $4.", False),
])
def test_only_an_affirmed_unit_price_supports_a_total(registry, price, known):
    assert bool(facts(registry, price, Price)) is known
    result = solve(f"{price} Aven buys 3 mugs. How much does Aven spend?", registry)
    assert result.answer.committed is known
    if known:
        assert result.value == 12


@pytest.mark.parametrize("text", [
    # The denied predicate belongs to another verb, clause or sentence.
    "Mira does not pay rent and earns $15 per hour.",
    "Although Mira does not like music, Mira earns $15 per hour.",
    "Mira earns $15 per hour, but Aven does not.",
    "Mira rarely sings and earns $15 per hour.",
    "Mira earns $15 per hour and rarely sings.",
    "Mira does not like music. Mira earns $15 per hour.",
    "Mira earns $15 per hour. Mira does not like music.",
])
def test_an_unrelated_denial_keeps_the_rate(registry, text):
    assert solve(f"{text} How much does Mira earn in 4 hours?", registry).value == 60


@pytest.mark.parametrize("text", [
    # One negated auxiliary covers every bare verb coordinated under it.
    "Mira did not work or earn $15 per hour.",
    # "Never" can cover both verbs, so the scope stays unresolved.
    "Mira never sings and earns $15 per hour.",
    "Mira did not earn $15 per hour, but Aven did.",
    "Mira does not think she earns $15 per hour.",
])
def test_a_shared_or_unclear_denial_withholds_the_rate(registry, text):
    assert not solve(f"{text} How much does Mira earn in 4 hours?", registry).answer.committed


@pytest.mark.parametrize("text", [
    "Mira does not earn $15 per hour. Mira earns $20 per hour.",
    "Mira earns $20 per hour. Mira does not earn $15 per hour.",
])
def test_a_denied_rate_does_not_compete_or_disappear(registry, text):
    """The affirmed rate is the only fact; the denied amount stays unaccounted for."""
    rate, = facts(registry, text, Rate)
    assert rate.value == 20
    assert not solve(f"{text} How much does Mira earn in 4 hours?", registry).answer.committed
