"""Phase 5 (GSM8K 201–300): Periodic population net-flow reconstruction,
geometric deposit recovery, iterative ordinal age growth, ordinal container
averages, arithmetic/geometric sequence continuation (word-problem vs ordinary),
two-period percent totals, and backward surface-stock reconstruction.
"""

from dataclasses import replace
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
        # Periodic birth/death net flow -> initial population
        (
            "Tiger cubs are born at the rate of 4 per month and tigers die at the rate of 1 per month. "
            "If there are 86 tigers in Denali after 1 year, how many tigers were there in Denali at first?",
            50.0,
        ),
        # Generalized non-animal active inflow/outflow + passive inflow/outflow
        (
            "Members join at the rate of 5 per month and members leave at the rate of 2 per month. "
            "If there are 86 members in Springfield after 1 year, how many members were there in Springfield at first?",
            50.0,
        ),
        (
            "Boxes are added at the rate of 6 per week and boxes are removed at the rate of 2 per week. "
            "If there are 70 boxes in Denver after 5 weeks, how many boxes were there in Denver at first?",
            50.0,
        ),
        # Negative reconstructed initial stock declines safely
        (
            "Tiger cubs are born at the rate of 5 per month and tigers die at the rate of 1 per month. "
            "If there are 20 tigers in Denali after 1 year, how many tigers were there in Denali at first?",
            None,
        ),
        # Multi-period geometric doubling deposit sum -> first year (3-period and 2-period)
        (
            "After 4 years, the jar was opened and it contained $300 in change. "
            "If the second, third, and fourth-year she doubled the amount of money she put in the jar "
            "from the amount she had put in the previous year, "
            "how much money, in dollars, did she put in the jar the first year?",
            20.0,
        ),
        (
            "After 3 years, the jar contained $140. "
            "If the second and third year she doubled the amount of money she put in the jar "
            "from the amount she had put in the previous year, "
            "how much money, in dollars, did she put in the jar the first year?",
            20.0,
        ),
        # Skipped period in geometric deposit schedule must decline safely
        (
            "After 4 years, the jar contained $300. "
            "If the third and fourth year she doubled the amount of money she put in the jar "
            "from the amount she had put in the previous year, "
            "how much money, in dollars, did she put in the jar the first year?",
            None,
        ),
        # Iterative proportional growth across ordinal items
        (
            "A cabinet houses four scrolls. The first scroll is 160 years old. "
            "If each scroll is older than the last by half as many years as the last scroll's age, "
            "how old is the fourth scroll?",
            540.0,
        ),
        # Target ordinal exceeding stated item count declines
        (
            "A cabinet houses three scrolls. The first scroll is 160 years old. "
            "If each scroll is older than the last by half as many years as the last scroll's age, "
            "how old is the fourth scroll?",
            None,
        ),
        # Ordinal semicolon-separated container list -> mean (3 and 2 containers)
        (
            "The first included 8 roses; the second included 12 roses; the third included 10 roses. "
            "What is the average number of roses in the bouquets?",
            10.0,
        ),
        (
            "The first included 14 tulips; the second included 22 tulips. "
            "What is the average number of tulips in the vases?",
            18.0,
        ),
        # 3-term geometric & arithmetic sequence continuations (word-problem mode)
        (
            "One of Bram's resolutions is to start saving. He started to save $3 in January. "
            "This is followed by $6 in February and $12 in March. "
            "If he continues this saving pattern, how much will be his total savings after 5 months?",
            93.0,
        ),
        (
            "He started to save $5 in January. "
            "This is followed by $10 in February and $15 in March. "
            "If he continues this saving pattern, how much will be his total savings after 4 months?",
            50.0,
        ),
        # Fewer than 3 observed terms must decline
        (
            "He started to save $3 in January. This is followed by $6 in February. "
            "If he continues this saving pattern, how much will be his total savings after 5 months?",
            None,
        ),
        # Non-constant (neither arithmetic nor geometric) sequence must decline
        (
            "He started to save $7 in January. This is followed by $11 in February and $19 in March. "
            "If he continues this saving pattern, how much will be his total savings after 5 months?",
            None,
        ),
        # Non-consecutive months must decline
        (
            "He started to save $4 in January. This is followed by $8 in March and $16 in April. "
            "If he continues this saving pattern, how much will be his total savings after 5 months?",
            None,
        ),
        # Relative-period percent decrease & increase + two-period sum
        (
            "Maren used 20 gallons of oil this week. Last week she used 25% less. "
            "How much oil did she use in total for the two weeks?",
            35.0,
        ),
        (
            "Bram used 40 liters of oil this month. Last month he used 10% more. "
            "How much oil did he use in total for the two months?",
            84.0,
        ),
        # Backward surface-stock reconstruction (with sweet/candy context synonym)
        (
            "Bram came and took half of all the candies and 5 more candies. "
            "Then Maren came and took the remaining 9 sweets. "
            "How many sweets were on the counter at first?",
            28.0,
        ),
    ],
)
def test_phase5_recurrences_and_reconstructions(project, text, expected):
    res = solve(text, project.registry)
    if expected is None:
        assert not res.answer.committed, f"unexpected commit {res.value} for: {text}"
    else:
        assert res.value == pytest.approx(expected), f"got {res.value} ({res.answer.reason}) for: {text}"


def test_phase5_sequence_extrapolation_ordinary_vs_word_problem(project):
    text = (
        "He started to save $3 in January. "
        "This is followed by $6 in February and $12 in March. "
        "If he continues this saving pattern, how much will be his total savings after 5 months?"
    )
    wp_res = solve(text, project.registry)
    assert wp_res.value == pytest.approx(93.0)
    assert any(a.id == "extrapolated-sequence-pattern" for a in wp_res.answer.assumptions)

    ord_reg = replace(project.registry, assumption_reading="ordinary")
    ord_res = solve(text, ord_reg)
    assert not ord_res.answer.committed
    assert ord_res.answer.clarification is not None
    opt_id = ord_res.answer.clarification.options[0].id
    confirmed = solve(text, ord_reg, interpretation=opt_id)
    assert confirmed.value == pytest.approx(93.0)


PHASE5_RULES = [
    "arithmetic/periodic-population-flow-passive",
    "arithmetic/periodic-population-flow-active",
    "arithmetic/located-population-after-duration",
    "arithmetic/container-contained-currency-after-duration",
    "arithmetic/ordinal-three-periods-scaled-deposit",
    "arithmetic/ordinal-two-periods-scaled-deposit",
    "arithmetic/ordinal-object-age-years",
    "arithmetic/each-object-older-by-fraction-of-last",
    "arithmetic/three-ordinal-included-counts",
    "arithmetic/two-ordinal-included-counts",
    "arithmetic/one-of-possessed-resolutions-saving",
    "arithmetic/started-to-save-currency-in-month",
    "arithmetic/followed-by-two-month-terms",
    "arithmetic/followed-by-one-month-term",
    "arithmetic/continues-saving-pattern",
    "arithmetic/relative-period-percent-change",
    "arithmetic/took-fraction-of-all-and-more",
]

PHASE5_ASKS = [
    "ask/how-many-there-in-place-at-first",
    "ask/how-much-deposited-first-period",
    "ask/how-old-is-ordinal-object",
    "ask/average-number-in-containers",
    "ask/total-savings-after-months",
    "ask/how-much-substance-used-for-periods",
    "ask/how-many-on-surface-at-first",
]


def test_phase5_all_rules_and_asks_generate(project):
    rule_av = {item.id: item for item in list_rule_availability(project)}
    for rid in PHASE5_RULES:
        assert rule_av[rid].supported, f"{rid} not generative: {rule_av[rid].blockers}"
        cand = generate_candidate(project, rule_id=rid, seed=0, generation_mode="strict")
        assert cand.target_rule == rid

    ask_av = {item.id: item for item in list_ask_availability(project)}
    for aid in PHASE5_ASKS:
        assert ask_av[aid].supported, f"{aid} not generative: {ask_av[aid].blockers}"
        scen = generate_ask_scenario(project, ask_id=aid, seed=0, scenario_mode="ask_only")
        assert scen.target_ask == aid
