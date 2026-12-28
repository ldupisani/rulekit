"""Phase 3 polarity, source-debit, counted intransitive loss & ordinal discourse tests (Top-6000)."""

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
        # Acquire & produce
        ("Tom had 10 horses. Tom corralled 4 horses. How many horses does Tom have?", 14.0),
        ("Tom had 10 shells. Tom dredged 4 shells. How many shells does Tom have?", 14.0),
        ("Tom had 10 statues. Tom chiseled 4 statues. How many statues does Tom have?", 14.0),
        ("Tom had 10 shoes. Tom cobbled 4 shoes. How many shoes does Tom have?", 14.0),
        ("Tom had 10 potions. Tom concocted 4 potions. How many potions does Tom have?", 14.0),
        ("Tom had 10 planks. Tom hewed 4 planks. How many planks does Tom have?", 14.0),
        # Source-debit transfers
        ("Mary had 10 apples. Tom filched 3 apples from Mary. How many apples does Mary have?", 7.0),
        ("Mary had 10 coins. Tom nabbed 3 coins from Mary. How many coins does Mary have?", 7.0),
        ("Mary had 10 apples. Tom scrounged 3 apples from Mary. How many apples does Mary have?", 7.0),
        ("Mary had 10 trucks. Tom commandeered 3 trucks from Mary. How many trucks does Mary have?", 7.0),
        ("Mary had 10 trucks. Tom requisitioned 3 trucks from Mary. How many trucks does Mary have?", 7.0),
        # Transitive lose (incl. crack fixing broken verb.lemma!)
        ("Tom had 10 plates. Tom cracked 3 plates. How many plates does Tom have left?", 7.0),
        ("Tom had 10 cans. Tom bashed 3 cans. How many cans does Tom have?", 7.0),
        ("Tom had 10 pages. Tom crumpled 3 pages. How many pages does Tom have?", 7.0),
        ("Tom had 10 boards. Tom charred 3 boards. How many boards does Tom have?", 7.0),
        # Counted intransitive destruction (single-owner context)
        ("Tom had 10 glasses. 3 glasses shattered. How many glasses does Tom have?", 7.0),
        ("Tom had 10 cookies. 3 cookies crumbled. How many cookies does Tom have?", 7.0),
        ("Tom had 10 flowers. 3 flowers withered. How many flowers does Tom have?", 7.0),
        ("Tom had 10 pipes. 3 pipes corroded. How many pipes does Tom have?", 7.0),
        ("Tom had 10 plates. 3 plates cracked. How many plates does Tom have?", 7.0),
        # Holding-preserving actions
        ("Tom had 10 chairs. Tom refinished 4 chairs. How many chairs does Tom have?", 10.0),
        ("Tom had 10 bikes. Tom refurbished 4 bikes. How many bikes does Tom have?", 10.0),
        ("Tom had 10 pies. Tom reheated 4 pies. How many pies does Tom have?", 10.0),
        ("Tom had 10 walls. Tom reinforced 4 walls. How many walls does Tom have?", 10.0),
        ("Tom had 10 boxes. Tom unboxed 4 boxes. How many boxes does Tom have?", 10.0),
        ("Tom had 10 bottles. Tom uncorked 4 bottles. How many bottles does Tom have?", 10.0),
        # Ordinal discourse adverbs
        ("Tom bought 5 apples. Sixthly, Mary bought 3 apples. How many apples did they buy in total?", 8.0),
        ("Tom bought 5 apples. Seventhly, Mary bought 3 apples. How many apples did they buy in total?", 8.0),
    ],
)
def test_phase3_polarity_transfers_and_intransitive_loss(curated_reg, text: str, expected: float) -> None:
    res = solve(text, curated_reg)
    assert res.answer.committed, f"Expected {expected} for {text!r}, got decline: {res.answer.reason}"
    assert res.answer.value == pytest.approx(expected)


def test_phase3_intransitive_loss_declines_with_competing_holders(curated_reg) -> None:
    # Multi-holder ambiguity: cannot guess whose glasses shattered!
    res = solve(
        "Tom had 10 glasses. Mary had 8 glasses. 3 glasses shattered. How many glasses does Tom have?",
        curated_reg,
    )
    assert not res.answer.committed, f"Expected decline on ambiguous owner, got {res.answer}"
