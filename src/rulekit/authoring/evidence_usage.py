"""Shared diagnostics for declared evidence uses and authored answer controls."""

from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Any

from ruamel.yaml.error import YAMLError

from ..data.project import Project
from ..data.registry import Registry
from ..generation.ask_coverage import AskCoverage, Target
from ..kernel.consumers import CONSUMERS, CONSUMER_CONTRACTS
from ..kernel.patterns import _FACT_CLASSES


def same_expected(actual: Any, expected: Any) -> bool:
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        return abs(float(actual) - float(expected)) <= 1e-9 * max(1.0, abs(float(expected)))
    return actual == expected


def _ask_consumers(ask) -> set[str]:
    return {reading.resolves["consumer"] for reading in (ask, *ask.interpretations)
            if reading.resolves and isinstance(reading.resolves.get("consumer"), str)}


def batch_routes(reg: Registry) -> dict[str, list[dict[str, str]]]:
    """Active declared paths. A route alone does not satisfy a handler's guards."""
    routes = defaultdict(list)
    for name in sorted({name for ask in reg.asks for name in _ask_consumers(ask)}):
        contract = CONSUMER_CONTRACTS.get(name)
        if contract is None:
            continue
        paths = [("direct", CONSUMERS[name], contract.direct_batch_kinds)]
        paths.extend((p.role, p.handler, p.batch_kinds) for p in contract.projections)
        for role, handler, kinds in paths:
            scope = "filtered" if contract.time_scoped else "document"
            if role == "chronological":
                scope = "history"
            for kind in kinds:
                routes[kind].append(dict(consumer=name, role=role, scope=scope,
                                         handler=f"{handler.__module__}.{handler.__name__}"))
    return dict(routes)


def fact_reachability_index(reg: Registry) -> dict[str, list[str]]:
    """Map fact types and batch kinds to possible asks from consumer declarations."""
    by_fact_type: dict[str, set[str]] = defaultdict(set)
    by_batch_kind: dict[str, set[str]] = defaultdict(set)

    for ask in reg.asks:
        for cname in _ask_consumers(ask):
            contract = CONSUMER_CONTRACTS.get(cname)
            if contract is None:
                continue
            for bk in contract.batch_kinds:
                by_batch_kind[bk].add(ask.id)
            if contract.allowed_fact_kinds is None:
                # General consumer (e.g. single-entity / fold / combined) reads standard fact types
                for fk in ("quantity", "relation", "rate", "group_total", "fraction_quantity",
                           "ratio_quantity", "percent_change", "container_content",
                           "event_time", "event_location", "unit_price", "transfer"):
                    by_fact_type[fk].add(ask.id)
            else:
                for cls in contract.allowed_fact_kinds:
                    for fname, fcls in _FACT_CLASSES.items():
                        if fcls is cls:
                            by_fact_type[fname].add(ask.id)
    out: dict[str, list[str]] = {k: sorted(v) for k, v in by_fact_type.items()}
    for bk, asks in by_batch_kind.items():
        out[f"batch:{bk}"] = sorted(asks)
    return out


@lru_cache(maxsize=4)
def _targets(root: Path, revision: tuple[int, int]) -> tuple[tuple[str, Target], ...]:
    coverage = AskCoverage.read(root)
    return tuple((rid, target) for bucket in coverage.targets.values()
                 for rid, rows in bucket.items() for target in rows)


def coverage_targets(project: Project) -> tuple[tuple[tuple[str, Target], ...], str | None]:
    """Coverage is optional and can change independently of the pack registry."""
    try:
        stat = (project.root / "ask-coverage.yaml").stat()
        return _targets(project.root, (stat.st_mtime_ns, stat.st_size)), None
    except FileNotFoundError:
        return (), None
    except (OSError, ValueError, YAMLError) as exc:
        return (), f"Could not load ask-coverage.yaml. {exc}"


def declared_asks(project: Project) -> tuple[dict[str, list[str]], str | None]:
    """A declaration applies to a rule. It need not exercise every emitted fact."""
    targets, error = coverage_targets(project)
    by_rule: dict[str, set[str]] = defaultdict(set)
    for rid, target in targets:
        by_rule[rid].add(target.ask)
    return {rid: sorted(asks) for rid, asks in by_rule.items()}, error
