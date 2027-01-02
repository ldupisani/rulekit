"""Select a material payment and retain its price basis."""

from ....kernel.consumers import consumer


def measured_payment(ctx, item, *, rate=False):
    """Require an actual monetary transfer. Orders never establish payment."""
    from ....kernel.composition_evidence import closed_evidence
    from ....kernel.evaluate import evaluate
    from ....kernel.evidence_selection import Selection, decline, unscoped
    from ....kernel.model import BatchEvidence, Expenditure, Quantity
    from ....kernel.purchase_expenses import explicit_payment_event
    from ....kernel.temporal import PAST, logic_perspective, supported_by_auxiliary

    q = ctx.query
    expenses = tuple(ctx.store.by_kind(Expenditure))
    batches = list(ctx.store.by_kind(BatchEvidence))
    quotes = [r for r in batches if r.kind == "measured-item-amount"]
    paid = [r for r in batches if r.kind == "measured-payment-rate"]
    if not rate and not (len(expenses) == 1 and expenses[0].basis == "payment"
                         and (quotes or (expenses[0].lot_measure and ctx.reg.word_in_category(
                             expenses[0].lot_measure, "resource_measure_unit")))):
        return None
    if unscoped(ctx) or len(quotes) > 1 or len(paid) + len(expenses) != 1 or q.get("qualifier"):
        return decline("one unadjusted payment must identify this material")
    aux = ctx.match.slots.get("aux")
    if not aux or not ctx.reg.unit_in_category(aux, "past_factual_auxiliary"):
        return decline("the payment must be a completed event")
    covered = {}
    if paid:
        row, = paid
        if (not rate or row.verb != q["verb"] or not supported_by_auxiliary(row, aux.surface, ctx.reg)
                or row.container != item or row.entity_ref != ctx.query_reference()):
            return decline("the paid rate must name the requested material and payer")
        unit = row.marker
        sources = (row,)
        operands = [(row, [row.value])]
    else:
        row, = expenses
        amounts = list(ctx.store.by_kind(Quantity))
        if (len(amounts) != 1 or row.item != item or row.qualifier or row.basis != "payment"
                or amounts[0].entity_ref != ctx.query_reference() or row.value is None or row.value < 0
                or rate and (not row.lot_measure or row.verb != q["verb"])
                or not ctx.reg.word_in_category(item, "material_resource")
                or row.lot_measure and (not ctx.reg.word_in_category(row.lot_measure, "resource_measure_unit")
                                        or not row.lot_quantity or row.lot_quantity <= 0)):
            return decline("a payment total needs its own measured quantity and payer")
        index = row.provenance.sentence
        reading = ctx.premises[index]
        event = explicit_payment_event(reading, row, amounts[0], ctx.reg, for_classification=True)
        if (not event or logic_perspective(event[1], ctx.reg) != PAST
                or amounts[0].provenance.sentence != index or row.provenance.modal):
            return decline("the amount and material must belong to one completed payment")
        # explicit_payment_event verified the entire uncovered payment clause.
        from ....kernel.source_coverage import uncovered_units
        covered[index] = tuple(u.uid for u in uncovered_units(reading))
        unit = row.lot_measure
        sources = (row, amounts[0])
        operands = [(row, [row.value, row.lot_quantity] if unit else [row.value])]
    for quote in quotes:
        if (quote.container != item or quote.entity_ref != ctx.query_reference()
                or quote.attribute != row.measure or quote.provenance.sentence >= row.provenance.sentence
                or unit and quote.measure != unit):
            return decline("an order cannot establish a different payment")
        operands.append((quote, [quote.value, quote.per_member]))
    if (rate and unit != q["unit"] or not closed_evidence(ctx, [*sources, *quotes], operands, covered=covered)):
        return decline("the paid material, units and component amounts must agree")
    value = row.value
    if expenses:
        ctx.log.consumed_expenditure_keys.add(row.key())
        if rate:
            value = evaluate("amount / quantity", dict(amount=row.value, quantity=row.lot_quantity),
                             ctx.log, source="measured-payment-rate")
    return Selection(row, sources, tuple(quotes)).project(
        ctx, "measured-payment-rate" if rate else "item-payment", value,
        "Payment per measured unit" if rate else "Amount actually paid for the material",
        unit=f"{row.measure}/{unit}" if rate else row.measure)


@consumer("paid-material-rate",
    batch_kinds=("measured-payment-rate",),
    fact_kinds=("Expenditure", "Quantity"),
    supporting_kinds=("measured-item-amount",),
)
def paid_material_rate(ctx):
    return measured_payment(ctx, ctx.query["item"], rate=True)
