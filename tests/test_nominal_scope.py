"""Invented minimal pairs for scoped nominal reference and event quantities."""

import json
import subprocess

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import analyze, solve
from rulekit.kernel.model import Quantity
from rulekit.server.api import TraceBody, trace_project


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


@pytest.fixture(scope="module")
def reg(project):
    return project.registry


def shared(r):
    unit, = [u for u in r.units if u.features.get("number_options")]
    return unit.features


def target(unit):
    return next(o.target for o in unit.obligations() if o.need == "refers")


def check_designer_control(choice):
    subprocess.run(["node", "tests/designer_nominal_number.cjs", "choice"],
                   input=json.dumps(choice), text=True, check=True)


@pytest.mark.parametrize("sentence,number", [
    ("Another sheep ran.", "singular"),
    ("Another two sheep ran.", "plural"),
    ("Both sheep ran.", "plural"),
    ("Both of the sheep ran.", "plural"),
    ("A few sheep ran.", "plural"),
    ("Each of the sheep ran.", "plural"),
    ("Some sheep ran.", None),
    ("The first sheep ran.", None),
    ("The first two sheep ran.", "plural"),
    ("The only sheep ran.", None),
    ("The sheep in the field are white.", "plural"),
    ("The sheep in the field is white.", "singular"),
    ("A picture of the sheep is small.", None),
    ("The sheep near the barn will sleep.", None),
    ("The fish in the tank swim.", "plural"),
    ("The fish in the tank swims.", "singular"),
    ("The sheep that ran away is white.", "singular"),
    ("The sheep that slept are white.", "plural"),
])
def test_local_agreement_never_counts_an_unmeasured_head(reg, sentence, number):
    features = shared(analyze(sentence, reg))
    assert features["number"] == number
    if "two" not in sentence:
        assert "value" not in features


def test_restrictors_cannot_export_a_count(reg):
    assert shared(analyze("The sheep that sleeps are white.", reg))["number_conflict"]
    r = solve("Each basket of pears has 4 red pears and 6 green pears. "
              "There are 3 baskets. How many pears are in the baskets altogether?", reg)
    assert not r.answer.committed


@pytest.mark.parametrize("item,plural", [("sheep", "sheep"), ("book", "books"), ("fish", "fish")])
def test_object_existence_is_distinct_from_a_single_event(reg, item, plural):
    holding = f"How many {plural} does Mira have?"
    r = solve(f"Mira has a {item}. {holding}", reg)
    assert not r.answer.committed and not r.store.by_kind(Quantity)
    r = solve(f"Mira bought a {item}. How many {plural} did Mira buy?", reg)
    assert r.value == 1
    q, = r.store.by_kind(Quantity)
    u, = [u for u in r.premises[0].units if "event_singleton" in u.features]
    assert "value" not in u.features and q.provenance.predicate_uid == u.features["event_singleton"]
    assert u.uid in q.provenance.footprint
    prefix = f"Mira has a {item}. She bought another {item}. "
    assert not solve(prefix + holding, reg).answer.committed
    assert solve(prefix + f"How many {plural} did Mira buy?", reg).value == 1


@pytest.mark.parametrize("action", ["sold it", "sold them yesterday", "gave them to Omar"])
def test_pronominal_change_cannot_silently_preserve_a_balance(reg, action):
    r = solve(f"Mira had 3 sheep. She {action}. How many sheep does Mira have now?", reg)
    assert not r.answer.committed
    if action == "sold it":
        assert target(r.premises[1].units[2]) is None


@pytest.mark.parametrize("phrase,item,expected", [("a dozen", "sheep", 12), ("a hundred", "books", 100)])
def test_explicit_scales_are_cardinals(reg, phrase, item, expected):
    assert solve(f"Mira has {phrase} {item}. How many {item} does Mira have?", reg).value == expected


@pytest.mark.parametrize("event,now", [
    ("She bought a sheep.", 4), ("She bought another sheep.", 4), ("She sold a sheep.", 2),
    ("She sold the sheep.", None), ("She sold them.", None), ("She bought some sheep.", None),
    ("Mira bought sheep.", None), ("Mira did not sell a sheep.", 3), ("She could buy a sheep.", 3),
    ("Omar sold a sheep.", 3), ("She bought an apple.", 3),
])
def test_changes_are_local_and_do_not_erase_openings(reg, event, now):
    prefix = "Mira had 3 sheep. " + event
    assert solve(prefix + " How many sheep does Mira have now?", reg).value == now
    if now != 3:
        assert solve(prefix + " How many sheep did Mira have at first?", reg).value == 3


@pytest.mark.parametrize("order", ["Omar {}", "{} to Omar"])
@pytest.mark.parametrize("item,plural", [("sheep", "sheep"), ("book", "books")])
def test_transfer_has_two_sides_and_no_implicit_completeness(reg, order, item, plural):
    for name, balance in [("Mira", 2), ("Omar", 4)]:
        def story(phrase):
            return (f"{name} had 3 {plural}. Mira gave {order.format(phrase)}. "
                    f"How many {plural} does {name} have now?")
        assert solve(story("a " + item), reg).value == balance
        for phrase in ("the " + plural, "some " + plural):
            assert not solve(story(phrase), reg).answer.committed


@pytest.mark.parametrize("item", ["cats", "sheep", "fish", "deer", "children"])
def test_regular_irregular_and_shared_collections_continue_identically(reg, item):
    r = solve(f"Mira owns 2 {item}. They are young. Is Mira tall?", reg)
    assert target(r.premises[1].units[0]).surface == f"2 {item}"


@pytest.mark.parametrize("item", ["cats", "sheep", "fish"])
def test_roster_and_theme_choice_is_independent_of_distribution(reg, item):
    prefix = f"Mira and Omar own 2 {item}. They are young. "
    r = solve(prefix + "Is Mira tall?", reg)
    assert target(r.premises[1].units[0]) is None
    c, = r.document.nominal_choices.values()
    assert c.selected is None and len(c.options) == 2
    for option in c.options:
        rr = solve(prefix + "Is Omar tall?", reg, premise_readings={c.id: option})
        ref = target(rr.premises[1].units[0])
        if option == "participants":
            assert [u.surface for u in ref] == ["Mira", "Omar"]
        else:
            assert ref.surface == f"2 {item}"
        assert rr.document.reading_choices[c.id].selected == option
        assert not any(g.selected for g in rr.document.group_readings.values())
    with pytest.raises(ValueError, match="stale"):
        solve(prefix.replace("2 ", "3 ") + "Is Omar tall?", reg, premise_readings={c.id: c.options[0]})
    with pytest.raises(ValueError, match="unknown"):
        solve(prefix + "Is Omar tall?", reg, premise_readings={c.id: "someone-else"})


@pytest.mark.parametrize("prefix,mention,number", [
    ("Mira has 2 sheep. Omar has a sheep.", "Mira's", "plural"),
    ("Mira has 2 sheep. Omar has a sheep.", "Omar's", "singular"),
    ("Mira has 2 sheep.", "Her", "plural"),
    ("Mira has 2 sheep.", "Omar's", None),
    ("Mira had two sheep. She sold a sheep.", "Mira's", None),
    ("Mira has 2 sheep in the field.", "Mira's", None),
])
def test_possession_may_continue_number_only_in_scope(reg, prefix, mention, number):
    r = solve(f"{prefix} {mention} sheep slept. Is Mira tall?", reg)
    noun = shared(r.premises[-1])
    assert noun["number"] == number and "value" not in noun


def test_clarifying_a_reference_does_not_confirm_a_sale_amount(project):
    reg = project.registry
    story = "Mira had 3 sheep. Mira had 5 cows. Mira sold them. "
    text = story + "How many sheep does Mira have now?"
    r = solve(text, reg)
    choice, = r.document.nominal_choices.values()
    assert not r.answer.committed and r.answer.clarification.premise_id == choice.id
    sheep, cows = choice.options
    assert solve(text, reg, premise_readings={choice.id: cows}).value == 3
    assert not solve(text, reg, premise_readings={choice.id: sheep}).answer.committed
    other = story + "How many cows does Mira have now?"
    assert solve(other, reg, premise_readings={choice.id: sheep}).value == 5
    independent = solve(story + "Omar has 7 books. How many books does Omar have?", reg)
    assert independent.value == 7 and not independent.answer.clarification
    data = trace_project(project, TraceBody(text=text, premise_readings={choice.id: cows}))
    selector = next(c for c in data["premise_readings"] if c["id"] == choice.id)
    assert selector["selected"] == cows
    check_designer_control(selector)
    cards = data["deixis"]["field"]["discourse"]["nominal_numbers"]
    assert [s["surface"] for card in cards for s in card.get("candidates", [])] == ["3 sheep", "5 cows"]


def test_designer_distinguishes_stated_existential_and_event_evidence(project):
    data = trace_project(project, TraceBody(
        text="Mira had 3 sheep. Mira bought a sheep. Omar has a book. How many sheep does Mira have now?"))
    cards = data["deixis"]["field"]["discourse"]["nominal_numbers"]
    assert cards[0]["count"] == 3
    assert cards[1]["event_count"] == 1 and "count" not in cards[1]
    assert cards[2]["existential"] and "count" not in cards[2]
    subprocess.run(["node", "tests/designer_nominal_number.cjs", "scope"],
                   input=json.dumps(cards), text=True, check=True)


@pytest.mark.parametrize("number,pronoun", [("singular", "It"), ("plural", "They")])
def test_confirmed_grammar_never_counts_a_collection(project, number, pronoun):
    text = f"The sheep slept. {pronoun} woke. Is Mira tall?"
    reg = project.registry
    result = solve(text, reg)
    assert shared(result.premises[0])["number"] is None
    choice, = result.document.nominal_choices.values()
    assert set(choice.options) == {"singular", "plural"}
    selection = {choice.id: number}
    confirmed = solve(text, reg, premise_readings=selection)
    noun = shared(confirmed.premises[0])
    assert noun["number"] == number and "value" not in noun
    assert target(confirmed.premises[1].units[0]).features is noun
    assert not confirmed.store.by_kind(Quantity)
    data = trace_project(project, TraceBody(text=text, premise_readings=selection))
    assert data["premise_readings"][0]["selected"] == number
    check_designer_control(data["premise_readings"][0])
    card = data["deixis"]["field"]["discourse"]["nominal_numbers"][0]
    assert card["sources"][-1]["kind"] == "confirmed" and "count" not in card
    with pytest.raises(ValueError, match="stale"):
        solve(text.replace("slept", "are white"), reg, premise_readings=selection)
