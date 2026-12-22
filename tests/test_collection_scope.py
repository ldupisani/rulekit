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
    direct = OUTCOME + "They collected 24 shells together. If " + COMPARE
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
