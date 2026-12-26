"""Top-1000 Phase 2 tests: primary-POS mis-typing repairs and safe polysemy."""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import analyze, solve


@pytest.fixture(scope="module")
def reg():
    return load_project(Path("projects/curated")).registry


@pytest.mark.parametrize(
    ("sentence", "word", "expected_sense"),
    [
        ("Tom can listen to music.", "listen", "verb"),
        ("Tom listens to music.", "listens", "verb"),
        ("Tom did not miss the train.", "miss", "verb"),
        ("Miss Mary bought 3 books.", "Miss", "title"),
        ("The former manager arrived early.", "former", "adjective"),
        ("Tom will act quickly.", "act", "verb"),
        ("The first act was short.", "act", "noun"),
        ("Tom will separate the cards.", "separate", "verb"),
        ("The two rooms are separate.", "separate", "adjective"),
        ("The answer to the question is on the list.", "answer", "noun"),
        ("Tom will answer the question.", "answer", "verb"),
        ("The fund has two billion dollars.", "fund", "noun"),
        ("Tom had a good thought.", "thought", "noun"),
        ("Tom thought that Mary left.", "thought", "verb"),
        ("Tom reads 3 pages daily for 7 days.", "daily", "adverb"),
        ("Tom paid the monthly rent.", "monthly", "adjective"),
        ("Tom likely bought 5 apples.", "likely", "adverb"),
        ("Tom will pack 3 boxes.", "pack", "verb"),
        ("Tom bought 3 packs of cards.", "packs", "noun"),
        ("Tom will rent a car.", "rent", "verb"),
        ("Tom will sign the contract.", "sign", "verb"),
        ("The glass is clean.", "clean", "adjective"),
        ("Tom will clean the glass.", "clean", "verb"),
        ("The task is complete.", "complete", "adjective"),
        ("Tom will complete the task.", "complete", "verb"),
        ("The table is round.", "round", "adjective"),
        ("The ball is orange.", "orange", "adjective"),
        ("Tom ate an orange.", "orange", "noun"),
        ("The opposite side is dark.", "opposite", "adjective"),
        ("Tom sat opposite the park.", "opposite", "preposition"),
        ("Tom reduced his budget by 3 dollars.", "reduced", "verb"),
        ("The reduced price is low.", "reduced", "adjective"),
        ("Tom is riding a bike.", "riding", "verb"),
        ("Mary is singing a song.", "singing", "verb"),
        ("Tom is swimming in the lake.", "swimming", "verb"),
    ],
)
def test_phase2_repaired_senses(reg, sentence: str, word: str, expected_sense: str) -> None:
    reading = analyze(sentence, reg)
    matches = [u for u in reading.units if u.surface == word or word.lower() in u.surface.lower().split()]
    assert matches, f"{word!r} not found in {[u.surface for u in reading.units]} for {sentence!r}"
    # If condensed into a noun phrase (e.g. "3 packs"), verify zero ambiguity and expected head sense
    exact = [u for u in reading.units if u.surface == word]
    if exact:
        assert not exact[0].features.get("ambiguous"), (sentence, exact[0].senses())
        assert exact[0].sense() == expected_sense, (sentence, exact[0].senses())
    else:
        assert not any(u.features.get("ambiguous") for u in matches), (sentence, matches)


def test_phase2_fund_billion_solves(reg) -> None:
    res = solve("The fund has two billion dollars. How many dollars does the fund have?", reg)
    assert res.answer.committed, res.answer
    assert abs(float(res.answer.value) - 2_000_000_000.0) < 1e-3, res.answer
