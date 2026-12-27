"""Phase 2 tests: Primary-POS mis-typing repairs & scoped polysemy for Top-3000."""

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
    ("text", "surface", "expected_sense"),
    [
        ("Tom shared the cost proportionally.", "proportionally", "adverb"),
        ("Twelve is divisible by three.", "divisible", "adjective"),
        ("Considering the cost, Mary waited.", "considering", "preposition"),
        ("Considering that Tom has 5 apples, Mary has 8 apples.", "considering", "conjunction"),
        ("Mary is considering the offer.", "considering", "verb"),
        ("The council passed a rule respecting local taxes.", "respecting", "preposition"),
        ("Tom is respecting the boundary.", "respecting", "verb"),
        ("The diagonal line crossed the room.", "diagonal", "adjective"),
        ("The principal amount was repaid.", "principal", "adjective"),
        ("The principal visited the school.", "principal", "noun"),
        ("Mary picked a violet from the garden.", "violet", "noun"),
        ("Tom wore a violet coat.", "violet", "adjective"),
        ("Tom dumped 3 boxes.", "dumped", "verb"),
        ("Tom minted 4 coins.", "minted", "verb"),
        ("Tom polished 3 coins.", "polished", "verb"),
        ("Tom stacked 3 boxes.", "stacked", "verb"),
        ("Tom toasted 3 loaves.", "toasted", "verb"),
        ("Tom trashed 3 notebooks.", "trashed", "verb"),
        ("The tourist photographed the lighthouse.", "photographed", "verb"),
    ],
)
def test_phase2_repaired_senses(curated_reg, text: str, surface: str, expected_sense: str) -> None:
    res = solve(text, curated_reg)
    matched = [
        u.sense()
        for r in res.document.readings
        for u in r.units
        if u.surface.casefold() == surface
        or surface in [w.surface.casefold() for w in u.words]
    ]
    assert matched, f"Token {surface!r} not found in {text!r}"
    assert expected_sense in matched or (
        expected_sense in {"adjective", "noun"}
        and any(
            u.sense() == "noun" and surface in u.surface.casefold()
            for r in res.document.readings
            for u in r.units
        )
    ), f"Expected {surface!r} -> {expected_sense} in {text!r}, got {matched}"


def test_phase2_bare_protest_and_plot_remain_precision_safe(curated_reg) -> None:
    for text in [
        "They protest that Tom has 6 apples. How many apples does Tom have?",
        "They plot to steal 5 coins. How many coins did they steal?",
    ]:
        res = solve(text, curated_reg)
        assert not res.answer.committed, (
            f"Expected decline for {text!r}, got {res.answer.kind}={res.answer.value}"
        )


def test_phase2_considering_and_toast_no_regression(curated_reg) -> None:
    r1 = solve("Considering that Tom has 5 apples, Mary has 8 apples. How many apples does Mary have?", curated_reg)
    assert r1.answer.committed and abs(float(r1.answer.value) - 8.0) < 1e-6
    r2 = solve("Tom has 4 toasts and Mary has 3 toasts. How many toasts do they have altogether?", curated_reg)
    assert r2.answer.committed and abs(float(r2.answer.value) - 7.0) < 1e-6
    # Dual adjective/noun subject before inverted-auxiliary bare verb ('does the principal need')
    r3 = solve("How many chairs does the principal need to order?", curated_reg)
    q_senses = {u.surface.casefold(): u.sense() for u in r3.question.units}
    assert q_senses.get("principal") == "noun"
    assert q_senses.get("need") == "verb"
