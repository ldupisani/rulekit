"""Phase 7: container-capacity fill requirements and distributive/relative recipient transfers."""

from dataclasses import replace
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
        # 7A: Container capacity + additional identical containers (multiple contexts)
        (
            "Owen bought 2 glass bottles that can hold 12 origami stars each. "
            "He then bought another 4 identical glass bottles. "
            "How many stars must Owen make to fill all the glass bottles he bought?",
            72.0,
        ),
        (
            "Nora bought 3 trays that hold 8 cupcakes each. "
            "Nora then bought 2 more identical trays. "
            "How many cupcakes does Nora need to bake to fill all the trays?",
            40.0,
        ),
        (
            "Clara bought 4 crates that can hold 10 books each. "
            "She also bought another 2 identical crates. "
            "How many books must Clara pack to fill all the crates she bought?",
            60.0,
        ),
        # Decline when additional containers are not stated to be identical
        (
            "Owen bought 2 glass bottles that can hold 12 origami stars each. "
            "He then bought another 3 glass bottles. "
            "How many stars must Owen make to fill all the glass bottles he bought?",
            None,
        ),
        # 7B: Distributive group transfers + relative recipient chains
        (
            "Owen had 80 dolphin stickers. He gave 5 stickers each to 3 friends. "
            "He also gave his friend Nora 3 more than he gave his three friends total. "
            "Owen gave Clara 8 less than Nora. "
            "How many stickers does Owen have left?",
            37.0,
        ),
        (
            "Owen had 80 dolphin stickers. He gave 5 stickers each to 3 friends. "
            "He also gave his friend Nora 3 more than he gave his three friends total. "
            "And he gave Clara 8 less than Nora. "
            "How many stickers does Owen have left?",
            37.0,
        ),
        (
            "Nora had 50 marbles. She gave 4 marbles each to 2 classmates. "
            "Nora gave Owen 2 fewer marbles than she gave her 2 classmates total. "
            "Nora gave Clara 4 more marbles than Owen. "
            "How many marbles does Nora have left?",
            26.0,
        ),
        # Declines: transfers exceed opening stock; negative recipient share
        (
            "Owen had 20 dolphin stickers. He gave 5 stickers each to 3 friends. "
            "He also gave his friend Nora 3 more than he gave his three friends total. "
            "How many stickers does Owen have left?",
            None,
        ),
        (
            "Owen had 80 dolphin stickers. He gave 2 stickers each to 3 friends. "
            "He also gave his friend Nora 2 more than he gave his three friends total. "
            "Owen gave Clara 10 less than Nora. "
            "How many stickers does Owen have left?",
            None,
        ),
    ],
)
def test_distributive_transfers_and_container_fills(project, text, expected):
    result = solve(text, project.registry)
    if expected is None:
        assert not result.answer.committed, f"unexpected commit {result.value} for {text}"
    else:
        assert result.value == pytest.approx(expected), result.answer.reason


def test_same_giver_continuation_disclosure_and_ordinary_clarification(project):
    text = (
        "Owen had 80 dolphin stickers. He gave 5 stickers each to 3 friends. "
        "He also gave his friend Nora 3 more than he gave his three friends total. "
        "And he gave Clara 8 less than Nora. "
        "How many stickers does Owen have left?"
    )
    wp = solve(text, project.registry)
    assert wp.value == pytest.approx(37.0)
    assert [a.id for a in wp.answer.assumptions] == ["same-giver-continuation"]

    ordinary = replace(project.registry, assumption_reading="ordinary")
    ord_res = solve(text, ordinary)
    assert not ord_res.answer.committed
    assert ord_res.answer.clarification is not None


@pytest.mark.parametrize(
    "rule_id",
    [
        "arithmetic/container-capacity-purchase-modal",
        "arithmetic/container-capacity-purchase-finite",
        "arithmetic/additional-containers-purchase",
        "arithmetic/additional-more-containers-purchase",
        "arithmetic/relative-to-group-total-transfer",
        "arithmetic/relative-to-named-recipient-transfer",
    ],
)
def test_phase7_rules_generate_cleanly(project, rule_id):
    for seed in (1, 7):
        cand = generate_candidate(project, rule_id=rule_id, seed=seed, generation_mode="strict")
        assert cand.clean_reading, f"{rule_id} seed={seed}: {cand.sentence!r} defs={cand.deficiencies}"
