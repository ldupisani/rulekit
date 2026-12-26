"""Phase 3 tests: adj<->noun, adj<->verb, verb->+adj, prep->+adj, and missing ordinals."""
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
        # adj -> +noun (36): both adjectival and nominal readings
        ("Tom read 3 classics.", "classics", "noun"),
        ("Mary bought a classic coat.", "classic", "adjective"),
        ("Tom paid a 15 dollar fine.", "fine", "noun"),
        ("The weather is fine.", "fine", "adjective"),
        ("Lina joined a large firm.", "firm", "noun"),
        ("The bed is firm.", "firm", "adjective"),
        ("The room is dark.", "dark", "adjective"),
        ("Tom walked in the dark.", "dark", "noun"),
        ("The floor is concrete.", "concrete", "adjective"),
        ("They poured 5 bags of concrete.", "concrete", "noun"),
        ("The milk is cold.", "cold", "adjective"),
        ("Tom caught a cold.", "cold", "noun"),
        ("Omar has 2 favorites.", "favorites", "noun"),
        ("Blue is her favorite color.", "favorite", "adjective"),
        ("Lina's favorite shop is open.", "favorite", "adjective"),
        ("The team reached the final.", "final", "noun"),
        ("The final score was 12.", "final", "adjective"),
        ("Lina chose an alternative.", "alternative", "noun"),
        ("They found 3 alternatives.", "alternatives", "noun"),
        ("The store sells goods.", "goods", "noun"),
        ("The box contains sweets.", "sweets", "noun"),
        ("The fruit is sweet.", "sweet", "adjective"),
        ("Tom met a giant.", "giant", "noun"),
        ("A giant tree stood nearby.", "giant", "adjective"),
        ("The standard is high.", "standard", "noun"),
        ("Tom bought a standard ticket.", "standard", "adjective"),
        ("The future is bright.", "future", "noun"),
        ("Tom spoke in public.", "public", "noun"),
        ("Lina solved 4 equations with constants.", "constants", "noun"),
        ("The speed is constant.", "constant", "adjective"),
        # noun -> +adj (12): both nominal and adjectival readings
        ("The teacher is patient.", "patient", "adjective"),
        ("The doctor saw a patient.", "patient", "noun"),
        ("The friend is kind.", "kind", "adjective"),
        ("Tom bought 2 kinds of fruit.", "kinds", "noun"),
        ("The cup is plastic.", "plastic", "adjective"),
        ("Lina bought 3 plastic cups.", "plastic", "adjective"),
        ("The shop recycles plastic.", "plastic", "noun"),
        ("The assistant coach arrived.", "assistant", "adjective"),
        ("The assistant brought 4 files.", "assistant", "noun"),
        ("The road is level.", "level", "adjective"),
        ("Tom reached level 4.", "level", "noun"),
        ("Lina found the key.", "key", "noun"),
        ("The girl is content.", "content", "adjective"),
        ("The median score was 80.", "median", "adjective"),
        ("The median was 80.", "median", "noun"),
        ("They had a surplus budget.", "surplus", "adjective"),
        ("The budget had a surplus.", "surplus", "noun"),
        # adj -> +verb (9)
        ("Tom emptied the box.", "emptied", "verb"),
        ("The box is empty.", "empty", "adjective"),
        ("Mary cleared the table.", "cleared", "verb"),
        ("The sky is clear.", "clear", "adjective"),
        ("Lina dried 5 towels.", "dried", "verb"),
        ("The towels are dry.", "dry", "adjective"),
        ("Omar warmed the soup.", "warmed", "verb"),
        ("The soup is warm.", "warm", "adjective"),
        ("Tom corrected 3 mistakes.", "corrected", "verb"),
        ("The answer is correct.", "correct", "adjective"),
        ("Lina directed the play.", "directed", "verb"),
        ("The train slowed down.", "slowed", "verb"),
        ("Mary freed 4 birds.", "freed", "verb"),
        ("The sum equals 12.", "equals", "verb"),
        ("Tom cut an equal share.", "equal", "adjective"),
        # verb -> +adj (live, close +adv) & prep -> +adj (unlike, pending)
        ("They live in Boston.", "live", "verb"),
        ("Mary watched a live show.", "live", "adjective"),
        ("They close the shop at 5.", "close", "verb"),
        ("Lina met a close friend.", "close", "adjective"),
        ("The park is close.", "close", "adjective"),
        ("Tom stood close.", "close", "adverb"),
        ("A pending order arrived.", "pending", "adjective"),
        ("The order is pending.", "pending", "adjective"),
        ("Two unlike boxes sat on the shelf.", "unlike", "adjective"),
        ("Unlike Tom, Mary has 5 apples.", "Unlike", "preposition"),
        # Missing ordinals seventh..tenth
        ("The seventh box is heavy.", "seventh", "adjective"),
        ("The eighth student arrived.", "eighth", "adjective"),
        ("The ninth chapter is short.", "ninth", "adjective"),
        ("The tenth runner won.", "tenth", "adjective"),
    ],
)
def test_phase3_disambiguation(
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


def test_phase3_standalone_goods_sweets_and_color_boundary(curated_reg) -> None:
    assert "goods" not in curated_reg.plural_to_singular
    assert "sweets" not in curated_reg.plural_to_singular
    for color in ("black", "white", "red", "blue", "green", "purple", "silver"):
        assert curated_reg.lexicon[color].senses == ["adjective"]


def test_phase3_uncounted_zeroing_precision_guard(curated_reg) -> None:
    """Uncounted 'emptied'/'cleared' on a holding must decline rather than commit stale count."""
    for text in (
        "Tom had 12 apples. Tom emptied his bag. How many apples does Tom have?",
        "Tom had 20 dollars. Tom cleared his balance. How many dollars does Tom have?",
    ):
        res = solve(text, curated_reg)
        assert not res.answer.committed, f"Unexpected commit {res.answer} for: {text}"
