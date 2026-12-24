"""One non-blocking, revision-pinned review refresh per Designer.

Only complete results go to the coverage renderer. Recorded examples can be
browsed during replay, but they carry no inferred validation status.
"""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import lru_cache
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import logging
import multiprocessing
import os
from pathlib import Path
import sys
from threading import Lock, Thread
from time import perf_counter
from uuid import uuid4

from fastapi.responses import JSONResponse, Response

from .. import cache
from ..data.project import Project, load_project
from ..generation import reviews
from ..generation.ask_verification import control_counts
from ..generation.review_coverage import availability_snapshot, coverage_report

_LOG = logging.getLogger(__name__)


def _stamp(path: Path):
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_ino, stat.st_mtime_ns, stat.st_size


def _revision(project):
    return (project.registry.fingerprint, _stamp(reviews.review_path(project)),
            _stamp(project.root / "generation.yaml"))


def _environment(project):
    # Reference aggregates also depend on the optional DuckDB resolver.
    try:
        resolver = version("duckdb")
    except PackageNotFoundError:
        resolver = None
    fixtures = project.root / "generation.yaml"
    return (str(project.root), project.registry.fingerprint, cache._revision(False), resolver,
            sha256(fixtures.read_bytes()).hexdigest() if fixtures.exists() else None)


@lru_cache(maxsize=1)
def _worker_project(environment):
    try:
        project = load_project(environment[0])
    except Exception as exc:
        raise RuntimeError("Could not reload the live registry in a worker") from exc
    if _environment(project) != environment:
        raise RuntimeError("The on-disk project changed during review replay")
    return project


def _timed_check(project, row):
    controls = Counter()
    token = control_counts.set(controls)
    start = perf_counter()
    try:
        result = reviews.compute_review_replay(project, row)
    finally:
        control_counts.reset(token)
    kind = "ask" if row.get("ask_scenario") else "premise"
    return row["id"], result, kind, perf_counter() - start, controls


def _worker_check(task):
    environment, row = task
    return _timed_check(_worker_project(environment), row)


def _worker_count():
    """Leave CPU capacity for catalogue generation and interactive reads."""
    available = getattr(os, "process_cpu_count", os.cpu_count)() or 1
    try:
        requested = int(os.getenv("RULEKIT_REVIEW_WORKERS", "6"))
    except ValueError:
        requested = 6
    return max(1, min(requested, available - 1))


def _run_checks(project, environment, rows):
    """Only large cold refreshes need subprocesses. Never fork the web server."""
    workers = _worker_count()
    main = getattr(sys.modules["__main__"], "__file__", None)
    if (len(rows) >= 100 and workers > 1 and environment is not None
            and main and Path(main).is_file()):
        try:
            with multiprocessing.get_context("spawn").Pool(workers) as pool:
                yield from pool.imap_unordered(
                    _worker_check, ((environment, row) for row in rows), chunksize=4,
                )
            return
        except (OSError, RuntimeError):
            # A failed pack edit can leave the live registry newer or older
            # than disk. Finish with that exact registry in the parent.
            _LOG.warning("Using in-process review replay", exc_info=True)
    for row in rows:
        yield _timed_check(project, row)


def _preview(project, history):
    """Compact saved examples, without replay, generation search or a verdict roll-up."""
    by_target = {}
    for row in history:
        kind, target = reviews.review_target(row)
        if target:
            scenario = row.get("ask_scenario") or {}
            by_target.setdefault((kind, target), []).append({
                "id": row["id"], "verdict": row["verdict"], "status": row["review_status"],
                "text": scenario.get("text") or " ".join([
                    *(row.get("context_before") or []), row["sentence"],
                    *(row.get("context_after") or []),
                ]),
                "interpretation": scenario.get("interpretation"),
                "reference_year": scenario.get("reference_year"),
            })
    return {
        kind: [{"id": rule.id, "examples": by_target.get((kind, rule.id), [])}
               for rule in sorted(rules, key=lambda r: r.id)]
        for kind, rules in (("premise", project.registry.rules), ("ask", project.registry.asks))
    }


@dataclass
class _Snapshot:
    project: Project
    revision: tuple
    history: list[dict]
    started: float
    metrics: dict = field(default_factory=dict)
    token: str = field(default_factory=lambda: uuid4().hex)
    completed: int = 0
    total: int = 0
    issues: dict[str, str] = field(default_factory=dict)
    error: str = ""
    checked: bool = False
    report: bytes | None = None


class ReviewRefresh:
    """Share work between tabs. Drop obsolete work as soon as a revision changes."""

    def __init__(self):
        self._lock = Lock()
        self._lane = Lock()
        self._current = None
        self._environment = None
        self._results = {}

    def panel(self, project, page, *, view, limit, offset, since):
        with self._lock:
            revision = _revision(project)
            job = self._current
            if (not job or job.project is not project or job.revision != revision
                    or (job.error and not since)):
                start = perf_counter()
                history = reviews.read_review_history(project, 100_000)
                reason = ("initial" if job is None else "retry" if job.error else
                          "project" if job.project is not project or job.revision[0] != revision[0]
                          else "fixtures" if job.revision[2] != revision[2] else "history")
                job = _Snapshot(project, revision, history, start,
                                {"history_s": perf_counter() - start, "refresh": reason})
                self._current = job
                Thread(target=self._refresh, args=(job,), daemon=True, name="Review replay").start()
            ready = job.report is not None if view == "validated" else job.checked
            token = (job.token if view == "validated" else
                     f"{job.token}-{view}-{offset}-{limit}-{len(job.issues)}")
            payload = {
                "token": token, "ready": ready, "error": "" if ready else job.error,
                "completed": job.completed, "total": job.total,
            }
            if ready:
                payload["metrics"] = dict(job.metrics)
            issues = dict(job.issues)
        if not ready and since == token:
            return JSONResponse(payload)
        if view == "validated":
            if ready:
                return Response(job.report, media_type="application/json")
            payload["recorded"] = _preview(project, job.history)
        else:
            payload["page"] = page(project, limit, offset, view, replay_current=False,
                                   recorded=job.history, issues=issues)
        return JSONResponse(payload)

    def _refresh(self, job):
        with self._lane:
            if job is not self._current:
                return
            try:
                self._check(job)
            except Exception as exc:
                _LOG.exception("Review refresh failed")
                with self._lock:
                    job.error = f"{type(exc).__name__}: {exc}"

    def _replay(self, job, pool):
        preparing = perf_counter()
        project = job.project
        positive = [r for r in job.history if reviews._is_clean_valid_review(r)]
        retired = {r["id"] for r in positive if reviews._is_resolved_review(r)}
        with self._lock:
            job.total = len(positive)
        persistent = (
            cache.enabled()
            and getattr(project.registry, "_disk_revision", None) == project.registry.fingerprint
        )
        # Synthetic and in-memory registries need not equal their on-disk source.
        environment = _environment(project) if persistent else (id(project), job.revision[2])
        previous = self._results.keys()
        changed = self._environment != environment
        if changed:
            self._environment = environment
            self._results = (cache.get("designer-replay", environment) or {}) if persistent else {}
        keys = {r["id"]: reviews.review_replay_key(project, r) for r in positive}
        invalidated = len(previous) if changed else len(previous - keys.values())
        missing = [r for r in positive if keys[r["id"]] not in self._results]
        done = {r["id"]: self._results[keys[r["id"]]] for r in positive
                if keys[r["id"]] in self._results}
        with self._lock:
            if job is not self._current:
                return
            job.completed = len(done)
            job.metrics["prepare_s"] = perf_counter() - preparing
        # Hash review keys before competing with the catalogue for Python
        # execution time. Only independent work overlaps the actual solves.
        support = pool.submit(availability_snapshot, project)
        times, counts, controls = Counter(), Counter(), Counter()
        start = perf_counter()
        for rid, result, kind, duration, checks in _run_checks(
            project, environment if persistent else None, missing
        ):
            if rid in done:  # A worker pool can fall back to local processing.
                continue
            times[kind] += duration
            counts[kind] += 1
            controls.update(checks)
            if job is not self._current:
                return
            done[rid] = result
            # Retired examples with a concrete diff are historical evidence.
            # Never persist an exception or an outstanding regression.
            if result["status"] in reviews.PASSING_REPLAYS or (
                rid in retired and result.get("changes")
            ):
                self._results[keys[rid]] = result
            with self._lock:
                job.completed = len(done)
                if result["status"] == "regressed" and rid not in retired:
                    job.issues[rid] = result["detail"]
        if job is not self._current or job.revision != _revision(project):
            return
        with self._lock:
            job.metrics.update(
                replay_s=perf_counter() - start, checked_s=perf_counter() - job.started,
                hits=len(positive) - len(missing), misses=len(missing), invalidated=invalidated,
                worker_s=dict(times), replays=dict(counts), controls=dict(controls),
            )
            job.checked = True
        # An edit or exclusion must not grow the cache indefinitely.
        self._results = {key: self._results[key] for key in keys.values() if key in self._results}
        if persistent and missing:
            cache.put("designer-replay", environment, self._results)
        return done, support

    def _check(self, job):
        project = job.project
        # Generation support depends on this registry and fixture revision,
        # never on which saved judgments pass. Keep the inbox independent.
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="Generation support") as pool:
            replay = self._replay(job, pool)
            if replay is None:
                return
            done, support = replay
            availability = support.result()
        if job is not self._current or job.revision != _revision(project):
            return
        start = perf_counter()
        asks, premises = reviews.split_review_history(job.history)

        def group(rows, ask):
            return reviews.group_review_evidence(rows, lambda row: done[row["id"]], ask=ask)

        report = coverage_report(project, group(asks, True), asks, group(premises, False), premises,
                                 availability=availability)
        # Encode off the event loop once, even if multiple tabs visit coverage.
        body = JSONResponse(report).body
        metrics = {**job.metrics, **availability[2], "report_s": perf_counter() - start,
                   "total_s": perf_counter() - job.started}
        response = b'{"ready":true,"metrics":' + JSONResponse(metrics).body + b',"coverage":' + body + b'}'
        with self._lock:
            if self._current is not job or job.revision != _revision(project):
                return
            job.metrics = metrics
            job.report = response
