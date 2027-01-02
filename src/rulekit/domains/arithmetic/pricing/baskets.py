"""Infer basket costs, equal expenditures and unit prices from linked purchases."""

from __future__ import annotations

from ....kernel.answer import Answer, AnswerAssumption
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import decline, singular_form
from ....kernel.model import BatchEvidence, Predication, Quantity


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
        p.subject == entity and ctx.reg.word_in_category(p.verb, "purchase") and p.dobj == item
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
                    b.entity
                    for b in sorted(bases, key=lambda x: (x.provenance.sentence, x.position))
                    if (b.provenance.sentence, b.position) < (r.provenance.sentence, r.position)
                    and b.entity != r.entity
                ]
                if len(set(earlier)) == 1:
                    std = earlier[0]
            if std and std in prices:
                if r.value <= 0:
                    return decline("relative price multiplier must be positive")
                val = evaluate(
                    f"{prices[std]} * {r.value}",
                    {},
                    ctx.log,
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
                    f"{s.value} * ({prices[a]} + {prices[b_item]})",
                    {},
                    ctx.log,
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
        " + ".join(str(prices[k]) for k in prices),
        {},
        ctx.log,
        source="relative-basket-total",
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in (*bases, *ratios, *sums))
    return Answer(
        "number",
        total,
        f"sum of resolved basket item prices for {entity!r}'s {item}",
        assumptions=tuple(assumptions),
    )


@consumer(
    "remaining-subset-unit-price", batch_kinds=(
        "lot-total-cost", "subset-unit-price", "uniform-cost-policy",
    ),
    fact_kinds=(),
)
def resolve_remaining_subset_unit_price(ctx) -> Answer:
    """Recover uniform unit price of remaining items from lot total less priced subset."""
    asked_item = singular_form(ctx.reg, ctx.query["item"])
    rem_count = float(ctx.query["remaining_count"])
    batches = list(ctx.store.by_kind(BatchEvidence))
    policies = [b for b in batches if b.kind == "uniform-cost-policy"]
    if len(policies) != 1:
        return decline("remaining subset unit price requires a uniform-price condition")
    lots = [b for b in batches if b.kind == "lot-total-cost" and b.measure == asked_item]
    subsets = [b for b in batches if b.kind == "subset-unit-price" and b.measure == asked_item]
    if len(lots) != 1 or not subsets:
        return decline(
            f"remaining subset unit price needs one lot total and priced subset for {asked_item!r}"
        )
    lot = lots[0]
    currency = lot.container
    if any(s.container != currency for s in subsets):
        return decline("lot total and subset prices must share one currency")
    total_qty = lot.per_member
    subset_qty = (
        subsets[0].per_member
        if len(subsets) == 1
        else evaluate(" + ".join(str(s.per_member) for s in subsets), {}, ctx.log, source="subset-qty-sum")
    )
    implied_rem = evaluate(f"{total_qty} - {subset_qty}", {}, ctx.log, source="remaining-subset-count")
    if abs(implied_rem - rem_count) > 1e-6 or rem_count <= 0:
        return decline("asked remaining item count disagrees with lot total minus priced subset")
    subset_costs = [
        evaluate(f"{s.per_member} * {s.value}", {}, ctx.log, source="subset-subtotal") for s in subsets
    ]
    subset_total = (
        subset_costs[0]
        if len(subset_costs) == 1
        else evaluate(" + ".join(str(c) for c in subset_costs), {}, ctx.log, source="subset-cost-total")
    )
    residual = evaluate(f"{lot.value} - {subset_total}", {}, ctx.log, source="remaining-subset-cost")
    if residual <= 0:
        return decline("remaining subset cost must be positive")
    unit_price = evaluate(f"{residual} / {rem_count}", {}, ctx.log, source="remaining-subset-unit-price")
    ctx.log.consumed_batch_keys.add(lot.key())
    ctx.log.consumed_batch_keys.update(p.key() for p in policies)
    ctx.log.consumed_batch_keys.update(s.key() for s in subsets)
    return Answer("number", unit_price, f"uniform unit price of remaining {rem_count:g} {asked_item}")


def resolve_equal_spend_item_cost(ctx) -> Answer | None:
    """Recover an unpriced item's cost by equating two buyers' total spends."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    pairs = [b for b in batches if b.kind == "equal-spend-pair"]
    if not pairs:
        return None
    item_slot = ctx.match.slots.get("item") if ctx.match else None
    entity = ctx.query.get("entity") or (item_slot.features.get("owner") if item_slot is not None else None)
    if not entity:
        return decline("equal-spend item cost requires an owned item subject")
    asked_item = singular_form(ctx.reg, ctx.query["item"])
    if len(pairs) != 1:
        return decline("equal-spend item cost requires one equal-spend statement")
    priced = [b for b in batches if b.kind == "equal-spend-line-priced"]
    unpriced = [b for b in batches if b.kind == "equal-spend-line-unpriced"]
    target_unpriced = [u for u in unpriced if u.entity == entity and u.measure == asked_item]
    if len(target_unpriced) != 1 or len(unpriced) != 1:
        return decline(f"equal-spend balance requires exactly one unpriced {asked_item!r} for {entity!r}")
    all_buyers = sorted({b.entity for b in (*priced, *unpriced) if b.entity})
    if len(all_buyers) != 2 or entity not in all_buyers:
        return decline("equal-spend balance requires exactly two buyers")
    other = next(e for e in all_buyers if e != entity)
    other_lines = [b for b in priced if b.entity == other]
    entity_lines = [b for b in priced if b.entity == entity]
    if not other_lines:
        return decline(f"no priced items found for comparison buyer {other!r}")
    currencies = {b.measure for b in (*other_lines, *entity_lines) if b.measure}
    if len(currencies) != 1:
        return decline("all buyers' priced items must share one currency")

    def _sum_lines(lines: list[BatchEvidence], label: str) -> float:
        parts = [
            evaluate(f"{ln.per_member} * {ln.value}", {}, ctx.log, source=f"{label}-line")
            if ln.per_member != 1.0
            else evaluate(str(ln.value), {}, ctx.log, source=f"{label}-line")
            for ln in lines
        ]
        if not parts:
            return 0.0
        return (
            parts[0]
            if len(parts) == 1
            else evaluate(" + ".join(str(p) for p in parts), {}, ctx.log, source=f"{label}-total")
        )

    other_total = _sum_lines(other_lines, "equal-spend-other")
    entity_known = _sum_lines(entity_lines, "equal-spend-self")
    cost = evaluate(f"{other_total} - {entity_known}", {}, ctx.log, source="equal-spend-unpriced-cost")
    if cost <= 0:
        return decline("derived unpriced item cost must be positive")
    ctx.log.consumed_batch_keys.update(b.key() for b in (*pairs, *priced, *unpriced))
    return Answer("number", cost, f"cost of {entity!r}'s {asked_item!r} from equal spend with {other!r}")


@consumer(
    "service-and-purchase-change",
    batch_kinds=("impersonal-service-rate", "planned-extent-service", "planned-unit-purchase"),
    fact_kinds=("Quantity",),
)
def resolve_service_and_purchase_change(ctx) -> Answer:
    """Compute cash change after combining impersonal reproduction service + planned purchases."""
    entity = ctx.query["entity"]
    batches = list(ctx.store.by_kind(BatchEvidence))
    tenders = [
        q
        for q in ctx.store.by_kind(Quantity)
        if q.entity == entity
        and not q.is_state
        and ctx.reg.word_in_category(q.verb, "tender_verb")
        and ctx.reg.word_in_category(q.measure, "currency")
    ]
    if len(tenders) != 1:
        return decline("conditional tender change requires an explicit cash tender premise")
    tender = tenders[0]
    tender_val = tender.value
    tender_unit = singular_form(ctx.reg, tender.measure)

    rates = [b for b in batches if b.kind == "impersonal-service-rate"]
    services = [b for b in batches if b.kind == "planned-extent-service" and b.entity == entity]
    purchases = [b for b in batches if b.kind == "planned-unit-purchase" and b.entity == entity]
    if not services and not purchases:
        return decline(f"no planned services or purchases found for {entity!r}")

    cost_parts: list[float] = []
    consumed: list[BatchEvidence] = []

    for svc in services:
        matching = [r for r in rates if r.verb == svc.verb and r.measure == svc.measure]
        if len(matching) != 1:
            return decline(f"service {svc.verb!r}/{svc.measure!r} needs one matching per-unit rate")
        rate = matching[0]
        if rate.container != tender_unit:
            return decline("service rate currency disagrees with tender currency")
        total_units = evaluate(f"{svc.value} * {svc.per_member}", {}, ctx.log, source="service-total-units")
        unit_rate = (
            rate.value
            if rate.per_member == 1.0
            else evaluate(f"{rate.value} / {rate.per_member}", {}, ctx.log, source="service-unit-rate")
        )
        svc_cost = evaluate(f"{total_units} * {unit_rate}", {}, ctx.log, source="service-total-cost")
        cost_parts.append(svc_cost)
        consumed.extend((svc, rate))

    for pur in purchases:
        if pur.container != tender_unit:
            return decline("planned purchase currency disagrees with tender currency")
        pur_cost = evaluate(f"{pur.value} * {pur.per_member}", {}, ctx.log, source="planned-purchase-cost")
        cost_parts.append(pur_cost)
        consumed.append(pur)

    total_cost = (
        cost_parts[0]
        if len(cost_parts) == 1
        else evaluate(" + ".join(str(p) for p in cost_parts), {}, ctx.log, source="combined-order-cost")
    )
    if total_cost > tender_val:
        return decline("tendered cash is insufficient to cover total planned cost")
    change = evaluate(f"{tender_val} - {total_cost}", {}, ctx.log, source="conditional-tender-change")
    ctx.log.consumed_batch_keys.update(b.key() for b in consumed)
    return Answer("number", change, f"change for {entity!r} from {tender_val:g} {tender_unit}")
