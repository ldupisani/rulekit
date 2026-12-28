"""Phase 3 polarity, holding-preservation, source-debit, intransitive-loss, and task-target tests."""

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
        # Acquire & produce
        ("Nora had 10 blankets. Nora quilted 4 blankets. How many blankets does Nora have?", 14.0),
        ("Nora had 10 scarves. Nora crocheted 4 scarves. How many scarves does Nora have?", 14.0),
        ("Ciro had 10 bottles. Ciro distilled 4 bottles. How many bottles does Ciro have?", 14.0),
        ("Ciro had 10 coins. Ciro excavated 4 coins. How many coins does Ciro have?", 14.0),
        ("Ciro had 10 berries. Ciro foraged 4 berries. How many berries does Ciro have?", 14.0),
        ("Ciro had 10 apples. Ciro gleaned 4 apples. How many apples does Ciro have?", 14.0),
        ("Ciro had 10 coins. Ciro hoarded 4 coins. How many coins does Ciro have?", 14.0),
        ("Ciro had 10 statues. Ciro sculpted 4 statues. How many statues does Ciro have?", 14.0),
        ("Ciro had 10 baskets. Ciro wove 4 baskets. How many baskets does Ciro have?", 14.0),
        ("Ciro had 10 spoons. Ciro whittled 4 spoons. How many spoons does Ciro have?", 14.0),
        # Lose & consume
        ("Ciro had 10 cookies. Ciro chomped 3 cookies. How many cookies does Ciro have?", 7.0),
        ("Ciro had 10 crackers. Ciro crunched 3 crackers. How many crackers does Ciro have?", 7.0),
        ("Ciro had 10 boxes. Ciro ditched 3 boxes. How many boxes does Ciro have?", 7.0),
        ("Ciro had 10 cups of juice. Ciro gulped 3 cups of juice. How many cups of juice does Ciro have?", 7.0),
        ("Ciro had 10 cups of milk. Ciro spilled 3 cups of milk. How many cups of milk does Ciro have?", 7.0),
        ("Ciro had 10 cups of tea. Ciro sipped 3 cups of tea. How many cups of tea does Ciro have?", 7.0),
        ("Ciro had 10 pills. Ciro ingested 3 pills. How many pills does Ciro have?", 7.0),
        ("Ciro had 10 keys. Ciro mislaid 3 keys. How many keys does Ciro have?", 7.0),
        ("Ciro had 10 sticks. Ciro snapped 3 sticks. How many sticks does Ciro have?", 7.0),
        ("Ciro had 10 balls. Ciro tossed 3 balls. How many balls does Ciro have?", 7.0),
        ("Ciro had 10 trees. Ciro felled 3 trees. How many trees does Ciro have?", 7.0),
        ("Ciro had 10 bikes. Ciro resold 3 bikes. How many bikes does Ciro have?", 7.0),
        ("Ciro had 10 pies. Ciro vended 3 pies. How many pies does Ciro have?", 7.0),
        ("Ciro had 100 dollars. Ciro tithed 10 dollars. How many dollars does Ciro have?", 90.0),
        # Source-debit transfers (personal & institutional actors)
        ("Nora had 10 coins. Ciro pilfered 3 coins from Nora. How many coins does Nora have?", 7.0),
        ("Nora had 10 coins. Ciro looted 3 coins from Nora. How many coins does Nora have?", 7.0),
        ("Nora had 10 coins. Ciro swiped 3 coins from Nora. How many coins does Nora have?", 7.0),
        ("Nora had 10 coins. Ciro wrested 3 coins from Nora. How many coins does Nora have?", 7.0),
        ("Ciro had 100 dollars. Nora subtracted 15 dollars from Ciro. How many dollars does Ciro have?", 85.0),
        ("Ciro had 10 acres. The state expropriated 3 acres from Ciro. How many acres does Ciro have?", 7.0),
        ("Ciro had 100 dollars. The gang extorted 15 dollars from Ciro. How many dollars does Ciro have?", 85.0),
        ("Ciro had 100 dollars. The court garnished 15 dollars from Ciro. How many dollars does Ciro have?", 85.0),
        ("Ciro had 10 cars. The city impounded 3 cars from Ciro. How many cars does Ciro have?", 7.0),
        ("Ciro had 10 cars. The bank repossessed 3 cars from Ciro. How many cars does Ciro have?", 7.0),
        # Holding-preserving actions
        ("Ciro has 10 pencils. Ciro sharpened 4 pencils. How many pencils does Ciro have?", 10.0),
        ("Ciro has 10 flowers. Ciro smelled 4 flowers. How many flowers does Ciro have?", 10.0),
        ("Ciro has 10 boxes. Ciro uncovered 4 boxes. How many boxes does Ciro have?", 10.0),
        ("Ciro has 10 bags. Ciro tied 4 bags. How many bags does Ciro have?", 10.0),
        ("Ciro has 10 pies. Ciro tasted 4 pies. How many pies does Ciro have?", 10.0),
        ("Ciro has 10 coats. Ciro brushed 4 coats. How many coats does Ciro have?", 10.0),
        ("Ciro has 10 files. Ciro alphabetized 4 files. How many files does Ciro have?", 10.0),
        ("Ciro has 10 pages. Ciro annotated 4 pages. How many pages does Ciro have?", 10.0),
        ("Ciro has 10 shirts. Ciro laundered 4 shirts. How many shirts does Ciro have?", 10.0),
        ("Ciro has 10 maps. Ciro unfolded 4 maps. How many maps does Ciro have?", 10.0),
        # Counted intransitive item loss
        ("Ciro had 10 coupons. 3 coupons expired. How many coupons does Ciro have?", 7.0),
        ("Ciro had 10 coupons. 3 coupons expired. How many coupons are left?", 7.0),
        ("Ciro had 10 apples. 4 apples rotted. How many apples does Ciro have?", 6.0),
        # Task-target remainder
        ("Ciro had 10 lawns to mow. Ciro mowed 3 lawns. How many lawns are left?", 7.0),
        ("Ciro had 10 lawns to mow. Ciro mowed 3 lawns. How many lawns does Ciro have left?", 7.0),
        ("Nora had 8 pages to read. Nora read 3 pages. How many pages are left?", 5.0),
        # Ordinal discourse & proceed present
        ("Ciro bought 5 apples. Secondly, Nora bought 3 apples. How many apples did Nora buy?", 3.0),
        ("Ciro bought 5 apples. Lastly, Nora bought 3 apples. How many apples did Nora buy?", 3.0),
        ("Ciro proceeds to buy 5 books. How many books did Ciro buy?", 5.0),
    ],
)
def test_phase3_polarity_transfers_and_remainders(curated_reg, text, expected):
    res = solve(text, curated_reg)
    assert res.answer.committed, (text, res.answer.reason)
    assert abs(float(res.answer.value) - expected) < 1e-6, (text, res.answer.value, expected)


@pytest.mark.parametrize(
    "text",
    [
        # External hazards & unlinked site losses MUST decline (never commit stale 10.0)
        "The park had 10 trees. Workers felled 3 trees. How many trees does the park have?",
        "Ciro had 10 robots. The storm annihilated 3 robots. How many robots does Ciro have?",
        "The garden had 10 flowers. The dog trampled 3 flowers. How many flowers does the garden have?",
        "The jar had 10 drops. Heat vaporized 3 drops. How many drops does the jar have?",
        # Multi-holder intransitive loss MUST decline (ambiguous owner)
        "Ciro had 10 coupons. Nora had 8 coupons. 3 coupons expired. How many coupons does Ciro have?",
        # Task target with mismatched verb, excess completion, or non-remnant ownership ask MUST decline
        "Ciro had 10 lawns to mow. Ciro painted 3 lawns. How many lawns are left?",
        "Ciro had 10 lawns to mow. Ciro mowed 12 lawns. How many lawns are left?",
        "Ciro had 10 lawns to mow. Ciro mowed 12 lawns. How many lawns does Ciro have left?",
        "Ciro had 10 lawns to mow. Ciro mowed 3 lawns. How many lawns does Ciro own?",
        "Ciro had 10 pages to read. Ciro skipped 3 pages. How many pages did Ciro read?",
        # Multi-holder intransitive loss via entityless ask MUST decline
        "Ciro had 10 coupons. Nora had 8 coupons. 3 coupons expired. How many coupons are left?",
        # Uncounted supply mutation MUST decline
        "Ciro has 10 coins. His supply waxes. How many coins does Ciro have?",
    ],
)
def test_phase3_precision_decline_boundaries(curated_reg, text):
    res = solve(text, curated_reg)
    assert not res.answer.committed, (text, res.answer.value, res.answer.reason)
