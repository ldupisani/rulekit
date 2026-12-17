"""Attribute subsets need a compatible collection and cannot exceed its size.

An anaphor requires one prior collection. The complement subtracts only the
queried subset, even if the text describes other attributes too.
"""

import pytest

from rulekit.kernel.engine import solve
from rulekit.kernel.model import PartitionQuantity


def test_direct_partition_answer(full_registry):
    r = solve(
        "There are 20 marbles. Ten of them are red. How many marbles are red?",
        full_registry,
    )
    assert r.answer.value == 10


def test_complement_answer(full_registry):
    r = solve(
        "There are 20 marbles. Ten of them are red. How many marbles are not red?",
        full_registry,
    )
    assert r.answer.value == 10


@pytest.mark.parametrize("attribute, expected", [("red", 30), ("green", 18)])
def test_coordinated_fraction_is_a_direct_partition(full_registry, attribute, expected):
    result = solve(
        "There are 60 marbles. 12 of them are blue, and half of them are red. "
        f"The rest are green. How many of the marbles are {attribute}?",
        full_registry,
    )
    assert result.value == expected, result.answer


def test_complement_uses_exact_total_not_enumeration(full_registry):
    # 30 total, 12 are red — "not red" is exactly 18 regardless of how many
    # OTHER colors exist among them (never an exhaustive-enumeration guess)
    r = solve(
        "There are 30 marbles. Twelve of them are blue. How many marbles are not blue?",
        full_registry,
    )
    assert r.answer.value == 18


def test_no_partition_premise_declines(full_registry):
    # the ask shape exists but no partition fact backs the asked attribute
    r = solve(
        "There are 20 marbles. How many marbles are red?",
        full_registry,
    )
    assert r.answer.kind == "decline"


def test_ambiguous_collection_declines(full_registry):
    # two prior collections in play ("marbles" and "books") — 'them' cannot
    # resolve to a unique pool, so the partition stays unresolved and the
    # guard vetoes ANY commit in the document (definitive-or-decline)
    r = solve(
        "There are 20 marbles. There are 15 books. Ten of them are red. "
        "How many books are there?",
        full_registry,
    )
    assert r.answer.kind == "decline"


@pytest.mark.parametrize("question", [
    "How many marbles are red?",
    "How many marbles are not red?",
    "How many red marbles are there?",
])
def test_same_measure_does_not_disambiguate_a_pronoun(full_registry, question):
    # A definite noun can state a count directly. A pronoun still needs
    # a unique antecedent, even if the count would fit only one holder.
    result = solve(
        f"Tom has 12 marbles. Sam has 8 marbles. Ten of them are red. {question}",
        full_registry,
    )
    assert not result.answer.committed
    assert not any(p.collection == "marble" for p in result.store.by_kind(PartitionQuantity))


@pytest.mark.parametrize("premises,noun,attribute,part,remaining", [
    ("There are 50 rooms. 19 of those are vacant.", "rooms", "vacant", 19, 31),
    ("There are 18 seats. Half of them are vacant.", "seats", "vacant", 9, 9),
    ("There are 12 chairs. 12 of the chairs are vacant.", "chairs", "vacant", 12, 0),
    ("There are 20 rooms. 6 of those are vacant. The rest are occupied.",
     "rooms", "occupied", 14, 6),
    ("There are 24 books. 7 of them are blue.", "books", "blue", 7, 17),
])
def test_attribute_word_order_preserves_subset_and_complement(
    registry, premises, noun, attribute, part, remaining
):
    for question, expected in [
        (f"How many {attribute} {noun} are there?", part),
        (f"How many {noun} are {attribute}?", part),
        (f"How many {noun} are not {attribute}?", remaining),
    ]:
        result = solve(f"{premises} {question}", registry)
        assert result.value == expected, (question, result.answer)
        assert not result.deficiencies()


@pytest.mark.parametrize("premises,noun,attribute", [
    ("19 of those are vacant.", "rooms", "vacant"),
    ("There are 20 books. There are 50 rooms. 19 of those are vacant.", "rooms", "vacant"),
    ("There are 50 rooms. 19 of the seats are vacant.", "rooms", "vacant"),
    ("There are 50 rooms. 19 of those are vacant.", "rooms", "occupied"),
    ("There are 50 books. 19 of those are vacant.", "books", "vacant"),
    ("There are 10 rooms. 19 of those are vacant.", "rooms", "vacant"),
    ("There are 10 marbles. 11 of the marbles are red.", "marbles", "red"),
    ("There are 8 seats. 125% of them are vacant.", "seats", "vacant"),
])
def test_partition_questions_decline_without_a_compatible_bounded_subset(
    registry, premises, noun, attribute
):
    for question in [
        f"How many {attribute} {noun} are there?",
        f"How many {noun} are {attribute}?",
        f"How many {noun} are not {attribute}?",
    ]:
        result = solve(f"{premises} {question}", registry)
        assert not result.answer.committed, (question, result.answer)


@pytest.mark.parametrize("group", ["them", "the animals"])
def test_oversized_membership_does_not_create_an_independent_holding(registry, group):
    result = solve(f"There are 7 animals. 9 of {group} are dogs. How many dogs are there?", registry)
    assert not result.answer.committed
