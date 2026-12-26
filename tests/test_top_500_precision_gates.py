"""Phase 0 Top-500 precision safety gates — eliminate unsound folds & wrong commits."""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def curated():
    return load_project(Path("projects/curated"))


@pytest.mark.parametrize(
    "text",
    [
        # 0.1 Multi-word & pre-numeric bounds / approximations
        "Tom bought at least 5 books. How many books did Tom buy?",
        "Tom bought at most 5 books. How many books did Tom buy?",
        "Tom has at least 5 apples. How many apples does Tom have?",
        "Tom bought more than 5 books. How many books did Tom buy?",
        "Tom bought less than 6 apples. How many apples did Tom buy?",
        "Tom has fewer than 8 coins. How many coins does Tom have?",
        "Tom walked around 5 miles. How many miles did Tom walk?",
        "Tom can carry up to 5 boxes. How many boxes did Tom carry?",
        # 0.2 Negative-implicative, intention, aspectual & prospective governors
        "Tom forgot to buy 5 apples. How many apples did Tom buy?",
        "Tom failed to sell 4 tickets. How many tickets did Tom sell?",
        "Tom decided to buy 5 apples. How many apples did Tom buy?",
        "Tom agreed to buy 5 books. How many books did Tom buy?",
        "Tom offered to give 4 books to Mary. How many books did Tom give?",
        "Tom began to read 5 books. How many books did Tom read?",
        "Tom continued to read 5 books. How many books did Tom read?",
        "Tom stopped buying 5 apples. How many apples did Tom buy?",
        "Tom is supposed to buy 5 apples. How many apples did Tom buy?",
        "Tom is about to buy 5 apples. How many apples did Tom buy?",
        # 0.3 no longer & used to former-state gating
        "Tom no longer has 5 apples. How many apples does Tom have?",
        "Tom used to have 5 apples. How many apples does Tom have?",
        # 0.4 Negative correlative neither ... nor
        "Tom has neither 5 apples nor 3 pears. How many apples does Tom have?",
        # 0.6 Non-initial conditionals & habitual adverbs
        "Tom buys 5 apples only if Mary pays. How many apples did Tom buy?",
        "Even if Tom buys 5 apples, Mary has 3 apples. How many apples did Tom buy?",
        "Unless Tom buys 3 apples, he has 5 apples. How many apples does Tom have?",
        "Tom usually bought 5 apples. How many apples did Tom buy?",
    ],
)
def test_phase0_top500_unsound_folds_decline(curated, text: str):
    res = solve(text, curated.registry)
    assert not res.answer.committed, (text, res.answer)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # 0.5 Inbound source transfers debit source cleanly
        ("Mary had 10 apples. Tom received 4 apples from Mary. How many apples does Mary have left?", 6.0),
        ("Mary had 10 apples. Tom got 4 apples from Mary. How many apples does Mary have left?", 6.0),
        ("Mary had 10 apples. Tom bought 4 apples from Mary. How many apples does Mary have left?", 6.0),
        ("Mary had 10 books. Tom borrowed 4 books from Mary. How many books does Mary have left?", 6.0),
        # Minimal-pair controls that MUST keep working
        ("Tom bought 4 apples from the store. How many apples did Tom buy?", 4.0),
        ("Tom has 5 apples. If Mary gives Tom 3 apples, how many apples will Tom have?", 8.0),
        ("Tom already has 5 apples. How many apples does Tom have?", 5.0),
        ("Mary had 8 cups of flour. She used 3 cups of flour. How many cups of flour does Mary have left?", 5.0),
        ("A gallon of oil usually costs $5. A gallon of oil now costs $3. You buy 2 gallons of oil. How much will you save in total?", 4.0),
    ],
)
def test_phase0_top500_minimal_pair_controls(curated, text: str, expected: float):
    res = solve(text, curated.registry)
    assert res.answer.committed, (text, res.answer.reason, res.deficiencies())
    assert res.answer.value == pytest.approx(expected), (text, res.answer)
