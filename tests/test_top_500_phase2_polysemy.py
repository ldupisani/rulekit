"""Phase 2 Top-500 primary-POS mis-typing repairs and safe polysemy tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def curated():
    return load_project(Path("projects/curated")).registry


def _unit_sense(reg, text: str, surface_fold: str) -> tuple[list[str], str | None, bool]:
    res = solve(text, reg)
    for reading in res.document.readings:
        for u in reading.units:
            if u.features.get("fold", u.surface.casefold()) == surface_fold:
                return u.senses(), u.features.get("lemma"), bool(u.features.get("ambiguous"))
            # Check condensed head/qualifier surfaces
            if surface_fold in u.surface.casefold().split():
                return u.senses(), u.features.get("lemma"), bool(u.features.get("ambiguous"))
    raise AssertionError(f"{surface_fold!r} not found in {text!r}")


@pytest.mark.parametrize(
    ("text", "word", "expected_sense"),
    [
        # 2.1 Clear single-sense corrections
        ("The meal is bad.", "bad", "adjective"),
        ("The park is national.", "national", "adjective"),
        ("Tom walked ahead.", "ahead", "adverb"),
        ("The service costs 5 dollars.", "service", "noun"),
        ("Tom bought nothing.", "nothing", "pronoun"),
        # 2.2A Multi-sense headwords
        ("Tom will stand here.", "stand", "verb"),
        ("Tom built a stand.", "stand", "noun"),
        ("Tom can stop now.", "stop", "verb"),
        ("The bus reached the stop.", "stop", "noun"),
        ("Tom set 3 cups on the table.", "set", "verb"),
        ("Tom bought a set of 5 books.", "set", "noun"),
        ("Tom bought 3 sets of 5 books.", "sets", "noun"),
        ("The result is 5.", "result", "noun"),
        ("The results are 5.", "results", "noun"),
        ("The work results in 5 points.", "results", "verb"),
        ("The research took 4 hours.", "research", "noun"),
        ("They research rare birds.", "research", "verb"),
        ("The box is light.", "light", "adjective"),
        ("The light is bright.", "light", "noun"),
        ("There are 3 lights.", "lights", "noun"),
        # 2.2B Non-verb inflections with verbal & non-verbal readings
        ("Tom spoke to Mary.", "spoke", "verb"),
        ("The wheel lost a spoke.", "spoke", "noun"),
        ("Tom opened 3 boxes.", "opened", "verb"),
        ("Tom is opening 3 boxes.", "opening", "verb"),
        ("Tom is picking 4 apples.", "picking", "verb"),
        ("Tom is drawing 2 pictures.", "drawing", "verb"),
        ("Tom bought a drawing.", "drawing", "noun"),
        ("Tom is following Mary.", "following", "verb"),
        ("Tom is failing the test.", "failing", "verb"),
        ("4 apples are remaining.", "remaining", "adjective"),
    ],
)
def test_phase2_disambiguation(curated, text: str, word: str, expected_sense: str) -> None:
    senses, _lemma, ambiguous = _unit_sense(curated, text, word)
    assert not ambiguous, f"{word!r} ambiguous in {text!r}: senses={senses}"
    assert senses == [expected_sense], f"{word!r} in {text!r}: got {senses}, want [{expected_sense}]"


def test_phase2_opened_arithmetic_solves(curated) -> None:
    res = solve("Tom opened 3 boxes. How many boxes did Tom open?", curated)
    assert res.answer.kind == "number"
    assert res.answer.value == 3.0


def test_phase2_stop_aspectual_precision_gate(curated) -> None:
    res = solve("Tom stops buying 5 apples. How many apples did Tom buy?", curated)
    assert res.answer.kind == "decline"


def test_phase2_light_prenominal_and_predicate(curated) -> None:
    res = solve("Tom carried a light box.", curated)
    reading = res.document.readings[0]
    assert not any(u.features.get("ambiguous") for u in reading.units)
    # Prenominal 'light' qualifies 'box' cleanly without ambiguity
    assert any(u.features.get("lemma") == "box" for u in reading.units)


def test_phase2_nothing_pronoun_no_refers_deficiency(curated) -> None:
    res = solve("Tom bought nothing.", curated)
    reading = res.document.readings[0]
    assert not reading.deficiencies()


@pytest.mark.parametrize(
    "text",
    [
        "Tom opened 1 box at a time. How many boxes did Tom open?",
        "Tom carried 2 bags at a time. How many bags did Tom carry?",
    ],
)
def test_phase2_per_step_at_a_time_rate_declines(curated, text: str) -> None:
    res = solve(text, curated)
    assert res.answer.kind == "decline"
