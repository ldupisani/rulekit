"""Distinguish an item's price, its settlement, and an independent expense."""

from dataclasses import replace

from .answer import Answer, AnswerAssumption, AnswerProof, ClarificationRequest, ProofStep, SemanticNode
from .model import Expenditure, Price, Quantity
from .monetary import convert_money
from .pricing import resolve_expenditure_prices
from .source_coverage import uncovered_units, quantity_source_units
from .reference_identity import reference_from_unit
from .learn import _bound


def unresolved(reason):
    prompt = "Which purchase did the payment settle, and how much was actually charged?"
    return Answer("decline", None, reason, clarification=ClarificationRequest(prompt, ()))


def purchases(ctx):
    return [q for q in ctx.store.by_kind(Quantity)
            if q.entity == ctx.query["entity"] and ctx.reg.word_in_category(q.verb, "purchase")]


def _payment(ctx, q):
    return [e for e in ctx.store.by_kind(Expenditure)
            if e.basis == "payment" and e.entity == q.entity and e.verb == q.verb
            and e.provenance.sentence == q.provenance.sentence
            and str(e.position) == str(q.segment) and e.measure == q.measure and e.value == q.value]


def _target(q):
    return q.measure.split("[", 1)[0], q.measure_qualifier or ""


def _recipient(q):
    event = q.provenance.attribution
    return event.recipient if event else None


def _compatible(ctx, payment, lines, *, conditional_tender=False):
    def coordinates(row):
        source = row.provenance
        days = tuple(e.offset for e in ctx.log.event_times.get(row.key(), ()))
        event = source.attribution
        return (row.entity_ref, row.time, days, event.site if event else None,
                source.modal)

    if (not lines or not payment.entity_ref or not payment.entity_ref.resolved
            or payment.provenance.modal):
        return False
    if payment.provenance.assumption and not (
        conditional_tender and payment.provenance.sentence == ctx.question.sentence_index - 1
        and ctx.premises[payment.provenance.sentence].assumption
    ):
        return False
    key = coordinates(payment)
    for line in lines:
        if (line.provenance.assumption or line.provenance.sentence > payment.provenance.sentence
                or coordinates(line) != key):
            return False
        # An unbound venue or date cannot silently join two transactions.
        reading = ctx.premises[line.provenance.sentence]
        # A place noun governed by a purpose preposition (including via an
        # intervening possessive determiner, e.g. "for her pizza party") is not a venue.
        purposes = {o.target.uid for prep in reading.units if ctx.reg.unit_in_category(prep, "purpose_preposition")
                    for o in prep.obligations() if o.need == "object" and o.met}
        purposes |= {u.uid for u in reading.units if u.features.get("owner_ref_uid") in purposes}
        if any(u.uid not in purposes and ctx.reg.unit_in_category(u, "shopping_venue")
               and u.features.get("lemma") != line.measure
               for u in uncovered_units(reading)):
            return False
    return True


def change_payer(store, reg, options):
    """Project the payer role only for the two sides of one explicit payment.

    No prices or arithmetic are consulted. Ordinary settlement checks still
    have to establish the purchase, its scope and the amount of change.
    """
    if store is None or len(options) != 2:
        return None
    events = [q for q in store.by_kind(Quantity) if not q.is_state
              and reg.word_in_category(q.verb, "tender_verb")
              and reg.word_in_category(q.measure, "currency")]
    if len(events) != 1:
        return None
    payment, = events
    event = payment.provenance.attribution
    if (not event or not event.recipient or not event.actor or event.actor != payment.entity_ref
            or not reg.word_in_category(event.recipient.head, "payment_recipient")
            or {event.actor, event.recipient} != {ref for ref, _ in options}):
        return None
    lines = [q for q in store.by_kind(Quantity) if reg.word_in_category(q.verb, "purchase")]
    if not lines or any(q.entity_ref != event.actor for q in lines):
        return None
    return dict(options)[event.actor]


def change_link(ctx, tender):
    """A target overrides any inference from having just one buyer and one bill."""
    lines = purchases(ctx)
    links = _payment(ctx, tender)
    if (not _compatible(ctx, tender, lines, conditional_tender=True)
            or len({line.provenance.sentence for line in lines}) != 1):
        return unresolved("change requires a single purchase event compatible with the payment")
    recipient = _recipient(tender)
    if recipient and (not recipient.resolved or not ctx.reg.word_in_category(recipient.head, "payment_recipient")):
        return unresolved("the transfer recipient is not established as the payment recipient")
    if links:
        if len(links) != 1 or not links[0].complete or links[0].supplier or links[0].account or links[0].channel:
            return unresolved("the payment has competing restrictions")
        if ctx.reg.word_in_category(links[0].item, "basket_summary_noun"):
            ctx.log.consumed_expenditure_keys.add(links[0].key())
            return ()
        if len(lines) != 1 or _target(lines[0]) != (links[0].item, links[0].qualifier):
            return unresolved("the payment names a different purchase")
        ctx.log.consumed_expenditure_keys.add(links[0].key())
        return ()
    reading = ctx.premises[tender.provenance.sentence]
    remainder = list(uncovered_units(reading))
    bare = len(remainder) == 3 and remainder[1].sense() == "verb" and remainder[2].features.get("value") == tender.value
    bill = (len(remainder) == 5 and remainder[1].sense() == "verb"
            and remainder[2].sense() == "preposition" and remainder[3].features.get("value") == tender.value
            and ctx.reg.unit_in_category(remainder[4], "cashtoken"))
    if not (bare or bill or (recipient and not remainder)):
        return unresolved("the tender contains an unresolved purpose, place or time")
    return (AnswerAssumption(
        "single-purchase-tender", "The payment settles the one stated purchase.",
        tuple(sorted({tender.provenance.sentence, *(q.provenance.sentence for q in lines)})),
    ),)


def settlement_view(ctx, *, record=True):
    """Remove only an exact second representation of an already priced transaction."""
    lines = purchases(ctx)
    settled = []
    used = set()
    if not lines:
        return ctx.store, settled
    for q in ctx.store.by_kind(Quantity):
        if q.entity != ctx.query["entity"] or q.is_state or not ctx.reg.word_in_category(q.measure, "currency_unit"):
            continue
        payments = _payment(ctx, q)
        if not payments:
            if ctx.reg.word_in_category(q.verb, "tender_verb"):
                recipient = _recipient(q)
                if not recipient or ctx.reg.word_in_category(recipient.head, "payment_recipient"):
                    return unresolved("a separate payment may already cover the purchase")
            continue
        payment = payments[0]
        candidates = [line for line in lines if _target(line)[0] == payment.item]
        if not candidates:
            continue
        if (len(payments) != 1 or len(candidates) != 1 or not payment.complete
                or payment.account or payment.supplier or payment.channel
                or not _compatible(ctx, q, candidates)):
            return unresolved("the payment cannot be linked to a unique purchase")
        line = candidates[0]
        costs = [e for e in ctx.store.by_kind(Expenditure)
                 if e.basis == "purchase" and e.entity == q.entity and e.item == payment.item
                 and e.qualifier == payment.qualifier and e.provenance.sentence == line.provenance.sentence]
        if len(costs) != 1 or costs[0].key() in used or (payment.item, payment.qualifier) != _target(line):
            return unresolved("the payment needs one unambiguous purchased lot")
        resolved, error = resolve_expenditure_prices(costs, ctx.log)
        if (error or not resolved[0].measure or resolved[0].value is None
                or convert_money(q.value, q.measure, resolved[0].measure, ctx.reg, ctx.log) != resolved[0].value):
            return unresolved("the stated payment differs from the calculated charge")
        used.add(costs[0].key())
        settled.append((q, payment, costs[0]))
    if not settled:
        return ctx.store, settled
    if record:
        ctx.log.consumed_expenditure_keys.update(e.key() for _, payment, charge in settled for e in (payment, charge))
    return replace(ctx.store, facts=[f for f in ctx.store.facts if all(f is not q for q, _, _ in settled)]), settled


def funded_purchases(ctx, store, currency):
    """Check the cash available after every charge, including later withdrawals."""
    from .totals import _entity_total, _purchase_total

    lines = purchases(ctx)
    entity = ctx.query["entity"]
    changes = [q for q in store.by_kind(Quantity) if q.entity == entity and q.measure == currency]
    movements = [*lines, *(q for q in changes if not q.is_state)]
    dated = any(ctx.log.event_times.get(q.key()) for q in movements)
    if dated and len(movements) > len(lines):
        # Do not order an undated payment relative to a dated receipt.
        if any(len(ctx.log.event_times.get(q.key(), ())) != 1 for q in movements):
            return False

    def moment(q):
        times = ctx.log.event_times.get(q.key(), ())
        return (times[0].offset if times else 0, q.provenance.sentence,
                q.event_position[1] if q.event_position else 0)

    first = min(map(moment, lines))
    if any(q.is_state and (q.provenance.sentence > first[1]
                           or any(t.offset > first[0] for t in ctx.log.event_times.get(q.key(), ())))
           for q in changes):
        return False
    # The caller already verifies the final balance. Keep prices and provenance
    # intact in each prefix, projecting only the quantities that have occurred.
    boundaries = sorted(set(map(moment, movements)))
    for boundary in boundaries[:-1]:
        if boundary < first:
            continue
        future = {id(q) for q in movements if moment(q) > boundary}
        prefix = replace(store, facts=[f for f in store.facts if id(f) not in future])
        funds = _entity_total(prefix, ctx.reg, entity, currency, ctx.log)
        due = _purchase_total(prefix, ctx.reg, entity, ctx.log, currency=currency)
        if funds is None or due is None or funds < due:
            return False
    return True


def settlement_proof(ctx, value, settled, reason):
    target = SemanticNode("cash-balance", (("actor", ctx.query["entity"]), ("value", value)))
    steps = [ProofStep("payment-settles-purchase",
                       SemanticNode("settlement", (("item", payment.item), ("amount", q.value), ("unit", q.measure))),
                       (charge, payment, q), "The payment settles this purchase. Count the charge once.")
             for q, payment, charge in settled]
    evidence = tuple(f for f in ctx.store.facts if isinstance(f, (Quantity, Price))
                     and getattr(f, "entity", ctx.query["entity"]) == ctx.query["entity"])
    steps.append(ProofStep("cash-balance", target, evidence, reason))
    return AnswerProof(target, tuple(steps))


def payment_recipient(ctx, units, anchors):
    if len(units) != 2:
        return None
    prep, obj = units
    if (ctx.reg.unit_in_category(prep, "recipient_receipt_preposition")
            and _bound(prep, "anchor") in anchors and _bound(prep, "object") is obj):
        ref = reference_from_unit(obj)
        if ref.resolved:
            return ref
    return None


def payment_scope(ctx, payment):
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
    recipient = payment_recipient(ctx, tail, (verb, amount))
    return recipient is not None, recipient
