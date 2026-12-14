"""Select the occurrences of an activity that a quantity question actually names."""
from __future__ import annotations

from dataclasses import dataclass, replace

from . import deixis
from .event_evidence import EventEvidence, quantity_events
from .facts import FactStore
from .learn import _bound, _lemma
from .model import Quantity


@dataclass(frozen=True)
class Decision:
    row: EventEvidence
    outcome: str
    reason: str


@dataclass(frozen=True)
class EventScope:
    decisions: tuple[Decision, ...]
    failure: str = ""

    def project(self, store: FactStore) -> FactStore:
        # Use whole facts, including provenance and segment. Quantity.key() alone
        # does not distinguish conjuncts under the same predicate.
        excluded = [d.row.quantity for d in self.decisions if d.outcome == "excluded"]
        return replace(store, facts=[f for f in store.facts if f not in excluded])


@dataclass(frozen=True)
class Restriction:
    dimension: str
    relation: str
    key: str
    marker: str = ""

    def test(self, row: EventEvidence, reg) -> bool | None:
        if self.dimension == deixis.PLACE:
            sites = {(r.prep, r.obj) for r in row.relations
                     if r.role == self.relation and r.polarity and not r.indef_obj}
            if len(sites) != 1:
                return None
            prep, obj = next(iter(sites))
            if self.marker and prep != self.marker:
                return None
            return obj == self.key
        if len(row.moments) != 1:
            return None
        moment = next(iter(row.moments))
        if self.relation == "temporal-point":
            # Distinct labels can overlap across calendars or granularities.
            # A named weekday may be today or fall in a named month.
            if moment == self.key:
                return True
            if any(reg.word_in_category(moment, category) != reg.word_in_category(self.key, category)
                   for category in ("named_month", "named_weekday", "day_deictic_marker")):
                return None
            return False
        if not all(reg.word_in_category(t, "day_deictic_marker")
                   and t in reg.temporal_offsets for t in (moment, self.key)):
            return None
        delta = reg.temporal_offsets[moment] - reg.temporal_offsets[self.key]
        if self.relation == "temporal-before":
            return delta < 0
        if self.relation == "temporal-after":
            return delta > 0
        return None


def _restrictions(question, match, reg, verb):
    """Read adjuncts outside the ask's operands using the same PP frames as learning."""
    taken = set(match.consumed)
    for slot in match.slots.values():
        taken.update(u.uid for u in (slot if isinstance(slot, tuple) else (slot,)))
    units = question.units
    used = set()
    restrictions = []
    for i, u in enumerate(units):
        if u.uid in taken or u.uid in used:
            continue
        word = _lemma(u)
        if reg.word_in_category(word, "event_time_anaphor"):
            restrictions.append(Restriction(deixis.TIME, "temporal-point", ""))
        elif reg.word_in_category(word, "event_place_anaphor"):
            restrictions.append(Restriction(deixis.PLACE, "spatial-location", ""))
        elif u.sense() == "time" and word in reg.temporal_offsets:
            restrictions.append(Restriction(deixis.TIME, "temporal-point", word))
        elif u.sense() == "preposition" and i + 1 < len(units):
            # An adjunct of an embedded predicate describes that predicate.
            # A place inside a purpose clause need not be the action site.
            governor = _bound(u, "anchor")
            if governor and governor.sense() == "verb" and governor.uid not in taken:
                continue
            j = i + 1
            if units[j].sense() == "article" and j + 1 < len(units):
                j += 1
            obj = units[j]
            key = _lemma(obj)
            if obj.uid in taken or "value" in obj.features:
                continue
            if obj.sense() == "time" and key in reg.temporal_offsets:
                roles = [r for r in ("before", "after")
                         if reg.word_in_category(word, f"temporal_{r}_preposition")]
                if len(roles) != 1:
                    return None
                restrictions.append(Restriction(deixis.TIME, "temporal-" + roles[0], key))
            elif obj.sense() in {"name", "noun"}:
                roles = reg.matching_adposition_roles(
                    word, key, verb, name_object=obj.sense() == "name")
                spatial = [role for role in roles if role.startswith("spatial-")]
                if reg.word_in_category(key, "timeperiod"):
                    if "temporal-point" not in roles:
                        return None
                    restrictions.append(Restriction(deixis.TIME, "temporal-point", obj.features["fold"]))
                elif reg.word_in_category(word, "spatial_preposition") and (
                    spatial or reg.word_in_category(key, "quantity_location")
                    or reg.word_in_category(key, "spatial_reference_noun")
                ):
                    if len(spatial) != 1 or obj.features.get("qualifier") or obj.features.get("owner"):
                        return None
                    restrictions.append(Restriction(deixis.PLACE, spatial[0], key, word))
                else:
                    continue
            else:
                continue
            used.update(v.uid for v in units[i:j+1])
        else:
            continue
        used.add(u.uid)
    if restrictions and any(u.uid not in taken | used and u.sense() not in {"punct", "article"}
                            for u in units):
        return None
    return restrictions


def _bind(restriction, rows, question, log):
    dim = restriction.dimension
    if restriction.key:
        candidates = [deixis.Referent(dim, restriction.key, sentence=question.sentence_index)]
    else:
        # Repetition of one landmark is not a rival interpretation.
        options = {}
        for row in rows:
            keys = row.moments if dim == deixis.TIME else row.places(restriction.relation)
            for key in sorted(keys):
                options.setdefault(key, deixis.Referent(
                    dim, key, sentence=row.quantity.provenance.sentence))
        candidates = list(options.values())
    winner = deixis.resolve(candidates, deixis.Origo(sentence=question.sentence_index),
                            deixis.constant, dimension=dim, journal=log.journal,
                            source=f"ask/reference-{dim}")
    return replace(restriction, key=winner.key) if winner else None


def select_events(query, question, match, premises, store, reg, log):
    """None means ordinary dispatch. A failed selection must never fall back to a total."""
    if query.get("consumer") not in {"single-entity", "single-entity-elided-measure"}:
        return None
    verb = query.get("verb")
    if (not verb or query.get("evidence_temporal_perspective")
            or any(reg.word_in_category(verb, c) for c in ("copula", "state", "possession_state"))):
        return None
    restrictions = _restrictions(question, match, reg, verb)
    if restrictions is None:
        return EventScope((), "the event restriction has no unique supported relation")
    actor, item = query.get("entity"), query.get("measure")
    rows = [r for r in quantity_events(premises, store)
            if (r.quantity.entity, r.quantity.verb) == (actor, verb)
            and (not item or r.quantity.measure.split("[", 1)[0] == item)]
    if not restrictions:
        if any(r.times for r in rows) and any(not r.moments for r in rows):
            return EventScope((), "the activity mixes dated and undated occurrences")
        return None
    if len({r.dimension for r in restrictions}) != len(restrictions):
        return EventScope((), "multiple references compete within one dimension")
    bound = [_bind(r, rows, question, log) for r in restrictions]
    if None in bound:
        reason = "a time or place reference has no unique antecedent"
        return EventScope(tuple(Decision(row, "unresolved", reason) for row in rows), reason)
    if not rows or any(r.quantity.is_state or r.quantity.provenance.assumption for r in rows):
        return EventScope((), "the requested activity has no grounded event counts")
    decisions = []
    for row in rows:
        results = [(r, r.test(row, reg)) for r in bound]
        excluded = [r for r, ok in results if ok is False]
        unknown = [r for r, ok in results if ok is None]
        outcome = "excluded" if excluded else "unresolved" if unknown else "included"
        reason = ", ".join(f"{r.relation} {r.key}" for r in (excluded or unknown or bound))
        decisions.append(Decision(row, outcome, reason))
    failure = ""
    if any(d.outcome == "unresolved" for d in decisions):
        failure = "an event has no unique evidence for the requested time or place"
    elif not any(d.outcome == "included" for d in decisions):
        failure = "no stated event satisfies all the requested restrictions"
    return EventScope(tuple(decisions), failure)
