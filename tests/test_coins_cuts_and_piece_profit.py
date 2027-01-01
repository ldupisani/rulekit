"""Phase 8 (GSM8K 201–300): Coin comparative chains (`coin-sum-in-cents`),
cut-length sequential remainders (explicit sections/length vs unitless decline),
and multi-piece production profit (`net-profit-over-stated-costs` + decline on
malformed progressive 'is having').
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


def test_coin_chain_word_problem_vs_ordinary_and_explicit_units(project):
    # 4 nickels (20c), 7 quarters (175c), 10 dimes (100c) => 295 cents / $2.95
    base = (
        "Toby has some coins. "
        "He has 3 more quarters than nickels and 3 more dimes than quarters. "
    )
    unitless = base + "If he has 4 nickels, how much money does he have?"
    wp = solve(unitless, project.registry)
    assert wp.value == 295.0
    assert any(a.id == "coin-sum-in-cents" for a in wp.answer.assumptions)

    ord_reg = replace(project.registry, assumption_reading="ordinary")
    ordinary = solve(unitless, ord_reg)
    assert ordinary.value is None
    assert ordinary.answer.clarification is not None
    opts = {o.id.partition("/")[0]: o.id for o in ordinary.answer.clarification.options}
    assert "cents" in opts and "dollars" in opts
    assert solve(unitless, ord_reg, interpretation=opts["cents"]).value == 295.0
    assert abs(solve(unitless, ord_reg, interpretation=opts["dollars"]).value - 2.95) < 1e-6

    # Explicit unit commits unconditionally even under ordinary reading
    in_cents = solve(base + "If he has 4 nickels, how much money, in cents, does he have?", ord_reg)
    assert in_cents.value == 295.0
    assert not in_cents.answer.assumptions

    in_dollars = solve(base + "If he has 4 nickels, how much money, in dollars, does he have?", ord_reg)
    assert abs(in_dollars.value - 2.95) < 1e-6
    assert not in_dollars.answer.assumptions

    # Single-clause coin comparisons must preserve ordinary coin-count asks
    # (never convert a coin count into total monetary value in that coin).
    assert solve(
        "Nora has 10 nickels. She has 5 more dimes than nickels. How many dimes does Nora have?",
        project.registry,
    ).value == 15.0
    assert solve(
        "Nora has 10 nickels. She has 5 fewer pennies than nickels. How many pennies does Nora have?",
        project.registry,
    ).value == 5.0
    assert solve(
        "Nora has 10 nickels. She has 5 more quarters than nickels. How many quarters does Nora have?",
        project.registry,
    ).value == 15.0
    # Single-clause coin comparison STILL supports explicit monetary totals via Relation
    assert solve(
        "Nora has 10 nickels. She has 5 more dimes than nickels. How many cents does Nora have?",
        project.registry,
    ).value == 200.0


def test_cut_length_remainder_explicit_units_and_unitless_decline(project):
    # 800 feet / 20-foot sections = 40 sections -> give 1/5 (32 left) -> store 1/4 (24 sections = 480 feet)
    premises = (
        "Bram buys 800 feet of rope. "
        "He splits it up into 20-foot sections. "
        "He gives 1/5 of that to a neighbor. "
        "He then puts 1/4 of the rest in storage. "
    )
    sec_res = solve(premises + "How many sections does he keep on hand?", project.registry)
    assert sec_res.value == 24.0

    len_res = solve(premises + "How many feet of rope does he keep on hand?", project.registry)
    assert len_res.value == 480.0

    # Unitless ask MUST stay safely declined
    unitless = solve(premises + "How much does he keep on hand?", project.registry)
    assert unitless.value is None


def test_piece_production_profit_clean_vs_malformed_and_money_assumption(project):
    # 10 cakes * 4 pieces = 40 pieces * $3 = $120 rev; cost = 10 * $1 = $10; net profit = $110
    clean = (
        "One cake costs $3 for a piece. "
        "Each cake has 4 pieces. "
        "During one hour the bakery can make 10 cakes. "
        "Creating one cake costs the bakery $1. "
    )
    # Explicit 'profit' commits unconditionally even under ordinary reading
    ord_reg = replace(project.registry, assumption_reading="ordinary")
    profit_res = solve(
        clean + "Considering the bakery would be able to sell all cake pieces, how much profit would it make?",
        ord_reg,
    )
    assert profit_res.value == 110.0
    assert not profit_res.answer.assumptions

    # 'how much money' discloses net-profit-over-stated-costs under word-problem and prompts under ordinary
    money_q = clean + "Considering the bakery would be able to sell all cake pieces, how much money would it make?"
    wp = solve(money_q, project.registry)
    assert wp.value == 110.0
    assert any(a.id == "net-profit-over-stated-costs" for a in wp.answer.assumptions)

    ordinary = solve(money_q, ord_reg)
    assert ordinary.value is None
    assert ordinary.answer.clarification is not None
    opts = {o.id.partition("/")[0]: o.id for o in ordinary.answer.clarification.options}
    assert "net-profit" in opts and "gross-revenue" in opts
    assert solve(money_q, ord_reg, interpretation=opts["net-profit"]).value == 110.0
    assert solve(money_q, ord_reg, interpretation=opts["gross-revenue"]).value == 120.0

    # Malformed progressive 'Each cake is having 4 pieces.' MUST stay declined
    malformed = (
        "One cake costs $3 for a piece. "
        "Each cake is having 4 pieces. "
        "During one hour the bakery can make 10 cakes. "
        "Creating one cake costs the bakery $1. "
        "Considering the bakery would be able to sell all cake pieces, how much money would it make?"
    )
    assert solve(malformed, project.registry).value is None

    # Ordinary distributive piece-per-whole holdings must stay handled by the general fold
    assert solve(
        "Nora bought 3 pizzas. Each pizza has 6 pieces. How many pieces does Nora have?",
        project.registry,
    ).value == 18.0


PHASE8_RULES = [
    "arithmetic/coin-comparative-two-step",
    "arithmetic/split-length-into-sections",
    "arithmetic/give-fraction-of-that",
    "arithmetic/store-fraction-of-rest",
    "arithmetic/unit-piece-price",
    "arithmetic/timed-production-output",
    "arithmetic/unit-creation-cost",
    "arithmetic/sell-all-pieces-assumption",
]

PHASE8_ASKS = [
    "ask/remaining-sections-on-hand",
    "ask/remaining-length-of-material-on-hand",
    "ask/piece-production-earnings",
]


def test_phase8_strict_generation(project):
    ravail = {entry.id: entry for entry in list_rule_availability(project)}
    for rid in PHASE8_RULES:
        assert ravail[rid].supported, f"{rid} blocked: {ravail[rid].blockers}"
        cand = generate_candidate(project, rule_id=rid, seed=0, generation_mode="strict")
        assert cand and cand.sentence

    aavail = {entry.id: entry for entry in list_ask_availability(project)}
    for aid in PHASE8_ASKS:
        assert aavail[aid].supported, f"{aid} blocked: {aavail[aid].blockers}"
        scen = generate_ask_scenario(project, ask_id=aid, seed=0, scenario_mode="ask_only")
        assert scen and scen.question
