"""Top-8,000 English support: evidence-preserving P0 precision gates, cross-band
denominal verb disambiguation, reading capabilities, and Tier-3 units/scales."""

from __future__ import annotations

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve
from rulekit.kernel.model import BatchEvidence, QualifiedQuantity, Quantity


@pytest.fixture(scope="module")
def curated():
    return load_project("projects/curated")


@pytest.fixture(scope="module")
def gsm8k():
    return load_project("projects/gsm8k")


# ---------------------------------------------------------------------------
# Phase 0: 9 P0 architectural precision families & QualifiedQuantity evidence
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected_scope", "expected_marker", "expected_speaker"),
    [
        # P0-1: Non-actual & counterfactual infinitives
        ("Tom is too tired to carry 5 boxes. How many boxes did Tom carry?", "counterfactual", "too tired", None),
        ("Tom is yet to buy 5 books. How many books did Tom buy?", "nonactual", "yet", None),
        ("It is important for Tom to buy 5 books. How many books did Tom buy?", "nonactual", "important", None),
        ("It is hard for Tom to buy 5 books. How many books did Tom buy?", "nonactual", "hard", None),
        ("Mary pressed for Tom to buy 5 books. How many books did Tom buy?", "nonactual", "press", None),
        ("Tom is certain to have 5 apples. How many apples does Tom have?", "nonactual", "certain", None),
        ("Tom is sure to buy 5 books. How many books did Tom buy?", "nonactual", "sure", None),
        ("Tom is set to buy 5 books. How many books did Tom buy?", "nonactual", "set", None),
        ("Tom is disposed to buy 5 books. How many books did Tom buy?", "nonactual", "disposed", None),
        # P0-2: Clausal non-factive, zero-that, imperative assume, reporting that
        ("Assume Tom has 5 apples. How many apples does Tom have?", "conditional", "assume", None),
        ("It is possible Tom bought 5 books. How many books did Tom buy?", "epistemic", "possible", None),
        ("Mary wrote that Tom bought 5 books. How many books did Tom buy?", "attributed", "write", "mary"),
        ("Mary insisted that Tom buy 5 books. How many books did Tom buy?", "attributed", "insist", "mary"),
        # P0-3: Propositional noun-complement that-clauses
        ("The claim that Tom bought 5 books spread quickly. How many books did Tom buy?", "epistemic", "claim", None),
        ("There is a chance that Tom bought 5 books. How many books did Tom buy?", "epistemic", "chance", None),
        ("The rumor that Tom has 6 apples spread fast. How many apples does Tom have?", "epistemic", "rumor", None),
        # P0-4: Prepositional & phrasal counterfactual gerunds (fronted & post-verbal)
        ("Without buying 5 books, Tom went home. How many books did Tom buy?", "counterfactual", "without", None),
        ("Tom went home without buying 5 books. How many books did Tom buy?", "counterfactual", "without", None),
        ("Instead of buying 5 books, Tom went home. How many books did Tom buy?", "counterfactual", "instead of", None),
        ("Rather than buying 5 books, Tom went home. How many books did Tom buy?", "counterfactual", "rather than", None),
        ("Tom was opposed to buying 5 books. How many books did Tom buy?", "counterfactual", "opposed to", None),
        # P0-5: Evidential speaker-perspective PPs & structural conditionals
        ("In Mary's opinion, Tom has 6 apples. How many apples does Tom have?", "attributed", "opinion", "mary"),
        ("As long as Tom buys 5 books, Mary is happy. How many books did Tom buy?", "conditional", "as long as", None),
        ("Tom acts as though he bought 5 books. How many books did Tom buy?", "counterfactual", "as though", None),
        ("In case Tom buys 5 books, Mary will wait. How many books did Tom buy?", "conditional", "in case", None),
        ("In the event that Tom buys 5 books, Mary will wait. How many books did Tom buy?", "conditional", "in the event that", None),
        ("On condition that Tom buys 5 books, Mary will wait. How many books did Tom buy?", "conditional", "on condition that", None),
        ("Seeing that Tom bought 5 books, Mary left. How many books did Tom buy?", "conditional", "seeing", None),
        ("Granting that Tom bought 5 books, Mary left. How many books did Tom buy?", "conditional", "granting", None),
        # Band-8 safety categories & denominal reporting/non-actual verbs
        ("Tom defaulted on paying 50 dollars. How many dollars did Tom pay?", "nonactual", "default", None),
        ("The port embargoed Tom from shipping 20 crates. How many crates did Tom ship?", "counterfactual", "embargo", None),
        ("Mary texted that Tom has 6 apples. How many apples does Tom have?", "attributed", "text", "mary"),
        ("Mary emailed that Tom bought 5 books. How many books did Tom buy?", "attributed", "email", "mary"),
        ("Mary joked that Tom has 6 apples. How many apples does Tom have?", "attributed", "joke", "mary"),
        ("Perchance Tom bought 5 books. How many books did Tom buy?", "epistemic", "perchance", None),
    ],
)
def test_qualified_propositions_preserve_evidence_and_decline_with_proof(
    curated, text, expected_scope, expected_marker, expected_speaker
):
    res = solve(text, curated.registry)
    assert not res.answer.committed, (text, res.answer)
    assert not res.store.by_kind(Quantity), (text, res.store.facts)
    qqs = res.store.by_kind(QualifiedQuantity)
    assert qqs, (text, res.store.facts)
    qq = qqs[0]
    assert qq.scope == expected_scope, (text, qq)
    assert qq.marker == expected_marker, (text, qq)
    if expected_speaker is not None:
        assert qq.speaker == expected_speaker, (text, qq)
    assert res.answer.proof is not None, (text, res.answer)
    assert any(qq in step.evidence for step in res.answer.proof.steps), (text, res.answer.proof)


def test_attributed_claim_rule_preserves_band8_verb_evidence(curated):
    res = solve(
        "Mary asseverated that Tom bought 5 books. How many books did Tom buy?",
        curated.registry,
    )
    assert not res.answer.committed, res.answer
    assert not res.store.by_kind(Quantity), res.store.facts
    claims = [b for b in res.store.by_kind(BatchEvidence) if b.kind == "attributed-claim"]
    assert claims, res.store.facts
    assert claims[0].marker == "asseverate"
    assert claims[0].container == "mary"
    assert claims[0].entity == "tom"
    assert claims[0].value == pytest.approx(5.0)


@pytest.mark.parametrize(
    "text",
    [
        # P0-6: Passive removal & acquisition holding invalidations
        "Tom has 10 apples. His apples were stolen. How many apples does Tom have?",
        "Tom has 10 apples. The apples were stolen. How many apples does Tom have?",
        "Tom has 10 apples. Some apples were stolen. How many apples does Tom have?",
        "Tom has 10 apples. Some apples were filched. How many apples does Tom have?",
        "Tom has 10 apples. Some apples were purloined. How many apples does Tom have?",
        "Tom has 10 apples. Some apples were collected. How many apples does Tom have?",
        # P0-7: Partitive pronoun defects/passives & outbound vague transfers
        "Tom has 10 apples. Some of them are rotten. How many apples does Tom have?",
        "Tom has 10 apples. Most of them are rotten. How many apples does Tom have?",
        "Tom has 10 apples. Several of them were stolen. How many apples does Tom have?",
        "Tom has 10 apples. Tom sold some of his apples. How many apples does Tom have?",
        "Tom has 10 apples. Mary stole some apples from Tom. How many apples does Tom have?",
        "Tom has 10 apples. Mary borrowed several apples from Tom. How many apples does Tom have?",
        "Tom has 10 apples. Mary stole several of Tom's apples. How many apples does Tom have?",
        "Tom has 10 apples. Mary stole his apples. How many apples does Tom have?",
        # P0-8: Upper-bound particle, 3-token equative bounds, bare plural scales
        "Tom has up to 5 apples. How many apples does Tom have?",
        "Tom bought up to 5 apples. How many apples did Tom buy?",
        "Tom has as many as 5 apples. How many apples does Tom have?",
        "Tom has as few as 5 apples. How many apples does Tom have?",
        "Tom has 10 apples. Tom lost dozens of apples. How many apples does Tom have?",
        "Tom has 10 apples. Tom lost scores of apples. How many apples does Tom have?",
        "Tom has 10 apples. Tom lost hundreds of apples. How many apples does Tom have?",
        "Tom has 10 apples. Tom lost thousands of apples. How many apples does Tom have?",
        # P0-9: Consumer metric mutations (stated-axis & geometry) & denominal damage/arrival
        "A rope is 10 meters long. The rope's length shrank. How long is the rope?",
        "A circle has a radius of 7 meters. Its radius grew. What is the circle's area?",
        "Tom has 10 mugs. His mugs chipped. How many mugs does Tom have?",
        "Tom has 10 birds. Birds flocked to the yard. How many birds does Tom have?",
        "Tom has 10 birds. More birds flocked in. How many birds does Tom have?",
        "Tom has 20 dollars. His balance quartered. How many dollars does Tom have?",
    ],
)
def test_holding_invalidations_bounds_and_metric_mutations_decline(curated, text):
    res = solve(text, curated.registry)
    assert not res.answer.committed, (text, res.answer, res.store.facts)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Veridical controls (reporting_that_verb does not disturb direct objects; exact scales work)
        ("Mary wrote 5 notes. How many notes did Mary write?", 5.0),
        ("Tom bought 2 dozen apples. How many apples did Tom buy?", 24.0),
        ("Tom has 10 apples. How many apples does Tom have?", 10.0),
        # Phase 3: Plural noun vs. 3sg verb disambiguation across newly verbalized concrete nouns
        ("Tom bought 12 glass bottles. How many bottles did Tom buy?", 12.0),
        ("Tom has 26 bottle caps. How many bottle caps does Tom have?", 26.0),
        ("Tom baked 40 chocolate chip cookies. How many cookies did Tom bake?", 40.0),
        ("Tom bought 6 sacks. How many sacks did Tom buy?", 6.0),
        ("Tom has 3 ducks. How many ducks does Tom have?", 3.0),
        ("The pool is 25 meters long. How long is the pool?", 25.0),
        # Phase 4A: New denominal verb capabilities
        ("Tom cycled 4 miles and kayaked 3 miles. How many miles did Tom travel?", 7.0),
        ("Tom commuted 10 miles. How many miles did Tom commute?", 10.0),
        ("The object cycled 36 meters in 3 seconds. What was the speed of the object?", 12.0),
        ("The object cycles 36 meters in 3 seconds. What is the speed of the object?", 12.0),
        ("The car commuted 36 meters in 3 seconds. What was the speed of the car?", 12.0),
        ("Tom had 12 envelopes. He stamped 5 envelopes. How many envelopes does Tom have?", 12.0),
        ("Tom stamped 5 envelopes. How many envelopes did Tom stamp?", 5.0),
        ("Tom bottled 12 liters of juice. How many liters did Tom bottle?", 12.0),
        ("Tom sacked 30 apples. How many apples did Tom sack?", 30.0),
        ("Tom had 10 apples. He waxed 4 apples. How many apples does Tom have?", 10.0),
        ("Tom had 20 stamps. He quartered his stamps. How many stamps does Tom have?", 5.0),
        ("Tom had 100 dollars. Mary surcharged Tom 25 dollars. How many dollars does Tom have?", 75.0),
        # Proper-name homograph preservation on Band-8 names
        ("Rod bought 5 apples. How many apples did Rod buy?", 5.0),
        ("Earl bought 7 pears. How many pears did Earl buy?", 7.0),
        ("Dahlia bought 6 books. How many books did Dahlia buy?", 6.0),
        ("Gem bought 4 coins. How many coins did Gem buy?", 4.0),
    ],
)
def test_veridical_controls_disambiguation_and_denominal_capabilities(curated, text, expected):
    res = solve(text, curated.registry)
    assert res.answer.committed, (text, res.answer, list(res.deficiencies()))
    assert res.answer.value == pytest.approx(expected), (text, res.answer)


def test_coordination_symmetry_with_proper_name_does_not_misread_noun_as_verb(curated):
    # "Bridge and Sarah have 4 dollars..." must keep Bridge nominal, never an imperative verb.
    res = solve(
        "Bridge and Sarah have 4 dollars between them. How many dollars does Sarah have?",
        curated.registry,
    )
    assert not res.answer.committed, (res.answer, res.store.facts)
    assert res.premises[0].units[0].sense() != "verb"


# ---------------------------------------------------------------------------
# Phase 4B: Tier-3 exact units, traditional units + conventions + sub-senses,
# collectives, fold multipliers, scales, and icosagon
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected", "expected_assumption"),
    [
        # Exact SI / IEC / electrical / energy / calendar spans
        ("How many attometers are in 2 femtometers?", 2000.0, None),
        ("How many zeptometers are in 3 attometers?", 3000.0, None),
        ("How many kilometers are in 2 megameters?", 2000.0, None),
        ("How many megameters are in 4 gigameters?", 4000.0, None),
        ("How many attoseconds are in 5 femtoseconds?", 5000.0, None),
        ("How many zeptoseconds are in 2 attoseconds?", 2000.0, None),
        ("How many grams are in 4 decagrams?", 40.0, None),
        ("How many megagrams are in 3 gigagrams?", 3000.0, None),
        ("How many kiloliters are in 2 megaliters?", 2000.0, None),
        ("How many megaliters are in 5 gigaliters?", 5000.0, None),
        ("How many gigajoules are in 2 terajoules?", 2000.0, None),
        ("How many joules are in 2 watthours?", 7200.0, None),
        ("How many kilowatthours are in 3 megawatthours?", 3000.0, None),
        ("How many megawatthours are in 2 gigawatthours?", 2000.0, None),
        ("How many milliamperes are in 2 amperes?", 2000.0, None),
        ("How many microamperes are in 3 milliamperes?", 3000.0, None),
        ("How many amperes are in 4 kiloamperes?", 4000.0, None),
        ("How many kilohms are in 2 megaohms?", 2000.0, None),
        ("How many milliohms are in 5 ohms?", 5000.0, None),
        ("How many exbibytes are in 2 zebibytes?", 2048.0, "storage-binary"),
        ("How many zebibytes are in 2 yobibytes?", 2048.0, "storage-binary"),
        ("How many tebibits are in 2 pebibits?", 2048.0, "storage-binary"),
        ("How many pebibits are in 2 exbibits?", 2048.0, "storage-binary"),
        ("How many terabits are in 2 petabits?", 2048.0, "storage-binary"),
        ("How many petabits are in 2 exabits?", 2048.0, "storage-binary"),
        ("How many years are in 2 sexennia?", 12.0, None),
        ("How many years are in 3 septennia?", 21.0, None),
        ("How many years are in 2 octennia?", 16.0, None),
        ("How many years are in 2 novennia?", 18.0, None),
        # Traditional units with pack-declared convention assumptions
        ("How many feet are in 2 rods?", 33.0, "survey-rod"),
        ("How many feet are in 2 chains?", 132.0, "gunter-chain"),
        ("How many feet are in 2 perches?", 33.0, "survey-perch"),
        ("How many grains are in 3 scruples?", 60.0, "apothecary-scruple"),
        ("How many gallons are in 2 hogsheads?", 126.0, "us-wine-hogshead"),
        ("How many firkins are in 3 kilderkins?", 6.0, "imperial-beer-kilderkin"),
        ("How many pounds is 2 slugs?", 64.3480971128, "standard-slug"),
        ("How many liters are in 2 cords?", 7249.112727552, "firewood-cord"),
        # Collectives, fold multipliers, and regular icosagon
        ("Tom bought a fivesome of apples. How many apples did Tom buy?", 5.0, None),
        ("Tom bought 2 ogdoads of books. How many books did Tom buy?", 16.0, None),
        ("Tom bought a decad of books. How many books did Tom buy?", 10.0, None),
        ("Tom had 2 stamps. His stamps increased seventeenfold. How many stamps does Tom have?", 34.0, None),
        ("A regular icosagon has sides of 5 meters. What is its perimeter?", 100.0, None),
    ],
)
def test_tier3_units_traditional_conventions_collectives_and_shapes(
    curated, text, expected, expected_assumption
):
    res = solve(text, curated.registry)
    assert res.answer.committed, (text, res.answer, list(res.deficiencies()))
    assert res.answer.value == pytest.approx(expected), (text, res.answer)
    if expected_assumption is not None:
        assump_ids = [a.id for a in res.answer.assumptions]
        assert expected_assumption in assump_ids, (text, assump_ids)


@pytest.mark.parametrize(
    "text",
    [
        "Tom has 4 rods. How many feet does Tom have?",
        "Tom caught 2 perch. How many feet did Tom catch?",
        "Tom has 3 slugs. How many pounds does Tom have?",
        "Tom has 5 cords. How many liters does Tom have?",
        "Tom has 2 chains. How many feet does Tom have?",
    ],
)
def test_traditional_unit_homographs_decline_unrequested_narrative_conversion(curated, text):
    res = solve(text, curated.registry)
    assert not res.answer.committed, (text, res.answer)


def test_cross_pack_promotions_available_in_gsm8k_and_hygiene_plurals_linked(gsm8k):
    reg = gsm8k.registry
    for promoted in (
        "velocity", "glucose", "oxygen", "methane", "ethane",
        "sophist", "isothermally", "xor", "chance", "cycle", "date", "format",
    ):
        assert promoted in reg.lexicon, f"{promoted!r} should be in core-english"
    for pl, sg in (
        ("classrooms", "classroom"),
        ("pancakes", "pancake"),
        ("portraits", "portrait"),
        ("double-flips", "double-flip"),
        ("creams", "cream"),
    ):
        assert reg.plural_to_singular.get(pl) == sg, (pl, reg.plural_to_singular.get(pl))
    assert "raining" in reg.lexicon
    for scale in ("sexdecillion", "septendecillion", "octodecillion", "novemdecillion", "vigintillion", "centillion"):
        assert scale in reg.scales
    assert reg.numbers.get("naught") == 0
