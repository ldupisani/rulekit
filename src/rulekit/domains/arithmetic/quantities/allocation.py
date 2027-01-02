"""Allocate lengths, lots and counts over fractions, participants and ordered containers."""

from __future__ import annotations

from ....kernel.answer import Answer
from ....kernel.consumers import consumer, when_any_batch
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import decline, matching_participant, singular_form
from ....kernel.model import BatchEvidence, Quantity, RegionEvidence
from ....kernel.quantity_account import directed_difference
from ....kernel.rate_calculation import convert_units
from ....kernel.resource_equations import FractionalAllocation, FractionBasis


@consumer(
    "cut-length-remainder",
    applicable=when_any_batch("cut-length-into-sections"),
    batch_kinds=("cut-length-into-sections", "sequential-fraction-removal"),
    fact_kinds=("RegionEvidence",),
    applicable_kinds=("cut-length-into-sections",),
)
def resolve_cut_length_remainder(ctx) -> Answer:
    """Remaining sections or length after cutting a length and removing sequential fractions."""
    mode = ctx.query["mode"]
    entity = ctx.query["entity"]

    regions = [
        r for r in ctx.store.by_kind(RegionEvidence) if r.stage == "opening" and r.quantity == "length"
    ]
    if len(regions) != 1:
        return decline("cut-length remainder requires one opening length measurement")
    opening = regions[0]

    batches = list(ctx.store.by_kind(BatchEvidence))
    cuts = matching_participant([b for b in batches if b.kind == "cut-length-into-sections"], entity, ctx.reg)
    rems = matching_participant(
        [b for b in batches if b.kind == "sequential-fraction-removal"], entity, ctx.reg
    )
    if len(cuts) != 1 or not rems:
        return decline(
            "cut-length remainder requires one cut specification and at least one fractional removal"
        )
    cut = cuts[0]

    opening_in_cut = convert_units(
        opening.value, opening.unit, cut.measure, ctx.reg, ctx.log, source="cut-opening-unit"
    )
    if opening_in_cut is None or cut.value <= 0:
        return decline(f"cannot convert {opening.unit!r} to cut unit {cut.measure!r}")
    current = evaluate(f"{opening_in_cut} / {cut.value}", {}, ctx.log, source="cut-initial-sections")

    allocation = FractionalAllocation(current, ctx.log)
    ordered_rems = sorted(rems, key=lambda b: (b.provenance.sentence, b.position))
    for step_idx, rem in enumerate(ordered_rems, start=1):
        if not (0.0 < rem.fraction < 1.0):
            return decline("removal fraction must be strictly between 0 and 1")
        allocation.allocate(rem.fraction, FractionBasis.REMAINDER, source=f"cut-removal-{step_idx}")
    current = allocation.balance

    ctx.log.consumed_component_keys.add(opening.key())
    ctx.log.consumed_batch_keys.update(b.key() for b in (cut, *ordered_rems))

    if mode == "sections":
        asked_sec = singular_form(ctx.reg, ctx.query["section"])
        if asked_sec != cut.container:
            return decline(f"asked unit {asked_sec!r} differs from cut unit {cut.container!r}")
        return Answer("number", current, f"remaining {asked_sec}s on hand")

    if mode == "length":
        asked_unit = singular_form(ctx.reg, ctx.query["unit"])
        asked_mat = singular_form(ctx.reg, ctx.query["material"])
        if asked_mat != opening.material:
            return decline(f"asked material {asked_mat!r} differs from opening material {opening.material!r}")
        rem_len_cut = evaluate(f"{current} * {cut.value}", {}, ctx.log, source="cut-remaining-length")
        rem_len = convert_units(
            rem_len_cut, cut.measure, asked_unit, ctx.reg, ctx.log, source="cut-remaining-length-unit"
        )
        if rem_len is None:
            return decline(f"cannot convert {cut.measure!r} into {asked_unit!r}")
        return Answer("number", rem_len, f"remaining {asked_unit}s of {asked_mat} on hand")

    return decline("unsupported cut-length remainder mode")


@consumer(
    "event-guest-supplies",
    batch_kinds=("event-guest-companion-fraction", "event-meal-courses", "event-supply-per-course"),
    fact_kinds=("Quantity",),
)
def resolve_event_guest_supplies(ctx) -> Answer:
    """Attendees (invited + fractional companions) × courses × supply per course."""
    asked_item = ctx.query["measure"]
    batches = list(ctx.store.by_kind(BatchEvidence))
    invites = [
        q
        for q in ctx.store.by_kind(Quantity)
        if ctx.reg.word_in_category(q.verb, "invite_event_verb")
        and ctx.reg.word_in_category(q.measure, "person")
        and q.value > 0
    ]
    companions = [b for b in batches if b.kind == "event-guest-companion-fraction"]
    meals = [b for b in batches if b.kind == "event-meal-courses"]
    supplies = [b for b in batches if b.kind == "event-supply-per-course" and b.measure == asked_item]
    if len(invites) != 1 or len(meals) != 1 or len(supplies) != 1:
        return decline(
            "event supply calculation requires invite count, meal courses, and supply-per-course rate"
        )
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
            {},
            ctx.log,
            source="event-companion-guests",
        )
        total_guests = evaluate(f"{total_guests} + {extra}", {}, ctx.log, source="event-total-guests")

    total_needed = evaluate(
        f"{total_guests} * {meal.value} * {sup.value}",
        {},
        ctx.log,
        source="event-total-supplies",
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in (meal, sup, *companions))
    return Answer("number", total_needed, f"total {asked_item!r} needed for {total_guests:g} guests")


def resolve_qualified_pack_difference(ctx) -> Answer | None:
    """Difference between two qualified pack lots × uniform per-pack size."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    lots = [b for b in batches if b.kind == "qualified-pack-lot"]
    if not lots:
        return None
    slot_a = ctx.match.slots.get("a") if ctx.match else None
    slot_b = ctx.match.slots.get("b") if ctx.match else None
    qual_a = slot_a.features.get("qualifier") if slot_a is not None else None
    qual_b = slot_b.features.get("qualifier") if slot_b is not None else None
    measure_a = singular_form(ctx.reg, ctx.query["a"])
    measure_b = singular_form(ctx.reg, ctx.query["b"])
    if measure_a != measure_b or not qual_a or not qual_b or qual_a == qual_b:
        return decline("qualified pack difference requires two distinct qualifiers on the same item")
    holder = ctx.query.get("holder")
    lot_a = [
        b
        for b in lots
        if b.measure == measure_a and b.attribute == qual_a and (not holder or b.entity == holder)
    ]
    lot_b = [
        b
        for b in lots
        if b.measure == measure_b and b.attribute == qual_b and (not holder or b.entity == holder)
    ]
    if len(lot_a) != 1 or len(lot_b) != 1 or lot_a[0].container != lot_b[0].container:
        return decline("qualified pack difference requires one lot per requested variant")
    pkg = lot_a[0].container
    per_qs = [
        q for q in ctx.store.by_kind(Quantity) if q.entity == pkg and q.measure == measure_a and q.value > 0
    ]
    if len(per_qs) != 1:
        return decline(f"qualified pack difference requires one uniform item count per {pkg!r}")
    per = per_qs[0]
    ta = evaluate(f"{lot_a[0].value} * {per.value}", {}, ctx.log, source=f"qualified-pack-{qual_a}")
    tb = evaluate(f"{lot_b[0].value} * {per.value}", {}, ctx.log, source=f"qualified-pack-{qual_b}")
    answer = directed_difference(ctx, (qual_a, ta), (qual_b, tb), source="qualified-pack-difference")
    if answer.committed:
        ctx.log.consumed_batch_keys.update(b.key() for b in (lot_a[0], lot_b[0]))
    return answer


@consumer(
    "ordinal-container-purchase-total",
    batch_kinds=("ordinal-container-item-price", "uniform-buy-from-each-container"),
    fact_kinds=("Quantity",),
)
def resolve_ordinal_container_purchase_total(ctx) -> Answer:
    """Uniform count bought from each ordinal priced container."""
    asked_unit = singular_form(ctx.reg, ctx.query["unit"])
    asked_item = singular_form(ctx.reg, ctx.query["measure"])
    batches = list(ctx.store.by_kind(BatchEvidence))
    prices = [
        b
        for b in batches
        if b.kind == "ordinal-container-item-price" and b.measure == asked_item and b.site == asked_unit
    ]
    buys = [b for b in batches if b.kind == "uniform-buy-from-each-container" and b.measure == asked_item]
    if not prices or len(buys) != 1:
        return decline(
            f"ordinal container purchase total requires priced containers and uniform buy count for {asked_item!r}"
        )
    buy = buys[0]
    matching_prices = [p for p in prices if p.container == buy.container]
    if not matching_prices or len({p.attribute for p in matching_prices}) != len(matching_prices):
        return decline("ordinal containers must have distinct ordinal positions matching bought container")
    # If the shop declared a total count of these containers, ensure every container is priced.
    box_qs = [
        q
        for q in ctx.store.by_kind(Quantity)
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
        else evaluate(
            " + ".join(str(s) for s in subtotals), {}, ctx.log, source="ordinal-containers-total-cost"
        )
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in (buy, *matching_prices))
    return Answer(
        "number",
        total,
        f"total {asked_unit!r} for {asked_item!r} bought from {len(matching_prices)} {buy.container!r}s",
    )


@consumer("ordinal-container-average", batch_kinds=("ordinal-container-count",), fact_kinds=())
def resolve_ordinal_container_average(ctx) -> Answer:
    """Average count across ordinal container clauses."""
    asked_item = singular_form(ctx.reg, ctx.query["measure"])
    items = [
        b
        for b in ctx.store.by_kind(BatchEvidence)
        if b.kind == "ordinal-container-count" and b.measure == asked_item
    ]
    if len(items) < 2:
        return decline(f"container average requires at least two ordinal counts for {asked_item!r}")
    total = evaluate(
        " + ".join(str(b.value) for b in items),
        {},
        ctx.log,
        source="ordinal-container-sum",
    )
    avg = evaluate(f"{total} / {len(items)}", {}, ctx.log, source="ordinal-container-average")
    ctx.log.consumed_batch_keys.update(b.key() for b in items)
    return Answer("number", avg, f"average number of {asked_item!r} across {len(items)} containers")
