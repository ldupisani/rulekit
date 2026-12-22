"""Interpret a bare subject before saturation, independently of any question."""
from __future__ import annotations

from dataclasses import replace
from hashlib import sha256

from .models.core import ClassReading, Fact, GroupScope, VerbalPredicate
from .models.logic import (
    Conditional, Existential, Generic, Quantified, QuantifiedDisjunction, UnresolvedClassClaim,
)


def occurrence_id(source, text, dimension="class"):
    identity = (source.sentence, source.source, source.assumption, text)
    if dimension != "class":
        identity += (dimension,)
    return sha256(repr(identity).encode()).hexdigest()


def group_reading(fact, text, choices, participation, *, members=(), cls="", predicate="",
                  activity="", event="", allocation="", class_place=("", ""), site=("", ""), anchor="", temporal=None, time_choice=None):
    source = fact.provenance
    key = occurrence_id(source, text, "distribution")
    options = ("collective", "distributive") if participation == "ambiguous" else ()
    origin = "ordinary" if options else "grammar"
    selected = None if options else participation
    if key in choices:
        if not options or choices[key] not in (*options, "unresolved"):
            raise ValueError("unsupported premise reading for this group")
        selected = None if choices[key] == "unresolved" else choices[key]
        origin = "confirmed"
    decision = GroupScope(key, source.sentence, source.source, options, selected, origin,
                          *class_place, *site, anchor, tuple(members), cls, predicate,
                          activity, event, allocation, getattr(fact, "kind", "quantity"), temporal=temporal, time_choice=time_choice)
    return replace(fact, provenance=replace(source, group_scope=decision))


def class_reading(
    fact: Quantified | Conditional | QuantifiedDisjunction | Existential | Generic, kind: str,
    policy: str, text: str, choices: dict[str, str],
    class_relation: str, class_site: str, site_relation: str, site: str, anchor: str,
) -> Fact:
    source = fact.provenance
    # An edit, a different construction or a move invalidates a stale choice.
    # The question is deliberately absent from the occurrence identity.
    key = occurrence_id(source, text)
    if kind in ("occurrence", "explicit"):
        # A grammatical quantifier or positive episodic reading is fixed.
        # Retain the same spatial evidence as a manually selected scope.
        scope = ("existential" if isinstance(fact, Existential)
                 else "generic" if isinstance(fact, Generic) else "class-wide")
        decision = ClassReading(key, source.sentence, source.source, (), scope, "grammar",
                                class_relation, class_site, site_relation, site, anchor)
        if key in choices:
            raise ValueError("an explicit reading has no selectable scope")
        return replace(fact, provenance=replace(source, class_reading=decision))
    if anchor and source.temporal_perspective is None:
        source = replace(source, temporal_perspective="present")
    pred = getattr(fact, "pred", None)
    marked = kind != "practice" and isinstance(pred, VerbalPredicate) and bool(pred.frequency)
    options = ("class-wide", "generic") if isinstance(fact, Quantified) else ("class-wide",)
    if kind in ("location", "practice", "possession"):
        options = ("existential", *options)
    selected = None
    if key in choices:
        selected = choices[key]
        if selected not in (*options, "unresolved"):
            raise ValueError(f"unsupported premise reading {selected!r}")
        if selected == "unresolved":
            selected = None
    elif policy == "formal" and not marked:
        selected = "class-wide"
    elif policy == "generic" and "generic" in options:
        selected = "generic"

    decision = ClassReading(key, source.sentence, source.source, options, selected,
                            "confirmed" if key in choices else policy,
                            class_relation, class_site, site_relation, site, anchor)
    source = replace(source, class_reading=decision)
    if selected == "class-wide" and decision.origin == "formal":
        # Only the controlled language permits undated laws.
        return replace(fact, provenance=source)
    if source.temporal_perspective is None:
        source = replace(source, temporal_perspective="present")
    if selected == "class-wide":
        return replace(fact, provenance=source)
    if selected == "existential":
        return Existential(source, fact.cls, pred, fact.polarity)
    if kind in ("possession", "practice"):
        kind = "verbal"
    elif kind == "location":
        kind = "copular"
    # Preserve compound scope without turning either branch into a
    # stand-alone tendency. Only a strict reading can instantiate the law.
    if isinstance(fact, QuantifiedDisjunction):
        return UnresolvedClassClaim(source, fact.cls, fact.left, kind, True,
                                    options, alternative=fact.right, exclusive=fact.exclusive)
    if isinstance(fact, Conditional):
        return UnresolvedClassClaim(source, fact.cls, fact.then_pred, kind, fact.polarity,
                                    options, restriction=fact.pred)
    if selected == "generic":
        return Generic(source, fact.cls, pred.phrase if marked else pred, kind, "typical",
                       predicate_polarity=fact.polarity, marker=pred.frequency if marked else "")
    return UnresolvedClassClaim(source, fact.cls, pred, kind, fact.polarity, options)
