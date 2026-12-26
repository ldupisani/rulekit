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
    assert reviewed.reviewed_counts == dict(raw.counts, approved_discrepancies=1, unresolved_wrong=1)
    assert raw.reviewed_counts == raw.counts
    assert reviewed.to_snapshot() == raw.to_snapshot()
    before = BenchReport([replace(r, outcome="declined", got=None) for r in raw.results], "baseline", 0)
    assert set(diff(before.to_snapshot(), reviewed.to_snapshot()).decl_to_wrong) == {"example-1", "example-2"}
    detail, work = reviewed.summary().split("confident-wrongs")
    assert "raw benchmark score" in detail
    assert "approved DEV discrepancies  1" in detail
    assert "unresolved wrong answers    1" in detail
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


def test_review_requires_exact_scoped_interpretation_even_when_numbers_agree():
    from rulekit.data.schemas import RecurrenceScope

    scope = RecurrenceScope(
        actor="mira", activity="used", item="ribbon", items_per_period=5, period="week",
        duration=3, duration_unit="week", activity_periods=3, selected_periods=3,
        target="whole", basis="activity-total", unit="dollar",
    )
    key, = ROW.assumption_ids
    registered = project(dict(APPROVAL, assumption_scopes={key: scope.model_dump()}))
    row = replace(ROW, assumption_scopes={key: scope})
    raw = BenchReport([row], "fixture", 0)
    reviewed = raw.with_dev_review(registered, "dev-train")
    assert reviewed.reviewed_counts["unresolved_wrong"] == 0
    assert reviewed.to_snapshot() == raw.to_snapshot()
    assert "assumption_scopes" not in reviewed.to_snapshot()["items"][ROW.id]
    for changes in (dict(actor="dara"), dict(target="remaining"), dict(period="day", duration_unit="day"),
                    dict(basis="explicit-span"), dict(basis="per-period", selected_periods=1)):
        changed = replace(row, assumption_scopes={key: scope.model_copy(update=changes)})
        report = BenchReport([changed], "fixture", 0).with_dev_review(registered, "dev-train")
        assert report.reviewed_counts["unresolved_wrong"] == 1
        assert not report.approvals
    assert not BenchReport([ROW], "fixture", 0).with_dev_review(registered, "dev-train").approvals
    assert not raw.with_dev_review(project(APPROVAL), "dev-train").approvals
    with pytest.raises(ValidationError):
        project(dict(APPROVAL, assumption_scopes={"unknown": scope}))
    with pytest.raises(ValidationError):
        RecurrenceScope(**{**scope.model_dump(), "selected_periods": 1})


@pytest.mark.parametrize("changes", [
    {"dataset": "unknown"}, {"slice": "test"}, {"slice": "dev-holdout"},
    {"published": 45}, {"accepted": float("inf")}, {"accepted": True},
    {"approved_by": " "}, {"justification": ""}, {"approved_on": "unknown"},
    {"assumptions": ["duplicate", "duplicate"]},
])
def test_register_rejects_invalid_or_unattributed_entries(changes):
    with pytest.raises(ValidationError):
        project({**APPROVAL, **changes})


def test_dev_validation_carries_the_review_breakdown_without_changing_the_snapshot(monkeypatch, tmp_path):
    from pathlib import Path
    from rulekit.data import project as project_module
    from rulekit.harness import bench, firewall
    from rulekit.validation import dev

    training = tmp_path / "invented.parquet"
    training.write_bytes(b"synthetic fixture")
    fixture = SimpleNamespace(doc=project(APPROVAL), registry=None, root=tmp_path)
    raw = BenchReport([ROW], "fixture", 0)
    sample = firewall.BenchItem(ROW.id, "Invented text.", ROW.expected)
    monkeypatch.setattr(project_module, "load_project", lambda _: fixture)
    monkeypatch.setattr(firewall, "load_dataset", lambda *args, **kwargs: [sample])
    monkeypatch.setattr(firewall, "slice_items", lambda items, *_: items)
    monkeypatch.setattr(bench, "run_suite", lambda *args, **kwargs: raw)
    root = Path(bench.__file__).resolve().parents[3]
    run = dev.evaluate(root, training, "dev-train", 1)
    assert run["counts"] == dict(raw.counts, approved_discrepancies=1, unresolved_wrong=0)
    assert run["snapshot"] == raw.to_snapshot()
    assert dev.evaluate(root, training, "dev-holdout", 1)["counts"] == raw.counts


def test_duplicate_approval_is_an_error():
    with pytest.raises(ValidationError, match="duplicate DEV approval"):
        project(APPROVAL, APPROVAL)


def test_designer_reviews_only_the_inspectable_training_report(monkeypatch):
    from rulekit.server import api

    report = BenchReport([ROW], "fixture", 0)
    state = SimpleNamespace(
        project=SimpleNamespace(doc=project(APPROVAL), dataset_items=lambda _, *, spend_test_look: [ROW]),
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
