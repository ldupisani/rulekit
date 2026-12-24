"""Evidence carried by an explicit comparison and its two operands."""
from __future__ import annotations

from dataclasses import replace

from . import deixis
from .event_evidence import event_id
from .learn import _bound, _lemma
from .model import GroupTotal, Quantity, Relation
from .models.core import ComparisonEvent, ComparisonScope, EventAttribution
from .obligations import _article_licenses_noun
from .reference_identity import reference_from_unit
from .reporting_periods import period_annotation


def _object(reading, index):
    """Retain the possessed noun even when the PP link points at its determiner."""
    from .event_scope import _object_index

    obj = _bound(reading.units[index], "object")
    if obj and obj.sense() == "pronoun":
        pos = _object_index(reading.units, index)
        if pos < len(reading.units) and reading.units[pos].features.get("owner_ref_uid") == obj.uid:
            return reading.units[pos]
    return obj


def _adjunct(prep, obj, verb, reg):
    """Only declared roles can license a projection. Keep unknown sites closed."""
    marker, key = _lemma(prep), _lemma(obj)
    if (reg.word_in_category(verb, "joint_collection_action")
            and reg.word_in_category(marker, "temporal_on_point_preposition")):
        from .temporal_scope import temporal_phrase
        if temporal := temporal_phrase((prep, obj), reg):
            return ComparisonScope(time=temporal.label, temporal=temporal)
    if (reg.word_in_category(verb, "possession_state")
            and reg.word_in_category(marker, "spatial_location_preposition")
            and reg.word_in_category(marker, "quantity_location_preposition")
            and reg.word_in_category(key, "personal_inventory")):
        site = reference_from_unit(obj)
        if site.resolved and site.owner:
            return ComparisonScope(site=site, marker=marker, role="inventory")
    if reg.word_in_category(marker, "quantity_topic_preposition"):
        # A topic needs a qualified item, never an unqualified inventory.
        return ComparisonScope(unresolved=True)
    if obj.sense() == "pronoun" and reg.word_in_category(marker, "spatial_preposition"):
        # A possessive by itself does not identify the site that follows it.
        return ComparisonScope(unresolved=True)
    roles = reg.matching_adposition_roles(marker, key, verb, name_object=obj.sense() == "name")
    if reg.word_in_category(key, "timeperiod") and reg.word_in_category(marker, "temporal_preposition"):
        if "temporal-point" in roles and not obj.features.get("qualifier"):
            return ComparisonScope(time=obj.features["fold"])
        return ComparisonScope(unresolved=True)
    spatial = [role for role in roles if role.startswith("spatial-")]
    if reg.word_in_category(marker, "spatial_preposition") and (
        spatial or reg.word_in_category(key, "quantity_location")
        or reg.word_in_category(key, "spatial_reference_noun")
    ):
        site = reference_from_unit(obj)
        if len(spatial) != 1 or not site.resolved:
            return ComparisonScope(unresolved=True)
        return ComparisonScope(site=site, marker=marker, role=spatial[0])
    return None


def _merge(left, right):
    if left is None or right is None:
        return left or right
    if left.unresolved or right.unresolved or bool(left.site) == bool(right.site):
        return ComparisonScope(unresolved=True)
    return replace(left if left.site else right, time=left.time or right.time,
                   temporal=left.temporal or right.temporal)


def _group_members(standard, tail, reg):
    """A marked sum of named participants is one comparison operand."""
    from .patterns import _named_enumeration

    if not standard or not tail or not reg.unit_in_category(tail[-1], "group_total_marker"):
        return None
    members = _named_enumeration((standard, *tail[:-1]), reg)
    return tuple(sorted(members)) if members else None


def _complete_standard(tail, standard, predicated, reg):
    """Check the right boundary of this match, independently of other readers.

    An introductory phrase or the subject's possessor precedes the comparison.
    A relative or coordinated clause can supply an independent anchor after it.
    Neither licenses ignoring a predicate or modifier within the standard.
    """
    from .patterns import _RELATIVE_MARKER_SENSES

    if not tail:
        return True
    first = tail[0]
    if first.sense() == "conjunction" or first.sense() in _RELATIVE_MARKER_SENSES:
        if any(u.sense() == "verb" for u in tail[1:]):
            return True
    if predicated or not standard:
        return False
    # A place identified by its own relative clause may modify the named
    # participant. Never use that exception after an explicit predicate.
    return (len(tail) >= 4 and reg.unit_in_category(first, "spatial_location_preposition")
            and _bound(first, "anchor") is standard and _bound(first, "object") is tail[1]
            and tail[2].sense() in _RELATIVE_MARKER_SENSES
            and any(u.sense() == "verb" for u in tail[3:]))


def scope_quantity(fact, prep, obj, reading, consumed, reg):
    """An explicitly attached adjunct belongs to this observation alone."""
    if prep and obj:
        scope = _adjunct(prep, obj, fact.verb, reg) or ComparisonScope(unresolved=True)
    elif fact.segment:
        # The optional adjunct may have failed to bind its complement.
        # An unmatched restriction cannot become an unrestricted amount.
        last = max((i for i, u in enumerate(reading.units) if u.uid in consumed), default=-1)
        if last < 0 or last + 1 >= len(reading.units) or reading.units[last + 1].sense() != "preposition":
            return fact
        scope = ComparisonScope(unresolved=True)
    else:
        return fact
    if (prep and obj and scope.unresolved and not fact.is_state and not obj.features.get("qualifier")
            and "temporal-duration" in reg.matching_adposition_roles(_lemma(prep), _lemma(obj), fact.verb)):
        # A bounded period is an event label, never a calendar date
        # shared with the other conjunct or a point on a state timeline.
        scope = ComparisonScope(time=_lemma(obj), role="temporal-duration", marker=_lemma(prep))
    if scope.role == "inventory" and scope.site.owner != fact.entity_ref:
        scope = ComparisonScope(unresolved=True)
    source = replace(fact.provenance, scope=scope, temporal=scope.temporal)
    return replace(fact, time=scope.time, provenance=source)


def scope_relation(fact, reading, slots, fields, reg, *, consumed=None, local_modifiers=()):
    """A modifier of the compared amount scopes both sides unless both are explicit."""
    def operand(name):
        raw = fields.get(name)
        if isinstance(raw, str) and raw.startswith("{") and raw.endswith("}"):
            return slots.get(raw[1:-1].partition(".")[0])
        return None

    verb, item, standard = map(operand, ("verb", "measure", "standard"))
    if standard_item := slots.get("standard_item"):
        if ("standard_tail_verb" not in slots or standard_item.features.get("owner")
                or standard_item.features.get("label")):
            return None
        fact = replace(fact, standard_measure=_lemma(standard_item),
                       standard_qualifier=standard_item.features.get("qualifier"))
    if verb and hasattr(verb, "uid"):
        fact = replace(fact, provenance=replace(fact.provenance, predicate_uid=verb.uid))
    if span := slots.get("echo_span"):
        predicate, subject = slots.get("echo_verb"), operand("subject")
        if not (predicate and verb and subject and standard):
            return None
        event = ComparisonEvent(
            event=event_id(reading.sentence_index, predicate.uid), duration=span.surface,
            subject_number=subject.features.get("number"),
            standard_number=standard.features.get("number"),
            subject_past=reg.unit_in_category(verb, "past_tense_clause_verb"),
            standard_past=reg.unit_in_category(predicate, "past_tense_clause_verb"),
        )
        fact = replace(
            fact, standard_span=(_lemma(span), span.features["value"]),
            provenance=replace(fact.provenance, comparison_event=event),
        )
    if not verb or not item or not fact.measure:
        return fact
    if any(isinstance(x, tuple) for x in (verb, item, standard)):
        return fact
    # Only a bare item class ("more apples than pears") can defer to
    # the same-holder resolver. Plural participants keep their scope.
    predicated = any(key in slots for key in ("past_support", "present_support", "standard_tail_verb"))
    item_class = (
        standard and standard.sense() == "noun" and not predicated
        and standard.features.get("number") == "plural"
        and not fact.standard_ref.described and not _article_licenses_noun(reading, standard, reg)
        and not reg.unit_in_category(standard, "quantity_holder")
    )
    if consumed is not None:
        last = max((i for i, u in enumerate(reading.units) if u.uid in consumed), default=-1)
        if last < 0:
            return None
        remainder = [u for u in reading.units[last + 1:] if u.sense() not in {"article", "punct"}]
    if item_class:
        if any(key in slots for key in ("event_city", "source_day", "source_period")):
            return None  # A second measure cannot inherit a participant's collection scope.
        if consumed is not None and not _complete_standard(remainder, standard, predicated, reg):
            return None
        return fact
    left = right = None
    if "event_city" in slots or "source_day" in slots or "source_period" in slots:
        from .collection_scope import event_restriction
        left = event_restriction(slots, reg, prep="event_site", place="event_city")
    covered = set()
    heads = {item.uid, verb.uid}
    if standard:
        heads.add(standard.uid)
    if tail := slots.get("standard_tail_verb"):
        heads.add(tail.uid)
    if standard_item:
        heads.add(standard_item.uid)
    for i, prep in enumerate(reading.units):
        if prep.sense() != "preposition" or prep.uid in local_modifiers:
            continue
        if prep is slots.get("event_site") or prep in slots.get("source_day", ()):
            continue  # already bound by the pre-standard event construction
        head = _bound(prep, "anchor")
        obj = _object(reading, i)
        if not head or not obj or "value" in obj.features:
            continue
        if head.uid not in heads:
            continue
        scope = _adjunct(prep, obj, fact.verb, reg)
        if scope and not scope.unresolved:
            covered.update((prep.uid, obj.uid))
            if scope.site and scope.site.owner:
                covered.add(obj.features.get("owner_ref_uid"))
        if not scope and prep == slots.get("pp_prep"):
            scope = ComparisonScope(unresolved=True)
        if standard and prep.span[0] > standard.span[0]:
            right = _merge(right, scope)
        else:
            left = _merge(left, scope)
    if consumed is not None:
        remainder = [u for u in remainder if u.uid not in covered]
        # A trailing relative day has no paired date for the other operand.
        # Preserve the relation for inspection but block either projection.
        if remainder and reg.unit_in_category(remainder[0], "day_deictic_marker"):
            right = ComparisonScope(unresolved=True)
            remainder = remainder[1:]
        if not predicated and (members := _group_members(standard, remainder, reg)):
            if (fact.subject in members or len(set(members)) != len(members)
                    or fact.standard_ref.described or left or right):
                return None
            # A separate key prevents a member's quantity from satisfying
            # the group or an inverse projection from answering for a member.
            return replace(fact, standard="+".join(members), standard_ref=None, standard_members=members)
        if not _complete_standard(remainder, standard, predicated, reg):
            return None
    # A person's own inventory identifies the holding. Keep the site in
    # evidence, without extending it to somebody else's possessions.
    if left and left.role == "inventory" and left.site.owner != fact.subject_ref:
        left = ComparisonScope(unresolved=True)
    if right and right.role == "inventory" and right.site.owner != fact.standard_ref:
        right = ComparisonScope(unresolved=True)
    if "scoped_time_seen" in slots and not (left and left.time and right and right.time):
        return replace(fact, provenance=replace(
            fact.provenance, scope=ComparisonScope(unresolved=True),
            standard_scope=ComparisonScope(unresolved=True),
        ))
    if not (left or right):
        return fact
    # A trailing modifier alone could restrict just the standard.
    if left is None:
        left = ComparisonScope(unresolved=right.role != "inventory")
    if right is None:
        # A repeated predicate can identify a distinct event on the
        # standard side. Its place must come from that event itself.
        separate = left.role == "spatial-location" and predicated
        right = ComparisonScope() if separate else left
    source = replace(fact.provenance, scope=left, standard_scope=right,
                     attribution=EventAttribution(fact.verb, verb.span[0]))
    return replace(fact, provenance=source)


def bind_comparison_heads(store, premises):
    """Index a counted predicate by attribution, or by a unique matching verb.

    Keep surface inflections local to comparison resolution. A raw verb
    spelling is not an explicit timeline declaration on a standalone fact.
    """
    by_sentence = {reading.sentence_index: [u for u in reading.units if u.sense() == "verb"]
                   for reading in premises}
    for q in (*store.by_kind(Quantity), *store.by_kind(Relation), *store.by_kind(GroupTotal)):
        source = q.provenance
        if source.temporal_perspective or not q.verb:
            continue
        heads = [u for u in by_sentence.get(source.sentence, ()) if _lemma(u) == q.verb
                 and (source.predicate_uid is None or u.uid == source.predicate_uid)
                 and (not source.attribution or u.span[0] == source.attribution.position)]
        if len(heads) == 1:
            store.comparison_heads[source, q.verb] = heads[0].surface


def scope_observations(facts, reading, reg):
    """Recover only a modifier attached to this predicate or its counted object."""
    for index, fact in enumerate(facts):
        if not isinstance(fact, Quantity):
            continue
        scope = None
        for i, prep in enumerate(reading.units):
            if prep.sense() != "preposition":
                continue
            if (reg.word_in_category(_lemma(prep), "infinitival_marker")
                    and i + 1 < len(reading.units) and reading.units[i + 1].sense() == "verb"):
                continue  # Its complement's site is handled by the purpose frame.
            head, obj = _bound(prep, "anchor"), _object(reading, i)
            if not head or not obj or "value" in obj.features:
                continue
            if not ((_lemma(head) == fact.measure and head.features.get("value") == fact.value)
                    or (head.sense() == "verb" and fact.event_position ==
                        (reading.sentence_index, head.span[0]))):
                continue
            scope = _merge(scope, _adjunct(prep, obj, fact.verb, reg))
        if scope:
            facts[index] = replace(fact, provenance=replace(fact.provenance, scope=scope))


def compatible_evidence(rel, reference, amounts, log):
    """Never fill an explicit side from an unclassified count or a different site."""
    required = (rel.provenance.scope if reference == rel.subject_ref
                else rel.provenance.standard_scope)
    if not required:
        return not any(q.time or (q.provenance.scope and not _own_inventory(q)) for q in amounts)
    if required.unresolved or not amounts:
        return False
    for q in amounts:
        scope = q.provenance.scope or ComparisonScope(time=q.time)
        if scope.unresolved or (q.time and q.time != required.time):
            return False
        if (required.role == "inventory" and reference != rel.subject_ref
                and required == rel.provenance.scope):
            if not q.provenance.scope and not q.time:
                # Only the subject's own container is stated. A unique
                # holding need not put the other person in that container.
                continue
            if not _own_inventory(q):
                return False
            # Parallel inventories have the same descriptor, each with its
            # own resolved owner. Never transfer the first holder's site.
            if scope.site == replace(required.site, owner=q.entity_ref) and scope.marker == required.marker:
                continue
            return False
        for dimension, observed, expected in (
            (deixis.TIME, scope.time, required.time),
            (deixis.PLACE, scope.site, required.site),
        ):
            if observed is None and expected is None:
                continue
            candidates = [] if not observed else [deixis.Referent(
                dimension, observed.binding_key() if dimension == deixis.PLACE else observed,
                payload=observed, sentence=q.provenance.sentence)]
            if not deixis.resolve(
                candidates, deixis.Origo(sentence=rel.provenance.sentence), deixis.constant,
                filters=[lambda candidate, _, target=expected: candidate.payload == target],
                dimension=dimension, journal=log.journal, source="comparison/operand",
            ):
                return False
        if (scope.marker, scope.role) != (required.marker, required.role):
            return False
    return True


def _own_inventory(q):
    scope = q.provenance.scope
    return bool(scope and scope.role == "inventory" and scope.site.owner == q.entity_ref and not scope.time)


def derived_fields(rel, reg, *, inverse=False):
    scope = rel.provenance.standard_scope if inverse else rel.provenance.scope
    if not scope:
        return {}
    state = any(reg.word_in_category(rel.verb, cat) for cat in ("state", "non_event_verb"))
    return {"time": scope.time, "occurrence": None if state else rel.provenance.sentence}


def _question_scope(query, question, verb, reg):
    scope = None
    for i, unit in enumerate(question.units):
        if unit.sense() == "preposition" and (obj := _object(question, i)):
            # A requested duration unit is a measure, not a calendar point.
            if "value" in obj.features or (_lemma(obj) == query.get("measure")
                    and reg.word_in_category(_lemma(obj), "duration_measure")):
                continue
            scope = _merge(scope, _adjunct(unit, obj, verb, reg))
        elif reg.word_in_category(unit.features.get("qualifier") or "", "relative_period_attribute"):
            scope = _merge(scope, ComparisonScope(time=period_annotation(reference_from_unit(unit))))
    return scope


def select_stated_scope(query, question, premises, store, reg, log):
    """Select one explicitly located or dated segment of a stated holding.

    Only a single coordinated assertion is eligible. Other holdings or
    changes need reconciliation before projecting an individual segment.
    """
    if query.get("consumer") != "single-entity":
        return None
    rows = [q for q in store.by_kind(Quantity)
            if (q.entity, q.measure.partition("[")[0]) == (query.get("entity"), query.get("measure"))]
    if (len(rows) < 2 or not any(q.segment for q in rows)
            or any(not q.is_state or not q.provenance.scope or q.provenance.scope.unresolved
                   or not q.provenance.attribution for q in rows)
            or len({(q.entity_ref, q.measure, q.event_position) for q in rows}) != 1):
        return None
    scope = _question_scope(query, question, rows[0].verb, reg)
    if not scope or scope.unresolved:
        return None
    dimension = deixis.PLACE if scope.site else deixis.TIME
    picked = deixis.resolve(
        [deixis.Referent(dimension, q.provenance.scope.key(), payload=q,
                         sentence=q.provenance.sentence) for q in rows],
        deixis.Origo(sentence=question.sentence_index), deixis.constant,
        filters=[lambda ref, _: ref.payload.provenance.scope == scope],
        dimension=dimension, journal=log.journal, source="comparison/stated-segment",
    )
    if not picked:
        return None
    from .event_evidence import quantity_events
    from .event_scope import Decision, EventScope
    return EventScope(tuple(
        Decision(row, "included" if row.quantity is picked.payload else "excluded", "stated observation")
        for row in quantity_events(premises, store) if row.quantity in rows
    ))


def requested_scope(query, question, store, reg):
    """A restricted difference cannot answer an unrestricted total or another period."""
    rows = [q for q in store.by_kind(Quantity)
            if (q.provenance.source == "synth/relation"
                or (q.provenance.scope and q.provenance.attribution and q.provenance.source != "fold"))
            and (not query.get("entity") or query["entity"] == q.entity)
            and (not query.get("measure") or query["measure"] == q.measure)]
    if not rows:
        return None
    scope = _question_scope(query, question, rows[0].verb, reg)
    if (len(rows) > 1 and any(q.segment for q in rows)
            and len({(q.entity_ref, q.measure, q.event_position) for q in rows}) == 1):
        # An explicitly split list can supply its joint total. For a
        # restricted event ask select_events evaluates EACH segment.
        if not scope or all(not q.is_state and q.verb == query.get("verb") for q in rows):
            return None
    if not any(q.provenance.scope for q in rows):
        # Location inherited through an infinitival purpose must still
        # pass the separate single-root shared-place proof.
        return False if scope and scope.time else None
    if not scope:
        if all(_own_inventory(q) or q.provenance.scope in (None, ComparisonScope()) for q in rows):
            return None
        # An ellipsis names the one salient event, not an unrestricted
        # total of the measure across multiple occasions or sites.
        if query.get("consumer") == "single-entity-elided-measure" and len(rows) == 1:
            row, = rows
            return bool(row.provenance.scope.role == "spatial-location"
                        and row.verb == query.get("verb")
                        and sum(q.entity_ref == row.entity_ref for q in store.by_kind(Quantity)) == 1)
    return bool(scope and not scope.unresolved and all(
        q.provenance.scope == scope for q in rows
    ))
