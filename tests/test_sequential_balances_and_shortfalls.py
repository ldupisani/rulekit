"""Phase 2 (GSM8K 201–300): Relative payment chains, sequential remainder-fraction
spends/losses, multi-target cash spend lists, multi-occasion earnings shortfalls,
multi-account fractional balances, and scholarship/income fee shortfalls.
"""

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import (
    generate_ask_scenario,
    generate_candidate,
    list_ask_availability,
    list_rule_availability,
)
from rulekit.kernel.engine import solve

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def project():
    return load_project(REPO / "projects/curated")


@pytest.mark.parametrize(
    "text,expected",
    [
        # Relative payment chains from an opening fund
        (
            "Owen won $120 in a contest. He planned to use the cash to pay off bills. "
            "He paid $20 to Clara. He then paid twice as much to Nora, as he had paid to Clara. "
            "Then finally, he paid half as much to Milo, as he had paid to Nora. "
            "How much money, in dollars, does he have left after paying off bills?",
            40.0,
        ),
        (
            "Clara has $200. She paid $30 to Owen. "
            "She then paid twice as much to Nora, as she had paid to Owen. "
            "How much money, in dollars, does she have left after paying off loans?",
            110.0,
        ),
        # Overspend in relative payment chain must decline
        (
            "Owen won $50 in a contest. He paid $20 to Clara. "
            "He then paid twice as much to Nora, as he had paid to Clara. "
            "How much money, in dollars, does he have left after paying off loans?",
            None,
        ),
        # Sequential spend + "what's left" fractional deductions
        (
            "Bram has $2000. He spends $800 on a new bicycle, "
            "and then spends half of what's left on a coat. "
            "Bram then loses a fourth of what he has left. "
            "How much money does Bram have left?",
            450.0,
        ),
        (
            "Maren has $1000. She spends $200 on a jacket, "
            "and then spends half of what's left on a watch. "
            "How much money does Maren have left?",
            400.0,
        ),
        # Overspend on flat spend declines
        (
            "Bram has $500. He spends $600 on a new bicycle, "
            "and then spends half of what's left on a coat. "
            "How much money does Bram have left?",
            None,
        ),
        # Coordinated cash gift + 3-item and 2-item spend lists
        (
            "Bram's mother asked him to visit the grocery to pick up snacks "
            "and gave him $80, so he spent $15 on grapes, $20 on pears and $5 on plums. "
            "How much money does Bram have left?",
            40.0,
        ),
        (
            "Maren's father asked her to visit the bakery to pick up treats "
            "and gave her $50, so she spent $12 on muffins and $8 on bread. "
            "How much money does Maren have left?",
            30.0,
        ),
        # Itemized spends exceeding gifted cash decline
        (
            "Bram's mother asked him to visit the grocery to pick up snacks "
            "and gave him $30, so he spent $15 on grapes, $20 on pears and $5 on plums. "
            "How much money does Bram have left?",
            None,
        ),
        # Multi-occasion earnings + relative half-that-amount shortfall (both orderings)
        (
            "Owen earned $24 on Saturday but he only managed to earn half that amount on Sunday. "
            "He earned $14 the previous week. "
            "How much more money does he need to earn to give him the $70 he needs to buy a new coat?",
            20.0,
        ),
        (
            "Clara earned $30 last week. "
            "Clara earned $20 on Friday but she only managed to earn half that amount on Saturday. "
            "How much more money does she need to earn to give her the $80 she needs to buy a new watch?",
            20.0,
        ),
        # Already exceeded target declines
        (
            "Owen earned $40 on Saturday but he only managed to earn half that amount on Sunday. "
            "He earned $25 the previous week. "
            "How much more money does he need to earn to give him the $70 he needs to buy a new coat?",
            None,
        ),
        # Ordinary weekday earnings total must stay handled by the general fold
        (
            "Owen earned $18 on Saturday. Owen earned $25 on Sunday. "
            "How much money did Owen earn?",
            43.0,
        ),
        # Multi-account fractional shares of reference account
        (
            "Clara has two bank accounts. "
            "Each account has a quarter of the balance in Nora's account. "
            "If Nora's account balance is $2,000, what is the combined balance of both Clara's accounts?",
            1000.0,
        ),
        (
            "Owen has three bank accounts. "
            "Each account has a third of the balance in Clara's account. "
            "If Clara's account balance is $900, what is the combined balance of Owen's accounts?",
            900.0,
        ),
        # Fee liability minus percentage scholarship minus periodic earnings over deadline
        (
            "Owen's course fee is $100. "
            "He does a part-time job that pays him $15 per month "
            "and he has a scholarship that takes care of 20% of his course fee. "
            "If he needs to pay his course fee within 4 months, how much does Owen still need to pay?",
            20.0,
        ),
        # Reordered premise: scholarship & job stated before fee
        (
            "Clara has a scholarship that takes care of 25% of her club fee. "
            "Clara's club fee is $200. "
            "She has a part-time job that pays her $30 per month. "
            "If she needs to pay her club fee within 4 months, how much does Clara still need to pay?",
            30.0,
        ),
        # Earnings exceed remaining fee -> safely decline
        (
            "Owen's course fee is $60. "
            "He does a part-time job that pays him $20 per month "
            "and he has a scholarship that takes care of 50% of his course fee. "
            "If he needs to pay his course fee within 3 months, how much does Owen still need to pay?",
            None,
        ),
    ],
)
def test_phase2_sequential_balances_and_shortfalls(project, text, expected):
    res = solve(text, project.registry)
    if expected is None:
        assert not res.answer.committed, f"unexpected commit {res.value} for: {text}"
    else:
        assert res.value == pytest.approx(expected), f"got {res.value} ({res.answer.reason}) for: {text}"


PHASE2_RULES = [
    "arithmetic/paid-multiplier-to-recipient",
    "arithmetic/paid-fraction-to-recipient",
    "arithmetic/spend-fraction-of-whats-left",
    "arithmetic/lose-fraction-of-what-has-left",
    "arithmetic/spent-three-itemized-amounts",
    "arithmetic/spent-two-itemized-amounts",
    "arithmetic/earned-fraction-of-that-amount-on-weekday",
    "arithmetic/earned-currency-relative-period",
    "arithmetic/each-account-fraction-of-reference",
    "arithmetic/reference-account-balance",
    "arithmetic/owned-fee-liability",
    "arithmetic/job-pays-periodic-currency",
    "arithmetic/scholarship-covers-percent-of-fee",
    "arithmetic/need-to-pay-fee-within-duration",
]

PHASE2_ASKS = [
    "ask/money-left-in-unit-after-activity",
    "ask/more-money-needed-for-target",
    "ask/combined-multi-account-balance",
]


def test_phase2_all_rules_and_asks_generate(project):
    rule_av = {item.id: item for item in list_rule_availability(project)}
    for rid in PHASE2_RULES:
        assert rule_av[rid].supported, f"{rid} not generative: {rule_av[rid].blockers}"
        cand = generate_candidate(project, rule_id=rid, seed=0, generation_mode="strict")
        assert cand.target_rule == rid

    ask_av = {item.id: item for item in list_ask_availability(project)}
    for aid in PHASE2_ASKS:
        assert ask_av[aid].supported, f"{aid} not generative: {ask_av[aid].reason}"
        scen = generate_ask_scenario(project, ask_id=aid, seed=0, scenario_mode="ask_only")
        assert scen.target_ask == aid
