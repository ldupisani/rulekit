"""Phase 1 (GSM8K 201–300): Denominated cash, purchase residuals, equal-spend
balances, change-implied consumption rates, and conditional tender change.
"""

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario, generate_candidate
from rulekit.kernel.engine import solve

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def project():
    return load_project(REPO / "projects/curated")


@pytest.mark.parametrize(
    "text,expected",
    [
        # Clean purchase residual (malformed 'for$ 4' stays safely declined)
        (
            "Owen bought 3 soft drinks for $4 each and 6 muffins. "
            "He spent a total of 36 dollars. "
            "How much did each muffin cost?",
            4.0,
        ),
        (
            "Owen bought 3 soft drinks for$ 4 each and 6 muffins. "
            "He spent a total of 36 dollars. "
            "How much did each muffin cost?",
            None,
        ),
        # Multi-denomination cash holdings comparison (2 and 3 denominations)
        (
            "Owen has 8 $20 and 5 $5 bills. "
            "Clara has 12 $10 and 3 $5 bills. "
            "How much more money does Owen have than Clara?",
            50.0,
        ),
        (
            "Clara has 5 ten-dollar bills and 4 five-dollar bills. "
            "Owen has 2 twenty-dollar bills and 3 five-dollar bills. "
            "How much more money does Clara have than Owen?",
            15.0,
        ),
        # Equal-spend two-buyer balance (pronoun and named variants, plus decline)
        (
            "Owen and Clara went to the bakery to buy lunch. "
            "They paid the same sum. "
            "Owen bought a bottle of juice at $2 and three muffins at $3 each. "
            "Clara ordered two bagels for $5 and a bottle of milk. "
            "How much did Clara's milk cost?",
            6.0,
        ),
        (
            "Owen and Clara spent the same sum. "
            "Clara ordered two bagels for $5 and a juice. "
            "Owen bought a bottle of tea at $2 and two pastries at $4 each. "
            "How much did Clara's juice cost?",
            5.0,
        ),
        (
            "Owen and Clara spent the same sum. "
            "Owen bought a bottle of tea at $2 and one pastry at $2 each. "
            "Clara ordered two bagels for $6 and a juice. "
            "How much did Clara's juice cost?",
            None,
        ),
        # Lot total cost less on-sale subset -> remaining uniform unit price
        (
            "Nora bought six kittens for a total cost of $600. "
            "Four kittens are on sale for $100 each. "
            "How much does each of those two other kittens cost if they cost the same?",
            100.0,
        ),
        (
            "Four kittens are on sale for $100 each. "
            "Nora bought six kittens for a total cost of $600. "
            "How much does each of those two other kittens cost if they cost the same?",
            100.0,
        ),
        (
            "Nora bought six kittens for a total cost of $600. "
            "Four kittens are on sale for $100 each. "
            "How much does each of those three other kittens cost if they cost the same?",
            None,
        ),
        # Denominated bills minus change -> unit price -> daily average consumption
        (
            "Owen has 4 five-dollar bills and 2 ten-dollar bills. "
            "He goes to buy pears, which cost $2 per kilogram. "
            "He buys what he wants and has $12 in change. "
            "He plans to eat the pears all in one week. "
            "How many kilograms does he eat on average per day?",
            2.0,
        ),
        (
            "Owen has 4 five-dollar bills and 2 ten-dollar bills. "
            "He goes to buy pears, which cost $2 per kilogram. "
            "He buys what he wants and has $45 in change. "
            "He plans to eat the pears all in one week. "
            "How many kilograms does he eat on average per day?",
            None,
        ),
        # Impersonal per-unit service cost + extent-attributed copies + purchases + tender change
        (
            "It costs $.20 to copy one page. "
            "Clara wants to copy 5 copies of her 20-page report. "
            "She also wants to buy 4 notebooks that each cost $2.50. "
            "If she pays the shop with 2 twenty dollar bills, how much money should she get in change?",
            10.0,
        ),
        (
            "It costs $.20 to copy one page. "
            "Clara wants to copy 5 copies of her 20-page report. "
            "She also wants to buy 4 notebooks that each cost $2.50. "
            "If she pays the shop with 1 twenty dollar bill, how much money should she get in change?",
            None,
        ),
        # Compound nouns ('candy bar', 'soft drink', 'fruit drink') must stay
        # compositional so head-noun prices, aggregations, and subset guards work.
        (
            "Nora bought 3 candy bars. Each bar costs $2. How much did Nora spend?",
            6.0,
        ),
        (
            "Nora bought 3 soft drinks. Each drink costs $2. How much did Nora spend?",
            6.0,
        ),
        (
            "Nora bought 3 chocolate bars and 4 candy bars. How many bars did Nora buy?",
            7.0,
        ),
        (
            "Nora bought 3 fruit drinks and 4 soft drinks. How many drinks did Nora buy?",
            7.0,
        ),
        (
            "Nora has 5 candy bars. She ate 2 bars. How many candy bars does Nora have left?",
            None,
        ),
        (
            "Owen and Clara went to the market. They spent the same amount. "
            "Owen bought a can of soda at $1 and two hamburgers at $2 each. "
            "Clara ordered two sandwiches for $3 and a can of fruit drink. "
            "How much did Clara's fruit drink cost?",
            2.0,
        ),
    ],
)
def test_denominated_cash_and_purchase_residuals(project, text, expected):
    result = solve(text, project.registry)
    if expected is None:
        assert not result.answer.committed, f"unexpected commit {result.value} for {text}"
    else:
        assert result.value == pytest.approx(expected), result.answer.reason


@pytest.mark.parametrize(
    "rule_id",
    [
        "arithmetic/same-amount-spent-pronoun",
        "arithmetic/same-amount-spent-named",
        "arithmetic/partitive-and-unit-priced-order",
        "arithmetic/flat-priced-and-unpriced-order",
        "arithmetic/bought-items-for-total-cost",
        "arithmetic/subset-on-sale-unit-price",
        "arithmetic/uniform-cost-assumption",
        "arithmetic/relative-measure-unit-price",
        "arithmetic/purchase-change-remaining",
        "arithmetic/consume-all-in-duration",
        "arithmetic/impersonal-unit-service-cost",
        "arithmetic/planned-copy-extent-service",
        "arithmetic/planned-item-each-cost",
        "arithmetic/cash-tender-payment",
    ],
)
def test_phase1_premise_rules_generate_cleanly(project, rule_id):
    cand = generate_candidate(project, rule_id=rule_id, seed=0, generation_mode="strict")
    assert cand.target_rule == rule_id


@pytest.mark.parametrize(
    "ask_id",
    [
        "ask/remaining-subset-unit-price",
        "ask/average-measure-per-period",
        "ask/change-from-conditional-tender",
    ],
)
def test_phase1_asks_generate_cleanly(project, ask_id):
    ex = generate_ask_scenario(project, ask_id=ask_id, seed=0, scenario_mode="ask_only")
    assert ex.target_ask == ask_id
