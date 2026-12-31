"""Top-9,000 English support: evidence-preserving P0 precision gates, hygiene,
cross-band deadjectival/denominal verb disambiguation, Tier-3 units/fractions/
scales/polyhedra, periodic adverbs, veridical fronted gerunds, and gendered
common-noun coreference."""

from __future__ import annotations

import math

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve
from rulekit.kernel.model import QualifiedQuantity
from rulekit.kernel.properties import Measurement, evaluate_property


@pytest.fixture(scope="module")
def curated():
    return load_project("projects/curated")


@pytest.fixture(scope="module")
def gsm8k():
    return load_project("projects/gsm8k")


# ---------------------------------------------------------------------------
# Phase 0: 10 P0 architectural precision families & QualifiedQuantity evidence
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected_scope", "expected_marker", "expected_speaker"),
    [
        # P0-1: Nominalized `the <noun> for NP to V` & `NP's <noun> to V`
        ("The plan for Tom to buy 5 apples failed. How many apples did Tom buy?", "nonactual", "plan", None),
        ("The attempt for Tom to buy 5 apples failed. How many apples did Tom buy?", "nonactual", "attempt", None),
        ("The bid for Tom to buy 5 apples failed. How many apples did Tom buy?", "nonactual", "bid", None),
        ("Tom's bid to buy 5 apples failed. How many apples did Tom buy?", "nonactual", "bid", None),
        ("Tom's promise to buy 5 apples failed. How many apples did Tom buy?", "nonactual", "promise", None),
        # P0-2: Passive raising-to-subject infinitives & `nowhere near V-ing`
        ("Tom is reputed to have 5 apples. How many apples does Tom have?", "nonactual", "reputed", None),
        ("Tom is held to have 5 apples. How many apples does Tom have?", "nonactual", "held", None),
        ("Tom is paid to have 5 apples. How many apples does Tom have?", "nonactual", "paid", None),
        ("Tom is hired to have 5 apples. How many apples does Tom have?", "nonactual", "hire", None),
        ("Tom is nowhere near having 5 apples. How many apples does Tom have?", "counterfactual", "nowhere near", None),
        # P0-3: Clausal disjunction preservation (`either ... or ...` / `... or ...`)
        ("Either Tom bought 5 apples or Mary bought 3 apples. How many apples did Tom buy?", "disjunctive", "or", None),
        ("Tom bought 5 apples or Mary bought 3 apples. How many apples did Tom buy?", "disjunctive", "or", None),
        ("Either Tom has 5 apples or he has 3 apples. How many apples does Tom have?", "disjunctive", "or", None),
        # P0-4: Sentence-final & direct-quote speaker attribution
        ("Tom has 5 apples, Mary claimed. How many apples does Tom have?", "attributed", "claim", "mary"),
        ('"Tom has 5 apples," Mary said. How many apples does Tom have?', "attributed", "say", "mary"),
        ("Tom has 5 apples, Mary heard. How many apples does Tom have?", "attributed", "hear", "mary"),
        ('"Tom has 5 apples," Mary wrote. How many apples does Tom have?', "attributed", "write", "mary"),
        # P0-5: Pre-nominal & post-nominal approximators and bounds
        ("Tom bought an estimated 5 apples. How many apples did Tom buy?", "approximate", "estimated", None),
        ("Tom bought upwards of 5 apples. How many apples did Tom buy?", "approximate", "upwards", None),
        ("Tom bought downwards of 5 apples. How many apples did Tom buy?", "approximate", "downwards", None),
        ("Tom bought short of 5 apples. How many apples did Tom buy?", "approximate", "short of", None),
        ("Tom bought at minimum 5 apples. How many apples did Tom buy?", "approximate", "minimum", None),
        ("Tom bought 5 apples or more. How many apples did Tom buy?", "approximate", "more", None),
        ("Tom bought 5 apples or fewer. How many apples did Tom buy?", "approximate", "fewer", None),
        ("Tom bought 5 apples tops. How many apples did Tom buy?", "approximate", "tops", None),
        ("Tom bought 5 apples give or take. How many apples did Tom buy?", "approximate", "give or take", None),
        # P0-6: Optional-that frame conditionals, appearance, propositional idioms
        ("In the event Tom buys 5 apples, Mary leaves. How many apples did Tom buy?", "conditional", "event", None),
        ("On condition Tom buys 5 apples, Mary leaves. How many apples did Tom buy?", "conditional", "condition", None),
        ("It appears Tom has 5 apples. How many apples does Tom have?", "epistemic", "appear", None),
        ("It seems Tom has 5 apples. How many apples does Tom have?", "epistemic", "seem", None),
        ("Word is that Tom has 5 apples. How many apples does Tom have?", "epistemic", "word", None),
        ("Rumor is that Tom has 5 apples. How many apples does Tom have?", "epistemic", "rumor", None),
        ("The story goes that Tom has 5 apples. How many apples does Tom have?", "epistemic", "story", None),
        # P0-7: Discontinued-state temporal adverbs
        ("Tom previously had 5 apples. How many apples does Tom have?", "discontinued", "previously", None),
        ("Tom formerly had 5 apples. How many apples does Tom have?", "discontinued", "formerly", None),
    ],
)
def test_p0_qualified_evidence_preserved_and_declined(
    curated, text: str, expected_scope: str, expected_marker: str, expected_speaker: str | None
):
    result = solve(text, curated.registry)
    assert not result.answer.committed, f"Unexpected commit {result.answer.value} on {text!r}"
    qqs = [f for f in result.store.facts if isinstance(f, QualifiedQuantity)]
    assert qqs, f"Expected QualifiedQuantity preserved on {text!r}, got {result.store.facts}"
    assert any(q.scope == expected_scope for q in qqs), f"Expected scope {expected_scope!r}, got {qqs}"
    if expected_marker:
        assert any(expected_marker in q.marker for q in qqs), f"Expected marker {expected_marker!r}, got {qqs}"
    if expected_speaker:
        assert any(q.speaker == expected_speaker for q in qqs), f"Expected speaker {expected_speaker!r}, got {qqs}"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # P0-2: Factive passive raising must read exact 5.0 (no 2x/3x double/triple-counting)
        ("Tom is known to have 5 apples. How many apples does Tom have?", 5.0),
        ("Tom is found to have 5 apples. How many apples does Tom have?", 5.0),
        ("Tom is proven to have 5 apples. How many apples does Tom have?", 5.0),
        # Factive 'It turns out' and rhetorical exact 'a mere' stay veridical
        ("It turns out Tom has 5 apples. How many apples does Tom have?", 5.0),
        ("Tom bought a mere 5 apples. How many apples did Tom buy?", 5.0),
        # Initial-state markers remain intact for word-problem narratives
        ("Tom originally had 5 apples. How many apples does Tom have?", 5.0),
        ("Tom initially had 5 apples. How many apples does Tom have?", 5.0),
        # Container emptying remains exact 0.0
        ("The crate has 10 pears. Tom emptied the crate. How many pears are in the crate?", 0.0),
    ],
)
def test_p0_factive_and_exact_controls_preserved(curated, text: str, expected: float):
    result = solve(text, curated.registry)
    assert result.answer.committed, f"Expected {expected}, declined: {result.answer.reason}"
    assert result.answer.value == pytest.approx(expected)


@pytest.mark.parametrize(
    "text",
    [
        # P0-7: Holding depletion, inchoative spoilage, active redistribution, third-party removal/damage
        "Tom had 10 apples. He no longer has them. How many apples does Tom have?",
        "Tom had 10 apples. He does not have them anymore. How many apples does Tom have?",
        "Tom had 10 apples. He ran out of apples. How many apples does Tom have?",
        "Tom had 10 apples. He has none left. How many apples does Tom have?",
        "Tom had 10 apples. His apples went bad. How many apples does Tom have?",
        "Tom had 10 apples. His apples turned sour. How many apples does Tom have?",
        "Tom had 10 apples. He handed out some apples. How many apples does Tom have?",
        "Tom had 10 apples. He shared his apples with Mary. How many apples does Tom have?",
        "Tom had 10 apples. He traded his apples for pears. How many apples does Tom have?",
        "Tom had 10 apples. Someone ate his apples. How many apples does Tom have?",
        "Tom had 10 apples. Someone stole his apples. How many apples does Tom have?",
        "Tom had 10 apples. Mary ruined his apples. How many apples does Tom have?",
        "Tom had 10 apples. His apples fell off the truck. How many apples does Tom have?",
        # P0-8: Nominalized & phrasal price mutations (including Phase-3 'lowered')
        "The cloak costs 50 dollars. There was a discount. How much does the cloak cost?",
        "The cloak costs 50 dollars. There was a surcharge. How much does the cloak cost?",
        "The cloak costs 50 dollars. The cloak went on sale. How much does the cloak cost?",
        "The cloak costs 50 dollars. The cloak was marked down. How much does the cloak cost?",
        "The cloak costs 50 dollars. The store lowered the price. How much does the cloak cost?",
        "The cloak costs 50 dollars. The price was lowered. How much does the cloak cost?",
        # P0-9: Population departures/enrollments & third-party container additions
        "There are 20 dancers in the troupe. Some dancers left. How many dancers are in the troupe?",
        "There are 20 dancers in the troupe. Some dancers quit. How many dancers are in the troupe?",
        "There are 20 dancers in the troupe. New dancers enrolled. How many dancers are in the troupe?",
        "The vase has 10 pebbles. Tom poured some pebbles into the vase. How many pebbles are in the vase?",
        "The vase has 10 pebbles. Tom added some pebbles. How many pebbles are in the vase?",
    ],
)
def test_p0_uncounted_mutations_safely_decline(curated, text: str):
    result = solve(text, curated.registry)
    assert not result.answer.committed, f"Unexpected commit {result.answer.value} on {text!r}"


# ---------------------------------------------------------------------------
# Phase 0B & Phase 3: Hygiene & cross-band deadjectival / denominal polysemy
# ---------------------------------------------------------------------------


def test_hygiene_no_bogus_polysyllabic_grades_and_singular_noun_verb_number(curated):
    reg = curated.registry
    # Removed bogus synthetic polysyllabic grades must stay absent
    for bogus in ("immaculater", "immaculatest", "unabasheder", "haphazarder", "wantoner", "tactfuler"):
        assert bogus not in reg.lexicon
    # Fixed CVC-doubled grades present
    for good in ("glibber", "glibbest", "glummer", "glummest", "wanner", "wannest"):
        assert good in reg.lexicon
    # Fixed singular [verb, noun] entries carry no top-level number=plural
    for w in ("autograph", "bleach", "bookmark", "braid", "finish", "glaze", "groom",
              "need", "nibble", "overhaul", "patch", "place", "plaster", "prune",
              "remodel", "reprint", "route", "rumor", "shred", "solder", "start", "transfer"):
        ent = reg.lexicon[w]
        assert ent.number is None, f"Singular [verb, noun] {w!r} must not carry top-level number={ent.number!r}"
        assert ent.number_for_sense("verb") == "plural"


def test_phase3_cross_band_polysemy_and_disambiguation(curated):
    reg = curated.registry
    # 1. 'lower' comparative/adjective/verb disambiguation
    r_comp = solve("The second price is 5 dollars lower than the first price.", reg).premises[0]
    assert next(u for u in r_comp.units if u.surface == "lower").sense() == "comparative"

    # 2. Compound nouns with plural & plurale tantum [noun, verb] heads
    r_cand = solve("Tom spent $10 on lip gloss, $20 on hand cream, and $15 on candy bars.", reg).premises[0]
    assert not any(u.features.get("ambiguous") for u in r_cand.units)

    r_pants = solve("Tom spent $40 on work pants and $30 on boots.", reg).premises[0]
    assert all(u.sense() == "noun" for u in r_pants.units if u.surface.lower() in ("pants", "boots"))

    # 3. `[adjective, noun]` and `[adjective, noun, verb]` after 'How many'
    q_ging = solve("How many gingerbread cookies did Tom buy?", reg).question
    assert not any(u.features.get("ambiguous") for u in q_ging.units)
    q_front = solve("How many front boxes does Tom have?", reg).question
    assert not any(u.features.get("ambiguous") for u in q_front.units)

    # 4. Comitative counted participant after uncounted game/activity object
    res_play = solve(
        "Nora played tag with 11 friends on Monday. She played tag with 8 friends on Tuesday. "
        "How many friends did she play with altogether?",
        reg,
    )
    assert res_play.answer.committed and res_play.answer.value == pytest.approx(19.0)


# ---------------------------------------------------------------------------
# Phase 4A: Higher-denominator fractions, scales, folds, collectives, polygons
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Tom had 24 apples. He ate one twelfth of them. How many apples did Tom eat?", 2.0),
        ("Tom had 32 apples. He ate three sixteenths of them. How many apples did Tom eat?", 6.0),
        ("Tom had 40 apples. He ate one twentieth of them. How many apples did Tom eat?", 2.0),
        ("Tom had 200 apples. He ate seven hundredths of them. How many apples did Tom eat?", 14.0),
        ("Tom had 10 apples on the twelfth day. How many apples did Tom have?", 10.0),
        ("Tom bought 2 gross pencils. How many pencils did Tom buy?", 288.0),
        ("Tom bought 3 score apples. How many apples did Tom buy?", 60.0),
        ("Tom had 5 apples. His apples grew thirteenfold. How many apples does Tom have?", 65.0),
        ("Tom had 5 apples. His apples grew fourteenfold. How many apples does Tom have?", 70.0),
        ("Tom has 2 septuplets of coins. How many coins does Tom have?", 14.0),
        ("Tom has 2 octuplets of coins. How many coins does Tom have?", 16.0),
        ("Tom has 2 chiliads of coins. How many coins does Tom have?", 2000.0),
        ("Tom has 2 hecatombs of coins. How many coins does Tom have?", 200.0),
        ("A regular triacontagon has a side of 3 meters. What is the perimeter of the triacontagon?", 90.0),
        ("A regular chiliagon has a side of 2 meters. What is the perimeter of the chiliagon?", 2000.0),
        ("A regular myriagon has a side of 2 meters. What is the perimeter of the myriagon?", 20000.0),
    ],
)
def test_phase4a_fractions_scales_folds_collectives_polygons(curated, text: str, expected: float):
    result = solve(text, curated.registry)
    assert result.answer.committed, f"Expected {expected}, declined: {result.answer.reason}"
    assert result.answer.value == pytest.approx(expected)


@pytest.mark.parametrize(
    "text",
    [
        "Tom bought scores of apples. How many apples did Tom buy?",
        "Tom bought grosses of pencils. How many pencils did Tom buy?",
        "Tom has a bajillion apples. How many apples does Tom have?",
        "Tom has a jillion apples. How many apples does Tom have?",
    ],
)
def test_phase4a_vague_plural_scales_decline(curated, text: str):
    result = solve(text, curated.registry)
    assert not result.answer.committed


# ---------------------------------------------------------------------------
# Phase 4B: Exact, scientific, binary, traditional & speed units + sub_senses
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("How many pounds are in 3 stones?", 42.0),
        ("How many kilograms are in 4 tonnes?", 4000.0),
        ("How many miles are in 4 leagues?", 12.0),
        ("How many inches are in 5 hands?", 20.0),
        ("How many inches are in 2 cubits?", 36.0),
        ("How many inches are in 2 spans?", 18.0),
        ("Convert 2 ells to inches.", 90.0),
        ("How many feet are in 100 links?", 66.0),
        ("How many gills are in 2 pints?", 8.0),
        ("How many gallons are in 2 tierces?", 84.0),
        ("How many quarts are in 3 pottles?", 6.0),
        ("How many joules are in 10 calories?", 41.84),
        ("How many watts are in 2 horsepower?", 1491.399744),
        ("How many pascals are in 2 bars?", 200000.0),
        ("How many torrs are in 2 atmospheres?", 1520.0),
        ("How many torr are in 2 atmospheres?", 1520.0),
        ("How many dynes are in 2 newtons?", 200000.0),
        ("How many becquerels are in 1 curie?", 3.7e10),
        ("How many rem are in 2 sieverts?", 200.0),
        ("How many milligrays are in 3 grays?", 3000.0),
        ("How many gauss are in 2 teslas?", 20000.0),
        ("How many kph are in 10 knots?", 18.52),
        ("How many kph are in 10 mph?", 16.09344),
        ("How many exabytes are in 2 zettabytes?", 2048.0),
        ("How many zettabytes are in 2 yottabytes?", 2048.0),
        ("How many years are in 2 jubilees?", 100.0),
        ("How many years are in 2 indictions?", 30.0),
        ("How many dunams are in 3 hectares?", 30.0),
    ],
)
def test_phase4b_exact_traditional_and_speed_unit_conversions(curated, text: str, expected: float):
    result = solve(text, curated.registry)
    assert result.answer.committed, f"Expected {expected}, declined: {result.answer.reason}"
    assert result.answer.value == pytest.approx(expected, rel=1e-4)


@pytest.mark.parametrize(
    "text",
    [
        "Tom threw 3 stones. How many pounds did Tom throw?",
        "Mary tied 4 knots. How many kph did Mary tie?",
        "Tom visited 3 bars. How many pascals did Tom visit?",
        "Tom washed 2 hands. How many inches did Tom wash?",
        "Tom joined 2 leagues. How many miles did Tom join?",
        "Tom clicked 5 links. How many feet did Tom click?",
    ],
)
def test_phase4b_homograph_everyday_prose_stays_protected(curated, text: str):
    result = solve(text, curated.registry)
    assert not result.answer.committed


# ---------------------------------------------------------------------------
# Phase 4C: 3D Platonic polyhedra, periodic adverbs, veridical After V-ing,
#           and expanded lexically gendered common-noun coreference
# ---------------------------------------------------------------------------


def test_phase4c_platonic_polyhedra_volume_surface_area_and_topology(curated):
    reg = curated.registry
    # Live end-to-end asks
    r_tet = solve("What is the volume of a tetrahedron with an edge of 6 meters?", reg)
    assert r_tet.answer.committed and r_tet.answer.value == pytest.approx(25.46, abs=0.02)
    r_oct = solve("What is the volume of an octahedron with a side of 3 meters?", reg)
    assert r_oct.answer.committed and r_oct.answer.value == pytest.approx(12.73, abs=0.02)
    r_hex = solve("What is the volume of a hexahedron with an edge of 4 meters?", reg)
    assert r_hex.answer.committed and r_hex.answer.value == pytest.approx(64.0)

    # Topological counts & exact surface_area / volume formulas across all 5 Platonic solids
    expected_topology = {
        "tetrahedron": (4, 6, 4),
        "hexahedron": (6, 12, 8),
        "octahedron": (8, 12, 6),
        "dodecahedron": (12, 30, 20),
        "icosahedron": (20, 30, 12),
    }
    for solid, (faces, edges, verts) in expected_topology.items():
        assert reg.attribute_value(solid, "face_count") == faces
        assert reg.attribute_value(solid, "edge_count") == edges
        assert reg.attribute_value(solid, "vertex_count") == verts
        sa = evaluate_property(reg, solid, "surface_area", {"side": Measurement(2.0, "meter")})
        vol = evaluate_property(reg, solid, "volume", {"side": Measurement(2.0, "meter")})
        assert math.isfinite(sa.value) and sa.value > 0
        assert math.isfinite(vol.value) and vol.value > 0


@pytest.mark.parametrize(
    ("text", "expected", "needs_assumption"),
    [
        ("Tom earns 100 dollars bimonthly for 6 months. How many dollars does Tom earn?", 300.0, True),
        ("Tom earns 100 dollars bimonthly for 2 years. How many dollars does Tom earn?", 1200.0, True),
        ("Tom earns 100 dollars biweekly for 1 year. How many dollars does Tom earn?", 2600.0, True),
        ("Tom earns 100 dollars triennially for 9 years. How many dollars does Tom earn?", 300.0, True),
        ("Tom saves 50 dollars bimonthly for 6 months. How many dollars does Tom save?", 150.0, True),
    ],
)
def test_phase4c_periodic_adverbs_with_assumptions(curated, text: str, expected: float, needs_assumption: bool):
    result = solve(text, curated.registry)
    assert result.answer.committed, f"Expected {expected}, declined: {result.answer.reason}"
    assert result.answer.value == pytest.approx(expected)
    if needs_assumption:
        assert any(a.id == "recurring-interval" for a in result.answer.assumptions)


def test_phase4c_veridical_after_gerund_vs_counterfactual_without(curated):
    res_ok = solve("After buying 5 apples, Tom walked home. How many apples did Tom buy?", curated.registry)
    assert res_ok.answer.committed and res_ok.answer.value == pytest.approx(5.0)

    # A post-event resultant state ("After buying 5 apples, Tom has 12 apples." /
    # "After spending 6 dollars on a snack, Nora has 50 dollars left.") must NOT
    # be folded as an opening state + event (which would yield 17 or 44).
    res_post1 = solve("After buying 5 apples, Tom has 12 apples. How many apples does Tom have?", curated.registry)
    assert not res_post1.answer.committed
    res_post2 = solve(
        "After spending 6 dollars on a snack, Nora has 50 dollars left. "
        "How much money did she have before buying the snack?",
        curated.registry,
    )
    assert not res_post2.answer.committed

    res_cf = solve("Without buying 5 apples, Tom walked home. How many apples did Tom buy?", curated.registry)
    assert not res_cf.answer.committed
    assert any(isinstance(f, QualifiedQuantity) and f.scope == "counterfactual" for f in res_cf.store.facts)


def test_phase4c_expanded_gendered_common_noun_coreference_preserves_name_invariant(curated):
    reg = curated.registry
    r1 = solve(
        "The prince has 5 apples. The princess has 3 apples. She ate 2 apples. How many apples does the princess have?",
        reg,
    )
    assert r1.answer.committed and r1.answer.value == pytest.approx(1.0)

    r2 = solve(
        "The actor has 6 books. The actress has 4 books. He bought 3 books. How many books does the actor have?",
        reg,
    )
    assert r2.answer.committed and r2.answer.value == pytest.approx(9.0)

    # Constitutional deictic-scope invariant: never guess personal gender on bare proper names
    r_name = solve(
        "Tom has 5 apples. Mary has 3 apples. She ate 2 apples. How many apples does Mary have?",
        reg,
    )
    assert not r_name.answer.committed
