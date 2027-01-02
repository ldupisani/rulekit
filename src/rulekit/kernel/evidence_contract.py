"""Evidence needed by one consumer, projection, selector or operation."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Callable


@dataclass(frozen=True)
class Evidence:
    """Facts are model class names. Other kinds are BatchEvidence discriminators.

    Inputs and support participate in answers. Triggers and guards are read
    during selection but cannot, by themselves, establish an answer route.
    """

    primary: tuple[str, ...]
    facts: tuple[str, ...]
    supporting: tuple[str, ...] = ()
    guards: tuple[str, ...] = ()
    triggers: tuple[str, ...] = ()
    selectors: tuple[Callable, ...] = ()
    branch: str = ""
    cases: tuple[tuple[str, Evidence], ...] = ()

    def __post_init__(self):
        if not isinstance(self.selectors, tuple) or not isinstance(self.cases, tuple):
            raise TypeError("Declare selectors and cases with tuples")
        if bool(self.branch) != bool(self.cases) or len(dict(self.cases)) != len(self.cases):
            raise ValueError("Evidence cases require a discriminator and unique alternatives")
        if any(
            not isinstance(key, str) or not isinstance(case, Evidence) for key, case in self.cases
        ):
            raise TypeError("Each case must pair a query value and an Evidence contract")
        for group in (self.primary, self.facts, self.supporting, self.guards, self.triggers):
            if not isinstance(group, tuple) or not all(isinstance(k, str) and k for k in group):
                raise TypeError("Declare evidence with tuples of nonempty kind names")
        for selector in self.selectors:
            if not isinstance(getattr(selector, "evidence", None), Evidence):
                raise ValueError(f"Unregistered evidence selector {selector!r}")

    def dependencies(self, query=None):
        """A missing query enumerates every path for lint and inventory."""
        yield self
        for selector in self.selectors:
            yield from selector.evidence.dependencies(query)
        for value, case in self.cases:
            if query is None or query.get(self.branch, "") == value:
                yield from case.dependencies(query)

    def kinds(self, query=None, *, include_checks=False):
        return tuple(
            dict.fromkeys(
                kind
                for entry in self.dependencies(query)
                for kind in (
                    entry.primary
                    + entry.supporting
                    + (entry.triggers + entry.guards if include_checks else ())
                )
            )
        )

    def fact_names(self, query=None):
        return tuple(dict.fromkeys(k for e in self.dependencies(query) for k in e.facts))


def evidence_selector(evidence: Evidence):
    """Attach a reusable contract to the implementation that owns it."""

    def register(fn):
        fn.evidence = evidence
        return fn

    return register


@dataclass
class EvidenceRead:
    consumer: str
    handler: str
    role: str
    evidence: Evidence
    query: dict
    facts: set[str] = field(default_factory=set)
    selected: set[str] = field(default_factory=set)
    credited: set[str] = field(default_factory=set)
    _nested: set = field(default_factory=set, repr=False)

    def missing(self) -> set[str]:
        kinds = set(self.evidence.kinds(self.query))
        allowed = set(self.evidence.kinds(self.query, include_checks=True))
        return (
            (self.credited - kinds)
            | (self.selected - allowed)
            | (self.facts - set(self.evidence.fact_names(self.query)))
        )


_trace = ContextVar("consumer_evidence_trace", default=None)
_active = ContextVar("active_evidence_read", default=None)


@contextmanager
def trace_evidence():
    """Opt-in tracing for validation and authoring, local to the current solve."""
    events = []
    token = _trace.set(events)
    try:
        yield events
    finally:
        _trace.reset(token)


def record_batch_read(kind):
    if (event := _active.get()) is not None:
        event.selected.add(kind)


def invoke(name, role, handler, evidence, ctx, *args, **kwargs):
    if (events := _trace.get()) is None:
        return handler(ctx, *args, **kwargs)
    event = EvidenceRead(name, handler.__name__, role, evidence, ctx.query)
    events.append(event)
    parent = _active.get()
    token = _active.set(event)
    before = set(ctx.log.consumed_batch_keys)
    try:
        return handler(ctx, *args, **kwargs)
    finally:
        _active.reset(token)
        credited = ctx.log.consumed_batch_keys - before
        if parent is not None:
            parent._nested.update(credited)
        # Nested handlers own their credits, even if their parent is a generic ask.
        event.credited.update(k[3] for k in credited - event._nested if k[0] == "batch-evidence")
