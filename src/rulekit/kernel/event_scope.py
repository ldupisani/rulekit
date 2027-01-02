"""Select the occurrences of an activity that a quantity question actually names."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from itertools import combinations

from . import deixis
from .event_evidence import EventEvidence, quantity_events
from .facts import FactStore
from .learn import _bound, _lemma
from .model import Quantity, Relation
from .reference_identity import ReferenceIdentity, reference_from_unit, resolve_reference
from .temporal_scope import (MAX_TEMPORAL_UNITS, CalendarFrame, TemporalScope,
                             account_time, marker_scope, period_scope, relate, trailing_time)
from .reporting_periods import ReportingPeriod, period_annotation, reporting_period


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
    participant: ReferenceIdentity | None = None
    site: ReferenceIdentity | None = None
    period: ReportingPeriod | None = None
    temporal: TemporalScope | None = None

    def person(self, row: EventEvidence) -> ReferenceIdentity | None:
        if self.relation == "transfer_source":
            return row.transfer_source
        event = row.quantity.provenance.attribution
        if event and event.predicate == row.quantity.verb:
            return event.recipient
        return None

    def test(self, row: EventEvidence, reg, frame=CalendarFrame()) -> bool | None:
        if self.dimension == deixis.PERSON:
            person = self.person(row)
            if not person or not person.resolved:
                return None
            return person == self.participant
        if self.dimension == deixis.PLACE:
            event = row.quantity.provenance.attribution
            if event and event.site:
                if (event.predicate != row.quantity.verb or self.relation != "spatial-location"
                        or not event.site.resolved):
                    return None
                if event.site.head != self.key:
                    return False
                if self.marker and self.marker != event.site_preposition:
                    return None
                return event.site == self.site
            sites = {(r.prep, r.obj) for r in row.relations
                     if r.role == self.relation and r.polarity and not r.indef_obj}
            if len(sites) != 1:
                return None
            prep, obj = next(iter(sites))
            if self.marker and prep != self.marker:
                return None
            if self.site and self.site.described and obj == self.site.head:
                return None
            return obj == self.key
        if len(row.moments) != 1:
            return None
        moment = next(iter(row.moments))
        if self.relation == "temporal-point":
            event = row.quantity.provenance.attribution
            observed = row.quantity.provenance.temporal or (
                period_scope(event.period, reg) if event and event.period else marker_scope(moment, reg))
            requested = self.temporal or (
                TemporalScope(self.key, self.period) if self.period else marker_scope(self.key, reg))
            if any(t and (t.period or t.part or t.weekday or t.stamp or t.named or t.year or t.relative)
                   for t in (observed, requested)):
                result = relate(observed, requested, reg, frame, sentence=row.quantity.provenance.sentence,
                                event=row.event)
                if not result.entails and not result.excludes:
                    from .calendar_choices import calendar_gap
                    calendar_gap(observed, requested, reg, frame, row.quantity.provenance.sentence)
                    return None
                return result.entails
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


def _operands(match):
    taken = set(match.consumed)
    for slot in match.slots.values():
        taken.update(u.uid for u in (slot if isinstance(slot, tuple) else (slot,)))
    return taken


def _relative_period(unit, reg):
    return (unit.sense() == "noun"
            and reg.word_in_category(_lemma(unit), "duration_measure")
            and reg.word_in_category(unit.features.get("qualifier") or "", "relative_period_attribute"))


def _object_index(units, i):
    j = i + 1
    if j + 1 < len(units) and (units[j].sense() == "article"
                               or units[j + 1].features.get("owner_ref_uid") == units[j].uid):
        j += 1
    return j


def _event_query(query, reg):
    verb = query.get("verb")
    return (query.get("consumer") in {"single-entity", "single-entity-elided-measure"}
            and verb and not query.get("evidence_temporal_perspective")
            and not any(reg.word_in_category(verb, c) for c in ("copula", "state", "possession_state")))


def _place_frame(units, i, reg):
    """Keep an infinitive's site distinct from the main predicate's site."""
    obj = units[_object_index(units, i)]
    governor = _bound(units[i], "anchor")
    purpose = (i >= 2 and units[i-1].sense() == "verb"
               and reg.word_in_category(_lemma(units[i-2]), "infinitival_marker"))
    return (_lemma(units[i]), reference_from_unit(obj),
            _lemma(governor) if purpose and governor is units[i-1] else "")


def shared_place(query, question, index, premises, store, reg, log):
    """A single situated count may anchor a chain of comparisons.

    A place mentioned elsewhere in the document cannot license an aggregate.
    Require the same predicate, attachment and referent, and a single base
    observation. Every other count must be relative to that observation.
    """
    measure = query.get("measure")
    if not measure or query.get("consumer") not in {"single-entity", "combined"}:
        return False
    rows = list(store.by_kind(Quantity))
    relations = list(store.by_kind(Relation))
    if not rows or len(rows) != len(relations) + 1:
        return False
    # A sentence may state an independent count alongside a comparison.
    # Only a result actually derived by the comparison inherits the site.
    comparisons = Counter(r.provenance.sentence for r in relations)
    roots = [r for r in rows if r.provenance.sentence not in comparisons]
    derived = Counter(r.provenance.sentence for r in rows
                      if r.provenance.source == "synth/relation")
    if len(roots) != 1 or derived != comparisons:
        return False
    root = roots[0]
    # Use only closed superordinates. The ordinary total consumer still
    # has to prove that the members can be combined without double counting.
    measures = {measure}
    if measure in reg.superordinate_categories:
        measures.update(reg.category_members.get(measure, ()))
    if (not root.entity_ref.resolved or any(r.provenance.assumption for r in rows)
            or any(not r.measure or r.measure.partition("[")[0] not in measures or r.verb != root.verb
                   for r in (*rows, *relations))
            or not any(u.sense() == "verb" and _lemma(u) == root.verb for u in question.units)):
        return False
    prep, site, purpose = _place_frame(question.units, index, reg)
    if not site.resolved or "spatial-location" not in reg.matching_adposition_roles(
            prep, site.head, purpose or root.verb):
        return False
    sites = []
    for sentence in premises:
        if sentence.sentence_index != root.provenance.sentence and sentence.sentence_index not in comparisons:
            continue
        units = sentence.units
        for i, u in enumerate(units[:-1]):
            if u.sense() != "preposition" or not reg.word_in_category(_lemma(u), "spatial_preposition"):
                continue
            obj = units[_object_index(units, i)]
            if obj.sense() != "noun" or not any(reg.word_in_category(_lemma(obj), c)
                                                 for c in ("quantity_location", "spatial_reference_noun")):
                continue
            if sentence.sentence_index != root.provenance.sentence:
                return False
            marker, ref, subverb = _place_frame(units, i, reg)
            if marker != prep or subverb != purpose or not ref.resolved:
                return False
            # The PP must modify this count, its predicate, or its
            # infinitival purpose. Do not propagate across another clause.
            anchor = _bound(u, "anchor")
            if purpose:
                anchor = _bound(units[i-2], "anchor")
            if not anchor or not (_lemma(anchor) == root.measure.partition("[")[0]
                                  and anchor.features.get("value") == root.value
                                  or anchor.sense() == "verb" and _lemma(anchor) == root.verb):
                return False
            sites.append(deixis.Referent(deixis.PLACE, ref.binding_key(), payload=ref,
                                         sentence=sentence.sentence_index))
    winner = deixis.resolve(sites, deixis.Origo(sentence=question.sentence_index),
                            filters=[lambda r, _: r.payload == site], dimension=deixis.PLACE,
                            journal=log.journal, source="ask/shared-place")
    return len(sites) == 1 and winner is not None


def _period_tail(ctx, predicate):
    units = ctx.question.units
    tail = [u for u in units[units.index(predicate)+1:] if u.sense() != "punct"]
    if (len(tail) == 2 and ctx.reg.unit_in_category(tail[0], "group_total_preposition")
            and ctx.reg.unit_in_category(tail[1], "prepositional_group_total_marker")):
        return []
    return tail


def scaled_period_answer(ctx, row):
    """A frequency can name the stated rate, independently of its elapsed span."""
    from .answer import Answer, AnswerAssumption
    from .evaluate import evaluate
    from .temporal import finite_source_agrees

    slots = ctx.match.slots if ctx.match else {}
    aux, predicate = slots.get("aux"), slots.get("verb")
    span = row.content_count
    divisor = ctx.reg.attribute_value(row.marker, "period_divisor")
    multiplier = ctx.reg.attribute_value(row.marker, "period_multiplier")
    if not (divisor or multiplier):
        return Answer("decline", None, f"no period scaling declared for {row.marker!r}")
    use_multiplier = bool(
        multiplier
        and (
            not divisor
            or (
                ctx.reg.word_in_category(row.attribute, "calendar_year_unit")
                and not ctx.reg.word_in_category(row.marker, "multiyear_period_adverb")
            )
        )
    )
    use_divisor = bool(divisor and not use_multiplier)
    active_factor = multiplier if use_multiplier else divisor
    if span <= 0 or active_factor <= 0:
        return Answer("decline", None, "periodic scaled rate requires a positive duration span")
    # An incomplete final interval blocks a total, never the stated rate.
    tail = _period_tail(ctx, predicate) if predicate else []
    if use_divisor and not tail and abs(span % divisor) > 1e-9:
        return Answer("decline", None, "duration span is not an exact multiple of the periodic interval")
    decline = Answer("decline", None, "the frequency, account or time differs from the stated rate")
    if (not predicate or not aux or row.entity_ref != ctx.query_reference()
            or not finite_source_agrees(ctx, row, aux.surface)
            or ctx.query.get("measure_qualifier") or ctx.query.get("second_measure")):
        return decline
    if len(tail) == 2:
        marker, unit = tail
        if marker.sense() != "rate" and not ctx.reg.unit_in_category(marker, "distributive_quantifier"):
            return decline
        count = unit.features.get("value")
        if use_divisor:
            if _lemma(unit) != row.attribute or count != divisor:
                return decline
        elif (not ctx.reg.word_in_category(row.attribute, "calendar_year_unit")
              or ctx.reg.attribute_value(unit.surface.casefold(), "periods_per_year")
              != multiplier):
            return decline
        if count is not None:
            ctx.log.source_operands[ctx.question.sentence_index, unit.uid] = float(count)
    elif tail and (len(tail) != 1 or _lemma(tail[0]) != row.marker):
        return decline
    ctx.log.consumed_batch_keys.add(row.key())
    assumptions = ()
    if use_divisor and len(tail) != 1:
        assumptions = (AnswerAssumption(
            "recurring-interval", f"The frequency {row.marker} means once per {divisor:g} {row.attribute} units.",
            (row.provenance.sentence,),
        ),)
    elif use_multiplier and ctx.reg.word_in_category(row.marker, "ambiguous_periodic_adverb") and len(tail) != 1:
        assumptions = (AnswerAssumption(
            "recurring-interval", f"The frequency {row.marker} means {multiplier:g} times per {row.attribute}.",
            (row.provenance.sentence,),
        ),)
    if tail:
        return Answer("number", row.value, f"stated {row.marker} rate for {row.entity}", assumptions=assumptions)
    periods = evaluate("span / factor" if use_divisor else "span * factor",
                       {"span": span, "factor": active_factor}, ctx.log,
                       source="periodic-scaled-rate")
    total = evaluate("amount * periods", {"amount": row.value, "periods": periods},
                     ctx.log, source="periodic-scaled-rate")
    return Answer("number", total, f"{periods:g} periods at {row.value:g} each", assumptions=assumptions)


def bounded_period_answer(ctx, entity, measure, verb):
    """Select the exact stated rate or its bounded product, never extrapolate."""
    from .answer import Answer
    from .model import Quantity
    from .temporal import finite_source_agrees

    reg = ctx.reg
    rows = [q for q in ctx.store.by_kind(Quantity)
            if q.entity == entity and q.verb == verb
            and (q.measure == measure or measure == "currency" and reg.word_in_category(q.measure, "currency_unit"))]
    if not any(q.period_unit for q in rows):
        return None
    slots = ctx.match.slots if ctx.match else {}
    aux, predicate = slots.get("aux"), slots.get("verb")
    decline = Answer("decline", None, "an event total does not establish the requested rate basis")
    if (len(rows) != 1 or not predicate or not aux or rows[0].entity_ref != ctx.query_reference()
            or not finite_source_agrees(ctx, rows[0], aux.surface)
            or ctx.query.get("measure_qualifier") or ctx.query.get("second_measure")):
        return decline
    row = rows[0]
    tail = _period_tail(ctx, predicate)
    if not tail:
        return Answer("number", row.value, f"{row.period_amount} per {row.period_unit} over {row.period_count} periods")
    if len(tail) == 2:
        marker, unit = tail
        if (marker.sense() != "rate" and not reg.unit_in_category(marker, "distributive_quantifier")
                or unit.features.get("lemma") != row.period_unit or "value" in unit.features):
            return decline
    elif len(tail) == 1:
        if not any(reg.unit_in_category(tail[0], frequency) and reg.word_in_category(row.period_unit, unit)
                   for frequency, unit in (("hourly_period_adverb", "clock_hour_unit"),
                                           ("daily_period_adverb", "calendar_day_unit"),
                                           ("weekly_period_adverb", "calendar_week_unit"),
                                           ("monthly_period_adverb", "calendar_month_unit"),
                                           ("yearly_period_adverb", "calendar_year_unit"))):
            return decline
    else:
        return decline
    from .evaluate import evaluate

    # Cross-check the retained rate against the product so the ordinary
    # arithmetic audit can account for the full quantity on a rate ask.
    if row.period_amount is None or not row.period_count or row.period_count <= 0:
        return decline
    recovered = evaluate(f"{row.value} / {row.period_count}", {}, ctx.log, source="period-rate")
    if abs(recovered - row.period_amount) > 1e-9:
        return decline
    return Answer("number", row.period_amount, f"stated amount per {row.period_unit}")


def unclaimed_rate_basis(query, question, match, reg):
    """A bare event count cannot answer a question per period or per input.

    Only inspect a complement following the predicate. The conditional, a
    quantified participant and a rate already bound in the ask have their
    own scope. Consumers that select rate evidence handle it before this fold.
    """
    if not match or not _event_query(query, reg) or "verb" not in match.slots:
        return False
    units = question.units
    taken = _operands(match)
    verb = match.slots["verb"]
    for i, unit in enumerate(units[:-1]):
        if unit.uid in taken or i == 0 or units[i - 1] is not verb:
            continue
        if (reg.unit_in_category(unit, "goal_recurrence_descriptor")
                or reg.unit_in_category(unit, "periodic_frequency_adverb")):
            return True
        obj = units[_object_index(units, i)]
        if (reg.unit_in_category(unit, "distributive_quantifier")
                and reg.unit_in_category(obj, "duration_measure")):
            return True
        if obj.uid in taken:
            continue
        source = reg.unit_in_category(unit, "from_source_preposition")
        if (source or reg.unit_in_category(unit, "purpose_preposition")) and reg.unit_in_category(
            obj, "distributive_quantifier"
        ):
            return True
        if (source or unit.sense() == "rate") and "value" not in obj.features and (
            reg.unit_in_category(obj, "measure_unit") or reg.unit_in_category(obj, "duration_measure")
        ):
            return True
    return False


def unsupported_adjunct(query, question, match, premises, store, reg, log):
    """Prefix asks cannot silently discard a place or reporting period.

    Predicate-bound event queries select their occurrences below. Other
    consumers must claim these constraints in their own grammar.
    """
    from .comparison_scope import requested_scope
    comparison = requested_scope(query, question, store, reg)
    if comparison is False:
        return True
    taken = _operands(match)
    units = question.units
    # A buyer-wide total may never absorb an unread purchase target.
    # Even an independently parsed PP must be bound by this question.
    if (query.get("consumer") in {"single-entity", "single-entity-elided-measure"}
            and reg.word_in_category(query.get("verb", ""), "spend_verb")
            and any(u.uid not in taken and u.sense() == "preposition"
                    and reg.unit_in_category(u, "spend_target_prep") for u in units)):
        return True
    existential = query.get("consumer") == "unique-entity" and any(
        u.uid in taken and u.sense() == "existential" for u in units
    )
    # A changeless holding has identical opening and closing amounts.
    # Once a change is narrated, only a scoped reader can undo it.
    changing_holding = (
        query.get("consumer") == "single-entity" and not query.get("start_state")
        and reg.word_in_category(query.get("verb", ""), "possession_state")
        and any(q.entity == query.get("entity") and q.measure == query.get("measure")
                and not reg.word_in_category(q.verb, "state") for q in store.by_kind(Quantity))
    )
    if existential or query.get("consumer") in {"single-entity", "single-entity-elided-measure"}:
        # An unclaimed relative clause, topic or beneficiary can select a
        # subset even when the named actor and the head noun agree.
        for i, u in enumerate(units[:-1]):
            if u.uid in taken:
                continue
            if changing_holding and (
                reg.unit_in_category(u, "opening_state_adverb")
                or (u.sense() == "preposition" and reg.unit_in_category(
                    units[_object_index(units, i)], "period_start_boundary_noun"
                ))
            ):
                return True
            if existential:
                # A subject-relative immediately after the existential has
                # a missing subject. A conditional has a subject of its own.
                if not i or units[i-1].sense() != "existential":
                    continue
                if u.sense() == "complementizer" and units[i+1].sense() != "verb":
                    continue
            if u.sense() == "complementizer" and any(
                v.sense() == "verb" and v.uid not in taken for v in units[i+1:]
            ):
                return True
            if u.sense() == "preposition":
                obj = units[_object_index(units, i)]
                if obj.uid not in taken and (
                    reg.unit_in_category(u, "quantity_topic_preposition")
                    or reg.unit_in_category(u, "purpose_preposition") and obj.sense() == "name"
                ):
                    return True
    if _event_query(query, reg):
        return False
    reference_surface = (reg.quantity_reference_surfaces.get(query.get("quantity", "").strip())
                         if query.get("consumer") == "physics" else None)
    if unbound_calendar(units, taken, reg, modified_only=True):
        return True
    for i, u in enumerate(units):
        if u.uid in taken:
            continue
        if _relative_period(u, reg):
            return True
        if u.sense() != "preposition" or not reg.word_in_category(_lemma(u), "spatial_preposition"):
            continue
        j = _object_index(units, i)
        if j >= len(units) or units[j].uid in taken:
            continue
        obj = units[j]
        if reference_surface and reg.unit_in_category(u, "quantity_surface_preposition"):
            # A physical constant may license a single explicit surface.
            # A different body, qualifier or continuation needs its own evidence.
            from .patterns import is_bare_referent
            if (_lemma(obj) != reference_surface or not is_bare_referent(obj)
                    or any(t.sense() != "punct" for t in units[j + 1:])):
                return True
            continue
        if "value" not in obj.features and (
            obj.sense() == "name" and reg.unit_in_category(u, "spatial_location_preposition")
            or obj.sense() in {"noun", "name"} and any(
                reg.word_in_category(_lemma(obj), cat) for cat in ("quantity_location", "spatial_reference_noun")
            )
        ):
            if not comparison and not shared_place(query, question, i, premises, store, reg, log):
                return True
    return False


def unbound_calendar(units, taken, reg, *, modified_only=False):
    """An unparsed calendar adjunct is still a material restriction."""
    for i, unit in enumerate(units):
        if unit.uid in taken:
            continue
        if unit.features.get("value_kind") == "date":
            return True
        head = _lemma(unit)
        modifier = unit.features.get("qualifier") or (units[i-1].features.get("fold") if i else None)
        modified = modifier and (
            reg.word_in_category(modifier, "relative_period_attribute")
            or reg.word_in_category(modifier, "current_time_determiner")
        )
        if modified and reg.word_in_category(head, "reporting_period_unit"):
            return True
        if (modified or not modified_only) and (
                any(reg.word_in_category(head, cat) for cat in ("named_weekday", "named_month", "part_of_day", "named_season"))
                or reg.attribute_value(head, "weekday_start") is not None):
            return True
    return False


def _restrictions(question, match, reg, verb):
    """Read adjuncts outside the ask's operands using the same PP frames as learning."""
    taken = _operands(match)
    units = question.units
    used = set()
    restrictions = []
    for role in ("recipient", "transfer_source"):
        if (participant := match.slots.get(role)) is not None:
            ref = reference_from_unit(participant)
            restrictions.append(Restriction(deixis.PERSON, role, ref.head, participant=ref))
    for i, u in enumerate(units):
        if u.uid in taken or u.uid in used:
            continue
        word = _lemma(u)
        # A prefix match must never turn a source-restricted receipt into
        # the recipient's total. Only a bound source can claim this marker.
        if (reg.word_in_category(verb, "allocation_receipt_verb")
                and reg.unit_in_category(u, "from_source_preposition")):
            return None
        if (1 < len(units) - i <= MAX_TEMPORAL_UNITS + 1 and not any(x.uid in taken for x in units[i:])
                and (time := trailing_time(units[i:], reg))):
            if time.unresolved:
                return None
            account_time(question, units[i:], time)
            restrictions.append(Restriction(deixis.TIME, "temporal-point", time.label, temporal=time))
            used.update(x.uid for x in units[i:])
        elif _relative_period(u, reg):
            ref = reference_from_unit(u)
            period = reporting_period(ref, reg)
            if period is None:
                return None
            restrictions.append(Restriction(deixis.TIME, "temporal-point", period_annotation(ref),
                                            period=period))
        elif reg.word_in_category(word, "event_time_anaphor"):
            restrictions.append(Restriction(deixis.TIME, "temporal-point", ""))
        elif reg.word_in_category(word, "event_place_anaphor"):
            restrictions.append(Restriction(deixis.PLACE, "spatial-location", ""))
        elif u.sense() == "time" and word in reg.temporal_offsets:
            restrictions.append(Restriction(deixis.TIME, "temporal-point", word))
        elif u.sense() == "preposition" and i + 1 < len(units):
            if reg.word_in_category(verb, "transfer_out") and reg.word_in_category(
                word, "locative_goal_preposition"
            ):
                # An unread destination cannot license an unrestricted transfer total.
                return None
            # An adjunct of an embedded predicate describes that predicate.
            # A place inside a purpose clause need not be the action site.
            governor = _bound(u, "anchor")
            if governor and governor.sense() == "verb" and governor.uid not in taken:
                continue
            j = _object_index(units, i)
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
                    spatial or obj.sense() == "name" and reg.unit_in_category(u, "spatial_location_preposition")
                    or reg.word_in_category(key, "quantity_location")
                    or reg.word_in_category(key, "spatial_reference_noun")
                ):
                    if len(spatial) != 1:
                        return None
                    restrictions.append(Restriction(deixis.PLACE, spatial[0], key, word,
                                                    site=reference_from_unit(obj)))
                elif reg.word_in_category(verb, "transfer_out") and (
                    obj.sense() == "name" or reg.word_in_category(key, "allocation_recipient")
                ):
                    return None
                else:
                    continue
            else:
                continue
            used.update(v.uid for v in units[i:j+1])
        else:
            continue
        used.add(u.uid)
    if not restrictions and unbound_calendar(units, taken, reg):
        return None
    if restrictions and any(u.uid not in taken | used and u.sense() not in {"punct", "article"}
                            for u in units):
        return None
    return restrictions


def _bind(restriction, rows, question, log):
    dim = restriction.dimension
    if dim == deixis.PLACE:
        sites = {}
        for row in rows:
            for ref in sorted(row.place_references(restriction.relation), key=lambda r: r.head):
                sites.setdefault(ref, deixis.Referent(
                    dim, ref.binding_key(), payload=ref, sentence=row.quantity.provenance.sentence))
        identity = resolve_reference(restriction.site, sites) if restriction.site else None
        winner = deixis.resolve(
            list(sites.values()), deixis.Origo(sentence=question.sentence_index),
            filters=[lambda c, _: c.payload == identity] if restriction.site else [],
            dimension=dim, journal=log.journal, source=f"ask/reference-{dim}",
        )
        return replace(restriction, site=winner.payload, key=winner.payload.head) if winner else None
    if restriction.participant is not None:
        # Keep the actual participants and their source sentences in the
        # deictic field, including the alternatives excluded by the reference.
        people = {}
        for row in rows:
            if ref := restriction.person(row):
                people.setdefault(ref, deixis.Referent(
                    dim, ref.binding_key(), payload=ref, sentence=row.quantity.provenance.sentence,
                ))
        identity = resolve_reference(restriction.participant, people)

        def requested_participant(candidate, _origo):
            return candidate.payload == identity

        winner = deixis.resolve(
            list(people.values()), deixis.Origo(sentence=question.sentence_index),
            filters=[requested_participant], dimension=dim, journal=log.journal,
            source=f"ask/reference-{dim}",
        )
        return replace(restriction, participant=winner.payload) if winner else None
    if restriction.key:
        candidates = [deixis.Referent(dim, restriction.key, sentence=question.sentence_index)]
    else:
        # Repetition of one landmark is not a rival interpretation.
        options = {}
        for row in rows:
            for key in sorted(row.moments):
                options.setdefault(key, deixis.Referent(
                    dim, key, sentence=row.quantity.provenance.sentence,
                    payload=row.quantity.provenance.temporal))
        candidates = list(options.values())
    winner = deixis.resolve(candidates, deixis.Origo(sentence=question.sentence_index),
                            deixis.constant, dimension=dim, journal=log.journal,
                            source=f"ask/reference-{dim}")
    if not winner:
        return None
    return replace(restriction, key=winner.key, temporal=restriction.temporal or winner.payload)


def _overlapping_counts(rows, reg, frame):
    """A broad report may already include a narrower one for the same activity."""
    if len(rows) < 2 or not any(r.quantity.provenance.temporal for r in rows):
        return False
    intervals = []
    for row in rows:
        if len(row.moments) != 1:
            continue
        time = row.quantity.provenance.temporal or marker_scope(next(iter(row.moments)), reg)
        if time:
            intervals.append(time)
    # Independent events at the same stated moment retain their existing
    # occurrence semantics. Changing the reporting window needs disjointness.
    return any(a.label != b.label and not relate(a, b, reg, frame).excludes
               for a, b in combinations(intervals, 2))


def select_events(query, question, match, premises, store, reg, log):
    """None means ordinary dispatch. A failed selection must never fall back to a total."""
    if not _event_query(query, reg):
        return None
    verb = query.get("verb")
    restrictions = _restrictions(question, match, reg, verb)
    if restrictions is None:
        return EventScope((), "the event restriction has no unique supported relation")
    actor, item = query.get("entity"), query.get("measure")
    # Bare receipt verbs can retain their own lemma. An unassigned receipt
    # still competes with a named source on the same recipient and item.
    by_source = any(r.relation == "transfer_source" for r in restrictions)
    rows = [r for r in quantity_events(premises, store)
            if r.quantity.entity == actor and (not item or r.quantity.measure.split("[", 1)[0] == item)
            and (r.quantity.verb == verb or by_source and reg.word_in_category(
                r.quantity.verb, "allocation_receipt_verb"))]
    if not restrictions:
        if _overlapping_counts(rows, reg, question.calendar):
            return EventScope((), "the reported time windows may overlap")
        if any(r.times for r in rows) and any(not r.moments for r in rows):
            return EventScope((), "the activity mixes dated and undated occurrences")
        return None
    if len({r.dimension for r in restrictions}) != len(restrictions):
        return EventScope((), "multiple references compete within one dimension")
    bound = [_bind(r, rows, question, log) for r in restrictions]
    if None in bound:
        reason = "an event restriction has no unique antecedent"
        return EventScope(tuple(Decision(row, "unresolved", reason) for row in rows), reason)
    if not rows or any(r.quantity.is_state or r.quantity.provenance.assumption for r in rows):
        return EventScope((), "the requested activity has no grounded event counts")
    decisions = []
    for row in rows:
        results = [(r, r.test(row, reg, question.calendar)) for r in bound]
        excluded = [r for r, ok in results if ok is False]
        unknown = [r for r, ok in results if ok is None]
        outcome = "excluded" if excluded else "unresolved" if unknown else "included"
        reason = ", ".join(f"{r.relation} {r.key}" for r in (excluded or unknown or bound))
        decisions.append(Decision(row, outcome, reason))
    failure = ""
    if any(d.outcome == "unresolved" for d in decisions):
        failure = "an event has no unique evidence for the requested scope"
    elif not any(d.outcome == "included" for d in decisions):
        failure = "no stated event satisfies all the requested restrictions"
    elif _overlapping_counts([d.row for d in decisions if d.outcome == "included"], reg, question.calendar):
        failure = "the selected time windows may overlap"
    return EventScope(tuple(decisions), failure)
