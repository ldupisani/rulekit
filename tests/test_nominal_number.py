"""Shared noun forms carry grammatical number only inside their evidence scope."""

import json
from pathlib import Path
import subprocess

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario
from rulekit.kernel.engine import analyze, solve
from rulekit.kernel.model import Atom
from rulekit.kernel.reference_bindings import referent_number
from rulekit.server.api import TraceBody, trace_project


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/curated"))


@pytest.fixture(scope="module")
def reg(project):
    return project.registry


def head(reading, lemma):
    return next(u for u in reading.units if u.features.get("lemma") == lemma)


@pytest.mark.parametrize("predicate, article, noun", [
    ("plumbers", "a", "plumber"), ("mammals", "a", "mammal"),
    ("monkeys", "a", "monkey"), ("birds", "a", "bird"), ("sheep", "a", "sheep"),
    ("fish", "a", "fish"), ("elk", "an", "elk"), ("haiku", "a", "haiku"),
])
def test_membership_preserves_the_proof_and_polarity(reg, predicate, article, noun):
    body = f"people are {predicate}. Mira is a person. Is Mira {article} {noun}?"
    for quantifier, expected in [("All", "yes"), ("No", "no")]:
        result = solve(f"{quantifier} {body}", reg)
        assert result.value == expected
        assert head(result.question, noun).features["number"] == "singular"
        assert result.matched_ask(reg)[0].id == "ask/is-membership"
        assert any(f.entity == "mira" and f.pred == noun and f.polarity == (expected == "yes")
                   and f.provenance.source == "synth/universal-instantiation"
                   for f in result.store.by_kind(Atom))
    assert solve(f"Mira is a person. Is Mira {article} {noun}?", reg).value == "undetermined"


@pytest.mark.parametrize("phrase", [
    "the fish", "fish", "two fish", "a bird", "a hertz", "a litter", "a black fish",
])
def test_membership_requires_the_requested_qualified_class(reg, phrase):
    result = solve(f"Mira is a fish. Is Mira {phrase}?", reg)
    assert result.value in (None, "undetermined")


@pytest.mark.parametrize("surface, expected", [
    ("sheep", None), ("the sheep", None), ("the black sheep", None),
    ("a sheep", "singular"), ("a black sheep", "singular"),
    ("one sheep", "singular"), ("1 sheep", "singular"), ("zero sheep", "plural"),
    ("5 sheep", "plural"), ("3 black sheep", "plural"),
    ("every sheep", "singular"), ("each sheep", "singular"),
    ("this sheep", "singular"), ("that sheep", "singular"),
    ("these sheep", "plural"), ("those sheep", "plural"),
    ("both sheep", "plural"), ("all sheep", "plural"), ("all the sheep", "plural"),
    ("several sheep", "plural"), ("many sheep", "plural"), ("a few sheep", "plural"),
    ("The sheep is white.", "singular"), ("The sheep are white.", "plural"),
    ("Is the sheep white?", "singular"), ("Are the sheep white?", "plural"),
    ("The sheep slept.", None), ("Mira knows that sheep slept.", None),
])
def test_number_is_occurrence_local(reg, surface, expected):
    unit = head(analyze(surface, reg), "sheep")
    assert set(unit.features["number_options"]) == {"singular", "plural"}
    assert unit.features["number"] == expected
    assert not unit.features["number_conflict"]
    if surface == "a sheep":
        assert "value" not in unit.features


@pytest.mark.parametrize("surface, expected", [
    ("The fish swim.", "plural"), ("The fish swims.", "singular"),
    ("The fish does swim.", "singular"), ("Do the fish swim?", "plural"),
    ("The fish will swim.", None), ("The fish did swim.", None),
    ("The fish swam.", None), ("A school of fish is large.", None),
    ("A bird and a fish swim.", "singular"), ("The birds and the fish swim.", None),
    ("Mira bought fish.", None), ("All people are fish.", None),
])
def test_agreement_is_finite_and_subject_scoped(reg, surface, expected):
    noun = head(analyze(surface, reg), "fish")
    assert noun.features["number"] == expected
    assert not noun.features["number_conflict"]


def test_shared_head_and_mass_boundaries(reg):
    tank = head(analyze("A fish tank is large.", reg), "tank")
    assert "number_options" not in tank.features
    assert head(analyze("Salmon is food.", reg), "salmon").features["sub_sense"] == "food"
    assert head(analyze("Salmon swim.", reg), "salmon").features["sub_sense"] == "animal"
    assert head(analyze("A salmon swims.", reg), "salmon").features["sub_sense"] == "animal"
    assert head(analyze("salmon", reg), "salmon").features["number"] is None
    assert reg.plural_to_singular["moles"] == "mole"
    assert "litter" not in reg.plural_to_singular
    assert solve("How many millimoles are in 2 moles?", reg).value == 2000
    assert solve("Mira has 3 fish. How many fish does Mira have?", reg).value == 3


def test_shared_spelling_audit(reg):
    units = {w for w in reg.shared_number_forms if reg.word_in_category(w, "invariant_unit_label")}
    assert units == {"gigahertz", "hertz", "kilohertz", "megahertz", "mph", "siemens", "terahertz"}
    for word in reg.shared_number_forms:
        for count, expected in [(1, "singular"), (2, "plural")]:
            noun = head(analyze(f"{count} {word}", reg), word)
            assert noun.features["number"] == expected, word
        article = head(analyze(f"a {word}", reg), word)
        assert article.features["number"] == (None if word in units else "singular"), word


@pytest.mark.parametrize("surface", ["A fish swim.", "These fish swims.", "2 fish is red.", "Those 1 fish left."])
def test_incompatible_evidence_never_takes_the_last_number(reg, surface):
    noun = head(analyze(surface, reg), "fish")
    assert noun.features["number_conflict"] and noun.features["number"] is None
    assert not solve(f"{surface} Mira is a person. Is Mira a person?", reg).answer.committed


@pytest.mark.parametrize("first, pronoun, number", [
    ("A sheep entered.", "It is white.", "singular"),
    ("Mira has a fish.", "It is white.", "singular"),
    ("Mira is holding a fish.", "It is white.", "singular"),
    ("Mira is watching two sheep.", "They are white.", "plural"),
    ("Mira has 3 fish.", "They are white.", "plural"),
    ("Two sheep entered.", "They are white.", "plural"),
    ("A sheep entered.", "They are white.", None),
    ("Three sheep entered.", "It is white.", None),
    ("Every sheep entered.", "It is white.", None),
    ("A sheep entered. A sheep left.", "It is white.", None),
    ("Two fish swam. Three sheep entered.", "They are white.", None),
    ("A sheep entered. A cat left.", "It is white.", None),
    ("The sheep entered.", "It is white.", None),
])
def test_reference_requires_an_introduction_and_unique_number_compatible_occurrence(
        reg, first, pronoun, number):
    result = solve(f"{first} {pronoun} Is Mira a person?", reg)
    mention = result.premises[-1].units[0]
    assert referent_number(mention) == number
    if number:
        assert mention.features["number_sources"][-1]["kind"] == "antecedent"


def test_predicative_class_does_not_supply_a_second_participant(reg):
    r = solve("A sheep is a mammal. It slept. Is Mira tall?", reg)
    pronoun = r.premises[1].units[0]
    assert next(o.target for o in pronoun.obligations() if o.need == "refers") is head(r.premises[0], "sheep")
    r = solve("Mira is a fish. The fish slept. Is Omar tall?", reg)
    assert head(r.premises[1], "fish").features["number"] is None


def test_definite_reference_inherits_only_compatible_number(reg):
    for first, number in [("Mira has a sheep.", "singular"), ("Mira has 3 sheep.", "plural"),
                          ("Mira has a fish.", None), ("A sheep left. A sheep entered.", None),
                          ("A black sheep entered.", None)]:
        phrase = "The white sheep" if first.startswith("A black") else "The sheep"
        r = solve(f"{first} {phrase} slept. Is Mira a person?", reg)
        noun = head(r.premises[-1], "sheep")
        assert noun.features["number"] == number
        assert "value" not in noun.features


def test_generation_replays_the_ordinary_singular_question(project):
    case = generate_ask_scenario(project, ask_id="ask/is-membership", scenario_mode="ask_only",
                                 seed=0, locked_bindings=dict(be="is", member="Mary", coll="fish"))
    assert case.question == "Is Mary a fish?"
    assert solve(f"Mary is a fish. {case.question}", project.registry).value == "yes"


def test_designer_displays_number_and_links_sources(project):
    data = trace_project(project, TraceBody(text="A sheep entered. The sheep slept. Is Mira a sheep?"))
    cards = data["deixis"]["field"]["discourse"]["nominal_numbers"]
    assert [c["status"] for c in cards] == ["singular"] * 3
    assert cards[1]["sources"][-1]["kind"] == "antecedent"
    assert cards[1]["sources"][-1]["sentence"] == 0
    assert cards[2]["sources"][-1]["kind"] == "article"
    source = data["sentences"][0]["units"][1]
    assert source["number"] == "singular"
    assert set(source["number_options"]) == {"singular", "plural"}
    subprocess.run(["node", "tests/designer_nominal_number.cjs"], input=json.dumps(cards),
                   text=True, check=True)


@pytest.mark.parametrize("text, expected", [
    ("Mira counts fish.", "plural"), ("Mira counts a fish.", "singular"),
    ("Mira sees fish.", None), ("Mira has one more fish than Omar.", "singular"),
    ("Mira has 4 more fish than Omar.", "plural"),
    ("One of the fish swims.", "plural"), ("Half of the fish are visible.", "plural"),
    ("The number of fish is large.", "plural"), ("Mira's fish slept.", None),
    ("Omar has twice Mira's fish.", "plural"),
])
def test_count_frames_only_supply_grammatical_evidence(reg, text, expected):
    noun = head(analyze(text, reg), "fish")
    assert noun.features["number"] == expected
    assert "value" not in noun.features
    assert not noun.features["number_conflict"]


def test_collection_context_does_not_supply_the_count_or_change_the_observer(reg):
    first = "Mira is counting sheep in a park. "
    share = "She noticed that 25% of sheep are visible and the rest are hidden. "
    question = "How many sheep are hidden?"
    text = first + share + "Mira sees 7 sheep. " + question
    assert solve(text, reg).value == 21
    assert not solve(first + share + question, reg).answer.committed
    assert not solve(text.replace("Mira sees", "Eva sees"), reg).answer.committed


def test_repeated_subject_is_not_a_second_introduction(reg):
    r = solve("Two sheep entered. The sheep are white. They slept. Is Mira tall?", reg)
    mention = r.premises[2].units[0]
    assert referent_number(mention) == "plural"
    assert next(o.target for o in mention.obligations() if o.need == "refers") is r.premises[0].units[0]


def test_shared_number_cannot_choose_among_competing_groups(reg):
    r = solve("Nora and Pete own 2 fish. They are young. Is Mira tall?", reg)
    assert any(o.need == "refers" and not o.met for o in r.premises[1].units[0].obligations())
    r = solve("Two sheep entered. Three sheep left. The sheep slept. They woke. Is Mira tall?", reg)
    noun = head(r.premises[2], "sheep")
    assert noun.features["number"] == "plural"
    assert sum(s["kind"] == "plural-agreement" for s in noun.features["number_sources"]) == 2
    assert "value" not in noun.features
    assert any(o.need == "refers" and not o.met for o in r.premises[3].units[0].obligations())


def test_antecedent_cannot_cross_an_assumption_boundary(reg):
    from rulekit.kernel.document import _bind_discourse

    source = analyze("A sheep entered.", reg)
    source.assumption = True
    asserted = analyze("The sheep slept.", reg, sentence_index=1)
    _bind_discourse([source, asserted], reg=reg)
    assert head(asserted, "sheep").features["number"] is None


def test_chemistry_keeps_the_written_plural_and_canonical_proof_units(reg):
    body = ("All chemists are technicians. All technicians have 2 samples. "
            "Mira is a chemist. Each sample contains 18.015 grams of H2O. ")
    result = solve(body + "How many moles of H2O does Mira have?", reg)
    assert result.value == 2
    assert result.answer.reason == "2 moles"
    assert dict(result.answer.proof.query.fields)["unit"] == "mole"
    assert head(result.question, "mole").surface == "moles"


@pytest.mark.parametrize("premises, total", [
    ("Mira has 2 sheep. Omar has 3 sheep.", 5),
    ("Mira has 3 sheep. Omar has twice as many.", 9),
    ("Mira has twice as many sheep as Omar. Omar has 4 sheep.", 12),
])
def test_holder_role_separates_the_group_from_its_counted_objects(reg, premises, total):
    ask = " How many sheep do they have together?"
    result = solve(premises + ask, reg)
    assert result.value == total
    assert head(result.question, "they").features["referent_group"] == ("mira", "omar")
    for text in (premises + " Are they happy?", premises + " Two fish swim." + ask,
                 premises + ask.replace("sheep", "books")):
        r = solve(text, reg)
        assert any(o.need == "refers" and not o.met for o in head(r.question, "they").obligations())
        assert not r.answer.committed


def test_holder_role_does_not_choose_an_allocation(reg):
    r = solve("Mira and Omar own 2 fish. How many fish do they own together?", reg)
    assert head(r.question, "they").features["referent_group"] == ("mira", "omar")
    assert not r.answer.committed
    assert "joint or per member" in r.answer.reason
