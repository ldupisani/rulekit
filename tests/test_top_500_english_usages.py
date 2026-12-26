"""End-to-end Top-500 English usages, superlative/whose asks, logic parity, FOLIO firewall, and consumer guard probes."""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import analyze, solve


@pytest.fixture(scope="module")
def curated():
    return load_project(Path("projects/curated"))


@pytest.fixture(scope="module")
def folio():
    return load_project(Path("projects/folio"))


# 5.1 Superlative quantity & dimension asks
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Tom has 5 apples. Mary has 9 apples. Who has the most apples?", "Mary"),
        ("Tom has 5 apples. Mary has 9 apples. Who has the fewest apples?", "Tom"),
        ("Tom has 5 apples. Mary has 9 apples. Sam has 12 apples. Who has the most apples?", "Sam"),
        ("Tom has 10 apples. Tom gave 7 apples to Mary. Who has the most apples?", "Mary"),
        ("Tom is 10 years old. Mary is 14 years old. Who is the oldest?", "Mary"),
        ("Tom is 10 years old. Mary is 14 years old. Who is the youngest?", "Tom"),
        ("Tom is 6 feet tall. Mary is 60 inches tall. Who is the tallest?", "Tom"),
        ("Tom is 6 feet tall. Mary is 60 inches tall. Who is the shortest?", "Mary"),
        ("Tom weighs 150 pounds. Mary weighs 120 pounds. Who is the heaviest?", "Tom"),
        ("Tom weighs 150 pounds. Mary weighs 120 pounds. Who is the lightest?", "Mary"),
    ],
)
def test_superlative_comparisons(curated, text: str, expected: str) -> None:
    res = solve(text, curated.registry)
    assert res.answer.kind == "text", f"Expected {expected!r}, got {res.answer} for {text!r}"
    assert res.answer.value == expected


@pytest.mark.parametrize(
    "text",
    [
        # Quantity ties & insufficient participants
        "Tom has 5 apples. Mary has 5 apples. Who has the most apples?",
        "Tom has 5 apples. Mary has 5 apples. Who has the fewest apples?",
        "Tom has 5 apples. Who has the most apples?",
        "Who has the most apples?",
        # Dimension ties & insufficient participants
        "Tom is 10 years old. Mary is 10 years old. Who is the oldest?",
        "Tom is 10 years old. Who is the oldest?",
        "Who is the tallest?",
    ],
)
def test_superlative_decline_boundaries(curated, text: str) -> None:
    res = solve(text, curated.registry)
    assert res.answer.kind == "decline", f"Expected decline, got {res.answer} for {text!r}"


# 5.2 Possessive WH ('Whose ...?')
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Tom has a red car. Whose car is red?", "Tom"),
        ("Tom has a red car. Mary has a blue car. Whose car is red?", "Tom"),
        ("Tom has 1 red car. Mary has 2 blue cars. Whose car is red?", "Tom"),
        ("Tom's car is red. Mary's car is blue. Whose car is red?", "Tom"),
    ],
)
def test_whose_possessive_wh(curated, text: str, expected: str) -> None:
    res = solve(text, curated.registry)
    assert res.answer.kind == "text", f"Expected {expected!r}, got {res.answer} for {text!r}"
    assert res.answer.value == expected


@pytest.mark.parametrize(
    "text",
    [
        "Tom has a red car. Mary has a red car. Whose car is red?",
        "Tom has a blue car. Whose car is red?",
        "Tom's car is not red. Whose car is red?",
        "Whose car is red?",
    ],
)
def test_whose_possessive_wh_decline_boundaries(curated, text: str) -> None:
    res = solve(text, curated.registry)
    assert res.answer.kind == "decline", f"Expected decline, got {res.answer} for {text!r}"


# 5.3 Logic parity ('Everyone in <place>' & 'always'/'never' -> 'Does X V?')
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Everyone in the room is a teacher. Tom is in the room. Is Tom a teacher?", "yes"),
        ("Everyone in the room is a teacher. Mary is in the garden. Is Mary a teacher?", "undetermined"),
        ("Tom always reads books. Does Tom read books?", "yes"),
        ("Tom never reads books. Does Tom read books?", "no"),
        ("Tom sometimes reads books. Does Tom read books?", "undetermined"),
        ("Tom usually reads books. Does Tom read books?", "undetermined"),
    ],
)
def test_phase5_logic_parity(curated, text: str, expected: str) -> None:
    res = solve(text, curated.registry)
    assert res.answer.kind == "verdict", f"Expected verdict {expected!r}, got {res.answer} for {text!r}"
    assert res.answer.value == expected


# FOLIO firewall isolation
def test_folio_firewall_isolated_from_phase5_logic(folio) -> None:
    for text in (
        "Everyone in the room is a teacher. Tom is in the room. Is Tom a teacher?",
        "Tom always reads books. Does Tom read books?",
    ):
        res = solve(text, folio.registry)
        assert not res.answer.committed, (text, res.answer)


# Direct defensive consumer guard probes (keeps golden master _GAP_CEILING == 0)
def test_phase5_defensive_consumer_guards(curated) -> None:
    from rulekit.kernel.consumers import ConsumerContext, dispatch_consumer
    from rulekit.kernel.evaluate import ArithmeticLog
    from rulekit.kernel.facts import FactStore
    from rulekit.kernel.model import Atom, Provenance

    reg = curated.registry
    empty_q = analyze("", reg)

    # 1. superlative conflicting store guard
    bad_store = FactStore()
    bad_store.admit(Atom(Provenance(source="t", sentence=0), entity="tom", pred="tall", polarity=True))
    bad_store.admit(Atom(Provenance(source="t", sentence=1), entity="tom", pred="tall", polarity=False))
    a1 = dispatch_consumer(
        "superlative",
        ConsumerContext(
            query={"mode": "quantity", "marker": "most", "measure": "apple"},
            store=bad_store, reg=reg, premises=(), question=empty_q,
            log=ArithmeticLog(), match=None, ask=None,
        ),
    )
    assert not a1.committed and "conflicting facts" in a1.reason

    # 2. superlative unknown quantity marker guard
    a2 = dispatch_consumer(
        "superlative",
        ConsumerContext(
            query={"mode": "quantity", "marker": "unknown_sup", "measure": "apple"},
            store=FactStore(), reg=reg, premises=(), question=empty_q,
            log=ArithmeticLog(), match=None, ask=None,
        ),
    )
    assert not a2.committed and "unknown superlative quantity marker" in a2.reason

    # 3. superlative unknown dimension marker guard
    a3 = dispatch_consumer(
        "superlative",
        ConsumerContext(
            query={"mode": "dimension", "marker": "unknown_dim"},
            store=FactStore(), reg=reg, premises=(), question=empty_q,
            log=ArithmeticLog(), match=None, ask=None,
        ),
    )
    assert not a3.committed and "unknown superlative dimension marker" in a3.reason

    # 4. superlative unsupported mode guard
    a4 = dispatch_consumer(
        "superlative",
        ConsumerContext(
            query={"mode": "unknown_mode", "marker": "most"},
            store=FactStore(), reg=reg, premises=(), question=empty_q,
            log=ArithmeticLog(), match=None, ask=None,
        ),
    )
    assert not a4.committed and "unsupported superlative mode" in a4.reason
