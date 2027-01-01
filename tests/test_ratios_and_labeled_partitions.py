"""Phase 3 (GSM8K 201–300): Fleet capacity complements, bare percent & fraction
class partitions, colon ratios in groups, shared subgroup payouts, and
labeled-group ('class A/B/C') cohort partitions.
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
        # Fleet capacity minus binary complement class
        (
            "Four buses are used to transport passengers. "
            "Each bus carries 30 passengers, 50 of which are boys. "
            "How many are girls?",
            70.0,
        ),
        (
            "Three vans are used to carry visitors. "
            "Each van seats 16 visitors, 18 of which are women. "
            "How many are men?",
            30.0,
        ),
        # Non-complement class or subset exceeding total must decline
        (
            "Four buses are used to transport passengers. "
            "Each bus carries 30 passengers, 50 of which are boys. "
            "How many are adults?",
            None,
        ),
        (
            "Four buses are used to transport passengers. "
            "Each bus carries 10 passengers, 50 of which are boys. "
            "How many are girls?",
            None,
        ),
        # Clean percentage + rest class difference (duplicated-word typo declines)
        (
            "A library has 150 visitors. 40% are men. The rest are women. "
            "How many more women are there than men?",
            30.0,
        ),
        (
            "A library has 150 visitors. 40% are men. The rest are women. "
            "How many women more women are there than men?",
            None,
        ),
        # Fractional sales breakdown + conditional total (both able-to-sell and direct sold)
        (
            "Maren owns a shop. Half of their sales are laptops, one-third are netbooks, "
            "and the rest are desktops. "
            "If Maren's shop was able to sell a total of 60 computers, how many of them are desktops?",
            10.0,
        ),
        (
            "Maren owns a shop. Half of their sales are laptops, one-third are netbooks, "
            "and the rest are desktops. "
            "If Maren's shop sold a total of 60 computers, how many of them are laptops?",
            30.0,
        ),
        # Fractions summing > 1 must decline
        (
            "Maren owns a shop. Half of their sales are laptops, two-thirds are netbooks, "
            "and the rest are desktops. "
            "If Maren's shop sold a total of 60 computers, how many of them are desktops?",
            None,
        ),
        # Colon ratio in group + total population + equal share payout
        (
            "The ratio of boys to girls in a group is 3:5. "
            "The total number of children in the group is 80. "
            "If the boys are given $1200 to share, how much money does each boy receive?",
            40.0,
        ),
        # Reordered premises: total stated before ratio
        (
            "The total number of children in the group is 120. "
            "The ratio of boys to girls in a group is 2:3. "
            "If the girls are given $1440 to share, how much money does each girl receive?",
            20.0,
        ),
        # Non-divisible ratio must decline
        (
            "The ratio of boys to girls in a group is 3:5. "
            "The total number of children in the group is 82. "
            "If the boys are given $1200 to share, how much money does each boy receive?",
            None,
        ),
        # Labeled-group ('group A/B/C') cohort partition with fewer and more offsets
        (
            "Bram attends a small academy, which teaches 100 students in three groups. "
            "30% of the students are in group A, and group B has 10 students fewer than group A. "
            "The rest are in group C. "
            "How many students are in this group?",
            50.0,
        ),
        (
            "A college teaches 120 visitors in three groups. "
            "25% of the visitors are in group A, and group B has 15 visitors more than group A. "
            "The rest are in group C. "
            "How many visitors are in this group?",
            45.0,
        ),
        # Ambiguous demonstrative antecedent (two groups in last sentence) declines
        (
            "A college teaches 100 students in three groups. "
            "The rest are in group C. "
            "30% of the students are in group A, and group B has 10 students fewer than group A. "
            "How many students are in this group?",
            None,
        ),
    ],
)
def test_phase3_ratios_and_labeled_partitions(project, text, expected):
    res = solve(text, project.registry)
    if expected is None:
        assert not res.answer.committed, f"unexpected commit {res.value} for: {text}"
    else:
        assert res.value == pytest.approx(expected), f"got {res.value} ({res.answer.reason}) for: {text}"


PHASE3_RULES = [
    "arithmetic/fleet-used-to-transport",
    "arithmetic/of-which-subset-are-class",
    "arithmetic/fraction-of-possessed-sales-are-class",
    "arithmetic/bare-fraction-are-class",
    "arithmetic/able-to-sell-total-items",
    "arithmetic/store-sold-total-items",
    "arithmetic/colon-ratio-of-subgroups-in-group",
    "arithmetic/total-number-of-group-is",
    "arithmetic/subgroup-given-amount-to-share",
    "arithmetic/institution-teaches-cohort-in-groups",
    "arithmetic/percent-of-cohort-in-labeled-group",
    "arithmetic/labeled-group-comparative-offset",
    "arithmetic/rest-in-labeled-group",
]

PHASE3_ASKS = [
    "ask/complement-class-count",
    "ask/partition-class-difference",
    "ask/how-many-of-them-are-class",
    "ask/each-subgroup-member-receives-money",
    "ask/how-many-in-demonstrative-group",
]


def test_phase3_all_rules_and_asks_generate(project):
    rule_av = {item.id: item for item in list_rule_availability(project)}
    for rid in PHASE3_RULES:
        assert rule_av[rid].supported, f"{rid} not generative: {rule_av[rid].reason}"
        cand = generate_candidate(project, rule_id=rid, seed=0, generation_mode="strict")
        assert cand.target_rule == rid

    ask_av = {item.id: item for item in list_ask_availability(project)}
    for aid in PHASE3_ASKS:
        assert ask_av[aid].supported, f"{aid} not generative: {ask_av[aid].reason}"
        scen = generate_ask_scenario(project, ask_id=aid, seed=0, scenario_mode="ask_only")
        assert scen.target_ask == aid
