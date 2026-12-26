"""Phase 6 end-to-end fabricated tests for expanded POS premises, asks, and clauses.

Every sentence in this module is freshly fabricated across distinct domains,
paraphrases, and decline/mismatch boundaries (zero benchmark strings).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario, generate_candidate
from rulekit.kernel.engine import solve

CURATED = Path(__file__).resolve().parents[1] / "projects" / "curated"


@pytest.fixture(scope="module")
def curated_project():
    return load_project(CURATED)


@pytest.fixture(scope="module")
def reg(curated_project):
    return curated_project.registry


# ---------------------------------------------------------------------------
# 1. Nominalized monetary adjustments & generalized flat surcharges
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Veda earns 500 dollars. Veda got a 50 dollar raise. How much does Veda earn?", 550),
        ("Veda earns 500 dollars. Veda got a 50 dollar raise. How many dollars does Veda earn?", 550),
        ("Veda earns 500 dollars. Veda got a 20 dollar cut. How much does Veda earn?", 480),
        ("Taro earns 420 dollars. Taro received a 80 dollar boost. How much does Taro earn?", 500),
        ("Yara earns 600 dollars. Yara received a 45 dollar decrease. How much does Yara earn?", 555),
        ("Bram earns 300 dollars. Bram got a 25 dollar increase. How much does Bram earn?", 325),
        ("Ciro earns 700 dollars. Ciro got a 100 dollar drop. How much does Ciro earn?", 600),
        # Decline boundaries: mismatched entity, excessive cut, wrong currency
        ("Veda earns 500 dollars. Taro got a 50 dollar raise. How much does Veda earn?", None),
        ("Veda earns 500 dollars. Veda got a 600 dollar cut. How much does Veda earn?", None),
        ("Veda earns 500 dollars. Veda got a 50 euro raise. How much does Veda earn?", None),
        # Generalized flat surcharges (fine, charge, fee, tax)
        ("Veda paid 40 dollars for a ticket. Veda paid a 10 dollar fine. How much did Veda pay in total?", 50),
        ("Taro paid 35 dollars for a pass. Taro paid a 15 dollar charge. How much did Taro pay in total?", 50),
        ("Yara paid 25 dollars for a permit. Yara paid a 5 dollar fee. How much did Yara pay in total?", 30),
        ("Bram paid 18 dollars for a notebook. Bram paid a 2 dollar tax. How much did Bram pay in total?", 20),
        # Decline boundaries for surcharges
        ("A ticket costs 40 dollars. Taro paid a 10 dollar fine. How much did Veda pay in total?", None),
        ("Veda paid a 10 dollar fine. How much did Veda pay in total?", None),
    ],
)
def test_pay_adjustments_and_flat_surcharges(reg, text: str, expected: float | None) -> None:
    res = solve(text, reg)
    if expected is None:
        assert not res.answer.committed, f"expected decline for {text!r}, got {res.answer!r}"
    else:
        assert res.answer.committed, f"expected {expected} for {text!r}, got {res.answer!r}"
        assert res.value == pytest.approx(expected)


# ---------------------------------------------------------------------------
# 2. Verbalized flat item discounting & explicit item pricing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("A coat costs 60 dollars. The store discounted the coat by 10 dollars. How much does the coat cost?", 50),
        ("A coat costs 60 dollars. The store discounted the coat by 10 dollars. How much did Veda pay for the coat?", None),
        ("A fan costs 85 dollars. The shop discounted the fan by 15 dollars. How much does the fan cost?", 70),
        ("A bike costs 200 dollars. Taro discounted the bike by 30 dollars. How much did Yara pay for the bike?", None),
        ("The store priced the lamp at 35 dollars. How much does the lamp cost?", 35),
        ("The shop priced the desk at 120 dollars. How much does the desk cost?", 120),
        (
            "The store priced the lamp at 35 dollars. The store discounted the lamp by 5 dollars. "
            "How much does the lamp cost?",
            30,
        ),
        (
            "The company priced the jacket at 40 dollars. The company discounted the jacket by 8 dollars. "
            "How much did Bram pay for the jacket?",
            None,
        ),
        # Decline boundaries: uncounted discount, discount > price, wrong item
        ("A coat costs 60 dollars. The store discounted the coat. How much does the coat cost?", None),
        ("A coat costs 60 dollars. The store discounted the coat by 70 dollars. How much does the coat cost?", None),
        ("The store priced the lamp at 35 dollars. How much does the coat cost?", None),
    ],
)
def test_verbal_item_discount_and_pricing(reg, text: str, expected: float | None) -> None:
    res = solve(text, reg)
    if expected is None:
        assert not res.answer.committed, f"expected decline for {text!r}, got {res.answer!r}"
    else:
        assert res.answer.committed, f"expected {expected} for {text!r}, got {res.answer!r}"
        assert res.value == pytest.approx(expected)


# ---------------------------------------------------------------------------
# 3. Verbalized venue / vehicle occupant capacity
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("The hall seats 29 visitors. How many visitors can the hall seat?", 29),
        ("The theater seats 83 guests. How many guests can the theater seat?", 83),
        ("The van seats 14 visitors. How many visitors can the van seat?", 14),
        ("Each room houses 6 visitors. How many visitors can 7 rooms house?", 42),
        ("Each room houses 6 visitors. There are 7 rooms. How many visitors can 7 rooms house?", 42),
        ("Each room houses 6 visitors. There are 7 rooms. How many visitors can the rooms house?", 42),
        ("Each tent sleeps 4 campers. How many visitors can 6 tents sleep?", None),
        ("Each tent sleeps 4 visitors. How many visitors can 6 tents sleep?", 24),
        # Decline boundaries: population conflict, scaling definite single venue, mismatched venue
        ("Each room houses 6 visitors. There are 2 rooms. How many visitors can 7 rooms house?", None),
        ("The hall seats 29 visitors. How many visitors can 7 halls seat?", None),
        ("The hall seats 29 visitors. How many visitors can the room seat?", None),
    ],
)
def test_venue_occupant_capacity(reg, text: str, expected: float | None) -> None:
    res = solve(text, reg)
    if expected is None:
        assert not res.answer.committed, f"expected decline for {text!r}, got {res.answer!r}"
    else:
        assert res.answer.committed, f"expected {expected} for {text!r}, got {res.answer!r}"
        assert res.value == pytest.approx(expected)


# ---------------------------------------------------------------------------
# 4. Verbalized container zeroing & safe decline guards
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Veda had 13 crayons in a canister. She emptied the canister. How many crayons are in the canister?", 0),
        ("Taro kept 9 beads in a jar. He cleared the jar. How many beads are in the jar?", 0),
        ("There are 17 buttons in the bucket. Yara emptied the bucket. How many buttons are in the bucket?", 0),
        # Decline boundaries: wrong container emptied, unlocated holding emptied, wrong item queried
        ("Veda had 13 crayons in a canister. She emptied a crate. How many crayons are in the canister?", None),
        ("Veda had 13 crayons. She emptied a bag. How many crayons does Veda have?", None),
        ("Veda had 13 crayons in a canister. She emptied the canister. How many plums are in the canister?", None),
        ("Veda had 13 crayons in a canister. She emptied the canister. How many crayons are in the jar?", None),
    ],
)
def test_container_zeroing_and_decline_guards(reg, text: str, expected: float | None) -> None:
    res = solve(text, reg)
    if expected is None:
        assert not res.answer.committed, f"expected decline for {text!r}, got {res.answer!r}"
    else:
        assert res.answer.committed, f"expected {expected} for {text!r}, got {res.answer!r}"
        assert res.value == pytest.approx(expected)


# ---------------------------------------------------------------------------
# 5. Overtime activity durations & compass directional travel
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Veda worked overtime for 3 hours. How many hours did Veda work?", 3),
        ("Taro worked overtime for 3 hours on Monday and 4 hours on Tuesday. How many hours did Taro work?", 7),
        ("Yara worked overtime for 2 hours on Wednesday and 5 hours on Friday. How many hours did Yara work on Friday?", 5),
        ("Veda worked overtime for 3 hours. How many hours did Taro work?", None),
        # Compass motion: total path distance & net directional displacement
        ("Veda walked 5 miles north and 3 miles south. How many miles did Veda walk in total?", 8),
        ("Taro walked 8 miles north and 3 miles south. How far north did Taro travel?", 5),
        ("Yara drove 12 kilometers east and 4 kilometers west. How far east did Yara travel?", 8),
        ("Bram hiked 6 miles north and 2 miles east. How far north did Bram travel?", 6),
        ("Ciro walked 5 miles south. How far south did Ciro walk?", 5),
        # Decline boundaries: opposite net direction, perpendicular-only motion, mismatched verb/person
        ("Taro walked 3 miles north and 8 miles south. How far north did Taro travel?", None),
        ("Yara walked 5 miles east. How far north did Yara travel?", None),
        ("Veda walked 8 miles north and 3 miles south. How far north did Taro travel?", None),
        ("Veda walked 8 miles north and 3 miles south. How far north did Veda drive?", None),
    ],
)
def test_overtime_and_compass_motion(reg, text: str, expected: float | None) -> None:
    res = solve(text, reg)
    if expected is None:
        assert not res.answer.committed, f"expected decline for {text!r}, got {res.answer!r}"
    else:
        assert res.answer.committed, f"expected {expected} for {text!r}, got {res.answer!r}"
        assert res.value == pytest.approx(expected)


# ---------------------------------------------------------------------------
# 6. Fronted finite temporal subordinate clauses with pronoun resolution
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("After Veda bought 5 notebooks, she read 2 notebooks. How many notebooks did Veda buy?", 5),
        ("After Veda bought 5 notebooks, she read 2 notebooks. How many notebooks did Veda read?", 2),
        ("After Taro bought 7 apricots, he ate 3 apricots. How many apricots does Taro have?", 4),
        ("Before Yara sold 4 markers, she had 10 markers. How many markers did Yara sell?", 4),
        ("After Bram picked 9 daisies, he gave 4 daisies to Ciro. How many daisies does Bram have?", 5),
    ],
)
def test_fronted_temporal_clauses_resolve_anaphora(reg, text: str, expected: float) -> None:
    res = solve(text, reg)
    assert res.answer.committed, f"expected {expected} for {text!r}, got {res.answer!r}"
    assert res.value == pytest.approx(expected)
    assert not res.deficiencies(), f"unexpected deficiencies for {text!r}: {res.deficiencies()}"


# ---------------------------------------------------------------------------
# Clean generation verification for every Phase 6 rule & ask
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "rule_id",
    [
        "arithmetic/stated-flat-pay-adjustment",
        "arithmetic/stated-flat-surcharge",
        "arithmetic/stated-flat-fee-surcharge",
        "arithmetic/stated-verbal-item-discount",
        "arithmetic/stated-verbal-item-pricing",
        "arithmetic/stated-definite-venue-capacity",
        "arithmetic/stated-distributive-venue-capacity",
        "arithmetic/stated-container-zeroing",
        "arithmetic/stated-overtime-duration",
        "arithmetic/stated-overtime-two-days",
        "arithmetic/stated-compass-motion-single",
        "arithmetic/stated-compass-motion-two-legs",
    ],
)
def test_phase6_rules_generate_cleanly(curated_project, rule_id: str) -> None:
    for seed in range(3):
        candidate = generate_candidate(curated_project, rule_id=rule_id, seed=seed)
        assert candidate.target_status == "matched", f"{rule_id} seed={seed}: {candidate.sentence!r}"


@pytest.mark.parametrize(
    "ask_id",
    [
        "ask/how-many-venue-can-accommodate",
        "ask/how-many-counted-venues-can-accommodate",
        "ask/how-far-direction",
    ],
)
def test_phase6_asks_generate_answerable_scenarios(curated_project, ask_id: str) -> None:
    for seed in range(3):
        scenario = generate_ask_scenario(
            curated_project,
            ask_id=ask_id,
            seed=seed,
            scenario_mode="answerable",
        )
        assert scenario.answer["committed"] is True, f"{ask_id} seed={seed}: {scenario.text!r}"
        assert all(p["clean_reading"] for p in scenario.premises)


def test_phase6_defensive_consumer_guards(reg) -> None:
    """Direct store probes for defensive Phase 6 consumer restatements that text grammar cannot form."""
    from rulekit.kernel.consumers import ConsumerContext
    from rulekit.kernel.consumers.compass_displacement import compass_displacement
    from rulekit.kernel.consumers.single_entity import single_entity
    from rulekit.kernel.evaluate import ArithmeticLog
    from rulekit.kernel.facts import FactStore
    from rulekit.kernel.model import BatchEvidence, Provenance, Quantity, Reading

    def _ctx(store: FactStore, query: dict) -> ConsumerContext:
        return ConsumerContext(
            query=query,
            question=Reading("?", sentence_index=1),
            store=store,
            reg=reg,
            log=ArithmeticLog(),
            match=None,
            ask=None,
        )

    # 1. compass-displacement: missing compass axis metadata on asked direction
    s1 = FactStore()
    ans1 = compass_displacement(_ctx(s1, {"entity": "nora", "direction": "upward", "verb": "walk"}))
    assert ans1.kind == "decline" and ans1.reason.startswith("no compass axis metadata declared for")

    # 2. compass-displacement: missing compass axis metadata on stored leg
    s2 = FactStore()
    s2.admit(BatchEvidence(
        provenance=Provenance(source="test", sentence=0),
        kind="compass-leg", entity="nora", measure="mile", value=3.0, position=0, verb="walk", marker="upward",
    ))
    ans2 = compass_displacement(_ctx(s2, {"entity": "nora", "direction": "north", "verb": "walk"}))
    assert ans2.kind == "decline" and ans2.reason.startswith("missing compass axis metadata for")

    # 3. compass-displacement: unconvertible length units across legs
    s3 = FactStore()
    s3.admit(BatchEvidence(
        provenance=Provenance(source="test", sentence=0),
        kind="compass-leg", entity="nora", measure="mile", value=3.0, verb="walk", marker="north", position=0,
    ))
    s3.admit(BatchEvidence(
        provenance=Provenance(source="test", sentence=0),
        kind="compass-leg", entity="nora", measure="widget", value=2.0, verb="walk", marker="south", position=1,
    ))
    ans3 = compass_displacement(_ctx(s3, {"entity": "nora", "direction": "north", "verb": "walk"}))
    assert ans3.kind == "decline" and ans3.reason.startswith("cannot convert")

    # 4. single-entity pay adjustment: non-currency asked measure
    s4 = FactStore()
    s4.admit(BatchEvidence(
        provenance=Provenance(source="test", sentence=1),
        kind="flat-pay-adjustment", entity="nora", measure="dollar", value=20.0, position=0, sign=1.0, marker="raise",
    ))
    ans4 = single_entity(_ctx(s4, {"entity": "nora", "measure": "apple", "verb": "earn"}))
    assert ans4.kind == "decline" and ans4.reason.startswith("pay adjustment requires a currency measure")

    # 5. single-entity pay adjustment: invalid sign / non-positive amount
    s5 = FactStore()
    s5.admit(Quantity(
        provenance=Provenance(source="test", sentence=0),
        entity="nora", measure="dollar", value=100.0, verb="earn",
    ))
    s5.admit(BatchEvidence(
        provenance=Provenance(source="test", sentence=1),
        kind="flat-pay-adjustment", entity="nora", measure="dollar", value=0.0, position=0, sign=0.0, marker="raise",
    ))
    ans5 = single_entity(_ctx(s5, {"entity": "nora", "measure": "dollar", "verb": "earn"}))
    assert ans5.kind == "decline" and ans5.reason.startswith("pay adjustment requires a signed positive amount")
