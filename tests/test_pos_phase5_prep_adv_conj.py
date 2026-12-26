"""Phase 5 tests: guarded prep->+adv, prep->+conj, and mixed spatial/temporal prepositions."""
from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import analyze, solve

CURATED = Path("projects/curated")


@pytest.fixture(scope="module")
def curated_reg():
    return load_project(CURATED).registry


@pytest.mark.parametrize(
    "sentence,surface,expected_sense",
    [
        # Intransitive particle adverbs vs object-bearing prepositions (zero deficiencies!)
        ("Tom walked in.", "in", "adverb"),
        ("Tom walked in and sat down.", "in", "adverb"),
        ("Tom kept 5 books in 2 boxes.", "in", "preposition"),
        ("How much did Tom pay in total?", "in", "preposition"),
        ("Mary stayed behind.", "behind", "adverb"),
        ("Mary stood behind the house.", "behind", "preposition"),
        ("Tom climbed aboard.", "aboard", "adverb"),
        ("Tom climbed aboard the train.", "aboard", "preposition"),
        ("Tom walked around for 2 hours.", "around", "adverb"),
        ("Tom walked around the park.", "around", "preposition"),
        ("Lina walked across.", "across", "adverb"),
        ("Lina walked across the street.", "across", "preposition"),
        ("Omar came along.", "along", "adverb"),
        ("Omar walked along the river.", "along", "preposition"),
        ("The train went through.", "through", "adverb"),
        ("The train went through the tunnel.", "through", "preposition"),
        ("Tom passed by.", "by", "adverb"),
        ("Tom sat by the river.", "by", "preposition"),
        ("The game is over.", "over", "adverb"),
        ("Tom jumped over the fence.", "over", "preposition"),
        ("Later on, Mary bought 4 books.", "on", "adverb"),
        ("The book is on the desk.", "on", "preposition"),
        ("The bird flew above.", "above", "adverb"),
        ("The bird flew above the house.", "above", "preposition"),
        ("The tunnel runs below.", "below", "adverb"),
        ("The fish swam below the boat.", "below", "preposition"),
        ("The ship sailed beyond.", "beyond", "adverb"),
        ("The park sits beyond the river.", "beyond", "preposition"),
        ("Tom stayed within.", "within", "adverb"),
        ("Tom stayed within the park.", "within", "preposition"),
        ("Mary walked alongside.", "alongside", "adverb"),
        ("Mary walked alongside the road.", "alongside", "preposition"),
        ("Tom hid underneath.", "underneath", "adverb"),
        ("Tom hid underneath the table.", "underneath", "preposition"),
        # Temporal subordinators (conjunction before finite clause vs preposition before NP/gerund/time)
        ("After Tom bought 5 books, he read 2 books.", "After", "conjunction"),
        ("Tom slept after 3 hours.", "after", "preposition"),
        ("After downloading 30 files, Tom slept.", "After", "preposition"),
        ("Before Mary arrived, Tom left.", "Before", "conjunction"),
        ("Tom finished before noon.", "before", "preposition"),
        ("Tom sold 4 books the year before.", "before", "adverb"),
        ("Tom waited until Mary arrived.", "until", "conjunction"),
        ("Tom worked until Friday.", "until", "preposition"),
        ("Mary waited till the bell rang.", "till", "conjunction"),
        ("Mary worked till noon.", "till", "preposition"),
        # Guarded for / except (preposition everywhere except clausal usage)
        ("Tom bought 3 apples for 5 dollars.", "for", "preposition"),
        ("Tom slept, for he was tired.", "for", "conjunction"),
        ("Everyone except Tom arrived.", "except", "preposition"),
        ("Tom agreed, except that he was tired.", "except", "conjunction"),
        # Mixed spatial/temporal prepositions (near, inside, outside, past)
        ("Tom stood near.", "near", "adverb"),
        ("The park is near.", "near", "adjective"),
        ("The near side is red.", "near", "adjective"),
        ("Tom stood near the park.", "near", "preposition"),
        ("Tom went inside.", "inside", "adverb"),
        ("The inside of the box is red.", "inside", "noun"),
        ("Tom sat inside the room.", "inside", "preposition"),
        ("Mary went outside.", "outside", "adverb"),
        ("The outside wall is tall.", "outside", "adjective"),
        ("The outside of the box is blue.", "outside", "noun"),
        ("Mary sat outside the house.", "outside", "preposition"),
        ("Tom walked past.", "past", "adverb"),
        ("In the past, Tom lived in Rome.", "past", "noun"),
        ("Tom worked for the past 3 days.", "past", "adjective"),
        ("Tom walked past the shop.", "past", "preposition"),
    ],
)
def test_phase5_disambiguation(
    curated_reg, sentence: str, surface: str, expected_sense: str
) -> None:
    reading = analyze(sentence, curated_reg)
    defs = reading.deficiencies()
    assert not any("no information" in d.lower() or "ambiguous" in d.lower() for d in defs), (
        f"Unexpected deficiencies for {sentence!r}: {defs}"
    )
    matched = [u for u in reading.units if surface.lower() in u.surface.lower().split()]
    assert matched, f"Surface {surface!r} not found in {[u.surface for u in reading.units]}"
    if any(u.sense() == expected_sense for u in matched):
        return
    if expected_sense == "adjective" and any(
        u.sense() == "noun"
        and (
            surface.lower() in [str(a).lower() for a in u.features.get("attributes", ())]
            or str(u.features.get("qualifier", "")).lower() == surface.lower()
        )
        for u in matched
    ):
        return
    pytest.fail(
        f"Expected {surface!r} -> {expected_sense!r} in {sentence!r}, got "
        f"{[(u.surface, u.sense(), u.senses()) for u in matched]}"
    )


@pytest.mark.parametrize(
    "sentence",
    [
        "Tom walked in.",
        "Mary stayed behind.",
        "Tom climbed aboard.",
        "Tom went inside.",
        "Mary walked past.",
    ],
)
def test_phase5_particle_adverbs_have_zero_deficiencies(curated_reg, sentence: str) -> None:
    reading = analyze(sentence, curated_reg)
    assert reading.deficiencies() == [], f"Unexpected deficiencies for {sentence!r}: {reading.deficiencies()}"
