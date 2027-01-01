"""Phase 4 resolvers: partitioned tiered collections, sequential remainder spending,
and day-indexed sequential stock ledgers.
"""

from __future__ import annotations

import math

from .answer import Answer
from .consumers.stated import decline
from .evaluate import evaluate
from .model import BatchEvidence, Quantity, VerbalRelation
from .totals import _sign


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
        asked_item = ctx.reg.plural_to_singular.get(
            str(scope_ev.get("collection_item", "")),
            str(scope_ev.get("collection_item", "")),
        )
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
                f"{tier.value} * {tier.per_member}", {}, ctx.log,
                source="collection-tier-count-cost",
            )
            remaining = evaluate(
                f"{remaining} - {tier.value}", {}, ctx.log,
                source="collection-tier-remaining",
            )
            tier_costs.append(cost)
        elif tier.kind == "collection-tier-remainder-fraction":
            if not 0.0 < tier.value < 1.0 or tier.per_member < 0:
                return decline("remainder tier fraction must lie strictly between 0 and 1")
            subset = evaluate(
                f"{remaining} * {tier.value}", {}, ctx.log,
                source="collection-tier-remainder-count",
            )
            if not math.isclose(subset, round(subset), abs_tol=1e-6):
                return decline("remainder percentage does not yield a whole number of discrete items")
            subset = float(round(subset))
            cost = evaluate(
                f"{subset} * {tier.per_member}", {}, ctx.log,
                source="collection-tier-remainder-cost",
            )
            remaining = evaluate(
                f"{remaining} - {subset}", {}, ctx.log,
                source="collection-tier-remaining",
            )
            tier_costs.append(cost)
        elif tier.kind == "collection-tier-residual":
            if remaining <= 0 or tier.value < 0:
                return decline("residual tier has no remaining items to price")
            cost = evaluate(
                f"{remaining} * {tier.value}", {}, ctx.log,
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
        "number", total,
        f"total spend across all {pool.value:g} {pool.measure}s in {entity!r}'s {pool.container}",
    )


def resolve_sequential_spend_remainder(ctx, entity: str, singular_currency: str) -> Answer | None:
    """Apply ordered opening/remainder fractional spend steps to one monetary budget."""
    steps = sorted(
        [
            b for b in ctx.store.by_kind(BatchEvidence)
            if b.kind == "sequential-spend-fraction" and b.entity == entity
        ],
        key=lambda b: (b.provenance.sentence, b.position),
    )
    if not steps:
        return None
    if any(b.kind == "sequential-spend-fraction" and b.entity != entity for b in ctx.store.by_kind(BatchEvidence)):
        return decline(f"sequential spend fractions exist for a participant other than {entity!r}")

    openings = [
        q for q in ctx.store.by_kind(Quantity)
        if q.entity == entity
        and q.is_state
        and q.measure == singular_currency
        and not q.provenance.modal
        and not q.provenance.assumption
    ]
    if len(openings) != 1 or openings[0].value < 0:
        return decline(f"sequential spending requires one nonnegative opening {singular_currency} balance for {entity!r}")
    opening = evaluate(str(openings[0].value), {}, ctx.log, source="sequential-spend-opening")
    remaining = opening

    for step in steps:
        if not 0.0 < step.value < 1.0:
            return decline("spend fraction must lie strictly between 0 and 1")
        if step.measure == "opening":
            deduction = evaluate(
                f"{opening} * {step.value}", {}, ctx.log, source="sequential-spend-opening-share",
            )
        elif step.measure == "remainder":
            deduction = evaluate(
                f"{remaining} * {step.value}", {}, ctx.log, source="sequential-spend-remainder-share",
            )
        else:
            return decline(f"unsupported sequential spend basis {step.measure!r}")
        remaining = evaluate(
            f"{remaining} - {deduction}", {}, ctx.log, source="sequential-spend-balance",
        )
        if remaining < -1e-9:
            return decline("sequential spending fractions exceed the available balance")

    if remaining < 0:
        remaining = 0.0
    ctx.log.consumed_batch_keys.update(s.key() for s in steps)
    return Answer(
        "number", remaining,
        f"{entity!r}'s remaining {singular_currency} after sequential fractional spending",
    )


def resolve_weekday_stock_balance(ctx, day_refs=()) -> Answer:
    """Walk a chronological weekday stock ledger and return the requested day's balance."""
    weekday_keys = [
        r.key.casefold()
        for r in (day_refs or ())
        if ctx.reg.word_in_category(r.key.casefold(), "named_weekday")
    ]
    if len(set(weekday_keys)) != 1:
        return decline("weekday stock ask requires an explicit target weekday")
    target_day = weekday_keys[0]
    entity = ctx.query["entity"]
    raw_item = ctx.query.get("measure") or ctx.query.get("item") or ""
    item = ctx.reg.plural_to_singular.get(raw_item, raw_item)

    batches = list(ctx.store.by_kind(BatchEvidence))
    fracs = [b for b in batches if b.kind == "weekday-stock-fraction" and b.entity == entity]
    refs = [b for b in batches if b.kind == "weekday-stock-ref-fraction" and b.entity == entity]
    # Collect weekday anchor per sentence from explicit VerbalRelation temporal points
    # (for comma-separated fronted adjuncts like "On Monday, Clara had 24 coins.").
    sent_weekday: dict[int, str] = {}
    for vr in ctx.store.by_kind(VerbalRelation):
        if (
            vr.entity == entity
            and vr.role == "temporal-point"
            and ctx.reg.word_in_category(vr.obj.casefold(), "named_weekday")
        ):
            sent_weekday[vr.provenance.sentence] = vr.obj.casefold()

    openings: list[tuple[Quantity, str]] = []
    deltas: list[tuple[Quantity, str]] = []
    for q in ctx.store.by_kind(Quantity):
        if q.entity != entity or q.provenance.modal or q.provenance.assumption:
            continue
        q_day = ""
        if q.time and ctx.reg.word_in_category(q.time.casefold(), "named_weekday"):
            q_day = q.time.casefold()
        elif q.provenance.sentence in sent_weekday:
            q_day = sent_weekday[q.provenance.sentence]
        if not q_day:
            continue
        if q.is_state:
            openings.append((q, q_day))
        else:
            deltas.append((q, q_day))

    if len(openings) != 1:
        return decline(f"weekday stock account needs one opening balance for {entity!r}")
    opening, open_day = openings[0]
    if opening.measure != item:
        return decline(f"weekday stock opening item {opening.measure!r} differs from asked {item!r}")

    # Validate item consistency on absolute deltas and participant consistency on ref-fractions.
    for d, _ in deltas:
        if d.measure != item:
            return decline(f"weekday stock change item {d.measure!r} differs from {item!r}")
    for rf in refs:
        if rf.measure and rf.measure != entity:
            return decline("backward weekday reference names a different holder")

    events: list[tuple[int, int, str, object, str]] = [
        (b.provenance.sentence, b.position, b.kind, b, b.container.casefold())
        for b in (*fracs, *refs)
    ] + [
        (q.provenance.sentence, 0, "weekday-stock-delta", q, d_day)
        for q, d_day in deltas
    ]
    events.sort(key=lambda row: (row[0], row[1]))
    if any(row[0] <= opening.provenance.sentence for row in events):
        return decline("weekday stock changes must follow the opening day statement")

    current = evaluate(str(opening.value), {}, ctx.log, source="weekday-stock-opening")
    balances: dict[str, float] = {open_day: current}

    for _, _, kind, ev, day in events:
        verb = ev.verb
        if day in balances:
            return decline(f"duplicate weekday stock update for {day!r}")
        sign = _sign(verb, ctx.reg, strict=True, measure=item)
        if sign not in (1, -1):
            return decline(f"untagged stock change polarity for verb {verb!r}")
        if kind == "weekday-stock-fraction":
            if not 0.0 < ev.value <= 1.0:
                return decline("weekday fractional change must lie in (0, 1]")
            delta = evaluate(
                f"{current} * {ev.value}", {}, ctx.log, source="weekday-stock-fraction-delta",
            )
            if not math.isclose(delta, round(delta), abs_tol=1e-6):
                return decline("fractional stock change is non-integer for discrete items")
            delta = float(round(delta))
        elif kind == "weekday-stock-delta":
            delta = evaluate(str(ev.value), {}, ctx.log, source="weekday-stock-abs-delta")
        else:
            ref_day = ev.marker.casefold()
            if ref_day not in balances:
                return decline(f"referenced weekday {ref_day!r} has no prior recorded balance")
            if not 0.0 < ev.value <= 1.0:
                return decline("backward weekday fraction must lie in (0, 1]")
            delta = evaluate(
                f"{balances[ref_day]} * {ev.value}", {}, ctx.log,
                source="weekday-stock-ref-fraction-delta",
            )
            if not math.isclose(delta, round(delta), abs_tol=1e-6):
                return decline("backward weekday fraction is non-integer for discrete items")
            delta = float(round(delta))

        op = "+" if sign == 1 else "-"
        current = evaluate(f"{current} {op} {delta}", {}, ctx.log, source="weekday-stock-day-balance")
        if current < 0:
            return decline(f"stock balance on {day!r} would become negative")
        balances[day] = current

    if target_day not in balances:
        return decline(f"no stock balance recorded for {target_day!r}")

    ctx.log.consumed_batch_keys.update(b.key() for b in (*fracs, *refs))
    return Answer(
        "number", balances[target_day],
        f"{entity!r}'s {item} balance on {target_day}",
    )
