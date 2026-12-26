"""Phase 0 precision gates for Top-2000 English words and usages.

Synthetic probes verifying every P0 precision risk family before any
rank 1001-2000 lexicon expansion is admitted:
1. Conditional 'Provided (that) P, Q' must not split into unconditional facts.
2. Uncounted transitive ('quadrupled') and intransitive ('balance increased',
   'balance decreased', 'apples multiplied') mutations must never return a
   stale opening balance.
3. Non-actual gerund ('delayed buying', 'recommended buying'), non-factive
   attitude ('recommended that', 'predicted that'), and iterative
   ('continuously') modifiers must decline, while factive 'confirmed that'
   remains supported.
4. Partial-completion progress ('halfway through reading 10 books') and
   exclusion adjuncts ('10 books, excluding 3 novels') must decline, while
   'including 3 novels' stays 10.
5. Inbound 'gather'/'grab ... from <animate>' transfers debit the source.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve

CURATED = Path("projects/curated")


@pytest.fixture(scope="module")
def curated_reg():
    return load_project(CURATED).registry


@pytest.mark.parametrize(
    "text",
    [
        "Provided that Tom has 5 apples, Mary has 8 apples. How many apples does Mary have?",
        "Provided Tom has 5 apples, Mary has 8 apples. How many apples does Mary have?",
        "Provided that Tom has 5 apples, Mary has 8 apples. How many apples does Tom have?",
        "Tom has 10 apples provided that Mary has 5 apples. How many apples does Tom have?",
        "Tom had 100 dollars. Tom's balance increased. How many dollars does Tom have?",
        "Tom had 100 dollars. Tom's balance decreased. How many dollars does Tom have?",
        "Tom had 10 apples. His apples multiplied. How many apples does Tom have?",
        "Tom delayed buying 5 apples. How many apples did Tom buy?",
        "Mary recommended buying 5 books. How many books did Mary buy?",
        "Mary recommended that Tom buy 5 books. How many books did Tom buy?",
        "Mary predicted that Tom has 6 apples. How many apples does Tom have?",
        "Tom continuously bought 5 apples. How many apples did Tom buy?",
        "Tom continuously made 5 toys. How many toys did Tom make?",
        "Tom is halfway through reading 10 books. How many books did Tom read?",
        "Tom has 10 books, excluding 3 novels. How many books does Tom have?",
        "Nadia paints 1 mural every 20 minutes. She spends 30 minutes sketching and paints 3 murals. Then she spends 30 minutes varnishing. How many hours did Nadia spend?",
    ],
)
def test_top_2000_p0_precision_declines(curated_reg, text: str) -> None:
    res = solve(text, curated_reg)
    assert not res.answer.committed, f"Unexpected commit {res.answer} for: {text}"


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Tom had 5 stamps. He quadrupled his stamps. How many stamps does Tom have?", 20.0),
        ("Tom provided 5 apples. How many apples did Tom provide?", 5.0),
        ("Mary confirmed that Tom has 6 apples. How many apples does Tom have?", 6.0),
        ("Tom has 10 books, including 3 novels. How many books does Tom have?", 10.0),
        ("Tom had 100 dollars. Tom's balance increased by 19 dollars. How many dollars does Tom have?", 119.0),
        ("Mary had 10 apples. Tom gathered 3 apples from Mary. How many apples does Mary have left?", 7.0),
        ("Mary had 10 apples. Tom grabbed 3 apples from Mary. How many apples does Mary have left?", 7.0),
        ("Tom has 12 foxes and twice as many brown bears. How many animals does Tom have?", 36.0),
    ],
)
def test_top_2000_p0_positive_minimal_pairs(curated_reg, text: str, expected: float) -> None:
    res = solve(text, curated_reg)
    assert res.answer.committed, f"Expected {expected}, got decline: {res.answer}"
    assert res.answer.value == pytest.approx(expected), f"Expected {expected}, got {res.answer}"
