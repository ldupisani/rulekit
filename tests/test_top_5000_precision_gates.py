"""Phase 0 precision gates for Top-5000 English words & usages.

Pins all 7 live P0 precision families uncovered by the Top-5000 audit:
  1. Systemic '<N> dollar <noun>' compound-noun chunking & value-accounting.
  2. Non-actual infinitival, gerund & clausal attitude governors (swear, urge, pray, skip).
  3. Unlinked same-substance container removals (strict precision decline unless 'from <container>').
  4. Uncounted container-loss & filling verbs (drip, spread, refill, refuel).
  5. Noun-only mis-typed uncounted mutation verbs (wax, rocket).
  6. Adjective-only mis-typed spoilage/expiration predicate (expire / expired).
  7. Sentence-initial capitalized unknown subordinator leak (Inasmuch as P, Q).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def curated_reg():
    return load_project(ROOT / "projects/curated").registry


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Nora had 100 dollars. Nora received a 20 dollar windfall. How many dollars does Nora have?", 120.0),
        ("Nora had 100 dollars. Nora received a 20 dollar prize. How many dollars does Nora have?", 120.0),
        ("Nora had 100 dollars. Nora received a 20 dollar grant. How many dollars does Nora have?", 120.0),
        ("Nora had 100 dollars. Nora received a 20 dollar gift. How many dollars does Nora have?", 120.0),
        ("Nora had 100 dollars. Nora received a 20 dollar donation. How many dollars does Nora have?", 120.0),
        ("Nora had 100 dollars. Nora received a 20 dollar royalty. How many dollars does Nora have?", 120.0),
        ("Nora had 100 dollars. Nora received a 20 dollar subsidy. How many dollars does Nora have?", 120.0),
        ("Nora had 100 dollars. Nora paid a 20 dollar downpayment. How many dollars does Nora have?", 80.0),
        ("Nora had 100 dollars. Nora paid a 20 dollar tariff. How many dollars does Nora have?", 80.0),
        ("Nora had 100 dollars. Nora paid a 20 dollar bill. How many dollars does Nora have?", 80.0),
    ],
)
def test_monetary_transfer_heads_fold_cleanly(curated_reg, text, expected):
    res = solve(text, curated_reg)
    assert res.answer.kind == "number", (text, res.answer)
    assert res.answer.value == pytest.approx(expected), (text, res.answer)


def test_unhandled_currency_priced_object_declines_instead_of_stale_holding(curated_reg):
    res = solve(
        "Nora had 100 dollars. Nora bought a 20 dollar shirt. How many dollars does Nora have?",
        curated_reg,
    )
    assert res.answer.kind == "decline", res.answer


@pytest.mark.parametrize(
    "text",
    [
        "Ciro swore to buy 5 books. How many books did Ciro buy?",
        "Ciro swears to buy 5 books. How many books did Ciro buy?",
        "Nora urges buying 5 books. How many books did Nora buy?",
        "Ciro prays to win 5 medals. How many medals did Ciro win?",
        "Nora prays that Ciro has 6 apples. How many apples does Ciro have?",
        "Ciro skipped buying 5 books. How many books did Ciro buy?",
    ],
)
def test_nonactual_infinitival_gerund_and_attitude_governors_decline(curated_reg, text):
    res = solve(text, curated_reg)
    assert res.answer.kind == "decline", (text, res.answer)


@pytest.mark.parametrize(
    "text",
    [
        "The jug held 10 liters of milk. Ciro spilled 3 liters of milk. How many liters of milk does the jug hold?",
        "The jug held 10 liters of milk. Ciro drank 3 liters of milk. How many liters of milk does the jug hold?",
        "The jug held 10 liters of milk. Ciro poured out 3 liters of milk. How many liters of milk does the jug hold?",
    ],
)
def test_unlinked_same_substance_container_removal_declines(curated_reg, text):
    res = solve(text, curated_reg)
    assert res.answer.kind == "decline", (text, res.answer)
    assert "unlinked substance removal" in (res.answer.reason or ""), res.answer


def test_explicit_container_source_spill_still_resolves(curated_reg):
    res = solve(
        "The jug held 10 liters of milk. Ciro spilled 3 liters of milk from the jug. How many liters of milk does the jug hold?",
        curated_reg,
    )
    assert res.answer.kind == "number", res.answer
    assert res.answer.value == pytest.approx(7.0), res.answer


@pytest.mark.parametrize(
    "text",
    [
        "The tank held 10 liters of water. The tank drips water. How many liters of water does the tank hold?",
        "The tank held 10 liters of water. Water drips from the tank. How many liters of water does the tank hold?",
        "The tank held 10 liters of oil. The oil spread. How many liters of oil does the tank hold?",
        "Ciro has 10 coins. His coins wax. How many coins does Ciro have?",
        "Ciro has 10 coins. His coins rocket. How many coins does Ciro have?",
        "Ciro had 10 coupons. The coupons expired. How many coupons does Ciro have?",
        "Ciro had 10 coupons. Some coupons expired. How many coupons does Ciro have?",
        "Ciro had 10 apples. Some apples are expired. How many apples does Ciro have?",
        "Inasmuch as Ciro has 5 apples, Nora has 8 apples. How many apples does Nora have?",
        "Nora has 8 apples, inasmuch as Ciro has 5 apples. How many apples does Nora have?",
    ],
)
def test_uncounted_container_mutation_expiration_and_inasmuch_decline(curated_reg, text):
    res = solve(text, curated_reg)
    assert res.answer.kind == "decline", (text, res.answer)
