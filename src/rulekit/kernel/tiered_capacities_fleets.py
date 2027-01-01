"""Phase 4 (GSM8K 201–300): Event guest supplies, tiered cycle consumption,
partitioned container capacities, sets with shortfalls, qualified pack
differences, superclass container fleets, and ordinal priced containers.
"""

from __future__ import annotations

from .answer import Answer
from .consumers.stated import decline
from .evaluate import evaluate
from .model import BatchEvidence, Quantity


def resolve_event_guest_supplies(ctx) -> Answer:
    """Attendees (invited + fractional companions) × courses × supply per course (r0=205)."""
    asked_item = ctx.query["measure"]
    batches = list(ctx.store.by_kind(BatchEvidence))
    invites = [
        q for q in ctx.store.by_kind(Quantity)
        if ctx.reg.word_in_category(q.verb, "invite_event_verb")
        and ctx.reg.word_in_category(q.measure, "person")
        and q.value > 0
    ]
    companions = [b for b in batches if b.kind == "event-guest-companion-fraction"]
    meals = [b for b in batches if b.kind == "event-meal-courses"]
    supplies = [b for b in batches if b.kind == "event-supply-per-course" and b.measure == asked_item]
    if len(invites) != 1 or len(meals) != 1 or len(supplies) != 1:
        return decline("event supply calculation requires invite count, meal courses, and supply-per-course rate")
    inv = invites[0]
    meal = meals[0]
    sup = supplies[0]
    if meal.container and sup.container and meal.container != sup.container:
        return decline("meal course unit disagrees with supply-per-course unit")

    base_guests = evaluate(str(inv.value), {}, ctx.log, source="event-invited-guests")
    total_guests = base_guests
    for comp in companions:
        if not 0.0 < comp.value <= 1.0 or comp.per_member <= 0:
            return decline("invalid guest companion fraction or companion count")
        extra = evaluate(
            f"{base_guests} * {comp.value} * {comp.per_member}",
            {}, ctx.log, source="event-companion-guests",
        )
        total_guests = evaluate(f"{total_guests} + {extra}", {}, ctx.log, source="event-total-guests")

    total_needed = evaluate(
        f"{total_guests} * {meal.value} * {sup.value}",
        {}, ctx.log, source="event-total-supplies",
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in (meal, sup, *companions))
    return Answer("number", total_needed, f"total {asked_item!r} needed for {total_guests:g} guests")


def resolve_tiered_cycle_resource(ctx) -> Answer:
    """Tiered cycle rates × counts + conditional extra cycles (r0=225)."""
    asked_unit = ctx.reg.plural_to_singular.get(ctx.query["unit"], ctx.query["unit"])
    asked_sub = ctx.query["substance"]
    batches = list(ctx.store.by_kind(BatchEvidence))
    rates = [
        b for b in batches
        if b.kind == "tiered-cycle-rate"
        and b.measure == asked_unit
        and b.container == asked_sub
    ]
    demands = [b for b in batches if b.kind == "tiered-cycle-demand"]
    extras = [b for b in batches if b.kind == "conditional-extra-cycle"]
    triggers = [b for b in batches if b.kind == "conditional-cycle-trigger"]
    if not rates or not demands or not any(r.entity for r in rates):
        return decline(f"tiered resource calculation needs rates and demands for {asked_unit!r} of {asked_sub!r}")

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
            evaluate(f"{d.value} * {rate_by_tier[d.attribute]}", {}, ctx.log, source=f"tier-{d.attribute}-usage")
        )

    if triggers or extras:
        if len(extras) != 1 or len(triggers) != 1:
            return decline("conditional extra cycle requires one rule and one trigger count")
        ex, tr = extras[0], triggers[0]
        if ex.measure != tr.measure:
            return decline(f"trigger treatment {tr.measure!r} disagrees with conditional additive {ex.measure!r}")
        tier_tokens = [
            tok for tok in ex.attribute.casefold().split()
            if ctx.reg.word_in_category(tok, "wash_tier_adjective")
        ]
        if len(tier_tokens) != 1 or tier_tokens[0] not in rate_by_tier:
            return decline(f"no unique rate tier declared in conditional extra cycle {ex.attribute!r}")
        extra_tier = tier_tokens[0]
        terms.append(
            evaluate(
                f"{tr.value} * {ex.value} * {rate_by_tier[extra_tier]}",
                {}, ctx.log, source="conditional-extra-cycle-usage",
            )
        )

    total = (
        terms[0]
        if len(terms) == 1
        else evaluate(" + ".join(str(t) for t in terms), {}, ctx.log, source="tiered-cycle-total")
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in (*rates, *demands, *extras, *triggers))
    return Answer("number", total, f"total {asked_unit!r} of {asked_sub!r} across tiered cycles")


def resolve_partitioned_container_total(ctx) -> Answer | None:
    """Partitioned container tiers (fraction + count + rest) × per-container items (r0=226)."""
    asked_item = ctx.reg.plural_to_singular.get(ctx.query["measure"], ctx.query["measure"])
    batches = list(ctx.store.by_kind(BatchEvidence))
    fracs = [b for b in batches if b.kind == "container-tier-fraction" and b.measure == asked_item]
    cnts = [b for b in batches if b.kind == "container-tier-count" and b.measure == asked_item]
    rests = [b for b in batches if b.kind == "container-tier-rest" and b.measure == asked_item]
    if not any((fracs, cnts, rests)):
        return None
    containers = sorted({b.container for b in fracs if b.container})
    if len(containers) != 1:
        return decline("partitioned container tiers require one named container kind")
    cont_kind = containers[0]
    asked_place = ctx.query.get("place")
    cont_qs = [
        q for q in ctx.store.by_kind(Quantity)
        if q.measure == cont_kind
        and ctx.reg.word_in_category(q.verb, "state")
        and q.value > 0
        and (not asked_place or q.entity == asked_place)
    ]
    if len(cont_qs) != 1:
        return decline(f"partitioned container tiers require one total count for {cont_kind!r}")
    total_containers = cont_qs[0].value

    used_containers = 0.0
    item_terms: list[float] = []
    for f in fracs:
        if not 0.0 < f.value < 1.0:
            return decline("container tier fraction must lie strictly between 0 and 1")
        n = evaluate(f"{total_containers} * {f.value}", {}, ctx.log, source="container-tier-frac-count")
        used_containers = evaluate(f"{used_containers} + {n}", {}, ctx.log, source="container-tier-used") if used_containers else n
        item_terms.append(evaluate(f"{n} * {f.per_member}", {}, ctx.log, source="container-tier-frac-items"))
    for c in cnts:
        n = evaluate(str(c.value), {}, ctx.log, source="container-tier-count")
        used_containers = evaluate(f"{used_containers} + {n}", {}, ctx.log, source="container-tier-used") if used_containers else n
        item_terms.append(evaluate(f"{n} * {c.per_member}", {}, ctx.log, source="container-tier-count-items"))

    if used_containers > total_containers + 1e-9:
        return decline("container tier counts exceed total containers")

    if len(rests) == 1:
        rem = evaluate(f"{total_containers} - {used_containers}", {}, ctx.log, source="container-tier-rest-count")
        if rem < -1e-9:
            return decline("negative remaining containers in tier partition")
        item_terms.append(evaluate(f"{rem} * {rests[0].per_member}", {}, ctx.log, source="container-tier-rest-items"))
    elif len(rests) > 1:
        return decline("multiple rest clauses in container tier partition")
    elif abs(used_containers - total_containers) > 1e-9:
        return decline("container tiers do not account for all containers")

    grand = (
        item_terms[0]
        if len(item_terms) == 1
        else evaluate(" + ".join(str(t) for t in item_terms), {}, ctx.log, source="partitioned-containers-total")
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in (*fracs, *cnts, *rests))
    return Answer("number", grand, f"total {asked_item!r} across partitioned {cont_kind!r} tiers")


def resolve_sets_reps_total(ctx) -> Answer:
    """Counted sets × reps per set +/- single-set adjustment (r0=233)."""
    asked_reps = ctx.query["measure"]
    batches = list(ctx.store.by_kind(BatchEvidence))
    plans = [b for b in batches if b.kind == "planned-sets-reps" and b.measure == asked_reps]
    adjs = [b for b in batches if b.kind == "set-rep-adjustment" and b.measure == asked_reps]
    if len(plans) != 1:
        return decline(f"sets total requires one planned sets-of-reps statement for {asked_reps!r}")
    plan = plans[0]
    planned_total = evaluate(f"{plan.value} * {plan.per_member}", {}, ctx.log, source="planned-sets-total")
    current = planned_total
    for adj in adjs:
        if ctx.reg.word_in_category(adj.verb, "less_dir"):
            if adj.value > plan.per_member:
                return decline("single-set shortfall exceeds planned reps per set")
            current = evaluate(f"{current} - {adj.value}", {}, ctx.log, source="sets-reps-after-shortfall")
        elif ctx.reg.word_in_category(adj.verb, "more_dir"):
            current = evaluate(f"{current} + {adj.value}", {}, ctx.log, source="sets-reps-after-surplus")
        else:
            return decline(f"unsupported repetition adjustment direction {adj.verb!r}")
    if current < 0:
        return decline("total repetitions cannot be negative")
    ctx.log.consumed_batch_keys.update(b.key() for b in (plan, *adjs))
    return Answer("number", current, f"total {asked_reps!r} completed")


def resolve_qualified_pack_difference(ctx) -> Answer | None:
    """Difference between two qualified pack lots × uniform per-pack size (r0=240)."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    lots = [b for b in batches if b.kind == "qualified-pack-lot"]
    if not lots:
        return None
    slot_a = ctx.match.slots.get("a") if ctx.match else None
    slot_b = ctx.match.slots.get("b") if ctx.match else None
    qual_a = slot_a.features.get("qualifier") if slot_a is not None else None
    qual_b = slot_b.features.get("qualifier") if slot_b is not None else None
    measure_a = ctx.reg.plural_to_singular.get(ctx.query["a"], ctx.query["a"])
    measure_b = ctx.reg.plural_to_singular.get(ctx.query["b"], ctx.query["b"])
    if measure_a != measure_b or not qual_a or not qual_b or qual_a == qual_b:
        return decline("qualified pack difference requires two distinct qualifiers on the same item")
    holder = ctx.query.get("holder")
    lot_a = [b for b in lots if b.measure == measure_a and b.attribute == qual_a and (not holder or b.entity == holder)]
    lot_b = [b for b in lots if b.measure == measure_b and b.attribute == qual_b and (not holder or b.entity == holder)]
    if len(lot_a) != 1 or len(lot_b) != 1 or lot_a[0].container != lot_b[0].container:
        return decline("qualified pack difference requires one lot per requested variant")
    pkg = lot_a[0].container
    per_qs = [
        q for q in ctx.store.by_kind(Quantity)
        if q.entity == pkg and q.measure == measure_a and q.value > 0
    ]
    if len(per_qs) != 1:
        return decline(f"qualified pack difference requires one uniform item count per {pkg!r}")
    per = per_qs[0]
    ta = evaluate(f"{lot_a[0].value} * {per.value}", {}, ctx.log, source=f"qualified-pack-{qual_a}")
    tb = evaluate(f"{lot_b[0].value} * {per.value}", {}, ctx.log, source=f"qualified-pack-{qual_b}")
    if ta < tb:
        return decline(f"{qual_a!r} lot count ({ta:g}) is smaller than {qual_b!r} ({tb:g})")
    diff = evaluate(f"{ta} - {tb}", {}, ctx.log, source="qualified-pack-difference")
    ctx.log.consumed_batch_keys.update(b.key() for b in (lot_a[0], lot_b[0]))
    return Answer("number", diff, f"{qual_a} minus {qual_b} {measure_a!r} across {pkg!r}s")


def resolve_superclass_container_fleet_total(ctx) -> Answer:
    """Sum heterogeneous container fleets verified under a declared superclass (r0=245)."""
    super_cls = ctx.query["super_class"]
    c1 = ctx.reg.plural_to_singular.get(ctx.query["c1"], ctx.query["c1"])
    c2 = ctx.reg.plural_to_singular.get(ctx.query["c2"], ctx.query["c2"])
    fleets = [b for b in ctx.store.by_kind(BatchEvidence) if b.kind == "container-fleet-contents"]
    f1 = [b for b in fleets if b.container == c1]
    f2 = [b for b in fleets if b.container == c2]
    if len(f1) != 1 or len(f2) != 1:
        return decline(f"superclass fleet total requires one fleet statement each for {c1!r} and {c2!r}")
    used = [f1[0], f2[0]]
    for f in used:
        if not ctx.reg.word_in_category(f.measure, super_cls):
            return decline(f"{f.measure!r} is not a declared subtype of {super_cls!r}")
    t1 = evaluate(f"{f1[0].value} * {f1[0].per_member}", {}, ctx.log, source=f"fleet-{c1}-items")
    t2 = evaluate(f"{f2[0].value} * {f2[0].per_member}", {}, ctx.log, source=f"fleet-{c2}-items")
    total = evaluate(f"{t1} + {t2}", {}, ctx.log, source="superclass-fleet-total")
    ctx.log.consumed_batch_keys.update(b.key() for b in used)
    return Answer("number", total, f"total {super_cls!r} across {c1!r}s and {c2!r}s")


def resolve_ordinal_container_purchase_total(ctx) -> Answer:
    """Uniform count bought from each ordinal priced container (r0=280)."""
    asked_unit = ctx.reg.plural_to_singular.get(ctx.query["unit"], ctx.query["unit"])
    asked_item = ctx.reg.plural_to_singular.get(ctx.query["measure"], ctx.query["measure"])
    batches = list(ctx.store.by_kind(BatchEvidence))
    prices = [
        b for b in batches
        if b.kind == "ordinal-container-item-price"
        and b.measure == asked_item
        and b.site == asked_unit
    ]
    buys = [b for b in batches if b.kind == "uniform-buy-from-each-container" and b.measure == asked_item]
    if not prices or len(buys) != 1:
        return decline(f"ordinal container purchase total requires priced containers and uniform buy count for {asked_item!r}")
    buy = buys[0]
    matching_prices = [p for p in prices if p.container == buy.container]
    if not matching_prices or len({p.attribute for p in matching_prices}) != len(matching_prices):
        return decline("ordinal containers must have distinct ordinal positions matching bought container")
    # If the shop declared a total count of these containers, ensure every container is priced.
    box_qs = [
        q for q in ctx.store.by_kind(Quantity)
        if q.measure == buy.container and ctx.reg.word_in_category(q.verb, "state") and q.value > 0
    ]
    if len(box_qs) == 1 and int(box_qs[0].value) != len(matching_prices):
        return decline("number of priced ordinal containers does not match stated container count")

    subtotals = [
        evaluate(f"{buy.value} * {p.value}", {}, ctx.log, source=f"ordinal-{p.attribute}-box-cost")
        for p in matching_prices
    ]
    total = (
        subtotals[0]
        if len(subtotals) == 1
        else evaluate(" + ".join(str(s) for s in subtotals), {}, ctx.log, source="ordinal-containers-total-cost")
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in (buy, *matching_prices))
    return Answer("number", total, f"total {asked_unit!r} for {asked_item!r} bought from {len(matching_prices)} {buy.container!r}s")
