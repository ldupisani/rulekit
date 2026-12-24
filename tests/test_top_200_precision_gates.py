"""Precision gates for high-frequency English constructions (Phase 0).

Verifies:
1. Source-ablative inbound transfers ("took/borrowed/stole N X from Y") debit
   the source and credit the recipient (never one-sidedly leaving the source
   undebited).
2. Unrealized semi-modals ("has to"), prospective future ("is going to"),
   and deontic/epistemic modals ("must", "should", "may", "might") do not
   fold as completed factual Quantities, while stated capacity ("can hold")
   remains intact.
3. Non-exact premodifiers ("over", "under", "about", "around") do not fold
   into exact Quantities, while literal spatial-path obstacles remain distinct.
4. Reported speech and belief complements ("said that", "thinks that") do not
   emit unattributed global Quantities.
5. `arithmetic/fraction-of-pronoun` satisfies `refers` on its pool pronoun so
   committed readings carry zero unmet deficiencies.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_candidate
from rulekit.kernel.engine import solve
from rulekit.kernel.model import Quantity


@pytest.fixture(scope="module")
def curated():
    return load_project(Path("projects/curated"))


@pytest.mark.parametrize(
    "text,expected",
    [
        (
            "Tom had 9 apples. Mary took 3 apples from Tom. "
            "How many apples does Tom have left?",
            6.0,
        ),
        (
            "Tom had 9 apples. Mary took 3 apples from Tom. "
            "How many apples does Mary have?",
            3.0,
        ),
        (
            "Nora had 14 books. Liam borrowed 5 books from Nora. "
            "How many books does Nora have left?",
            9.0,
        ),
        (
            "The shopkeeper had 20 coins. Sam stole 4 coins from the shopkeeper. "
            "How many coins does the shopkeeper have left?",
            16.0,
        ),
    ],
)
def test_transfer_from_source_signs_both_participants(curated, text, expected):
    res = solve(text, curated.registry)
    assert res.answer.committed, res.answer
    assert res.answer.value == expected


def test_unmodeled_take_from_source_declines_rather_than_leaving_source_undebited(curated):
    # Even inside an unmodeled coordinated clause where the independent transfer
    # rule cannot match, learn() must withhold a one-sided recipient Quantity.
    res = solve(
        "Tom had 9 apples. Mary smiled and took 3 apples from Tom. "
        "How many apples does Tom have left?",
        curated.registry,
    )
    assert not res.answer.committed or res.answer.value == 6.0


@pytest.mark.parametrize(
    "text",
    [
        "Tom has to read 6 chapters. How many chapters did Tom read?",
        "Tom has to read 6 chapters. How many chapters does Tom have?",
        "Tom is going to buy 5 apples. How many apples did Tom buy?",
        "Tom is going to buy 5 apples. How many apples does Tom have?",
        "Tom is trying to sell 4 books. How many books did Tom sell?",
        "Tom tried to sell 4 books. How many books did Tom sell?",
        "Tom planned to buy 5 books. How many books did Tom buy?",
        "Every student must read 4 books. How many books did a student read?",
        "Tom should read 4 books. How many books did Tom read?",
    ],
)
def test_unrealized_obligation_prospective_and_modals_do_not_commit(curated, text):
    res = solve(text, curated.registry)
    assert not res.answer.committed, (text, res.answer, res.store.facts)
    assert not res.store.by_kind(Quantity), (text, res.store.facts)


def test_stated_capacity_modal_and_plain_possession_still_work(curated):
    res = solve("Tom has 6 chapters. How many chapters does Tom have?", curated.registry)
    assert res.answer.committed and res.answer.value == 6.0

    cap = solve("Each box can hold 6 apples. Tom has 4 boxes.", curated.registry)
    assert any(type(f).__name__ == "GroupTotal" for f in cap.store.facts)


@pytest.mark.parametrize(
    "text",
    [
        "Tom ran over 5 miles. How many miles did Tom run?",
        "Tom has about 10 apples. How many apples does Tom have?",
        "Tom spent under 20 dollars. How many dollars did Tom spend?",
        "Tom has around 12 coins. How many coins does Tom have?",
    ],
)
def test_nonexact_quantity_modifiers_decline_exact_commit(curated, text):
    res = solve(text, curated.registry)
    assert not res.answer.committed, (text, res.answer, res.store.facts)
    assert not res.store.by_kind(Quantity), (text, res.store.facts)


@pytest.mark.parametrize(
    "text",
    [
        "Mary said that Tom has 6 apples. How many apples does Tom have?",
        "Mary thinks that Tom bought 5 books. How many books did Tom buy?",
    ],
)
def test_attitude_complement_does_not_fold_unattributed_quantity(curated, text):
    res = solve(text, curated.registry)
    assert not res.answer.committed, (text, res.answer, res.store.facts)
    assert not res.store.by_kind(Quantity), (text, res.store.facts)


def test_fraction_of_pronoun_has_no_unmet_refers_deficiency(curated):
    res = solve(
        "Tom has 12 apples. He ate one-fourth of them. How many apples did Tom eat?",
        curated.registry,
    )
    assert res.answer.committed and res.answer.value == 3.0
    assert not list(res.deficiencies()), list(res.deficiencies())


def test_clean_generation_for_transfer_from_source(curated):
    gen = generate_candidate(curated, rule_id="arithmetic/transfer-from-source", seed=7)
    assert gen.target_status == "matched", gen
