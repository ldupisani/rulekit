"""Phase 2 tests: primary-POS mis-typing repairs and gated polysemy."""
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
        # 2.1 Clear single-sense & high-impact repairs
        ("Tom saves 1000 dollars annually.", "annually", "adverb"),
        ("Tom walked downstairs.", "downstairs", "adverb"),
        ("Tom earns 8 dollars hourly.", "hourly", "adverb"),
        ("Tom has an hourly wage.", "hourly", "adjective"),
        ("The plan is effective.", "effective", "adjective"),
        ("An effective plan saves time.", "effective", "adjective"),
        ("Tom has 10 books, excluding 3 novels.", "excluding", "verb"),
        ("Tom is excluding 3 novels.", "excluding", "verb"),
        ("The table has 3 cells.", "cells", "noun"),
        ("Tom chose the shortest route.", "route", "noun"),
        ("Tom can route 4 parcels.", "route", "verb"),
        ("Tom computed 4 values.", "computed", "verb"),
        ("Tom will repeat the test.", "repeat", "verb"),
        # 2.2 Batch A: noun-only verbs in both nominal and verbal positions
        ("Tom saw 3 bears.", "bears", "noun"),
        ("Tom will bear the weight.", "bear", "verb"),
        ("Tom built 4 blocks.", "blocks", "noun"),
        ("Tom will block the door.", "block", "verb"),
        ("Tom made 5 copies.", "copies", "noun"),
        ("Tom will copy the note.", "copy", "verb"),
        ("Mary bought 3 dresses.", "dresses", "noun"),
        ("Mary will dress the doll.", "dress", "verb"),
        ("The school received 2 grants.", "grants", "noun"),
        ("The board will grant the request.", "grant", "verb"),
        ("Tom attended a dance.", "dance", "noun"),
        ("Tom can dance well.", "dance", "verb"),
        ("The farmer finished the harvest.", "harvest", "noun"),
        ("Farmers harvest corn in autumn.", "harvest", "verb"),
        # 2.2 Batch B: participial & nominal/adjectival polysemy
        ("The broken window is cold.", "broken", "adjective"),
        ("An existing rule applies here.", "existing", "adjective"),
        ("The shop has a fixed fee.", "fixed", "adjective"),
        ("The missing book is blue.", "missing", "adjective"),
        ("A commercial flight arrived early.", "commercial", "adjective"),
        ("Tom watched 2 commercials.", "commercials", "noun"),
        ("A female fox has 4 puppies.", "female", "adjective"),
        ("The store sold 3 purple hats.", "purple", "adjective"),
        ("The silver coin is heavy.", "silver", "adjective"),
        ("The coin is silver.", "silver", "adjective"),
        ("Which is the better deal?", "deal", "noun"),
        ("How much more expensive, per bottle, is this deal at the shop?", "deal", "noun"),
        ("Each storm caused double the amount of collapsing buildings.", "collapsing", "adjective"),
        ("Mary made many decorated buttons.", "decorated", "adjective"),
        # 2.2 Batch C: non-verb inflections gaining verb sense
        ("Tom bent 3 branches.", "bent", "verb"),
        ("The wall is collapsing.", "collapsing", "verb"),
        ("Mary decorated 4 cakes.", "decorated", "verb"),
        ("Tom is donating 5 coats.", "donating", "verb"),
        ("Tom ate 10 fries.", "fries", "noun"),
        ("Tom fries 3 eggs.", "fries", "verb"),
        ("Tom is guessing the number.", "guessing", "verb"),
        ("Tom has hidden 3 coins.", "hidden", "verb"),
        ("The hidden coin is gold.", "hidden", "adjective"),
        ("The fall injured Tom.", "injured", "verb"),
        ("Tom is jumping over the fence.", "jumping", "verb"),
        ("The factory is manufacturing 10 bikes.", "manufacturing", "verb"),
        ("Mary married Tom.", "married", "verb"),
        ("The crew occupied 2 rooms.", "occupied", "verb"),
    ],
)
def test_phase2_pos_disambiguation(curated_reg, sentence: str, surface: str, expected_sense: str) -> None:
    reading = analyze(sentence, curated_reg)
    defs = reading.deficiencies()
    assert not any("ambiguous" in d.lower() or "no information" in d.lower() for d in defs), (
        f"Unexpected deficiencies for {sentence!r}: {defs}"
    )
    matched = [u for u in reading.units if surface.lower() in u.surface.lower().split()]
    assert matched, f"Unit {surface!r} not found in {[u.surface for u in reading.units]}"
    if any(u.sense() == expected_sense for u in matched):
        return
    # Prenominal adjectives condense into the following modified noun unit ("broken window" -> noun)
    if expected_sense == "adjective" and any(
        u.sense() == "noun" and surface.lower() in u.surface.lower().split()[:-1]
        for u in matched
    ):
        return
    pytest.fail(
        f"Expected {surface!r} -> {expected_sense!r} in {sentence!r}, got "
        f"{[(u.surface, u.sense(), u.senses()) for u in matched]}"
    )


def test_phase2_excluding_still_declines_and_copy_damage_stay_safe(curated_reg) -> None:
    for text in [
        "Tom has 10 books, excluding 3 novels. How many books does Tom have?",
        "Tom had 10 keys. He copied 3 keys. How many keys does Tom have?",
        "Tom had 10 toys. He damaged 3 toys. How many toys does Tom have?",
    ]:
        res = solve(text, curated_reg)
        assert not res.answer.committed, f"Unexpected commit {res.answer} for: {text}"
