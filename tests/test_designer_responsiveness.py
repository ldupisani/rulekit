"""Designer reads stay independent of expensive catalogs and review replay."""

import asyncio
import json
from copy import deepcopy
from threading import Event
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from rulekit.generation.exploration import (
    GenerationError,
    exploration_failure_path,
    exploration_path,
    read_exploration_events,
    read_exploration_failures,
)
from rulekit.generation.reviews import _raw_reviews, review_path
from rulekit.server.read_worker import ReadWorker


async def get(application, url, *, expected_status=200):
    path = urlsplit(url)
    messages = []
    received = False

    async def receive():
        nonlocal received
        if not received:
            received = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await asyncio.Event().wait()

    async def send(message):
        messages.append(message)

    await application({
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1", "method": "GET", "scheme": "http",
        "path": path.path, "raw_path": path.path.encode(),
        "query_string": path.query.encode(), "root_path": "", "headers": [],
        "client": ("127.0.0.1", 1), "server": ("localhost", 80),
    }, receive, send)
    assert messages[0]["status"] == expected_status
    return json.loads(b"".join(m.get("body", b"") for m in messages))


def test_probe_progress_is_live_and_scoped_to_the_running_read(monkeypatch, tmp_path):
    pytest.importorskip("fastapi", reason="Designer API requires the server extra")
    pytest.importorskip("markdown_it", reason="Designer help requires the server extra")
    from rulekit.generation.catalog_cache import catalogue_items
    from rulekit.server import api, app

    monkeypatch.setattr(app, "ServerState", lambda _: SimpleNamespace(project=object()))
    application = app.create_app(tmp_path)
    started, release = Event(), Event()
    requests = []

    def read(project, *, include_placements):
        requests.append(project)
        for rule in catalogue_items("compatibility", ["one", "two", "three"]):
            if rule == "two":
                started.set()
                assert release.wait(5)
        if len(requests) == 2:
            raise GenerationError("invalid catalogue")
        return {"rules": [], "fillers": []}

    monkeypatch.setattr(api, "exploration_status", read)

    async def check():
        progress = "/api/generation/exploration/progress?progress_id="
        url = "/api/generation/exploration?view=workbench&progress_id=first"
        job = asyncio.create_task(get(application, url))
        try:
            assert await asyncio.to_thread(started.wait, 3)
            assert await asyncio.wait_for(get(application, progress + "first"), 2) == {
                "stage": "compatibility", "completed": 1, "total": 3,
            }
            assert await get(application, progress + "other") == {}
            assert not job.done() and len(requests) == 1
        finally:
            release.set()
        assert await job == {"rules": [], "fillers": []}
        assert await get(application, progress + "first") == {}
        assert await get(application, url, expected_status=422) == {"detail": "invalid catalogue"}
        assert await get(application, progress + "first") == {}

    asyncio.run(check())


def test_designer_probe_loading_controls():
    import shutil
    import subprocess
    from pathlib import Path

    if not shutil.which("node"):
        pytest.skip("Designer control test requires Node")
    subprocess.run(["node", Path(__file__).with_name("designer_probe_progress.cjs")], check=True)


def test_recorded_inbox_and_ask_selector_skip_replay(monkeypatch, tmp_path):
    pytest.importorskip("fastapi", reason="Designer API requires the server extra")
    pytest.importorskip("markdown_it", reason="Designer help requires the server extra")
    from rulekit.server import api, app

    project = SimpleNamespace(source_index=None)
    monkeypatch.setattr(app, "ServerState", lambda _: SimpleNamespace(project=project))
    rows = [{"id": "recorded", "verdict": "invalid"}, {"id": "current", "verdict": "valid"}]
    monkeypatch.setattr(api, "read_review_history", lambda *args: [dict(row) for row in rows])
    calls = []

    def evidence(_):
        calls.append("evidence")
        return {"groups": [], "summary": {}, "targets": {}}

    def replay(_, review):
        calls.append(review["id"])
        return {"status": "regressed", "detail": "changed"}

    monkeypatch.setattr(api, "ask_review_evidence", evidence)
    monkeypatch.setattr(api, "premise_review_evidence", evidence)
    monkeypatch.setattr(api, "review_replay", replay)
    monkeypatch.setattr(api, "list_ask_availability", lambda _: [])
    rule = {
        "id": "rule", "generation": "premise", "supported": True,
        "status": "reviewed", "generated_count": 1, "failed_count": 0,
        "reviewed_count": 1, "validated_count": 0, "structural_covered": 1,
        "structural_total": 2, "signature_counts": {"surface:base": 1},
        "profile": {"phenomena": [], "categories": ["noun"], "fact_types": [], "slot_types": []},
    }
    exploration = {
        "rules": [rule, {**rule, "id": "other"}],
        "fillers": [{"identity": "object", "compatible_rules": ["other"]}],
    }
    monkeypatch.setattr(api, "exploration_status", lambda *args, **kwargs: deepcopy(exploration))
    application = app.create_app(tmp_path)

    async def check():
        assert (await get(application, "/api/generation/asks?include_evidence=false"))["asks"] == []
        recorded = await get(application, "/api/generation/recorded-history?view=attention")
        assert [row["id"] for row in recorded["reviews"]] == ["recorded"]
        assert calls == []
        verified = await get(application, "/api/generation/history?view=attention")
        assert [row["id"] for row in verified["reviews"]] == ["recorded", "current"]
        assert calls == ["evidence", "evidence", "current"]
        assert verified["reviews"][0]["attention_reasons"] == recorded["reviews"][0]["attention_reasons"]
        assert verified["reviews"][1]["attention_reasons"] == [
            {"code": "regressed", "source": "current_replay", "detail": "changed"}
        ]
        assert await get(application, "/api/generation/exploration") == exploration
        workbench = await get(application, "/api/generation/exploration?view=workbench")
        assert "signature_counts" not in workbench["rules"][0]
        assert workbench["rules"][0]["profile"]["categories"] == ["noun"]
        assert workbench["fillers"] == [{"identity": "object", "compatible_rule_indices": [1]}]

    asyncio.run(check())


def test_cancelled_read_keeps_its_lane_until_worker_finishes():
    async def check():
        release = Event()
        started = asyncio.Event()
        loop = asyncio.get_running_loop()
        completed = []

        @ReadWorker().wrap
        def endpoint(value):
            if value == 1:
                loop.call_soon_threadsafe(started.set)
                assert release.wait(2)
            completed.append(value)
            return value

        first = asyncio.create_task(endpoint(1))
        try:
            await asyncio.wait_for(started.wait(), 2)
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            second = asyncio.create_task(endpoint(2))
            await asyncio.sleep(0)
            assert not second.done()
            assert completed == []
        finally:
            release.set()
        assert await asyncio.wait_for(second, 2) == 2
        assert completed == [1, 2]

    asyncio.run(check())


def test_incomplete_review_append_does_not_hide_complete_rows(tmp_path):
    project = SimpleNamespace(root=tmp_path)
    path = review_path(project)
    path.parent.mkdir()
    path.write_bytes(b'{"id":"complete"}\n{"id":"unfinished')
    assert _raw_reviews(project) == [{"id": "complete"}]


@pytest.mark.parametrize(("ledger_path", "read"), [
    (exploration_path, read_exploration_events),
    (exploration_failure_path, read_exploration_failures),
])
def test_exploration_read_can_overlap_an_append(tmp_path, ledger_path, read):
    project = SimpleNamespace(root=tmp_path)
    path = ledger_path(project)
    path.parent.mkdir()
    path.write_bytes(b'{"id":"unfinished')
    assert read(project) == []
    path.write_bytes(b'{"id":"corrupt\n')
    with pytest.raises(GenerationError, match="invalid exploration"):
        read(project)


@pytest.fixture
def review_panel(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from rulekit.server import api, review_refresh

    registry = SimpleNamespace(fingerprint="rules", rules=[SimpleNamespace(id="p")],
                               asks=[SimpleNamespace(id="q")])
    project = SimpleNamespace(root=tmp_path, source_index=None, registry=registry)
    path = review_path(project)
    path.parent.mkdir()
    # Exercise the real history fold, grouping and HTTP response. No expensive
    # generation catalogue is needed to inspect the statuses of the groups.
    monkeypatch.setattr(review_refresh, "availability_snapshot", lambda project: ({}, {}, {}))
    monkeypatch.setattr(review_refresh, "coverage_report",
                        lambda project, ask, a, premise, p, **kwargs: {"ask": ask, "premise": premise})

    def connect():
        router = api.build_router(SimpleNamespace(project=project), background_reads=True)
        read = next(route.endpoint for route in router.routes if route.path.endswith("/review-panel"))

        def panel(view="validated", since="", **params):
            return json.loads(read(view=view, since=since, **params).body)
        return panel

    def save(*rows):
        with path.open("a") as stream:
            for row in rows:
                stream.write(json.dumps({"sentence": "Example.", "verdict": "valid", **row}) + "\n")

    return project, connect, save


def _wait_for_panel(panel, initial, view="validated"):
    from time import monotonic, sleep

    response = initial
    deadline = monotonic() + 5
    while not (response["ready"] or response["error"]):
        assert monotonic() < deadline, response
        sleep(0.01)
        response = panel(view, since=response["token"])
    return response


def test_review_tabs_share_one_check_and_keep_archived_changes_out_of_inbox(review_panel, monkeypatch):
    from rulekit.generation import reviews

    _, connect, save = review_panel
    save({"id": "old", "target_rule": "p"},
         {"id": "closed", "target_rule": "p", "resolves": "old"},
         {"id": "open", "target_rule": "p", "context_before": ["Earlier."]},
         {"id": "issue", "verdict": "unclear"},
         {"id": "ask", "ask_scenario": {"target_ask": "q", "text": "Earlier. What?",
                                       "reference_year": 2024, "interpretation": "selected"}})
    release, started = Event(), Event()
    calls = []

    def replay(_, row):
        calls.append(row["id"])
        if row["id"] == "closed":
            started.set()
            assert release.wait(5)
        if row["id"] == "ask":
            return {"status": "current", "detail": "ok"}
        return {"status": "regressed", "detail": "changed", "changes": ["changed"]}

    monkeypatch.setattr(reviews, "compute_review_replay", replay)
    panel = connect()
    try:
        inbox = panel("attention")
        assert not inbox["ready"] and inbox["page"]["total"] == 1
        assert started.wait(5)
        preview = panel()
        assert "coverage" not in preview and not preview["ready"]
        assert preview["recorded"]["premise"][0]["examples"][0]["text"] == "Earlier. Example."
        ask, = preview["recorded"]["ask"][0]["examples"]
        assert (ask["text"], ask["reference_year"], ask["interpretation"]) == (
            "Earlier. What?", 2024, "selected")
        progress = panel(since=preview["token"])
        assert progress["completed"] == 2 and progress["total"] == 3
        assert "recorded" not in progress
        partial = panel("attention", since=inbox["token"])
        assert [r["id"] for r in partial["page"]["reviews"]] == ["issue", "open"]
        assert "page" not in panel("attention", since=partial["token"])
        assert panel("archive", limit=1, offset=1)["page"]["reviews"][0]["id"] == "issue"
    finally:
        release.set()
    report = _wait_for_panel(panel, preview)["coverage"]
    statuses = {rid: status for group in report["premise"]["groups"]
                for rid, status in group["review_statuses"].items()}
    assert statuses == {"closed": "retired", "open": "regressed"}
    assert report["ask"]["groups"][0]["replay_status"] == "current"
    assert panel("attention")["page"]["total"] == 2
    archived = panel("archive")["page"]["reviews"]
    assert not archived[-1]["attention_reasons"]
    assert archived[-2]["attention_reasons"][0]["source"] == "current_replay"
    assert calls == ["ask", "open", "closed"]


def test_in_flight_edit_supersedes_snapshot_and_failed_checks_can_retry(review_panel, monkeypatch):
    from rulekit.generation import reviews

    _, connect, save = review_panel
    save({"id": "original", "target_rule": "p"})
    release, started = Event(), Event()
    calls = []

    def replay(_, row):
        calls.append(row["id"])
        if row["id"] == "original":
            started.set()
            assert release.wait(5)
            return {"status": "regressed", "detail": "obsolete"}
        if len(calls) == 2:
            raise RuntimeError("refresh interrupted")
        return {"status": "current", "detail": "ok"}

    monkeypatch.setattr(reviews, "compute_review_replay", replay)
    panel = connect()
    try:
        first = panel()
        assert started.wait(5)
        save({"id": "edit", "supersedes": "original", "target_rule": "p"})
        second = panel(since=first["token"])
        assert second["token"] != first["token"]
        assert second["recorded"]["premise"][0]["examples"][0]["id"] == "edit"
    finally:
        release.set()
    error = _wait_for_panel(panel, second)
    assert "refresh interrupted" in error["error"] and "coverage" not in error
    final = _wait_for_panel(panel, panel())
    assert final["coverage"]["premise"]["groups"][0]["review_statuses"] == {"edit": "current"}
    assert panel("attention")["page"]["total"] == 0
    assert calls == ["original", "edit", "edit"]


def test_review_reuse_requires_same_scope_registry_and_fixtures(review_panel, monkeypatch, tmp_path):
    from rulekit.generation import reviews

    project, connect, save = review_panel
    project.registry._disk_revision = project.registry.fingerprint
    monkeypatch.setenv("RULEKIT_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("RULEKIT_TEST_CACHE", "1")
    calls = []

    def replay(_, row):
        calls.append(row["ask_scenario"]["reference_year"])
        return {"status": "current", "detail": "ok"}

    monkeypatch.setattr(reviews, "compute_review_replay", replay)

    def check(panel):
        result = _wait_for_panel(panel, panel())
        assert result["ready"]
        return result["metrics"]

    ask = {"target_ask": "q", "text": "What?", "reference_year": 2024}
    save({"id": "first", "ask_scenario": ask})
    assert check(connect())["misses"] == 1
    panel = connect()
    assert check(panel)["hits"] == 1
    assert calls == [2024]
    save({"id": "second", "ask_scenario": {**ask, "reference_year": 2025}})
    metrics = check(panel)
    assert (metrics["hits"], metrics["misses"], metrics["invalidated"]) == (1, 1, 0)
    assert calls == [2024, 2025]
    (tmp_path / "generation.yaml").write_text("changed")
    assert check(panel)["invalidated"] == 2
    project.registry.fingerprint = project.registry._disk_revision = "updated"
    assert check(panel)["invalidated"] == 2
    assert calls == [2024, 2025, 2025, 2024, 2025, 2024]


def test_catalog_and_checks_overlap_but_coverage_requires_both(review_panel, monkeypatch):
    from rulekit.server import review_refresh

    _, connect, save = review_panel
    save({"id": "open", "target_rule": "p"})
    started, release = Event(), Event()

    def catalog(project):
        started.set()
        assert release.wait(5)
        return {}, {}, {"premise_availability_s": 0.1, "ask_availability_s": 0.2}

    def replay(project, row):
        assert started.wait(5)
        return {"status": "current", "detail": "ok"}

    monkeypatch.setattr(review_refresh, "availability_snapshot", catalog)
    monkeypatch.setattr(review_refresh.reviews, "compute_review_replay", replay)
    panel = connect()
    try:
        preview = panel()
        inbox = _wait_for_panel(panel, panel("attention"), "attention")
        assert inbox["ready"] and not panel(since=preview["token"])["ready"]
        assert inbox["metrics"]["replays"] == {"premise": 1}
    finally:
        release.set()
    metrics = _wait_for_panel(panel, preview)["metrics"]
    assert metrics["hits"] == 0 and metrics["misses"] == 1
    assert metrics["ask_availability_s"] == 0.2
    assert metrics["total_s"] >= metrics["checked_s"] >= metrics["replay_s"] + metrics["prepare_s"]
