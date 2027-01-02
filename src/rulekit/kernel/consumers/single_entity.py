"""`single-entity` — The total a single named entity holds — the widest ask family.

Moved out of `answer.py` UNCHANGED. The only edits are `query`/`reg`/`store`/
`question`/`log`/`_match`/`ask` becoming `ctx.` lookups.

⚠ TIME-SCOPED: this consumer lived BELOW the temporal origo, so it has
always received the time-FILTERED store. It registers `time_scoped=True`
and is dispatched after the origo; without the flag it would silently
answer from unfiltered facts.
"""

from __future__ import annotations

from . import ConsumerContext, consumer


def _has_unaccounted_rate_duration(store, reg, entity: str) -> bool:
    """True when the store carries a duration-denominator Rate plus a matching
    output count for the same entity (implying rate-derived time expenditure
    not captured by direct duration 'spend' events alone)."""
    from ..model import Quantity, Rate

    for r in store.by_kind(Rate):
        if r.entity != entity or not reg.word_in_category(r.per, "duration_measure"):
            continue
        if any(
            q.entity == entity and q.measure == r.measure and not q.is_state
            for q in store.by_kind(Quantity)
        ):
            return True
    return False


def _qualified_quantity_decline(
    ctx: ConsumerContext,
    entity: str,
    singular: str,
    *,
    ask_verb: str | None = None,
):
    """When only qualified (conditional, counterfactual, non-actual, epistemic,
    or speaker-attributed) evidence exists for an unqualified factual ask,
    return an explicit evidence-backed decline citing the preserved fact(s)."""
    from ..answer import Answer, AnswerProof, ProofStep, SemanticNode
    from ..model import QualifiedQuantity

    ref = ctx.query_reference()
    matches = [
        qq for qq in ctx.store.by_kind(QualifiedQuantity)
        if (qq.entity == entity or (qq.entity_ref is not None and qq.entity_ref == ref))
        and qq.measure.split("[", 1)[0] == singular
        and (ask_verb is None or qq.verb == ask_verb)
    ]
    if not matches:
        return None
    first = matches[0]
    q_fields: list[tuple[str, str | float | bool]] = [
        ("entity", entity),
        ("measure", singular),
        ("scope", first.scope),
        ("marker", first.marker),
    ]
    if first.speaker:
        q_fields.append(("speaker", first.speaker))
    query_node = SemanticNode("qualified-quantity-decline", tuple(q_fields))
    steps = []
    for qq in matches:
        s_fields: list[tuple[str, str | float | bool]] = [
            ("entity", qq.entity),
            ("measure", qq.measure),
            ("value", qq.value),
            ("verb", qq.verb),
            ("scope", qq.scope),
            ("marker", qq.marker),
        ]
        if qq.speaker:
            s_fields.append(("speaker", qq.speaker))
        detail = f"{qq.scope} evidence via {qq.marker!r}"
        if qq.speaker:
            detail += f" (speaker={qq.speaker!r})"
        steps.append(
            ProofStep(
                f"qualified-evidence/{qq.scope}",
                SemanticNode("qualified-quantity", tuple(s_fields)),
                (qq,),
                detail=detail,
            )
        )
    speaker_note = f" from {first.speaker!r}" if first.speaker else ""
    reason = (
        f"only {first.scope} evidence ({first.marker!r}{speaker_note}) exists "
        f"for {entity!r}/{singular!r}; cannot assert an unconditional factual answer"
    )
    return Answer("decline", None, reason, proof=AnswerProof(query_node, tuple(steps)))


def _restricted_recall(ctx):
    """Bind the finite assertion first. An ordinary count cannot fill either role."""
    from ..answer import Answer
    from ..model import BatchEvidence
    from ..temporal import supported_by_auxiliary
    from .stated import decline, select, stated, unscoped

    q = ctx.query
    speaker = q.get("attributed_speaker")
    role = "attributed-claim" if speaker else "elapsed-action-duration"
    if unscoped(ctx):
        return decline(f"unsupported scope for {role}")
    rows = [r for r in ctx.store.by_kind(BatchEvidence) if r.kind == role]
    participant = ctx.query_reference()

    def matches(row):
        if (row.entity_ref != participant or row.verb != q["verb"]
                or not supported_by_auxiliary(row, q["evidence_temporal_perspective"], ctx.reg)):
            return False
        if speaker:
            return (row.container == speaker and row.measure == q["measure"]
                    and (ctx.reg.word_in_category(row.marker, "affirmative_report")
                         or ctx.reg.word_in_category(row.marker, "evidence_attribution_preposition")))
        return row.container == q["container"] and ctx.reg.word_in_category(row.measure, "duration_measure")

    row = select(ctx, filter(matches, rows), role)
    if row is None:
        if speaker:
            return Answer("decline", None,
                          f"no unique claim attributed to {speaker!r} for {q['entity']!r}/{q['measure']!r}")
        return Answer("decline", None,
                      f"no unique elapsed duration for {q['entity']!r} to {q['verb']} {q['container']!r}")
    # All records of this kind were examined for scope. Only the selected
    # one is evidence for the answer. Other kinds remain subject to guards.
    ctx.log.consumed_batch_keys.update(r.key() for r in rows)
    return stated(ctx, row, row.value, role, unit=row.measure)


def _recall_scope_agrees(ctx):
    """Check dated observations before conversions or totals can erase scope."""
    from ..model import Quantity
    from ..temporal import PRESENT, PAST, factual_perspective, finite_source_agrees

    query, reg = ctx.query, ctx.reg
    if query.get("profit_ask") == "true":
        return True  # dated against the transaction itself
    requested = query.get("evidence_temporal_perspective")
    if requested and factual_perspective(requested, reg) not in (PRESENT, PAST):
        return False
    auxiliary = ctx.match.slots.get("aux") if ctx.match else None
    if not requested and not auxiliary:
        return True

    measure, material = query["measure"], query.get("measure_substance")
    operands = {measure, query.get("second_measure")}
    length = requested and reg.word_in_category(measure, "length_measure")

    def relevant(row):
        if row.entity != query["entity"]:
            return False
        if material:
            return row.measure_qualifier == material
        if query.get("evidence_reference_time_required") == "true":
            return row.measure.split("[", 1)[0] == measure and (
                not query.get("measure_qualifier") or row.measure_qualifier == query["measure_qualifier"]
            )
        return row.measure in operands or (length and reg.word_in_category(row.measure, "length_measure"))

    rows = [row for row in ctx.store.by_kind(Quantity) if relevant(row)]
    if query.get("evidence_reference_time_required") == "true" and len({r.time for r in rows}) > 1:
        return False  # No reference selected one of the competing snapshots.
    # A change to a monetary balance cannot be converted implicitly or
    # projected into a different tense without an anchored opening.
    if reg.word_in_category(query.get("verb", ""), "possession_state") and auxiliary:
        changes = [q for q in ctx.store.by_kind(Quantity) if q.entity == query["entity"] and q.metric
                   and (q.measure == measure or reg.word_in_category(q.measure, "currency_unit")
                        and reg.word_in_category(measure, "currency_unit"))]
        if changes and not query.get("start_state") and (
                factual_perspective(auxiliary.surface, reg) != PRESENT
                or any(q.measure != measure or q.provenance.modal for q in changes)):
            return False
    # A qualified duration may be recalled as a reported work event. It
    # cannot establish a different activity or an exhaustive work schedule.
    activity = [q for q in rows if q.verb == query.get("verb")]
    qualifiers = [u for u in ctx.question.units if reg.unit_in_category(u, "overtime_activity_adverb")]
    if qualifiers and (not activity or any(
            q.activity_modifier != qualifiers[0].features.get("lemma") for q in activity)):
        return False
    if (not qualifiers and any(q.activity_modifier for q in activity)
            and (any(not q.activity_modifier for q in activity)
                 or any(reg.unit_in_category(u, "group_total_marker") for u in ctx.question.units))):
        return False
    # A present remainder (or present possession ask over an exact unit+substance
    # partitive) is a projection from an opening amount and completed changes.
    # Its changes need not be present-tense assertions.
    if (material and factual_perspective(requested, reg) == PRESENT
            and (
                any(reg.unit_in_category(u, "remnant_adj") for u in ctx.question.units)
                or (
                    query.get("exact_unit_substance") == "true"
                    and reg.word_in_category(query.get("verb", ""), "possession_state")
                )
            )
            and any(not r.is_state for r in rows)):
        from ..model import RegionEvidence

        opening = any(r.is_state for r in rows) or any(
            r.entity == query["entity"] and r.stage == "opening" and r.material == material
            for r in ctx.store.by_kind(RegionEvidence)
        )
        if opening:
            return all(not r.provenance.modal for r in rows)
    for row in rows:
        perspective = requested
        if not perspective and auxiliary and row.provenance.temporal_perspective:
            # Calendar anchors date observations. Reporting periods alone
            # (e.g. parts of a recurring cycle) do not date a projected total.
            dated = row.time and any(reg.word_in_category(row.time, category) for category in (
                "named_weekday", "named_month", "day_deictic_marker"
            ))
            if (dated or row.activity_modifier or row.period_unit
                    or reg.word_in_category(row.provenance.temporal_perspective, "do_support_auxiliary")):
                perspective = auxiliary.surface
        if perspective and not finite_source_agrees(ctx, row, perspective):
            return False
    return True


def _resolve_flat_pay_adjustment(ctx: ConsumerContext, entity: str, measure: str, ask_verb: str):
    """Apply a single signed fixed-amount pay adjustment to a unique base wage."""
    from ..answer import Answer
    from ..evaluate import evaluate
    from ..model import BatchEvidence, Quantity, Rate

    batches = list(ctx.store.by_kind(BatchEvidence))
    if not batches or not all(b.kind == "flat-pay-adjustment" for b in batches):
        return None
    if ctx.store.by_kind(Rate):
        return None
    if not ctx.reg.word_in_category(ask_verb, "wage_verb"):
        return Answer("decline", None, "pay adjustment requires a wage inquiry")
    if measure != "currency" and not ctx.reg.word_in_category(measure, "currency"):
        return Answer("decline", None, "pay adjustment requires a currency measure")
    matching = [b for b in batches if b.entity == entity]
    if len(matching) != 1 or len(matching) != len(batches):
        return Answer("decline", None, f"pay adjustment does not uniquely match {entity!r}")
    adj = matching[0]
    if adj.sign not in (1, -1) or adj.value <= 0:
        return Answer("decline", None, "pay adjustment requires a signed positive amount")
    if measure != "currency" and adj.measure and adj.measure != measure:
        return Answer("decline", None, "pay adjustment currency does not match asked currency")
    entity_qs = [q for q in ctx.store.by_kind(Quantity) if q.entity == entity]
    bases = [
        q for q in entity_qs
        if ctx.reg.word_in_category(q.verb, "wage_verb")
        and ctx.reg.word_in_category(q.measure, "currency")
        and ctx.log.narrative_position(q) < ctx.log.narrative_position(adj)
    ]
    if len(bases) != 1 or len(entity_qs) != 1:
        return Answer("decline", None, f"pay adjustment needs one base earning for {entity!r}")
    base = bases[0]
    if adj.measure and base.measure != adj.measure:
        return Answer("decline", None, "base earning and pay adjustment use different currencies")
    from ..temporal import PAST, PRESENT, factual_perspective, finite_source_agrees

    aux = ctx.match.slots.get("aux")
    if (base.period_unit or not aux or factual_perspective(aux.surface, ctx.reg) != PRESENT
            or not finite_source_agrees(ctx, base, PRESENT)
            or not finite_source_agrees(ctx, adj, PAST)):
        return Answer("decline", None, f"pay adjustment needs one base earning for {entity!r}")
    op = "+" if adj.sign > 0 else "-"
    net = evaluate(f"{base.value} {op} {adj.value}", {}, ctx.log, source="flat-pay-adjustment")
    if net < 0:
        return Answer("decline", None, "pay adjustment would make earnings negative")
    ctx.log.consumed_batch_keys.add(adj.key())
    return Answer(
        "number", net,
        f"base {base.value} {op} {adj.value} ({adj.marker}) for {entity!r}",
    )


def _reading_locates_in_container(reading, container: str, reg) -> bool:
    """Whether a premise reading locates its quantity inside `container`."""
    for u in reading.units:
        if u.sense() != "preposition":
            continue
        if not reg.word_in_category(u.features.get("fold", ""), "spatial_location_preposition"):
            continue
        for ob in u.obligations():
            if ob.need == "object" and ob.met and ob.target is not None:
                if ob.target.features.get("lemma") == container:
                    return True
    return False


@consumer("single-entity", time_scoped=True, batch_kinds=(
    "service-charge", "service-coverage-percent", "service-coverage-flat",
    "shared-split-group", "sole-purchase-cost",
    "weekday-unit-price", "weekday-relative-price", "weekday-venue-visit",
    "collection-pool", "collection-tier-count",
    "collection-tier-remainder-fraction", "collection-tier-residual",
    "weekday-stock-fraction", "weekday-stock-ref-fraction",
    "item-count-ratio", "combined-item-pair-total",
    "recipient-relative-to-group", "recipient-relative-to-person",
))
def single_entity(ctx: ConsumerContext):
    from ..answer import Answer
    from ..evaluate import evaluate
    from ..facts import FactStore
    from ..model import GroupTotal, Quantity, Relation
    from ..temporal import FUTURE
    from ..measures import (
        _check_req_unit,
        _resolve_category_measure,
        _measure_substance_guard,
        _resolve_dimension_measure,
        _resolve_measure,
    )
    from ..totals import _entity_total, _purchase_total, _qualified_variant_total, _revenue_total, _superordinate_total, _verb_total

    entity = ctx.query["entity"]
    from ..model import BatchEvidence, InventoryScope, InventoryWithdrawal, TotalityEvent
    # A restricted ask must bind its evidence before *any* ordinary total,
    # including when the store contains no batch evidence at all.
    if ctx.query.get("attributed_speaker") or ctx.query.get("elapsed_action_duration") == "true":
        return _restricted_recall(ctx)

    from .class_measures import inherited_count
    inherited = inherited_count(ctx)
    if inherited is not None:
        return inherited

    from .specification_scale import planned_output
    planned = planned_output(ctx)
    if planned is not None:
        return planned

    from .activity_evidence import interval_answer
    completed = interval_answer(ctx, average=False)
    if completed is not None:
        return completed

    from .purchase_evidence import purchase_count, purchased_contents
    contents = purchased_contents(ctx)
    if contents is not None:
        return contents
    purchased = purchase_count(ctx)
    if purchased is not None:
        return purchased

    measure = ctx.query["measure"]
    who = ctx.match.slots.get("who") if ctx.match else None
    if who and ctx.reg.unit_in_category(who, "standalone_possessive_pronoun"):
        from ..reference_bindings import referent_number, referenced_forms_agree
        from ..temporal import finite_source_agrees

        number = referent_number(who)
        holder = ctx.query_reference()
        states = [q for q in ctx.store.by_kind(Quantity)
                  if q.entity_ref == holder and q.measure == measure and q.is_state]
        copula = ctx.match.slots.get("be")
        if (not number or not copula or not states
                or not referenced_forms_agree((*ctx.premises, ctx.question), holder, ctx.reg, number,
                                               additional=(who.surface,), antecedent=who)
                or not all(finite_source_agrees(ctx, q, copula.surface) for q in states)):
            return Answer("decline", None, "the activity references do not identify one participant")
    from ..event_scope import bounded_period_answer

    from .stated import placement_answer
    if (ctx.query.get("place_fallback_entity")
            or ctx.reg.word_in_category(ctx.query.get("verb", ""), "placement_quantity_verb")):
        placements = [r for r in ctx.store.by_kind(BatchEvidence) if r.kind == "placement"]
        # An explicit destination can never fall back to a generic event
        # amount, even if no structured placement survived the reader.
        if placements or ctx.query.get("site"):
            return placement_answer(ctx, placements)

    from .stated_context import independent_event_view, measured_event

    ctx = independent_event_view(ctx)
    obligations = [row for row in ctx.store.by_kind(BatchEvidence) if row.kind == "monetary-obligation"]
    if obligations:
        from .settlement import balance_after_charge
        return balance_after_charge(ctx, obligations)

    overpayments = [row for row in ctx.store.by_kind(BatchEvidence) if row.kind == "overpayment"]
    if overpayments and ctx.reg.word_in_category(ctx.query.get("verb", ""), "payment_verb"):
        from .settlement import payment_after_overpayment
        return payment_after_overpayment(ctx, overpayments)

    from .settlement import recipient_payment

    payment = recipient_payment(ctx)
    if payment is not None:
        return payment

    from ..pricing_accounts import (
        resolve_service_coverage_net,
        resolve_shared_and_sole_spend,
        resolve_weekday_schedule_spend,
    )
    from ..collection_and_day_accounts import resolve_tiered_collection_spend
    from ..linear_equations import resolve_ratio_combined_item_count
    from ..paired_chains_and_ratios import resolve_annual_gift_accumulation
    from ..coins_cuts_and_profit import resolve_coin_chain_monetary_total
    from ..denominated_cash_accounts import resolve_denominated_cash_total
    from ..transfers_and_fills import resolve_distributive_transfer_remainder
    ask_verb = ctx.query.get("verb", "")
    for resolver in (
        resolve_service_coverage_net,
        resolve_shared_and_sole_spend,
        resolve_weekday_schedule_spend,
        resolve_tiered_collection_spend,
        resolve_ratio_combined_item_count,
        resolve_annual_gift_accumulation,
        resolve_coin_chain_monetary_total,
        resolve_denominated_cash_total,
        resolve_distributive_transfer_remainder,
    ):
        resolved_account = resolver(ctx, entity, measure, ask_verb)
        if resolved_account is not None:
            return resolved_account

    period = bounded_period_answer(ctx, entity, measure, ctx.query.get("verb"))
    if period is not None:
        return period
    observation = measured_event(ctx)
    if observation is not None:
        return observation
    if not _recall_scope_agrees(ctx):
        return Answer("decline", None, "the count does not establish the requested time or modality")
    if any(event.entity == entity for event in ctx.store.by_kind(TotalityEvent)):
        from ..reference_bindings import referenced_forms_agree
        from ..totals import _sign
        if not referenced_forms_agree((*ctx.premises, ctx.question), ctx.query_reference(), ctx.reg):
            return Answer("decline", None, "the activity references do not identify one participant")
        # A totalizer can consume the object before the ordinary fold.
        # Without a grounded pool its effect on a prior balance is unknown.
        if (ctx.reg.word_in_category(ctx.query.get("verb", ""), "state")
                and ctx.query.get("start_state") != "true"):
            holdings = [q for q in ctx.store.by_kind(Quantity) if q.entity_ref == ctx.query_reference()
                        and q.measure.split("[", 1)[0] == measure]
            for event in ctx.store.by_kind(TotalityEvent):
                if any(q.entity_ref == ctx.query_reference() and q.verb == event.verb
                       and q.occurrence == event.occurrence and q.provenance.source == "synth/collection"
                       for q in ctx.store.by_kind(Quantity)):
                    # A confirmed selection can target a different item.
                    continue
                if (event.entity == entity and _sign(event.verb, ctx.reg, strict=True, measure=measure) in {-1, 1}
                        and any(0 <= q.provenance.sentence < event.provenance.sentence for q in holdings)
                        and not any(q.verb == event.verb and q.occurrence == event.occurrence
                                    for q in holdings)):
                    return Answer("decline", None, "the complete pool has no established quantity for this holding")
    if ctx.log.collections and ctx.query.get("start_state") != "true":
        from ..collection_extent import collection_answer
        scoped = collection_answer(ctx)
        if scoped is not None:
            return scoped
    if (ctx.reg.word_in_category(ctx.query.get("verb", ""), "enumeration_action")
            and (ctx.query.get("place") or any(r.kind == "census-count" for r in ctx.store.by_kind(BatchEvidence)))):
        from .cohort_coverage import observed_count
        return observed_count(ctx)
    if ctx.query.get("verb") and any(
        row.kind == "located-yield" and row.entity == entity and row.measure == measure
        and row.verb == ctx.query["verb"] for row in ctx.store.by_kind(BatchEvidence)
    ):
        from .located_yield import station_total
        return station_total(ctx)
    if (ctx.query.get("measure_qualifier") and ctx.query.get("verb")
            and ctx.store.by_kind(InventoryScope) and not ctx.store.by_kind(InventoryWithdrawal)):
        from .stated_observations import inventory
        return inventory(ctx)
    if ctx.query.get("axis") and any(
        q.entity_ref == ctx.query_reference() and q.measurement_axis
        for q in ctx.store.by_kind(Quantity)
    ):
        from .stated_context import axis
        return axis(ctx)
    from .relative_stock import has_stock_links, relative_stock
    if has_stock_links(ctx.store):
        return relative_stock(ctx)

    from .group_evidence import group_amount
    group = group_amount(ctx)
    if group is not None:
        return group

    if any(r.kind == "reference-allocation" for r in ctx.store.by_kind(BatchEvidence)):
        from .class_measures import uniform_measure
        return uniform_measure(ctx)

    second_measure = ctx.query.get("second_measure")
    if second_measure:
        m1 = ctx.reg.plural_to_singular.get(measure, measure)
        m2 = ctx.reg.plural_to_singular.get(second_measure, second_measure)
        if m1 == m2:
            return Answer("decline", None, "coordinated item ask requires distinct measures")
        v1 = _entity_total(ctx.store, ctx.reg, entity, m1, ctx.log)
        v2 = _entity_total(ctx.store, ctx.reg, entity, m2, ctx.log)
        if v1 is None or v2 is None:
            return Answer("decline", None, f"missing quantity for {entity!r} of {m1!r} or {m2!r}")
        total = evaluate(f"{v1} + {v2}", {}, ctx.log, source="coordinated-pair-total")
        return Answer("number", total, f"sum of {entity!r}'s {m1!r} ({v1}) and {m2!r} ({v2})")

    if ctx.query.get("profit_ask") == "true":
        from ..temporal import logic_perspective, perspectives_match

        profit_rows = [
            r for r in ctx.store.by_kind(BatchEvidence)
            if r.kind == "buy-sell-profit" and r.entity == entity
            and perspectives_match(ctx.query.get("evidence_temporal_perspective"),
                                   logic_perspective(r.provenance.temporal_perspective, ctx.reg), ctx.reg)
        ]
        if len(profit_rows) != 1 or len(ctx.store.by_kind(BatchEvidence)) != 1:
            return Answer("decline", None, "profit ask requires one buy-sell transaction for the entity")
        row = profit_rows[0]
        val = evaluate(f"{row.value}", {}, ctx.log, source="buy-sell-profit")
        ctx.log.consumed_batch_keys.add(row.key())
        return Answer("number", val, f"net profit on {row.container!r} for {entity!r}")
    if ctx.store.by_kind(BatchEvidence):
        batches = ctx.store.by_kind(BatchEvidence)
        if all(r.kind == "compass-leg" for r in batches):
            from dataclasses import replace
            from ..temporal import finite_source_agrees

            aux = ctx.match.slots.get("aux") if ctx.match else None
            action = ctx.query.get("verb")
            if (not aux or not action or any(
                r.entity_ref != ctx.query_reference()
                or not finite_source_agrees(ctx, r, aux.surface)
                or (action != r.verb and not ctx.reg.word_in_category(action, "motion_hypernym_verb"))
                for r in batches
            )):
                return Answer("decline", None, "the count does not establish the requested time or modality")
            remaining = [
                f for f in ctx.store.facts
                if not (isinstance(f, BatchEvidence) and f.kind == "compass-leg")
            ]
            converted = [
                Quantity(
                    provenance=r.provenance,
                    entity=r.entity,
                    measure=r.measure,
                    value=r.value,
                    verb=r.verb,
                    occurrence=-(idx + 1),
                    entity_ref=r.entity_ref,
                )
                for idx, r in enumerate(batches)
            ]
            result = single_entity(replace(ctx, store=FactStore(facts=[*remaining, *converted])))
            if result.committed:
                ctx.log.consumed_batch_keys.update(r.key() for r in batches)
            return result
        if all(r.kind == "flat-pay-adjustment" for r in batches):
            adjusted = _resolve_flat_pay_adjustment(
                ctx, entity, measure, ctx.query.get("verb", ""),
            )
            if adjusted is not None:
                return adjusted
        if all(r.kind == "container-zeroed" for r in batches):
            singular_m = ctx.reg.plural_to_singular.get(measure, measure)
            ask_v = ctx.query.get("verb", "have")
            state_ask = ask_v in ("have", "be") or ctx.reg.word_in_category(ask_v, "state")
            matching = [r for r in batches if r.container == entity]
            if not state_ask or len(matching) != 1 or len(batches) != 1:
                return Answer("decline", None, "container zeroing does not match queried container")
            z = matching[0]
            from ..temporal import PAST, PRESENT, finite_source_agrees, normalize_perspective

            # An indefinite introduces another possible container. A definite
            # reference cannot select among multiple matching prior mentions.
            mentions = [(reading, idx) for reading in ctx.premises
                        for idx, u in enumerate(reading.units)
                        if u.sense() == "noun" and u.features.get("lemma") == z.container]
            copula = ctx.match.slots.get("verb") if ctx.match else None
            place = ctx.match.slots.get("place") if ctx.match else None
            place_index = ctx.question.units.index(place) if place else 0
            if len(mentions) < 2:
                return Answer("decline", None, "container zeroing needs prior contents and no later additions")
            if (not place_index or not ctx.reg.unit_in_category(ctx.question.units[place_index-1], "definite_article")
                    or len(mentions) != 2 or mentions[1][0].sentence_index != z.provenance.sentence
                    or not mentions[1][1] or not ctx.reg.unit_in_category(
                        mentions[1][0].units[mentions[1][1]-1], "definite_article")
                    or not finite_source_agrees(ctx, z, PAST)
                    or not copula or normalize_perspective(copula.surface, ctx.reg) != PRESENT
                    or ctx.match.slots.get("start_marker")):
                return Answer("decline", None, "container zeroing does not match queried container")
            prior_qs = []
            later_qs = []
            for q in ctx.store.by_kind(Quantity):
                if q.measure != singular_m:
                    continue
                located = q.entity == z.container
                if not located and q.entity in (z.entity, "world") and 0 <= q.provenance.sentence < len(ctx.premises):
                    located = _reading_locates_in_container(ctx.premises[q.provenance.sentence], z.container, ctx.reg)
                if not located:
                    continue
                if ctx.log.narrative_position(q) < ctx.log.narrative_position(z):
                    prior_qs.append(q)
                else:
                    later_qs.append(q)
            if not prior_qs or later_qs:
                return Answer("decline", None, "container zeroing needs prior contents and no later additions")
            opening_expr = " + ".join(str(q.value) for q in prior_qs)
            opening_total = evaluate(opening_expr, {}, ctx.log, source="container-zeroed-opening")
            zero_val = evaluate(f"{opening_total} - {opening_total}", {}, ctx.log, source="container-zeroed")
            ctx.log.consumed_batch_keys.add(z.key())
            return Answer("number", zero_val, f"container {z.container!r} emptied of {singular_m!r}")
        from ..model import ActivityAccountEvidence, Rate
        if (
            all(
                isinstance(r, ActivityAccountEvidence)
                and r.kind == "activity-account-removal"
                for r in batches
            )
            and not ctx.store.by_kind(Rate)
        ):
            from dataclasses import replace
            ask_v = ctx.query.get("verb", "have")
            state_ask = ask_v in ("have", "be") or ctx.reg.word_in_category(ask_v, "state")
            remaining = [
                f for f in ctx.store.facts
                if not (isinstance(f, ActivityAccountEvidence) and f.kind == "activity-account-removal")
            ]
            if state_ask:
                singular_m = ctx.reg.plural_to_singular.get(measure, measure)
                matching = [
                    r for r in batches
                    if r.entity == entity and r.measure == singular_m
                ]
                if not matching or len(matching) != len(batches):
                    return Answer("decline", None, "standalone removal does not match queried entity and measure")
                base = single_entity(replace(ctx, store=FactStore(facts=remaining)))
                if not base.committed or base.value is None:
                    return base
                removed_expr = " + ".join(str(r.value) for r in matching)
                removed_total = evaluate(removed_expr, {}, ctx.log, source="standalone-removal-sum")
                if base.value < removed_total:
                    return Answer("decline", None, "standalone removal exceeds available holding")
                net = evaluate(f"{base.value} - {removed_total}", {}, ctx.log, source="standalone-removal")
                ctx.log.consumed_batch_keys.update(r.key() for r in batches)
                return Answer("number", net, f"holding {base.value} minus removed {removed_total} {singular_m!r}")
            converted = [
                Quantity(
                    provenance=r.provenance,
                    entity=r.entity,
                    measure=r.measure,
                    value=r.value,
                    verb=r.verb,
                    occurrence=r.provenance.sentence,
                    entity_ref=r.entity_ref,
                )
                for r in batches
            ]
            result = single_entity(replace(ctx, store=FactStore(facts=[*remaining, *converted])))
            if result.committed:
                ctx.log.consumed_batch_keys.update(r.key() for r in batches)
            return result
        # Multiplicative state mutation ("Tom had 5 stamps. He doubled his stamps.")
        if all(r.kind == "multiplicative-holding-scale" for r in batches):
            singular_m = ctx.reg.plural_to_singular.get(measure, measure)
            ask_v = ctx.query.get("verb", "have")
            state_ask = ask_v in ("have", "be") or ctx.reg.word_in_category(ask_v, "state")
            matching = [
                r for r in batches
                if r.entity == entity and r.measure == singular_m
            ]
            if not state_ask or len(matching) != 1 or len(batches) != 1:
                return Answer("decline", None, "multiplicative holding scale requires one matching state holding")
            row = matching[0]
            factor = (
                ctx.reg.attribute_value(row.marker, "scale_factor")
                if row.marker else None
            )
            if factor is None:
                factor = ctx.reg.attribute_value(row.verb, "scale_factor")
            if factor is None:
                verb_lemma = ctx.reg.verb_lemmas.get(row.verb, row.verb)
                factor = ctx.reg.attribute_value(verb_lemma, "scale_factor")
            if factor is None:
                return Answer("decline", None, f"no scale factor declared for {row.marker or row.verb!r}")
            prior_qs = [
                q for q in ctx.store.by_kind(Quantity)
                if q.entity == entity and q.measure == singular_m
                and q.provenance.sentence < row.provenance.sentence
            ]
            later_qs = [
                q for q in ctx.store.by_kind(Quantity)
                if q.entity == entity and q.measure == singular_m
                and q.provenance.sentence >= row.provenance.sentence
            ]
            if not prior_qs or later_qs or not all(q.is_state for q in prior_qs) or len(prior_qs) != 1:
                return Answer("decline", None, "multiplicative holding scale requires one prior opening holding with no conflicting events")
            opening = prior_qs[0]
            if opening.value < 0:
                return Answer("decline", None, "cannot rescale a negative holding")
            if (opening.entity_ref != ctx.query_reference() or row.entity_ref != opening.entity_ref
                    or opening.provenance.modal or row.provenance.modal):
                return Answer("decline", None, "the opening and change need the same actual owner")
            if ctx.query.get("start_state") == "true":
                from .stated import stated
                ctx.log.consumed_batch_keys.add(row.key())
                return stated(ctx, opening, opening.value, "opening holding", unit=singular_m)
            from ..temporal import PRESENT, factual_perspective
            aux = ctx.match.slots.get("aux") if ctx.match else None
            if aux and factual_perspective(aux.surface, ctx.reg) != PRESENT:
                return Answer("decline", None, "identify the opening or the resulting holding")
            scaled = evaluate(f"{opening.value} * {factor}", {}, ctx.log, source="multiplicative-holding-scale")
            ctx.log.consumed_batch_keys.add(row.key())
            return Answer("number", scaled, f"rescaled {entity!r}'s {singular_m!r} ({opening.value} * {factor})")
        # Counted intransitive item loss ("Tom had 10 coupons. 3 coupons expired.")
        if all(r.kind == "intransitive-item-loss" for r in batches):
            from dataclasses import replace

            singular_m = ctx.reg.plural_to_singular.get(measure, measure)
            ask_v = ctx.query.get("verb", "have")
            state_ask = ask_v in ("have", "be") or ctx.reg.word_in_category(ask_v, "state")
            holders = {
                q.entity for q in ctx.store.by_kind(Quantity)
                if str(q.measure).split("[", 1)[0] == singular_m
            }
            opening_rows = [
                q for q in ctx.store.by_kind(Quantity)
                if q.entity == entity and q.measure == singular_m and q.is_state
            ]
            if (not state_ask or holders != {entity} or not opening_rows
                    or any(r.measure != singular_m or r.provenance.modal
                           or r.provenance.sentence <= opening_rows[0].provenance.sentence
                           for r in batches)):
                return Answer("decline", None, "intransitive item loss requires one unique holder with a prior opening")
            remaining = [
                f for f in ctx.store.facts
                if not (isinstance(f, BatchEvidence) and f.kind == "intransitive-item-loss")
            ]
            converted = [
                Quantity(
                    provenance=r.provenance,
                    entity=entity,
                    measure=r.measure,
                    value=r.value,
                    verb=r.verb,
                    occurrence=-(idx + 1),
                    entity_ref=opening_rows[0].entity_ref,
                )
                for idx, r in enumerate(batches)
            ]
            result = single_entity(replace(ctx, store=FactStore(facts=[*remaining, *converted])))
            if result.committed:
                ctx.log.consumed_batch_keys.update(r.key() for r in batches)
            return result
        # Paid flat surcharges/fees/fines/taxes against an opening currency balance
        # ("Tom had 100 dollars. Tom paid a 20 dollar fee. How many dollars does Tom have left?")
        if (all(r.kind == "flat-surcharge" for r in batches)
                and ctx.reg.word_in_category(ctx.query.get("verb", ""), "possession_state")
                and (measure == "currency" or ctx.reg.word_in_category(measure, "currency"))):
            from dataclasses import replace

            singular_m = ctx.reg.plural_to_singular.get(measure, measure)
            opening_rows = [
                q for q in ctx.store.by_kind(Quantity)
                if q.entity == entity and q.is_state
                and (singular_m == "currency" or q.measure == singular_m)
                and ctx.reg.word_in_category(q.measure, "currency")
            ]
            if (opening_rows
                    and all(
                        r.entity_ref == ctx.query_reference()
                        and not r.provenance.modal
                        and not r.provenance.assumption
                        and r.measure == opening_rows[0].measure
                        and ctx.reg.word_in_category(r.verb, "payment_verb")
                        and r.provenance.sentence > opening_rows[0].provenance.sentence
                        for r in batches
                    )):
                remaining = [
                    f for f in ctx.store.facts
                    if not (isinstance(f, BatchEvidence) and f.kind == "flat-surcharge")
                ]
                converted = [
                    Quantity(
                        provenance=r.provenance,
                        entity=entity,
                        measure=r.measure,
                        value=r.value,
                        verb=r.verb,
                        occurrence=-(idx + 1),
                        entity_ref=r.entity_ref,
                    )
                    for idx, r in enumerate(batches)
                ]
                result = single_entity(replace(ctx, store=FactStore(facts=[*remaining, *converted])))
                if result.committed:
                    ctx.log.consumed_batch_keys.update(r.key() for r in batches)
                return result
        # Received flat rebates/vouchers against an opening currency balance when
        # no priced item is present ("Tom had 100 dollars. Tom received a 20 dollar rebate.")
        if (all(r.kind == "flat-coupon" for r in batches)
                and ctx.reg.word_in_category(ctx.query.get("verb", ""), "possession_state")
                and (measure == "currency" or ctx.reg.word_in_category(measure, "currency"))):
            from dataclasses import replace
            from ..model import Price

            singular_m = ctx.reg.plural_to_singular.get(measure, measure)
            opening_rows = [
                q for q in ctx.store.by_kind(Quantity)
                if q.entity == entity and q.is_state
                and (singular_m == "currency" or q.measure == singular_m)
                and ctx.reg.word_in_category(q.measure, "currency")
            ]
            if (not ctx.store.by_kind(Price)
                    and opening_rows
                    and all(
                        r.entity_ref == ctx.query_reference()
                        and not r.container
                        and not r.provenance.modal
                        and not r.provenance.assumption
                        and r.measure == opening_rows[0].measure
                        and ctx.reg.word_in_category(r.verb, "pay_adjustment_receipt_verb")
                        and r.provenance.sentence > opening_rows[0].provenance.sentence
                        for r in batches
                    )):
                remaining = [
                    f for f in ctx.store.facts
                    if not (isinstance(f, BatchEvidence) and f.kind == "flat-coupon")
                ]
                converted = [
                    Quantity(
                        provenance=r.provenance,
                        entity=entity,
                        measure=r.measure,
                        value=r.value,
                        verb=r.verb,
                        occurrence=-(idx + 1),
                        entity_ref=r.entity_ref,
                    )
                    for idx, r in enumerate(batches)
                ]
                result = single_entity(replace(ctx, store=FactStore(facts=[*remaining, *converted])))
                if result.committed:
                    ctx.log.consumed_batch_keys.update(r.key() for r in batches)
                return result
        # Task quota remainder ("Tom had 10 lawns to mow. Tom mowed 3 lawns. How many lawns does Tom have left?")
        if all(r.kind == "task-target" for r in batches):
            singular_m = ctx.reg.plural_to_singular.get(measure, measure)
            is_remnant = any(ctx.reg.unit_in_category(u, "remnant_adj") for u in ctx.question.units)
            matching = [
                r for r in batches
                if r.entity == entity and r.measure == singular_m and not r.provenance.modal
            ]
            if not is_remnant or len(matching) != 1 or len(batches) != 1:
                return Answer("decline", None, "task target requires a unique matching remainder query")
            target = matching[0]
            done_events = [
                q for q in ctx.store.by_kind(Quantity)
                if q.entity == entity and q.measure == singular_m
            ]
            if (not done_events
                    or any(q.is_state or q.verb != target.verb or q.provenance.modal
                           or q.provenance.sentence <= target.provenance.sentence
                           for q in done_events)):
                return Answer("decline", None, "task target requires matching completed action events")
            done_sum = sum(q.value for q in done_events)
            if done_sum > target.value:
                return Answer("decline", None, "completed task count exceeds the stated target")
            rem = evaluate(f"{target.value} - {done_sum}", {}, ctx.log, source="task-target-remainder")
            ctx.log.consumed_batch_keys.add(target.key())
            return Answer("number", rem, f"remaining {singular_m!r} for {entity!r} to {target.verb}")
        # Periodic adverb scaled rate ("Tom earns 100 dollars biweekly for 8
        # weeks." / "Tom earns 100 dollars quarterly for 1 year.")
        if all(r.kind == "periodic-scaled-rate" for r in batches):
            singular_m = ctx.reg.plural_to_singular.get(measure, measure)
            ask_v = ctx.query.get("verb", "have")
            matching = [
                r for r in batches
                if r.entity == entity and r.measure == singular_m and r.verb == ask_v
            ]
            conflicting = [
                q for q in ctx.store.by_kind(Quantity)
                if q.entity == entity and q.measure == singular_m
            ]
            if len(matching) != 1 or len(batches) != 1 or conflicting:
                return Answer("decline", None, "periodic scaled rate requires one matching rate without conflicting quantities")
            row = matching[0]
            from ..event_scope import scaled_period_answer
            return scaled_period_answer(ctx, row)
        # Equal piece length ("Tom cut a 12-meter rope into 4 equal pieces.")
        if ctx.query.get("equal_piece_length") == "true":
            pieces = [
                r for r in batches
                if r.kind == "equal-piece-length" and r.entity == entity
            ]
            if len(pieces) == 1:
                row = pieces[0]
                ctx.log.consumed_batch_keys.add(row.key())
                val = evaluate(f"{row.value}", {}, ctx.log, source="equal-piece-length")
                return Answer("number", val, f"equal length per {entity!r} in {row.measure!r}")
            return Answer("decline", None, "no unique equal piece length found")
        # Remaining-state anchor ("Tom had 10 apples. He still has 4 apples." /
        # "Tom had 10 apples. 4 apples remain.")
        singular_m = ctx.reg.plural_to_singular.get(measure, measure)
        rem_rows = [
            r for r in batches
            if r.kind == "remaining-state"
            and r.measure == singular_m
            and (r.entity == entity or r.entity == "")
        ]
        if len(rem_rows) == 1:
            row = rem_rows[0]
            all_holders = {
                q.entity for q in ctx.store.by_kind(Quantity)
                if q.measure == singular_m and q.is_state
                and q.provenance.sentence < row.provenance.sentence
            }
            if row.entity == "" and all_holders != {entity}:
                return Answer("decline", None, f"unattributed remaining count for {singular_m!r} needs one unique holder")
            ask_v = ctx.query.get("verb", "")
            openings = [
                q for q in ctx.store.by_kind(Quantity)
                if q.entity == entity and q.measure == singular_m and q.is_state
                and q.provenance.sentence < row.provenance.sentence
            ]
            if ctx.reg.word_in_category(ask_v, "lose") and len(openings) == 1:
                if openings[0].value >= row.value:
                    ctx.log.consumed_batch_keys.add(row.key())
                    diff = evaluate(f"{openings[0].value} - {row.value}", {}, ctx.log, source="remaining-state-loss")
                    return Answer("number", diff, f"opening {openings[0].value} minus remaining {row.value}")
                return Answer("decline", None, "remaining balance exceeds opening holding")
            if ctx.reg.word_in_category(ask_v, "state"):
                ctx.log.consumed_batch_keys.add(row.key())
                val = evaluate(f"{row.value}", {}, ctx.log, source="remaining-state")
                return Answer("number", val, f"stated remaining holding of {singular_m!r}")
        # Zero-activity indefinite object ("Tom bought nothing. How many apples did Tom buy?")
        ask_v_zero = ctx.query.get("verb", "")
        zero_rows = [
            r for r in batches
            if r.kind == "zero-action-object" and r.entity == entity and r.verb == ask_v_zero
        ]
        if len(zero_rows) == 1:
            row = zero_rows[0]
            conflicting = [
                q for q in ctx.store.by_kind(Quantity)
                if q.entity == entity and q.verb == ask_v_zero and q.value != 0
            ]
            if conflicting:
                return Answer("decline", None, f"conflicting positive {ask_v_zero!r} events alongside zero-object statement")
            ctx.log.consumed_batch_keys.add(row.key())
            val = evaluate("0", {}, ctx.log, source="zero-action-object")
            return Answer("number", val, f"stated zero {ask_v_zero!r} activity for {entity!r}")
        # Exceptive all-but ("Tom had 10 cookies. He ate all the cookies but 3.")
        except_rows = [
            r for r in batches
            if r.kind == "all-but-remainder" and r.entity == entity and r.measure == singular_m
        ]
        if len(except_rows) == 1:
            row = except_rows[0]
            ask_v = ctx.query.get("verb", "")
            openings = [
                q for q in ctx.store.by_kind(Quantity)
                if q.entity == entity and q.measure == singular_m and q.is_state
                and q.provenance.sentence < row.provenance.sentence
            ]
            if len(openings) == 1 and openings[0].value >= row.value:
                if ask_v == row.verb or ctx.reg.word_in_category(ask_v, "lose"):
                    ctx.log.consumed_batch_keys.add(row.key())
                    consumed = evaluate(f"{openings[0].value} - {row.value}", {}, ctx.log, source="all-but-consumed")
                    return Answer("number", consumed, f"opening {openings[0].value} minus {row.value} excepted")
                if ctx.reg.word_in_category(ask_v, "state"):
                    ctx.log.consumed_batch_keys.add(row.key())
                    rem = evaluate(f"{row.value}", {}, ctx.log, source="all-but-remainder")
                    return Answer("number", rem, f"stated {row.value} remaining after all-but exception")
        # Bare transfer away + kept the rest ("He gave 6 away and kept the rest." /
        # "He spent 4 dollars and saved the rest.")
        kept_rows = [
            r for r in batches
            if r.kind == "away-kept-rest"
            and r.entity == entity
            and (not r.measure or r.measure == singular_m)
        ]
        if len(kept_rows) == 1:
            row = kept_rows[0]
            ask_v = ctx.query.get("verb", "")
            openings = [
                q for q in ctx.store.by_kind(Quantity)
                if q.entity == entity and q.measure == singular_m and q.is_state
                and q.provenance.sentence < row.provenance.sentence
            ]
            if len(openings) == 1 and openings[0].value >= row.value and (
                ctx.reg.word_in_category(ask_v, "retention_verb")
                or ctx.reg.word_in_category(ask_v, "savings_retention_verb")
                or ctx.reg.word_in_category(ask_v, "state")
            ):
                ctx.log.consumed_batch_keys.add(row.key())
                rem = evaluate(f"{openings[0].value} - {row.value}", {}, ctx.log, source="away-kept-rest")
                return Answer("number", rem, f"opening {openings[0].value} minus {row.value} given away")
        # Contrastive remainder ("4 are red and the other marbles are blue.")
        mq = ctx.query.get("measure_qualifier") or ""
        comp_rows = [
            r for r in batches
            if r.kind == "partition-other-complement" and r.measure == singular_m and r.attribute == mq
        ]
        if len(comp_rows) == 1 and mq:
            row = comp_rows[0]
            openings = [
                q for q in ctx.store.by_kind(Quantity)
                if q.entity == entity and q.measure == singular_m and not q.measure_qualifier
            ]
            if len(openings) == 1 and openings[0].value >= row.value:
                ctx.log.consumed_batch_keys.add(row.key())
                rem = evaluate(f"{openings[0].value} - {row.value}", {}, ctx.log, source="partition-other-complement")
                return Answer("number", rem, f"total {openings[0].value} minus {row.value} {row.marker}")
        direct_part_rows = [
            r for r in batches
            if r.kind == "partition-other-complement" and r.measure == singular_m and r.marker == mq
        ]
        if len(direct_part_rows) == 1 and mq:
            row = direct_part_rows[0]
            openings = [
                q for q in ctx.store.by_kind(Quantity)
                if q.entity == entity and q.measure == singular_m and not q.measure_qualifier
            ]
            if len(openings) == 1 and openings[0].value >= row.value:
                ctx.log.consumed_batch_keys.add(row.key())
                val = evaluate(f"{row.value}", {}, ctx.log, source="partition-direct-subset")
                return Answer("number", val, f"stated {row.value} {row.marker} of {entity!r}'s {singular_m!r}")
        from .stated_context import explicit_batch_amount
        amount = explicit_batch_amount(ctx)
        if amount is not None:
            return amount
        from .portion_remainder import has_shared_lot, individual_stock_view, relative_use
        if has_shared_lot(ctx.store):
            return relative_use(ctx)
        projection = individual_stock_view(ctx)
        if projection is not None:
            from dataclasses import replace
            view, rows = projection
            result = single_entity(replace(ctx, store=view))
            if result.committed:
                ctx.log.consumed_batch_keys.update(r.key() for r in rows)
            return result
        if (any(r.kind == "transfer-opening" for r in ctx.store.by_kind(BatchEvidence))
                and ctx.reg.word_in_category(ctx.query.get("verb", ""), "purchase")):
            from . import dispatch_consumer
            return dispatch_consumer("recipient-stock-reconstruction", ctx)
        if any(r.kind == "item-relation" for r in ctx.store.by_kind(BatchEvidence)):
            from .relative_item_total import consume as relative_inventory
            return relative_inventory(ctx)
        charges = [b for b in ctx.store.by_kind(BatchEvidence)
                   if b.kind in ("flat-tip", "flat-surcharge") and b.entity_ref == ctx.query_reference()]
        if (charges and ctx.reg.word_in_category(ctx.query.get("verb", ""), "spend_verb")
                and (measure == "currency" or ctx.reg.word_in_category(measure, "currency"))):
            from ..model import Expenditure
            from ..temporal import finite_source_agrees

            # Only sum independently stated payments by this payer. An offer
            # cannot supply a missing expenditure, even at a unique price.
            paid = [e for e in ctx.store.by_kind(Expenditure) if e.entity == entity]
            aux = ctx.match.slots.get("aux")
            if (len(charges) == len(paid) == 1 and aux
                    and any(ctx.reg.unit_in_category(u, "group_total_marker") for u in ctx.question.units)
                    and paid[0].complete and paid[0].value is not None and paid[0].basis in ("payment", "purchase")
                    and paid[0].measure == charges[0].measure and measure in ("currency", paid[0].measure)
                    and all(finite_source_agrees(ctx, row, aux.surface) for row in (*paid, *charges))
                    and not any(q.entity == entity and q.provenance.sentence != paid[0].provenance.sentence
                                and ctx.reg.word_in_category(q.verb, "spend_verb")
                                for q in ctx.store.by_kind(Quantity))):
                ctx.log.consumed_expenditure_keys.add(paid[0].key())
                ctx.log.consumed_batch_keys.add(charges[0].key())
                total = evaluate(f"{paid[0].value} + {charges[0].value}", {}, ctx.log, source="paid-plus-charge")
                return Answer("number", total, f"payment plus stated charge for {entity!r}")
        from dataclasses import replace
        from .batch_outcomes import ACQUIRED_BATCH_KINDS, consume
        if (all(r.kind in ACQUIRED_BATCH_KINDS
                for r in ctx.store.by_kind(BatchEvidence))
                and any(ctx.reg.word_in_category(ctx.query.get("verb", ""), category)
                        for category in ("possession_state", "batch_acquisition_verb"))):
            mode = "retained" if ctx.reg.word_in_category(ctx.query.get("verb", ""), "possession_state") else "acquired"
            return consume(replace(ctx, query={**ctx.query, "scope": "acquired", "item": measure, "mode": mode}))
        return consume(replace(ctx, query={**ctx.query, "item": measure, "mode": "selected"}))
    from ..purchase_totals import has_relative_purchase_prices, relative_purchase_total
    if (has_relative_purchase_prices(ctx.store)
            and ctx.reg.word_in_category(ctx.query.get("verb", ""), "spend_verb")
            and (measure == "currency" or ctx.reg.word_in_category(measure, "currency"))):
        return relative_purchase_total(ctx)
    if (ctx.reg.word_in_category(ctx.query.get("verb", ""), "spend_verb")
            and (measure == "currency" or ctx.reg.word_in_category(measure, "currency"))
            and any(u.sense() == "verb" and u.uid not in ctx.match.consumed
                    for u in ctx.question.units)):
        # A recognized main spending verb cannot stand in for an unread
        # activity complement or condition. Its target may be only a subset
        # of the purchases; summing the whole ledger would erase that scope.
        return Answer("decline", None, "the spending ask contains an unread activity or condition")
    from ..model import AccumulationWindow
    if ctx.store.by_kind(AccumulationWindow):
        from .earnings_account import earnings_account
        return earnings_account(ctx)
    # Structured work schedules can answer an ordinary named-currency ask.
    # Keep the existing event-total route when no such evidence is present.
    from dataclasses import replace
    from ..repeated_rates import has_rate_structure
    if (has_rate_structure(ctx.store)
            and ctx.reg.word_in_category(ctx.query.get("verb", ""), "wage_verb")
            and (measure == "currency" or ctx.reg.word_in_category(measure, "currency"))):
        from .rate_span import rate_span
        return rate_span(replace(ctx, query={**ctx.query, "measure": "currency"}))
    if ctx.query.get("other_entity"):
        return Answer(
            "decline",
            None,
            "a single-dimension ask must name exactly one entity",
        )
    if any(r.subject == entity and r.standard_span and r.offset_unit
           for r in ctx.store.by_kind(Relation)):
        from .stated_relations import compared_money
        return compared_money(ctx)
    from ..event_scope import unclaimed_rate_basis
    if unclaimed_rate_basis(ctx.query, ctx.question, ctx.match, ctx.reg):
        return Answer("decline", None, "an event total does not establish the requested rate basis")
    # a possessive-qualified subject ("Kennedy's house") resolves bare
    # ("house") the same as any other entity UNLESS a same-key VALUE
    # conflict forced facts.py to re-key it to "house[kennedy]". Two
    # asked-for lookups when `entity_owner` is bound (absent for every
    # ask that never matches a `possessed` slot — a no-op there):
    # the exact qualified key first (the conflict-split case), then
    # the bare key SCOPED to owner-compatible facts only — excluding
    # any Quantity whose OWN owner names a DIFFERENT possessor, so
    # "Kennedy's house has 5 rooms" can never answer a question about
    # Benedict's house just because the bare lemma never collided.
    owner = ctx.query.get("entity_owner")
    # increment 34's mirror of `owner`: an attribute-qualified subject
    # ("the coconut tree") resolves bare ("tree") the same way UNLESS a
    # same-key VALUE conflict forced facts.py to re-key it to
    # "tree[coconut]" — same two-lookup, owner-scoped-fallback shape,
    # gated on `qualifier` instead. An ask binds at most one of
    # `entity_owner`/`entity_qualifier` (each comes from a distinct ask
    # id), so the two never compete for the same query.
    qualifier = ctx.query.get("entity_qualifier")
    location_source_store = ctx.store
    if owner and ctx.query.get("require_entity_owner_evidence") == "true":
        # Scope every path, including exact-key and aggregate fallbacks, to
        # this owner. A generic per-container class rate proves nothing about
        # a possessed instance. Owner and attribute restrictions intersect;
        # they are not alternative lookups when both occur in the question.
        ctx = replace(ctx, store=FactStore(facts=[
            fact for fact in ctx.store.facts
            if (
                isinstance(fact, Quantity)
                and fact.owner == owner
                and (not qualifier or fact.qualifier == qualifier)
                and (
                    not ctx.query.get("measure_qualifier")
                    or fact.measure.split("[", 1)[0] != measure
                    or fact.measure_qualifier == ctx.query["measure_qualifier"]
                )
            ) or not isinstance(fact, (Quantity, GroupTotal))
        ]))
    # mining candidate qualified-measure-keys: the MEASURE-side mirror
    # of `qualifier` above, one field over — "how many GREEN apples
    # does Sam have?" resolves the bare measure ("apple") the same way
    # UNLESS a same-key VALUE conflict forced facts.py to re-key it to
    # "apple[green]" (increment 70). Read off the ask's OWN `item`
    # token's qualifier feature (bound only on ask ids that opt in via
    # `measure_qualifier: "{item.qualifier}"` — a no-op empty string
    # everywhere else), never the entity-level `entity_qualifier`.
    measure_qualifier = ctx.query.get("measure_qualifier")
    ask_verb = ctx.query.get("verb", "have")
    is_state_ask = ask_verb in ("have", "be") or ctx.reg.word_in_category(ask_verb, "state")
    holder = ctx.match.slots.get("who") if ctx.match else None
    if holder and (ctx.query.get("start_state") or ctx.reg.word_in_category(ask_verb, "membership_predicate")):
        if any(q.entity == entity and q.measure == measure and q.provenance.attribution
               and q.provenance.attribution.event_kind == "located-state"
               for q in ctx.store.by_kind(Quantity)):
            return Answer("decline", None, "a location alone does not establish opening stock or ownership")
    if holder and holder.sense() == "noun" and any(
        q.entity == entity and q.measure == measure and q.entity_number
        and q.entity_number != holder.features.get("number") for q in ctx.store.by_kind(Quantity)
    ):
        return Answer("decline", None, "the opening group and queried holder differ in number")
    measure_category = ctx.query.get("measure_category")
    if measure_category:
        singular = _resolve_category_measure(
            measure_category,
            ctx.store,
            ctx.reg,
            entities=[entity],
            verb=ask_verb,
            journal=ctx.log.journal,
        )
    elif ctx.query.get("dimension_measure"):
        singular = _resolve_dimension_measure(
            measure,
            ctx.store,
            ctx.reg,
            journal=ctx.log.journal,
            entities=[entity],
        )
    else:
        singular = _resolve_measure(
            measure, ctx.store, ctx.reg, journal=ctx.log.journal,
            entity=entity, event_verb=None if is_state_ask else ask_verb,
        )
    if singular is None:
        return Answer("decline", None,
                      f"measure {measure!r} is ambiguous across the facts")
    # A planned change is available to an explicit projection. An ordinary
    # recall or balance cannot silently treat it as an accomplished event.
    aux = ctx.match.slots.get("aux") if ctx.match else None
    if any(
        q.provenance.modal and not q.provenance.assumption
        and q.entity == entity and q.measure == singular
        and (is_state_ask or q.verb == ask_verb)
        and (q.provenance.temporal_perspective != FUTURE
             or aux is None or not ctx.reg.unit_in_category(aux, "future_modal"))
        for q in ctx.store.by_kind(Quantity)
    ):
        return Answer("decline", None, "a modal quantity requires a compatible projection")
    if measure_qualifier and any(
        q.entity == entity and q.measure_qualifier == singular
        and ctx.reg.partitive_applies_to(q.measure.split("[", 1)[0], singular)
        for q in ctx.store.by_kind(Quantity)
    ):
        # A count of grouped/substance units is not a sized attribute subset.
        # The bare total cannot answer a qualified subset ask while the only
        # breakdown is stated in another unit (pairs versus items, for
        # example). That needs an explicit conversion and partition proof.
        return Answer("decline", None, "a qualified subset needs item-level evidence, not an unconverted partitive count")
    req_unit = ctx.query.get("req_unit")
    if not _check_req_unit(req_unit, singular, ctx.store, ctx.reg, journal=ctx.log.journal):
        return Answer(
            "decline", None,
            f"asked unit {req_unit!r} does not match resolved measure {singular!r}",
        )
    measure_substance = ctx.query.get("measure_substance")
    if measure_substance:
        from ..dimensions import conversion_factor
        from ..model import RegionEvidence

        direct_sub_qs = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == entity and q.measure == singular and q.measure_qualifier == measure_substance
        ]
        if not direct_sub_qs and not ctx.query.get("start_state"):
            # Substance-scoped RegionEvidence conversion ("Tom has 3 feet of
            # rope. How many inches of rope does Tom have?"). Require a single
            # opening observation for that substance with no cuts/removals.
            mat_regions = [
                r for r in ctx.store.by_kind(RegionEvidence)
                if r.material == measure_substance
            ]
            if (
                is_state_ask
                and len(mat_regions) == 1
                and mat_regions[0].stage == "opening"
                and mat_regions[0].entity == entity
                and not any(
                    q.entity == entity and q.measure_qualifier == measure_substance
                    for q in ctx.store.by_kind(Quantity)
                )
            ):
                row = mat_regions[0]
                from ..temporal import finite_source_agrees

                perspective = ctx.query.get("evidence_temporal_perspective")
                if perspective and not finite_source_agrees(ctx, row, perspective):
                    return Answer("decline", None, "the measured resource has a different time")
                if row.unit != singular:
                    factor = conversion_factor(ctx.reg, row.unit, singular)
                    if factor is not None:
                        converted = evaluate(
                            f"{row.value} * {factor}", {}, ctx.log, source="region-unit-convert"
                        )
                        ctx.log.consumed_component_keys.add(row.key())
                        from ..calculations.results import assumptions
                        return Answer(
                            "number",
                            converted,
                            f"converted {row.value} {row.unit!r} of {measure_substance!r} -> {singular!r}",
                            assumptions=assumptions(ctx, "unit", row.unit, singular),
                        )
            # Substance-scoped Quantity unit conversion ("Tom bought 2 pounds
            # of sugar. How many ounces of sugar did Tom buy?").
            sub_qs = [
                q for q in ctx.store.by_kind(Quantity)
                if q.entity == entity
                and q.measure_qualifier == measure_substance
                and (is_state_ask or (not q.is_state and q.verb == ask_verb))
            ]
            sub_units = sorted({q.measure for q in sub_qs})
            if len(sub_units) == 1 and sub_units[0] != singular:
                src_unit = sub_units[0]
                factor = conversion_factor(ctx.reg, src_unit, singular)
                if factor is not None:
                    sub_store = FactStore(facts=sub_qs)
                    src_total = (
                        _entity_total(sub_store, ctx.reg, entity, src_unit, ctx.log)
                        if is_state_ask
                        else _verb_total(sub_store, entity, src_unit, ask_verb, ctx.log)
                    )
                    if src_total is not None:
                        converted = evaluate(
                            f"{src_total} * {factor}", {}, ctx.log, source="substance-unit-convert"
                        )
                        from ..calculations.results import assumptions
                        return Answer(
                            "number",
                            converted,
                            f"converted {src_total} {src_unit!r} of {measure_substance!r} -> {singular!r}",
                            assumptions=assumptions(ctx, "unit", src_unit, singular),
                        )
        guard = _measure_substance_guard(
            ctx.store, singular, measure_substance, entities=[entity]
        )
        if guard is not None:
            return guard
    # distributive-container consumer — the single-entity mirror of the
    # unique-entity GroupTotal branch below (line ~1548). A `GroupTotal`
    # for this SAME measure is a distributive WHOLE ("150 shelves, each with
    # 15 books" -> saturate's book=2250). When the NAMED entity is itself a
    # counted container ("there were 150 shelves" -> a Quantity whose MEASURE
    # is this entity) that also HOLDS the asked measure directly ("each shelf
    # had 15 books"), its own Quantity is the PER-CONTAINER RATE, and the ask
    # ("how many books were on the shelves") wants the WHOLE — the GroupTotal
    # is exactly it. Commit it. This is SAFE ONLY because the group total is
    # now trustworthy: saturate's distributive-container-total synth was
    # tightened (learn.py provenance.distributive gate) so a SPECIFIC
    # instance's count ("bucket B has 30", "the first warehouse has 400") no
    # longer masquerades as a per-container rate — those garbage totals are
    # gone, so preferring the total no longer risks committing one. Stays
    # TIGHT: fires ONLY on the container signature, so a named holder whose
    # fold is genuinely correct and merely coexists with an unrelated
    # document total ("Tom has 15 books" + a stated total) is untouched —
    # `tom` is not a counted measure. Two rival totals stay a decline.
    matching_totals = [
        gt for gt in ctx.store.by_kind(GroupTotal)
        if gt.members is None and not gt.restricted and gt.measure == singular and (gt.scope is None or gt.scope == entity)
    ]
    if matching_totals and not measure_qualifier:
        # the held Quantity must genuinely STATE a per-container rate
        # (saturate's `_distributive_rate_source`, the same gate the two
        # container synths use): 'The second chapter is 36 pages long'
        # holds the identical (entity, measure) shape as 'each shelf had
        # 15 books' but states ONE instance's count, and reading it as a
        # rate committed a stated whole-total to an ask about one member
        # ('...how many pages are in the FIRST chapter?' answered 67).
        from ..saturate import _distributive_rate_source

        holds_rate = any(
            q.entity == entity and q.measure == singular
            and _distributive_rate_source(q)
            for q in ctx.store.by_kind(Quantity)
        )
        entity_is_counted = any(
            q.measure == entity for q in ctx.store.by_kind(Quantity)
        )
        if holds_rate and entity_is_counted:
            if len(matching_totals) == 1:
                total = evaluate(
                    f"{matching_totals[0].value}", {}, ctx.log, source="group-total"
                )
                return Answer(
                    "number", total,
                    f"group total of {singular!r} over the counted {entity!r} containers",
                )
            return Answer(
                "decline", None,
                f"{entity!r} holds a per-container rate of {singular!r} but "
                "several rival group totals exist — cannot tell which whole is meant",
            )
    owner_store = ctx.store
    if owner:
        require_owner_evidence = (
            ctx.query.get("require_entity_owner_evidence") == "true"
        )
        owner_store = FactStore(facts=[
            q
            for q in ctx.store.by_kind(Quantity)
            if q.owner == owner or (q.owner is None and not require_owner_evidence)
        ])
    qualifier_store = ctx.store
    if qualifier:
        qualifier_store = FactStore(facts=[
            q for q in ctx.store.by_kind(Quantity)
            if q.qualifier is None or q.qualifier == qualifier
        ])
    def qualified_total(*, invert_events=False):
        # Guarded exact unit+substance partitive queries ("how many cups of
        # flour does Mary have left?"): require exact (entity, unit, substance)
        # evidence with zero bare-measure fallback and zero rival units for
        # the same substance, so unconverted unit mixes always decline.
        if ctx.query.get("exact_unit_substance") == "true":
            matching = [
                q for q in ctx.store.by_kind(Quantity)
                if q.entity == entity
                and q.measure == singular
                and q.measure_qualifier == measure_qualifier
            ]
            rival_units = {
                q.measure for q in ctx.store.by_kind(Quantity)
                if q.entity == entity
                and q.measure_qualifier == measure_qualifier
                and q.measure != singular
            }
            if not matching or rival_units:
                return Answer(
                    "decline",
                    None,
                    "partitive unit query requires exact unit+substance evidence with no rival units",
                )
            unit_store = FactStore(facts=matching)
            total = _entity_total(
                unit_store, ctx.reg, entity, singular, ctx.log, invert_events=invert_events
            )
            return (
                Answer("number", total, f"exact partitive total of {singular!r} of {measure_qualifier!r}")
                if total is not None
                else Answer("decline", None, "partitive unit query has no resolvable total")
            )
        # An explicit ask modifier is a constraint, never its own evidence.
        # Share the comparison projection, including bare-extra-event safety.
        from ..reference_identity import ReferenceIdentity
        from ..totals import _item_evidence
        raw = ctx.query.get("evidence_entity_reference")
        reference = ReferenceIdentity.from_dict(raw) if raw else ReferenceIdentity(entity)
        projected = _item_evidence(ctx.store, reference, singular, ask_verb,
                                   measure_qualifier, (reference,), ctx.reg, ctx.log)
        if projected is None:
            # Partition fallback: if a unique positive PartitionQuantity names
            # this exact (collection, attribute) and `entity` is the unique
            # holder of that collection in the store, return the partition count.
            if is_state_ask and measure_qualifier:
                from ..model import PartitionQuantity
                parts = [
                    p for p in ctx.store.by_kind(PartitionQuantity)
                    if p.collection == singular and p.attribute == measure_qualifier and p.polarity
                ]
                holders = {
                    q.entity for q in ctx.store.by_kind(Quantity)
                    if q.measure == singular and not q.measure_qualifier
                }
                if len(parts) == 1 and holders == {entity}:
                    val = evaluate(f"{parts[0].value}", {}, ctx.log, source="partition-subset")
                    return Answer("number", val, f"partition subset {measure_qualifier!r} of {singular!r}")
                if ctx.reg.word_in_category(measure_qualifier, "good_item_quality_adjective"):
                    from .partition_complement import partition_complement
                    comp_ans = partition_complement(replace(ctx, query={
                        **ctx.query,
                        "item": singular,
                        "entity": entity,
                        "quality": measure_qualifier,
                        "complement_category": "item_defect_or_spoilage_attribute",
                        "negated": "true",
                    }))
                    if comp_ans.committed:
                        return comp_ans
            return Answer("decline", None, "qualified item needs compatible subset evidence")
        evidence, _, selected_measure = projected
        total = (_entity_total(evidence, ctx.reg, reference.head, selected_measure, ctx.log,
                               invert_events=invert_events) if is_state_ask else
                 _verb_total(evidence, reference.head, selected_measure, ask_verb, ctx.log))
        return Answer("number", total, "total from identified item subset") if total is not None else Answer(
            "decline", None, "qualified item has no complete compatible total")

    if not is_state_ask:
        if measure_qualifier:
            return qualified_total()
        # An EVENT ask ("how many apples did Mary EAT?") sums only that
        # verb's own event quantities — a holdings fold answering an
        # eat-question with a buy-total is a category error (the
        # question's verb is part of the query, difg playbook lesson).
        # Keep exactly the events selected after identity and time scoping.
        events = []
        total = (
            _verb_total(ctx.store, f"{entity}[{owner}]", singular, ask_verb, ctx.log, evidence=events)
            if owner else None
        )
        if total is None and qualifier:
            total = _verb_total(ctx.store, f"{entity}[{qualifier}]", singular, ask_verb, ctx.log, evidence=events)
        if total is None:
            scoped = (
                owner_store if owner
                else qualifier_store if qualifier
                else ctx.store
            )
            total = _verb_total(scoped, entity, singular, ask_verb, ctx.log, evidence=events)
        is_duration_ask = ctx.reg.word_in_category(singular, "duration_measure")
        has_rate_duration = (
            is_duration_ask
            and ctx.reg.word_in_category(ask_verb, "spend_verb")
            and _has_unaccounted_rate_duration(ctx.store, ctx.reg, entity)
        )
        if total is not None and not has_rate_duration:
            from .event_period_total import event_total_answer
            return event_total_answer(
                total, f"Σ {ask_verb!r} events of {entity!r}/{singular!r}",
                events,
            )
        # "how much did X pay/spend?" over priced purchases ("3 toys at
        # $10 each") is a DERIVED total, not a literal 'pay'/'spend'
        # event — gated to money asks over spend-family verbs only.
        is_currency_ask = singular == "currency" or ctx.reg.word_in_category(singular, "currency")
        if is_currency_ask and ctx.reg.word_in_category(ask_verb, "spend_verb"):
            total = _purchase_total(
                ctx.store, ctx.reg, entity, ctx.log, currency=req_unit or measure,
            )
            if total is not None:
                from ..answer import AnswerProof, ProofStep, SemanticNode
                from ..model import Discount, Price
                proof = None
                if discounts := ctx.store.by_kind(Discount):
                    purchases = [q for q in ctx.store.by_kind(Quantity)
                                 if q.entity == entity and ctx.reg.word_in_category(q.verb, "purchase")]
                    prices = [p for p in ctx.store.by_kind(Price) if any(q.measure == p.item for q in purchases)]
                    node = SemanticNode("purchase-total", (("buyer", entity), ("value", total)))
                    proof = AnswerProof(node, (ProofStep(
                        "discounted-total", node, tuple([*purchases, *prices, *discounts]),
                    ),))
                return Answer(
                    "number", total, f"Σ price × qty over {entity!r}'s purchases", proof=proof
                )
        # Generic acquisition summary ("Tom earned 500 dollars and received a
        # 50 dollar bonus. How many dollars did Tom get?") when the entity has
        # purely positive acquisition events of the requested measure and no
        # state/loss conflicts.
        if (
            not has_rate_duration
            and ctx.reg.word_in_category(ask_verb, "general_acquisition_ask_verb")
        ):
            scoped_acq = owner_store if owner else qualifier_store if qualifier else ctx.store
            ent_qs = [
                q for q in scoped_acq.by_kind(Quantity)
                if q.entity == entity
                and q.measure == singular
                and not q.measure_qualifier
                and not q.provenance.modal
                and not q.provenance.assumption
            ]
            if (
                len(ent_qs) >= 2
                and all(not q.is_state and ctx.reg.word_in_category(q.verb, "acquire") for q in ent_qs)
                and len({q.verb for q in ent_qs}) >= 2
            ):
                acq_total = evaluate(
                    " + ".join(str(q.value) for q in ent_qs),
                    {},
                    ctx.log,
                    source="acquisition-total",
                )
                return Answer(
                    "number", acq_total, f"Σ acquisition events of {entity!r}/{singular!r}"
                )
        # "how much money does WHO make/earn?" over priced sales ("5
        # cakes at $3 each") is likewise a DERIVED total — gated to the
        # narrow wage_verb category (packs/core-english/categories/core.yaml)
        # so an unrelated 'how much did Mary buy' never reaches here;
        # sell-side mirror of the spend_verb branch above (increment
        # 10's purchase-total, sales-revenue-asks candidate).
        if is_currency_ask and ctx.reg.word_in_category(ask_verb, "wage_verb"):
            total = _revenue_total(ctx.store, ctx.reg, entity, ctx.log)
            if total is not None:
                return Answer(
                    "number", total, f"Σ price × qty over {entity!r}'s sales"
                )
        # superordinate-totality fallback (mining candidate subtype-
        # total-asks), verb-scoped sibling of the state-ask fallback
        # below: "James buys twice as many toy soldiers as toy cars...
        # how many total toys does he buy?" — see `_superordinate_
        # total`'s own docstring for the guard.
        total = _superordinate_total(ctx.store, ctx.reg, entity, singular, ctx.log, verb=ask_verb)
        if total is not None:
            return Answer(
                "number", total, f"Σ {ask_verb!r} subtype events of {entity!r}/{singular!r}"
            )
        # Cross-sentence rate × duration fallback for explicit-unit asks
        # ("Tom earns 8 dollars per hour. He works 3 hours. How many dollars
        # does Tom earn?"). Bare "how much" asks (measure == "currency")
        # remain exclusively owned by ask/earn-span.
        if measure != "currency":
            from ..model import Rate
            matching_rates = [
                r for r in ctx.store.by_kind(Rate)
                if r.entity == entity
                and (r.measure == singular or (is_currency_ask and ctx.reg.word_in_category(r.measure, "currency")))
                and (
                    r.verb == ask_verb
                    or (
                        ctx.reg.word_in_category(ask_verb, "wage_verb")
                        and ctx.reg.word_in_category(r.verb, "wage_verb")
                    )
                )
            ]
            if len(matching_rates) == 1:
                from .rate_span import rate_span
                rate_ans = rate_span(replace(ctx, query={**ctx.query, "measure": matching_rates[0].measure}))
                if rate_ans.committed:
                    return rate_ans
        # Dimensional & currency unit conversion fallback ("Tom studied for 2
        # hours -> minutes", "Tom ran 2 kilometers -> meters").
        from ..dimensions import conversion_factor

        _UNIT_FAMILIES = (
            "duration_measure",
            "length_measure",
            "mass_measure",
            "volume_measure",
            "power_measure",
            "data_storage_unit",
            "area_unit",
            "frequency_measure",
            "voltage_measure",
            "current_measure",
            "pressure_measure",
            "energy_measure",
            "resistance_measure",
            "currency_measure",
            "currency_unit",
        )
        target_families = [
            fam for fam in _UNIT_FAMILIES if ctx.reg.word_in_category(singular, fam)
        ]
        if target_families and not has_rate_duration and not ctx.reg.word_in_category(singular, "small_change_coin"):
            scoped = owner_store if owner else qualifier_store if qualifier else ctx.store
            family_qs = [
                q for q in scoped.by_kind(Quantity)
                if q.entity == entity
                and q.verb == ask_verb
                and not q.is_state
                and not q.measure_qualifier
                and any(
                    ctx.reg.word_in_category(q.measure, fam, sub_sense=q.measure_sub_sense)
                    for fam in target_families
                )
            ]
            attested_units = sorted({q.measure for q in family_qs})
            if len(attested_units) == 1 and attested_units[0] != singular:
                src_unit = attested_units[0]
                sub_senses = {q.measure_sub_sense for q in family_qs}
                if len(sub_senses) == 1:
                    sub_sense = next(iter(sub_senses))
                    factor = conversion_factor(
                        ctx.reg, src_unit, singular,
                        from_sub_sense=sub_sense, strict_sub_sense=True,
                    )
                    if factor is not None:
                        requested_tp = ctx.query.get("evidence_temporal_perspective")
                        if requested_tp:
                            from ..temporal import finite_source_agrees
                            if not all(finite_source_agrees(ctx, q, requested_tp) for q in family_qs):
                                return Answer("decline", None, "the count does not establish the requested time or modality")
                        src_total = _verb_total(scoped, entity, src_unit, ask_verb, ctx.log)
                        if src_total is not None:
                            converted = evaluate(f"{src_total} * {factor}", {}, ctx.log, source="unit-convert-event")
                            from ..calculations.results import assumptions
                            return Answer(
                                "number", converted,
                                f"converted {src_total} {src_unit!r} -> {singular!r} for {entity!r}/{ask_verb!r}",
                                assumptions=assumptions(ctx, "unit", src_unit, singular),
                            )
        # Partitive group-size expansion ("Tom bought 3 pairs of shoes. How many
        # shoes did Tom buy?" -> 3 * 2 = 6).
        scoped_grp = owner_store if owner else qualifier_store if qualifier else ctx.store
        grp_qs = [
            q for q in scoped_grp.by_kind(Quantity)
            if q.entity == entity
            and not q.is_state
            and q.verb == ask_verb
            and q.measure_qualifier == singular
            and ctx.reg.attribute_value(q.measure, "unit_group_size") is not None
        ]
        grp_units = sorted({q.measure for q in grp_qs})
        if len(grp_units) == 1:
            g_unit = grp_units[0]
            g_size = ctx.reg.attribute_value(g_unit, "unit_group_size")
            if g_size is not None:
                g_total = _verb_total(FactStore(facts=grp_qs), entity, g_unit, ask_verb, ctx.log)
                if g_total is not None:
                    expanded = evaluate(f"{g_total} * {g_size}", {}, ctx.log, source="partitive-group-size")
                    return Answer(
                        "number", expanded,
                        f"expanded {g_total} {g_unit!r} of {singular!r} (* {g_size})",
                    )
        # Motion hypernym distance aggregation ("Tom ran 4 miles and walked 10
        # miles. How many miles did Tom travel?").
        if (
            ctx.reg.word_in_category(ask_verb, "motion_hypernym_verb")
            and ctx.reg.word_in_category(singular, "length_measure")
        ):
            scoped = owner_store if owner else qualifier_store if qualifier else ctx.store
            motion_qs = [
                q for q in scoped.by_kind(Quantity)
                if q.entity == entity
                and q.measure == singular
                and not q.is_state
                and not q.provenance.modal
                and not q.provenance.assumption
                and ctx.reg.word_in_category(q.verb, "motion")
            ]
            other_units = {
                q.measure for q in scoped.by_kind(Quantity)
                if q.entity == entity
                and q.measure != singular
                and not q.is_state
                and ctx.reg.word_in_category(q.verb, "motion")
                and ctx.reg.word_in_category(q.measure, "length_measure")
            }
            if motion_qs and not other_units:
                total = evaluate(" + ".join(str(q.value) for q in motion_qs), {}, ctx.log, source="motion-hypernym-distance")
                return Answer(
                    "number", total, f"Σ motion distance events of {entity!r} in {singular!r}"
                )
        if (q_decline := _qualified_quantity_decline(ctx, entity, singular, ask_verb=ask_verb)) is not None:
            return q_decline
        return Answer(
            "decline", None,
            f"no {ask_verb!r} events known for {entity!r}/{singular!r}",
        )
    # START STATE (opt-in, bound only by the start-state asks —
    # rules/start-state.yaml): the question asks what the entity held BEFORE
    # the narrated events, so the fold UNDOES them instead of applying them.
    # Unset for every other ask, which therefore folds byte-identically (the
    # `place_fallback_entity` precedent: a shared consumer widened for one
    # caller via a defaulted-off parameter, never globally).
    invert = ctx.query.get("start_state") == "true"
    if invert:
        # An explicit initial observation precedes the changes that would
        # otherwise have to be inverted against a closing anchor.
        from .stated import decline, select, stated, unscoped
        openings = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == entity and q.measure == singular
            and ctx.reg.word_in_category(q.verb, "initial_state_verb")
        ]
        # A named scale change applied to an earlier observed holding
        # does not turn that holding into a closing balance to invert.
        ledger = [q for q in ctx.store.by_kind(Quantity)
                  if q.entity_ref == ctx.query_reference() and q.measure == singular]
        changes = [q for q in ledger if not q.is_state]
        if not openings and changes and all(q.metric for q in changes):
            position = ctx.log.narrative_position
            first_change = min(map(position, changes))
            openings = [q for q in ledger if q.is_state and position(q) < first_change]
        if not openings and len([q for q in ledger if q.is_state]) == 1:
            # An opening observation remains readable when a later change
            # has no known magnitude. Never undo it against that opening.
            from ..model import Predication
            from ..totals import _unmeasured_change
            anchor = next(q for q in ledger if q.is_state)
            later = changes + [p for p in ctx.store.by_kind(Predication)
                               if (p.subject_ref == anchor.entity_ref or p.transfer_recipient == anchor.entity)
                               and p.may_affect(singular)
                               and _unmeasured_change(p, ctx.store, ctx.reg)]
            if (later and not ctx.log.clause_order and not ctx.log.event_times
                    and not anchor.time and all(not getattr(f, "time", None)
                    and f.provenance.sentence > anchor.provenance.sentence for f in later)):
                openings = [anchor]
        if openings:
            row = select(ctx, openings, "opening")
            if (not row or unscoped(ctx)
                    or (row.measure_qualifier or "") != (measure_qualifier or "")):
                return decline("an initial holding needs one explicitly scoped opening")
            return stated(ctx, row, row.value, "opening", unit=row.measure)
    if invert and measure_qualifier:
        # A qualified current anchor does not prove that a differently
        # qualified event is outside its history. "new toy cars" currently
        # carries only the nearest scalar qualifier while an ask about "toy
        # cars" carries another; silently dropping the purchase would return
        # the current 40 for "how many ... originally?" instead of undoing it.
        # Conversely, blindly folding every differently qualified event would
        # mix genuinely disjoint variants such as red and green. Until modifier
        # nesting is represented losslessly, either choice is a guess.
        #
        # State facts are harmless sibling anchors and remain eligible for the
        # existing exact-qualified lookup. Only a same-holder, same-base-measure
        # EVENT with a different explicit qualifier makes the start history
        # ambiguous. This applies to every declarative start-state ask, not to a
        # rule id or an English-word exception.
        ambiguous_events = [
            q
            for q in ctx.store.by_kind(Quantity)
            if q.entity == entity
            and q.measure == singular
            and q.measure_qualifier not in (None, measure_qualifier)
            and not ctx.reg.word_in_category(q.verb, "state")
        ]
        if ambiguous_events:
            return Answer(
                "decline",
                None,
                "qualified start state has differently qualified events; "
                "modifier scope is ambiguous",
            )
    if measure_qualifier:
        return qualified_total(invert_events=invert)
    total = (
        _entity_total(ctx.store, ctx.reg, f"{entity}[{owner}]", singular, ctx.log, invert_events=invert)
        if owner else None
    )
    if total is None and qualifier:
        total = _entity_total(ctx.store, ctx.reg, f"{entity}[{qualifier}]", singular, ctx.log, invert_events=invert)
    if total is None:
        scoped = (
            owner_store if owner
            else qualifier_store if qualifier
            else ctx.store
        )
        total = _entity_total(scoped, ctx.reg, entity, singular, ctx.log, invert_events=invert)
    if total is None and ctx.query.get("sum_measure_variants") and not measure_qualifier:
        # gap (c), mining candidate qualified-measure-keys: "Sam has 30
        # red balls. Sam has 36 green balls. How many balls does Sam
        # have?" — no bare 'ball' fact exists (facts.py's admit-time
        # qualifier split already re-keyed both into
        # 'ball[red]'/'ball[green]'), so every lookup above comes back
        # empty. Opt-in per ask id (never a blanket widening of this
        # consumer) and only for a BARE ask (`not measure_qualifier`):
        # a question naming one SPECIFIC variant must never silently
        # roll up every colour instead.
        variant_store = (
            owner_store
            if owner
            else qualifier_store
            if qualifier
            else ctx.store
        )
        total = _qualified_variant_total(
            variant_store, ctx.reg, entity, singular, ctx.log
        )
    fallback_entity = ctx.query.get("place_fallback_entity")
    # `not invert` mirrors the superordinate fallback below, and it is a
    # MECHANISM rather than a note because the failure is silent: this branch
    # calls `_entity_total` WITHOUT `invert_events`, so under a start-state
    # ask it would answer the fallback entity's CURRENT total while wearing
    # that ask's name — the same defect `sum_measure_variants` is opted out
    # of in rules/start-state.yaml. It is unreachable today (only
    # ask/how-many-in-place binds `place_fallback_entity`, and it sets no
    # `start_state`), and that is exactly why it needed pinning: the next
    # in-place start-state ask to bind the field would ship a confident-wrong
    # with nothing to stop it. Prose does not enforce.
    if total is None and fallback_entity and not invert:
        # decline-safe fallback (mining candidate complement-labeled-
        # subsets), bound ONLY by ask/how-many-in-place — the HANDOFF
        # opt-in-parameter discipline for widening a shared consumer
        # (mirrors the pre-existing `exclude_entity: world` precedent
        # on ask/how-many-there-combined: the fallback entity is pack
        # DATA carried through the query, never a hardcoded "world"
        # string literal in this Python consumer). The named PLACE
        # holds NO facts of the asked measure at all (e.g. a bare
        # existential collection scene-held on `world`, introduced by
        # a leading place PP that never actually bound to the named
        # place). Answer from `fallback_entity` ONLY when it is the
        # SOLE holder of the measure anywhere in the document — never
        # merely "some other single holder exists" (that would risk a
        # confident wrong whenever an unrelated entity happens to be
        # the only other holder, e.g. "Tom's STORE has 20 candies...
        # how many are in the BOX?"). Every OTHER single-entity ask (a
        # NAMED individual like "how many toys does Tom have") never
        # binds this query field, so it can only ever CONVERT a
        # decline into a commit for the in-place ask, never move an
        # already-committed answer or reach for an unrelated entity.
        holders = {q.entity for q in ctx.store.by_kind(Quantity) if q.measure == singular}
        if holders == {fallback_entity}:
            total = _entity_total(ctx.store, ctx.reg, fallback_entity, singular, ctx.log)
    if total is None and not invert:
        # superordinate-totality fallback (mining candidate subtype-
        # total-asks): the asked measure has ZERO facts of its own but
        # every measure this entity holds is a pack-declared subtype of
        # it — see `_superordinate_total`'s own docstring for the guard.
        #
        # NOT taken for a START-STATE ask: this helper sums subtype
        # holdings and knows nothing of `invert_events`, so it would
        # return a confidently UN-inverted total under a question asking
        # for the start. Declining is the safe half of that trade, and is
        # the same call made for `sum_measure_variants` in
        # rules/start-state.yaml. Threading the inversion through here
        # first is what it would take to widen this.
        total = _superordinate_total(ctx.store, ctx.reg, entity, singular, ctx.log)
    # A subject-owned location ask has two established fact
    # representations. Newer location-aware premises key quantities to the
    # owned place and reach the primary fold above. Older locative holding
    # premises key them to the grammatical subject while preserving the PP
    # only as sentence structure. One ask opts into this fallback explicitly:
    # it is reached only when the exact owner-qualified place has no usable
    # total, so real place evidence always wins and holdings elsewhere are
    # never added to it.
    holder_fallback = ctx.query.get("owned_place_holder_fallback")
    if (total is None and holder_fallback and not invert
            and not qualifier and not measure_qualifier):
        from ..event_scope import shared_place
        if not shared_place(ctx.query, ctx.question, ctx.question.units.index(ctx.match.slots["prep"]),
                            ctx.premises, location_source_store, ctx.reg, ctx.log):
            return Answer("decline", None, "no count links this holder to the requested place")
        total = _entity_total(
            location_source_store, ctx.reg, holder_fallback, singular, ctx.log
        )
        if (
            total is None
            and ctx.query.get("sum_measure_variants")
            and not measure_qualifier
        ):
            total = _qualified_variant_total(
                location_source_store, ctx.reg, holder_fallback, singular, ctx.log
            )
        if total is None:
            total = _superordinate_total(
                location_source_store, ctx.reg, holder_fallback, singular, ctx.log
            )
    if total is None and not invert and not measure_qualifier:
        # State-ask dimensional & currency unit conversion ("Tom has 200 cents ->
        # dollars", "Tom has 2 dollars -> cents", "Tom has 3 feet -> inches").
        from ..dimensions import conversion_factor

        _STATE_UNIT_FAMILIES = (
            "duration_measure",
            "length_measure",
            "mass_measure",
            "volume_measure",
            "power_measure",
            "data_storage_unit",
            "area_unit",
            "frequency_measure",
            "voltage_measure",
            "current_measure",
            "pressure_measure",
            "energy_measure",
            "resistance_measure",
            "currency_measure",
            "currency_unit",
        )
        state_target_families = [
            fam for fam in _STATE_UNIT_FAMILIES if ctx.reg.word_in_category(singular, fam)
        ]
        scoped_conv = owner_store if owner else qualifier_store if qualifier else ctx.store
        if state_target_families and not ctx.reg.word_in_category(singular, "small_change_coin"):
            fam_qs = [
                q for q in scoped_conv.by_kind(Quantity)
                if q.entity == entity
                and not q.measure_qualifier
                and any(
                    ctx.reg.word_in_category(q.measure, fam, sub_sense=q.measure_sub_sense)
                    for fam in state_target_families
                )
            ]
            fam_units = sorted({q.measure for q in fam_qs})
            if len(fam_units) == 1 and fam_units[0] != singular:
                src_unit = fam_units[0]
                sub_senses = {q.measure_sub_sense for q in fam_qs}
                if len(sub_senses) == 1:
                    sub_sense = next(iter(sub_senses))
                    factor = conversion_factor(
                        ctx.reg, src_unit, singular,
                        from_sub_sense=sub_sense, strict_sub_sense=True,
                    )
                    if factor is not None:
                        requested_tp = ctx.query.get("evidence_temporal_perspective")
                        if requested_tp:
                            from ..temporal import finite_source_agrees
                            if not all(finite_source_agrees(ctx, q, requested_tp) for q in fam_qs):
                                return Answer("decline", None, "the count does not establish the requested time or modality")
                        src_total = _entity_total(scoped_conv, ctx.reg, entity, src_unit, ctx.log)
                        if src_total is not None:
                            converted = evaluate(f"{src_total} * {factor}", {}, ctx.log, source="unit-convert-state")
                            from ..calculations.results import assumptions
                            return Answer(
                                "number", converted,
                                f"converted {src_total} {src_unit!r} -> {singular!r} for {entity!r}",
                                assumptions=assumptions(ctx, "unit", src_unit, singular),
                            )
        # State-ask partitive group-size expansion ("Tom has 3 pairs of shoes -> 6 shoes").
        grp_qs = [
            q for q in scoped_conv.by_kind(Quantity)
            if q.entity == entity
            and q.measure_qualifier == singular
            and ctx.reg.attribute_value(q.measure, "unit_group_size") is not None
        ]
        grp_units = sorted({q.measure for q in grp_qs})
        if len(grp_units) == 1:
            g_unit = grp_units[0]
            g_size = ctx.reg.attribute_value(g_unit, "unit_group_size")
            if g_size is not None:
                g_total = _entity_total(FactStore(facts=grp_qs), ctx.reg, entity, g_unit, ctx.log)
                if g_total is not None:
                    expanded = evaluate(f"{g_total} * {g_size}", {}, ctx.log, source="partitive-group-size-state")
                    return Answer(
                        "number", expanded,
                        f"expanded {g_total} {g_unit!r} of {singular!r} (* {g_size})",
                    )
    if total is None:
        if (q_decline := _qualified_quantity_decline(ctx, entity, singular)) is not None:
            return q_decline
        return Answer(
            "decline", None,
            f"no quantity known for {entity!r} of {singular!r} (ask {ctx.ask.id})",
        )
    # container-contents + loose composition ("Beth has 4 packs of crayons.
    # Each pack has 10 crayons. She also has 6 extra crayons. How many crayons
    # altogether?" -> 4*10 + 6 = 46). The fold above gave the holder's LOOSE
    # amount of the measure; if the holder ALSO owns containers whose contents
    # are exactly a synthesized GroupTotal for this measure, that whole is a
    # DISJOINT part the loose fold missed — add it. TIGHT on two counts: the
    # group total must equal THIS holder's own container-count times the
    # per-container rate (G == N*r), which both attributes the holder-less
    # total to this holder and confirms it is the containers' contents; and it
    # never fires when the loose fold already equals the whole (G == total),
    # so a fold that already absorbed the container contents (via
    # synth/container-contents, when the holder held no loose amount) is not
    # double-counted. Only the container-contents family reaches here.
    # DELIBERATELY NOT gated on `invert` — the composition is ALREADY correct
    # for a start-state ask, and gating it here was a confident-wrong I had to
    # revert: a GroupTotal is a STATE (an anchor), and the inversion only ever
    # negates EVENTS, so "Beth has 4 packs of 10 crayons. Beth ate 6 and had 6
    # left. How many did she have in the beginning?" composes 40 + 12 = 52,
    # which is right. Dropping the packs answered 12. Not every path needs the
    # opt-out — only those that fold events without knowing about it.
    group_totals = [
        gt for gt in ctx.store.by_kind(GroupTotal)
        if gt.members is None and not gt.restricted and gt.measure == singular and (gt.scope is None or gt.scope == entity)
    ]
    from ..collection_extent import supplement_to_group
    if len(group_totals) == 1 and (abs(group_totals[0].value - total) > 1e-9
                                   or supplement_to_group(ctx, ctx.query_reference(), singular)):
        g = group_totals[0].value
        for c_fact in ctx.store.by_kind(Quantity):
            if (c_fact.entity != entity or c_fact.measure == singular
                    or c_fact.provenance.outside_event_frames):
                continue
            rates = [
                q for q in ctx.store.by_kind(Quantity)
                if q.entity == c_fact.measure and q.measure == singular
                and not q.provenance.outside_event_frames
            ]
            if len(rates) == 1 and abs(c_fact.value * rates[0].value - g) < 1e-9:
                composed = evaluate(
                    f"{total} + {g}", {}, ctx.log, source="container-plus-loose"
                )
                return Answer(
                    "number", composed,
                    f"{entity!r}'s loose {singular!r} ({total:g}) plus its "
                    f"{c_fact.measure!r} contents (group total {g:g})",
                )
    answer = Answer("number", total, f"fold over {entity!r}/{singular!r}")
    from ..membership import CLASS_OPENINGS
    if any(q.entity == entity and q.measure == singular
           and q.provenance.source in CLASS_OPENINGS
           for q in ctx.store.by_kind(Quantity)):
        from ..answer import AnswerProof
        from .class_measures import holding_evidence, Incomplete, step
        try:
            sources = holding_evidence(ctx.store, ctx.reg, entity, singular)
        except Incomplete:
            return Answer("decline", None, "no unique membership path to the opening amount")
        result = step("holding", sources, entity=entity, unit=singular, value=total)
        answer.proof = AnswerProof(result.conclusion, (result,))
    return answer
