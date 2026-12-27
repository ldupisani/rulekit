"""A monetary obligation can be settled at most once in a balance projection."""
from ..answer import Answer, AnswerAssumption
from ..evaluate import evaluate
from ..learn import _bound, _clause_negated
from ..model import Quantity
from ..reference_identity import reference_from_unit
from ..source_coverage import quantity_source_units, uncovered_units
from ..temporal import PRESENT, factual_perspective, finite_source_agrees


def _unquantified_payment(ctx, charge, payments):
    """Find explicit non-payment. An unpriced or ambiguous settlement stays open."""
    paid = {p.provenance.sentence for p in payments}
    status = None
    for reading in ctx.premises:
        if reading.sentence_index <= charge.provenance.sentence or reading.sentence_index in paid:
            continue
        for verb in reading.units:
            if verb.sense() != "verb" or not ctx.reg.unit_in_category(verb, "payment_verb"):
                continue
            actor = _bound(verb, "subject")
            if actor is None:
                return "unknown"
            if reference_from_unit(actor) == charge.entity_ref:
                if _clause_negated(reading, verb, ctx.reg) and _bound(verb, "dobj") is None:
                    status = "unpaid"
                else:
                    return "unknown"
    return status


def _recipient(ctx, units, anchors):
    if len(units) != 2:
        return None
    prep, obj = units
    if (ctx.reg.unit_in_category(prep, "recipient_receipt_preposition")
            and _bound(prep, "anchor") in anchors and _bound(prep, "object") is obj):
        ref = reference_from_unit(obj)
        if ref.resolved:
            return ref
    return None


def _payment_scope(ctx, payment):
    """Distinguish a plain payment from a named recipient or an unsupported tail."""
    attribution = payment.provenance.attribution
    if attribution and attribution.recipient:
        return attribution.recipient.resolved, attribution.recipient
    reading = next((r for r in ctx.premises if r.sentence_index == payment.provenance.sentence), None)
    if not reading:
        return False, None
    if quantity_source_units(reading, payment, ctx.reg):
        return True, None
    units = uncovered_units(reading)
    if len(units) != 5:
        return False, None
    actor, verb, amount, *tail = units
    if (reference_from_unit(actor) != payment.entity_ref
            or _bound(verb, "subject") is not actor or _bound(verb, "dobj") is not amount
            or amount.features.get("value") != payment.value):
        return False, None
    recipient = _recipient(ctx, tail, (verb, amount))
    return recipient is not None, recipient


def recipient_payment(ctx):
    """A named payee must be present on the payment itself, even if a bill exists."""
    from .stated import decline, select, stated

    if not ctx.match or not ctx.reg.word_in_category(ctx.query.get("verb", ""), "payment_verb"):
        return None
    tail = uncovered_units(ctx.question, ctx.match.consumed)
    if not tail or not ctx.reg.unit_in_category(tail[0], "recipient_receipt_preposition"):
        return None
    aux, verb = ctx.match.slots.get("aux"), ctx.match.slots.get("verb")
    payee = _recipient(ctx, tail, (verb,)) if verb else None
    payer = ctx.query_reference()
    if not aux or not payee or not payer or payer == payee:
        return decline("the payment needs a distinct, resolved recipient")
    payments = [p for p in ctx.store.by_kind(Quantity)
                if p.entity_ref == payer and p.verb == ctx.query["verb"]
                and p.measure == ctx.query["measure"] and not p.measure_qualifier
                and not p.provenance.assumption and finite_source_agrees(ctx, p, aux.surface)]
    row = select(ctx, [p for p in payments if _payment_scope(ctx, p) == (True, payee)],
                 "payment-recipient")
    if not row or len(payments) != 1:
        return decline("the payment does not establish that recipient")
    return stated(ctx, row, row.value, "payment", unit=row.measure)


def balance_after_charge(ctx, charges):
    query = ctx.query
    actor = ctx.query_reference()
    verb = query.get("verb", "")
    holding = ctx.reg.word_in_category(verb, "possession_state")
    payment = ctx.reg.word_in_category(verb, "payment_verb")
    if len(charges) != 1 or not (holding or payment):
        return Answer("decline", None, "one obligation and a balance or payment question required")
    charge = charges[0]
    if (charge.entity_ref != actor or charge.measure != query["measure"]
            or charge.provenance.assumption or charge.provenance.modal):
        return Answer("decline", None, "the obligation does not establish that account")
    account = [q for q in ctx.store.by_kind(Quantity) if q.entity_ref == actor
               and ctx.reg.word_in_category(q.measure, "currency_unit")]
    openings = [q for q in account if q.is_state and ctx.log.narrative_position(q)
                < ctx.log.narrative_position(charge)]
    payments = [q for q in account if not q.is_state and ctx.reg.word_in_category(q.verb, "payment_verb")
                and ctx.log.narrative_position(q) > ctx.log.narrative_position(charge)]
    if (len(account) != len(openings) + len(payments) or len(payments) > 1 or len(openings) > 1
            or any(q.measure != charge.measure or q.measure_qualifier or q.provenance.assumption
                   or q.provenance.modal for q in account)):
        return Answer("decline", None, "competing balances or transactions prevent settlement")
    ctx.log.consumed_batch_keys.add(charge.key())
    aux = ctx.match.slots.get("aux") if ctx.match else None
    if payment:
        scoped = recipient_payment(ctx)
        if scoped is not None:
            return scoped
        if payments and aux and finite_source_agrees(ctx, payments[0], aux.surface):
            return Answer("number", payments[0].value, "the explicitly stated payment")
        return Answer("decline", None, "a charge alone does not establish payment")
    if not openings:
        return Answer("decline", None, "no opening balance for the billed participant")
    opening = openings[0]
    if query.get("start_state") == "true":
        return Answer("number", opening.value, "opening balance before the obligation")
    if not aux or factual_perspective(aux.surface, ctx.reg) != PRESENT:
        return Answer("decline", None, "the question does not select the resulting balance")
    status = _unquantified_payment(ctx, charge, payments)
    if status == "unpaid" and not payments:
        return Answer("number", opening.value, "the unpaid obligation has not reduced the balance")
    if payments:
        complete, recipient = _payment_scope(ctx, payments[0])
        creditor = charge.provenance.attribution
        if not complete or (recipient and (not creditor or recipient != creditor.actor)):
            return Answer("decline", None, "the payment scope does not establish this settlement")
    if status or (payments and payments[0].value != charge.value):
        return Answer("decline", None, "the stated payment cannot be reconciled with the obligation")
    if charge.value > opening.value:
        return Answer("decline", None, "the opening balance cannot cover the obligation")
    sources = (opening, charge, *payments)
    convention = AnswerAssumption(
        "charge-settlement",
        "The stated payment settles this charge once." if payments else
        "The billed participant paid the charge in full from the stated balance.",
        tuple(f.provenance.sentence for f in sources),
    )
    balance = evaluate(f"{opening.value} - {charge.value}", {}, ctx.log, source="charge-settlement")
    return Answer("number", balance, "opening balance less one settlement", assumptions=(convention,))


def payment_after_overpayment(ctx, overpayments):
    from ..model import Price
    from ..monetary import canonical_currency
    from ..pricing import consume_unit_quotes, resolve_unit_quotes

    query = ctx.query
    actor = ctx.query_reference()
    verb = query.get("verb", "")
    aux = ctx.match.slots.get("aux") if ctx.match else None
    prices = [p for p in ctx.store.by_kind(Price) if not p.basis and not p.per]
    price = resolve_unit_quotes(prices, ctx.reg, ctx.log) if len(prices) == 1 and len(ctx.store.by_kind(Price)) == 1 else None
    overpayment = overpayments[0] if len(overpayments) == 1 else None
    if (
        overpayment is None
        or not ctx.reg.word_in_category(verb, "payment_verb")
        or overpayment.entity_ref != actor
        or overpayment.value <= 0
        or overpayment.provenance.assumption
        or overpayment.provenance.modal
        or not aux
        or not finite_source_agrees(ctx, overpayment, aux.surface)
        or price is None
        or price.value <= 0
        or (price.measure or canonical_currency(ctx.reg)) != overpayment.measure
        or price.provenance.assumption
        or price.provenance.modal
        or ctx.log.narrative_position(overpayment) <= ctx.log.narrative_position(price)
        or any(q.entity_ref == actor for q in ctx.store.by_kind(Quantity))
    ):
        return Answer("decline", None, "the overpayment cannot be combined with a unique quoted price")
    consume_unit_quotes(prices, ctx.log)
    ctx.log.consumed_batch_keys.add(overpayment.key())
    total = evaluate(f"{price.value} + {overpayment.value}", {}, ctx.log, source="overpayment-total")
    convention = AnswerAssumption(
        "overpayment-on-quoted-item",
        f"The overpayment applies to the quoted {price.item}.",
        (price.provenance.sentence, overpayment.provenance.sentence),
    )
    return Answer("number", total, "quoted price plus stated overpayment", assumptions=(convention,))
