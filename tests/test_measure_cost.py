"""Geometric-measure costing (difg): cost = a measure of a W-by-H rectangle
x a unit rate, optionally taxed.

SYNTHETIC ONLY (constitution rule 3): invented dimensions and rates, not difg
CASES.

The operation word is a CATEGORY gate and each ask names a structural OPCODE,
so no operation word reaches answer.py -- the `arithmetic` template's
add/subtract-per-ask discipline, one domain over.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def reg():
    # These exercises use the conventional rectangle and common-axis model.
    return replace(load_project(Path("projects/difg")).registry, assumption_reading="word-problem")


def test_ordinary_reader_requires_geometry_confirmation():
    ordinary = load_project(Path("projects/difg")).registry
    text = "How much to fence a 10 by 20 yard at $3 per meter?"
    pending = solve(text, ordinary).answer
    assert not pending.committed
    choice, = pending.clarification.options
    result = solve(text, ordinary, interpretation=choice.id)
    assert result.value == 180
    assert all(a.origin == "confirmed" for a in result.answer.assumptions)


def test_perimeter_costing(reg):
    # 2*(10+20) = 60 m of fence at $3 = 180
    assert solve(
        "How much to fence a 10 by 20 yard at $3 per meter?", reg
    ).answer.value == pytest.approx(180.0)


def test_perimeter_costing_with_tax(reg):
    assert solve(
        "How much to fence a 10 by 20 yard at $3 per meter plus 10% tax?", reg
    ).answer.value == pytest.approx(198.0)


# Ask-local category selections now resolve the old amount/unit ambiguity.


def test_the_long_frame_uses_its_auxiliary_to_select_the_cost_predicate(reg):
    got = solve("How much does it cost to fence a 10 by 20 yard at $3 per meter?", reg)
    assert got.answer.kind == "number"
    assert got.answer.value == pytest.approx(180.0)
    assert got.veto is None


def test_area_quote_uses_its_declared_measure_and_formula(reg):
    got = solve("How much to tile a 10 by 20 meter floor at $8 per square meter?", reg)
    assert got.answer.value == pytest.approx(1600)
    assert got.veto is None


def test_the_first_measure_may_carry_its_own_unit(reg):
    # "10 meter by 20 yard" -- the first measure merges into a counted unit
    # rather than staying a bare value. Reachable in the SHORT frame, which
    # adds no second ambiguous unit.
    assert solve(
        "How much to fence a 10 meter by 20 yard at $3 per meter?", reg
    ).answer.value == pytest.approx(180.0)


# --- THE CROSS-CHECK: two independent signals must agree -------------------


def test_a_length_rate_on_an_area_job_declines(reg):
    # 'tile' is an AREA measure, so its ask requires "per SQUARE <unit>".
    # Quoted at a linear rate the question matches NEITHER shape and must
    # decline, rather than confidently multiplying an area by a length rate.
    assert solve(
        "How much to tile a 10 by 20 meter floor at $3 per meter?", reg
    ).answer.kind == "decline"


def test_a_perimeter_ask_cannot_claim_a_square_rate(reg):
    # a match sequence FLOATS and 'square' is itself noun-sensed, so a bare
    # `type: noun` rate-unit slot would let the PERIMETER shape match "per
    # square meter" with runit='square'. Gating on `measure_unit` is what
    # stops it -- 'square' is not one.
    assert solve(
        "How much to fence a 10 by 20 yard at $3 per square meter?", reg
    ).answer.kind == "decline"


def test_a_non_positive_measure_declines(reg):
    # not a rectangle; decline rather than return a zero cost
    assert solve(
        "How much to fence a 0 by 20 yard at $3 per meter?", reg
    ).answer.kind == "decline"


def test_the_operation_words_are_pack_data(reg):
    # constitution rule 1. 'paint' is deliberately NOT a member: it is a VERB
    # in the lexicon, and adding a noun sense to reach a noun-rooted category
    # is the `average`/`second` trap. If this ever moves into Python, this is
    # the test that should start failing.
    assert reg.word_in_category("tile", "area_measure")
    assert reg.word_in_category("carpet", "area_measure")
    assert reg.word_in_category("fence", "perimeter_measure")
    assert not reg.word_in_category("paint", "area_measure")


def test_type_number_already_accepts_a_unit_carrying_value(reg):
    # THE fact that made three asks in this repo dead weight, pinned so it is
    # not rediscovered the hard way. `_slot_ok` for `type: number` tests the
    # VALUE KIND and never the sense, so it matches a bare '4' AND a
    # count-merged '4 meter'. A `type: counted` twin of a `type: number` slot
    # is therefore strictly NARROWER and can never uniquely match -- writing
    # one is pure duplication, not coverage.
    from rulekit.data.schemas import MatchToken
    from rulekit.kernel.condense import condense
    from rulekit.kernel.numbers import annotate_numbers
    from rulekit.kernel.obligations import disambiguate
    from rulekit.kernel.patterns import _slot_ok
    from rulekit.kernel.senses import annotate_senses
    from rulekit.kernel.tokenize import tokenize

    r = tokenize("4 meter by 6")
    annotate_numbers(r, reg)
    annotate_senses(r, reg)
    disambiguate(r, reg)
    condense(r, reg)
    valued = [u for u in r.units if u.features.get("value_kind") == "count"]
    assert len(valued) == 2
    number = MatchToken(slot="x", type="number")
    counted = MatchToken(slot="x", type="counted")
    # both forms satisfy `number`; only the unit-carrying one satisfies `counted`
    assert [_slot_ok(u, number, reg) for u in valued] == [True, True]
    assert [_slot_ok(u, counted, reg) for u in valued] == [True, False]


def test_both_measure_forms_reach_the_single_area_ask(reg):
    # the behavioural half of the same fact: one ask, both spellings
    bare = solve("How much to fence a 10 by 20 yard at $3 per meter?", reg)
    unit = solve("How much to fence a 10 meter by 20 yard at $3 per meter?", reg)
    assert bare.answer.value == unit.answer.value == pytest.approx(180.0)
