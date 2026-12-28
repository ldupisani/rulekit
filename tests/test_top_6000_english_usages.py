"""Phase 5 end-to-end Top-6000 English usages tests: commerce symmetry,
collectives, geometry, defect/spoilage partitions, and clean generation.

SYNTHETIC ONLY (constitution rule 3).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario, generate_candidate
from rulekit.kernel.engine import solve

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def curated():
    return load_project(ROOT / "projects/curated")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # 5.1 Commerce symmetry: existential flat discounts & surcharges
        ("A jacket costs 50 dollars. There is a 10 dollar markdown. How much does the jacket cost?", 40.0),
        ("A jacket costs 50 dollars. There is a 10 dollar discount. How much does the jacket cost?", 40.0),
        ("A jacket costs 50 dollars. There is a 10 dollar rebate. How much does the jacket cost?", 40.0),
        ("A jacket costs 50 dollars. There is a 10 dollar coupon. How much does the jacket cost?", 40.0),
        ("A jacket costs 50 dollars. There is a 10 dollar voucher. How much does the jacket cost?", 40.0),
        ("The jacket costs 50 dollars. There is a 10 dollar discount. How much does the jacket cost?", 40.0),
        ("The jacket costs 50 dollars. There is a 10 dollar markdown. How much does the jacket cost?", 40.0),
        ("A ticket costs 50 dollars. There is a 5 dollar surtax. How much does the ticket cost?", 55.0),
        ("A ticket costs 50 dollars. There is a 5 dollar levy. How much does the ticket cost?", 55.0),
        ("A jacket costs 50 dollars. There is a 10 dollar discount. How much does the jacket cost before the discount?", 50.0),
        # Uniform balance folding for paid fees/fines/taxes/surcharges/surtaxes/levies
        ("Tom had 100 dollars. Tom paid a 20 dollar fee. How many dollars does Tom have left?", 80.0),
        ("Tom had 100 dollars. Tom paid a 20 dollar fine. How many dollars does Tom have left?", 80.0),
        ("Tom had 100 dollars. Tom paid a 20 dollar tax. How many dollars does Tom have left?", 80.0),
        ("Tom had 100 dollars. Tom paid a 20 dollar surcharge. How many dollars does Tom have left?", 80.0),
        ("Tom had 100 dollars. Tom paid a 20 dollar surtax. How many dollars does Tom have left?", 80.0),
        ("Tom had 100 dollars. Tom paid a 20 dollar levy. How many dollars does Tom have left?", 80.0),
        # Uniform balance folding for received financial instruments & transfers
        ("Tom had 100 dollars. Tom received a 20 dollar rebate. How many dollars does Tom have?", 120.0),
        ("Tom had 100 dollars. Tom received a 20 dollar voucher. How many dollars does Tom have?", 120.0),
        ("Tom had 100 dollars. Tom received a 20 dollar reimbursement. How many dollars does Tom have?", 120.0),
        ("Tom had 100 dollars. Tom received a 20 dollar remittance. How many dollars does Tom have?", 120.0),
        ("Tom had 100 dollars. Tom received a 20 dollar severance. How many dollars does Tom have?", 120.0),
        ("Tom had 100 dollars. Tom received a 20 dollar paycheck. How many dollars does Tom have?", 120.0),
        ("Tom had 100 dollars. Tom paid a 20 dollar deductible. How many dollars does Tom have left?", 80.0),
        ("Tom had 100 dollars. Tom paid a 20 dollar brokerage. How many dollars does Tom have left?", 80.0),
        ("Tom had 100 dollars. Tom received a 20 dollar repayment. How many dollars does Tom have?", 120.0),
        # 5.2 Exact collectives (duet/brace=2, triplet=3, quadruplet=4, quintuplet=5, sextet/sextuplet=6, septet=7, nonet=9)
        ("Tom has a duet of violins. How many violins does Tom have?", 2.0),
        ("Tom has a brace of candles. How many candles does Tom have?", 2.0),
        ("Tom has a triplet of coins. How many coins does Tom have?", 3.0),
        ("Tom has a quadruplet of chairs. How many chairs does Tom have?", 4.0),
        ("Tom has a quintuplet of books. How many books does Tom have?", 5.0),
        ("Tom has a sextet of chairs. How many chairs does Tom have?", 6.0),
        ("Tom has 2 sextets of chairs. How many chairs does Tom have?", 12.0),
        ("Tom has a sextuplet of keys. How many keys does Tom have?", 6.0),
        ("Tom has a septet of lamps. How many lamps does Tom have?", 7.0),
        ("Tom has a nonet of chairs. How many chairs does Tom have?", 9.0),
        # 5.2 Geometry (hendecagon/undecagon=11, icosagon=20)
        ("A regular hendecagon has a side of 3 meters. What is the perimeter of the hendecagon?", 33.0),
        ("A regular undecagon has a side of 4 meters. What is the perimeter of the undecagon?", 44.0),
        ("A regular icosagon has a side of 5 meters. What is the perimeter of the icosagon?", 100.0),
        # 5.2 Defect & spoilage complement partitions
        ("Tom bought 10 plates. 3 of them are scratched. How many good plates does Tom have?", 7.0),
        ("Tom bought 10 plates. 3 of them are stained. How many good plates does Tom have?", 7.0),
        ("Tom bought 10 plates. 3 of them are rusty. How many unbroken plates does Tom have?", 7.0),
        ("Tom bought 10 plates. 3 of them are broken. How many unharmed plates does Tom have?", 7.0),
        ("Tom bought 10 plates. 3 of them are damaged. How many unscratched plates does Tom have?", 7.0),
        ("Tom bought 10 plates. 3 of them are worn. How many good plates does Tom have?", 7.0),
        ("Tom bought 10 apples. 3 of them are overripe. How many unspoiled apples does Tom have?", 7.0),
        ("Tom bought 10 flowers. 3 of them are wilted. How many fresh flowers does Tom have?", 7.0),
        ("Tom bought 10 roses. 3 of them are wilted. How many fresh roses does Tom have?", 7.0),
    ],
)
def test_phase5_commerce_collectives_geometry_and_defects(curated, text, expected):
    res = solve(text, curated.registry)
    assert res.answer.committed, (text, res.answer.reason)
    assert abs(float(res.answer.value) - expected) < 1e-6, (text, res.answer.value, expected)


@pytest.mark.parametrize(
    "text",
    [
        # Existential flat discount decline boundaries
        "A jacket costs 50 dollars. A shirt costs 30 dollars. There is a 10 dollar discount. How much does the jacket cost?",
        "A jacket costs 50 dollars. There is a 60 dollar discount. How much does the jacket cost?",
        "A jacket costs 50 dollars. There is a 10 dollar markdown. There is a 5 dollar surcharge. How much does the jacket cost?",
        "A jacket costs 50 dollars. There was a 10 dollar discount. How much does the jacket cost?",
        "A jacket costs 50 dollars. There is a 10 euro discount. How much does the jacket cost?",
        "There is a 10 dollar markdown. How much does the jacket cost?",
        # Over-balance fee declines cleanly
        "Tom had 10 dollars. Tom paid a 20 dollar fee. How many dollars does Tom have left?",
        # Bare possession of coupon does NOT add cash
        "Tom had 100 dollars. Tom has a 20 dollar coupon. How many dollars does Tom have?",
        # Vague collectives MUST remain declined
        "Tom bought scads of apples. How many apples did Tom buy?",
        "Tom bought oodles of books. How many books did Tom buy?",
        "Tom bought a sprinkling of berries. How many berries did Tom buy?",
        # Non-defect color subset MUST remain declined for good/fresh complement
        "Tom bought 10 flowers. 3 of them are blue. How many fresh flowers does Tom have?",
        "Tom bought 10 plates. 3 of them are blue. How many unscratched plates does Tom have?",
    ],
)
def test_phase5_precision_decline_boundaries(curated, text):
    res = solve(text, curated.registry)
    assert not res.answer.committed, (text, res.answer.value, res.answer.reason)


@pytest.mark.parametrize(
    "rule_id",
    [
        "arithmetic/existential-flat-discount",
        "arithmetic/existential-flat-coupon-discount",
        "arithmetic/single-income-resource-receipt",
        "arithmetic/single-income-resource-payment",
    ],
)
def test_phase5_new_premise_rules_generate_cleanly(curated, rule_id):
    for seed in range(1, 4):
        cand = generate_candidate(curated, rule_id=rule_id, seed=seed)
        assert not cand.deficiencies, (rule_id, seed, cand.sentence, cand.deficiencies)
        assert not cand.collisions, (rule_id, seed, cand.sentence, cand.collisions)


@pytest.mark.parametrize(
    "ask_id",
    [
        "ask/affine-convert-scale-unit",
        "ask/number-theory-modulo",
    ],
)
def test_phase5_new_asks_generate_cleanly(curated, ask_id):
    for seed in range(1, 4):
        cand = generate_ask_scenario(curated, ask_id=ask_id, seed=seed, scenario_mode="answerable")
        assert cand.answer["committed"], (ask_id, seed, cand.text, cand.answer)
