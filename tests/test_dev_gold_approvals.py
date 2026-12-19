"""A reviewed disagreement changes the worklist only."""

from dataclasses import replace
from threading import Lock
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from rulekit.data.schemas import ProjectDoc
from rulekit.harness.bench import BenchReport, ItemResult
from rulekit.harness.snapshot import diff


APPROVAL = dict(
    dataset="invented", slice="dev-train", item_id="example-1",
    published=15, accepted=45, assumptions=["same-composition"],
    justification="The total covers three equal orders.", approved_by="Reviewer",
    approved_on="2026-01-15",
)
ROW = ItemResult("example-1", "wrong", 15.0, 45.0, assumption_ids=("same-composition",))


def project(*entries):
    return ProjectDoc(
        format="rulekit/project@1", name="example", packs=[],
        datasets={"invented": {"train": {"parquet": "invented.parquet"}}},
        approved_dev_discrepancies=list(entries),
    )


def test_review_leaves_raw_gate_and_unrelated_failures_intact():
    raw = BenchReport([ROW, replace(ROW, id="example-2")], "fixture", 0)
    reviewed = raw.with_dev_review(project(APPROVAL), "dev-train")
    assert reviewed.counts == raw.counts and reviewed.counts["wrong"] == 2
    assert reviewed.precision == raw.precision == 0
    assert reviewed.aggregates()["approved_discrepancies"] == 1
    assert reviewed.aggregates()["unresolved_wrong"] == 1
    assert reviewed.to_snapshot() == raw.to_snapshot()
    before = BenchReport([replace(r, outcome="declined", got=None) for r in raw.results], "baseline", 0)
    assert set(diff(before.to_snapshot(), reviewed.to_snapshot()).decl_to_wrong) == {"example-1", "example-2"}
    detail, work = reviewed.summary().split("confident-wrongs")
    assert "example-1" in detail and "Reviewer" in detail
    assert "example-1" not in work and "example-2" in work
    assert "example-1" not in reviewed.summary(items_visible=False)


@pytest.mark.parametrize("target", ["dev", "dev-holdout", "test", "suite", None])
def test_approval_cannot_travel_between_slices(target):
    raw = BenchReport([ROW], "fixture", 0)
    other = raw.with_dev_review(project(APPROVAL), target)
    assert other.aggregates() == raw.aggregates()
    assert not other.approvals


@pytest.mark.parametrize("changes", [
    {"id": "different"}, {"got": 45.000001}, {"expected": 14.99},
    {"assumption_ids": ()}, {"assumption_ids": ("same-composition", "extra")},
])
def test_changed_discrepancy_needs_a_fresh_review(changes):
    report = BenchReport([replace(ROW, **changes)], "fixture", 0)
    assert report.with_dev_review(project(APPROVAL), "dev-train").aggregates()["unresolved_wrong"] == 1


def test_duplicate_results_are_never_approved():
    report = BenchReport([ROW, ROW], "fixture", 0)
    assert report.with_dev_review(project(APPROVAL), "dev-train").approvals == {}


@pytest.mark.parametrize("changes", [
    {"dataset": "unknown"}, {"slice": "test"}, {"slice": "dev-holdout"},
    {"published": 45}, {"accepted": float("inf")}, {"accepted": True},
    {"approved_by": " "}, {"justification": ""}, {"approved_on": "unknown"},
    {"assumptions": ["duplicate", "duplicate"]},
])
def test_register_rejects_invalid_or_unattributed_entries(changes):
    with pytest.raises(ValidationError):
        project({**APPROVAL, **changes})


def test_duplicate_approval_is_an_error():
    with pytest.raises(ValidationError, match="duplicate DEV approval"):
        project(APPROVAL, APPROVAL)


def test_designer_reviews_only_the_inspectable_training_report(monkeypatch):
    from rulekit.server import api

    report = BenchReport([ROW], "fixture", 0)
    state = SimpleNamespace(
        project=SimpleNamespace(doc=project(APPROVAL), dataset_items=lambda _: [ROW]),
        run_lock=Lock(), registry=None, baselines={},
    )
    monkeypatch.setattr(api, "run_suite", lambda items, reg: report)
    endpoints = {r.path: r.endpoint for r in api.build_router(state).routes}
    body = api.ImpactBody(target="dev-train")
    baseline = endpoints["/api/baseline"](body)
    assert state.baselines["dev-train"] == report.to_snapshot()
    result = endpoints["/api/impact"](body)
    assert result["aggregates"] == baseline["aggregates"]
    assert result["aggregates"]["wrong"] == 1
    assert result["aggregates"]["approved_discrepancies"] == 1
    assert result["aggregates"]["unresolved_wrong"] == 0
    assert result["items"][ROW.id]["approval"]["approved_on"] == APPROVAL["approved_on"]
    assert result["items"][ROW.id]["outcome"] == "wrong"
    held = endpoints["/api/impact"](api.ImpactBody(target="dev-holdout"))
    assert held["items"] is None and held["aggregates"] == report.aggregates()
