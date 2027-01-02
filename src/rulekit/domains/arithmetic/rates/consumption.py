"""Calculate material requirements and usage over durations and operating cycles."""

from __future__ import annotations

import math

from ....kernel.answer import Answer, AnswerAssumption
from ....kernel.assumptions import alternatives
from ....kernel.consumers import consumer, when_any_batch
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import decline, matching_participant, singular_form
from ....kernel.model import BatchEvidence, Quantity
from ....kernel.rate_calculation import convert_units, duration_with_cadence
from ....kernel.temporal_scope import calendar_unit


@consumer(
    "containers-needed-for-duration",
    batch_kinds=("daily-whole-dose", "multi-occasion-dose", "package-count-per-container"),
    fact_kinds=(),
)
def resolve_containers_needed_for_duration(ctx) -> Answer:
    """Whole packages needed over N days from multi-occasion + daily doses."""
    entity = ctx.query["entity"]
    asked_cont = singular_form(ctx.reg, ctx.query["container"])
    dur_val = float(ctx.query["dur_val"])
    dur_unit = singular_form(ctx.reg, ctx.query["dur_unit"])

    batches = list(ctx.store.by_kind(BatchEvidence))
    multi_doses = matching_participant(
        [b for b in batches if b.kind == "multi-occasion-dose"], entity, ctx.reg
    )
    whole_doses = matching_participant([b for b in batches if b.kind == "daily-whole-dose"], entity, ctx.reg)
    pkgs = matching_participant(
        [b for b in batches if b.kind == "package-count-per-container" and b.container == asked_cont],
        entity,
        ctx.reg,
    )
    if len(multi_doses) != 1 or len(pkgs) != 1:
        return decline("package duration count requires one multi-occasion dose and one package rate")
    multi, pkg = multi_doses[0], pkgs[0]
    if multi.measure != pkg.measure:
        return decline("packaged item differs from consumed item")

    used = [multi, pkg]
    whole_per_day = 0.0
    for w in whole_doses:
        if w.measure != multi.measure:
            return decline("daily whole dose item differs from multi-occasion item")
        whole_per_day = (
            evaluate(f"{whole_per_day} + {w.value}", {}, ctx.log, source="dose-whole-sum")
            if whole_per_day > 0
            else w.value
        )
        used.append(w)

    day = calendar_unit(ctx.reg, "calendar_day_unit")
    if not day:
        return decline("a daily rate needs one calendar day unit")
    days = duration_with_cadence(dur_val, dur_unit, day, ctx.reg, ctx.log, source="dose-horizon-days")
    if days is None or days <= 0 or pkg.value <= 0:
        return decline("invalid horizon duration or package size")

    per_occ_part = evaluate(f"{multi.fraction} * {multi.value}", {}, ctx.log, source="dose-per-occasion")
    per_occ_daily = (
        evaluate(f"{per_occ_part} + {whole_per_day}", {}, ctx.log, source="dose-daily-distributive")
        if whole_per_day > 0
        else per_occ_part
    )
    per_occ_total = evaluate(f"{per_occ_daily} * {days}", {}, ctx.log, source="dose-total-distributive")
    per_occ_raw = evaluate(f"{per_occ_total} / {pkg.value}", {}, ctx.log, source="dose-boxes-distributive")
    per_occ_boxes = float(math.ceil(per_occ_raw - 1e-9))

    comb_daily = (
        evaluate(f"{multi.fraction} + {whole_per_day}", {}, ctx.log, source="dose-daily-combined")
        if whole_per_day > 0
        else multi.fraction
    )
    comb_total = evaluate(f"{comb_daily} * {days}", {}, ctx.log, source="dose-total-combined")
    comb_raw = evaluate(f"{comb_total} / {pkg.value}", {}, ctx.log, source="dose-boxes-combined")
    comb_boxes = float(math.ceil(comb_raw - 1e-9))

    ctx.log.consumed_batch_keys.update(b.key() for b in used)
    sentences = tuple(sorted({b.provenance.sentence for b in used}))

    if ctx.reg.assumption_reading == "ordinary":
        req = alternatives(
            ctx,
            f"Does the {multi.fraction} dose apply to each occasion ({multi.attribute} and {multi.site}) separately or combined across both?",
            [
                (
                    "per-occasion",
                    f"Each occasion separately ({per_occ_boxes:g} {asked_cont}s)",
                    f"Apply {multi.fraction} to each of the {int(multi.value)} occasions ({per_occ_daily:g}/day -> {per_occ_boxes:g} {asked_cont}s).",
                ),
                (
                    "combined",
                    f"Combined across both occasions ({comb_boxes:g} {asked_cont}s)",
                    f"Apply {multi.fraction} once across both occasions ({comb_daily:g}/day -> {comb_boxes:g} {asked_cont}s).",
                ),
            ],
        )
        if not req.selected:
            return Answer("decline", None, req.prompt, clarification=req)
        choice = req.selected.partition("/")[0]
        if choice == "combined":
            return Answer(
                "number", comb_boxes, f"{asked_cont}s needed under combined-occasion dose", clarification=req
            )
        return Answer(
            "number",
            per_occ_boxes,
            f"{asked_cont}s needed under per-occasion dose",
            clarification=req,
            assumptions=(
                AnswerAssumption(
                    "distributive-occasion-dose",
                    f"Apply the {multi.fraction} dose to each of the {int(multi.value)} stated daily occasions.",
                    sentences,
                    origin="confirmed",
                ),
            ),
        )

    return Answer(
        "number",
        per_occ_boxes,
        f"{asked_cont}s needed for {dur_val:g} {dur_unit}s",
        assumptions=(
            AnswerAssumption(
                "distributive-occasion-dose",
                f"Apply the {multi.fraction} dose to each of the {int(multi.value)} stated daily occasions ({multi.attribute} and {multi.site}).",
                sentences,
            ),
        ),
    )


@consumer("additional-fuel-needed", batch_kinds=("vehicle-fuel-rate",), fact_kinds=("Quantity",))
def resolve_additional_fuel_needed(ctx) -> Answer:
    """Additional fuel volume needed for a trip given vehicle rate and current stock."""
    local = ctx.local("trip-distance-goal", "goal")
    if local is None:
        return decline("missing trip distance goal in question")

    entity = ctx.query["entity"]
    asked_unit = singular_form(ctx.reg, ctx.query["unit"])
    asked_sub = singular_form(ctx.reg, ctx.query["substance"])
    dist_val = float(local["dist_val"])
    dist_unit = singular_form(ctx.reg, local["dist_unit"])
    ret_adv = local.get("return_adv", "") or ""

    batches = list(ctx.store.by_kind(BatchEvidence))
    stocks = [
        q
        for q in ctx.store.by_kind(Quantity)
        if q.owner == entity
        and ctx.reg.word_in_category(q.entity, "vehicle")
        and ctx.reg.word_in_category(q.measure, "partitive_volume_measure")
        and ctx.reg.word_in_category(q.verb, "plain_have_state")
    ]
    if len(stocks) != 1:
        return decline(f"expected one vehicle fuel stock for {entity!r}")
    stock = stocks[0]

    rates = [
        b
        for b in batches
        if b.kind == "vehicle-fuel-rate"
        and b.container == stock.entity
        and b.attribute == asked_sub
        and (b.entity == entity or b.entity == "")
    ]
    if len(rates) != 1:
        return decline(f"expected one compatible fuel rate for {stock.entity!r}")
    rate = rates[0]

    trip_mult = 1.0
    if ret_adv:
        trip_mult = ctx.reg.attrs.get(ret_adv, {}).get("trip_multiplier")
        if trip_mult is None or trip_mult <= 0:
            return decline(f"unsupported return direction adverb {ret_adv!r}")
    total_dist = (
        evaluate(f"{dist_val} * {trip_mult}", {}, ctx.log, source="fuel-trip-distance")
        if trip_mult != 1.0
        else dist_val
    )
    dist_in_rate = convert_units(total_dist, dist_unit, rate.site, ctx.reg, ctx.log, source="fuel-dist-unit")
    if dist_in_rate is None or rate.per_member <= 0:
        return decline(f"cannot convert distance {dist_unit!r} to {rate.site!r}")

    fuel_needed_rate_unit = evaluate(
        f"{dist_in_rate} * {rate.value} / {rate.per_member}",
        {},
        ctx.log,
        source="fuel-total-needed",
    )
    fuel_needed = convert_units(
        fuel_needed_rate_unit, rate.measure, asked_unit, ctx.reg, ctx.log, source="fuel-needed-unit"
    )
    stock_in_unit = convert_units(
        stock.value, stock.measure, asked_unit, ctx.reg, ctx.log, source="fuel-stock-unit"
    )
    if fuel_needed is None or stock_in_unit is None:
        return decline("incompatible fuel volume units")
    more_needed = evaluate(f"{fuel_needed} - {stock_in_unit}", {}, ctx.log, source="fuel-deficit")
    if more_needed < 0:
        return decline("on-hand fuel already exceeds trip requirement")

    ctx.log.consumed_batch_keys.add(rate.key())
    assumptions: tuple[AnswerAssumption, ...] = ()
    if rate.entity == "":
        assumptions = (
            AnswerAssumption(
                "generic-vehicle-fuel-rate",
                f"Apply the generic {rate.container} fuel consumption rate to {entity}'s {stock.entity}.",
                (rate.provenance.sentence, stock.provenance.sentence),
            ),
        )
    return Answer(
        "number", more_needed, f"additional {asked_unit} of {asked_sub} needed", assumptions=assumptions
    )


@consumer(
    "tiered-cycle-resource",
    batch_kinds=(
        "conditional-cycle-trigger",
        "conditional-extra-cycle",
        "tiered-cycle-demand",
        "tiered-cycle-rate",
    ),
    fact_kinds=(),
)
def resolve_tiered_cycle_resource(ctx) -> Answer:
    """Tiered cycle rates × counts + conditional extra cycles."""
    asked_unit = singular_form(ctx.reg, ctx.query["unit"])
    asked_sub = ctx.query["substance"]
    batches = list(ctx.store.by_kind(BatchEvidence))
    rates = [
        b
        for b in batches
        if b.kind == "tiered-cycle-rate" and b.measure == asked_unit and b.container == asked_sub
    ]
    demands = [b for b in batches if b.kind == "tiered-cycle-demand"]
    extras = [b for b in batches if b.kind == "conditional-extra-cycle"]
    triggers = [b for b in batches if b.kind == "conditional-cycle-trigger"]
    if not rates or not demands or not any(r.entity for r in rates):
        return decline(
            f"tiered resource calculation needs rates and demands for {asked_unit!r} of {asked_sub!r}"
        )

    rate_by_tier: dict[str, float] = {}
    for r in rates:
        if r.attribute in rate_by_tier:
            return decline(f"duplicate rate declared for tier {r.attribute!r}")
        rate_by_tier[r.attribute] = r.value

    terms: list[float] = []
    for d in demands:
        if d.attribute not in rate_by_tier:
            return decline(f"no consumption rate declared for tier {d.attribute!r}")
        terms.append(
            evaluate(
                f"{d.value} * {rate_by_tier[d.attribute]}", {}, ctx.log, source=f"tier-{d.attribute}-usage"
            )
        )

    if triggers or extras:
        if len(extras) != 1 or len(triggers) != 1:
            return decline("conditional extra cycle requires one rule and one trigger count")
        ex, tr = extras[0], triggers[0]
        if ex.measure != tr.measure:
            return decline(
                f"trigger treatment {tr.measure!r} disagrees with conditional additive {ex.measure!r}"
            )
        tier_tokens = [
            tok
            for tok in ex.attribute.casefold().split()
            if ctx.reg.word_in_category(tok, "wash_tier_adjective")
        ]
        if len(tier_tokens) != 1 or tier_tokens[0] not in rate_by_tier:
            return decline(f"no unique rate tier declared in conditional extra cycle {ex.attribute!r}")
        extra_tier = tier_tokens[0]
        terms.append(
            evaluate(
                f"{tr.value} * {ex.value} * {rate_by_tier[extra_tier]}",
                {},
                ctx.log,
                source="conditional-extra-cycle-usage",
            )
        )

    total = (
        terms[0]
        if len(terms) == 1
        else evaluate(" + ".join(str(t) for t in terms), {}, ctx.log, source="tiered-cycle-total")
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in (*rates, *demands, *extras, *triggers))
    return Answer("number", total, f"total {asked_unit!r} of {asked_sub!r} across tiered cycles")


@consumer(
    "device-setting-event-total",
    applicable=when_any_batch("setting-event-rate"),
    batch_kinds=("device-usage-at-setting", "setting-event-rate", "setting-rate-delta"),
    fact_kinds=(),
    applicable_kinds=("setting-event-rate",),
)
def resolve_device_setting_event_total(ctx) -> Answer:
    """Total mechanical events experienced at a base or percentage-adjusted device setting."""
    entity = ctx.query["entity"]
    asked_event = singular_form(ctx.reg, ctx.query["event"])

    batches = list(ctx.store.by_kind(BatchEvidence))
    rates = [b for b in batches if b.kind == "setting-event-rate" and b.measure == asked_event]
    deltas = [b for b in batches if b.kind == "setting-rate-delta"]
    usages = [b for b in batches if b.kind == "device-usage-at-setting" and b.entity == entity]
    if len(rates) != 1 or len(usages) != 1:
        return decline("device event total requires one baseline setting rate and one usage duration")
    base_rate, usage = rates[0], usages[0]

    used_batches = [base_rate, usage]
    if usage.attribute == base_rate.attribute:
        active_rate = base_rate.value
        used_batches.extend(d for d in deltas if d.verb == base_rate.verb)
    else:
        matching_deltas = [d for d in deltas if d.attribute == usage.attribute and d.verb == base_rate.verb]
        if len(matching_deltas) != 1:
            return decline(f"no unique setting rate adjustment for {usage.attribute!r}")
        delta = matching_deltas[0]
        sign = ctx.reg.attrs.get(delta.marker, {}).get("speed_delta_sign")
        if sign is None:
            return decline(f"unsupported speed comparative {delta.marker!r}")
        factor_expr = f"1 + {delta.fraction}" if sign > 0 else f"1 - {delta.fraction}"
        factor = evaluate(factor_expr, {}, ctx.log, source="setting-speed-factor")
        if factor <= 0:
            return decline("adjusted speed rate must be positive")
        active_rate = evaluate(f"{base_rate.value} * {factor}", {}, ctx.log, source="setting-active-rate")
        used_batches.append(delta)

    dur_in_rate_per = duration_with_cadence(
        usage.value, usage.container, base_rate.container, ctx.reg, ctx.log, source="setting-usage-duration"
    )
    if dur_in_rate_per is None or dur_in_rate_per < 0:
        return decline(f"cannot convert {usage.container!r} to {base_rate.container!r}")
    total_events = evaluate(f"{active_rate} * {dur_in_rate_per}", {}, ctx.log, source="setting-total-events")
    ctx.log.consumed_batch_keys.update(b.key() for b in used_batches)
    return Answer("number", total_events, f"total {asked_event}s at {usage.attribute} setting")
