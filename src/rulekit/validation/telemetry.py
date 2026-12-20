"""Pytest plugin for local validation runs. Never log text or answer values."""
from collections import defaultdict
from functools import wraps
import json
import os
from pathlib import Path
import time

import pytest

from .. import cache
from ..generation import sample
from ..kernel import engine, patterns

_active = None


def pytest_configure(config):
    global _destination
    _destination = Path(os.environ["RULEKIT_TIMINGS"])
    _destination.mkdir(exist_ok=True, parents=True)
    original = sample._candidate_from_reading
    solve = engine.solve
    match = patterns.match_ask

    @wraps(match)
    def observe_ask(*args, **kwargs):
        result = match(*args, **kwargs)
        if _active is not None and result:
            _active["rules"].add(result[0].id)
        return result

    @wraps(original)
    def candidate(*args, **kwargs):
        result = original(*args, **kwargs)
        if _active is not None:
            _active["candidates"].append((result.target_rule, result.seed, result.attempts))
        return result

    @wraps(solve)
    def observe(*args, **kwargs):
        result = solve(*args, **kwargs)
        if _active is not None and result.document:
            _active["rules"].update(
                hit.match.rule.id for hits in result.document.rule_results.values() for hit in hits
            )
            _active["rules"].update(f.provenance.source for f in result.store.facts
                                    if f.provenance.source)
            if result.veto:
                _active["guards"].add(result.veto.guard)
            if not result.answer.committed:
                _active["declines"] += 1
        return result

    config.add_cleanup(lambda: setattr(sample, "_candidate_from_reading", original))
    config.add_cleanup(lambda: setattr(engine, "solve", solve))
    sample._candidate_from_reading = candidate
    engine.solve = observe
    config.add_cleanup(lambda: setattr(patterns, "match_ask", match))
    patterns.match_ask = observe_ask


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(items):
    plan = json.loads((_destination / "plan.json").read_text())
    times = plan["seconds"]
    selected = set(plan["selected"])
    modules = defaultdict(float)
    for item in items:
        modules[item.path] += times.get(item.nodeid, 0)

    def order(item):
        relevant = item.nodeid in selected or str(item.path.name) in selected
        item._rulekit_selected = relevant
        return not relevant, -modules[item.path], str(item.path), -times.get(item.nodeid, 0)

    items.sort(key=order)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item):
    global _active
    row = dict(id=item.nodeid, selected=item._rulekit_selected,
               rules=set(), guards=set(), declines=0, candidates=[], failed=False, started=time.time())
    _active = row
    try:
        yield
    finally:
        _active = None
        row["rules"] = sorted(row["rules"])
        row["guards"] = sorted(row["guards"])
        row["finished"] = time.time()
        worker = os.environ.get("PYTEST_XDIST_WORKER", "local")
        with (_destination / f"{worker}.jsonl").open("a") as stream:
            print(json.dumps(row), file=stream)


def pytest_runtest_logreport(report):
    if _active is not None:
        _active[report.when] = report.duration
        _active["failed"] |= report.failed


def pytest_sessionfinish(session):
    worker = os.environ.get("PYTEST_XDIST_WORKER", "local")
    stats = {f"{kind}.{event}": count for (kind, event), count in cache.COUNTS.items()}
    (_destination / f"{worker}.json").write_text(json.dumps(stats))
