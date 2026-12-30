"""Attribution, independent effects and question-local comparative transfers."""

from dataclasses import replace
import json

import pytest

from rulekit.data.project import load_project
from rulekit.data.schemas import PatternRule
from rulekit.kernel.engine import solve
from rulekit.kernel.model import BatchEvidence, MeasuredContentChange
from rulekit.kernel.reference_identity import reference_from_unit
from rulekit.server.api import _field_json, _observation_json, trace_project, TraceBody


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


INTRO = "Mira sent a letter to her sister, who was away at school. "
PLACEMENT = "Mira placed a box on a scale, and then "
TOTAL = "poured into the box enough water to bring the weight to 4 kg. "
ENDING = "Then she added 2 kilograms of sugar. What is the final weight of the box?"
TRANSFER = (
    "Nora purchased a box of hats. She gave 3 to Iris, she gave twice as many as she had given "
    "Iris to Alex, and she gave 1 less than three times as many to Theo as she had given to Alex. "
    "If Nora had 2 hats remaining, how many hats did Nora purchase?"
)


def open_mentions(result):
    return [u for reading in result.premises for u in reading.units if u.features.get("actor_options")]


@pytest.mark.parametrize("tracing", [False, True])
@pytest.mark.parametrize("order", [TOTAL, TOTAL.replace("into the box enough water", "enough water into the box")])
def test_open_actor_preserves_effect_and_explicit_subject(project, order, tracing):
    out = solve(INTRO + PLACEMENT + "she " + order + ENDING, project.registry, tracing=tracing)
    assert out.value == 6 and not out.answer.assumptions
    mentions = open_mentions(out)
    assert len(mentions) == 2 and all(not reference_from_unit(u).resolved for u in mentions)
    changes = out.store.by_kind(MeasuredContentChange)
    assert [(f.operation, f.value) for f in changes] == [("set_total", 4), ("add_quantity", 2)]
    for event in changes:
        meta = event.provenance.attribution
        assert meta.actor is None and meta.actor_span
        assert {p.head for p in meta.possible_actors} == {"mira", "sister"}
        assert next(p.owner.head for p in meta.possible_actors if p.head == "sister") == "mira"
    assert not any(hit.match.rule.id.endswith("-gapped") for hit in out.document.rule_results[1])
    if tracing:
        roles = [role for obs in out.log.journal.observations for c in obs.candidates
                 for role in c.roles if role.scope == "supplementary"]
        assert roles and {r.predicate for r in roles} == {"was"}
        field = _field_json(out, project.registry)
        assert sum(bool(u["attribution"]) for u in field["person"]["candidates"]) == 2


@pytest.mark.parametrize("subject", ["", "Nora ", "Mira "])
def test_only_genuine_omission_can_match_gapped_rule(project, subject):
    order = TOTAL.replace("into the box enough water", "enough water into the box")
    out = solve(PLACEMENT + subject + order + "What is the final weight of the box?", project.registry)
    assert out.value == 4
    assert any(hit.match.rule.id.endswith("-gapped") for hit in out.document.rule_results[0]) == (not subject)


def test_relative_and_independent_participation_are_distinct(project):
    story = INTRO + "Her sister placed a box on a scale. She bought 4 pens. How many pens did Mira buy?"
    out = solve(story, project.registry)
    assert out.value is None
    assert any(o.reason == "tie" for o in out.log.journal.observations if o.origo.sentence == 2)
    assert not solve(INTRO + "She bought 3 pens. How many pens did Mira buy?", project.registry).answer.committed


def test_scaling_preserves_both_effect_and_ambiguity(project):
    story = (INTRO + PLACEMENT + "she " + TOTAL + "Then she added enough clay to triple the weight. "
             "Then she added enough clay to cause the weight to double. " + ENDING)
    result = solve(story, project.registry)
    assert result.value == 26 and len(open_mentions(result)) == 4
    assert all(f.provenance.attribution.possible_actors for f in result.store.by_kind(MeasuredContentChange))
    assert solve(story.replace("4 kg", "4 liters"), project.registry).value is None
    assert solve(story.replace("into the box", "into the jar"),
                 project.registry).value is None


def test_missing_actor_is_not_a_supported_tie(project):
    reg = project.registry
    story = PLACEMENT + "she " + TOTAL + ENDING
    assert solve(story.replace("Mira", "The worker"), reg).value == 6
    assert solve("She " + TOTAL + ENDING, reg).value is None
    assert solve("Mira introduced himself. " + story, reg).value is None
    assert solve("The supplier has a pen. " + story, reg).value is None


@pytest.mark.parametrize("swap", [False, True])
@pytest.mark.parametrize("tracing", [True, False])
def test_transfer_continuation_is_a_scoped_interpretation(project, swap, tracing):
    story = TRANSFER
    if swap:
        story = TRANSFER.replace("Nora", "@").replace("Iris", "Nora").replace("@", "Iris")
    out = solve(story, project.registry, tracing=tracing)
    assert out.value == 28
    assumption, = out.answer.assumptions
    assert assumption.id == "same-giver-continuation"
    assert assumption.origin == "assumed"
    assert assumption.scope.question == out.question.sentence_index
    assert any(source.recipient == "theo" for source in assumption.scope.sources)
    conditional, = [f for f in out.store.by_kind(BatchEvidence) if f.kind == "pending-recipient-relation"]
    assert not conditional.entity and not conditional.entity_ref and not conditional.provenance.attribution.actor
    assert len(open_mentions(out)) == 2
    assert all(not reference_from_unit(u).resolved for u in open_mentions(out))
    if tracing:
        rows = [_observation_json(o) for o in out.log.journal.observations if o.reason == "tie"]
        assert {"recipient", "comparison-recipient"} <= {
            role["role"] for row in rows for c in row["candidates"] for role in c.get("roles", [])
        }


def test_confirmation_does_not_outlive_the_question(project):
    ordinary = replace(project.registry, assumption_reading="ordinary")
    for registry, mode in ((ordinary, None), (project.registry, "review-assumptions")):
        out = solve(TRANSFER, registry, interpretation=mode)
        assert out.value is None
        choice = out.answer.clarification.options[0].id
        confirmed = solve(TRANSFER, registry, interpretation=choice)
        assert confirmed.value == 28 and confirmed.answer.assumptions[0].origin == "confirmed"
        assert len(open_mentions(confirmed)) == 2
        assert solve(TRANSFER.replace("3 to Iris", "4 to Iris"), registry, interpretation=choice).value is None


@pytest.mark.parametrize("old,new", [
    ("to Alex.", "to Sam."), ("to Theo", "to Iris"), ("to Theo", "to Nora"),
    ("and she gave 1", "and Iris gave 1"), ("as she had given to Alex", "as Iris had given to Alex"),
    ("3 to Iris", "3 to Iris, she gave 2 to Iris"), ("She gave 3", "Iris gave 3"),
    ("1 less", "30 less"), ("and she gave 1", "and he gave 1"),
    ("and she gave 1", "and she gave 1 more to Rosa, and she gave 1"),
])
def test_transfer_needs_prior_compatible_evidence(project, old, new):
    out = solve(TRANSFER.replace(old, new), project.registry)
    assert out.value is None and not out.answer.assumptions


def test_no_assumption_when_giver_explicit_and_no_licence_for_unrelated_acts(project):
    out = solve(TRANSFER.replace("she", "Nora").replace("She", "Nora"), project.registry)
    assert out.value == 28 and not out.answer.assumptions
    trace = trace_project(project, TraceBody(text=TRANSFER))
    json.dumps(trace)
    assert trace["deixis"]["field"]["discourse"]["assumptions"][0]["id"] == "same-giver-continuation"
    assert any("Giver assumed" in (u["attribution"] or "")
               for u in trace["deixis"]["field"]["person"]["candidates"])


def test_actor_cannot_be_an_operand_of_an_independent_effect(project):
    rule = next(r for r in project.registry.rules if r.id == "arithmetic/measured-content-add-quantity")
    bad = rule.model_dump()
    bad["emits"][0]["container"] = "{actor}"
    with pytest.raises(ValueError, match="measured effect"):
        PatternRule.model_validate(bad)


@pytest.mark.parametrize("recipient", ["Nora", "the teacher"])
@pytest.mark.parametrize("joining", [". She", ", and she"])
@pytest.mark.parametrize("actor", ["Mira", "She"])
def test_named_and_definite_transfer_recipients_remain_possible(project, recipient, joining, actor):
    text = (f"Mira has 4 pens. {actor} gave 3 books to {recipient}{joining} bought 2 pens. "
            "How many pens did Mira buy?")
    for tracing in (True, False):
        out = solve(text, project.registry, tracing=tracing)
        assert out.value is None
        assert len(open_mentions(out)) == 1
        if tracing:
            assert any(role.role == "recipient" for o in out.log.journal.observations if o.reason == "tie"
                       for c in o.candidates for role in c.roles)


def test_comparison_with_nominal_recipients(project):
    text = TRANSFER.replace("Iris", "the teacher").replace("Alex", "the doctor").replace("Theo", "the student")
    out = solve(text, project.registry)
    assert out.value == 28 and [a.id for a in out.answer.assumptions] == ["same-giver-continuation"]
    assert len(open_mentions(out)) == 2


PURCHASE = "Mira buys 3 books at $2 each. She gave $10 to the cashier. "
CHANGE = "How much change did she take?"


@pytest.mark.parametrize("recipient", ["cashier", "clerk"])
@pytest.mark.parametrize("tracing", [True, False])
def test_payer_is_a_question_role_and_not_a_person_binding(project, recipient, tracing):
    text = PURCHASE.replace("cashier", recipient) + CHANGE
    result = solve(text, project.registry, tracing=tracing)
    assert result.value == 4
    assumption, = result.answer.assumptions
    assert assumption.id == "single-purchase-tender"
    assert assumption.scope.question == result.question.sentence_index
    subject, = [u for u in result.question.units if u.features.get("actor_options")]
    assert not reference_from_unit(subject).resolved and not result.deficiencies()
    assert any(o.need == "refers" and o.optional and not o.met for o in subject.obligations())
    assert subject.features["question_actor"] == "Mira"
    assert {ref.head for ref, _ in subject.features["actor_options"]} == {"mira", recipient}
    assert not open_mentions(result)
    if tracing:
        rows = _field_json(result, project.registry)["person"]["candidates"]
        assert any("Payer identified" in (row["attribution"] or "") for row in rows)
    assert solve(text.replace("did she", "did the " + recipient), project.registry).value is None
    pending = solve(text, project.registry, interpretation="review-assumptions")
    assert pending.value is None and pending.answer.clarification.options
    assert not any(u.features.get("question_actor") for u in pending.question.units)
    assert pending.question_status()["unresolved_references"]


@pytest.mark.parametrize("text", [
    PURCHASE.replace("cashier", "teacher") + CHANGE,
    PURCHASE.replace("cashier", "Nora") + CHANGE,
    PURCHASE + "She bought 2 pens. How many pens did Mira buy?",
    PURCHASE + "Nora buys 1 book at $1 each. " + CHANGE,
    PURCHASE + "Mira gave $8 to the clerk. " + CHANGE,
    PURCHASE.split(". ")[1] + ". " + CHANGE,
    PURCHASE + CHANGE.replace("she", "he"),
])
def test_change_needs_a_single_supported_payer_role(project, text):
    result = solve(text, project.registry)
    assert result.value is None and not result.answer.assumptions
