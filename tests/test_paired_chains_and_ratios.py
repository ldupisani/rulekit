"""Phase 7 (GSM8K 201–300): Paired multi-period comparisons, simultaneous future
age chains, inverse speed-ratio duration averages, ordinal birth-chain ages,
annual occasion gift accumulation, relative container capacity fit ratios,
created-work percentage duration adjustments, and 3-variable affine linear
systems (including decline on malformed comparative syntax).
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
        # Paired multi-period actor comparisons
        (
            "In the morning, Bram planted 30 seeds while Toby planted twice as much as Bram. "
            "In the afternoon, Bram planted 40 seeds while Toby planted 10 fewer seeds than Bram. "
            "How many seeds did they plant altogether?",
            160.0,
        ),
        (
            "In the morning, Maren collected 20 flowers while Sora collected thrice as much as Maren. "
            "In the afternoon, Maren collected 15 flowers while Sora collected 5 more flowers than Maren. "
            "How many flowers did they collect altogether?",
            115.0,
        ),
        # Negative computed count declines safely
        (
            "In the morning, Bram planted 10 seeds while Toby planted 25 fewer seeds than Bram. "
            "How many seeds did they plant altogether?",
            None,
        ),
        # Simultaneous future age multiples (forward and inverse)
        (
            "By the time Maren is three times as old as Sora, Sora will be four times as old as Toby. "
            "If Toby will be 5 years old, how old will Maren be?",
            60.0,
        ),
        (
            "By the time Maren is three times as old as Sora, Sora will be four times as old as Toby. "
            "If Maren will be 60 years old, how old will Toby be?",
            5.0,
        ),
        # Inverse speed ratio -> pair average duration (contracted and uncontracted)
        (
            "If Bram can read four times as fast as Toby, and the book takes him 10 days to read, "
            "what's the average number of days the two take to read the book?",
            25.0,
        ),
        (
            "If Maren can read three times as fast as Sora, and the report takes her 12 hours to read, "
            "what is the average number of hours the two take to read the report?",
            24.0,
        ),
        # Ordinal child birth-order chain (including ordinal birthday gap & fronted clause)
        (
            "Bram and Maren have four children, each with the same birthday. "
            "They gave birth to their first child exactly 18 years ago. "
            "They gave birth to their second child exactly two years after the birth of their first child. "
            "They gave birth to their third child on the third birthday of their second child. "
            "Four years after the birth of their third child, they gave birth to their fourth child. "
            "How old, in years, is their third child?",
            13.0,
        ),
        # Disconnected ordinal child declines safely
        (
            "Bram and Maren have four children, each with the same birthday. "
            "They gave birth to their first child exactly 18 years ago. "
            "How old, in years, is their third child?",
            None,
        ),
        # Relative full container capacity + free space -> fit multiple
        (
            "Maren's basket can hold twice as much as Bram's basket when both are full. "
            "Bram's basket is full when it has 15 pears, but currently space for 5 more. "
            "How many times could Bram's current number of pears fit into Maren's basket?",
            3.0,
        ),
        # Zero current apples (division by zero) declines safely
        (
            "Maren's basket can hold twice as much as Bram's basket when both are full. "
            "Bram's basket is full when it has 10 pears, but currently space for 10 more. "
            "How many times could Bram's current number of pears fit into Maren's basket?",
            None,
        ),
        # Created duration work + percent shortening & lengthening
        (
            "Sora created a 40-second commercial. "
            "Her boss told her to shorten the commercial by 25%. "
            "How long will this commercial be after Sora makes the desired changes?",
            30.0,
        ),
        (
            "Toby created a 20-second episode. "
            "His boss told him to lengthen the episode by 50%. "
            "How long will this episode be after Toby makes the desired changes?",
            30.0,
        ),
        # >=100% shortening declines safely
        (
            "Sora created a 40-second commercial. "
            "Her boss told her to shorten the commercial by 100%. "
            "How long will this commercial be after Sora makes the desired changes?",
            None,
        ),
        # Clean 3-variable affine comparative linear system (all 3 targets)
        (
            "Bram collects model cars, and he has 125 models total. "
            "Bram has 3 times as many Volvos as Hondas, and 2 more Hondas than twice the number of Mazdas. "
            "How many Volvos does Bram have?",
            84.0,
        ),
        (
            "Bram collects model cars, and he has 125 models total. "
            "Bram has 3 times as many Volvos as Hondas, and 2 more Hondas than twice the number of Mazdas. "
            "How many Mazdas does Bram have?",
            13.0,
        ),
        # Malformed 'more than twice the number of B than C' MUST stay declined
        (
            "Bram collects model cars, and he has 125 models total. "
            "Bram has 3 times as many Volvos as Hondas, and 2 more than twice the number of Hondas than Mazdas. "
            "How many Volvos does Bram have?",
            None,
        ),
    ],
)
def test_phase7_paired_chains_and_ratios(project, text, expected):
    res = solve(text, project.registry)
    if expected is None:
        assert res.value is None, f"expected decline, got {res.value}"
    else:
        assert res.value is not None, f"declined: {res.answer.reason if res.answer else None}"
        assert abs(res.value - expected) < 1e-6


def test_annual_gift_accumulation_zero_opening_balance(project):
    text = (
        "He asks for two for every birthday of his, and asks for three each Easter. "
        "Toby always gets the gifts he asks for, and asks for these same gifts every year for 4 years. "
        "At the end of the 4 years, his parents give him double the number of dolls he already has. "
        "How many dolls does Toby have now?"
    )
    wp = solve(text, project.registry)
    assert wp.value == 60.0
    assert any(a.id == "zero-opening-balance" for a in wp.answer.assumptions)

    ord_reg = replace(project.registry, assumption_reading="ordinary")
    ordinary = solve(text, ord_reg)
    assert ordinary.value is None
    assert ordinary.answer.clarification is not None
    opt_id = ordinary.answer.clarification.options[0].id
    confirmed = solve(text, ord_reg, interpretation=opt_id)
    assert confirmed.value == 60.0


def test_inverse_speed_pair_decomposed_and_pronoun_ambiguity(project):
    ord_reg = replace(project.registry, assumption_reading="ordinary")

    # Standalone multi-sentence explicit names: unconditional in both modes
    named_fast = (
        "Maren can read four times as fast as Bram. "
        "The book takes Maren 12 days to read. "
        "What is the average number of days the two take to read the book?"
    )
    r_fast = solve(named_fast, ord_reg)
    assert r_fast.value == pytest.approx(30.0)
    assert not r_fast.answer.assumptions

    named_slow = (
        "Maren can read four times as fast as Bram. "
        "The book takes Bram 12 days to read. "
        "What is the average number of days the two take to read the book?"
    )
    r_slow = solve(named_slow, ord_reg)
    assert r_slow.value == pytest.approx(7.5)
    assert not r_slow.answer.assumptions

    # Ambiguous pronoun in coordinated conditional clause:
    # word-problem discloses coordinated-clause-subject-antecedent, ordinary prompts
    pron_q = (
        "If Maren can read four times as fast as Bram, and the book takes her 12 days to read, "
        "what's the average number of days the two take to read the book?"
    )
    wp = solve(pron_q, project.registry)
    assert wp.value == pytest.approx(30.0)
    assert any(a.id == "coordinated-clause-subject-antecedent" for a in wp.answer.assumptions)

    ordinary = solve(pron_q, ord_reg)
    assert ordinary.value is None
    assert ordinary.answer.clarification is not None
    opts = {o.id.partition("/")[0]: o.id for o in ordinary.answer.clarification.options}
    assert "subject-antecedent" in opts and "nearest-antecedent" in opts
    assert solve(pron_q, ord_reg, interpretation=opts["subject-antecedent"]).value == pytest.approx(30.0)
    assert solve(pron_q, ord_reg, interpretation=opts["nearest-antecedent"]).value == pytest.approx(7.5)


PHASE7_RULES = [
    "arithmetic/period-actor-amount-while-multiple",
    "arithmetic/period-actor-amount-while-offset",
    "arithmetic/simultaneous-future-age-multiples",
    "arithmetic/future-age-condition",
    "arithmetic/relative-activity-speed-ratio",
    "arithmetic/object-activity-duration-named",
    "arithmetic/object-activity-duration-pronoun",
    "arithmetic/couple-children-count",
    "arithmetic/birth-years-ago",
    "arithmetic/birth-interval-after-prior",
    "arithmetic/birth-interval-after-prior-fronted",
    "arithmetic/birth-on-ordinal-birthday",
    "arithmetic/annual-two-occasion-gift-schedule",
    "arithmetic/repeated-annual-gift-years",
    "arithmetic/end-of-period-multiplicative-gift",
    "arithmetic/relative-full-container-capacity",
    "arithmetic/full-capacity-minus-free-space",
    "arithmetic/created-duration-work",
    "arithmetic/created-duration-work-named",
    "arithmetic/created-duration-work-counted",
    "arithmetic/directive-scale-work-duration",
    "arithmetic/three-category-affine-system",
]

PHASE7_ASKS = [
    "ask/combined-paired-period-total",
    "ask/simultaneous-future-age",
    "ask/average-pair-reading-duration-contracted",
    "ask/average-pair-reading-duration",
    "ask/ordinal-child-age-in-years",
    "ask/capacity-fit-multiple",
    "ask/work-duration-after-changes",
    "ask/how-many-named-category-entity",
]


def test_phase7_strict_generation(project):
    ravail = {entry.id: entry for entry in list_rule_availability(project)}
    for rid in PHASE7_RULES:
        assert ravail[rid].supported, f"{rid} blocked: {ravail[rid].blockers}"
        cand = generate_candidate(project, rule_id=rid, seed=0, generation_mode="strict")
        assert cand and cand.sentence

    aavail = {entry.id: entry for entry in list_ask_availability(project)}
    for aid in PHASE7_ASKS:
        assert aavail[aid].supported, f"{aid} blocked: {aavail[aid].blockers}"
        scen = generate_ask_scenario(project, ask_id=aid, seed=0, scenario_mode="ask_only")
        assert scen and scen.question
