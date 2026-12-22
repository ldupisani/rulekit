"""License member projections at the matched subject and predicate, before saturation."""
from dataclasses import replace

from .class_scope import group_reading, occurrence_id
from .model import Existential, Generic, GroupClaim, GroupTotal, Quantified
from .models.logic import UnresolvedClassClaim
from .models.core import RetentionScope, VerbalPredicate
from .patterns import (
    SKIPPABLE_SENSES, _canonical_phrase, _field_location, _lemma_of, _split_time_anchor,
    _unit_in_category, location_restriction, span_swallowed_indefinite,
)
from .temporal import logic_perspective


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
        anchor = _lemma_of(slots["source_day"]) if "source_day" in slots else ""
        people = slots.get("people", ())
        antecedent = ""
        if fact.kind == "retained-portion":
            from . import deixis
            if not document:
                return None
            eligible = [s for s in document.retention_readings.values()
                        if s.sentence < source.sentence and not s.antecedent
                        and not document.readings[s.sentence].assumption
                        and s.measure == fact.measure and set(s.members) == set(members)
                        and s.activity == fact.pred and s.perspective == perspective
                        and any(g.event == s.source_event and g.activity == verb
                                for g in document.group_readings.values())]
            bound = deixis.resolve(
                [deixis.Referent(deixis.DISCOURSE, s.event, sentence=s.sentence, payload=s)
                 for s in eligible], deixis.Origo(sentence=source.sentence), deixis.constant,
                dimension=deixis.DISCOURSE, source="read/retained-portion", journal=document.log.journal,
            )
            if not bound:
                return None
            antecedent = bound.payload.event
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
            source_event=event, antecedent=antecedent, event=f"s{source.sentence}:u{outcome.uid}",
            activity=fact.pred, members=members, measure=fact.measure,
            perspective=logic_perspective(outcome.surface, reg),
            site_relation=_lemma_of(slots["outcome_prep"]) if "outcome_prep" in slots else "",
            site=_lemma_of(slots["destination"]) if "destination" in slots else "",
            anchor=_lemma_of(slots["outcome_day"]) if "outcome_day" in slots else "",
            amount_text=slots["items"].surface if "items" in slots else "",
            participant_text=" ".join(u.surface for u in people),
            action_text=slots["action"].surface,
        )
        fact = replace(fact, provenance=replace(fact.provenance, retention_scope=link))
        pred = fact.measure
    return group_reading(
        fact, reading.text, _choices(document), participation, members=members,
        cls=getattr(fact, "cls", ""), predicate=pred, activity=verb, event=event,
        allocation=getattr(fact, "allocation", ""), anchor=anchor,
        class_place=_field_location(emission.fields.get("cls", ""), slots, reg),
        site=site,
    )
