"""Price a closed list of absolute or relatively specified measured items."""

from dataclasses import dataclass
from math import isfinite

from ....kernel.composition_evidence import closed_evidence, finish_batch_answer
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.evidence_contract import Evidence, evidence_selector
from ....kernel.evidence_selection import Selection
from ....kernel.model import BatchEvidence, Expenditure
from ....kernel.pricing import resolve_expenditure_prices
from ....kernel.rate_calculation import convert_units

KINDS = {"measured-item-amount", "measured-item-relative", "order-purpose"}


@dataclass(frozen=True)
class OrderLine:
    row: BatchEvidence
    amount: float
    cost: float
    anchor: BatchEvidence | None


@evidence_selector(Evidence(("measured-item-amount", "measured-item-relative"), (),
                            supporting=("order-purpose",)))
def select_order(ctx, *, material=None, operation="total") -> Selection[tuple[OrderLine, ...]]:
    """Require the same audited order for line and whole-order calculations."""
    rows = sorted(
        ctx.store.by_kind(BatchEvidence),
        key=lambda r: (r.provenance.sentence, r.position),
    )
    items = [r for r in rows if r.kind != "order-purpose"]
    if not items or any(r.kind not in KINDS for r in rows):
        return Selection.blocked("one complete measured quote account is required")
    purposes = [r for r in rows if r.kind == "order-purpose"]
    if len(purposes) > 1 or any(
        i.container != p.container
        and not ctx.reg.category_term_contains(p.container, i.container)
        for p in purposes
        for i in items
    ):
        return Selection.blocked("the quoted items must belong to the stated order collection")
    actor = items[0].entity_ref
    if any(r.entity_ref != actor or r.provenance.assumption for r in rows):
        return Selection.blocked("all measured quotes must have the same resolved buyer")
    operands, lines, extents = [], [], []
    for r in rows:
        if r.kind == "order-purpose":
            operands.append((r, []))
            continue
        if (
            not r.container_ref
            or r.container_ref.described
            or r.per_member < 0
            or not ctx.reg.word_in_category(r.attribute, "currency_unit")
        ):
            return Selection.blocked("the measured product and currency must be explicit")
        # Validate all lines, but record only calculations the question uses.
        selected = material is None or r.container_ref == material
        amount_log = ctx.log if selected and operation != "basis" else None
        cost_log = ctx.log if selected and operation in {"total", "cost"} else None
        prior = None
        if r.kind == "measured-item-relative":
            if len(extents) != 1 or r.fraction < 0:
                return Selection.blocked("an omitted relative standard needs one earlier measured amount")
            base, prior = extents[0]
            base = convert_units(
                base,
                prior.measure,
                r.measure,
                ctx.reg,
                amount_log,
                source="quote-relative-unit",
            )
            if (
                base is None
                or r.verb != prior.verb
                or r.container_ref == prior.container_ref
            ):
                return Selection.blocked("the relative quote needs compatible units and a distinct item")
            amount = evaluate(
                "base * factor",
                dict(base=base, factor=r.fraction),
                amount_log,
                source="relative-measured-item",
            )
            operands.append((r, [r.fraction, r.per_member]))
        else:
            amount = r.value
            operands.append((r, [r.value, r.per_member]))
        if not isfinite(amount) or amount < 0:
            return Selection.blocked("measured amounts must be finite and nonnegative")
        extents.append((amount, r))
        priced_amount = convert_units(
            amount,
            r.measure,
            r.marker,
            ctx.reg,
            cost_log,
            source="measured-quote-denominator",
        )
        if priced_amount is None:
            return Selection.blocked("the measured amount and quote denominator have incompatible dimensions")
        resolved, error = resolve_expenditure_prices([Expenditure(
            provenance=r.provenance, entity=r.entity, item=r.container,
            verb=r.verb, measure=r.attribute, quantity=priced_amount,
            unit_price=r.per_member, basis="quote")], cost_log)
        if error:
            return Selection.blocked(error)
        cost = resolved[0].value
        cost = convert_units(
            cost,
            r.attribute,
            items[0].attribute,
            ctx.reg,
            cost_log,
            source="quote-currency",
        )
        if cost is None:
            return Selection.blocked("quoted currencies are incompatible")
        lines.append(OrderLine(r, amount, cost, prior))
    if not closed_evidence(ctx, rows, operands):
        return Selection.blocked("every measured quote and condition must be explained")
    return Selection(tuple(lines), tuple(items), tuple(purposes))


def order_line(ctx, operation):
    from ....kernel.evidence_selection import decline, unscoped
    from ....kernel.temporal import PAST, factual_perspective

    q = ctx.query
    material = ctx.query_reference("item" if operation == "cost" else "material")
    if unscoped(ctx) or not material or not material.resolved or material.described:
        return decline("a measured line needs a specific material")
    if operation == "cost":
        aux = ctx.match.slots.get("aux")
        if not aux or factual_perspective(aux.surface, ctx.reg) != PAST:
            return decline("specify the measured unit or ask for the ordered line")
    order = select_order(ctx, material=material, operation=operation)
    if order.failure:
        return order.decline()
    matches = [line for line in order.value if line.row.container_ref == material]
    if len(matches) != 1:
        return decline("one line must identify the requested material")
    line, = matches
    row = line.row
    if operation == "amount":
        if (row.entity_ref != ctx.query_reference("actor") or q["predicate"] != row.verb
                or ctx.match.slots.get("destination")):
            return decline("the order and requested acquisition must agree")
        value = convert_units(line.amount, row.measure, q["unit"], ctx.reg, ctx.log,
                              source="ordered-amount")
        unit = q["unit"]
    elif operation == "basis":
        if row.marker != q["unit"]:
            return decline("the question must name the quoted unit")
        value, unit = row.per_member, row.attribute
    else:
        value, unit = line.cost, order.sources[0].attribute
    if value is None:
        return decline("the requested measurement is incompatible")
    support = order.supporting
    if line.anchor is not None and operation != "basis":
        support += (line.anchor,)
    # Disjoint materials have been validated as part of the order. They
    # are not operands of the selected amount or price.
    ctx.log.excluded_measurement_keys.update(
        r.key() for r in order.sources if r is not row and r not in support)
    return Selection(line, (row,), support).project(
        ctx, "measured-line-" + operation, value, "Select the specified material in the audited order",
        unit=unit)


@consumer(
    "measured-quote-total",
    applicable=lambda s: any(
        r.kind == "measured-item-amount" for r in s.by_kind(BatchEvidence)
    ),
    batch_kinds=(),
    fact_kinds=(),
    selectors=(select_order,),
    applicable_kinds=("measured-item-amount",),
)
def consume(ctx):
    if ctx.query.get("operation") == "basis":
        return order_line(ctx, "basis")
    order = select_order(ctx)
    if order.failure:
        return order.decline()
    rows = order.sources + order.supporting
    values = [line.cost for line in order.value]
    total = evaluate(
        " + ".join(map(str, values)), {}, ctx.log, source="measured-quote-total"
    )
    return finish_batch_answer(
        ctx,
        rows,
        total,
        "total quoted cost of the specified measured items; a quote does not establish payment",
    )
