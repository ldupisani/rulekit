"""An asserted placement and a projected inventory have different evidence."""

from dataclasses import replace

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario, generate_candidate
from rulekit.kernel.engine import solve
from rulekit.kernel.model import BatchEvidence, Quantity
from rulekit.server.field import field_evidence


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


@pytest.mark.parametrize("actor,action,items,site,aux,verb", [
    ("Mira", "put", "notebooks", "basket", "did", "put"),
    ("The gardener", "puts", "sweaters", "drum", "does", "put"),
    ("The teacher", "placed", "pencils", "box", "did", "place"),
    ("Cato", "places", "beads", "jar", "does", "place"),
])
def test_literal_placement_keeps_the_source_roles(project, actor, action, items, site, aux, verb):
    subject = actor.lower() if actor.startswith("The ") else actor
    text = (f"{actor} {action} 5 {items} into the {site}. "
            f"How many {items} {aux} {subject} "
            f"{verb} in the {site}?")
    result = solve(text, project.registry, retain_ask=True)
    assert result.value == 5 and result._reader == "ask/stated-placement"
    event, = result.store.by_kind(BatchEvidence)
    assert (event.kind, event.verb, event.site, event.site_relation) == ("placement", verb, site, "into")
    assert event.entity_ref.head == actor.lower().split()[-1]
    assert event.site_ref.head == site
    assert not result.store.by_kind(Quantity)
    assert not result.answer.assumptions
    assert any(event in step.evidence for step in result.answer.proof.steps)


def test_inventory_interpretation_is_local_to_the_event_and_question(project):
    reg = replace(project.registry, assumption_reading="ordinary")
    premise = "Mira put 6 beads in the basket. "
    question = "How many beads are in the basket?"
    pending = solve(premise + question, reg).answer
    assert not pending.committed and pending.clarification
    choice = pending.clarification.options[0].id
    answer = solve(premise + question, reg, interpretation=choice).answer
    assert answer.value == 6
    assumption, = answer.assumptions
    assert assumption.origin == "confirmed"
    source, = assumption.scope.sources
    assert (source.participant, source.action, source.site, source.measure) == ("mira", "put", "basket", "bead")
    changed = premise.replace("Mira", "Dena") + question
    assert not solve(changed, reg, interpretation=choice).answer.committed
    assert solve(premise + "How many beads did Mira put in the basket?", reg).value == 6


@pytest.mark.parametrize("question", [
    "How many notebooks did Dena put in the basket?", "How many notebooks did Mira put in the box?",
    "How many notebooks does Mira put into the basket?", "How many notebooks did Mira place in the basket?",
    "How many notebooks did Mira put in the basket yesterday?", "How many pens did Mira put in the basket?",
    "How many notebooks were in the basket before?", "How many notebooks does Mira have?",
    "How many notebooks are in the box?", "How many notebooks are in the red basket?",
])
def test_no_transfer_between_roles_places_or_times(project, question):
    assert not solve("Mira put 6 notebooks in the basket. " + question, project.registry).answer.committed


def test_other_occurrences_are_neither_added_nor_silently_ignored(project):
    reg = project.registry
    ask = "How many notebooks did Mira put in the basket?"
    state = "How many notebooks are in the basket?"
    event = "Mira put 4 notebooks in the basket. "
    for extra in ("Mira put 6 notebooks in the box. ", "Dena put 3 notebooks in the basket. ",
                  "The basket had 2 notebooks. "):
        assert solve(extra + event + ask, reg).value == 4
        assert not solve(extra + event + state, reg).answer.committed
    for extra in (event, "Mira put 6 notebooks into the basket. "):
        assert not solve(extra + event + ask, reg).answer.committed
        assert not solve(extra + event + state, reg).answer.committed
    assert not solve("Mira put 4 notebooks on the shelf. " + ask, reg).answer.committed
    field = field_evidence(solve("Mira put 6 notebooks in the box. " + event + ask, reg), reg)
    assert [(r["places"], r["outcome"]) for r in field["counts"]] == [
        (["in box"], "excluded"), (["in basket"], "selected"),
    ]
    assert all(r["event"] and r["role"] == "placement-destination" for r in field["loci"])


@pytest.mark.parametrize("items", ["businesses", "messages"])
def test_nonphysical_objects_do_not_fall_through_to_counted_events(project, items):
    result = solve(f"The student put 80 {items} in the bowl. How many {items} are in the bowl?",
                   project.registry)
    assert not result.answer.committed
    assert not result.store.by_kind(BatchEvidence) and not result.store.by_kind(Quantity)


def test_counted_container_and_ability_modal_keep_separate_roles(project):
    question = "How many cans did Dena put in the basket?"
    assert solve("Dena put 5 cans into the basket. " + question, project.registry).value == 5
    ability = "Dena can put 5 cans in the basket. "
    for ask in (question, "How many cans are in the basket?"):
        assert not solve(ability + ask, project.registry).answer.committed


def test_sampling_preferences_do_not_assert_capacities(project):
    result = solve("Mira put 80 beads in the jar. How many beads did Mira put in the jar?", project.registry)
    assert result.value == 80
    for seed in (17, 29, 43, 71):
        sample = generate_candidate(project, rule_id="arithmetic/place-counted-in-container", seed=seed)
        assert sample.clean_reading and sample.target_status == "matched"
        event, = sample.facts
        assert event["fields"]["site"] in {"box", "basket", "bag"}
        assert 2 <= event["fields"]["value"] <= 6
        scenario = generate_ask_scenario(project, ask_id="ask/stated-placement",
                                         scenario_mode="answerable", seed=seed)
        assert scenario.minimal and scenario.answer["committed"]
        assert not solve(scenario.question, project.registry).answer.committed
