"""Phase 8: simple-interest balances, compound-duration activity counts, scaled work costs, and loan horizons."""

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
        # 8A: Comparative account balance + simple interest (and strict declines on compound / typo)
        (
            "Nora has $200 more in her savings account than Owen has in his savings account. "
            "Nora's account earns her simple interest at the rate of 10% per annum. "
            "If Owen has $400, how much money will Nora have after two years?",
            720.0,
        ),
        (
            "Nora has $100 less in her account than Owen has in his account. "
            "Nora's account earns simple interest at the rate of 5% per year. "
            "If Owen has $500, how much money will Nora have after 3 years?",
            460.0,
        ),
        (
            "Nora has $200 more in her savings account than Owen has in his savings account. "
            "Nora's account earns her compound interest at the rate of 10% per annum. "
            "If Owen has $400, how much money will Nora have after two years?",
            None,
        ),
        (
            "Nora has $200 more in her savings account than Owen has in his savings account. "
            "Nora's account earns her simple interest at the rate of 10% per annum. "
            "If Owen has $400, how much money will Nola have after two years?",
            None,
        ),
        # 8B: Per-item duration + compound duration + multiplicative day counts
        (
            "Owen enjoys watching movies on the local channel, where every movie lasts 60 minutes. "
            "On Tuesday, he watched several full-length movies on the local channel for a total of "
            "3 hours and 30 minutes, and on Wednesday he watched on the same channel twice as many "
            "movies as he did on Tuesday. "
            "What is the maximum number of full-length movies Owen could have watched during these two days?",
            9.0,
        ),
        (
            "Every episode lasts 45 minutes. "
            "On Monday, Clara watched several episodes for a total of 3 hours. "
            "On Tuesday, Clara watched 3 times as many episodes as Clara did on Monday. "
            "What is the maximum number of episodes Clara could have watched during these two days?",
            16.0,
        ),
        # 8C: Percent-longer/shorter prior work duration x scaled per-unit cost
        (
            "Nora filmed a new movie that is 50% longer than her previous 2-hour long movie. "
            "Her previous movie cost $40 per minute to film, and the newest movie cost twice as much "
            "per minute to film as the previous movie. "
            "What was the total amount of money required to film Nora's entire newest film?",
            14400.0,
        ),
        (
            "Owen recorded a new podcast that is 25% shorter than his previous 2-hour long podcast. "
            "His previous podcast cost $20 per minute to record. "
            "The newest podcast cost 3 times as much per minute to record as the previous podcast. "
            "What was the total amount of money required to record Owen's entire newest podcast?",
            5400.0,
        ),
        # 8D: Zero-interest loan repayment horizon difference (elided vs explicit second unit, declines)
        (
            "Owen bought his first used car for $4,800. "
            "Owen borrowed the money from his dad who said he could pay him back the full amount over 4 years. "
            "Owen decided he would pay his dad back the full amount in 2 years. "
            "How much more is Owen spending per month to pay the loan off in 2 years instead of 4?",
            100.0,
        ),
        (
            "Nora bought a new bike for $1,200. "
            "Nora borrowed the money from her friend who said she could pay her back the full amount over 2 years. "
            "Nora decided she would pay her friend back the full amount in 1 year. "
            "How much more is Nora spending per month to pay the loan off in 1 year instead of 2 years?",
            50.0,
        ),
        (
            "Owen bought his first used car for $4,800. "
            "Owen borrowed the money from his dad who said he could pay him back the full amount over 4 years. "
            "Owen decided he would pay his dad back the full amount in 2 years. "
            "How much more is Owen spending per month to pay the loan off in 3 years instead of 4?",
            None,
        ),
    ],
)
def test_interest_scaled_rates_and_loan_horizons(project, text, expected):
    result = solve(text, project.registry)
    if expected is None:
        assert not result.answer.committed, f"unexpected commit {result.value} for {text}"
    else:
        assert result.value == pytest.approx(expected), result.answer.reason


@pytest.mark.parametrize(
    "rule_id",
    [
        "arithmetic/account-balance-difference",
        "arithmetic/simple-interest-rate",
        "arithmetic/compound-duration-activity",
        "arithmetic/single-duration-activity",
        "arithmetic/relative-day-activity-count",
        "arithmetic/prior-work-unit-cost",
        "arithmetic/scaled-work-unit-cost",
        "arithmetic/purchase-for-principal",
        "arithmetic/loan-repayment-horizon-baseline",
        "arithmetic/loan-repayment-horizon-revised",
    ],
)
def test_phase8_rules_generate_cleanly(project, rule_id):
    for seed in (1, 7):
        cand = generate_candidate(project, rule_id=rule_id, seed=seed, generation_mode="strict")
        assert cand.clean_reading, f"{rule_id} seed={seed}: {cand.sentence!r} defs={cand.deficiencies}"
