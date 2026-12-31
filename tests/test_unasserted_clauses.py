"""A clause whose truth its sentence withholds is not evidence for any reader."""
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve

# Folded facts and facts read by pattern rules take different routes.
CLAIMS = [
    ("Mira has 7 mugs", "How many mugs does Mira have?", 7),
    ("Mira bought 7 pens", "How many pens did Mira buy?", 7),
    ("Mira earns $9 per hour", "How much does Mira earn in 2 hours?", 18),
    ("Mira ran 24 miles in 6 days", "How many miles did Mira run in 2 days?", 8),
    ("Mira is 14 years old", "How old is Mira?", 14),
    ("there are 7 pens in the box", "How many pens are in the box?", 7),
    ("Mira has 4 pens more than Aven. Aven has 3 pens", "How many pens does Mira have?", 7),
    ("Mira has twice as many pens as Aven. Aven has 4 pens", "How many pens does Mira have?", 8),
    ("the pens cost $2 each. Mira buys 4 pens", "How much does Mira spend?", 8),
]


@pytest.fixture(scope="module")
def registry():
    return load_project(Path("projects/curated")).registry


@pytest.mark.parametrize("claim,question,value", CLAIMS)
@pytest.mark.parametrize("frame", [
    "It is true that", "It is a fact that", "It is clear that",
    # An evaluation takes the clause for granted, even when it is denied.
    "It is good that", "It is not bad that",
])
def test_an_affirmed_or_presupposed_clause_is_evidence(registry, frame, claim, question, value):
    assert solve(f"{frame} {claim}. {question}", registry).value == pytest.approx(value)


@pytest.mark.parametrize("claim,question,value", CLAIMS)
@pytest.mark.parametrize("frame", [
    "It is false that", "It is not true that", "It isn't true that", "It was never true that",
    "It is no longer true that", "It is hardly true that", "It is not the case that", "It is not a fact that",
    "It is not correct that", "It is not certain that", "It is not known that", "It is possible that",
    "It is false", "It is not true",
])
def test_a_withheld_clause_supports_no_answer(registry, frame, claim, question, value):
    result = solve(f"{frame} {claim}. {question}", registry)
    assert not result.answer.committed, result.answer


@pytest.mark.parametrize("claim,question", [
    ("Rex is a dog", "Is Rex a dog?"),
    ("Mira likes music", "Does Mira like music?"),
])
def test_denying_a_clause_does_not_assert_its_opposite(registry, claim, question):
    assert solve(f"It is true that {claim}. {question}", registry).value == "yes"
    assert solve(f"It is not true that {claim}. {question}", registry).value == "undetermined"


def test_only_the_withheld_clause_loses_its_facts(registry):
    text = "Mira has 7 mugs. It is not true that Aven likes music. "
    assert solve(text + "How many mugs does Mira have?", registry).value == 7


def test_reported_speech_keeps_its_own_treatment(registry):
    text = "Aven said that there are 7 pens in the box. How many pens are in the box?"
    assert solve(text, registry).value == 7
