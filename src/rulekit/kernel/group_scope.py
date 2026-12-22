"""License member projections at the matched subject and predicate, before saturation."""
from dataclasses import replace

from .class_scope import group_reading, occurrence_id
from .collection_scope import coherent_order, event_match, event_restriction
from .model import Existential, Generic, GroupClaim, GroupTotal, Quantified
from .models.logic import UnresolvedClassClaim
from .models.core import EventReading, ReportReading, RetentionScope, TimeReading, VerbalPredicate
from .patterns import (
    SKIPPABLE_SENSES, _canonical_phrase, _field_location, _lemma_of, _split_time_anchor,
    _unit_in_category, location_restriction, span_swallowed_indefinite,
)
from .temporal import logic_perspective
from .temporal_scope import Relation as TimeRelation, bind_relative, marker_scope, relate


def _choices(document):
    return document.premise_readings if document else {}


def _predicate_kind(content, reg):
    if any(_unit_in_category(u, cat, reg) for u in content
           for cat in ("collective_marker", "joint_adverb")):
        return "joint"
    head = []
    for unit in content:
        if unit.sense() == "preposition":
            break
        head.append(unit)
    if not head:
        return ""
    last = head[-1]
    if _unit_in_category(last, "collective_identity", reg) and last.features.get("number") != "plural":
        return "identity"
    if len(head) == 1 and _unit_in_category(last, "reciprocal_role", reg):
        return "reciprocal"
    return ""


def coordinated_property(source, rule, slots, reading, reg, document):
    """Plural agreement establishes the roster. Distribution needs positive evidence."""
    names = tuple(_lemma_of(slots[s]) for s in rule.group_subjects)
    if len(set(names)) != len(names):
        return None, None
    span = slots["pred"]
    content, anchor = _split_time_anchor([u for u in span if u.sense() not in SKIPPABLE_SENSES], reg)
    location = location_restriction(span, reg)
    site = _field_location("{pred}", slots, reg)
    head = content[:-2] if location else content
    kind = _predicate_kind(content, reg)
    if not kind:
        if not head and location:
            kind = "location"
        elif len(head) == 1 and (
            _unit_in_category(head[0], "individual_property", reg)
            or (head[0].features.get("number") == "plural" and _unit_in_category(head[0], "individual_role", reg))
        ):
            kind = "property"
        else:
            return None, None
    pred = _canonical_phrase(span)
    scope = {"reciprocal": "reciprocal", "identity": "collective", "joint": "collective"}.get(kind, "distributive")
    claim = GroupClaim(replace(source, temporal_perspective="present"), kind, names, pred=pred,
                       indef_obj=span_swallowed_indefinite(span, reading, reg))
    claim = group_reading(claim, reading.text, _choices(document), scope,
                          members=names, predicate=pred, site=site, anchor=anchor)
    return claim.provenance, None if scope == "distributive" else claim


def _prior_collections(fact, document, perspective):
    """Both temporal and object references require the same compatible episodes."""
    groups = {g.event: g for g in document.group_readings.values()}
    for s in document.retention_readings.values():
        g = groups.get(s.source_event)
        if (s.sentence >= fact.provenance.sentence or not g or g.kind != "collection-result"
                or document.readings[s.sentence].assumption
                or s.measure != fact.measure or set(s.members) != set(fact.members)
                or s.activity != fact.pred or s.perspective != perspective or g.activity != fact.verb):
            continue
        yield s, g


def _retention_reference(fact, reading, document, reg, activity_scope, perspective):
    """Retain a tie as a separate premise choice. Never infer an unmentioned coordinate."""
    from . import deixis

    source = fact.provenance
    reference = None
    if not document:
        return None
    eligible = []
    for s, g in _prior_collections(fact, document, perspective):
        match = event_match(activity_scope, g, reg, reading.calendar)
        if match:
            eligible.append(s)
        elif match is None:
            return None
    if len(eligible) > 1:
        # Bind the choice to the referring clause AND its alternative occurrences.
        key = occurrence_id(source, reading.text, ("event", tuple(s.id for s in eligible)))
        options = tuple(s.event for s in eligible)
        choice = _choices(document).get(key)
        if choice is not None and choice not in (*options, "unresolved"):
            raise ValueError("unsupported antecedent for this collection reference")
        reference = EventReading(key, source.sentence, source.source, options,
                                 choice if choice in options else None,
                                 "confirmed" if choice else "ordinary")
        if reference.selected:
            eligible = [s for s in eligible if s.event == reference.selected]
    bound = deixis.resolve(
        [deixis.Referent(deixis.DISCOURSE, s.event, sentence=s.sentence, payload=s)
         for s in eligible], deixis.Origo(sentence=source.sentence), deixis.constant,
        dimension=deixis.DISCOURSE, source="read/retained-portion", journal=document.log.journal,
    )
    if not bound and not reference:
        return None
    return (bound.payload.event if bound else ""), reference


def _premise_choice(kind, source, reading, document, dimension, options, **kwargs):
    key = occurrence_id(source, reading.text, (dimension, reading.calendar))
    choice = _choices(document).get(key)
    if choice is not None and choice not in (*options, "unresolved"):
        raise ValueError("unsupported choice for this temporal occurrence")
    return kind(key, source.sentence, source.source, options,
                choice if choice in options else None, "confirmed" if choice else "ordinary", **kwargs)


def _time_choice(scope, source, reading, document, reg, event, other, *, outcome=False):
    time = scope.temporal
    if not time or not time.part or time.period or time.weekday or time.relative:
        return scope, None
    def possible(word):
        if reg.temporal_offsets.get(word, 1) > 0:
            return False
        day = marker_scope(word, reg)
        candidate = replace(time, period=day.period)
        order = relate(candidate, other.temporal, reg, reading.calendar)
        return order != (TimeRelation.BEFORE if outcome else TimeRelation.AFTER)

    days = tuple(sorted((w for w in reg.cat_members_deep("day_deictic_marker") if possible(w)),
                        key=lambda w: (reg.temporal_offsets[w], w)))
    if not days:
        return scope, None
    choice = _premise_choice(TimeReading, source, reading, document, ("day", event),
                             (*days, "other-day"), anchor=time.part, target=event)
    if choice.selected in days:
        day = marker_scope(choice.selected, reg)
        if day.period:
            time = replace(time, period=day.period, origin="confirmed")
            scope = replace(scope, temporal=time)
    return scope, choice


def _reports(fact, link, reading, document, reg):
    if not document or fact.kind != "collection-result" or not link.temporal:
        return None
    prior = [f for results in document.rule_results.values() for result in results for f in result.facts
             if isinstance(f, GroupClaim) and f.kind == fact.kind and not f.provenance.assumption
             and f.provenance.sentence < link.sentence and set(f.members) == set(fact.members)
             and f.measure == fact.measure and f.pred == fact.pred and f.verb == fact.verb
             and f.provenance.retention_scope and f.provenance.retention_scope.perspective == link.perspective]
    if len(prior) != 1:
        return None
    first = prior[0].provenance.retention_scope
    if not first.temporal or (first.site and link.site and first.site != link.site):
        return None
    relation = relate(first.temporal, link.temporal, reg, reading.calendar)
    if relation.excludes:
        return None
    options = ("separate",)
    if (relation == TimeRelation.SAME and first.site == link.site and first.site_relation == link.site_relation
            and prior[0].value == fact.value):
        options += ("repeated",)
    return _premise_choice(ReportReading, fact.provenance, reading, document,
                           ("reports", first.id, first.temporal, link.temporal), options,
                           previous=first.event)


def scope_group(fact, emission, slots, reading, reg, document):
    """Class scope and group participation have separate sources of authority."""
    source = fact.provenance
    content = [u for u in reading.units if u.sense() not in SKIPPABLE_SENSES]
    _, anchor = _split_time_anchor(content, reg)
    participation = emission.participation
    if isinstance(fact, GroupTotal):
        participation = "collective"
    elif not participation:
        # A class restriction does not license member instantiation of a
        # collective. Inspect the predicate span only, never the entire story.
        template = emission.fields.get("pred", "")
        from .patterns import _TEMPLATE
        bound = [slots.get(m[1]) for m in _TEMPLATE.finditer(template)]
        units = [u for value in bound if value for u in (value if isinstance(value, tuple) else (value,))
                 if u.sense() not in SKIPPABLE_SENSES]
        kind = _predicate_kind(_split_time_anchor(units, reg)[0], reg)
        if not kind or not isinstance(fact, (Quantified, Existential, Generic, UnresolvedClassClaim)):
            return fact
        if isinstance(fact, UnresolvedClassClaim) and (fact.alternative or fact.restriction):
            return fact
        if kind != "joint" and (not _TEMPLATE.fullmatch(template) or not isinstance(bound[0], tuple)):
            return fact
        participation = "reciprocal" if kind == "reciprocal" else "collective"
        quantifier = (source.class_reading.selected or "unresolved" if source.class_reading else
                      "class-wide" if isinstance(fact, Quantified) else
                      "generic" if isinstance(fact, Generic) else "existential")
        # A generic is already exception-tolerant and has no member projection.
        # Preserve its independent inner and outer polarity.
        if not isinstance(fact, Generic):
            fact = GroupClaim(source, kind, cls=fact.cls, quantifier=quantifier,
                              pred=fact.pred, polarity=fact.polarity)
    members = getattr(fact, "members", ())
    if members and (len(members) < 2 or len(set(members)) != len(members)):
        return None
    verb = getattr(fact, "verb", "")
    collection = isinstance(fact, GroupClaim) and fact.kind in {"collection-result", "retained-portion"}
    if collection:
        if not members or (slots.get("actor") and slots["actor"].features.get("referent_group") != members):
            return None
        if (logic_perspective(slots["outcome"].surface, reg) != logic_perspective(slots["action"].surface, reg)
                or any(slots[k].features.get("reference_qualifiers") for k in ("theme", "items")
                       if k in slots and not (k == "theme" and fact.completeness == "exclusion"
                                              and slots[k].features.get("value_kind") == "count"))):
            return None
    pred = getattr(fact, "pred", "") or getattr(fact, "measure", "")
    if isinstance(pred, VerbalPredicate):
        if pred.recurrence:
            anchor = ""
        pred = pred.phrase
    if slots.get("marker") and slots.get("each"):
        return None
    marker = slots.get("marker") or slots.get("each")
    if marker and participation == "ambiguous":
        if _unit_in_category(marker, "separate_activity", reg) or _unit_in_category(marker, "distributive_quantifier", reg):
            participation = "distributive"
        elif _unit_in_category(marker, "joint_adverb", reg) or _unit_in_category(marker, "collective_marker", reg):
            participation = "collective"
        else:
            return None
    if isinstance(fact, GroupClaim) and fact.kind == "activity":
        fact = replace(fact, indef_obj=span_swallowed_indefinite((slots["object"],), reading, reg))
    event = ""
    if verb and emission.participation:
        head = slots.get("action")
        if head:
            perspective = logic_perspective(head.surface, reg)
            if perspective:
                fact = replace(fact, provenance=replace(source, temporal_perspective=perspective))
            if not _unit_in_category(head, "state", reg):
                event = f"s{source.sentence}:u{head.uid}"
    site = _field_location(emission.fields.get("pred", ""), slots, reg)
    if emission.total_item and fact.scope:
        prefix = reading.units[:reading.units.index(slots[emission.total_item])]
        if pair := location_restriction(tuple(prefix[:-1]), reg):
            site = _lemma_of(pair[0]), _lemma_of(pair[1])
    if slots.get("prep") and slots.get("place"):
        site = _lemma_of(slots["prep"]), _lemma_of(slots["place"])
    if collection:
        outcome = slots["outcome"]
        # Do not spread a sentence-final outcome adjunct to the earlier action.
        activity_scope = event_restriction(slots, reg)
        result_scope = event_restriction(slots, reg, outcome=True)
        outcome_id = f"s{source.sentence}:u{outcome.uid}"
        activity_choice = result_choice = None
        if fact.kind == "collection-result":
            activity_scope, activity_choice = _time_choice(
                activity_scope, source, reading, document, reg, event, result_scope)
            result_scope, result_choice = _time_choice(
                result_scope, source, reading, document, reg, outcome_id, activity_scope, outcome=True)
        if document and any(scope.temporal and scope.temporal.relative
                            for scope in (activity_scope, result_scope)):
            # A relative result can point back to this clause's own source.
            # Across clauses require a compatible asserted episode, never
            # the nearest day mentioned for a different roster or activity.
            prior = [(s.event, s.temporal, s.sentence)
                     for s, _ in _prior_collections(fact, document, perspective)]
            journal = document.log.journal
            activity_scope = replace(activity_scope, temporal=bind_relative(
                activity_scope.temporal, prior, reading, reg, journal))
            local = [(event, activity_scope.temporal, source.sentence)] if activity_scope.temporal else prior
            result_scope = replace(result_scope, temporal=bind_relative(
                result_scope.temporal, local, reading, reg, journal))
            if any(scope.temporal and scope.temporal.unresolved for scope in (activity_scope, result_scope)):
                return None
            if activity_scope.temporal and result_scope.temporal and result_scope.temporal.relative == "earlier":
                return None
        if (activity_scope.unresolved or result_scope.unresolved
                or not coherent_order(activity_scope, result_scope, perspective, reg, reading.calendar)):
            return None
        anchor = activity_scope.time or ""
        people = slots.get("people", ())
        antecedent = ""
        reference = None
        if fact.kind == "retained-portion":
            resolution = _retention_reference(fact, reading, document, reg, activity_scope, perspective)
            if resolution is None:
                return None
            antecedent, reference = resolution
        key = occurrence_id(source, reading.text, "retention")
        options = () if fact.completeness else ("complete", "partial")
        selected = fact.completeness or None
        origin = "grammar" if selected else reg.retention_reading
        if key in _choices(document):
            choice = _choices(document)[key]
            if not options or choice not in (*options, "unresolved"):
                raise ValueError("unsupported retention reading for this occurrence")
            selected = None if choice == "unresolved" else choice
            origin = "confirmed"
        link = RetentionScope(
            key, source.sentence, source.source, options, selected, origin,
            time_choice=result_choice, reference=reference, source_event=event, antecedent=antecedent, event=outcome_id,
            ordering=relate(activity_scope.temporal, result_scope.temporal, reg, reading.calendar).value,
            activity=fact.pred, members=members, measure=fact.measure,
            perspective=logic_perspective(outcome.surface, reg),
            site_relation=result_scope.marker or "",
            site=result_scope.site.head if result_scope.site else "",
            anchor=result_scope.time or "", temporal=result_scope.temporal,
            amount_text=slots["items"].surface if "items" in slots else "",
            participant_text=" ".join(u.surface for u in people),
            action_text=slots["action"].surface,
        )
        link = replace(link, reports=_reports(fact, link, reading, document, reg))
        fact = replace(fact, provenance=replace(fact.provenance, retention_scope=link))
        pred = fact.measure
    return group_reading(
        fact, reading.text, _choices(document), participation, members=members,
        cls=getattr(fact, "cls", ""), predicate=pred, activity=verb, event=event,
        allocation=getattr(fact, "allocation", ""), anchor=anchor,
        class_place=_field_location(emission.fields.get("cls", ""), slots, reg),
        site=site, temporal=activity_scope.temporal if collection else None,
        time_choice=activity_choice if collection else None,
    )
