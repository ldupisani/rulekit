"""Phase 4 tests: adj<->adv, compass directions, overtime, right, and last."""
from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import analyze

CURATED = Path("projects/curated")


@pytest.fixture(scope="module")
def curated_reg():
    return load_project(CURATED).registry


@pytest.mark.parametrize(
    "sentence,surface,expected_sense",
    [
        # adj -> +adv (16): both adjectival and adverbial readings
        ("Tom ran fast.", "fast", "adverb"),
        ("Tom drove a fast car.", "fast", "adjective"),
        ("The car is fast.", "fast", "adjective"),
        ("Mary worked hard.", "hard", "adverb"),
        ("The test is hard.", "hard", "adjective"),
        ("Ana arrived early.", "early", "adverb"),
        ("Ana caught an early train.", "early", "adjective"),
        ("Tom lived alone.", "alone", "adverb"),
        ("Tom is alone.", "alone", "adjective"),
        ("The bird flew high.", "high", "adverb"),
        ("The wall is 10 feet high.", "high", "adjective"),
        ("How high is the wall?", "high", "adjective"),
        ("The plane flew low.", "low", "adverb"),
        ("The table is low.", "low", "adjective"),
        ("Tom dug deep.", "deep", "adverb"),
        ("The pool is 6 feet deep.", "deep", "adjective"),
        ("How long is the rope?", "long", "adjective"),
        ("The rope is 8 feet long.", "long", "adjective"),
        ("The coat is extra large.", "extra", "adverb"),
        ("Tom paid an extra dollar.", "extra", "adjective"),
        ("Lina is pretty tall.", "pretty", "adverb"),
        ("Mary walked straight home.", "straight", "adverb"),
        ("Tom drew a straight line.", "straight", "adjective"),
        ("Omar guessed wrong.", "wrong", "adverb"),
        ("The answer is wrong.", "wrong", "adjective"),
        ("Ana finished first.", "first", "adverb"),
        ("First, Tom bought 5 books.", "First", "adverb"),
        ("The first box is heavy.", "first", "adjective"),
        ("Lina scored best.", "best", "adverb"),
        ("Tom chose the best option.", "best", "adjective"),
        ("Omar ran better than Lina.", "better", "adverb"),
        ("The new plan is better.", "better", "adjective"),
        ("Tom is sure.", "sure", "adjective"),
        # adv -> +adj (9): both adverbial and adjectival readings
        ("The overall score was 90.", "overall", "adjective"),
        ("Overall, the team won 8 games.", "Overall", "adverb"),
        ("The number is even.", "even", "adjective"),
        ("Even Tom agreed.", "Even", "adverb"),
        ("The water is still.", "still", "adjective"),
        ("Tom still has 5 apples.", "still", "adverb"),
        ("How far did Tom walk?", "far", "adverb"),
        ("The far corner is dark.", "far", "adjective"),
        ("Tom has only 3 apples.", "only", "adverb"),
        ("Lina is an only child.", "only", "adjective"),
        ("The only option is red.", "only", "adverb"),
        ("Lina bought just 4 pears.", "just", "adverb"),
        ("The bowl is halfway full.", "halfway", "adverb"),
        ("The forward seat is empty.", "forward", "adjective"),
        ("Did anyone else arrive?", "else", "adverb"),
        # Compass words (4): noun, adjective, and adverb readings
        ("Tom walked north.", "north", "adverb"),
        ("Tom walked 5 miles north and 3 miles south.", "north", "adverb"),
        ("Tom walked 5 miles north and 3 miles south.", "south", "adverb"),
        ("Mary drove 4 miles east.", "east", "adverb"),
        ("Omar sailed west.", "west", "adverb"),
        ("The north gate is open.", "north", "adjective"),
        ("The east room is warm.", "east", "adjective"),
        ("Tom drove to the north.", "north", "noun"),
        ("The wind blew from the west.", "west", "noun"),
        # overtime, right, last
        ("Tom worked overtime for 3 hours.", "overtime", "adverb"),
        ("Mary earned 4 hours of overtime.", "overtime", "noun"),
        ("Tom turned right.", "right", "adverb"),
        ("The answer is right.", "right", "adjective"),
        ("The right answer is 12.", "right", "adjective"),
        ("Tom stood on the right.", "right", "noun"),
        ("Lina arrived last.", "last", "adverb"),
        ("Tom read 3 books last week.", "last", "adjective"),
        ("The games last 2 hours.", "last", "verb"),
        ("Lina took a week long trip.", "long", "adjective"),
        ("Omar read 9 books in the last two years.", "last", "adjective"),
        ("Lina received an extra 7 dollars.", "extra", "adjective"),
    ],
)
def test_phase4_disambiguation(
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
