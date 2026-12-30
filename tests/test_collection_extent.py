"""Collection identity, evidence of coverage and the counts that follow from it."""

import json
import subprocess

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve
from rulekit.kernel.model import Quantity


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


@pytest.fixture(scope="module")
def reg(project):
    return project.registry


NOW = "How many sheep does Mira have now?"
SOLD = "How many sheep did Mira sell?"


@pytest.mark.parametrize("phrase,left", [
    ("all her sheep", 0), ("all of them", 0), ("them all", 0), ("every sheep", 0),
    ("all but 2 sheep", 2), ("all but two of her sheep", 2), ("all but two of them", 2),
    ("three of them", 3), ("one of her sheep", 5), ("half of her sheep", 3),
    ("exactly two sheep", 4), ("only two sheep", 4), ("none of them", 6),
    ("at least two sheep", None), ("at most two sheep", None),
    ("all but 7 sheep", None), ("seven of them", None), ("both sheep", None),
    ("all her white sheep", None),
])
def test_selection_and_complement(reg, phrase, left):
    text = f"Mira had 6 sheep. She sold {phrase}. "
    assert solve(text + NOW, reg).value == left
    if left is not None:
        assert solve(text + SOLD, reg).value == 6 - left


@pytest.mark.parametrize("phrase,left", [("all her sheep", 0), ("all but 2 of her sheep", 2)])
def test_complement_does_not_invent_an_event_count(reg, phrase, left):
    text = f"Mira sold {phrase}. "
    assert solve(text + NOW, reg).value == left
    assert not solve(text + SOLD, reg).answer.committed


@pytest.mark.parametrize("item", ["sheep", "books", "fish"])
def test_indivisible(reg, item):
    result = solve(f"Mira had 5 {item}. She sold half of them. How many {item} does Mira have now?", reg)
    assert not result.answer.committed
    assert not any(q.verb == "sell" for q in result.store.by_kind(Quantity))


def test_fraction_does_not_cross_owners(reg):
    prefix = "Mira had 6 sheep. Omar had 4 sheep. Mira sold half of "
    assert solve(prefix + "her sheep. " + NOW, reg).value == 3
    assert solve(prefix + "them. " + NOW, reg).value == 3


def test_question_local_exclusion(reg):
    r = solve("Mira had 6 sheep. If she sells all but 2 sheep, how many sheep will Mira have left?", reg)
    assert r.value == 2
    q, = [q for q in r.store.by_kind(Quantity) if q.verb == "sell"]
    assert q.value == 4 and q.provenance.assumption


@pytest.mark.parametrize("extra", ["", "Omar has 5 books. "])
def test_remnant_does_not_read_the_future(reg, extra):
    assert solve("Mira had 6 sheep. She sold 2 sheep. She sold the rest. " + extra + NOW, reg).value == 0


def test_subsets_can_overlap(reg):
    assert not solve("Mira has 6 white sheep. Mira has 2 young sheep. " + NOW, reg).answer.committed
    assert not solve("Mira has 6 white sheep. " + NOW, reg).answer.committed
    assert not solve("Mira has 6 sheep in the barn. " + NOW, reg).answer.committed


def test_reference_selects_a_basis(reg):
    text = "Mira had 6 sheep. She bought 2 sheep. She sold half of them. "
    result = solve(text + NOW, reg)
    assert not result.answer.committed
    choice, = result.document.collection_choices.values()
    assert result.answer.clarification.premise_id == choice.id
    for option, left in zip(choice.options, [5, 7, 4], strict=True):
        selections = {choice.id: option}
        assert solve(text + NOW, reg, premise_readings=selections).value == left
        assert solve(text + SOLD, reg, premise_readings=selections).value == 8 - left
        with pytest.raises(ValueError, match="stale"):
            solve(text.replace("6", "8") + NOW, reg, premise_readings=selections)


@pytest.mark.parametrize("phrase,left", [
    ("all 6 sheep", 0), ("all 4 sheep", None), ("both of them", None),
    ("all her sheep yesterday", None), ("all but 2 sheep in the barn", None),
    ("half of his sheep", None),
])
def test_number_and_restriction_agreement(reg, phrase, left):
    assert solve(f"Mira had 6 sheep. She sold {phrase}. " + NOW, reg).value == left


@pytest.mark.parametrize("phrase,sold", [("both sheep", 2), ("both of them", 2), ("neither of them", 0)])
def test_pair_requires_an_established_pair(reg, phrase, sold):
    assert solve(f"Mira had 2 sheep. She sold {phrase}. " + SOLD, reg).value == sold
    assert not solve(f"Mira had 4 sheep. She sold {phrase}. " + SOLD, reg).answer.committed


@pytest.mark.parametrize("first,second,expected", [
    ("at least 6", "at most 6", 6), ("at most 6", "at least 6", 6),
    ("at least 4", "exactly 6", 6), ("at least 4", "at most 6", None),
    ("at least 6", "at most 4", None), ("at least 6", "exactly 4", None),
])
def test_intersect_only_compatible_bounds(reg, first, second, expected):
    r = solve(f"Mira has {first} sheep. Mira has {second} sheep. " + NOW, reg)
    assert r.value == expected
    if expected is None:
        assert not r.store.by_kind(Quantity)


def test_bounds_preserve_both_limits_and_owner(reg):
    r = solve("Mira has at least 4 sheep. Omar has at most 4 sheep. Mira has at most 6 sheep. " + NOW, reg)
    assert not r.answer.committed
    row = r.document.log.collections.rows[-1]
    assert (row.count.kind, row.count.lower, row.count.upper) == ("interval", 4, 6)


@pytest.mark.parametrize("unit,verb,ask", [
    ("dollars", "spent", "How much money does Mira have now?"),
    ("liters of milk", "sold", "How many liters of milk does Mira have now?"),
])
def test_measured_amounts_allow_real_shares(reg, unit, verb, ask):
    prefix = f"Mira had 5 {unit}. She {verb} half of it. "
    assert solve(prefix + ask, reg).value == 2.5
    assert not solve(prefix + "How many liters of juice does Mira have now?", reg).answer.committed


def test_observation_and_transfer_are_different_events(reg):
    counted = "Mira had 6 sheep. She counted 2 of them. "
    assert solve(counted + NOW, reg).value == 6
    assert solve(counted + "How many sheep did Mira count?", reg).value == 2
    transfer = "Mira had 6 sheep. She gave all her sheep to Omar. "
    assert solve(transfer + NOW, reg).value == 0
    assert solve(transfer + NOW.replace("Mira", "Omar"), reg).value == 6
    assert not solve(transfer + NOW.replace("Mira", "Lena"), reg).answer.committed


def test_reference_does_not_confirm_exhaustion(reg):
    prefix = "Mira had 6 sheep. She bought 2 sheep. She sold them. "
    text = prefix + NOW
    reference, = solve(text, reg).document.nominal_choices.values()
    prior = None
    for option, left in zip(reference.options, [2, 6], strict=True):
        selection = {reference.id: option}
        r = solve(text, reg, premise_readings=selection)
        extent, = r.document.collection_choices.values()
        assert not r.answer.committed
        assert extent.dimension == "extent"
        if prior:
            with pytest.raises(ValueError, match="stale"):
                solve(text, reg, premise_readings={**selection, prior: "complete"})
        prior = extent.id
        assert not solve(text, reg, premise_readings={**selection, extent.id: "partial"}).answer.committed
        confirmed = {**selection, extent.id: "complete"}
        assert solve(text, reg, premise_readings=confirmed).value == left
        assert solve(prefix + SOLD, reg, premise_readings=confirmed).value == 8 - left


@pytest.mark.parametrize("selector", ["them all", "all of them", "half of them", "two of them"])
def test_a_selector_takes_ownership_of_the_reference(reg, selector):
    text = f"Mira had 6 sheep. She bought 2 sheep. She sold {selector}. " + NOW
    result = solve(text, reg)
    choice, = result.document.reading_choices.values()
    assert choice.dimension == "collection"
    assert result.answer.clarification.premise_id == choice.id
    assert solve(text, reg, premise_readings={choice.id: "current"}).value == {
        "them all": 0, "all of them": 0, "half of them": 4, "two of them": 6,
    }[selector]


def test_distinct_occurrences_can_have_equal_cardinality(reg):
    text = "Mira had 4 sheep. She bought 4 sheep. She sold half of them. " + NOW
    r = solve(text, reg)
    choice, = r.document.collection_choices.values()
    assert len(choice.options) == 3 and not r.answer.committed
    for index, option in enumerate(choice.options[:2]):
        result = solve(text, reg, premise_readings={choice.id: option})
        assert result.value == 6
        row = result.document.log.collections.rows[-1]
        assert row.authority == "confirmed" and row.evidence == (index, 2)


def test_depletion_changes_the_available_amount_and_the_reference_options(reg):
    text = "Mira had 6 sheep. She sold 2 sheep. She sold half of them. " + NOW
    choice, = solve(text, reg).document.collection_choices.values()
    for option, left in [("original", 1), ("remaining", 2)]:
        assert solve(text, reg, premise_readings={choice.id: option}).value == left
        assert solve(text.replace("them", f"the {option} sheep"), reg).value == left
    assert not solve(text.replace("2 sheep", "5 sheep").replace("them", "the original sheep"), reg).answer.committed


def test_partition_scope_and_divisibility(reg):
    text = "There were 98 marbles. Five sevenths of those were red. How many red marbles were there?"
    assert solve(text, reg).value == 70
    result = solve(text.replace("98", "90"), reg)
    assert not result.answer.committed
    assert all(f.provenance.source != "synth/partition" for f in result.store.facts)
    text = "There are 8 sheep. Two of them are white. The rest are black. How many black sheep are there?"
    result = solve(text, reg)
    assert result.value == 6
    row = result.document.log.collections.rows[-1]
    assert row.membership == "remainder" and row.evidence == (0, 1, 2)
    assert not solve(text.replace("The rest", "Three of them are young. The rest"), reg).answer.committed


def test_pure_class_coverage_and_reported_exhaustion(reg):
    from dataclasses import replace

    prefix = "Mira had 6 white sheep. She sold half of the white sheep. "
    assert solve(prefix + "How many white sheep does Mira have now?", reg).value == 3
    assert not solve(prefix + NOW, reg).answer.committed
    text = "Mira has 4 white sheep. Mira has 2 black sheep. " + NOW
    r = solve(text, reg)
    assert r.value == 6
    assumption, = r.answer.assumptions
    assert assumption.id == "complete-reported-collection" and assumption.sentences == (0, 1)
    assert assumption.origin == "assumed"
    r = solve(text, replace(reg, assumption_reading="ordinary"))
    assert not r.answer.committed and r.answer.clarification


def test_generation_respects_a_locked_denominator(project):
    from rulekit.generation import generate_candidate

    for rule, share in [("partition-attribute-fraction", "five sevenths"),
                        ("partition-membership-fraction", "one-third")]:
        candidate = generate_candidate(project, rule_id="arithmetic/" + rule, seed=15,
                                       generation_mode="strict", locked_bindings={"f": share})
        assert candidate.clean_reading
        facts = candidate.to_json()["facts"]
        pop, = [f["fields"]["value"] for f in facts if f["type"] == "Quantity" and f["sentence"] == 0]
        part, = [f["fields"]["value"] for f in facts if f["source"] == "synth/partition"]
        assert part.is_integer()
        assert part * (7 if rule == "partition-attribute-fraction" else 3) == pop * (5 if share == "five sevenths" else 1)


@pytest.mark.parametrize("selector,dimension,option", [
    ("half of them", "collection", "current"), ("them", "extent", "complete"),
])
def test_designer_replays_the_selected_premise(project, selector, dimension, option):
    from rulekit.server.api import TraceBody, trace_project

    acquisition = "She bought 2 sheep. " if dimension == "collection" else ""
    text = f"Mira had 6 sheep. {acquisition}She sold {selector}. " + NOW
    trace = trace_project(project, TraceBody(text=text))
    choice, = trace["premise_readings"]
    assert choice["dimension"] == dimension
    trace = trace_project(project, TraceBody(text=text, premise_readings={choice["id"]: option}))
    choice, = trace["premise_readings"]
    assert choice["selected"] == option
    cards = trace["deixis"]["field"]["discourse"]["collections"]
    assert cards[-1]["authority"] == "confirmed" and cards[-1]["choice"] == choice["id"]
    subprocess.run(["node", "tests/designer_nominal_number.cjs", "choice"],
                   input=json.dumps(choice), text=True, check=True)
    if dimension == "collection":
        subprocess.run(["node", "tests/designer_nominal_number.cjs", "collections"],
                       input=json.dumps(cards), text=True, check=True)


def test_supplement_requires_a_held_group_and_is_separate_even_at_equal_counts(reg):
    prefix = "Mira has 3 packs of pens. Each pack has 4 pens. "
    ask = "How many pens does Mira have?"
    for extra in (2, 12):
        result = solve(prefix + f"She also has {extra} extra pens. " + ask, reg)
        assert result.value == 12 + extra
        assert not result.answer.assumptions
    assert not solve("Mira has 2 extra pens. " + ask, reg).answer.committed


def test_a_scoped_request_needs_scoped_evidence(reg):
    prefix = "Mira had 6 sheep. She sold all but 2 sheep. "
    place = "How many sheep does Mira have in the barn?"
    assert not solve(prefix + place, reg).answer.committed
    assert not solve(prefix + "How many sheep did Mira sell yesterday?", reg).answer.committed
    assert solve("Mira has 6 sheep in the barn. " + place, reg).value == 6
    assert not solve("Mira has 6 sheep in the barn. " + place.replace("barn", "field"), reg).answer.committed


def test_reported_inventory_does_not_enable_other_conventions(reg):
    from dataclasses import replace

    reported = replace(reg, assumption_reading="ordinary", collection_reading="reported-inventory")
    prefix = "Mira has 4 white sheep. "
    assert not solve(prefix + NOW, reported).answer.committed
    r = solve(prefix + "Mira has 2 black sheep. " + NOW, reported)
    assert r.value == 6
    row = r.log.collections.rows[-1]
    assert row.authority == "convention" and row.evidence == (0, 1)
    assert row.count.value == 6 and row.relationship == "disjoint"
    assert not solve("Mira bought 4 sheep. Lena bought 2 sheep. Mira sold half of the sheep. " + SOLD,
                     reported).answer.committed
    assert not solve(prefix + "Mira has 3 young sheep. " + NOW, reported).answer.committed


def test_proof_cites_both_bounds(reg):
    result = solve("Mira has at most 4 sheep. Mira has at least 4 sheep. " + NOW, reg)
    assert result.value == 4
    evidence = {f.provenance.sentence for step in result.answer.proof.steps for f in step.evidence
                if f.provenance.source == "arithmetic/collection-bound"}
    assert evidence == {0, 1}
    assert result.log.collections.rows[-1].evidence == (0, 1)


@pytest.mark.parametrize("item", ["books", "sheep"])
@pytest.mark.parametrize("prefix,middle,suffix", [
    ("", "", ""), ("Omar had 6 fish. ", "", ""), ("", "Omar had 6 fish. ", ""),
    ("", "", "Omar had 6 fish. "),
])
def test_unrelated_facts_cannot_select_the_count(reg, item, prefix, middle, suffix):
    prefix += f"Mira had 6 {item}. " + middle
    text = prefix + "Mira sold half of them. " + suffix
    result = solve(text + NOW.replace("sheep", item), reg)
    assert result.value == 3
    assert all(getattr(f, "entity", None) != "omar" for step in result.answer.proof.steps for f in step.evidence)


@pytest.mark.parametrize("selector,count", [
    ("two of her sheep", 2), ("two of them", 2), ("half of them", 3), ("all of them", 6),
])
def test_acquired_members_of_a_holding_are_not_an_addition(reg, selector, count):
    prefix = f"Mira had 6 sheep. She bought {selector}. "
    assert not solve(prefix + NOW, reg).answer.committed
    assert solve(prefix + "How many sheep did Mira buy?", reg).value == count


@pytest.mark.parametrize("phrase,left", [("half of them", 3), ("all of them", 0), ("them all", 0)])
def test_selection_between_item_classes(reg, phrase, left):
    text = f"Mira had 6 sheep. Mira had 4 books. Mira sold {phrase}. " + NOW
    r = solve(text, reg)
    choice, = r.document.collection_choices.values()
    assert not r.answer.committed and set(choice.options) == {"book", "sheep"}
    assert solve(text, reg, premise_readings={choice.id: "book"}).value == 6
    assert solve(text, reg, premise_readings={choice.id: "sheep"}).value == left


def test_unclassified_qualifiers_do_not_license_addition(reg):
    from rulekit.kernel.collection_extent import disjoint_classes

    assert not disjoint_classes(["amber", "cyan"], reg, "token")
    assert disjoint_classes(["gold", "silver"], reg, "coin")


@pytest.mark.parametrize("fields", [
    {"kind": "unrecognized"}, {"kind": "count"}, {"kind": "bound", "value": "amount"},
    {"kind": "empty", "value": "amount"}, {"kind": "entire", "recipient": "{other}"},
])
def test_selector_schema_rejects_incomplete_semantics(fields):
    from rulekit.data.schemas import FactEmit

    with pytest.raises(ValueError, match="collection"):
        FactEmit(fact="collection_claim", fields=fields)
