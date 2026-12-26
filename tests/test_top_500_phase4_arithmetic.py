"""Phase 4 Top-500 everyday arithmetic, temporal, transfer, and zero-subset constructions."""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def curated():
    return load_project(Path("projects/curated")).registry


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # 4.1 Transfers, remainders & equal sharing
        ("Tom had 10 letters. Tom sent 4 letters to Mary. How many letters does Tom have left?", 6.0),
        ("Mary had 10 letters. Tom sent Mary 4 letters. How many letters does Mary have?", 14.0),
        ("Tom had 10 books. He returned 3 books to the library. How many books does Tom have left?", 7.0),
        ("Tom had 10 dollars. He spent 4 dollars and saved the rest. How many dollars did Tom save?", 6.0),
        ("Tom had 10 apples. 4 apples remain. How many apples did Tom lose?", 6.0),
        ("Tom had 10 apples. 4 apples remain. How many apples does Tom have?", 4.0),
        ("Tom had 12 cookies. He shared them equally among 3 friends. How many cookies did each friend get?", 4.0),
        # 4.2 Temporal, frequency, rates & unit conversion
        ("Tom ran 5 miles once. How many miles did Tom run?", 5.0),
        ("Tom ran 5 miles twice. How many miles did Tom run?", 10.0),
        ("Tom read 4 books during March and 8 books during April. How many books did Tom read?", 12.0),
        ("Tom read 4 pages on the first day, 5 pages on the second day, and 6 pages on the third day. How many pages did Tom read?", 15.0),
        ("Tom earns 8 dollars per hour. He works 3 hours. How many dollars does Tom earn?", 24.0),
        ("Tom reads 3 pages every day for 7 days. How many pages does Tom read?", 21.0),
        ("Tom studied for 2 hours. How many minutes did Tom study?", 120.0),
        ("Tom ran 4 miles and walked 10 miles. How many miles did Tom travel?", 14.0),
        # 4.3 Zero-subset & negative-indefinite object
        ("Tom had 8 apples. None of the apples are red. How many red apples does Tom have?", 0.0),
        ("Tom bought nothing. How many apples did Tom buy?", 0.0),
    ],
)
def test_phase4_everyday_constructions(curated, text: str, expected: float) -> None:
    res = solve(text, curated)
    assert res.answer.kind == "number", f"Expected {expected}, got {res.answer} for {text!r}"
    assert res.answer.value == pytest.approx(expected)


@pytest.mark.parametrize(
    "text",
    [
        # Ambiguous holder for unattributed "4 apples remain."
        "Tom had 10 apples. Mary had 8 apples. 4 apples remain. How many apples did Tom lose?",
        # Conflicting positive event alongside "bought nothing."
        "Tom bought 5 apples. Tom bought nothing. How many apples did Tom buy?",
        # Non-divisible discrete equal sharing
        "Tom had 10 cookies. He shared them equally among 3 friends. How many cookies did each friend get?",
        # Mixed length units under motion hypernym
        "Tom ran 4 miles and walked 10 kilometers. How many miles did Tom travel?",
    ],
)
def test_phase4_decline_boundaries(curated, text: str) -> None:
    res = solve(text, curated)
    assert res.answer.kind == "decline", f"Expected decline, got {res.answer} for {text!r}"
