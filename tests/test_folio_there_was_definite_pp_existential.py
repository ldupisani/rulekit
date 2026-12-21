"""Reader 37: ``There was a/an CLS PREPOSITION the DESCRIPTION``."""


import pytest

from scratch_support import scratch_registry
from rulekit.kernel.engine import solve
from rulekit.kernel.model import Existential


SOURCE = "logic/existential-there-was-indefinite-definite-pp"


def _facts(text: str) -> list[Existential]:
    return [
        fact for fact in solve(text, scratch_registry(), tracing=False).store.by_kind(Existential)
        if fact.provenance.source == SOURCE
    ]


def test_emits_the_exact_existential_without_a_witness() -> None:
    facts = _facts("There was a lantern festival near the oldest city park.")
    assert [(f.cls, f.pred, f.polarity) for f in facts] == [
        ("lantern festival", "near oldest city park", True),
    ]


def test_historical_existence_cannot_answer_present_ask() -> None:
    result = solve(
        "There was a dog on the smallest race track. "
        "Is it true that Some dogs are on the smallest race track?",
        scratch_registry(),
    )
    assert result.value == "undetermined"


def test_changed_description_remains_undetermined() -> None:
    result = solve(
        "There was a dog on the smallest race track. "
        "Is it true that Some dogs are on the largest race track?",
        scratch_registry(),
    )
    assert result.value == "undetermined"


@pytest.mark.parametrize(
    "surface",
    [
        "There is a dog on the smallest track.",
        "There were dogs on the smallest track.",
        "There was a dog in London.",
        "There was a dog on a small track.",
        "There was the dog on the smallest track.",
        "There was no dog on the smallest track.",
        "There was a dog and cat on the smallest track.",
        "There was a dog on the smallest and oldest track.",
        "There was a dog on the 2 smallest tracks.",
        "There was a cat beside the 3 small watches.",
        "There was a dog on the smallest track in Rome.",
        "There was a dog on the smallest track that closed.",
        "There was a dog on the smallest track",
        "Here was a dog on the smallest track.",
    ],
)
def test_adjacent_constructions_stay_unread(surface: str) -> None:
    assert _facts(surface) == []
