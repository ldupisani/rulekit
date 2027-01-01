"""Phase 4 (GSM8K 201–300): Event guest supplies, tiered cycle consumption,
partitioned container capacities, sets with shortfalls, qualified pack
differences, superclass container fleets, and ordinal priced containers.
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
        # Event attendance + fractional plus-ones × courses per guest
        (
            "Bram invites 20 visitors. Half of the visitors bring a plus one. "
            "He plans to prepare a 3-course meal for the visitors. "
            "If he uses a new plate for every course, how many plates does he need in total for his visitors?",
            90.0,
        ),
        (
            "Maren is hosting a huge Equinox banquet. She invites 24 visitors. One-third of the visitors bring 2 friends. "
            "She plans to prepare a 4-course meal for the visitors. "
            "If she uses a new bowl for every course, how many bowls does she need in total for her visitors?",
            160.0,
        ),
        # Tiered cycle consumption + conditional extra cycle (3 tiers and 2 tiers)
        (
            "A washing machine uses 16 liters of water for a heavy wash, "
            "8 liters of water for a regular wash, and 4 liters of water for a light wash per load of laundry. "
            "If bleach is used, there is an extra light wash cycle added. "
            "There are two heavy washes, two regular washes, and one light wash. "
            "Three of the batches need to be bleached. "
            "How many liters of water will be needed?",
            64.0,
        ),
        (
            "A machine uses 12 liters of water for a heavy wash and 6 liters of water for a regular wash. "
            "There are three heavy washes and two regular washes. "
            "How many liters of water will be needed?",
            48.0,
        ),
        # Mismatched conditional additive vs trigger declines
        (
            "A washing machine uses 16 liters of water for a heavy wash, "
            "8 liters of water for a regular wash, and 4 liters of water for a light wash. "
            "If soap is used, there is an extra light wash cycle added. "
            "There are two heavy washes, two regular washes, and one light wash. "
            "Three of the batches need to be bleached. "
            "How many liters of water will be needed?",
            None,
        ),
        # Partitioned container capacities (fraction + count + rest)
        (
            "There are 20 tables in a room. Half the tables have 2 chairs each, "
            "4 have 3 chairs each and the rest have 4 chairs each. "
            "How many chairs in total are in the room?",
            56.0,
        ),
        # Tiers exceeding total containers must decline
        (
            "There are 10 tables in a room. Half the tables have 2 chairs each, "
            "8 have 3 chairs each and the rest have 4 chairs each. "
            "How many chairs in total are in the room?",
            None,
        ),
        # Counted sets × reps − shortfall (and surplus)
        (
            "Bram decides to do 4 sets of 12 push-ups each. "
            "He does 3 fewer push-ups. "
            "How many push-ups did Bram do in total?",
            45.0,
        ),
        (
            "Maren plans to do 3 rounds of 10 laps each. "
            "She does 2 more laps. "
            "How many laps did Maren do in total?",
            32.0,
        ),
        # Shortfall exceeding single set size declines
        (
            "Bram decides to do 4 sets of 10 push-ups each. "
            "He does 15 fewer push-ups. "
            "How many push-ups did Bram do in total?",
            None,
        ),
        # Qualified pack-count difference × uniform pack size
        (
            "Maren bought 8 packs of red bouncy balls and 5 packs of blue bouncy balls. "
            "Each pack contained 12 bouncy balls. "
            "How many more red bouncy balls than blue bouncy balls did Maren buy?",
            36.0,
        ),
        # Reversed variant comparison (smaller minus larger) declines safely
        (
            "Maren bought 5 packs of red bouncy balls and 8 packs of blue bouncy balls. "
            "Each pack contained 12 bouncy balls. "
            "How many more red bouncy balls than blue bouncy balls did Maren buy?",
            None,
        ),
        # Differently qualified variants without pack size must never fall back to unqualified totals
        (
            "Maren bought 8 balls. How many more red balls than blue balls did Maren buy?",
            None,
        ),
        # Heterogeneous container fleets summed under shared superclass
        (
            "There are 10 baskets that each contain 40 apples. "
            "There are 8 bins that each hold 25 pears. "
            "How many pieces of fruit are in the baskets and the bins in total?",
            600.0,
        ),
        # Non-subtype item in one container declines cleanly
        (
            "There are 10 baskets that each contain 40 apples. "
            "There are 8 bins that each hold 25 books. "
            "How many pieces of fruit are in the baskets and the bins in total?",
            None,
        ),
        # Ordinal priced boxes × uniform purchase from each
        (
            "The shop has two boxes of pens. "
            "The first box contains pens that cost $1.50 each. "
            "The second box contains pens that cost $2.50 each. "
            "Bram buys 4 pens from each box. "
            "What was the total cost, in dollars, of the pens he bought?",
            16.0,
        ),
        # Missing price for one of three declared boxes declines
        (
            "The shop has three boxes of pens. "
            "The first box contains pens that cost $1.50 each. "
            "The second box contains pens that cost $2.50 each. "
            "Bram buys 4 pens from each box. "
            "What was the total cost, in dollars, of the pens he bought?",
            None,
        ),
    ],
)
def test_phase4_tiered_capacities_and_fleets(project, text, expected):
    res = solve(text, project.registry)
    if expected is None:
        assert not res.answer.committed, f"unexpected commit {res.value} for: {text}"
    else:
        assert res.value == pytest.approx(expected), f"got {res.value} ({res.answer.reason}) for: {text}"


PHASE4_RULES = [
    "arithmetic/fraction-of-guests-bring-counted-companion",
    "arithmetic/fraction-of-guests-bring-plus-one",
    "arithmetic/plan-to-serve-multi-course-meal",
    "arithmetic/use-item-for-every-course",
    "arithmetic/appliance-uses-substance-for-tier",
    "arithmetic/additional-substance-for-tier",
    "arithmetic/conditional-extra-cycle-added",
    "arithmetic/tiered-cycle-demand-three",
    "arithmetic/tiered-cycle-demand-two",
    "arithmetic/loads-need-treatment",
    "arithmetic/fraction-containers-have-each",
    "arithmetic/count-containers-have-each",
    "arithmetic/rest-containers-have-each",
    "arithmetic/planned-sets-of-reps",
    "arithmetic/set-rep-adjustment",
    "arithmetic/bought-two-qualified-pack-lots",
    "arithmetic/existential-containers-that-each-contain",
    "arithmetic/ordinal-container-items-cost-each",
    "arithmetic/buy-count-from-each-container",
]

PHASE4_ASKS = [
    "ask/how-many-supply-needed-for-guests",
    "ask/how-many-units-substance-needed",
    "ask/how-many-did-entity-do-in-total",
    "ask/how-many-pieces-of-superclass-in-containers",
    "ask/total-cost-in-unit-of-bought-items",
    "ask/how-many-in-total-at-place",
]


def test_phase4_all_rules_and_asks_generate(project):
    rule_av = {item.id: item for item in list_rule_availability(project)}
    for rid in PHASE4_RULES:
        assert rule_av[rid].supported, f"{rid} not generative: {rule_av[rid].blockers}"
        cand = generate_candidate(project, rule_id=rid, seed=0, generation_mode="strict")
        assert cand.target_rule == rid

    ask_av = {item.id: item for item in list_ask_availability(project)}
    for aid in PHASE4_ASKS:
        assert ask_av[aid].supported, f"{aid} not generative: {ask_av[aid].blockers}"
        scen = generate_ask_scenario(project, ask_id=aid, seed=0, scenario_mode="ask_only")
        assert scen.target_ask == aid
