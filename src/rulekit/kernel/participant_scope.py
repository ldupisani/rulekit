"""Clause-local participant relationships over the reader's grammatical links."""

from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import combinations

from ..data.registry import Registry
from . import deixis
from .model import Reading, Unit
from .participant_assignment import supported as _supported
from .reference_bindings import anaphoric_forms_agree, compatible_mentions, personal_form
from .reference_identity import distinct_references, reference_from_unit

_UTTERANCE_REFLEXIVES = {
    "speaker": "speaker_reflexive",
    "speaker_group": "speaker_group_reflexive",
    "addressee": "addressee_reflexive",
}


def _target(unit: Unit, need: str) -> Unit | None:
    return next((o.target for o in unit.obligations()
                 if o.need == need and isinstance(o.target, Unit)), None)


@dataclass(frozen=True)
class ParticipantLink:
    predicate: Unit | None
    subject: Unit
    dependent: Unit
    role: str
    relationship: str
    sources: tuple[str, ...] = ("grammar",)


def _local_subject(reading: Reading, verb: Unit) -> Unit | None:
    """A syntactic subject can reach across a coordinator past a new subject.

    Allow genuine gapping, but don't impose a participant relationship across
    a second clause with its own overt noun phrase.
    """
    subject = _target(verb, "subject")
    if subject is None:
        return None
    overt_nominal = False
    for unit in reversed(reading.units[:reading.units.index(verb)]):
        if unit is subject:
            return subject
        if unit.sense() == "complementizer" or unit.surface in (".", ";", "?", "!"):
            break
        if unit.sense() == "conjunction" and overt_nominal:
            break
        if unit.sense() == "verb":
            # The previous predicate's objects are outside the gap.
            overt_nominal = False
        elif unit.sense() in ("noun", "name", "pronoun"):
            overt_nominal = True
    return None


def reflexive_link(reading: Reading, unit: Unit) -> ParticipantLink | None:
    """A reflexive depends on its governing subject, never a free discourse name."""
    for head in reversed(reading.units[:reading.units.index(unit)]):
        if head.surface in (".", ";", "?", "!") or head.sense() == "complementizer":
            break
        if head.sense() == "verb":
            if subject := _local_subject(reading, head):
                return ParticipantLink(head, subject, unit, "reflexive", "same")
            break
    return None


def _recipient(verb, prep, reg):
    if reg.unit_in_category(prep, "attention_target_preposition"):
        return reg.unit_in_category(verb, "directed_attention_verb")
    return (reg.unit_in_category(prep, "recipient_receipt_preposition")
            and any(reg.unit_in_category(verb, category) for category in (
                "transfer_out", "recipient_transfer_verb", "addressee_verb",
            )))


def _compatible_reflexive(unit: Unit, target: Unit, reg: Registry) -> bool:
    """Speech roles and nonpersonal forms need a matching local anchor."""
    role = target.features.get("origo_role")
    if role is not None:
        return role in _UTTERANCE_REFLEXIVES and reg.unit_in_category(unit, _UTTERANCE_REFLEXIVES[role])
    if reg.unit_in_category(unit, "nonpersonal_reflexive"):
        return target.sense() == "noun" and not reg.unit_in_category(target, "person")
    # Remaining forms must supply their own number and paradigm in the pack.
    return getattr(reg.lexicon.get(unit.surface.casefold()), "anaphoric_form", None) is not None


def participant_links(reading: Reading, reg: Registry) -> list[ParticipantLink]:
    """An object reachability link alone can cross a preposition or hit an owner."""
    owners = {u.features["owner_ref_uid"] for u in reading.units
              if "owner_ref_uid" in u.features}
    links = []
    for i, verb in enumerate(reading.units):
        if verb.sense() != "verb" or not (subject := _local_subject(reading, verb)):
            continue
        if subject.sense() == "pronoun" and not personal_form(subject, reg):
            continue
        direct = _target(verb, "dobj")
        prep = None
        for unit in reading.units[i + 1:]:
            if (unit.sense() in ("verb", "complementizer", "conjunction", "punct")
                    or reg.unit_in_category(unit, "comparison_standard_marker")):
                break
            if unit.sense() == "preposition":
                prep = unit
                continue
            if unit.uid in owners:
                links.append(ParticipantLink(verb, subject, unit, "possessor", "permitted"))
                continue
            if unit.sense() != "name" and not (
                    unit.sense() == "pronoun" and reg.unit_in_category(unit, "animate_object_pronoun")):
                continue
            if prep is None and direct is unit:
                links.append(ParticipantLink(verb, subject, unit, "object", "distinct"))
            elif (prep is not None and _target(prep, "object") is unit
                  and (anchor := _target(prep, "anchor")) is not None
                  and anchor in (verb, direct) and _recipient(verb, prep, reg)):
                links.append(ParticipantLink(verb, subject, unit, "recipient", "distinct"))
    return links


@dataclass
class Pending:
    candidates: list[deixis.Referent]
    metric: deixis.Distance
    measured_actor: bool = False


def _compatible_filter(excluded, reason):
    def keep(candidate, origin):
        return excluded.get(candidate.key) != reason

    keep.__name__ = reason
    return keep


def _constraints(links, unit):
    for link in links:
        if unit is link.subject:
            role, peer = "subject", link.dependent
        elif unit is link.dependent:
            role, peer = link.role, link.subject
        else:
            continue
        yield deixis.ParticipantConstraint(
            link.predicate.surface if link.predicate else None,
            link.predicate.uid if link.predicate else None,
            role if link.predicate else link.role,
            peer.surface, peer.uid, link.relationship, link.sources,
        )


def _form_constraints(pending, domains, links, reg):
    """A shared candidate must fit both forms, even across clause boundaries."""
    direct = {frozenset((link.subject, link.dependent)): i for i, link in enumerate(links)
              if link.relationship == "distinct"}
    marked = [u for u in pending if personal_form(u, reg)
              and getattr(reg.lexicon.get(u.surface.casefold()), "anaphoric_form", None)]
    for a, b in combinations(marked, 2):
        if (domains[a].isdisjoint(domains[b])
                or anaphoric_forms_agree([a.surface, b.surface], "singular", reg)):
            continue
        index = direct.get(frozenset((a, b)))
        if index is None:
            links.append(ParticipantLink(None, a, b, "reference forms", "distinct", ("form",)))
        else:
            links[index] = replace(links[index], sources=("grammar", "form"))


def visible_person_readings(readings, reading):
    return [r for r in readings if r.sentence_index <= reading.sentence_index
            and (not r.assumption or reading.assumption or reading.text.rstrip().endswith("?"))]


def resolve_participants(readings, reading, pending, reflexives, reg, journal):
    """Decide before mutating any participant, preserving independent commitments."""
    links = participant_links(reading, reg) + reflexives
    reflexive_units = {link.dependent for link in reflexives}
    # A local possessor may point at a subject which is itself still pending.
    # Share the accessible pool, never the unresolved spelling or a forced
    # identity. The determiner must satisfy its own agreement constraints.
    for unit, request in pending.items():
        if len(request.candidates) == 1:
            anchor = request.candidates[0].payload
            if anchor in pending and anchor is not unit:
                pending[unit] = pending[anchor]

    for link in reflexives:
        subject = link.subject
        if subject in pending:
            pending[link.dependent] = pending[subject]
            continue
        target = _target(subject, "refers") if subject.sense() == "pronoun" else subject
        candidates = []
        if target is not None:
            candidates.append(deixis.Referent(
                deixis.PERSON, reference_from_unit(target).binding_key(), target,
                reading.sentence_index, subject.span,
            ))
        pending[link.dependent] = Pending(candidates, deixis.constant)

    visible = visible_person_readings(readings, reading)
    domains = {}
    identities = {}
    excluded = {}
    for unit, request in pending.items():
        forms = [unit.surface]
        known_form = getattr(reg.lexicon.get(unit.surface.casefold()), "anaphoric_form", None)
        allowed = set()
        excluded[unit] = {}
        for candidate in request.candidates:
            if unit in reflexive_units and not _compatible_reflexive(unit, candidate.payload, reg):
                excluded[unit][candidate.key] = "reflexive-anchor"
            elif known_form and not compatible_mentions(
                    candidate.payload, forms, reg, visible, personal=True,
                    measured_actor=request.measured_actor):
                excluded[unit][candidate.key] = "reference-form"
            else:
                allowed.add(candidate.key)
                identities[candidate.key] = reference_from_unit(candidate.payload)
        domains[unit] = allowed
    _form_constraints(pending, domains, links, reg)
    dependencies = []
    connected = {u for link in links if link.relationship != "permitted"
                 for u in (link.subject, link.dependent)}
    for unit in connected.intersection(pending):
        request = pending[unit]
        allowed = domains[unit]
        if request.metric is not deixis.constant and allowed:
            # Preserve the question-assumption boundary before joining roles.
            origin = deixis.Origo(reading.sentence_index, unit.span)
            distances = {c.key: request.metric(c, origin) for c in request.candidates if c.key in allowed}
            best = min(distances.values())
            domains[unit] = {k for k, d in distances.items() if d == best}
            for key in allowed - domains[unit]:
                excluded[unit][key] = "outside-nearest-assumption"

    for link in links:
        subject, dependent = link.subject, link.dependent
        if dependent not in pending and subject not in pending:
            continue
        relation = link.relationship
        if subject in pending and dependent in pending:
            if relation != "permitted":
                dependencies.append((subject, dependent, relation))
        elif relation == "distinct":
            unit, fixed = (subject, dependent) if subject in pending else (dependent, subject)
            if fixed.sense() == "pronoun" and not personal_form(fixed, reg):
                continue
            identity = reference_from_unit(fixed)
            if identity.resolved:
                conflicts = {key for key in domains[unit]
                             if not distinct_references(identity, identities[key])}
                domains[unit] -= conflicts
                excluded[unit].update(dict.fromkeys(conflicts, "distinct-participants"))

    proofs = {} if journal is not None else None
    support, deferred = _supported(domains, dependencies, identities, evidence=proofs)
    winners = {}
    for unit, request in pending.items():
        allowed = support[unit]
        for key in domains[unit] - allowed:
            excluded[unit][key] = ("assignment-limit" if key in deferred.get(unit, ())
                                   else "no-compatible-assignment")
        winner = deixis.resolve(
            request.candidates, deixis.Origo(reading.sentence_index, unit.span),
            request.metric, dimension=deixis.PERSON, journal=journal,
            filters=tuple(_compatible_filter(excluded[unit], reason)
                          for reason in sorted(set(excluded[unit].values()))),
            constraints=tuple(_constraints(links, unit)) if journal is not None else (),
            assignment=proofs[unit] if proofs is not None else None,
            source="bind-reflexive" if unit in reflexive_units else "bind-discourse",
        )
        if winner is not None:
            winners[unit] = winner.payload
    return winners
