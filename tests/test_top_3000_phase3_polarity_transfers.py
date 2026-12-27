"""Phase 3 tests: Polarity, holding preservation, commercial transfers, barter & roles."""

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
    ("text", "expected"),
    [
        # Known-verb polarity & preservation fixes
        ("Tom had 10 cookies. He devoured 3 cookies. How many cookies does Tom have left?", 7.0),
        ("Tom had 10 pages. He shredded 3 pages. How many pages does Tom have left?", 7.0),
        ("Tom had 10 books. He classified 3 books. How many books does Tom have left?", 10.0),
        ("Tom had 10 pots of tea. He brewed 4 pots of tea. How many pots of tea did Tom have?", 14.0),
        ("Tom had 10 pots. He brewed 4 pots. How many pots does Tom have?", 14.0),
        # Acquire (+N)
        ("Tom had 10 coins. He accumulated 4 coins. How many coins does Tom have?", 14.0),
        ("Tom had 10 stamps. He amassed 4 stamps. How many stamps does Tom have?", 14.0),
        ("Tom had 10 boxes. He procured 4 boxes. How many boxes does Tom have?", 14.0),
        ("Tom had 10 cans. He stockpiled 4 cans. How many cans does Tom have?", 14.0),
        ("Tom had 10 buckets. He fetched 4 buckets. How many buckets does Tom have?", 14.0),
        ("Tom had 10 planks. He salvaged 4 planks. How many planks does Tom have?", 14.0),
        # Produce (+N)
        ("Tom had 10 statues. He carved 4 statues. How many statues does Tom have?", 14.0),
        ("Tom had 10 swords. He forged 4 swords. How many swords does Tom have?", 14.0),
        ("Tom had 10 maps. He sketched 4 maps. How many maps does Tom have?", 14.0),
        ("Tom had 10 letters. He drafted 4 letters. How many letters does Tom have?", 14.0),
        ("Tom had 10 coins. He minted 4 coins. How many coins does Tom have?", 14.0),
        ("Tom had 10 frames. He fabricated 4 frames. How many frames does Tom have?", 14.0),
        # Lose / consume / destroy (-N)
        ("Tom had 10 keys. He misplaced 3 keys. How many keys does Tom have left?", 7.0),
        ("Tom had 100 dollars. He squandered 30 dollars. How many dollars does Tom have left?", 70.0),
        ("Tom had 100 dollars. He expended 30 dollars. How many dollars does Tom have left?", 70.0),
        ("Tom had 10 tokens. He forfeited 3 tokens. How many tokens does Tom have left?", 7.0),
        ("Tom had 10 keys. He relinquished 3 keys. How many keys does Tom have left?", 7.0),
        ("Tom had 10 cards. He surrendered 3 cards. How many cards does Tom have left?", 7.0),
        ("Tom had 10 boxes. He dumped 3 boxes. How many boxes does Tom have left?", 7.0),
        ("Tom had 10 notebooks. He trashed 3 notebooks. How many notebooks does Tom have left?", 7.0),
        ("Tom had 10 cars. He scrapped 3 cars. How many cars does Tom have left?", 7.0),
        ("Tom had 10 jars. He shattered 3 jars. How many jars does Tom have left?", 7.0),
        ("Tom had 10 plates. He smashed 3 plates. How many plates does Tom have left?", 7.0),
        ("Tom had 10 bikes. He wrecked 3 bikes. How many bikes does Tom have left?", 7.0),
        ("Tom had 10 shirts. He ruined 3 shirts. How many shirts does Tom have left?", 7.0),
        ("Tom had 10 batteries. He exhausted 3 batteries. How many batteries does Tom have left?", 7.0),
        ("Tom had 10 watches. He pawned 3 watches. How many watches does Tom have left?", 7.0),
        # Holding preservation (neither +N nor -N)
        ("Tom had 10 coins. He polished 3 coins. How many coins does Tom have left?", 10.0),
        ("Tom had 10 boxes. He stacked 3 boxes. How many boxes does Tom have left?", 10.0),
        ("Tom had 10 books. He cataloged 3 books. How many books does Tom have left?", 10.0),
        ("Tom had 10 gifts. He unwrapped 3 gifts. How many gifts does Tom have left?", 10.0),
        ("Tom had 10 cards. He shuffled 3 cards. How many cards does Tom have left?", 10.0),
        ("Tom had 10 pages. He scanned 3 pages. How many pages does Tom have left?", 10.0),
        ("Tom had 10 cups. He rinsed 3 cups. How many cups does Tom have left?", 10.0),
        ("Tom had 10 pies. He refrigerated 3 pies. How many pies does Tom have left?", 10.0),
        ("Tom had 10 bags. He tagged 3 bags. How many bags does Tom have left?", 10.0),
        # Transfers, penalties, inbound source-debits & barter
        ("Tom had 100 dollars. Tom remitted 40 dollars to Mary. How many dollars does Tom have left?", 60.0),
        ("Tom had 10 coins. Tom bequeathed 4 coins to Mary. How many coins does Tom have left?", 6.0),
        ("Tom had 100 dollars. Tom compensated Mary 40 dollars. How many dollars does Tom have left?", 60.0),
        ("Tom had 100 dollars. Tom subsidized Mary 40 dollars. How many dollars does Tom have left?", 60.0),
        ("Tom had 10 paintings. Tom auctioned 4 paintings. How many paintings does Tom have left?", 6.0),
        ("Mary had 100 dollars. The judge penalized Mary 40 dollars. How many dollars does Mary have left?", 60.0),
        ("Mary had 100 dollars. Tom charged Mary 40 dollars. How many dollars does Mary have left?", 60.0),
        ("Mary had 100 dollars. Tom billed Mary 40 dollars. How many dollars does Mary have left?", 60.0),
        ("Mary had 10 coins. Tom confiscated 3 coins from Mary. How many coins does Mary have left?", 7.0),
        ("Mary had 100 dollars. Tom embezzled 30 dollars from Mary. How many dollars does Mary have left?", 70.0),
        ("Mary had 10 coins. Tom plundered 3 coins from Mary. How many coins does Mary have left?", 7.0),
        ("Mary had 10 coins. Tom seized 3 coins from Mary. How many coins does Mary have left?", 7.0),
        ("Tom had 10 apples. He bartered 3 apples for 2 pears. How many apples does Tom have left?", 7.0),
        ("Tom had 10 apples. He bartered 3 apples for 2 pears. How many pears does Tom have?", 2.0),
        # Containers & roles
        ("Each crate holds 8 pears. Tom has 4 crates. How many pears does Tom have?", 32.0),
        ("Each barrel holds 6 gallons of juice. Tom has 4 barrels. How many gallons of juice does Tom have?", 24.0),
    ],
)
def test_phase3_polarity_transfers_and_containers(curated_reg, text: str, expected: float) -> None:
    res = solve(text, curated_reg)
    assert res.answer.committed, f"Expected {expected} for {text!r}, got decline ({res.answer.reason})"
    assert abs(float(res.answer.value) - expected) < 1e-6


def test_phase3_logic_roles_and_lease_decline(curated_reg) -> None:
    r_logic = solve("Every surgeon is a physician. Mary is a surgeon. Is Mary a physician?", curated_reg)
    assert r_logic.answer.committed and str(r_logic.answer.value).casefold() == "yes"
    r_passive = solve("The sculpture was crafted by Mary. Who crafted the sculpture?", curated_reg)
    assert r_passive.answer.committed and str(r_passive.answer.value).casefold() == "mary"
    # Leasing must NOT establish ownership
    r_lease = solve("Tom leased 3 cars from Mary. How many cars does Tom own?", curated_reg)
    assert not r_lease.answer.committed
