"""End-to-end Top-7000 English usages tests: P0 precision hardening,
speaker-qualified attributed claims, Band-7 lexicon hygiene, Tier-3 exact units,
collectives, multipliers, commerce, regular polygons, and defect partitions.

SYNTHETIC ONLY (constitution rule 3).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario, generate_candidate
from rulekit.kernel.engine import analyze, solve

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def curated():
    return load_project(ROOT / "projects/curated")


# ---------------------------------------------------------------------------
# 1. P0 Precision Hardening & Band-7 Safety Gates
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        # Passive preventative / object-control / raising
        "Tom was dissuaded from buying 5 apples. How many apples did Tom buy?",
        "Tom was forbidden to buy 5 apples. How many apples did Tom buy?",
        "Tom was ordered to buy 5 apples. How many apples did Tom buy?",
        "Tom was unlikely to buy 5 apples. How many apples did Tom buy?",
        # Adjectival non-actual infinitivals
        "Tom is eager to buy 5 apples. How many apples did Tom buy?",
        "Tom is reluctant to buy 5 apples. How many apples did Tom buy?",
        "Tom is supposed to buy 5 apples. How many apples did Tom buy?",
        "Tom is about to buy 5 apples. How many apples did Tom buy?",
        # Semi-modal 'had better' & prospective 'due to'
        "Tom had better buy 5 apples. How many apples did Tom buy?",
        "Tom is due to buy 5 apples. How many apples did Tom buy?",
        # Intervening-NP non-actual gerunds
        "Mary prevented Tom from buying 5 apples. How many apples did Tom buy?",
        "Mary opposed Tom buying 5 apples. How many apples did Tom buy?",
        # Extraposed clausal non-factive adjectives & 'Whether'
        "It is unlikely that Tom bought 5 apples. How many apples did Tom buy?",
        "It is possible that Tom bought 5 apples. How many apples did Tom buy?",
        "Whether Tom bought 5 apples is unclear. How many apples did Tom buy?",
        # Unsplit conditional subordinators & free-relative pronouns
        "Mary bought 3 apples albeit Tom bought 5 apples. How many apples did Tom buy?",
        "Tom left ere Mary bought 5 apples. How many apples did Mary buy?",
        "Afore Tom arrives, Mary buys 5 apples. How many apples did Mary buy?",
        "Whereso Tom goes, Mary buys 5 apples. How many apples did Mary buy?",
        "Whomsoever Tom meets buys 5 books. How many books did Tom buy?",
        "Whoever Tom meets buys 5 books. How many books did Tom buy?",
        "Whoso Tom meets buys 5 books. How many books did Tom buy?",
        # Uncounted mutations across stated consumers
        "The rope is 10 meters long. The rope stretched. How long is the rope?",
        "The pipe is 10 centimeters wide. The pipe dilated. How wide is the pipe?",
        "The square has a side of 5 meters. The square shrank. What is the perimeter of the square?",
        "The lamp uses 100 watts. The lamp degraded. How many watts does the lamp use?",
        "Tom's budget is 100 dollars. Tom's budget shrank. What is Tom's budget?",
        # Universal defect invalidation
        "Tom bought 10 apples. All of them are rotten. How many apples does Tom have?",
        "Tom bought 10 apples. All of Tom's apples are rotten. How many apples does Tom have?",
        # Band-7 epistemic / figurative / habitual adverbs & mutations
        "Tom apocryphally bought 5 apples. How many apples did Tom buy?",
        "Tom teasingly bought 5 apples. How many apples did Tom buy?",
        "Tom episodically bought 5 apples. How many apples did Tom buy?",
        "Tom had 10 shirts. Some shirts tore. How many shirts does Tom have?",
        "The tank held 10 liters of water. Water trickled from the tank. How many liters of water does the tank hold?",
        "Tom had 10 boards. Some boards are splintered. How many boards does Tom have?",
        "Tom had 10 books. Some books are mildewed. How many books does Tom have?",
        # Vague quantifiers & deliberate ambiguous-unit / geometry declines
        "Tom bought many apples. How many apples did Tom buy?",
        "Tom has a plethora of apples. How many apples does Tom have?",
        "Tom has a zillion apples. How many apples does Tom have?",
        "Convert 2 cubits to feet.",
        "Convert 2 ells to inches.",
        "Convert 2 jiffies to seconds.",
        "Convert 2 aeons to years.",
        "A rhomboid has a side of 5 meters. What is its perimeter?",
        "The coat costs 50 dollars. There is a 10 dollar undercharge. How much does the coat cost?",
        # Plain (unqualified) asks MUST decline speaker-attributed claims
        "Mary said that Tom has 5 apples. How many apples does Tom have?",
        "Mary said Tom has 5 apples. How many apples does Tom have?",
        "Mary stated that Tom bought 5 apples. How many apples did Tom buy?",
        "According to Mary, Tom has 5 apples. How many apples does Tom have?",
        "According to Mary, Tom bought 5 apples. How many apples did Tom buy?",
        "As Mary reported, Tom has 5 apples. How many apples does Tom have?",
        "Pace Mary, Tom has 6 apples. How many apples does Tom have?",
        # Speaker mismatch & conflicting speaker claims MUST decline
        "Mary said that Tom has 5 apples. According to Sam, how many apples does Tom have?",
        "Mary said that Tom has 5 apples. Mary said that Tom has 7 apples. According to Mary, how many apples does Tom have?",
    ],
)
def test_p0_precision_and_deliberate_declines(curated, text):
    res = solve(text, curated.registry)
    assert not res.answer.committed, (text, res.answer.value, res.answer.reason)


# ---------------------------------------------------------------------------
# 2. Speaker-Qualified Attributed Claims & Split-Ask Local Assumptions
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Mary said that Tom has 5 apples. According to Mary, how many apples does Tom have?", 5.0),
        ("Mary stated that Tom bought 5 apples. According to Mary, how many apples did Tom buy?", 5.0),
        ("According to Mary, Tom has 5 apples. According to Mary, how many apples does Tom have?", 5.0),
        ("According to Mary, Tom bought 5 apples. According to Mary, how many apples did Tom buy?", 5.0),
        ("As Mary reported, Tom has 5 apples. According to Mary, how many apples does Tom have?", 5.0),
        ("As Mary claimed, Tom bought 5 apples. According to Mary, how many apples did Tom buy?", 5.0),
        # Split-ask local assumption isolation & purpose-infinitive matrix preservation
        ("If a square has a side of 6 meters, what is its perimeter?", 24.0),
        ("If a regular tridecagon has a side of 4 meters, what is its perimeter?", 52.0),
        ("Tom ordered 5 pizzas to share with his friends. How many pizzas did Tom order?", 5.0),
        ("Hector had 5 apples. Hector bought 3 apples. How many apples does Hector have?", 8.0),
        ("Tom bought 10 gummy bears. He ate 3 gummy bears. How many gummy bears does Tom have?", 7.0),
    ],
)
def test_attributed_claims_and_split_ask_isolation(curated, text, expected):
    res = solve(text, curated.registry)
    assert res.answer.committed, (text, res.answer.reason)
    assert abs(float(res.answer.value) - expected) < 1e-6, (text, res.answer.value, expected)


# ---------------------------------------------------------------------------
# 3. Tier-3 Exact Units, Collectives, Multipliers, Commerce, Geometry & Partitions
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # IEC binary storage & nibble
        ("Convert 2 pebibytes to tebibytes.", 2048.0),
        ("Convert 2 exbibytes to pebibytes.", 2048.0),
        ("Convert 2 kibibits to bits.", 2048.0),
        ("Convert 2 mebibits to kibibits.", 2048.0),
        ("Convert 2 gibibits to mebibits.", 2048.0),
        ("Convert 2 tebibits to gibibits.", 2048.0),
        ("Convert 4 nibbles to bits.", 16.0),
        ("Convert 4 nibbles to bytes.", 2.0),
        # SI exact scales
        ("Convert 2 picoseconds to femtoseconds.", 2000.0),
        ("Convert 2 picometers to femtometers.", 2000.0),
        ("Convert 20 angstroms to nanometers.", 2.0),
        ("Convert 2 nanograms to picograms.", 2000.0),
        ("Convert 2 kilonewtons to newtons.", 2000.0),
        ("Convert 2 meganewtons to kilonewtons.", 2000.0),
        ("Convert 2 megapascals to kilopascals.", 2000.0),
        ("Convert 2 gigapascals to megapascals.", 2000.0),
        ("Convert 2 hectopascals to pascals.", 200.0),
        ("Convert 2 milliwatts to microwatts.", 2000.0),
        ("Convert 2 kilowatthours to joules.", 7200000.0),
        ("Convert 2 milliliters to microliters.", 2000.0),
        ("Convert 2 kiloliters to liters.", 2000.0),
        ("Convert 2 hectoliters to liters.", 200.0),
        ("Convert 2 decaliters to liters.", 20.0),
        ("Convert 2 microfarads to nanofarads.", 2000.0),
        ("Convert 2 henries to millihenries.", 2000.0),
        ("Convert 2 teslas to milliteslas.", 2000.0),
        ("Convert 2 moles to millimoles.", 2000.0),
        # Paper, land, angle, fixed-year time spans
        ("Convert 2 reams to sheets.", 1000.0),
        ("Convert 2 quires to sheets.", 48.0),
        ("Convert 8 roods to acres.", 2.0),
        ("Convert 2 degrees to arcminutes.", 120.0),
        ("Convert 2 arcminutes to arcseconds.", 120.0),
        ("Convert 100 gradians to degrees.", 90.0),
        ("Convert 2 quadrenniums to years.", 8.0),
        ("Convert 2 quinquenniums to years.", 10.0),
        ("Convert 2 decenniums to years.", 20.0),
        ("Convert 2 olympiads to years.", 8.0),
        ("Convert 2 sennights to days.", 14.0),
        # Multipliers, cadence, ordinals
        ("Tom had 10 apples. His apples increased fifteenfold. How many apples does Tom have?", 150.0),
        ("Tom had 10 apples. His apples increased sixteenfold. How many apples does Tom have?", 160.0),
        ("Tom had 10 coins. His coins increased trillionfold. How many coins does Tom have?", 1e13),
        ("Tom earns 100 dollars millennially for 2000 years. How many dollars does Tom earn?", 200.0),
        ("Tom bought 5 apples. Eighthly, Mary bought 3 apples. How many apples did they buy in total?", 8.0),
        ("Tom bought 5 apples. Ninthly, Mary bought 3 apples. How many apples did they buy in total?", 8.0),
        ("Tom bought 5 apples. Tenthly, Mary bought 3 apples. How many apples did they buy in total?", 8.0),
        # Band-7 collectives (including quire = 24)
        ("Tom has a monad of coins. How many coins does Tom have?", 1.0),
        ("The hall has a dyad of singers. How many singers does the hall have?", 2.0),
        ("The hall has a triad of singers. How many singers does the hall have?", 3.0),
        ("Tom has a pentad of coins. How many coins does Tom have?", 5.0),
        ("Tom bought a hexad of bowls. How many bowls did Tom buy?", 6.0),
        ("Tom bought a heptad of bowls. How many bowls did Tom buy?", 7.0),
        ("Tom bought an ennead of bowls. How many bowls did Tom buy?", 9.0),
        ("The hall has a twosome of singers. How many singers does the hall have?", 2.0),
        ("The hall has a threesome of singers. How many singers does the hall have?", 3.0),
        ("The hall has a foursome of singers. How many singers does the hall have?", 4.0),
        ("Tom bought a quire of sheets. How many sheets did Tom buy?", 24.0),
        ("Tom bought 2 quires of sheets. How many sheets did Tom buy?", 48.0),
        # Band-7 actions, seizure & commerce
        ("Tom had 10 sheep. Tom cloned 4 sheep. How many sheep does Tom have?", 14.0),
        ("Tom had 10 steaks. Tom braised 4 steaks. How many steaks does Tom have?", 10.0),
        ("Tom had 10 coins. Tom burnished 4 coins. How many coins does Tom have?", 10.0),
        ("Tom had 10 bottles. Tom corked 4 bottles. How many bottles does Tom have?", 10.0),
        ("Tom had 10 boxes. Tom crated 4 boxes. How many boxes does Tom have?", 10.0),
        ("Tom had 10 shirts. Tom customized 4 shirts. How many shirts does Tom have?", 10.0),
        ("Tom had 10 trucks. The army appropriated 3 trucks from Tom. How many trucks does Tom have?", 7.0),
        ("Tom had 100 dollars. Tom received a 20 dollar bursary. How many dollars does Tom have?", 120.0),
        ("Tom had 100 dollars. Tom received a 20 dollar annuity. How many dollars does Tom have?", 120.0),
        ("Tom had 100 dollars. Tom received a 20 dollar endowment. How many dollars does Tom have?", 120.0),
        ("Tom had 100 dollars. Tom received a 20 dollar handout. How many dollars does Tom have?", 120.0),
        ("Tom had 100 dollars. Tom paid a 20 dollar copayment. How many dollars does Tom have?", 80.0),
        ("Tom had 100 dollars. Tom paid a 20 dollar tribute. How many dollars does Tom have?", 80.0),
        ("Tom had 100 dollars. Tom paid a 20 dollar prepayment. How many dollars does Tom have?", 80.0),
        # Regular polygons (13..19, 100)
        ("A regular tridecagon has a side of 4 meters. What is the perimeter of the tridecagon?", 52.0),
        ("A regular tetradecagon has a side of 4 meters. What is the perimeter of the tetradecagon?", 56.0),
        ("A regular pentadecagon has a side of 4 meters. What is the perimeter of the pentadecagon?", 60.0),
        ("A regular hexadecagon has a side of 4 meters. What is the perimeter of the hexadecagon?", 64.0),
        ("A regular heptadecagon has a side of 4 meters. What is the perimeter of the heptadecagon?", 68.0),
        ("A regular octadecagon has a side of 4 meters. What is the perimeter of the octadecagon?", 72.0),
        ("A regular enneadecagon has a side of 4 meters. What is the perimeter of the enneadecagon?", 76.0),
        ("A regular hectogon has a side of 4 meters. What is the perimeter of the hectogon?", 400.0),
        # Defect partitions & positive complements
        ("Tom bought 10 plates. 3 of them are fractured. How many unbroken plates does Tom have?", 7.0),
        ("Tom bought 10 tires. 3 of them are punctured. How many intact tires does Tom have?", 7.0),
        ("Tom bought 10 coins. 3 of them are tarnished. How many untarnished coins does Tom have?", 7.0),
        ("Tom bought 10 apples. 3 of them are putrid. How many fresh apples does Tom have?", 7.0),
        ("Tom bought 10 shirts. 3 of them are tattered. How many unscathed shirts does Tom have?", 7.0),
        ("Tom bought 10 plates. 3 of them are scratched. How many unmarred plates does Tom have?", 7.0),
        ("Tom bought 10 shirts. 3 of them are stained. How many spotless shirts does Tom have?", 7.0),
    ],
)
def test_tier3_exact_usages(curated, text, expected):
    res = solve(text, curated.registry)
    assert res.answer.committed, (text, res.answer.reason)
    assert abs(float(res.answer.value) - expected) < 1e-6, (text, res.answer.value, expected)


# ---------------------------------------------------------------------------
# 4. Lexicon Hygiene, Non-Finite Participles & Clean Generation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Tom has the highest score.",
        "Tom is neater than Mary.",
        "Tom is quicker than Mary.",
        "Tom napped.",
        "Tom rolled the ball.",
        "Tom pressed the button.",
        "Tom sneezed, snored, snoozed, and snickered.",
        "Tom spoke anent the budget.",
        "The star has two duodecillion atoms.",
        "The value is one googolplex.",
    ],
)
def test_hygiene_and_band7_declaratives_parse_cleanly(curated, text):
    reading = analyze(text, curated.registry)
    unknowns = [d for d in reading.deficiencies() if "no information about the word" in d]
    assert not unknowns, (text, unknowns)


def test_irregular_past_participles_are_non_finite(curated):
    for word in ("forsaken", "forsworn", "browbeaten", "torn", "sewn", "shrunken"):
        entry = curated.registry.lexicon[word]
        assert entry.verb is not None and entry.verb.past_participle is True
        assert entry.verb.finite is False


def test_purchase_object_control_verb_still_licenses_nominal_direct_object(curated):
    reading = analyze("Tom ordered ground beef.", curated.registry)
    senses = [(u.surface, u.sense()) for u in reading.units]
    assert ("ordered", "verb") in senses
    assert ("ground beef", "noun") in senses


@pytest.mark.parametrize(
    "rule_id",
    [
        "arithmetic/attributed-event-claim",
        "arithmetic/according-to-possession-claim",
        "arithmetic/according-to-event-claim",
        "arithmetic/as-speaker-reported-possession-claim",
        "arithmetic/as-speaker-reported-event-claim",
    ],
)
def test_attributed_claim_rules_generate_cleanly(curated, rule_id):
    for seed in range(1, 4):
        cand = generate_candidate(curated, rule_id=rule_id, seed=seed)
        assert not cand.deficiencies, (rule_id, seed, cand.sentence, cand.deficiencies)
        assert not cand.collisions, (rule_id, seed, cand.sentence, cand.collisions)


@pytest.mark.parametrize(
    "ask_id",
    [
        "ask/according-to-how-many-entity",
        "ask/according-to-how-many-event",
    ],
)
def test_attributed_claim_asks_generate_cleanly(curated, ask_id):
    for seed in range(1, 4):
        cand = generate_ask_scenario(curated, ask_id=ask_id, seed=seed, scenario_mode="answerable")
        assert cand.answer["committed"], (ask_id, seed, cand.text, cand.answer)
