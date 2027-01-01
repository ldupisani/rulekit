"""Phase 6: periodic multi-species depletion and multi-agent capture/shipment rates."""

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
        # Direct periodic multi-item depletion + pack-declared superordinate ('birds')
        (
            "A small poultry farm has 200 chickens, 100 turkeys and 50 guinea fowls. "
            "Every day the farmer lost 10 chickens, 5 turkeys and 2 guinea fowls. "
            "After a week, how many birds will be left in the farm?",
            231.0,
        ),
        (
            "A small poultry farm has 200 chickens, 100 turkeys and 50 guinea fowls. "
            "Every day the farmer lost 10 chickens, 5 turkeys and 2 guinea fowls. "
            "How many birds will be left in the farm after 7 days?",
            231.0,
        ),
        # Non-bird animals ('goats') are excluded from 'birds'
        (
            "A farm has 100 chickens, 40 ducks, and 30 goats. "
            "Every day the farmer lost 5 chickens and 2 ducks. "
            "After 2 days, how many birds will be left in the farm?",
            126.0,
        ),
        # Multi-agent predation with explicit conjunction (leading vs trailing horizon, with/without 'an average of')
        (
            "In a section of the forest, there are 80 weasels and 40 rabbits. "
            "Two foxes invade this region and hunt the rodents. "
            "Each fox catches an average of 3 weasels and 1 rabbit per week. "
            "How many rabbits and weasels will be left after 4 weeks?",
            88.0,
        ),
        (
            "In a section of the forest, there are 80 weasels and 40 rabbits. "
            "Two foxes invade this region. "
            "Each fox catches 3 weasels and 1 rabbit per week. "
            "After 2 weeks, how many rabbits and weasels will be left?",
            104.0,
        ),
        # Distinct non-wildlife context (warehouse shipments by trucks)
        (
            "A warehouse has 200 magazines and 100 notebooks. "
            "Four trucks enter the warehouse. "
            "Each truck ships 5 magazines and 3 notebooks per day. "
            "How many magazines and notebooks will be left in the warehouse after 5 days?",
            140.0,
        ),
        (
            "A warehouse has 100 crates. Two trucks enter the warehouse. "
            "Each truck ships 5 crates per day. "
            "How many crates will be left in the warehouse after 4 days?",
            60.0,
        ),
        # Declines: depletion exceeding opening stock, missing agent count, unknown month length
        (
            "A warehouse has 20 crates. Two trucks enter the warehouse. "
            "Each truck ships 5 crates per day. "
            "How many crates will be left in the warehouse after 4 days?",
            None,
        ),
        (
            "In a section of the forest, there are 80 weasels and 40 rabbits. "
            "Each fox catches 3 weasels and 1 rabbit per week. "
            "How many rabbits and weasels will be left after 2 weeks?",
            None,
        ),
        (
            "A farm has 100 chickens and 40 ducks. "
            "Every day the farmer lost 5 chickens and 2 ducks. "
            "After 1 month, how many birds will be left in the farm?",
            None,
        ),
    ],
)
def test_periodic_multi_species_depletion(project, text, expected):
    result = solve(text, project.registry)
    if expected is None:
        assert not result.answer.committed, f"unexpected commit {result.value} for {text}"
    else:
        assert result.value == pytest.approx(expected), result.answer.reason


@pytest.mark.parametrize(
    "rule_id",
    [
        "arithmetic/periodic-multi-item-loss-3",
        "arithmetic/periodic-multi-item-loss-2",
        "arithmetic/periodic-single-item-loss",
        "arithmetic/agent-cohort-arrival",
        "arithmetic/per-agent-periodic-capture-2",
        "arithmetic/per-agent-periodic-capture-1",
    ],
)
def test_phase6_rules_generate_cleanly(project, rule_id):
    for seed in (1, 7):
        cand = generate_candidate(project, rule_id=rule_id, seed=seed, generation_mode="strict")
        assert cand.clean_reading, f"{rule_id} seed={seed}: {cand.sentence!r} defs={cand.deficiencies}"
