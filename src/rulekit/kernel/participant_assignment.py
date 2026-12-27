"""Support for simultaneous personal references within one reading.

Only the caller supplies candidates and relationships. This module cannot
introduce an identity, rank discourse mentions or see an answer.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from .deixis import AssignmentEvidence
from .model import Unit
from .reference_identity import ReferenceIdentity, distinct_references

Key = str | tuple
Domains = dict[Unit, frozenset[Key]]
Graph = dict[Unit, set[Unit]]


def _components(graph: Graph):
    """Include isolated mentions. Traversal never recurses down a long chain."""
    seen = set()
    for root in sorted(graph, key=lambda u: u.uid):
        if root in seen:
            continue
        stack = [root]
        seen.add(root)
        group = []
        while stack:
            node = stack.pop()
            group.append(node)
            for other in graph[node] - seen:
                seen.add(other)
                stack.append(other)
        yield sorted(group, key=lambda u: u.uid)


def _collapse(domains, links):
    """Intersect mandatory identity classes before imposing distinctions.

    A distinction within a class is a contradiction, regardless of edge order.
    Permission has no effect on either the domains or connectivity.
    """
    equal = {u: set() for u in domains}
    different = []
    for a, b, kind in links:
        if kind == "same":
            equal[a].add(b)
            equal[b].add(a)
        elif kind == "distinct":
            different.append((a, b))
        elif kind != "permitted":
            raise ValueError(f"Unknown participant relationship {kind!r}")

    members = {group[0]: group for group in _components(equal)}
    root = {u: r for r, group in members.items() for u in group}
    reduced = {r: frozenset(domains[r]).intersection(*(domains[u] for u in group[1:]))
               for r, group in members.items()}
    graph = {r: set() for r in members}
    for a, b in different:
        left, right = root[a], root[b]
        if left is right:
            reduced[left] = frozenset()
        else:
            graph[left].add(right)
            graph[right].add(left)
    return members, reduced, graph


@dataclass(frozen=True)
class AssignmentLimits:
    """Deterministic ceilings per connected component, independent of tracing."""

    checks: int = 262_144
    branches: int = 4_096
    depth: int = 64


DEFAULT_LIMITS = AssignmentLimits()


class _Limit(Exception):
    pass


@dataclass
class _Work:
    identities: dict[Key, ReferenceIdentity]
    limits: AssignmentLimits
    checks: int = 0
    branches: int = 0
    depth: int = 0
    cyclic: int = 0

    def compatible(self, key, other):
        if self.checks >= self.limits.checks:
            raise _Limit("checks")
        self.checks += 1
        # Missing owners, labels or qualifiers do not establish distinction.
        return distinct_references(self.identities[key], self.identities[other])

    def branch(self, depth):
        if depth > self.limits.depth:
            raise _Limit("depth")
        if self.branches >= self.limits.branches:
            raise _Limit("branches")
        self.branches += 1
        self.depth = max(self.depth, depth)


def _propagate(domains: Domains, graph: Graph, work: _Work, changed=None) -> bool:
    """Maintain arc consistency. A removed candidate had no possible neighbour."""
    if not all(domains.values()):
        return False
    queue = deque((u, v) for v in (domains if changed is None else (changed,))
                  for u in sorted(graph[v], key=lambda x: x.uid))
    queued = set(queue)
    while queue:
        u, v = queue.popleft()
        queued.remove((u, v))
        peers = sorted(domains[v], key=str)
        kept = frozenset(key for key in sorted(domains[u], key=str)
                         if any(work.compatible(key, other) for other in peers))
        if kept == domains[u]:
            continue
        domains[u] = kept
        if not kept:
            return False
        for neighbour in sorted(graph[u], key=lambda x: x.uid):
            arc = (neighbour, u)
            if neighbour is not v and arc not in queued:
                queue.append(arc)
                queued.add(arc)
    return True


def _unfixed(domains: Domains, graph: Graph) -> Graph:
    """After propagation, fixed identities separate otherwise dependent branches."""
    free = {u for u in domains if len(domains[u]) > 1}
    return {u: graph[u] & free for u in domains if u in free}


def _core(graph: Graph):
    """Peel leaves. Arc consistency is exact on a forest.

    Every remaining value of a tree root has a compatible value at each child.
    Each child extends independently by the same argument. Attached branches
    therefore never need guesses, even when their root lies on a cycle.
    """
    degree = {u: len(peers) for u, peers in graph.items()}
    queue = deque(u for u, n in degree.items() if n < 2)
    while queue:
        u = queue.popleft()
        del degree[u]
        for v in graph[u]:
            if v in degree:
                degree[v] -= 1
                if degree[v] == 1:
                    queue.append(v)
    return degree


def _branches(domains: Domains, graph: Graph):
    free = _unfixed(domains, graph)
    for group in _components(free):
        subgraph = {u: free[u] for u in group}
        yield subgraph, _core(subgraph)


def _find(domains, graph, work, depth=0):
    """Find one feasible restriction. At a forest, certify all its projections."""
    core = _core(_unfixed(domains, graph))
    if not core:
        return domains
    pivot = min(core, key=lambda u: (len(domains[u]), -core[u], u.uid))
    for key in sorted(domains[pivot], key=str):
        answer = _restrict(domains, graph, work, pivot, key, depth + 1)
        if answer is not None:
            return answer
    return None


def _restrict(domains, graph, work, unit, key, depth):
    work.branch(depth)
    trial = domains.copy()
    trial[unit] = frozenset((key,))
    if _propagate(trial, graph, work, changed=unit):
        return _find(trial, graph, work, depth)
    return None


def _prove(domains, graph, work, possible, witnessed):
    """Establish existence in every branch before testing individual rivals.

    'possible' overestimates the solution projections. 'witnessed' contains
    only values seen in complete solutions. A singleton is safe only when
    these bounds agree. A partial search cannot disprove an alternative.
    """
    initial = domains.copy()
    cyclic = []
    for subgraph, core in _branches(domains, graph):
        if not core:
            continue
        work.cyclic += len(core)
        local = {u: domains[u] for u in subgraph}
        witness = _find(local, subgraph, work)
        if witness is None:
            return False
        initial.update(witness)
        cyclic.append((local, subgraph))
    witnessed.update(initial)
    # Prove or disprove each outstanding candidate, sharing any additional
    # witnesses from that probe. Never enumerate all combinations of ties.
    for local, subgraph in cyclic:
        for u in sorted(local, key=lambda v: (len(local[v]), v.uid)):
            for key in sorted(local[u] - witnessed[u], key=str):
                witness = _restrict(local, subgraph, work, u, key, 1)
                if witness is None:
                    possible[u] -= {key}
                else:
                    for v, values in witness.items():
                        witnessed[v] |= values
    return True


def _labels(keys):
    return tuple(sorted(map(str, keys)))


def supported(domains, links, identities, *, limits=None, evidence=None):
    """Return certified candidates and candidates withheld due to a limit.

    Mutate only the optional evidence sink. A search cut before the first
    complete witness cannot certify even a locally forced singleton.
    """
    members, merged, graph = _collapse(domains, links)
    support, deferred = {}, {}
    for group in _components(graph):
        reduced = {u: merged[u] for u in group}
        work = _Work(identities, limits or DEFAULT_LIMITS)
        witnessed, possible = {}, {}
        limit = None
        try:
            feasible = _propagate(reduced, graph, work)
            if feasible:
                possible.update(reduced)
                feasible = _prove(reduced, graph, work, possible, witnessed)
        except _Limit as exc:
            limit = exc.args[0]
            feasible = None

        if evidence is not None:
            mentions = tuple(sorted(u.uid for r in group for u in members[r]))
            edges = sum(len(graph[u]) for u in group) // 2

        for root in group:
            proven = witnessed.get(root, frozenset())
            unknown = possible.get(root, reduced[root]) - proven if limit else frozenset()
            if feasible is False:
                status = "contradiction" if len(group) > 1 or len(members[root]) > 1 else "empty"
            elif len(proven) >= 2:
                status = "ambiguous"
            elif unknown or not proven:
                status = "incomplete"
            else:
                status = "unique"
            for unit in members[root]:
                # One witness with an untested rival is not a resolution.
                # Two witnesses certify a tie even if more may exist.
                support[unit] = frozenset() if status == "incomplete" else proven
                if unknown:
                    deferred[unit] = unknown | (proven - support[unit])
                if evidence is not None:
                    evidence[unit] = AssignmentEvidence(
                        status=status, mentions=mentions, variables=len(group), edges=edges,
                        cyclic=work.cyclic, eligible=_labels(domains[unit]), merged=_labels(merged[root]),
                        reduced=_labels(reduced[root]), witnessed=_labels(proven), unproven=_labels(unknown),
                        checks=work.checks, branches=work.branches, depth=work.depth,
                        limit=limit, limit_value=getattr(work.limits, limit) if limit else None,
                    )
    return support, deferred
