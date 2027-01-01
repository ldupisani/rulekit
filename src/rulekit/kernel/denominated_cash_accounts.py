"""Phase 1 (GSM8K 201–300): Denominated cash, purchase residuals, equal-spend
balances, change-implied consumption rates, and impersonal service + tender change.
"""

from __future__ import annotations

from .answer import Answer
from .consumers.stated import decline
from .evaluate import evaluate
from .model import BatchEvidence, Quantity
from .rate_calculation import convert_duration


def _sum_denominated_cash(ctx, entity: str) -> tuple[float, str, list[BatchEvidence]] | None:
    """Sum all `denominated-cash-component` facts for `entity` in one currency."""
    comps = [
        b for b in ctx.store.by_kind(BatchEvidence)
        if b.kind == "denominated-cash-component" and b.entity == entity
    ]
    if not comps:
        return None
    currencies = {c.measure for c in comps if c.measure}
    if len(currencies) != 1:
        return None
    currency = next(iter(currencies))
    expr = " + ".join(str(c.value) for c in comps)
    total = comps[0].value if len(comps) == 1 else evaluate(
        expr, {}, ctx.log, source="denominated-cash-total"
    )
    if len(comps) == 1:
        evaluate(str(comps[0].value), {}, ctx.log, source="denominated-cash-total")
    ctx.log.consumed_batch_keys.update(c.key() for c in comps)
    return total, currency, comps


def resolve_denominated_cash_total(
    ctx, entity: str, measure: str, ask_verb: str = ""
) -> Answer | None:
    """Total denominated cash holding for one participant ('How much money does X have?')."""
    if not (
        measure == "currency"
        or ctx.reg.word_in_category(measure, "currency")
        or ctx.reg.word_in_category(measure, "mass_currency_noun")
    ):
        return None
    if ask_verb and not ctx.reg.word_in_category(ask_verb, "state"):
        return None
    has_any = any(
        ev.kind == "denominated-cash-component" and ev.entity == entity
        for ev in ctx.store.by_kind(BatchEvidence)
    )
    if not has_any:
        return None
    # Decline if other currency events also apply to this entity so we never drop them.
    if any(
        q.entity == entity and ctx.reg.word_in_category(q.measure, "currency")
        for q in ctx.store.by_kind(Quantity)
    ):
        return None
    res = _sum_denominated_cash(ctx, entity)
    if res is None:
        return decline(f"ambiguous denominated cash holdings for {entity!r}")
    total, cur, _ = res
    if measure not in ("currency",) and not ctx.reg.word_in_category(measure, "mass_currency_noun") and measure != cur:
        return decline(f"denominated cash currency {cur!r} disagrees with asked {measure!r}")
    return Answer("number", total, f"denominated cash total for {entity!r} in {cur}")


def resolve_denominated_cash_left(
    ctx, entity: str, currency: str | None = None
) -> Answer | None:
    """Remaining cash after deducting flat currency spends from denominated cash holdings."""
    has_any = any(
        ev.kind == "denominated-cash-component" and ev.entity == entity
        for ev in ctx.store.by_kind(BatchEvidence)
    )
    if not has_any:
        return None
    from .model import Price

    if list(ctx.store.by_kind(Price)):
        return None
    res = _sum_denominated_cash(ctx, entity)
    if res is None:
        return decline(f"ambiguous denominated cash holdings for {entity!r}")
    total, cur, _ = res
    if currency and currency != "currency" and cur != currency:
        return decline(f"denominated cash currency {cur!r} disagrees with asked {currency!r}")
    spends = [
        q for q in ctx.store.by_kind(Quantity)
        if q.entity == entity
        and q.measure == cur
        and not q.is_state
        and (
            ctx.reg.word_in_category(q.verb, "spend_verb")
            or ctx.reg.word_in_category(q.verb, "lose")
        )
    ]
    if not spends:
        return Answer("number", total, f"denominated cash balance for {entity!r} in {cur}")
    spent_total = (
        evaluate(str(spends[0].value), {}, ctx.log, source="denominated-cash-spend")
        if len(spends) == 1
        else evaluate(" + ".join(str(q.value) for q in spends), {}, ctx.log, source="denominated-cash-spend")
    )
    if spent_total > total:
        return decline("spending exceeds denominated cash balance")
    rem = evaluate(f"{total} - {spent_total}", {}, ctx.log, source="denominated-cash-left")
    return Answer("number", rem, f"denominated cash remaining for {entity!r} in {cur}")


def resolve_denominated_cash_difference(
    ctx, a: str, b: str, measure: str
) -> Answer | None:
    """Difference between two entities' multi-denomination cash holdings."""
    if not (
        measure == "currency"
        or ctx.reg.word_in_category(measure, "currency")
        or ctx.reg.word_in_category(measure, "mass_currency_noun")
    ):
        return None
    has_any = any(
        ev.kind == "denominated-cash-component" and ev.entity in (a, b)
        for ev in ctx.store.by_kind(BatchEvidence)
    )
    if not has_any:
        return None

    res_a = _sum_denominated_cash(ctx, a)
    res_b = _sum_denominated_cash(ctx, b)
    if res_a is None or res_b is None:
        return decline("both entities need unambiguous denominated cash holdings")
    tot_a, cur_a, _ = res_a
    tot_b, cur_b, _ = res_b
    if cur_a != cur_b:
        return decline("denominated cash holdings must share one currency")
    diff = evaluate(f"{tot_a} - {tot_b}", {}, ctx.log, source="denominated-cash-difference")
    if diff < 0:
        return decline(f"{a!r} does not have more {cur_a} than {b!r}")
    return Answer("number", diff, f"denominated cash difference ({a!r} - {b!r})")


def resolve_remaining_subset_unit_price(ctx) -> Answer:
    """Recover uniform unit price of remaining items from lot total less priced subset."""
    asked_item = ctx.reg.plural_to_singular.get(ctx.query["item"], ctx.query["item"])
    rem_count = float(ctx.query["remaining_count"])
    batches = list(ctx.store.by_kind(BatchEvidence))
    policies = [b for b in batches if b.kind == "uniform-cost-policy"]
    if len(policies) != 1:
        return decline("remaining subset unit price requires a uniform-price condition")
    lots = [b for b in batches if b.kind == "lot-total-cost" and b.measure == asked_item]
    subsets = [b for b in batches if b.kind == "subset-unit-price" and b.measure == asked_item]
    if len(lots) != 1 or not subsets:
        return decline(f"remaining subset unit price needs one lot total and priced subset for {asked_item!r}")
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
        evaluate(f"{s.per_member} * {s.value}", {}, ctx.log, source="subset-subtotal")
        for s in subsets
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
    asked_item = ctx.reg.plural_to_singular.get(ctx.query["item"], ctx.query["item"])
    if len(pairs) != 1:
        return decline("equal-spend item cost requires one equal-spend statement")
    priced = [b for b in batches if b.kind == "equal-spend-line-priced"]
    unpriced = [b for b in batches if b.kind == "equal-spend-line-unpriced"]
    target_unpriced = [
        u for u in unpriced if u.entity == entity and u.measure == asked_item
    ]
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


def resolve_cash_change_consumption_rate(ctx) -> Answer:
    """Derive average periodic consumption from (cash - change) / unit_price / duration."""
    if ctx.local("reporting-period", "input") is None:
        return decline("average consumption rate requires a reporting period")
    entity = ctx.query["entity"]
    asked_unit = ctx.reg.plural_to_singular.get(ctx.query["unit"], ctx.query["unit"])
    per_unit = ctx.reg.plural_to_singular.get(ctx.query["per_unit"], ctx.query["per_unit"])
    batches = list(ctx.store.by_kind(BatchEvidence))

    # Opening cash: either multi-denomination bills or one currency Quantity holding.
    cash_res = _sum_denominated_cash(ctx, entity)
    if cash_res is not None:
        cash_total, currency, _ = cash_res
    else:
        holdings = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == entity
            and ctx.reg.word_in_category(q.measure, "currency")
            and ctx.reg.word_in_category(q.verb, "state")
        ]
        if len(holdings) != 1:
            return decline(f"consumption rate requires one unambiguous opening cash balance for {entity!r}")
        cash_total = evaluate(str(holdings[0].value), {}, ctx.log, source="opening-cash")
        currency = holdings[0].measure

    changes = [b for b in batches if b.kind == "purchase-change-remaining" and b.entity == entity]
    prices = [b for b in batches if b.kind == "measure-unit-price"]
    spans = [b for b in batches if b.kind == "consume-over-duration" and b.entity == entity]
    if len(changes) != 1 or len(prices) != 1 or len(spans) != 1:
        return decline("consumption rate requires one change amount, one per-measure price, and one consumption span")
    chg, price, span = changes[0], prices[0], spans[0]
    if chg.measure != currency or price.attribute != currency:
        return decline("cash, change, and unit price currencies must match")
    if price.measure != span.measure:
        return decline("priced good and consumed good must match")
    if price.container != asked_unit:
        return decline(f"asked unit {asked_unit!r} does not match price unit {price.container!r}")
    if chg.value < 0 or chg.value >= cash_total or price.value <= 0:
        return decline("spent amount and unit price must be positive")

    spent = evaluate(f"{cash_total} - {chg.value}", {}, ctx.log, source="cash-minus-change-spend")
    qty = evaluate(f"{spent} / {price.value}", {}, ctx.log, source="implied-purchased-measure")
    periods = convert_duration(
        span.value, span.container, per_unit, ctx.reg, ctx.log,
        source="consumption-duration-convert", allow_cadence=True,
    )
    if periods is None or periods <= 0:
        return decline(f"cannot convert {span.container!r} to {per_unit!r}")
    avg_rate = evaluate(f"{qty} / {periods}", {}, ctx.log, source="average-consumption-per-period")
    ctx.log.consumed_batch_keys.update(b.key() for b in (chg, price, span))
    return Answer("number", avg_rate, f"average {asked_unit} per {per_unit} for {entity!r}")


def resolve_service_and_purchase_change(ctx) -> Answer:
    """Compute cash change after combining impersonal reproduction service + planned purchases."""
    entity = ctx.query["entity"]
    batches = list(ctx.store.by_kind(BatchEvidence))
    tenders = [
        q for q in ctx.store.by_kind(Quantity)
        if q.entity == entity
        and not q.is_state
        and ctx.reg.word_in_category(q.verb, "tender_verb")
        and ctx.reg.word_in_category(q.measure, "currency")
    ]
    if len(tenders) != 1:
        return decline("conditional tender change requires an explicit cash tender premise")
    tender = tenders[0]
    tender_val = tender.value
    tender_unit = ctx.reg.plural_to_singular.get(tender.measure, tender.measure)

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
        total_units = evaluate(
            f"{svc.value} * {svc.per_member}", {}, ctx.log, source="service-total-units"
        )
        unit_rate = (
            rate.value
            if rate.per_member == 1.0
            else evaluate(f"{rate.value} / {rate.per_member}", {}, ctx.log, source="service-unit-rate")
        )
        svc_cost = evaluate(
            f"{total_units} * {unit_rate}", {}, ctx.log, source="service-total-cost"
        )
        cost_parts.append(svc_cost)
        consumed.extend((svc, rate))

    for pur in purchases:
        if pur.container != tender_unit:
            return decline("planned purchase currency disagrees with tender currency")
        pur_cost = evaluate(
            f"{pur.value} * {pur.per_member}", {}, ctx.log, source="planned-purchase-cost"
        )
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
