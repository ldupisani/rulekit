"""Phase 5 end-to-end tests: Top-3000 math, geometry, commerce, spoilage & FOLIO isolation."""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import list_ask_availability, list_rule_availability
from rulekit.kernel.engine import solve
from rulekit.validation.generation_coverage import inspect_target

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def curated_proj():
    return load_project(ROOT / "projects" / "curated")


@pytest.fixture(scope="module")
def curated_reg(curated_proj):
    return curated_proj.registry


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # 5.1 Math & geometry asks
        ("What is the quotient of 20 divided by 5?", 4.0),
        ("What is the quotient of 24 and 6?", 4.0),
        ("A right triangle has legs of 3 inches and 4 inches. What is the hypotenuse?", 5.0),
        ("A right triangle has legs of 6 meters and 8 meters. What is the hypotenuse?", 10.0),
        ("A right triangle has legs of 5 feet and 12 feet. What is the hypotenuse?", 13.0),
        ("A regular hexagon has sides of 4 inches. What is the perimeter of the hexagon?", 24.0),
        ("A regular pentagon has sides of 5 meters. What is the perimeter of the pentagon?", 25.0),
        ("A regular octagon has sides of 3 feet. What is the perimeter of the octagon?", 24.0),
        # 5.2 Commercial adjustments (rebate, voucher, surcharge, stipend)
        ("A phone costs 100 dollars. Tom gets a 15 dollar rebate. How much did Tom pay for the phone?", 85.0),
        ("A phone costs 100 dollars. Tom got a 15 dollar rebate. How much did Tom pay for the phone?", 85.0),
        ("A phone costs 100 dollars. Tom received a 15 dollar rebate. How much did Tom pay for the phone?", 85.0),
        ("A jacket costs 50 dollars. Tom used a 10 dollar voucher. How much did Tom pay for the jacket?", 40.0),
        ("A ticket costs 50 dollars. There is a 5 dollar surcharge. How much does the ticket cost?", 55.0),
        ("Tom receives a 200 dollar stipend each month for 3 months. How many dollars does Tom receive?", 600.0),
        ("Tom received a 200 dollar stipend each month for 4 months. How many dollars did Tom receive?", 800.0),
        # 5.2 Spoilage remainder (rotten)
        ("Tom has 10 apples. 3 of them are rotten. How many good apples does Tom have?", 7.0),
        ("Mary has 12 pears. 4 of them are rotten. How many fresh pears does Mary have?", 8.0),
    ],
)
def test_phase5_math_geometry_commerce_and_spoilage(curated_reg, text: str, expected: float):
    result = solve(text, curated_reg)
    assert result.answer.committed, f"Expected {expected} for {text!r}, got: {result.answer}"
    assert result.answer.kind == "number"
    assert float(result.answer.value) == pytest.approx(expected, rel=1e-4, abs=1e-4)


@pytest.mark.parametrize(
    "text",
    [
        # Division by zero
        "What is the quotient of 20 divided by 0?",
        "What is the quotient of 20 and 0?",
        # Geometry decline boundaries (missing legs, unit mismatch, shape mismatch)
        "What is the hypotenuse?",
        "A right triangle has legs of 3 inches and 4 feet. What is the hypotenuse?",
        "A regular hexagon has sides of 4 inches. What is the perimeter of the pentagon?",
        "What is the perimeter of the hexagon?",
        # Rebate/voucher decline boundaries (competing items, exceeds price, wrong actor, bare possession, modal)
        "A phone costs 100 dollars. A jacket costs 50 dollars. Tom gets a 15 dollar rebate. How much did Tom pay for the phone?",
        "A phone costs 100 dollars. Tom got a 150 dollar rebate. How much did Tom pay for the phone?",
        "A phone costs 100 dollars. Mary got a 15 dollar rebate. How much did Tom pay for the phone?",
        "A shirt costs 20 dollars. Tom has a 5 dollar coupon. How much did Tom pay for the shirt?",
        "A phone costs 100 dollars. Tom might get a 15 dollar rebate. How much did Tom pay for the phone?",
        "A jacket costs 50 dollars. Tom uses a 10 dollar voucher. How much did Tom pay for the jacket?",
        # Surcharge decline boundaries (competing items, competing surcharges, no price)
        "A ticket costs 50 dollars. A jacket costs 40 dollars. There is a 5 dollar surcharge. How much does the ticket cost?",
        "A ticket costs 50 dollars. There is a 5 dollar surcharge. There is a 10 dollar surcharge. How much does the ticket cost?",
        "There is a 5 dollar surcharge. How much does the ticket cost?",
        # Spoilage decline boundaries (spoilage > total, wrong holder, ambiguous antecedent)
        "Tom has 3 apples. 5 of them are rotten. How many good apples does Tom have?",
        "Mary has 10 apples. 3 of them are rotten. How many good apples does Tom have?",
        "Tom has 10 apples. Mary has 8 apples. 3 of them are rotten. How many good apples does Tom have?",
    ],
)
def test_phase5_decline_boundaries(curated_reg, text: str):
    result = solve(text, curated_reg)
    assert not result.answer.committed, f"Expected decline for {text!r}, got: {result.answer}"


def test_phase5_defensive_consumer_guards(curated_reg):
    from rulekit.kernel.consumers import ConsumerContext
    from rulekit.kernel.consumers.geometry import geometry
    from rulekit.kernel.consumers.item_cost import item_cost
    from rulekit.kernel.consumers.partition_complement import partition_complement
    from rulekit.kernel.evaluate import ArithmeticLog
    from rulekit.kernel.facts import FactStore
    from rulekit.kernel.model import BatchEvidence, PartitionQuantity, Price, Provenance, Quantity

    def _ctx(facts, query):
        return ConsumerContext(
            query=query,
            store=FactStore(facts=facts),
            reg=curated_reg,
            question=None,
            log=ArithmeticLog(),
            match=None,
            ask=None,
        )

    prov = Provenance(source="unit-test", sentence=0)
    # geometry defensive branches
    bad_tri = BatchEvidence(
        provenance=prov, kind="right-triangle-legs", entity="triangle",
        measure="inch", value=0.0, per_member=-3.0, content_count=4.0, position=0,
    )
    assert "must be positive" in geometry(
        _ctx([bad_tri], {"shape": "triangle", "quantity": "hypotenuse", "from_premises": "true"})
    ).reason
    assert "no unique stated right triangle legs" in geometry(
        _ctx([], {"shape": "triangle", "quantity": "hypotenuse", "from_premises": "true"})
    ).reason
    assert "no unique stated side length" in geometry(
        _ctx([], {"shape": "hexagon", "quantity": "perimeter", "from_premises": "true"})
    ).reason

    # item-cost flat surcharge guard
    p1 = Price(provenance=prov, item="ticket", value=50.0, measure="dollar")
    s_euro = BatchEvidence(
        provenance=prov, kind="existential-flat-surcharge", entity="",
        measure="euro", value=5.0, marker="surcharge", position=0,
    )
    assert "flat surcharge requires one unique price" in item_cost(
        _ctx([p1, s_euro], {"item": "ticket"})
    ).reason

    # partition-complement entity mismatch guard
    q_mary = Quantity(provenance=prov, entity="mary", measure="apple", value=10.0, verb="have")
    pq = PartitionQuantity(provenance=prov, collection="apple", attribute="rotten", value=3.0, polarity=True)
    assert "partition holder" in partition_complement(
        _ctx([q_mary, pq], {
            "item": "apple",
            "entity": "tom",
            "complement_category": "batch_produce_spoilage",
            "negated": "true",
        })
    ).reason


def test_phase5_new_rules_and_asks_generate_cleanly(curated_proj):
    targets = [
        "arithmetic/stated-right-triangle-legs",
        "arithmetic/stated-regular-polygon-side",
        "arithmetic/existential-flat-surcharge",
        "arithmetic/periodic-income-resource-receipt",
        "ask/arith-quotient-divided-by",
        "ask/arith-quotient-and",
        "ask/what-is-hypotenuse",
        "ask/what-is-polygon-perimeter",
        "ask/how-many-good-items",
    ]
    avail = {
        row.id: row
        for row in (*list_rule_availability(curated_proj), *list_ask_availability(curated_proj))
    }
    by_id = {x.id: x for x in (*curated_proj.registry.rules, *curated_proj.registry.asks)}
    for tid in targets:
        row = inspect_target(curated_proj, by_id[tid], avail[tid])
        assert row["status"] == "clean" and row["samples"] >= 3, f"{tid}: {row}"
