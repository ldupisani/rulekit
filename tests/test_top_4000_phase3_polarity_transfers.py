"""Phase 3 tests: polarity, holding preservation, transfers, extraction, overpayment, and discourse."""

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
    "text,expected",
    [
        # Acquire / Produce
        ("Tom had 10 songs. Tom composed 4 songs. How many songs does Tom have?", 14.0),
        ("The club had 10 volunteers. The club enlisted 4 volunteers. How many volunteers does the club have?", 14.0),
        ("Tom had 10 gems. Tom extracted 4 gems. How many gems does Tom have?", 14.0),
        ("Tom had 10 votes. Tom garnered 4 votes. How many votes does Tom have?", 14.0),
        ("Tom had 10 diamonds. Tom mined 4 diamonds. How many diamonds does Tom have?", 14.0),
        ("Tom had 10 flowers. Tom plucked 4 flowers. How many flowers does Tom have?", 14.0),
        ("Tom had 10 books. Tom reclaimed 4 books. How many books does Tom have?", 14.0),
        ("Tom had 10 points. Tom regained 4 points. How many points does Tom have?", 14.0),
        ("Tom had 10 bottles. Tom replenished 4 bottles. How many bottles does Tom have?", 14.0),
        ("Tom had 10 parts. Tom scavenged 4 parts. How many parts does Tom have?", 14.0),
        ("Tom had 10 shells. Tom scooped 4 shells. How many shells does Tom have?", 14.0),
        ("Tom had 10 coins. Tom snatched 4 coins. How many coins does Tom have?", 14.0),
        ("Tom had 10 compounds. Tom synthesized 4 compounds. How many compounds does Tom have?", 14.0),
        ("Tom had 10 coins. Tom unearthed 4 coins. How many coins does Tom have?", 14.0),
        # Lose / Consume
        ("Tom had 10 cans. Tom crushed 3 cans. How many cans does Tom have?", 7.0),
        ("The town had 10 sheds. The town demolished 3 sheds. How many sheds does the town have?", 7.0),
        ("Tom had 10 desks. Tom dismantled 3 desks. How many desks does Tom have?", 7.0),
        ("The clinic had 10 pills. The clinic dispensed 3 pills. How many pills does the clinic have?", 7.0),
        ("Tom had 10 tablets. Tom dissolved 3 tablets. How many tablets does Tom have?", 7.0),
        ("Tom had 10 pills. Tom flushed 3 pills. How many pills does Tom have?", 7.0),
        ("Tom had 10 cookies. Tom gobbled 3 cookies. How many cookies does Tom have?", 7.0),
        ("Tom had 10 bottles. Tom guzzled 3 bottles. How many bottles does Tom have?", 7.0),
        ("Tom had 10 boxes. Tom incinerated 3 boxes. How many boxes does Tom have?", 7.0),
        ("The ship had 10 crates. The ship jettisoned 3 crates. How many crates does the ship have?", 7.0),
        ("Tom had 10 crackers. Tom munched 3 crackers. How many crackers does Tom have?", 7.0),
        ("Tom had 10 cookies. Tom nibbled 3 cookies. How many cookies does Tom have?", 7.0),
        ("Tom had 10 targets. Tom obliterated 3 targets. How many targets does Tom have?", 7.0),
        ("Tom had 10 wires. Tom snipped 3 wires. How many wires does Tom have?", 7.0),
        ("Tom had 10 pills. Tom swallowed 3 pills. How many pills does Tom have?", 7.0),
        ("Tom had 10 blocks. Tom toppled 3 blocks. How many blocks does Tom have?", 7.0),
        ("Tom had 10 cookies. Tom chewed 3 cookies. How many cookies does Tom have?", 7.0),
        # Holding-preserving
        ("Tom has 10 books. Tom arranged 4 books. How many books does Tom have?", 10.0),
        ("Tom has 10 files. Tom archived 4 files. How many files does Tom have?", 10.0),
        ("Tom has 10 books. Tom categorized 4 books. How many books does Tom have?", 10.0),
        ("Tom has 10 paintings. Tom exhibited 4 paintings. How many paintings does Tom have?", 10.0),
        ("Mira has 10 photos. Mira framed 4 photos. How many photos does Mira have?", 10.0),
        ("Tom has 10 books. Tom indexed 4 books. How many books does Tom have?", 10.0),
        ("Tom has 10 shirts. Tom mended 4 shirts. How many shirts does Tom have?", 10.0),
        ("Tom has 10 apples. Tom peeled 4 apples. How many apples does Tom have?", 10.0),
        ("Tom has 10 jars. Tom preserved 4 jars. How many jars does Tom have?", 10.0),
        ("Tom has 10 pages. Tom proofread 4 pages. How many pages does Tom have?", 10.0),
        ("Tom has 10 chairs. Tom rearranged 4 chairs. How many chairs does Tom have?", 10.0),
        ("Tom has 10 boxes. Tom repacked 4 boxes. How many boxes does Tom have?", 10.0),
        ("Tom has 10 chairs. Tom restored 4 chairs. How many chairs does Tom have?", 10.0),
        ("Tom has 10 envelopes. Tom sealed 4 envelopes. How many envelopes does Tom have?", 10.0),
        ("Tom has 10 books. Tom shelved 4 books. How many books does Tom have?", 10.0),
        ("Tom has 10 pages. Tom stapled 4 pages. How many pages does Tom have?", 10.0),
        ("Tom has 10 bags. Tom stowed 4 bags. How many bags does Tom have?", 10.0),
        ("Tom has 10 bushes. Tom trimmed 4 bushes. How many bushes does Tom have?", 10.0),
        # Transfers, debits, fines, deprivation, extraction, overpayment
        ("Tom had 10 books. Tom allotted 4 books to Mary. How many books does Tom have?", 6.0),
        ("Tom had 10 books. Tom allotted 4 books to Mary. How many books does Mary have?", 4.0),
        ("Tom had 10 coins. Tom bestowed 4 coins on Mary. How many coins does Tom have?", 6.0),
        ("Tom had 10 coins. Tom bestowed 4 coins on Mary. How many coins does Mary have?", 4.0),
        ("Tom had 100 dollars. The bank debited 15 dollars from Tom. How many dollars does Tom have?", 85.0),
        ("Tom had 100 dollars. Tom disbursed 20 dollars to Mary. How many dollars does Tom have?", 80.0),
        ("Tom had 50 dollars. Tom prepaid 20 dollars. How many dollars does Tom have?", 30.0),
        ("Tom had 100 dollars. The judge fined Tom 15 dollars. How many dollars does Tom have?", 85.0),
        ("Tom had 10 books. Mary deprived Tom of 3 books. How many books does Tom have?", 7.0),
        ("The tank held 10 liters of water. Tom siphoned 3 liters from the tank. How many liters of water does the tank hold?", 7.0),
        ("A shirt costs 50 dollars. Tom overpaid 5 dollars. How much did Tom pay?", 55.0),
        # Discourse framing
        ("Following the sale, Tom bought 5 books. How many books did Tom buy?", 5.0),
        ("Tom had 5 apples, whereupon he bought 3 apples. How many apples does Tom have?", 8.0),
        ("Tom had 5 apples. Subsequently, Tom bought 3 apples. How many apples does Tom have?", 8.0),
        ("Tom had 5 apples. Thereupon, Tom bought 3 apples. How many apples does Tom have?", 8.0),
    ],
)
def test_phase3_polarity_transfers_and_discourse_solve(curated, text, expected):
    res = solve(text, curated.registry)
    assert res.answer.committed and res.answer.value == expected, (text, res.answer)


@pytest.mark.parametrize(
    "text",
    [
        "Tom overpaid 5 dollars. How much did Tom pay?",
        "The shirt cost 50 dollars. Mary overpaid 5 dollars. How much did Tom pay?",
        "Tom siphoned 3 liters from the tank. How many liters of water does the tank hold?",
    ],
)
def test_phase3_decline_boundaries(curated, text):
    res = solve(text, curated.registry)
    assert not res.answer.committed, (text, res.answer)


@pytest.mark.parametrize(
    "rule_id",
    [
        "arithmetic/transfer-prepositional-on",
        "arithmetic/deprive-entity-of-items",
        "arithmetic/measured-content-removal-bare",
        "arithmetic/stated-overpayment",
    ],
)
def test_phase3_new_rules_generate_cleanly(curated, rule_id):
    for seed in (1, 3, 7):
        gen = generate_candidate(curated, rule_id=rule_id, seed=seed)
        assert gen.target_status == "matched", (rule_id, seed, gen)
