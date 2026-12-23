"""Rule coverage preserves each judgment and never supplies an omitted referent."""
import json
import subprocess
from dataclasses import replace
from pathlib import Path
from shutil import copy2, which

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario, generate_candidate
from rulekit.generation import reviews
from rulekit.generation.review_coverage import review_evidence
from rulekit.generation.reviews import (
    append_review, ask_review_evidence, delete_review, premise_review_evidence,
    read_review_history, resolve_review, review_path, update_review,
)
from rulekit.generation.workbench import build_review_record_from_candidate


@pytest.fixture(scope="module")
def curated():
    return load_project("projects/curated")


@pytest.fixture
def project(curated, tmp_path):
    copy2(curated.root / "generation.yaml", tmp_path / "generation.yaml")
    return replace(curated, root=tmp_path)


def premise(project):
    sample = generate_candidate(project, rule_id="arithmetic/stated-age", seed=123)
    return build_review_record_from_candidate(sample.to_json(), verdict="valid")


def target(coverage, rule_id):
    row, = [row for row in coverage["rules"] if row["id"] == rule_id]
    return row


def test_empty_history_starts_from_the_registry_and_keeps_non_generators(project):
    report = review_evidence(project)
    for kind, registry in (("premise", project.registry.rules), ("ask", project.registry.asks)):
        coverage = report[kind + "_coverage"]
        assert [r["id"] for r in coverage["rules"]] == sorted(r.id for r in registry)
        assert coverage["summary"]["total"] == coverage["summary"]["never_reviewed"] == len(registry)
        assert not coverage["examples"] and not coverage["former_rules"]
        assert not coverage["summary"]["with_evidence"]
    rules = report["premise_coverage"]
    assert target(rules, "arithmetic/group-total-trailing")["status"] == "reader_only"
    for id_ in ["arithmetic/dangling-comparative-relation", "arithmetic/dangling-comparative-safety"]:
        assert target(rules, id_)["status"] == "intentional_diagnostic"
    # Empty emits alone does not imply an intentional decline.
    assert target(rules, "logic-arithmetic/dated-location-arrival")["status"] == "unvalidated"
    assert "members" in target(rules, "arithmetic/absent-proportion")["optional_slots"]
    assert not review_path(project).exists()


def test_cross_signature_resolution_preserves_both_directions_and_exact_context(project):
    valid = premise(project)
    old = append_review(project, valid.model_copy(update={
        "verdict": "invalid", "context_before": ["Mira was at the library yesterday."],
        "context_after": ["She returned today."],
    }))
    new = append_review(project, valid)
    before = review_path(project).read_bytes()
    partial = review_evidence(project)["premise_coverage"]
    row = target(partial, valid.target_rule)
    assert row["status"] == "partially_validated"
    assert row["active_count"] == 2 and row["validated_count"] == 1
    assert len(row["signatures"]) == 2
    assert review_path(project).read_bytes() == before

    marker = resolve_review(project, old["id"], "Reviewed in isolation.", replacement_review_id=new["id"])
    assert review_path(project).read_bytes().startswith(before)
    current = review_evidence(project)
    coverage = current["premise_coverage"]
    row = target(coverage, valid.target_rule)
    assert row["status"] == "validated"
    assert (row["active_count"], row["validated_count"], row["archived_count"]) == (1, 1, 1)
    assert current["premise_summary"]["group_count"] == 1
    assert {g["replay_status"] for g in current["premise_groups"]} == {"current", "archived"}
    archive = coverage["examples"][marker["id"]]
    assert archive["context_before"] == old["context_before"]
    assert archive["context_after"] == old["context_after"]
    assert archive["verdict"] == "invalid"
    assert archive["links"] == [{"relation": "Replaced by", "id": new["id"]}]
    fresh = coverage["examples"][new["id"]]
    assert fresh["links"] == [{"relation": "Replaces", "id": marker["id"]}]
    assert not fresh.get("context_before")
    assert fresh["facts"][0]["fields"] == new["premise_evidence"]["facts"][0]["fields"]
    assert len(read_review_history(project)) == 2


def test_updates_follow_edited_and_resolved_ids_but_do_not_validate_old_shape(project):
    valid = premise(project)
    prior = append_review(project, valid.model_copy(update={"verdict": "invalid", "requested_bindings": {}}))
    fresh = append_review(project, valid.model_copy(update={"updates_review_id": prior["id"]}))
    edited = update_review(project, prior["id"], "unclear", "Original wording unclear.")
    closed = resolve_review(project, edited["id"], "A different example was checked.")
    coverage = review_evidence(project)["premise_coverage"]
    assert coverage["examples"][fresh["id"]]["links"] == [{"relation": "Updates", "id": closed["id"]}]
    assert coverage["examples"][closed["id"]]["links"] == [{"relation": "Updated by", "id": fresh["id"]}]
    delete_review(project, fresh["id"])
    report = review_evidence(project)
    row = target(report["premise_coverage"], valid.target_rule)
    assert row["status"] == "unvalidated" and row["active_count"] == 0
    assert report["premise_summary"]["action_count"] == 0
    assert not report["premise_coverage"]["examples"][closed["id"]].get("links")


def test_ids_quoted_in_resolution_notes_are_only_citations(project):
    valid = premise(project)
    source = append_review(project, valid.model_copy(update={"verdict": "invalid"}))
    cited = append_review(project, valid)
    other = append_review(project, valid.model_copy(update={"target_rule": "arithmetic/other"}))
    closed = resolve_review(project, source["id"], f"Compare {cited['id']} and {other['id']}.")
    examples = review_evidence(project)["premise_coverage"]["examples"]
    assert examples[closed["id"]]["links"] == [{"relation": "Resolution cites", "id": cited["id"]}]
    assert examples[cited["id"]]["links"] == [{"relation": "Cited by", "id": closed["id"]}]
    assert "links" not in examples[other["id"]]


def test_passing_example_cannot_hide_an_unresolved_regression_on_the_same_shape(project):
    valid = premise(project)
    first = append_review(project, valid)
    changed = valid.model_copy(deep=True)
    changed.premise_evidence.facts[0]["fields"]["value"] = 999
    drift = append_review(project, changed)
    group, = premise_review_evidence(project)["groups"]
    assert group["canonical_review_id"] == first["id"]
    assert group["review_statuses"][drift["id"]] == "regressed"
    assert group["review_changes"].keys() == {drift["id"]}
    assert group["review_changes"][drift["id"]]
    coverage = review_evidence(project)["premise_coverage"]
    assert target(coverage, valid.target_rule)["status"] == "regressed"
    assert target(coverage, valid.target_rule)["issue_count"] == 1
    resolve_review(project, drift["id"], "Old contract retired.")
    assert target(review_evidence(project)["premise_coverage"], valid.target_rule)["status"] == "validated"


def test_resolution_during_replay_appears_only_in_the_next_snapshot(project, monkeypatch):
    valid = premise(project)
    issue = append_review(project, valid.model_copy(update={"verdict": "unclear"}))
    append_review(project, valid)
    replay = reviews.review_replay

    def close_during_replay(project, review):
        monkeypatch.setattr(reviews, "review_replay", replay)
        resolve_review(project, issue["id"], "Different reviewer checked the wording.")
        return replay(project, review)

    monkeypatch.setattr(reviews, "review_replay", close_during_replay)
    first = review_evidence(project)["premise_coverage"]
    assert issue["id"] in first["examples"]
    row = target(first, valid.target_rule)
    assert row["status"] == "partially_validated" and row["issue_count"] == 1
    assert row["validated_count"] == row["active_count"] == 1
    second = review_evidence(project)["premise_coverage"]
    assert issue["id"] not in second["examples"]
    assert target(second, valid.target_rule)["status"] == "validated"


def test_reusing_replays_keeps_the_exact_context_and_registry(project, monkeypatch):
    calls = []

    def replay(project, row):
        calls.append(row["id"])
        return {"status": "current", "detail": "checked"}

    monkeypatch.setattr(reviews, "_REVIEW_REPLAY_CACHE", {})
    monkeypatch.setattr(reviews, "replay_premise_review", replay)
    row = {"id": "first", "target_rule": "example", "context_before": ["Mira arrived today."]}
    reviews.review_replay(project, row)
    for i in range(1500):
        reviews.review_replay(project, {**row, "id": str(i)})
    reviews.review_replay(project, row)
    assert calls.count("first") == 1
    reviews.review_replay(project, {**row, "context_before": ["Mira arrived yesterday."]})
    changed = replace(project, registry=replace(project.registry, fingerprint="changed"))
    reviews.review_replay(changed, row)
    assert calls.count("first") == 3


def test_replacement_needs_a_different_passing_review_of_the_same_rule(project):
    valid = premise(project)
    source = append_review(project, valid)
    failed = append_review(project, valid.model_copy(update={"verdict": "invalid"}))
    unrelated = append_review(project, valid.model_copy(update={"target_rule": "arithmetic/other"}))
    before = review_path(project).read_bytes()
    for id_ in ("missing", source["id"], failed["id"], unrelated["id"]):
        with pytest.raises(ValueError, match="replacement"):
            resolve_review(project, source["id"], "Rejected link.", replacement_review_id=id_)
    assert review_path(project).read_bytes() == before
    coverage = review_evidence(project)["premise_coverage"]
    assert [r["id"] for r in coverage["former_rules"]] == ["arithmetic/other"]


def test_ask_coverage_preserves_modes_year_and_premise_scope(project):
    rule = "ask/how-old-is"
    alone, paired = [
        build_review_record_from_candidate(
            generate_ask_scenario(
                project, ask_id=rule, seed=42, scenario_mode=mode, reference_year=2028,
                locked_bindings={"verb": "is", "who": "Cato"},
            ).to_json(),
            verdict="valid",
        ) for mode in ("ask_only", "answerable")
    ]
    paired.verdict = "invalid"
    old = append_review(project, paired)
    fresh = append_review(project, alone)
    row = target(review_evidence(project)["ask_coverage"], rule)
    assert row["status"] == "partially_validated" and len(row["signatures"]) == 2
    resolve_review(project, old["id"], "Separate standalone check.", replacement_review_id=fresh["id"])
    report = review_evidence(project)
    coverage = report["ask_coverage"]
    assert target(coverage, rule)["active_count"] == 1
    saved = coverage["examples"][fresh["id"]]["scenario"]
    assert saved["premises"] == [] and saved["reference_year"] == 2028
    assert saved["query"] == alone.ask_scenario.query
    statuses = {g["scenario_mode"]: g["replay_status"] for g in ask_review_evidence(project)["groups"]}
    assert statuses == {"ask_only": "current", "answerable": "archived"}
    assert not report["premise_coverage"]["examples"]


@pytest.mark.skipif(not which("node"), reason="Designer interaction check needs Node")
def test_designer_coverage_navigation(project):
    sample = premise(project)
    old = append_review(project, sample.model_copy(update={
        "verdict": "invalid", "context_before": ["Mira waited yesterday."],
    }))
    new = append_review(project, sample)
    resolve_review(project, old["id"], "The context changed.", replacement_review_id=new["id"])
    ask = generate_ask_scenario(project, ask_id="ask/how-old-is", seed=42, scenario_mode="ask_only")
    append_review(project, build_review_record_from_candidate(ask.to_json(), verdict="valid"))
    subprocess.run(
        ["node", Path(__file__).with_name("designer_rule_coverage.cjs")],
        input=json.dumps(review_evidence(project)), text=True, check=True,
    )
