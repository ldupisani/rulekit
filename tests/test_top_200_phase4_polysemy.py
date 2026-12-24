"""Phase 4 safe polysemy expansion and single-sensed closed-class tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import analyze, solve


@pytest.fixture(scope="module")
def curated():
    return load_project(Path("projects/curated"))


@pytest.mark.parametrize(
    ("text", "word", "expected_sense"),
    [
        # Batch A — severe mis-typings
        ("Tom did very well.", "well", "adverb"),
        ("Tom plays well.", "well", "adverb"),
        ("Tom is well.", "well", "adjective"),
        ("Tom walked to the well.", "well", "noun"),
        ("Tom showed Mary the book.", "showed", "verb"),
        ("Mary will show the picture.", "show", "verb"),
        ("Mary watched the show.", "show", "noun"),
        ("What is the mean of 4, 8, and 12?", "mean", "noun"),
        ("What does this mean?", "mean", "verb"),
        ("Mary reported that Tom has 5 apples.", "reported", "verb"),
        ("Mary read the report.", "report", "noun"),
        ("Tom keeps 4 books of his own.", "own", "adjective"),
        ("Tom owns 4 books.", "owns", "verb"),
        ("They own 4 books.", "own", "verb"),
        # Batch B — directional & high-frequency pairs
        ("Tom went home.", "home", "adverb"),
        ("Tom bought a home.", "home", "noun"),
        ("Tom is at home.", "home", "noun"),
        ("Tom gave the book back.", "back", "adverb"),
        ("Tom hurt his back.", "back", "noun"),
        ("They form a circle.", "form", "verb"),
        ("Tom filled the form.", "form", "noun"),
        ("They state the rule.", "state", "verb"),
        ("Tom visited the state.", "state", "noun"),
        ("They hand out flyers.", "hand", "verb"),
        ("Tom raised his hand.", "hand", "noun"),
        ("They point at the sign.", "point", "verb"),
        ("Tom earned a point.", "point", "noun"),
        ("They group the cards.", "group", "verb"),
        ("Tom joined a group.", "group", "noun"),
        ("Tom made a call.", "call", "noun"),
        ("They call Mary.", "call", "verb"),
        ("Tom gave a talk.", "talk", "noun"),
        ("They talk often.", "talk", "verb"),
        ("Tom arrived late.", "late", "adverb"),
        ("Tom is late.", "late", "adjective"),
        ("Tom turned right.", "right", "adverb"),
        ("Tom is right.", "right", "adjective"),
        ("Tom left right now.", "right", "adverb"),
        # Closed-class do/does/did remain safely single-sensed auxiliary
        ("Does Tom have 5 apples?", "does", "auxiliary"),
        ("Tom does not have any apples.", "does", "auxiliary"),
        ("Tom did 5 chores.", "did", "auxiliary"),
    ],
)
def test_phase4_content_polysemy_disambiguation(curated, text: str, word: str, expected_sense: str):
    r = analyze(text, curated.registry)
    u = next(
        (x for x in r.units if x.surface.casefold() == word or x.surface.casefold().endswith(" " + word)),
        None,
    )
    assert u is not None, (text, [x.surface for x in r.units])
    assert u.sense() == expected_sense, (text, word, u.sense(), u.senses())


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Tom keeps 4 books of his own. How many books does Tom keep?", 4.0),
        ("Tom did 5 chores. How many chores did Tom do?", 5.0),
        ("Mary does 3 puzzles. How many puzzles does Mary do?", 3.0),
        ("Tom had 10 cookies. He ate all the cookies but 3. How many cookies did Tom eat?", 7.0),
        ("Tom had 10 cookies. He ate all the cookies but 3. How many cookies does Tom have left?", 3.0),
        ("What is the mean of 4, 8, and 12?", 8.0),
    ],
)
def test_phase4_solves(curated, text: str, expected: float):
    res = solve(text, curated.registry)
    assert res.answer.committed, (text, res.answer.reason, res.deficiencies())
    assert res.answer.value == pytest.approx(expected), (text, res.answer)


@pytest.mark.parametrize(
    "text",
    [
        "Mary has 5 apples. Tom took a red one.",
        "This is a good book.",
        "These are good books.",
        "The box is so heavy.",
        "Tom did very well.",
    ],
)
def test_phase4_closed_class_clean_readings(curated, text: str):
    res = solve(text, curated.registry)
    assert not res.deficiencies(), (text, res.deficiencies())


@pytest.mark.parametrize(
    "text",
    [
        "Tom has a lot of apples. How many apples does Tom have?",
        "Tom drank a little milk. How much milk did Tom drink?",
        "Mary reported that Tom has 5 apples. How many apples does Tom have?",
        "Tom had 2 cookies. He ate all the cookies but 5. How many cookies did Tom eat?",
    ],
)
def test_phase4_decline_boundaries(curated, text: str):
    res = solve(text, curated.registry)
    assert not res.answer.committed, (text, res.answer)
