"""Named counts project an exact roster, including two-person lists.
The separate money grammar also selects exactly the two named holders.
"""

from rulekit.kernel.engine import solve


def test_named_pair_how_many_together(full_registry):
    r = solve(
        "Ravi has 18 buttons. Tomas has 7 buttons. "
        "How many buttons do Ravi and Tomas have together?",
        full_registry,
    )
    assert r.answer.value == 25


def test_named_pair_how_many_singular_does_remains_consume_compatible(full_registry):
    # The generator is stricter and never emits singular `does` for a
    # coordinated subject. Reading remains tolerant because established
    # corpus questions use this non-standard agreement while preserving an
    # otherwise unambiguous quantitative interpretation.
    r = solve(
        "Ravi has 18 buttons. Tomas has 7 buttons. "
        "How many buttons does Ravi and Tomas have in total?",
        full_registry,
    )
    assert r.answer.value == 25


def test_named_pair_how_much_altogether(full_registry):
    r = solve(
        "Ravi has 18 dollars. Tomas has 7 dollars. "
        "How much money do Ravi and Tomas have altogether?",
        full_registry,
    )
    assert r.answer.value == 25


def test_named_pair_ignores_unnamed_third_holder(full_registry):
    # a third holder of the same measure, mentioned elsewhere in the
    # passage, must NEVER be silently folded into a named pair's sum —
    # the enumerate-all-holders fallback is only for the pronoun form
    r = solve(
        "Ravi has 18 buttons. Tomas has 7 buttons. Greta has 200 buttons. "
        "How many buttons do Ravi and Tomas have together?",
        full_registry,
    )
    assert r.answer.value == 25


def test_named_pair_declines_when_one_side_unresolvable(full_registry):
    # only one of the two named entities has a resolvable total — a
    # confident-wrong here would be worse than a decline
    r = solve(
        "Ravi has 18 buttons. "
        "How many buttons do Ravi and Tomas have together?",
        full_registry,
    )
    assert r.answer.kind == "decline"


def test_pronoun_form_still_enumerates_all_holders(full_registry):
    # decline-safety / regression guard: the pre-existing pronoun path
    # (ask/how-many-combined) must be completely unchanged — it still
    # enumerates every holder of the measure, so three holders sum to 225
    r = solve(
        "Ravi has 18 buttons. Tomas has 7 buttons. Greta has 200 buttons. "
        "How many buttons do they have altogether?",
        full_registry,
    )
    assert r.answer.value == 225
