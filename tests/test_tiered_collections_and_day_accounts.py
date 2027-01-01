"""Phase 4: partitioned tiered collections, sequential remainder spending, and weekday stock accounts."""

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_candidate
from rulekit.kernel.engine import solve

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def project():
    return load_project(REPO / "projects/curated")


@pytest.mark.parametrize(
    "text,expected",
    [
        # 4A: Partitioned tiered-price collections (fronted vs canonical, declines)
        (
            "Owen has a collection of 200 video games. 40 of them, Owen bought for $10 each. "
            "Of the rest, 50% were bought for $6. All others had a price of $4 each. "
            "How much did Owen spend on all the games in his collection?",
            1200.0,
        ),
        (
            "Owen has a collection of 200 video games. 40 of them, Owen bought for $10 each. "
            "Of the rest, 50% were bought for $6. All others had a price of $4 each. "
            "How much did Owen spend on all the books in his collection?",
            None,
        ),
        (
            "Nora has a set of 100 books. Nora bought 20 of them for $10 each. "
            "50% of the rest were bought for $6 each. All others cost $4 each. "
            "How much did Nora spend?",
            600.0,
        ),
        (
            "Nora has a set of 15 books. Nora bought 2 of them for $10 each. "
            "50% of the rest were bought for $6 each. All others cost $4 each. "
            "How much did Nora spend?",
            None,
        ),
        (
            "Nora has a set of 100 books. Nora bought 20 of them for $10 each. "
            "50% of the rest were bought for $6 each. "
            "How much did Nora spend?",
            None,
        ),
        # 4B: Sequential remainder-fraction spending (coordinated & separate, declines)
        (
            "Owen has $800 to buy his books for the semester. "
            "He spends half of that on his books, and he spends a quarter of what is left on his supplies. "
            "What is the amount of money Owen has left?",
            300.0,
        ),
        (
            "Nora has $400. She spends a quarter of that on groceries. "
            "She spends half of the rest on books. "
            "What is the amount of money Nora has left?",
            150.0,
        ),
        (
            "Nora has $100. She spends three-quarters of that on books. "
            "She spends half of that on groceries. "
            "What is the amount of money Nora has left?",
            None,
        ),
        # 4C: Day-indexed sequential stock ledgers with backward-day references
        (
            "On Monday Owen has 24 trading cards. On Tuesday Owen loses half of them. "
            "On Wednesday Owen buys 8 trading cards. "
            "On Thursday Owen buys a third of what Owen had on Tuesday. "
            "How many trading cards does Owen have on Thursday?",
            24.0,
        ),
        (
            "On Monday Owen has 24 trading cards. On Tuesday Owen loses half of them. "
            "On Wednesday Owen buys 8 trading cards. "
            "On Thursday Owen buys a third of what Owen had on Tuesday. "
            "How many trading cards does Owen have on Tuesday?",
            12.0,
        ),
        (
            "On Monday Owen has 24 trading cards. On Tuesday Owen loses half of them. "
            "On Wednesday Owen buys 8 trading cards. "
            "On Thursday Owen buys a third of what Owen had on Tuesday. "
            "How many trading cards does Owen have on Wednesday?",
            20.0,
        ),
        (
            "Clara had 24 coins on Monday. On Tuesday, Clara lost a quarter of them. "
            "Clara bought 6 coins on Wednesday. "
            "On Thursday, she bought a third of what she had on Tuesday. "
            "How many coins did Clara have on Thursday?",
            30.0,
        ),
        (
            "On Monday Owen has 30 baseball cards. On Tuesday Owen loses half of them. "
            "How many baseball cards does he have on Friday?",
            None,
        ),
        (
            "On Monday Owen has 15 baseball cards. On Tuesday Owen loses half of them. "
            "How many baseball cards does he have on Tuesday?",
            None,
        ),
    ],
)
def test_tiered_collections_and_day_accounts(project, text, expected):
    result = solve(text, project.registry)
    if expected is None:
        assert not result.answer.committed, f"unexpected commit {result.value} for {text}"
    else:
        assert result.value == pytest.approx(expected), result.answer.reason


@pytest.mark.parametrize(
    "rule_id",
    [
        "arithmetic/collection-of-counted-items",
        "arithmetic/collection-tier-count-fronted",
        "arithmetic/collection-tier-count-canonical",
        "arithmetic/collection-tier-remainder-percent-fronted",
        "arithmetic/collection-tier-remainder-percent-canonical",
        "arithmetic/collection-tier-residual-had-price",
        "arithmetic/collection-tier-residual-cost",
        "arithmetic/spend-fraction-of-pool",
        "arithmetic/spend-fraction-of-remainder",
        "arithmetic/spend-fraction-of-the-rest",
        "arithmetic/weekday-stock-fraction-change",
        "arithmetic/weekday-stock-fraction-of-named-day",
    ],
)
def test_phase4_rules_generate_cleanly(project, rule_id):
    for seed in (1, 7):
        cand = generate_candidate(project, rule_id=rule_id, seed=seed, generation_mode="strict")
        assert cand.clean_reading, f"{rule_id} seed={seed}: {cand.sentence!r} defs={cand.deficiencies}"
