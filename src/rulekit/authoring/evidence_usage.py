"""Shared diagnostics for declared evidence uses and authored answer controls."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from ruamel.yaml.error import YAMLError

from ..data.project import Project
from ..data.registry import Registry
from ..data.schemas import AskRule, PatternRule
from ..generation.ask_coverage import AskCoverage, Target
from ..kernel.consumers import CONSUMERS, CONSUMER_CONTRACTS
from ..kernel.patterns import _FACT_CLASSES, is_batch_fact


def same_expected(actual: Any, expected: Any) -> bool:
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        return abs(float(actual) - float(expected)) <= 1e-9 * max(1.0, abs(float(expected)))
    return actual == expected


def _ask_paths(reg):
    """Preserve each interpretation and its role until after selecting dependencies."""
    for ask in reg.asks:
        yield from _reading_paths(ask)


def _reading_paths(ask):
    for reading in (ask, *ask.interpretations):
        query = reading.resolves or {}
        name = query.get("consumer")
        contract = CONSUMER_CONTRACTS.get(name)
        if contract is None:
            continue
        scope = "filtered" if contract.time_scoped else "document"
        yield ask.id, name, query, "direct", scope, CONSUMERS[name], contract.evidence
        for p in contract.projections:
            yield (
                ask.id,
                name,
                query,
                p.role,
                "history" if p.role == "chronological" else scope,
                p.handler,
                p.evidence,
            )


@dataclass(frozen=True)
class EvidenceProfile:
    declarations: frozenset[str]
    inputs: frozenset[str]


def evidence_profile(rule: AskRule | PatternRule) -> EvidenceProfile:
    """Compare declared data flow. Guard or trigger overlap alone cannot supply an answer."""
    declarations, inputs = set(), set()
    if isinstance(rule, PatternRule):
        for emit in rule.emits:
            kind = getattr(emit, "kind", None)
            key = f"{emit.fact}:{kind}" if kind else emit.fact
            declarations.add(key)
            inputs.add(f"batch:{kind}" if kind and is_batch_fact(emit.fact) else key)
    else:
        for _, name, query, role, scope, handler, evidence in _reading_paths(rule):
            path = f"{name}/{role}/{scope}/{handler.__module__}.{handler.__name__}"
            # Distinguish uses of one consumer even if it declares a common set of inputs.
            for key in ("role", "mode", "scope"):
                if key in query:
                    path += f"/{key}={query[key]}"
            declarations.add(path)
            for part in evidence.dependencies(query):
                if part.branch:
                    declarations.add(f"{path}/{part.branch}={query.get(part.branch, '')}")
                for usage in ("facts", "primary", "supporting", "guards", "triggers"):
                    for kind in getattr(part, usage):
                        declarations.add(f"{path}/{usage}:{kind}")
                        if usage in ("facts", "primary", "supporting"):
                            inputs.add(f"{'fact' if usage == 'facts' else 'batch'}:{kind}")
    return EvidenceProfile(frozenset(declarations), frozenset(inputs))


def batch_routes(reg: Registry) -> dict[str, list[dict[str, Any]]]:
    """Include checks separately. A declared route does not establish a successful answer."""
    paths = defaultdict(set)
    for ask, name, query, role, scope, handler, evidence in _ask_paths(reg):
        for part in evidence.dependencies(query):
            for usage, kinds in (
                ("primary", part.primary),
                ("supporting", part.supporting),
                ("guard", part.guards),
                ("eligibility", part.triggers),
            ):
                for kind in kinds:
                    paths[kind, name, role, scope, handler, usage].add(ask)
    routes = defaultdict(list)
    for (kind, name, role, scope, handler, usage), asks in paths.items():
        routes[kind].append(
            dict(
                consumer=name,
                role=role,
                scope=scope,
                usage=usage,
                asks=sorted(asks),
                handler=f"{handler.__module__}.{handler.__name__}",
            )
        )
    return dict(routes)


def fact_reachability_index(reg: Registry) -> dict[str, list[str]]:
    """Only declared answer inputs and support make a fact an answer candidate."""
    reach = defaultdict(set)
    names = defaultdict(list)
    for key, cls in _FACT_CLASSES.items():
        names[cls.__name__].append(key)
    for ask, _, query, _, _, _, evidence in _ask_paths(reg):
        for part in evidence.dependencies(query):
            for kind in (*part.primary, *part.supporting):
                reach[f"batch:{kind}"].add(ask)
            for fact in part.facts:
                for key in names.get(fact, ()):
                    reach[key].add(ask)
    return {key: sorted(asks) for key, asks in reach.items()}


@lru_cache(maxsize=4)
def _targets(root: Path, revision: tuple[int, int]) -> tuple[tuple[str, Target], ...]:
    coverage = AskCoverage.read(root)
    return tuple(
        (rid, target)
        for bucket in coverage.targets.values()
        for rid, rows in bucket.items()
        for target in rows
    )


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
