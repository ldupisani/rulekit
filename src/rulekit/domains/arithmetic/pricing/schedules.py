"""Price dated visits, recurring services and tiered collections."""

from __future__ import annotations

import math

from ....kernel.answer import Answer, AnswerAssumption
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import decline, singular_form
from ....kernel.model import BatchEvidence, Quantity
from ....kernel.monetary import major_currency_for
from ....kernel.rate_calculation import convert_units, duration_with_cadence
from ....kernel.temporal_scope import calendar_unit


def resolve_weekday_schedule_spend(ctx, entity: str, measure: str, ask_verb: str) -> Answer | None:
    """Resolve weekday-indexed relative unit prices summed over stated venue visit days."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    base_prices = [b for b in batches if b.kind == "weekday-unit-price"]
    rel_prices = [b for b in batches if b.kind == "weekday-relative-price"]
    visits = [b for b in batches if b.kind == "weekday-venue-visit"]
    if not base_prices and not rel_prices and not visits:
        return None
    if not ctx.reg.word_in_category(ask_verb, "spend_verb") and not ctx.reg.word_in_category(
        ask_verb, "payment_verb"
    ):
        return decline("weekday schedule cost requires a spending or payment ask")
    if measure != "currency" and not ctx.reg.word_in_category(measure, "currency"):
        return decline("weekday schedule cost requires a currency ask")
    if not base_prices or not visits:
        return decline("weekday schedule spend needs both weekday prices and stated visit days")

    matching_visits = [v for v in visits if v.entity == entity]
    if len(matching_visits) != 1:
        return decline(f"expected one weekday visit schedule for {entity!r}")
    visit = matching_visits[0]
    visited_days = (
        [m for m in visit.members if m and ctx.reg.word_in_category(m, "named_weekday")]
        if isinstance(visit.members, (tuple, list)) and visit.members
        else ([visit.container] if visit.container else [])
    )
    if not visited_days:
        return decline("no visit weekdays stated")

    day_prices: dict[str, float] = {}
    base_days: list[str] = []
    for bp in base_prices:
        if bp.value < 0:
            return decline("weekday unit price must be nonnegative")
        if bp.container in day_prices and abs(day_prices[bp.container] - bp.value) > 1e-6:
            return decline(f"conflicting prices for {bp.container!r}")
        day_prices[bp.container] = evaluate(str(bp.value), {}, ctx.log, source="weekday-base-price")
        if bp.container not in base_days:
            base_days.append(bp.container)

    pending = list(rel_prices)
    changed = True
    while changed and pending:
        changed = False
        still: list[BatchEvidence] = []
        for rp in pending:
            ref_day = rp.marker or (base_days[0] if len(base_days) == 1 else "")
            if ref_day and ref_day in day_prices:
                if rp.value <= 0:
                    return decline("weekday price multiplier must be positive")
                val = evaluate(
                    f"{day_prices[ref_day]} * {rp.value}",
                    {},
                    ctx.log,
                    source="weekday-relative-price",
                )
                if rp.container in day_prices and abs(day_prices[rp.container] - val) > 1e-6:
                    return decline(f"conflicting relative price for {rp.container!r}")
                day_prices[rp.container] = val
                changed = True
            else:
                still.append(rp)
        pending = still

    if pending:
        return decline("weekday relative prices are unanchored or cyclic")

    for d in visited_days:
        if d not in day_prices:
            return decline(f"no unit price stated for visit day {d!r}")

    item_name = base_prices[0].entity or "ticket"
    total = (
        day_prices[visited_days[0]]
        if len(visited_days) == 1
        else evaluate(
            " + ".join(str(day_prices[d]) for d in visited_days),
            {},
            ctx.log,
            source="weekday-schedule-spend",
        )
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in (*base_prices, *rel_prices, *visits))
    assumed = AnswerAssumption(
        "assumed-purchase-per-member",
        f"Assumes {entity} buys one {item_name} on each stated visit day.",
        tuple(sorted({bp.provenance.sentence for bp in base_prices} | {visit.provenance.sentence})),
    )
    return Answer(
        "number",
        total,
        f"sum of {item_name} prices on {', '.join(visited_days)} for {entity!r}",
        assumptions=(assumed,),
    )


@consumer("periodic-service-bill", batch_kinds=("periodic-customer-count", "unit-service-charge-rate"),
    fact_kinds=("Quantity",),
)
def resolve_periodic_service_bill(ctx) -> Answer:
    """Periodic service bill from per-minute charge × call duration × customer cadence."""
    bill_per = singular_form(ctx.reg, ctx.query["bill_per"])
    batches = list(ctx.store.by_kind(BatchEvidence))

    durs = [
        q
        for q in ctx.store.by_kind(Quantity)
        if q.provenance.distributive
        and ctx.reg.word_in_category(q.entity, "service_call_noun")
        and ctx.reg.word_in_category(q.measure, "duration_measure")
    ]
    if len(durs) != 1:
        return decline("missing unit call duration")
    dur = durs[0]
    dur_val = dur.value
    dur_unit = dur.measure
    call_noun = dur.entity

    rates = [b for b in batches if b.kind == "unit-service-charge-rate" and b.container == call_noun]
    if len(rates) != 1:
        return decline("periodic service bill requires one unit tariff rate")
    rate = rates[0]

    counts = [b for b in batches if b.kind == "periodic-customer-count"]
    if len(counts) != 1:
        return decline("periodic service bill requires one periodic customer count")
    count = counts[0]
    cust_val = count.value
    cust_per = count.container
    cust_sentence = count.provenance.sentence
    used: list[BatchEvidence] = [rate, count]

    dur_in_rate_unit = duration_with_cadence(
        dur_val, dur_unit, rate.site, ctx.reg, ctx.log, source="bill-call-duration"
    )
    if dur_in_rate_unit is None or dur_in_rate_unit <= 0:
        return decline(f"cannot convert call duration {dur_unit!r} to {rate.site!r}")

    cost_per_call_raw = evaluate(
        f"{rate.value} * {dur_in_rate_unit}", {}, ctx.log, source="bill-cost-per-call-raw"
    )
    if ctx.reg.word_in_category(rate.measure, "coin_face_value_unit"):
        # Sub-dollar tariff converts to major currency unit (e.g. cents -> dollars) for total bill.
        target = major_currency_for(rate.measure, ctx.reg)
        if not target:
            return decline("no unique major currency unit conversion for sub-unit tariff")
        cost_per_call = convert_units(
            cost_per_call_raw, rate.measure, target, ctx.reg, ctx.log, source="bill-currency-convert"
        )
    else:
        cost_per_call = cost_per_call_raw

    assumptions: tuple[AnswerAssumption, ...] = ()
    periods = duration_with_cadence(1.0, bill_per, cust_per, ctx.reg, ctx.log, source="bill-periods")
    if periods is None:
        wp_weeks = ctx.reg.attrs.get(bill_per, {}).get("word_problem_weeks")
        week = calendar_unit(ctx.reg, "calendar_week_unit")
        week_ratio = (
            duration_with_cadence(1, week, cust_per, ctx.reg, ctx.log, source="bill-week-to-count")
            if wp_weeks is not None and week
            else None
        )
        if week_ratio is not None:
            periods = evaluate(f"{wp_weeks} * {week_ratio}", {}, ctx.log, source="bill-word-problem-periods")
            assumptions = (
                AnswerAssumption(
                    "four-week-month",
                    f"Convert the {cust_per}ly customer rate to a {bill_per} using {int(wp_weeks)} weeks per {bill_per}.",
                    tuple(sorted({cust_sentence, ctx.question.sentence_index})),
                ),
            )
    if periods is None or periods <= 0:
        return decline(f"cannot convert {bill_per!r} to {cust_per!r}")

    total_calls = evaluate(f"{cust_val} * {periods}", {}, ctx.log, source="bill-total-calls")
    total_bill = evaluate(f"{total_calls} * {cost_per_call}", {}, ctx.log, source="bill-total-amount")
    ctx.log.consumed_batch_keys.update(b.key() for b in used)
    return Answer("number", total_bill, f"total {call_noun} bill for one {bill_per}", assumptions=assumptions)


def resolve_tiered_collection_spend(ctx, entity: str, measure: str, ask_verb: str) -> Answer | None:
    """Compute total spend across ordered count, remainder-fraction, and residual price tiers."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    pools = [b for b in batches if b.kind == "collection-pool"]
    counts = [b for b in batches if b.kind == "collection-tier-count"]
    fracs = [b for b in batches if b.kind == "collection-tier-remainder-fraction"]
    resids = [b for b in batches if b.kind == "collection-tier-residual"]
    if not pools and not counts and not fracs and not resids:
        return None
    if not ctx.reg.word_in_category(ask_verb, "spend_verb") and not ctx.reg.word_in_category(
        ask_verb, "payment_verb"
    ):
        return decline("tiered collection spend requires a spending or payment ask")
    if measure != "currency" and not ctx.reg.word_in_category(measure, "currency"):
        return decline("tiered collection spend requires a currency ask")
    if len(pools) != 1 or pools[0].entity != entity:
        return decline(f"expected one collection pool for {entity!r}")
    pool = pools[0]
    scope_ev = ctx.local("collection-scope", "input")
    if scope_ev is not None:
        asked_item = singular_form(ctx.reg, str(scope_ev.get("collection_item", "")))
        asked_coll = str(scope_ev.get("collection_noun", ""))
        if asked_item and asked_item != pool.measure:
            return decline(f"collection item {pool.measure!r} differs from asked {asked_item!r}")
        if asked_coll and asked_coll != pool.container:
            return decline(f"collection container {pool.container!r} differs from asked {asked_coll!r}")
    if pool.value <= 0 or not float(pool.value).is_integer():
        return decline("collection size must be a positive whole number")
    if any(c.entity != entity for c in counts):
        return decline("collection tier belongs to a different participant")
    tiers = sorted(
        [*counts, *fracs, *resids],
        key=lambda b: (b.provenance.sentence, b.position),
    )
    if not tiers:
        return decline("collection has no priced tiers")
    currencies = {t.measure for t in tiers if t.measure}
    if len(currencies) != 1:
        return decline("all collection price tiers must share one currency")

    remaining = evaluate(str(pool.value), {}, ctx.log, source="collection-pool-size")
    tier_costs: list[float] = []
    for tier in tiers:
        if tier.kind == "collection-tier-count":
            if tier.value <= 0 or not float(tier.value).is_integer() or tier.value > remaining:
                return decline("collection count tier exceeds remaining items")
            if tier.per_member < 0:
                return decline("collection unit price must be nonnegative")
            cost = evaluate(
                f"{tier.value} * {tier.per_member}",
                {},
                ctx.log,
                source="collection-tier-count-cost",
            )
            remaining = evaluate(
                f"{remaining} - {tier.value}",
                {},
                ctx.log,
                source="collection-tier-remaining",
            )
            tier_costs.append(cost)
        elif tier.kind == "collection-tier-remainder-fraction":
            if not 0.0 < tier.value < 1.0 or tier.per_member < 0:
                return decline("remainder tier fraction must lie strictly between 0 and 1")
            subset = evaluate(
                f"{remaining} * {tier.value}",
                {},
                ctx.log,
                source="collection-tier-remainder-count",
            )
            if not math.isclose(subset, round(subset), abs_tol=1e-6):
                return decline("remainder percentage does not yield a whole number of discrete items")
            subset = float(round(subset))
            cost = evaluate(
                f"{subset} * {tier.per_member}",
                {},
                ctx.log,
                source="collection-tier-remainder-cost",
            )
            remaining = evaluate(
                f"{remaining} - {subset}",
                {},
                ctx.log,
                source="collection-tier-remaining",
            )
            tier_costs.append(cost)
        elif tier.kind == "collection-tier-residual":
            if remaining <= 0 or tier.value < 0:
                return decline("residual tier has no remaining items to price")
            cost = evaluate(
                f"{remaining} * {tier.value}",
                {},
                ctx.log,
                source="collection-tier-residual-cost",
            )
            remaining = 0.0
            tier_costs.append(cost)

    if abs(remaining) > 1e-6:
        return decline("priced collection tiers do not account for the full collection")

    total = (
        tier_costs[0]
        if len(tier_costs) == 1
        else evaluate(" + ".join(str(c) for c in tier_costs), {}, ctx.log, source="collection-total-spend")
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in (pool, *tiers))
    return Answer(
        "number",
        total,
        f"total spend across all {pool.value:g} {pool.measure}s in {entity!r}'s {pool.container}",
    )
