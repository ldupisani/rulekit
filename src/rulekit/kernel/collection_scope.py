"""Restrictions of the particular predicate a group, relative or ask describes."""
from .models.core import ComparisonScope
from .patterns import _lemma_of
from .reference_identity import reference_from_unit
from .temporal_scope import CalendarFrame, Relation, marker_scope, period_scope, relate, temporal_phrase


def event_restriction(slots, reg, *, outcome=False, prep="prep", place="place"):
    """Preserve the original annotation and the normalized temporal evidence."""
    side = "outcome" if outcome else "source"
    if outcome:
        prep, place = "outcome_prep", "destination"
    site = reference_from_unit(slots[place]) if place in slots else None
    marker = _lemma_of(slots[prep]) if prep in slots else None
    period = slots.get(side + "_period")
    day = slots.get(side + "_day") or slots.get(side + "_part")
    temporal = (period_scope(reference_from_unit(period), reg) if period
                else temporal_phrase(day, reg) if isinstance(day, tuple)
                else marker_scope(_lemma_of(day), reg) if day else None)
    return ComparisonScope(time=temporal.label if temporal else None, temporal=temporal,
                           site=site, marker=marker, role="spatial-location" if site else None,
                           unresolved=bool((site and (not site.resolved or site.described))
                                           or (period and not temporal)))


def event_match(request, event, reg, frame=CalendarFrame()):
    """Every constraint needs evidence. One contradiction suffices to exclude."""
    if request.unresolved:
        return None
    place = True
    if request.site:
        place = None
        if (request.role == "spatial-location" and request.site.resolved and not request.site.described
                and event.site and request.marker == event.site_relation):
            if request.site.head != event.site:
                return False
            place = True
    if request.time:
        observed = event.temporal or marker_scope(event.anchor, reg)
        wanted = request.temporal or marker_scope(request.time, reg)
        if (event.time_choice and event.time_choice.selected == "other-day"
                and wanted.day_offset(reg, frame) in {
                    reg.temporal_offsets[d] for d in event.time_choice.options if d in reg.temporal_offsets}):
            return False
        if wanted.unresolved:
            # Repetition can recall a bound relative description. It cannot
            # independently create the reference it needs.
            if (not observed or not observed.antecedent or wanted.relative != observed.relative
                    or wanted.part != observed.part or wanted.shift != observed.shift
                    or wanted.relative_unit != observed.relative_unit):
                return None
            wanted = observed
        relation = relate(observed, wanted, reg, frame, sentence=event.sentence, event=event.event)
        if not relation.entails and not relation.excludes and place is True:
            from .calendar_choices import calendar_gap
            calendar_gap(observed, wanted, reg, frame, event.sentence)
        if not relation.entails:
            return False if relation.excludes else None
    return place


def coherent_order(activity, outcome, perspective, reg, frame=CalendarFrame()):
    """The result cannot precede the activity it is claimed to conserve."""
    for scope in (activity.temporal, outcome.temporal):
        if scope and perspective == "past" and (scope.day_offset(reg, frame) or 0) > 0:
            return False
    return relate(activity.temporal, outcome.temporal, reg, frame) != Relation.AFTER
