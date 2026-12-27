"""Phase 0 precision gates for the Top-3000 English rollout.

Guards the seven live P0 precision families uncovered by the Top-3000 audit:
1. Participle & bare conditional subordinators ('Assuming/Supposing/Providing
   (that) P, Q' and clause-initial 'Absent <NP>, Q') must never commit the
   consequent unconditionally.
2. Compound-modifier noun/verb disambiguation ('a 200 calorie snack/treat/slice
   and a 150 calorie apple') must never mis-parse the dual-POS head noun as a
   finite verb and commit a partial wrong value (200 instead of 350).
3. Uncounted intransitive container content loss ('The tank leaked/leaks',
   'The water evaporated') must invalidate a stale opening container holding.
4. Exclusion scope preposition ('barring') must decline unqualified totals.
5. Non-actual infinitival governor ('volunteer') must decline unrealized offers.
6. Preventative '<V> <NP> from <V-ing>' governor ('restrict') must decline
   prevented actions.
7. Orphaned reporting verb ('specify'/'specified') must be gated as a
   non-factive attitude predicate while 'verify'/'confirm' remain factive.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def curated_reg():
    return load_project(ROOT / "projects" / "curated").registry


@pytest.mark.parametrize(
    "text",
    [
        # 1. Participle & bare conditionals
        "Assuming Tom has 5 apples, Mary has 8 apples. How many apples does Mary have?",
        "Assuming that Tom is tall, Mary has 8 apples. How many apples does Mary have?",
        "Supposing Tom has 5 apples, Mary has 8 apples. How many apples does Mary have?",
        "Supposing that Tom is tall, Mary has 8 apples. How many apples does Mary have?",
        "Providing that Tom has 5 apples, Mary has 8 apples. How many apples does Mary have?",
        "Providing Tom has 5 apples, Mary has 8 apples. How many apples does Mary have?",
        "Providing that Tom is tall, Mary has 8 apples. How many apples does Mary have?",
        "Absent rain, Tom buys 5 apples. How many apples did Tom buy?",
        "Absent Tom, Mary has 8 apples. How many apples does Mary have?",
        # 2. Compound-modifier noun/verb POS disambiguation (never commit partial 200!)
        "Tom ate a 200 calorie snack and a 150 calorie apple. How many calories did Tom eat?",
        "Tom ate a 200 calorie treat and a 150 calorie apple. How many calories did Tom eat?",
        "Tom ate a 200 calorie slice and a 150 calorie apple. How many calories did Tom eat?",
        # 3. Uncounted container loss (never return stale 10!)
        "The tank held 10 liters of water. The tank leaked. How many liters of water does the tank hold?",
        "The tank holds 10 liters of water. The tank leaks. How many liters of water does the tank hold?",
        "The tank held 10 liters of water. The water evaporated. How many liters of water does the tank hold?",
        # 4. Exclusion scope preposition ('barring')
        "Tom has 10 books, barring 3 novels. How many books does Tom have?",
        "Tom bought 10 books, barring 3 novels. How many books did Tom buy?",
        # 5. Non-actual infinitival governor ('volunteer')
        "Tom volunteers to bring 5 boxes. How many boxes did Tom bring?",
        "Mary volunteers to donate 10 dollars. How many dollars did Mary donate?",
        # 6. Preventative '<V> <NP> from <V-ing>' ('restrict')
        "Mary restricted Tom from buying 5 books. How many books did Tom buy?",
        "Mary restricts Tom from taking 4 apples. How many apples did Tom take?",
        # 7. Reporting attitude verb ('specify'/'specified')
        "Mary specified that Tom has 6 apples. How many apples does Tom have?",
    ],
)
def test_top_3000_p0_precision_declines(curated_reg, text: str) -> None:
    res = solve(text, curated_reg)
    assert not res.answer.committed, (
        f"Expected decline for {text!r}, got {res.answer.kind}={res.answer.value} "
        f"({res.answer.reason})"
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Factive observation verbs ('verify' & 'confirm') stay factive by design
        ("Mary verified that Tom has 6 apples. How many apples does Tom have?", 6.0),
        ("Mary confirmed that Tom has 6 apples. How many apples does Tom have?", 6.0),
        # Unrelated container leaking does not invalidate the asked container
        (
            "The tank held 10 liters of water. The bowl leaked. How many liters of water does the tank hold?",
            10.0,
        ),
        # Negated leak does not invalidate the opening measurement
        (
            "The tank held 10 liters of water. The tank did not leak. How many liters of water does the tank hold?",
            10.0,
        ),
        # Ordinary past verb use of 'provided' remains verbal, not conditional
        ("Tom provided 5 apples. How many apples did Tom provide?", 5.0),
        # Ordinary factive 'considering that' remains solvable
        ("Considering that Tom has 5 apples, Mary has 8 apples. How many apples does Mary have?", 8.0),
    ],
)
def test_top_3000_p0_positive_minimal_pairs(curated_reg, text: str, expected: float) -> None:
    res = solve(text, curated_reg)
    assert res.answer.committed, (
        f"Expected {expected} for {text!r}, got decline ({res.answer.reason})"
    )
    assert abs(float(res.answer.value) - expected) < 1e-6


def test_absent_predicative_and_conditional_disambiguation(curated_reg) -> None:
    # 'Absent rain, Tom buys 5 apples.' resolves 'rain' as a noun (condensed with 'Absent')
    res = solve("Absent rain, Tom buys 5 apples.", curated_reg)
    assert any(
        u.sense() == "noun" and "rain" in u.surface.casefold()
        for u in res.premises[0].units
    )
    # Progressive 'providing' after auxiliary resolves as a verb cleanly
    res_prog = solve("Tom is providing 5 apples.", curated_reg)
    prog_units = {u.surface.casefold(): u.sense() for u in res_prog.premises[0].units}
    assert prog_units["providing"] == "verb"
    assert not [str(d) for d in res_prog.deficiencies()]
    # Predicative 'absent' stays adjective without deficiencies
    res2 = solve("Tom was absent from school.", curated_reg)
    defs2 = [str(d) for d in res2.deficiencies()]
    assert not defs2, f"Unexpected deficiencies on predicative 'absent': {defs2}"
