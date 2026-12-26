"""Top-1000 Phase 0 precision gates: eliminate unsound folds before lexicon expansion."""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def curated():
    return load_project(Path("projects/curated")).registry


@pytest.fixture(scope="module")
def gsm8k():
    return load_project(Path("projects/gsm8k")).registry


@pytest.mark.parametrize(
    "text",
    [
        # 0.1 Unmatched/ambiguous multiplicative state mutations must still decline (never return stale 5)
        "Tom had 5 stamps. He doubled his stamps. He tripled his stamps. How many stamps does Tom have?",
        "Tom had 5 stamps. He bought 2 stamps. He doubled his stamps. How many stamps does Tom have?",
        # 0.2 Raw ingredient cooking must not add +N to opening count
        "Tom had 10 eggs. He cooked 3 eggs. How many eggs does Tom have left?",
        # 0.3 Transitive preventatives & expanded non-actual / aspectual governors
        "Mary stopped Tom from buying 5 apples. How many apples did Tom buy?",
        "Mary kept Tom from buying 5 apples. How many apples did Tom buy?",
        "Tom attempted to buy 5 apples. How many apples did Tom buy?",
        "Tom quit buying 5 apples. How many apples did Tom buy?",
        "Tom prepared to sell 6 books. How many books did Tom sell?",
        "Tom tended to buy 5 apples. How many apples did Tom buy?",
        "Tom meant to buy 5 apples. How many apples did Tom buy?",
        # 0.4 Attitude, epistemic, habitual, counterfactual, privative & replacement
        "Mary denied that Tom took 4 apples. How many apples did Tom take?",
        "Mary supposed that Tom has 6 apples. How many apples does Tom have?",
        "Tom likely bought 5 apples. How many apples did Tom buy?",
        "Tom frequently bought 5 apples. How many apples did Tom buy?",
        "Tom regularly bought 5 apples. How many apples did Tom buy?",
        "Otherwise Tom has 5 apples. How many apples does Tom have?",
        # 0.5 Unmatched inbound source transfer must decline rather than leave source stale
        "Mary had 10 bikes. Tom rented 3 bikes from Mary. How many bikes does Mary have left?",
    ],
)
def test_phase0_unsound_folds_must_not_commit_wrong(curated, text: str) -> None:
    res = solve(text, curated)
    assert not res.answer.committed, f"Expected safe decline, got {res.answer} for {text!r}"


def test_phase0_stale_mutation_resolved_or_declined_in_gsm8k_too(gsm8k) -> None:
    for text, expected in (
        ("Tom had 5 stamps. He doubled his stamps. How many stamps does Tom have?", 10.0),
        ("Tom had 5 stamps. He tripled his stamps. How many stamps does Tom have?", 15.0),
        ("Tom had 10 stamps. He halved his stamps. How many stamps does Tom have?", 5.0),
    ):
        res = solve(text, gsm8k)
        assert res.answer.committed and res.answer.value == pytest.approx(expected), (text, res.answer)
    # Missing opening or conflicting mutation must still decline safely in gsm8k too
    for text in (
        "Tom doubled his stamps. How many stamps does Tom have?",
        "Tom had 5 stamps. He doubled his stamps. He tripled his stamps. How many stamps does Tom have?",
    ):
        res = solve(text, gsm8k)
        assert not res.answer.committed, (text, res.answer)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Surface recoating preserves existing count (0 delta), never +3!
        ("Tom had 10 chairs. He painted 3 chairs. How many chairs does Tom have left?", 10.0),
        ("Tom had 10 walls. He painted 3 walls. How many walls does Tom have left?", 10.0),
        # Painting artworks & cooking prepared meals remain creative (+3)
        ("Tom had 10 pictures. He painted 3 pictures. How many pictures does Tom have?", 13.0),
        ("Tom had 10 meals. He cooked 3 meals. How many meals does Tom have?", 13.0),
        ("Mary cooked 6 meals. How many meals did Mary cook?", 6.0),
        # Inbound transfers from a referential source debit the source accurately
        ("Mary had 10 apples. Tom obtained 3 apples from Mary. How many apples does Mary have left?", 7.0),
        ("Mary had 10 apples. Tom purchased 3 apples from Mary. How many apples does Mary have left?", 7.0),
        ("Mary had 10 apples. Tom collected 3 apples from Mary. How many apples does Mary have left?", 7.0),
        ("Mary had 10 apples. Tom removed 3 apples from Mary. How many apples does Mary have left?", 7.0),
        ("Mary had 10 apples. Tom accepted 3 apples from Mary. How many apples does Mary have left?", 7.0),
    ],
)
def test_phase0_positive_minimal_pairs(curated, text: str, expected: float) -> None:
    res = solve(text, curated)
    assert res.answer.committed, f"Expected {expected}, got {res.answer} for {text!r}"
    assert abs(float(res.answer.value) - expected) < 1e-6, (text, res.answer)
