"""Retention is a separate event. Tests use invented collections and comparisons."""
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve

OUTCOME = "Mira and Leo collected shells together and took home 20 shells total. "
COMPARE = "Mira collected 4 more shells than Leo, how many shells did Leo collect?"
ASK = "How many shells did Mira and Leo collect in total?"
RETAINED = "How many shells did they take home in total?"


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/curated"))


@pytest.mark.parametrize("restriction", [
    "they left 4 shells behind", "they left 6 shells behind", "they left 20 shells behind",
    "they collected more than they took home", "they did not take home all the shells they collected",
    "they collected shells at a different beach", "they already owned some of the shells",
])
def test_unread_condition_cannot_disappear(project, restriction):
    from rulekit.kernel.answer import Answer
    from rulekit.kernel.guards import check

    r = solve(OUTCOME + "If " + restriction + " and " + COMPARE, project.registry)
    assert not r.answer.committed
    if restriction.startswith("they left"):
        # Exercise the independent guard even if the consumer already declined.
        veto = check(r.premises, r.document.consumed_uids, r.log, project.registry,
                     Answer("number", 8, "unsafe projection"), r.store, r.question)
        assert veto and veto.guard == "value-accounting"


def test_result_has_its_own_coordinate(project):
    from rulekit.server.api import TraceBody, trace_project

    trace = trace_project(project, TraceBody(text=OUTCOME + RETAINED))
    assert trace["answer"]["value"] == 20
    source, result = trace["deixis"]["field"]["discourse"]["groups"]
    assert source["event"] != result["event"] == source["outcome_event"]
    assert source["event"] == result["source_event"]
    assert source["members"] == result["members"] == ["mira", "leo"]
    assert source["value"] is None and result["value"] == 20
    assert source["object"] == result["object"] == "shell"
    assert result["completeness"] == "unresolved"


@pytest.mark.parametrize("stem,past,objects", [
    ("collect", "collected", "shells"), ("pick", "picked", "pears"),
])
@pytest.mark.parametrize("portion,amount,leo", [
    ("all the", 20, 8), ("all of the", 20, 8), ("only some of the", None, None),
    ("all but 4 of the", 24, 10), ("all but 6 of the", 26, 11),
    ("all but 20 of the", 40, 18), ("half of the", 40, 18),
    ("2/3 of the", 30, 13), ("3/4 of the", None, None),
])
def test_local_population_equation(project, stem, past, objects, portion, amount, leo):
    from dataclasses import replace
    from rulekit.kernel.model import GroupTotal, Quantity

    outcome = f"Mira and Leo {past} {objects} together and took home 20 {objects} total. "
    condition = f"they took home {portion} {objects} they {past}"
    comparison = f"Mira {past} 4 more {objects} than Leo, how many {objects} did Leo {stem}?"
    asserted = outcome + condition.capitalize() + ". "
    for reg in (project.registry, replace(project.registry, retention_reading="word-problem")):
        group = solve(asserted + f"How many {objects} did they {stem} in total?", reg)
        assert group.value == amount, group.answer.reason
        for question, hypothetical in ((asserted + "If " + comparison, False),
                                        (outcome + "If " + condition + " and " + comparison, True)):
            r = solve(question, reg)
            assert r.value == leo, r.answer.reason
            assert not (r.answer.assumptions or r.answer.clarification)
            assert not r.store.by_kind(GroupTotal) and not r.store.by_kind(Quantity)
            if leo is not None:
                whole, split = r.answer.proof.steps
                assert dict(whole.conclusion.fields)["value"] == amount
                assert [f.provenance.assumption for f in split.evidence] == [False, hypothetical, True]
                assert r.answer.exact_value == str(leo)


@pytest.mark.parametrize("insert", ["", "Nora is happy. ", "Nora has 3 apples. "])
def test_confirmation_belongs_to_the_premise(project, insert):
    from rulekit.server.api import TraceBody, trace_project

    text = OUTCOME + insert + "If " + COMPARE
    result = solve(text, project.registry)
    assert not result.answer.committed
    link, = result.document.retention_readings.values()
    scope, = result.document.group_readings.values()
    assert link.id != scope.id and scope.selected == "collective" and not link.selected
    assert result.answer.clarification.premise_id == link.id
    assert not solve(text, project.registry, interpretation="complete").answer.committed
    for op, expected in (("complete", 8), ("partial", None), ("unresolved", None)):
        readings = {link.id: op}
        confirmed = solve(text, project.registry, premise_readings=readings)
        assert confirmed.value == expected and not confirmed.answer.assumptions
        assert solve(OUTCOME + RETAINED, project.registry, premise_readings=readings).value == 20
        assert solve(OUTCOME + ASK, project.registry, premise_readings=readings).value == (
            20 if op == "complete" else None)
    trace = trace_project(project, TraceBody(text=text))
    assert trace["answer"]["clarification"]["premise_id"] == link.id
    after = trace_project(project, TraceBody(text=text, premise_readings={link.id: "complete"}))
    assert after["answer"]["value"] == 8
    assert after["deixis"]["field"]["discourse"]["groups"][1]["origin"] == "confirmed"
    with pytest.raises(ValueError):
        solve(text.replace("20", "24"), project.registry, premise_readings={link.id: "complete"})
    with pytest.raises(ValueError):
        solve(text, project.registry, premise_readings={link.id: "collective"})


def test_grammar_outranks_convention_and_cannot_be_overridden(project):
    from dataclasses import replace

    reg = replace(project.registry, retention_reading="word-problem")
    text = OUTCOME + "If " + COMPARE
    r = solve(text, reg)
    link, = r.document.retention_readings.values()
    assert r.value == 8 and [a.id for a in r.answer.assumptions] == ["full-collection-retained"]
    assert not solve(text, reg, premise_readings={link.id: "unresolved"}).answer.committed
    explicit = OUTCOME + "They took home only some of the shells they collected. If " + COMPARE
    partial = solve(explicit, reg)
    assert not partial.answer.committed
    _, fixed = partial.document.retention_readings.values()
    with pytest.raises(ValueError):
        solve(explicit, reg, premise_readings={fixed.id: "complete"})
    assert not solve(explicit, reg, premise_readings={link.id: "complete"}).answer.committed


@pytest.mark.parametrize("change", [
    "They took home all the pears they collected.",
    "They took home all the shells they picked.",
    "They took home every shell they collected yesterday.",
    "They took home all the shells they collected in Paris.",
    "They took home all the red shells they collected.",
    "They took home all the shells they collected. They took home half of the shells they collected.",
    "They take home every shell they collect.",
    "Nora and Sam collected shells together and took home 12 shells total. They took home every shell they collected.",
    "Mira and Leo collected shells together and took home 20 shells total.",
    "They took home all the shells they collected or Mira collected 2 shells.",
])
def test_no_evidence_transfer_across_events(project, change):
    from dataclasses import replace

    for reg in (project.registry, replace(project.registry, retention_reading="word-problem")):
        r = solve(OUTCOME + change + " If " + COMPARE, reg)
        assert not r.answer.committed and not r.answer.clarification, r.answer


@pytest.mark.parametrize("rule", [
    "collection-entire-result", "collection-with-remainder", "collection-partitive-remainder",
    "collection-mixed-result", "retained-proper-subset", "retained-fraction",
    "retained-entire-collection", "retained-every-member", "retained-with-exclusion",
])
def test_clean_generation(project, rule):
    from rulekit.generation import generate_candidate
    from rulekit.validation.generation_coverage import SEEDS

    for seed in SEEDS:
        c = generate_candidate(project, rule_id="arithmetic/" + rule, seed=seed, generation_mode="strict")
        assert c.clean_reading and c.target_status == "matched" and not c.grammar_deficiencies, c.sentence


def test_separate_event_coordinates_remain_local(project):
    from dataclasses import replace
    from rulekit.server.field import field_evidence

    text = ("Mira and Leo collected shells together in Rome yesterday "
            "and took home 20 shells total in Paris today. If " + COMPARE)
    r = solve(text, replace(project.registry, retention_reading="word-problem"))
    assert not r.answer.committed
    source, result = field_evidence(r)["groups"]
    assert (source["site"], source["anchor"], source["value"]) == ("rome", "yesterday", None)
    assert (result["site"], result["anchor"], result["value"]) == ("paris", "today", 20)
    assert result["source_event"] == source["event"] != result["event"]


@pytest.mark.parametrize("subject", ["They", "Leo and Mira"])
def test_two_stated_totals_remain_distinct(project, subject):
    text = f"Mira and Leo collected 24 shells together. {subject} took home 20 shells total. "
    for question, expected in ((RETAINED, 20), (ASK, 24), ("If " + COMPARE, 10)):
        r = solve(text + question, project.registry)
        assert r.value == expected and not r.answer.assumptions, r.answer.reason
        if expected == 10:
            assert [getattr(f, "verb", None) for f in r.answer.proof.steps[-1].evidence] == [
                "collect", "collect"]
    altered = text + "If they left 4 shells behind and " + COMPARE
    assert not solve(altered, project.registry).answer.committed


def test_convention_is_an_explicit_project_policy(project, tmp_path):
    import os
    from rulekit.data.project import ValidationSession

    session = ValidationSession()
    story = OUTCOME + "If " + COMPARE
    fingerprints = set()
    for policy in ("word-problem", "ordinary"):
        root = tmp_path / policy
        root.mkdir()
        packs = [os.path.relpath(p.root, root) for p in project.packs]
        (root / "project.yaml").write_text(
            f"format: rulekit/project@1\nname: demo\npacks: {packs}\nretention_reading: {policy}\n")
        reg = session.project(root).registry
        fingerprints.add(reg.fingerprint)
        assert solve(story, reg).value == (8 if policy == "word-problem" else None)
    assert len(fingerprints) == 2
    assert project.registry.retention_reading == "ordinary"


def test_separate_whole_blocks_a_contradictory_projection(project):
    story = OUTCOME + "They collected 24 shells together. "
    for question, expected, source in ((ASK, 24, 1), (RETAINED, 20, 0)):
        recalled = solve(story + question, project.registry)
        assert recalled.value == expected and not recalled.answer.assumptions
        assert {f.provenance.sentence for step in recalled.answer.proof.steps for f in step.evidence} == {source}
    direct = story + "If " + COMPARE
    r = solve(direct, project.registry)
    assert r.value == 10 and not r.answer.assumptions
    for incompatible in [
        direct.replace("20 shells total", "their entire collection of 20 shells"),
        direct.replace("They collected", "They took home half of the shells they collected. They collected"),
        direct.replace("If Mira", "If they actually took home less and Mira"),
        direct.replace("20 shells total", "their entire collection of 20 shells")
              .replace("They collected 24 shells together", "Mira collected 24 shells"),
    ]:
        assert not solve(incompatible, project.registry).answer.committed


@pytest.mark.parametrize("tail", ["last week", "in the morning", "at a different beach"])
@pytest.mark.parametrize("amount", [12, 20])
def test_unread_competitor_cannot_hide_behind_a_total(project, tail, amount):
    other = OUTCOME.replace("20 shells total", f"{amount} shells total {tail}")
    for story in (OUTCOME + other, other + OUTCOME):
        r = solve(story + "How many shells did Mira and Leo take home in total?", project.registry)
        assert not r.answer.committed


@pytest.mark.parametrize("independent", [
    "Mira is happy. ", "Mira has 3 apples. ",
    OUTCOME.replace("shells", "pears"), OUTCOME.replace("Mira and Leo", "Nora and Sam"),
])
def test_only_operands_relevant_to_this_collection_enter_proof(project, independent):
    story = OUTCOME + "They took home every shell they collected. " + independent
    r = solve(story + "If " + COMPARE, project.registry)
    assert r.value == 8, r.answer.reason
    assert {f.provenance.sentence for step in r.answer.proof.steps for f in step.evidence} == {0, 1, 3}


def _episode(source="", result="", amount=20):
    return OUTCOME.replace("together", "together" + source).replace(
        "20 shells total", f"{amount} shells total{result}")


def test_location_time_and_role_are_independent(project):
    story = _episode(" in Rome yesterday", " in Paris today")
    for question, expected in [
        ("How many shells did Mira and Leo take home in Paris today?", 20),
        ("How many shells did Leo and Mira take home in total?", 20),
        ("How many shells did they take home today?", 20),
        ("How many shells did Mira and Leo take home in Rome yesterday?", None),
        ("How many shells did Mira and Leo take home in Paris yesterday?", None),
        ("How many shells did Mira and Leo take home at Paris today?", None),
        ("Where did Mira and Leo collect shells?", "rome"),
        ("Where did they collect shells?", "rome"),
        ("When did they take home shells?", "today"),
        ("When did they take the shells home?", "today"),
        ("Where did Mira and Leo take home shells today?", "paris"),
        ("When did Mira and Leo take the shells home?", "today"),
        ("When did Mira and Leo collect shells in Rome?", "yesterday"),
        ("When did Mira and Leo collect shells in Paris?", None),
        ("Where did Mira and Nora collect shells?", None),
        ("Where did Mira and Leo collect red shells?", None),
        ("How many shells did Mira and Leo take home today and yesterday?", None),
    ]:
        result = solve(story + question, project.registry)
        assert result.value == expected, (question, result.answer)
        if expected is not None:
            assert result.answer.proof and not result.answer.assumptions
    q = "How many shells did Mira and Leo collect in Rome yesterday?"
    result = solve(story + q, project.registry)
    assert result.answer.clarification and not result.answer.committed
    assert not solve(OUTCOME + q, project.registry).answer.clarification


@pytest.mark.parametrize("modifier", [
    " in Rome", " at the beach", " yesterday", " in Rome yesterday", " last week",
    " in the morning", " in the afternoon",
])
def test_scoped_equation_and_removal(project, modifier):
    story = _episode(modifier)
    extent = "They took home all but 4 of the shells they collected" + modifier + ". "
    question = "If " + COMPARE.replace(" than", modifier + " than").replace("collect?", "collect" + modifier + "?")
    r = solve(story + extent + question, project.registry)
    assert r.value == 10, r.answer.reason
    assert dict(r.answer.proof.steps[0].conclusion.fields)["event"] == "s0:u3"
    assert not r.answer.assumptions
    assert not solve(OUTCOME + extent + question, project.registry).answer.committed
    assert not solve(story + extent + question.replace(modifier + " than", " in Paris than"),
                     project.registry).answer.committed
    assert solve(story + question, project.registry).answer.clarification
    simple = story + "They took home every shell they collected. If " + COMPARE
    assert solve(simple, project.registry).value == 8


@pytest.mark.parametrize("reverse", [False, True])
def test_independent_comparison_and_reference_selection(project, reverse):
    rome, paris = _episode(" in Rome"), _episode(" in Paris", amount=12)
    story = paris + rome if reverse else rome + paris
    extent = "They took home every shell they collected in Rome. "
    q = "If Mira collected 4 more shells in Rome than Leo, how many shells did Leo collect in Rome?"
    r = solve(story + extent + q, project.registry)
    assert r.value == 8, r.answer
    event = r.answer.proof.steps[0].evidence[0].provenance.retention_scope.event
    assert r.answer.proof.steps[0].evidence[1].provenance.retention_scope.antecedent == event
    for change in (q.replace("Rome than", "Paris than"), q.replace(" in Rome than", " than"),
                   q.replace("Rome?", "Paris?")):
        assert not solve(story + extent + change, project.registry).answer.committed
    # The unqualified relative needs its own choice even when the ask identifies one episode.
    unbound = story + extent.replace(" in Rome", "") + q
    ref = solve(unbound, project.registry).answer.clarification
    assert ref and ref.premise_id
    assert solve(unbound, project.registry, premise_readings={ref.premise_id: event}).value == 8
    other = next(o.id for o in ref.options if o.id not in {event, "unresolved"})
    assert not solve(unbound, project.registry, premise_readings={ref.premise_id: other}).answer.committed
    with pytest.raises(ValueError):
        solve(unbound.replace("20", "22"), project.registry, premise_readings={ref.premise_id: event})


def test_event_choices_are_question_local(project):
    from rulekit.server.api import TraceBody, trace_project

    story = _episode(result=" yesterday") + _episode(result=" today", amount=12)
    q = "How many shells did Mira and Leo take home in total?"
    for word, value in (("today", 12), ("yesterday", 20)):
        for marker in ("", "in total "):
            r = solve(story + q.replace("in total", marker + word), project.registry)
            assert r.value == value and not r.answer.assumptions
    trace = trace_project(project, TraceBody(text=story + q))
    request = trace["answer"]["clarification"]
    assert not request.get("premise_id")
    for option, expected in zip(request["options"], [20, 12, 32, None], strict=True):
        selected = trace_project(project, TraceBody(text=story + q, interpretation=option["id"]))
        assert selected["answer"]["value"] == expected
        assert selected["answer"]["clarification"]["selected"] == option["id"]
        changed = solve(story + ASK, project.registry, interpretation=option["id"])
        assert not changed.answer.committed
    # Confirmation of completeness applies only to the chosen occurrence.
    query = story + ASK
    event = solve(query, project.registry).answer.clarification
    first, second, unknown = event.options
    extent = solve(query, project.registry, interpretation=second.id).answer.clarification
    assert extent and extent.premise_id
    choices = {extent.premise_id: "complete"}
    assert solve(query, project.registry, interpretation=second.id, premise_readings=choices).value == 12
    assert not solve(query, project.registry, interpretation=first.id, premise_readings=choices).answer.committed
    assert not solve(query, project.registry, interpretation=unknown.id, premise_readings=choices).answer.committed


def test_restrictions_do_not_authorise_retention_convention(project):
    from dataclasses import replace
    reg = replace(project.registry, retention_reading="word-problem")
    for story in (_episode(" in Rome"), _episode(result=" yesterday")):
        r = solve(story + "If " + COMPARE, reg)
        assert not r.answer.committed and not r.answer.assumptions
        explicit = story + "They took home every shell they collected. If " + COMPARE
        assert solve(explicit, reg).value == 8
    # A different grain, missing restriction or unknown qualifier cannot exclude a rival.
    for other in ("", " in the morning", " last week"):
        story = _episode(result=" yesterday") + _episode(result=other, amount=12)
        assert not solve(story + "How many shells did they take home yesterday?", reg).answer.committed


def test_joint_event_question_generation(project):
    from rulekit.generation.ask_generation import generate_ask_scenario
    from rulekit.validation.generation_coverage import SEEDS

    for ask in project.registry.ask_forms:
        if ask.resolves.get("consumer") != "collection-event":
            continue
        mode = "answerable" if ask.generation.context_required else "ask_only"
        for seed in SEEDS:
            candidate = generate_ask_scenario(project, ask_id=ask.id, seed=seed, scenario_mode=mode)
            assert candidate.target_ask == ask.id
            if mode == "answerable":
                r = solve(candidate.text, project.registry)
                assert r.answer.committed and r.answer.proof, candidate.text
                assert not solve(candidate.question, project.registry).answer.committed


@pytest.mark.parametrize("rival", [
    "Mira and Leo took home 12 shells total yesterday. ",
    "Mira and Leo took home 12 red shells total. ",
    "They took home 20 shells total last week. ",
    "Mira and Leo collected shells together and took home 12 shells total at a different beach. ",
])
def test_incomplete_competitor_preserves_action_and_object_uncertainty(project, rival):
    for story in (OUTCOME + rival, rival + OUTCOME):
        for q in (RETAINED, "How many shells did Mira and Leo take home in total?"):
            assert not solve(story + q, project.registry).answer.committed


def test_competitors_use_the_requested_perspective_and_action(project):
    present = OUTCOME.replace("collected", "collect").replace("took home 20", "take home 12")
    r = solve(present + OUTCOME + RETAINED, project.registry)
    assert r.value == 20, r.answer.reason
    assert solve(OUTCOME + present + RETAINED.replace("did", "do"), project.registry).value == 12
    for text in (_episode(" today", " yesterday"), _episode(result=" tomorrow")):
        assert not solve(text + RETAINED, project.registry).answer.committed


def test_anchored_picking_episode_has_its_own_equation(project):
    story = ("Nora and Sam picked pears together at the park and took home 12 pears total yesterday. "
             "They took home half of the pears they picked at the park. ")
    q = "If Nora picked 4 more pears at the park than Sam, how many pears did Sam pick at the park?"
    result = solve(story + q, project.registry)
    assert result.value == 10, result.answer.reason
    for changed in (q.replace("at the park than", "at the beach than"),
                    q.replace("at the park?", "at the beach?"),
                    q.replace("at the park?", "yesterday?")):
        assert not solve(story + changed, project.registry).answer.committed
