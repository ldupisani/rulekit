"""Retrieve an explicitly bound participant, circumstance or extent."""
from __future__ import annotations

from . import consumer
from ..evidence_selection import choose_reference
from .stated import decline, select, stated, unscoped
from ..dimensions import conversion_factor
from ..event_evidence import event_id
from ..model import (BatchEvidence, Before, JourneyLeg, JourneySchedule, Predication,
                     Quantity, TextValue, VerbalRelation)
from ..source_coverage import quantity_source_units, uncovered_units
from ..temporal import finite_source_agrees, perspectives_match, supported_by_auxiliary
from ..totals import _sign


def _complete_source(ctx, reading):
    if not uncovered_units(reading):
        return True
    # A controlled subordinate event shares the matrix subject. Only cover
    # the exact folded clause linked by the ordering evidence.
    if ctx.query["role"] != "encounter":
        return False
    for row in ctx.store.by_kind(Quantity):
        footprint = quantity_source_units(reading, row, ctx.reg)
        if len(footprint) != 3 or row.entity_ref != ctx.query_reference():
            continue
        head = event_id(reading.sentence_index, footprint[1])
        if any(link.earlier == head and link.provenance.source == event.provenance.source
               and link.provenance.sentence == event.provenance.sentence
               for link in ctx.store.by_kind(Before)
               for event in ctx.store.by_kind(Predication)
               if event.subject_ref == row.entity_ref and event.verb == ctx.query["verb"]):
            return True
    return False


@consumer("stated-indexed-completion", time_scoped=True,
    batch_kinds=("completion-amount",),
    fact_kinds=(),
)
def indexed_completion(ctx):
    q = ctx.query
    if unscoped(ctx) or any(uncovered_units(p) or p.unknown_words() for p in ctx.premises):
        return decline("an indexed observation needs an explicit period and actor")
    rows = [r for r in ctx.store.by_kind(BatchEvidence) if r.kind == "completion-amount"]
    ref = ctx.query_reference()
    if not ref or not ref.resolved or not rows or any(
        r.entity_ref != ref or r.verb != q["verb"] or r.measure != q["measure"]
        or r.attribute != q["period"] or not r.marker or r.acquisition
        or not supported_by_auxiliary(r, q["evidence_temporal_perspective"], ctx.reg)
        for r in rows
    ):
        return decline("the observations need one activity, participant and period scale")
    row = select(ctx, (r for r in rows if r.marker == q["marker"]), "indexed-completion")
    if not row:
        return decline("no unique observation on the requested period")
    ctx.log.consumed_batch_keys.update(r.key() for r in rows)
    return stated(ctx, row, row.value, "indexed-completion", unit=row.measure)


@consumer("stated-context", time_scoped=True,
    batch_kinds=("supplier-arrival",),
    fact_kinds=("Before", "JourneySchedule", "Predication", "Quantity", "TextValue", "VerbalRelation"),
)
def context(ctx):
    q = ctx.query
    if (unscoped(ctx) or any(not _complete_source(ctx, p) for p in ctx.premises)
            or any(r.unknown_words() for r in (*ctx.premises, ctx.question))):
        return decline("the reference needs a complete reading")
    ref = ctx.query_reference()
    if not ref or not ref.resolved:
        return decline("the question needs a resolved participant")
    if q["role"] == "encounter":
        matches = [(r.dobj, (r,)) for r in ctx.store.by_kind(Predication)
                   if r.polarity and r.subject_ref == ref and r.verb == q["verb"]
                   and (a := r.provenance.attribution) and a.event_kind == "encounter"
                   and supported_by_auxiliary(r, q.get("evidence_temporal_perspective"), ctx.reg)]
    elif q["role"] == "ongoing-purchase":
        matches = [(r.dobj, (r,)) for r in ctx.store.by_kind(Predication)
                   if r.polarity and r.dobj_unquantified and r.subject_ref == ref
                   and r.verb == q["verb"] and not r.provenance.modal
                   and (a := r.provenance.attribution) and a.actor == ref
                   and perspectives_match(q["evidence_temporal_perspective"],
                                          r.provenance.temporal_perspective, ctx.reg)]
    elif q["role"] == "location":
        matches = [(r.obj, (r,)) for r in ctx.store.by_kind(VerbalRelation)
                   if r.polarity and not r.indef_obj and (r.entity, r.verb) == (q["entity"], q["verb"])
                   and ctx.reg.word_in_category(r.prep, "class_restriction_preposition")
                   and ctx.reg.word_in_category(r.obj, "class_restriction_place")]
    elif q["role"] == "attribute":
        matches = [(r.text, (r,)) for r in ctx.store.by_kind(TextValue) if r.entity_ref == ref]
    elif q["role"] == "schedule":
        matches = [(f"{r.value:g}/{r.period}", (r,)) for r in ctx.store.by_kind(JourneySchedule)
                   if (a := r.provenance.attribution) and a.actor == ref and a.predicate == q["verb"]
                   and r.destination == q["destination"] and r.period]
    elif q["role"] == "arrival":
        rows = [r for r in ctx.store.by_kind(BatchEvidence)
                if r.kind == "supplier-arrival" and (a := r.provenance.attribution)
                and a.predicate == q["verb"] and (r.entity, r.measure, r.marker)
                == (q["entity"], q["measure"], q["marker"])]
        if any(not r.container for r in rows):
            return decline("an arrival lacks an explicit time")
        matches = [(r.container, (r,)) for r in rows]
    else:
        return decline("unsupported circumstance")
    return choose_reference(ctx, matches)


@consumer("stated-member-payment", time_scoped=True, applicable_query=lambda s, q, reg:
          not q.get("role") or any(r.kind == "account-product" for r in s.by_kind(BatchEvidence)),
    batch_kinds=("account-product",),
    fact_kinds=(),
    applicable_kinds=("account-product",),
)
def member_payment(ctx):
    from ..evaluate import evaluate
    from . import project_from

    selected = project_from("stated-member-payment", ctx, role="payment")
    if selected.failure:
        return selected.decline()
    row = selected.value
    role = ctx.query.get("role")
    if role == "actor":
        from .event_attribution import _source_phrase
        span = row.provenance.attribution.recipient_span
        if not span:
            return decline("the recipient must be named")
        ctx.log.consumed_batch_keys.add(row.key())
        value = _source_phrase(ctx.premises[row.provenance.sentence], span)
        return stated(ctx, row, value, "payment-recipient")
    if role in {"received", "given"}:
        amount = evaluate("count * payment", dict(count=row.value, payment=row.per_member),
                          ctx.log, source="distributed-receipt")
        return selected.project(ctx, "distributed-receipt", amount,
                                "Each giver made the stated payment", unit=row.measure)
    ctx.log.consumed_batch_keys.add(row.key())
    if role == "givers":
        return stated(ctx, row, row.value, "giver-count", unit=row.provenance.attribution.actor.head)
    return stated(ctx, row, row.per_member, "member-payment", unit=row.measure)


def _extent(ctx, row, category, role, *, supporting=()):
    if not row or unscoped(ctx):
        return decline("one stated extent must match the requested reference")
    source = row.unit if isinstance(row, JourneyLeg) else row.measure
    unit = ctx.query.get("unit") or ctx.query.get("measure") or source
    factor = conversion_factor(ctx.reg, source, unit, category=category)
    if factor is None:
        return decline("there is no stated conversion to this unit")
    return stated(ctx, row, row.value, role, unit=unit, factor=factor, supporting=supporting)


@consumer("stated-duration", time_scoped=True,
    batch_kinds=("duration-amount", "duration-relative"),
    fact_kinds=("JourneyLeg", "Quantity"),
)
def duration(ctx):
    q = ctx.query
    actor = ctx.query_reference()
    standard = ctx.query_reference("standard")
    kind = "duration-relative" if standard else "duration-amount"
    rows = [r for r in ctx.store.by_kind(BatchEvidence) if r.kind == kind]
    candidates = [r for r in rows if r.entity_ref == actor and r.verb == q["verb"]
                  and r.attribute == q.get("attribute", "") and r.container_ref == standard
                  and (not standard or r.sign == _sign(q["direction"], ctx.reg, strict=True))]
    if not standard and not q.get("attribute"):
        candidates.extend(r for r in ctx.store.by_kind(Quantity)
                          if r.entity_ref == actor and r.verb == q["verb"]
                          and not r.measure_qualifier
                          and ctx.reg.word_in_category(r.measure, "duration_measure"))
    row = select(ctx, candidates, "duration")
    if row:
        ctx.log.consumed_batch_keys.update(r.key() for r in rows)
    return _extent(ctx, row, "duration_measure", "duration")


def independent_event_view(ctx):
    """An unrelated observation cannot supply or modify a separate event count."""
    from dataclasses import replace

    rows = ctx.store.by_kind(BatchEvidence)
    if not rows or unscoped(ctx):
        return ctx
    actor, measure = ctx.query_reference(), ctx.query["measure"]
    # Only closed observation types with disjoint participants and measures.
    # Transfers, distributions, linked changes and unknown batches stay visible.
    if not actor or not actor.resolved or any(
            b.kind not in {"stated-temperature", "right-triangle-legs", "regular-polygon-side",
                           "periodic-scaled-rate", "multiplicative-holding-scale",
                           "monetary-obligation", "existential-flat-surcharge", "existential-flat-discount", "definite-item-cost", "overpayment"}
            or b.entity == actor.head or b.measure == measure or b.provenance.modal
            or (b.provenance.attribution and b.provenance.attribution.actor == actor)
            for b in rows):
        return ctx
    events = [q for q in ctx.store.by_kind(Quantity) if q.entity_ref == actor and q.measure == measure]
    if len(events) != 1:
        return ctx
    event = events[0]
    if (event.is_state or event.verb != ctx.query.get("verb") or event.measure_qualifier
            or event.provenance.modal or event.provenance.distributive or event.period_unit
            or any(event.provenance.sentence == row.provenance.sentence for row in rows)):
        return ctx
    from ..model import Price
    from ..source_coverage import price_source_units

    # An independent price quote remains auditable even when the question
    # counts another item. A package or a monetary query needs its own route.
    if not ctx.reg.word_in_category(measure, "currency_measure"):
        for price in ctx.store.by_kind(Price):
            if (price.item != measure and not price.basis and not price.per
                    and price.provenance.sentence != event.provenance.sentence
                    and any(price_source_units(r, price, ctx.reg) for r in ctx.premises)):
                ctx.log.excluded_price_keys.add((price.provenance.sentence, price.key()))
    ctx.log.excluded_measurement_keys.update(row.key() for row in rows)
    return replace(ctx, store=replace(ctx.store, facts=[f for f in ctx.store.facts
                                                       if not isinstance(f, BatchEvidence)]))


def measured_event(ctx):
    """Bind an observed quantity to its participant and time before converting.

    Physical readings are observations, not additions to a running inventory.
    Leave rates, compound questions and non-measurement actions to their owners.
    """
    slots = ctx.match.slots if ctx.match else {}
    aux = slots.get("aux")
    q = ctx.query
    if not aux or q.get("second_measure") or q.get("measure_qualifier"):
        return None
    if (slots.get("who") and ctx.reg.word_in_category(q.get("verb", ""), "distance_travel_predicate")
            and not unscoped(ctx)):
        from .stated import unique_motion_interval, owns_measurement

        # A complete event states both extents. A bare per-unit rate cannot
        # establish either one, nor can operands from two distinct events.
        row = unique_motion_interval(ctx, q["entity"])
        if (row and len(ctx.store.facts) == 1 and row.verb == q["verb"]
                and q["measure"] in (row.measure, row.per) and finite_source_agrees(ctx, row, aux.surface)
                and owns_measurement(ctx, row, requested=slots["who"])):
            from ..evaluate import evaluate

            # Validate the two original operands against their shared
            # rate, preserving both in the arithmetic trace.
            rate = evaluate("distance / duration", {"distance": row.numerator, "duration": row.denominator},
                            ctx.log, source="measured-event")
            if rate == row.value:
                amount = row.numerator if q["measure"] == row.measure else row.denominator
                return stated(ctx, row, amount, "measured-event", unit=q["measure"])
    family = next((unit for predicate, unit in (
        ("measurement_mass_verb", "mass_unit"),
        ("power_consumption_verb", "power_unit"),
        ("data_storage_state_verb", "data_storage_unit"),
        ("operating_frequency_verb", "frequency_measure"),
        ("endurance_state_verb", "duration_measure"),
        ("motion", "duration_measure"),
    ) if ctx.reg.word_in_category(q.get("verb", ""), predicate)
        and ctx.reg.word_in_category(q["measure"], unit)), None)
    if not family:
        return None
    # A general container or transitive question can also reach this lookup.
    # Require a compatible holder even when the typed question did not win.
    if family == "data_storage_unit" and not ctx.reg.word_in_category(q["entity"], "data_storage_holder"):
        return decline("digital capacity requires a storage medium, device or facility")
    ref = ctx.query_reference()
    observations = [r for r in ctx.store.by_kind(Quantity)
                    if r.entity_ref == ref and r.verb == q["verb"]
                    and ctx.reg.word_in_category(r.measure, family, sub_sense=r.measure_sub_sense)]
    if not observations:
        return None
    # A material-qualified observation cannot answer an unqualified ask.
    # Letting this fall through to an event sum would discard the qualifier.
    candidates = [r for r in observations if not r.measure_qualifier
                  and finite_source_agrees(ctx, r, aux.surface)]
    # One device may repeat its operating setting. The fold gives each
    # mention an occurrence, but their values are not additive. Preserve
    # all witnesses and never collapse separate durations or time labels.
    supporting = ()
    if family == "frequency_measure" and len(candidates) > 1:
        if (len(candidates) != len(observations)
                or len({(r.measure, r.measure_sub_sense, r.value, r.time) for r in candidates}) != 1
                or any(r.time or r.period_unit or r.activity_modifier for r in candidates)):
            return decline("competing operating measurements require one supported reading")
        supporting = candidates[1:]
        candidates = candidates[:1]
    row = select(ctx, candidates, "measured-event")
    if row:
        from .stated import has_uncounted_entity_mutation

        metric_cats = {
            "mass_unit": ("mass_metric_noun",),
            "power_unit": ("power_metric_noun",),
            "data_storage_unit": ("storage_metric_noun",),
            "duration_measure": ("duration_metric_noun",),
        }.get(family, ())
        if has_uncounted_entity_mutation(
            ctx,
            row.entity,
            row.entity_ref,
            row.provenance.sentence,
            source_assumption=row.provenance.assumption,
            metric_categories=metric_cats,
        ):
            return decline("measured event property was altered by an uncounted change")
    return _extent(ctx, row, family, "measured-event", supporting=supporting)


@consumer("stated-axis", time_scoped=True,
    batch_kinds=(),
    fact_kinds=("JourneyLeg", "Predication", "Quantity", "VerbalRelation"),
)
def axis(ctx):
    ref = ctx.query_reference()
    axes = [r for r in ctx.store.by_kind(Quantity) if r.measurement_axis]
    slots = ctx.match.slots if ctx.match else {}
    copula = slots.get("be") or slots.get("verb")
    row = select(ctx, (r for r in axes if r.entity_ref == ref
                       and r.measurement_axis == ctx.query["axis"]
                       and copula and finite_source_agrees(ctx, r, copula.surface)), "axis")
    if row:
        from .stated import has_uncounted_entity_mutation

        if has_uncounted_entity_mutation(
            ctx,
            row.entity,
            row.entity_ref,
            row.provenance.sentence,
            source_assumption=row.provenance.assumption,
            metric_categories=("dimension_metric_noun",),
        ):
            return decline("measured axis was altered by an uncounted change")
        ctx.log.consumed_component_keys.update(r.key() for r in axes)
    return _extent(ctx, row, "length_measure", "axis")


@consumer("stated-distance", time_scoped=True, batch_kinds=(), fact_kinds=("JourneyLeg",))
def distance(ctx):
    q = ctx.query
    rows = [r for r in ctx.store.by_kind(JourneyLeg) if not r.mode and r.destination_owner]
    row = select(ctx, (r for r in rows if r.destination_owner == q["owner"]
                       and r.destination == q["destination"]), "distance")
    if row:
        ctx.log.consumed_journey_keys.update(r.key() for r in rows)
    return _extent(ctx, row, "journey_distance_measure", "distance")


@consumer("stated-members", time_scoped=True,
    batch_kinds=("group-members",),
    fact_kinds=("Before", "Predication", "Quantity"),
    guard_kinds=("labeled-group-cohort",),
)
def members(ctx):
    groups = [r for r in ctx.store.by_kind(BatchEvidence) if r.kind == "group-members"]
    if not groups and any(
        b.kind == "labeled-group-cohort" for b in ctx.store.by_kind(BatchEvidence)
    ):
        grp_slot = ctx.match.slots.get("group")
        if grp_slot is not None:
            from . import project_from

            return project_from("stated-members", ctx,
                measure_override=ctx.query.get("entity"),
                group_override=grp_slot.features.get("lemma", grp_slot.surface.casefold()),
            )
    row = select(ctx, (r for r in groups if r.entity_ref == ctx.query_reference()), "member")
    if (unscoped(ctx) or not row or len({r.provenance.sentence for r in groups}) != 1
            or any(not _complete_source(ctx, p) for p in ctx.premises)):
        return decline("the question must identify a member of a single group")
    ctx.log.consumed_batch_keys.update(r.key() for r in groups)
    return stated(ctx, row, row.value, "membership", unit=row.entity)


def _stated_cash(ctx, row):
    """Recall one stated amount without inferring a holding or a purchase."""
    from ..composition_evidence import closed_evidence

    q = ctx.query
    form = row.provenance.temporal_perspective
    aux = ctx.match.slots.get("aux")
    if (not aux or not supported_by_auxiliary(row, aux.surface, ctx.reg)
            or ctx.reg.verb_lemmas.get(form, form) != q.get("verb")
            or not row.entity_ref or not row.entity_ref.resolved or row.entity_ref != ctx.query_reference()
            or q.get("other_entity") or len(ctx.premises) != 1
            or not closed_evidence(ctx, [row], [(row, [row.value])])):
        return decline("the requested participant, action and time must match one stated cash event")
    unit = q["measure"]
    if unit == "currency" or ctx.reg.word_in_category(unit, "uncountable_currency_noun"):
        unit = q.get("req_unit") or row.measure
    factor = conversion_factor(ctx.reg, row.measure, unit, category="currency_unit")
    if factor is None:
        return decline("the cash event does not establish the requested denomination")
    ctx.log.consumed_batch_keys.add(row.key())
    return stated(ctx, row, row.value, row.kind, unit=unit, factor=factor)


def explicit_batch_amount(ctx):
    """Narrow projections of an event count or a process's stated capacity."""
    q = ctx.query
    if (unscoped(ctx) or q.get("measure_qualifier") or ctx.store.by_kind(Quantity)
            or q.get("recipient") or q.get("start_state")):
        return None
    rows = list(ctx.store.by_kind(BatchEvidence))
    if len(rows) == 1 and rows[0].kind in {"purchase-cash-opening", "personal-expense", "outing-expense"}:
        return _stated_cash(ctx, rows[0])
    if all(r.kind in {"cash-sale", "cash-receipt"} for r in rows):
        candidates = [r for r in rows if r.kind == "cash-sale" and r.verb == q.get("verb")]
    elif (all(r.kind == "bounded-process" for r in rows)
          and ctx.reg.word_in_category(q.get("verb", ""), "occupancy_capacity_verb")
          and ctx.reg.word_in_category(q["measure"], "volume_measure")):
        candidates = rows
    else:
        return None
    row = select(ctx, (r for r in candidates if r.entity_ref == ctx.query_reference()
                       and r.measure == q["measure"]), "batch-amount")
    if not row:
        return None
    ctx.log.consumed_batch_keys.update(r.key() for r in rows)
    return stated(ctx, row, row.value, row.kind, unit=row.measure)
