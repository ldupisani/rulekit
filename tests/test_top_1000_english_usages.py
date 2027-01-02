"""End-to-end Top-1000 English usages: Phase 5 commercial/valuation asks, speed
superlatives, logic parity (everybody), FOLIO firewall isolation, clean rule
generation, and direct defensive consumer guard probes."""

from __future__ import annotations

from pathlib import Path
import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_candidate
from rulekit.kernel.engine import solve

CURATED = Path("projects/curated")


@pytest.fixture(scope="module")
def curated():
    return load_project(CURATED)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # 5.1 Commercial, valuation & imperative-total asks
        (
            "A jacket costs 50 dollars. Tom got a 20 percent discount. How much did Tom pay for the jacket?",
            40.0,
        ),
        (
            "A coat costs 50 dollars. The tax is 10 percent. How much does the coat cost in total?",
            55.0,
        ),
        (
            "Tom bought a bike for 70 dollars and sold it for 100 dollars. What was Tom's profit?",
            30.0,
        ),
        (
            "Tom has 6 coins. Each coin is worth 5 dollars. How much are Tom's coins worth?",
            30.0,
        ),
        (
            "Tom has 5 apples. Mary has 6 apples. Calculate the total number of apples.",
            11.0,
        ),
        # 5.2 Speed superlatives (same units and cross-unit conversion)
        (
            "Tom ran at 5 miles per hour. Mary ran at 8 miles per hour. Who is the fastest?",
            "Mary",
        ),
        (
            "Tom ran at 5 miles per hour. Mary ran at 8 miles per hour. Who is the slowest?",
            "Tom",
        ),
        (
            "Tom ran at 6 kilometers per hour. Mary ran at 5 miles per hour. Who is the fastest?",
            "Mary",
        ),
        # 5.3 Logic parity (`everybody`)
        (
            "Everybody in the room is a teacher. Tom is in the room. Is Tom a teacher?",
            "yes",
        ),
    ],
)
def test_phase5_commercial_speed_and_logic(curated, text: str, expected) -> None:
    res = solve(text, curated.registry)
    assert res.answer.committed, f"declined ({res.answer.reason}) for: {text}"
    if isinstance(expected, float):
        assert res.answer.value == pytest.approx(expected), f"got {res.answer.value} for: {text}"
    else:
        assert res.answer.value == expected, f"got {res.answer.value} for: {text}"


@pytest.mark.parametrize(
    "text",
    [
        # Ties & incomplete speed comparisons must decline
        "Tom ran at 5 miles per hour. Mary ran at 5 miles per hour. Who is the fastest?",
        "Tom ran at 5 miles per hour. Who is the fastest?",
        # Missing sell price or wrong entity must decline profit ask
        "Tom bought a bike for 70 dollars. What was Tom's profit?",
        "Tom bought a bike for 70 dollars and sold it for 100 dollars. What was Mary's profit?",
        # Possessed valuation must decline when queried owner holds none
        "Tom has 6 coins. Each coin is worth 5 dollars. How much are Mary's coins worth?",
        # Taxed total must decline when no tax rate is stated
        "A coat costs 50 dollars. How much does the coat cost in total?",
    ],
)
def test_phase5_decline_boundaries(curated, text: str) -> None:
    res = solve(text, curated.registry)
    assert not res.answer.committed, f"expected decline, got {res.answer} for: {text}"


def test_phase5_folio_project_stays_isolated() -> None:
    folio = load_project(Path("projects/folio"))
    res = solve(
        "Everybody in the room is a teacher. Tom is in the room. Is Tom a teacher?",
        folio.registry,
    )
    assert res.answer.kind in ("verdict", "decline")


@pytest.mark.parametrize(
    "rule_id",
    [
        "arithmetic/stated-tax-rate",
        "arithmetic/buy-and-sell-same-item",
        "arithmetic/each-item-is-worth",
    ],
)
def test_phase5_new_rules_generate_cleanly(curated, rule_id: str) -> None:
    cand = generate_candidate(curated, rule_id=rule_id, seed=23)
    assert cand.sentence
    assert cand.target_rule == rule_id


def test_phase5_defensive_consumer_guards(curated) -> None:
    """Directly probe defensive Phase 5 guards across single-entity, item-cost, and superlative."""
    from rulekit.kernel.consumers import ConsumerContext, dispatch_consumer
    from rulekit.kernel.evaluate import ArithmeticLog
    from rulekit.kernel.facts import FactStore
    from rulekit.kernel.model import BatchEvidence, Price, Provenance, Rate

    reg = curated.registry
    dummy_res = solve("Tom has 5 apples. How many apples does Tom have?", reg)
    q_reading = dummy_res.question
    ask_rule, _, _ = dummy_res.matched_ask(reg)

    def _run(consumer_name: str, facts, query):
        ctx = ConsumerContext(
            store=FactStore(facts=facts),
            reg=reg,
            query=query,
            question=q_reading,
            premises=dummy_res.premises,
            log=ArithmeticLog(),
            match=None,
            ask=ask_rule,
        )
        return dispatch_consumer(consumer_name, ctx)

    # 1. single-entity profit guard
    r1 = _run("single-entity", [], {"entity": "tom", "measure": "profit", "profit_ask": "true"})
    assert not r1.committed and "profit ask requires one buy-sell transaction" in r1.reason

    # 2. item-cost possessed valuation guard (missing owner holding)
    r2 = _run(
        "item-cost",
        [Price(Provenance("test", 0), item="coin", value=5.0, measure="dollar")],
        {"item": "coin", "entity": "mary"},
    )
    assert not r2.committed and "possessed item valuation needs one holding" in r2.reason

    # 3. item-cost taxed total guard (missing/invalid tax rate)
    r3 = _run(
        "item-cost",
        [
            Price(Provenance("test", 0), item="coat", value=50.0, measure="dollar"),
            BatchEvidence(Provenance("test", 1), kind="stated-tax-rate", entity="", measure="", value=-0.1, position=1),
        ],
        {"item": "coat", "include_tax": "true"},
    )
    assert not r3.committed and "taxed item total requires one valid percentage" in r3.reason

    # 4. superlative speed guard (< 2 speed rates)
    r4 = _run(
        "superlative",
        [Rate(Provenance("test", 0), entity="tom", measure="mile", per="hour", value=5.0, verb="run")],
        {"mode": "dimension", "marker": "fastest"},
    )
    assert not r4.committed and "superlative speed comparison needs at least two" in r4.reason

    # 5. superlative speed guard (unconvertible speed units)
    r5 = _run(
        "superlative",
        [
            Rate(Provenance("test", 0), entity="tom", measure="mile", per="hour", value=5.0, verb="run"),
            Rate(Provenance("test", 1), entity="mary", measure="mile", per="month", value=10.0, verb="run"),
        ],
        {"mode": "dimension", "marker": "fastest"},
    )
    assert not r5.committed and "superlative speed comparison needs convertible" in r5.reason

    # 6. superlative speed guard (tied speeds)
    r6 = _run(
        "superlative",
        [
            Rate(Provenance("test", 0), entity="tom", measure="mile", per="hour", value=5.0, verb="run"),
            Rate(Provenance("test", 1), entity="mary", measure="mile", per="hour", value=5.0, verb="run"),
        ],
        {"mode": "dimension", "marker": "fastest"},
    )
    assert not r6.committed and "superlative speed comparison is tied" in r6.reason
