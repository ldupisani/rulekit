"""Phase 3 pricing, coverage-deduction, shared-split, and weekday-schedule resolvers.

Kept separate from `single_entity.py` and `budget_item_cost.py` so each
commercial capability stays modular, order-independent, and strictly guarded.
"""

from __future__ import annotations

from .answer import Answer, AnswerAssumption
from .consumers.stated import decline
from .evaluate import evaluate
from .model import BatchEvidence, Expenditure, Predication, Quantity


def resolve_service_coverage_net(ctx, entity: str, measure: str, ask_verb: str) -> Answer | None:
    """Sum billed service charges minus paired proportional or flat coverage."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    charges = [b for b in batches if b.kind == "service-charge"]
    pct_covs = [b for b in batches if b.kind == "service-coverage-percent"]
    flat_covs = [b for b in batches if b.kind == "service-coverage-flat"]
    if charges or pct_covs or flat_covs:
        charges.extend(
            b for b in batches
            if b.kind == "definite-item-cost"
            and ctx.reg.word_in_category(b.entity, "service_charge_noun")
        )
    if not charges and not pct_covs and not flat_covs:
        return None
    if not ctx.reg.word_in_category(ask_verb, "payment_verb") and not ctx.reg.word_in_category(
        ask_verb, "spend_verb"
    ):
        return decline("service coverage net cost requires a payment or spending ask")
    if measure != "currency" and not ctx.reg.word_in_category(measure, "currency"):
        return decline("service coverage net cost requires a currency ask")
    if not charges:
        return decline("coverage stated without any billed service charge")

    # Verify the target entity actually appears in the discourse so an
    # unrelated person's ask declines cleanly.
    known_entities = {
        u.features.get("fold")
        for r in ctx.premises
        for u in r.units
        if u.sense() == "name"
    }
    known_entities |= {
        u.features.get("owner")
        for r in ctx.premises
        for u in r.units
        if u.features.get("owner")
    }
    if entity not in known_entities:
        return decline(f"service charges are not associated with {entity!r}")

    currencies = {c.measure for c in charges if c.measure}
    if len(currencies) != 1:
        return decline("service charges must share one currency")
    currency = next(iter(currencies))
    if any(f.measure and f.measure != currency for f in flat_covs):
        return decline("flat coverage currency disagrees with billed service charge")

    # Order all charge and coverage rows in document order; each coverage
    # applies to the immediately preceding charge (at most one coverage per charge).
    events = sorted(
        [*charges, *pct_covs, *flat_covs],
        key=lambda b: (b.provenance.sentence, b.position),
    )
    paired: list[tuple[BatchEvidence, BatchEvidence | None]] = []
    for ev in events:
        if ev.kind in ("service-charge", "definite-item-cost"):
            if ev.value < 0:
                return decline("service charge must be nonnegative")
            paired.append((ev, None))
        else:
            if not paired or paired[-1][1] is not None:
                return decline("coverage must pair with one preceding service charge")
            paired[-1] = (paired[-1][0], ev)

    # Guard: any unparsed sentence carrying a currency amount (e.g., verbless
    # "His doctor's visits $300") must NOT be silently dropped!
    accounted_sents = {ev.provenance.sentence for ev in events}
    for prem in ctx.premises:
        if prem.sentence_index in accounted_sents:
            continue
        if any(
            u.sense() == "noun"
            and u.features.get("value_kind") == "count"
            and ctx.reg.unit_in_category(u, "currency")
            for u in prem.units
        ):
            return decline("an unparsed monetary charge prevents computing net service cost")

    parts: list[float] = []
    for charge, cov in paired:
        if cov is None:
            parts.append(evaluate(str(charge.value), {}, ctx.log, source="service-charge-uncovered"))
        elif cov.kind == "service-coverage-percent":
            if not 0.0 <= cov.value <= 1.0:
                return decline("coverage percentage must lie between 0% and 100%")
            net = evaluate(
                f"{charge.value} * (1 - {cov.value})", {}, ctx.log,
                source="service-charge-after-percent-coverage",
            )
            parts.append(net)
        else:
            if cov.value < 0 or cov.value > charge.value:
                return decline("flat coverage cannot exceed billed service charge")
            net = evaluate(
                f"{charge.value} - {cov.value}", {}, ctx.log,
                source="service-charge-after-flat-coverage",
            )
            parts.append(net)

    total = (
        parts[0]
        if len(parts) == 1
        else evaluate(" + ".join(str(p) for p in parts), {}, ctx.log, source="service-coverage-total")
    )
    ctx.log.consumed_batch_keys.update(ev.key() for ev in events)
    return Answer("number", total, f"total out-of-pocket charges after coverage for {entity!r}")


def resolve_relative_basket_total(ctx, entity: str, item: str) -> Answer | None:
    """Resolve a basket of items linked by base, relative, and sum-fractional prices."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    bases = [b for b in batches if b.kind == "basket-item-price"]
    ratios = [b for b in batches if b.kind == "basket-item-ratio"]
    sums = [b for b in batches if b.kind == "basket-item-sum-fraction"]
    if not bases and not ratios and not sums:
        return None

    # Confirm the asked buyer actually bought the requested basket group.
    bought_group = any(
        p.subject == entity
        and ctx.reg.word_in_category(p.verb, "purchase")
        and p.dobj == item
        for p in ctx.store.by_kind(Predication)
    )
    if not bought_group:
        return decline(f"no purchase of {item!r} by {entity!r} matches the priced items")

    if not bases:
        return decline("relative basket pricing needs at least one stated base price")
    currencies = {b.measure for b in bases if b.measure}
    if len(currencies) != 1:
        return decline("basket item prices must share one currency")

    prices: dict[str, float] = {}
    ordered_resolved: list[str] = []
    for b in sorted(bases, key=lambda r: (r.provenance.sentence, r.position)):
        if b.value < 0:
            return decline("item price must be nonnegative")
        if b.entity in prices and abs(prices[b.entity] - b.value) > 1e-6:
            return decline(f"conflicting prices for {b.entity!r}")
        prices[b.entity] = evaluate(str(b.value), {}, ctx.log, source="basket-item-base-price")
        if b.entity not in ordered_resolved:
            ordered_resolved.append(b.entity)

    pending_ratios = list(sorted(ratios, key=lambda r: (r.provenance.sentence, r.position)))
    pending_sums = list(sorted(sums, key=lambda r: (r.provenance.sentence, r.position)))
    assumptions: list[AnswerAssumption] = []

    changed = True
    while changed and (pending_ratios or pending_sums):
        changed = False
        still_ratios: list[BatchEvidence] = []
        for r in pending_ratios:
            std = r.container
            if not std:
                # Implicit standard: must be the unique previously resolved item
                # before this ratio in document order.
                earlier = [
                    b.entity for b in sorted(bases, key=lambda x: (x.provenance.sentence, x.position))
                    if (b.provenance.sentence, b.position) < (r.provenance.sentence, r.position)
                    and b.entity != r.entity
                ]
                if len(set(earlier)) == 1:
                    std = earlier[0]
            if std and std in prices:
                if r.value <= 0:
                    return decline("relative price multiplier must be positive")
                val = evaluate(
                    f"{prices[std]} * {r.value}", {}, ctx.log,
                    source="basket-item-relative-price",
                )
                if r.entity in prices and abs(prices[r.entity] - val) > 1e-6:
                    return decline(f"conflicting relative price for {r.entity!r}")
                prices[r.entity] = val
                ordered_resolved.append(r.entity)
                if r.marker == "times-more":
                    assumptions.append(
                        AnswerAssumption(
                            "times-more-expensive-as-multiple",
                            f"Interprets '{r.value:g} times more expensive' as {r.value:g}x the base price.",
                            (r.provenance.sentence,),
                        )
                    )
                changed = True
            else:
                still_ratios.append(r)
        pending_ratios = still_ratios

        still_sums: list[BatchEvidence] = []
        for s in pending_sums:
            a, b_item = s.container, s.marker
            if a in prices and b_item in prices:
                if s.value <= 0:
                    return decline("fractional item cost share must be positive")
                val = evaluate(
                    f"{s.value} * ({prices[a]} + {prices[b_item]})", {}, ctx.log,
                    source="basket-item-sum-fraction-price",
                )
                if s.entity in prices and abs(prices[s.entity] - val) > 1e-6:
                    return decline(f"conflicting fractional price for {s.entity!r}")
                prices[s.entity] = val
                ordered_resolved.append(s.entity)
                changed = True
            else:
                still_sums.append(s)
        pending_sums = still_sums

    if pending_ratios or pending_sums:
        return decline("unanchored or cyclic relative item prices")

    # Completeness guard: if the roster sentence lists explicit items after ':',
    # verify every listed purchase item received a resolved price.
    for prem in ctx.premises:
        if ":" not in prem.text:
            continue
        colon_idx = next((i for i, u in enumerate(prem.units) if u.surface == ":"), None)
        if colon_idx is None:
            continue
        for u in prem.units[colon_idx + 1 :]:
            if u.sense() != "noun":
                continue
            lemma = u.features.get("lemma", "")
            if ctx.reg.word_in_category(lemma, "quantity_container"):
                continue
            if ctx.reg.word_in_category(lemma, "purchase_item") and lemma not in prices:
                return decline(f"enumerated basket item {lemma!r} has no stated price")

    total = evaluate(
        " + ".join(str(prices[k]) for k in prices), {}, ctx.log,
        source="relative-basket-total",
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in (*bases, *ratios, *sums))
    return Answer(
        "number", total,
        f"sum of resolved basket item prices for {entity!r}'s {item}",
        assumptions=tuple(assumptions),
    )


def resolve_shared_and_sole_spend(ctx, entity: str, measure: str, ask_verb: str) -> Answer | None:
    """Resolve one participant's equal share of shared group purchases plus sole purchases."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    splits = [b for b in batches if b.kind == "shared-split-group"]
    if not splits:
        return None
    if not ctx.reg.word_in_category(ask_verb, "spend_verb") and not ctx.reg.word_in_category(
        ask_verb, "payment_verb"
    ):
        return decline("shared cost split requires a spending or payment ask")
    if measure != "currency" and not ctx.reg.word_in_category(measure, "currency"):
        return decline("shared cost split requires a currency ask")
    if len(splits) != 1 or splits[0].entity != entity:
        return decline(f"no unique shared cost split for {entity!r}")
    split = splits[0]
    if split.value <= 0 or not float(split.value).is_integer():
        return decline("shared split participant count must be a positive whole number")
    if split.attribute == "other":
        payers = evaluate(f"{split.value} + 1", {}, ctx.log, source="shared-split-payers")
    else:
        payers = evaluate(str(split.value), {}, ctx.log, source="shared-split-payers")
    if payers < 2:
        return decline("shared cost split requires at least two payers")

    measured_quotes = [b for b in batches if b.kind == "measured-item-amount"]
    sole_costs = [b for b in batches if b.kind == "sole-purchase-cost"]
    if any(s.entity != entity for s in sole_costs):
        return decline("sole purchase belongs to a different participant")

    shared_parts: list[float] = []
    for mq in measured_quotes:
        if mq.value <= 0 or mq.per_member <= 0:
            return decline("measured shared purchase must have positive quantity and unit price")
        shared_parts.append(
            evaluate(f"{mq.value} * {mq.per_member}", {}, ctx.log, source="shared-measured-purchase")
        )

    # Also include currency purchase quantities attributed to the plural group
    # (e.g. "They also buy $80 of condiments and propane...").
    for q in ctx.store.by_kind(Quantity):
        if (
            not q.is_state
            and q.entity != entity
            and ctx.reg.word_in_category(q.verb, "purchase")
            and ctx.reg.word_in_category(q.measure, "currency")
        ):
            shared_parts.append(evaluate(str(q.value), {}, ctx.log, source="shared-lump-purchase"))

    if not shared_parts:
        return decline("no shared purchases found to split")

    shared_total = (
        shared_parts[0]
        if len(shared_parts) == 1
        else evaluate(" + ".join(str(p) for p in shared_parts), {}, ctx.log, source="shared-group-total")
    )
    my_share = evaluate(f"{shared_total} / {payers}", {}, ctx.log, source="shared-equal-share")

    sole_parts: list[float] = []
    for sc in sole_costs:
        if sc.value < 0:
            return decline("sole purchase cost must be nonnegative")
        sole_parts.append(evaluate(str(sc.value), {}, ctx.log, source="sole-purchase-cost"))
    for exp in ctx.store.by_kind(Expenditure):
        if exp.entity == entity and exp.basis == "purchase" and not exp.provenance.modal:
            if exp.value < 0:
                return decline("sole purchase expenditure must be nonnegative")
            sole_parts.append(evaluate(str(exp.value), {}, ctx.log, source="sole-purchase-expenditure"))
    for q in ctx.store.by_kind(Quantity):
        if (
            not q.is_state
            and q.entity == entity
            and ctx.reg.word_in_category(q.verb, "purchase")
            and ctx.reg.word_in_category(q.measure, "currency")
        ):
            sole_parts.append(evaluate(str(q.value), {}, ctx.log, source="sole-lump-purchase"))

    if sole_parts:
        sole_sum = (
            sole_parts[0]
            if len(sole_parts) == 1
            else evaluate(" + ".join(str(p) for p in sole_parts), {}, ctx.log, source="sole-total")
        )
        total = evaluate(f"{my_share} + {sole_sum}", {}, ctx.log, source="shared-plus-sole-total")
    else:
        total = my_share

    ctx.log.consumed_batch_keys.update(b.key() for b in (*splits, *measured_quotes, *sole_costs))
    return Answer(
        "number", total,
        f"{entity!r}'s 1/{payers:g} share of {shared_total:g} plus sole expenses",
    )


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
                    f"{day_prices[ref_day]} * {rp.value}", {}, ctx.log,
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
            " + ".join(str(day_prices[d]) for d in visited_days), {}, ctx.log,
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
        "number", total,
        f"sum of {item_name} prices on {', '.join(visited_days)} for {entity!r}",
        assumptions=(assumed,),
    )
