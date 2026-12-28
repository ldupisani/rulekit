"""Phase 2 polysemy & POS-repair verification tests (Top-6000)."""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def curated_reg():
    return load_project(ROOT / "projects" / "curated").registry


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Tom had 10 ounces of gold. Tom found 4 ounces of gold. How many ounces of gold does Tom have?", 14.0),
        ("Tom had 10 pounds of cotton. Tom bought 4 pounds of cotton. How many pounds of cotton does Tom have?", 14.0),
        ("Tom had 10 cherries. Tom bought 4 cherries. How many cherries does Tom have?", 14.0),
        ("Tom bought 10 shirts. 3 of them are torn. How many good shirts does Tom have?", 7.0),
        ("Tom bought 10 shirts. 3 of them are stained. How many good shirts does Tom have?", 7.0),
        ("Tom bought 10 plates. 3 of them are scratched. How many good plates does Tom have?", 7.0),
    ],
)
def test_phase2_repaired_nouns_and_adjectives_solve(curated_reg, text: str, expected: float) -> None:
    res = solve(text, curated_reg)
    assert res.answer.committed, f"Expected {expected} for {text!r}, got decline: {res.answer.reason}"
    assert res.answer.value == pytest.approx(expected)


@pytest.mark.parametrize(
    "text",
    [
        "The entrance is wide.",
        "The store has 5 departments.",
        "Tom wrote 3 multiples.",
        "Tom solved the puzzle differently.",
        "Tom reviewed 4 books.",
        "Tom coached 3 teams.",
        "Tom mastered 5 skills.",
        "Tom waded across the river.",
    ],
)
def test_phase2_repaired_declaratives_parse_cleanly(curated_reg, text: str) -> None:
    res = solve(text, curated_reg)
    unknowns = sorted({
        u.surface for r in res.document.readings for u in r.units
        if not u.senses() and u.surface not in {",", ".", "?", "!", ";", ":"}
    })
    assert unknowns == [], f"Unexpected unknowns in {text!r}: {unknowns}"
    assert res.deficiencies() == [], f"Unexpected deficiencies in {text!r}: {res.deficiencies()}"
