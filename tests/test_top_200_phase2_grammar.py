"""Phase 2 grammar and discourse tests: do-support negation, additive 'more',
intra-sentence clause anaphora, and interior-locative place-name filtering."""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def curated():
    return load_project(Path("projects/curated"))


def test_do_support_and_modal_negation_bind_following_verb(curated):
    for text in (
        "Tom does not have any apples.",
        "Tom did not buy 5 books.",
        "Tom will not sell 3 pens.",
        "Tom is a teacher and he does not own dogs.",
    ):
        res = solve(text, curated.registry)
        neg_defs = [d for d in res.deficiencies() if "negates" in d]
        assert not neg_defs, (text, neg_defs)
    # Negated count must still not fold as a positive holding.
    neg_q = solve("Tom did not buy 5 books. How many books did Tom buy?", curated.registry)
    assert not neg_q.answer.committed


def test_additive_more_event_folds_while_comparative_and_state_remain_safe(curated):
    res = solve(
        "Tom had 4 apples. He got 5 more apples. How many apples does Tom have?",
        curated.registry,
    )
    assert res.answer.committed and res.answer.value == 9.0, res.answer

    res2 = solve(
        "Nora had 10 books. She bought 3 more books. How many books does Nora have?",
        curated.registry,
    )
    assert res2.answer.committed and res2.answer.value == 13.0, res2.answer

    # Comparative 'more ... than' still routes to anchored-relation cleanly.
    comp = solve(
        "Mary bought 5 books. Tom bought 3 more books than Mary did. "
        "How many books did Tom buy?",
        curated.registry,
    )
    assert comp.answer.committed and comp.answer.value == 8.0, comp.answer

    # Comparative 'more ... than' with an intervening PP must NOT fold 4 as an
    # absolute event total.
    pp_comp = solve(
        "Sam found 4 more coins on the beach than Clara. How many coins did Sam find?",
        curated.registry,
    )
    assert not pp_comp.answer.committed, pp_comp.answer

    # State verb with elided standard ("Mary has 5 more apples.") must NOT fold
    # 5 as Mary's absolute total.
    elided_state = solve(
        "Tom has 4 apples. Mary has 5 more apples. How many apples does Mary have?",
        curated.registry,
    )
    assert not elided_state.answer.committed or elided_state.answer.value == 9.0


def test_intra_sentence_anaphora_across_clause_coordinators(curated):
    res1 = solve(
        "Tom bought 10 apples, but he lost 3 apples. "
        "How many apples does Tom have left?",
        curated.registry,
    )
    assert res1.answer.committed and res1.answer.value == 7.0, res1.answer

    res2 = solve(
        "Tom had 6 apples. Tom lost 3 apples, so he bought 5 more apples. "
        "How many apples does Tom have?",
        curated.registry,
    )
    assert res2.answer.committed and res2.answer.value == 8.0, res2.answer

    res3 = solve("Tom threw away 3 apples because they were rotten.", curated.registry)
    assert not list(res3.deficiencies()), list(res3.deficiencies())

    # Ambiguity boundary: two animate names in clause 1 must still decline.
    ambig = solve(
        "Tom saw Bob, but he lost 3 apples. How many apples did Tom lose?",
        curated.registry,
    )
    assert not ambig.answer.committed, ambig.answer


def test_unregistered_interior_locative_place_does_not_pollute_person_pool(curated):
    res = solve(
        "Mary works in Rome. On Monday she sold 5 cakes. "
        "How many cakes did Mary sell?",
        curated.registry,
    )
    assert res.answer.committed and res.answer.value == 5.0, res.answer
    assert not list(res.deficiencies()), list(res.deficiencies())

    # Two genuine animate names must still remain ambiguous and decline.
    ambig = solve(
        "Mary visited Sue. On Monday she sold 5 cakes. "
        "How many cakes did Mary sell?",
        curated.registry,
    )
    assert not ambig.answer.committed, ambig.answer
