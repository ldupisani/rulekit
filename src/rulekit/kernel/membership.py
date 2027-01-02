"""Exact class witnesses shared by quantity instantiation, guards and proofs."""
from __future__ import annotations

from .evidence_contract import Evidence, evidence_selector
from .model import Atom, Membership
from .temporal import PRESENT, TIMELESS, asserted_in_perspective, normalize_perspective

CLASS_OPENINGS = {
    "synth/quantified-quantity-instantiation",
    "synth/quantified-quantity-membership-instantiation",
}


def current_source(fact, reg):
    """Undated laws/classifications may apply now. Unknown finite forms cannot."""
    source = fact.provenance
    period = source.temporal_perspective
    return not source.modal and (
        period in (None, TIMELESS) or normalize_perspective(period, reg) == PRESENT
    )


@evidence_selector(Evidence((), ("Atom", "Membership")))
def class_claims(store):
    for fact in store.by_kind(Atom):
        yield (fact.entity, fact.pred), fact
    for fact in store.by_kind(Membership):
        yield (fact.member, fact.collection), fact


@evidence_selector(Evidence((), (), selectors=(class_claims,)))
def asserted_memberships(store, reg, entity, cls, period):
    """One view of both encodings of an explicitly dated class claim."""
    return [fact for key, fact in class_claims(store)
            if key == (entity, cls) and not fact.provenance.modal
            and asserted_in_perspective(fact, store, period, reg)]


@evidence_selector(Evidence((), (), selectors=(class_claims,)))
def current_memberships(store, reg):
    """Prefer an exact Atom over its copular twin. Keep assumptions solve-local.

    A role at a site qualifies for the bare class only through an explicit
    projection. Never strip restrictions from an arbitrary predicate.
    """
    witnesses = {}
    denied = set()
    for key, fact in class_claims(store):
        if not current_source(fact, reg):
            continue
        if not fact.polarity:
            denied.add(key)
        elif key not in witnesses or (
            witnesses[key].provenance.assumption and not fact.provenance.assumption
        ):
            witnesses[key] = fact
    return {key: fact for key, fact in witnesses.items()
            if key not in denied and not (isinstance(fact, Atom) and fact.role
                                          and (fact.entity, fact.role) in denied)}


@evidence_selector(Evidence((), ("Atom", "Membership")))
def role_evidence(store, reg, fact, entity, cls):
    """Account for parallel descriptions of the very same stated role."""
    source = fact.provenance
    peers = [f for kind in (Atom, Membership) for f in store.by_kind(kind)
             if f.polarity and f.provenance.sentence == source.sentence
             and f.provenance.assumption == source.assumption and current_source(f, reg)]
    roles = [f for f in peers if isinstance(f, Atom) and f.entity == entity and f.site
             and f.role and cls in (f.role, f.pred)]
    if len(roles) != 1:
        return [fact]
    role, = roles
    return [f for f in peers if f is role or (
        isinstance(f, Membership) and (f.member, f.collection) == (entity, role.role)
    ) or (isinstance(f, Atom) and (f.entity, f.pred) == (entity, role.role))]
