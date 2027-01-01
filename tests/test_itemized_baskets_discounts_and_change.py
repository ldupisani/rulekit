"""Itemized purchase baskets, threshold discounts, flat rebates, and basket change."""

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
        # Discounted item cost across domains, paraphrases, and orderings
        (
            "A magazine subscription is offered with a 40% discount. "
            "How much does the discounted subscription cost if a subscription normally costs $100?",
            60.0,
        ),
        (
            "A magazine subscription normally costs $100. It is offered with a 40% discount. "
            "What is the discounted price of the subscription?",
            60.0,
        ),
        (
            "A concert ticket is offered with a 25% discount. "
            "If a ticket normally costs $60, how much does the discounted ticket cost?",
            45.0,
        ),
        (
            "A novel is offered with a $6 discount. "
            "How much does the discounted novel cost if a novel normally costs $20?",
            14.0,
        ),
        # Decline when flat discount exceeds price or no discount exists
        (
            "A novel is offered with a $30 discount. "
            "How much does the discounted novel cost if a novel normally costs $20?",
            None,
        ),
        (
            "A novel normally costs $20. How much does the discounted novel cost?",
            None,
        ),
        # Threshold-gated discounts: strict > vs inclusive >=
        (
            "Clara's bakery is offering 10% on advanced orders over $50.00. "
            "She orders 3 quiches for $12.00 each, 5 croissants at $4.00 each and 4 buttermilk biscuits for $1.00 each. "
            "How much will Clara's order be with the discount?",
            54.0,
        ),
        (
            "Clara's bakery is offering 10% on orders over $50. "
            "She orders 2 quiches for $15 each and 4 croissants at $5 each. "
            "How much will Clara's order be with the discount?",
            None,
        ),
        (
            "Clara's bakery is offering 10% on orders of at least $50. "
            "She orders 2 quiches for $15 each and 4 croissants at $5 each. "
            "How much will Clara's order be with the discount?",
            45.0,
        ),
        # Relative-clause itemized purchase lists in both orderings + store-wide offer + tender change
        (
            "The nursery was offering 10% off all purchases. "
            "Owen bought 5 pansies at $2.50 each, one hydrangea that cost $12.50 and 5 petunias that cost $1.00 each. "
            "If he paid with a $50 bill, how much change would Owen receive back from his purchase?",
            23.0,
        ),
        (
            "The nursery was offering 10% off all purchases. "
            "Owen bought one hydrangea that cost $12.50, 5 petunias that cost $1.00 each and 5 pansies at $2.50 each. "
            "If he paid with a $50 bill, how much change did Owen get?",
            23.0,
        ),
        # Semicolon-delimited itemized lists + flat rebate + basket total ask
        (
            "Nora is purchasing gifts for her family. "
            "She purchased 3 polo shirts for $24 each; 2 necklaces for $70 each; and 1 computer game for $80. "
            "Since Nora purchased all those using her card, she received a $12 rebate. "
            "What is the total cost of the items after the rebate?",
            280.0,
        ),
        (
            "Nora purchased 3 shirts for $20 each and 2 hats for $15 each. "
            "What is the total cost of the items?",
            90.0,
        ),
        # Decline if rebate exceeds basket total, two conflicting discounts, or two buyers
        (
            "Nora purchased 1 hat for $10. Nora received a $15 rebate. "
            "What is the total cost of the items after the rebate?",
            None,
        ),
        (
            "Nora purchased 3 shirts for $20 each. Owen received a $10 rebate. "
            "What is the total cost of the items after the rebate?",
            None,
        ),
        (
            "Nora purchased 3 shirts for $20 each. Owen purchased 2 hats for $15 each. "
            "What is the total cost of the items?",
            None,
        ),
        (
            "A book is offered with a 10% discount and a 20% discount. "
            "How much does the discounted book cost if a book normally costs $50?",
            None,
        ),
        # Packaged items + whole-basket cash tender -> change
        (
            "Lena bought 4 boxes of drinks at $6 each box and 8 boxes of pizzas at $12 each box for her party. "
            "She paid $150 for all the items. How much change did Lena get back?",
            30.0,
        ),
        (
            "Lena bought 4 boxes of drinks at $6 each box and 8 boxes of pizzas at $12 each box. "
            "She paid $100 for all the items. How much change did Lena get back?",
            None,
        ),
    ],
)
def test_itemized_baskets_discounts_and_change(project, text, expected):
    result = solve(text, project.registry)
    if expected is None:
        assert not result.answer.committed, f"unexpected commit {result.value} for {text}"
    else:
        assert result.value == pytest.approx(expected), result.answer.reason


def test_local_evidence_on_discounted_and_adjusted_asks(project):
    r1 = solve(
        "A magazine subscription is offered with a 40% discount. "
        "How much does the discounted subscription cost if a subscription normally costs $100?",
        project.registry,
    )
    assert r1.value == pytest.approx(60.0)
    assert r1.question_frame is not None
    assert any(c.kind == "discount-applied" for c in r1.question_frame.clauses)

    r2 = solve(
        "Nora purchased 3 shirts for $20 each and 2 hats for $15 each. "
        "Nora received a $10 rebate. What is the total cost of the items after the rebate?",
        project.registry,
    )
    assert r2.value == pytest.approx(80.0)
    assert r2.question_frame is not None
    assert any(c.kind == "order-adjustment" for c in r2.question_frame.clauses)


@pytest.mark.parametrize(
    "rule_id",
    [
        "arithmetic/threshold-percent-discount-gt",
        "arithmetic/threshold-percent-discount-gt-progressive",
        "arithmetic/threshold-percent-discount-ge",
        "arithmetic/threshold-percent-discount-ge-progressive",
        "arithmetic/seller-all-purchases-discount",
        "arithmetic/seller-all-purchases-discount-progressive",
        "arithmetic/received-flat-coupon-rebate",
        "arithmetic/tender-payment-for-basket",
    ],
)
def test_discount_and_order_rules_generate_cleanly(project, rule_id):
    for seed in (1, 7):
        cand = generate_candidate(project, rule_id=rule_id, seed=seed, generation_mode="strict")
        assert cand.clean_reading, f"{rule_id} seed={seed}: {cand.text!r} defs={cand.deficiencies}"
