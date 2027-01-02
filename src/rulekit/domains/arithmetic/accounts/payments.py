"""Match opening funds to the payer before applying stated and relative deductions."""

from __future__ import annotations

from ....kernel.answer import Answer
from ....kernel.composition_evidence import closed_evidence
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import (
    Selection,
    decline,
    is_personal_pronoun,
    select,
    singular_form,
    unscoped,
)
from ....kernel.model import BatchEvidence, Price, Quantity
from ....kernel.resource_equations import FractionalAllocation, FractionBasis


def select_opening_cash(
    ctx, entity: str, currency_hint: str | None = None
) -> Selection[Quantity | BatchEvidence] | None:
    """Resolve one opening cash balance from holdings, gross receipts, or gifts."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    gifts = [b for b in batches if b.kind in ("cash-gift-received", "gross-receipt")]
    if currency_hint == "currency":
        currency_hint = None
    # Check Quantity holdings or winning/gross-receipt quantities.
    q_funds = [
        q
        for q in ctx.store.by_kind(Quantity)
        if q.entity == entity
        and ctx.reg.word_in_category(q.measure, "currency")
        and (ctx.reg.word_in_category(q.verb, "state") or ctx.reg.word_in_category(q.verb, "acquire"))
    ]
    if not q_funds and not gifts:
        return None
    if len(q_funds) + len(gifts) != 1:
        return Selection.blocked("opening funds are ambiguous")
    opening = (q_funds or gifts)[0]
    if currency_hint and opening.measure != currency_hint:
        return Selection.blocked("opening currency disagrees with the payment")
    if opening.entity != entity:
        # An open recipient in a coordinated gift must be anchored by the
        # possessor in that clause. A bare question pronoun can instead
        # refer to the unique named gross receipt.
        if is_personal_pronoun(ctx.reg, opening.entity):
            owners = {
                u.features["owner"]
                for r in ctx.premises
                if r.sentence_index == opening.provenance.sentence
                for u in r.units
                if u.features.get("owner")
            }
            if owners != {entity}:
                return Selection.blocked("the gift recipient has no unique antecedent")
        elif not is_personal_pronoun(ctx.reg, entity):
            return Selection.blocked("opening funds belong to a different participant")
    return Selection(opening, (opening,))


def resolve_payment_balance(ctx, entity: str, currency: str | None = None) -> Answer | None:
    """Resolve debt payment chains, sequential 'what's left' fractions, or
    gift + result-clause itemized spend lists."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    debt_rels = [b for b in batches if b.kind == "debt-payment-relative"]
    rem_fracs = [b for b in batches if b.kind == "sequential-remainder-fraction"]
    gifts = [b for b in batches if b.kind == "cash-gift-received"]
    spend_lines = [b for b in batches if b.kind == "itemized-cash-spend-line"]

    if not any((debt_rels, rem_fracs, gifts, spend_lines)):
        return None

    if currency == "currency":
        currency = None
    # --- Case 1: Relative payment chain ---
    if debt_rels:
        from ....kernel.settlement import payment_scope

        base_payments: list[tuple[Quantity, str]] = []
        for q in ctx.store.by_kind(Quantity):
            if (
                not q.is_state
                and ctx.reg.word_in_category(q.measure, "currency")
                and ctx.reg.word_in_category(q.verb, "payment_verb")
            ):
                ok, recip_ref = payment_scope(ctx, q)
                if ok and recip_ref is not None and recip_ref.head:
                    base_payments.append((q, recip_ref.head))
        if len(base_payments) != 1:
            return decline("relative payment chain requires exactly one base payment")
        base_q, base_recip = base_payments[0]
        cur = base_q.measure
        if currency and cur != currency:
            return decline("payment chain currency disagrees with asked currency")
        # Resolve payer (may be pronoun 'he' -> fall back to sole currency holder).
        payer = entity
        opening_res = select_opening_cash(ctx, payer, cur)
        if opening_res is None and is_personal_pronoun(ctx.reg, entity):
            # Find sole non-recipient entity holding currency or a gross receipt
            recipients = {base_recip, *(r.container for r in debt_rels), *(r.marker for r in debt_rels)}
            holders = sorted(
                {
                    q.entity
                    for q in ctx.store.by_kind(Quantity)
                    if ctx.reg.word_in_category(q.measure, "currency")
                    and q.entity not in recipients
                    and (
                        ctx.reg.word_in_category(q.verb, "state")
                        or ctx.reg.word_in_category(q.verb, "acquire")
                    )
                }
                | {
                    b.entity
                    for b in batches
                    if b.kind == "gross-receipt" and b.entity and b.entity not in recipients
                }
            )
            if len(holders) == 1:
                payer = holders[0]
                opening_res = select_opening_cash(ctx, payer, cur)
        if opening_res is None:
            return decline("relative payment chain requires one opening fund")
        if opening_res.failure:
            return opening_res.decline()
        opening, cur = opening_res.value.value, opening_res.value.measure
        paid_by_recip: dict[str, float] = {base_recip: base_q.value}
        evaluate(str(base_q.value), {}, ctx.log, source="debt-base-payment")
        unresolved = list(debt_rels)
        progressed = True
        while unresolved and progressed:
            progressed = False
            next_unres = []
            for rel in unresolved:
                if rel.marker in paid_by_recip and rel.container not in paid_by_recip:
                    amt = evaluate(
                        f"{paid_by_recip[rel.marker]} * {rel.value}",
                        {},
                        ctx.log,
                        source="debt-relative-payment",
                    )
                    paid_by_recip[rel.container] = amt
                    progressed = True
                else:
                    next_unres.append(rel)
            unresolved = next_unres
        if unresolved:
            return decline("unresolved recipient reference in relative payment chain")
        total_paid = (
            next(iter(paid_by_recip.values()))
            if len(paid_by_recip) == 1
            else evaluate(
                " + ".join(str(v) for v in paid_by_recip.values()),
                {},
                ctx.log,
                source="debt-payments-total",
            )
        )
        if total_paid > opening:
            return decline("total debt payments exceed opening fund")
        remaining = evaluate(f"{opening} - {total_paid}", {}, ctx.log, source="debt-payments-remaining")
        selected = Selection(opening_res.value, opening_res.sources, (base_q, *debt_rels))
        return selected.project(
            ctx, "debt-balance", remaining, f"remaining {cur} for {payer!r} after relative payments", unit=cur
        )

    # --- Case 2: Sequential spend + "what's left" fractional deductions ---
    if rem_fracs:
        if list(ctx.store.by_kind(Price)):
            return decline("sequential remainder cannot combine with unhandled priced purchases")
        opening_res = select_opening_cash(ctx, entity, currency)
        if opening_res is None:
            return decline(f"sequential remainder requires one opening cash balance for {entity!r}")
        if opening_res.failure:
            return opening_res.decline()
        balance, cur = opening_res.value.value, opening_res.value.measure
        # Collect ordered deductions: flat currency spend/loss Quantities + remainder fractions.
        flat_spends = [
            q
            for q in ctx.store.by_kind(Quantity)
            if q.entity == entity
            and q.measure == cur
            and (ctx.reg.word_in_category(q.verb, "spend_verb") or ctx.reg.word_in_category(q.verb, "lose"))
        ]
        events: list[tuple[int, int, str, float]] = []
        for q in flat_spends:
            events.append((q.provenance.sentence, -1, "flat", q.value))
        for rf in rem_fracs:
            if rf.entity and rf.entity != entity:
                return decline("remainder fraction belongs to a different participant")
            if not 0.0 < rf.value < 1.0:
                return decline("remainder fraction must lie strictly between 0 and 1")
            events.append((rf.provenance.sentence, rf.position, "frac", rf.value))
        events.sort(key=lambda e: (e[0], e[1]))
        allocation = FractionalAllocation(balance, ctx.log)
        for _, _, kind, value in events:
            try:
                if kind == "flat":
                    allocation.allocate_amount(value, source="sequential-flat-spend")
                else:
                    allocation.allocate(value, FractionBasis.REMAINDER, source="sequential-remainder-deduct")
            except ValueError:
                return decline("deductions exceed current remaining balance")
        selected = Selection(opening_res.value, opening_res.sources, (*flat_spends, *rem_fracs))
        return selected.project(
            ctx,
            "sequential-balance",
            allocation.balance,
            f"remaining {cur} for {entity!r} after sequential deductions",
            unit=cur,
        )

    # --- Case 3: Cash gift + result-clause itemized spend list ---
    if spend_lines:
        cur = spend_lines[0].measure
        if currency and cur != currency:
            return decline("itemized spend currency disagrees with asked currency")
        if any(s.measure != cur for s in spend_lines):
            return decline("all itemized spends must share one currency")
        if list(ctx.store.by_kind(Price)):
            return decline("itemized cash spend cannot ignore separate priced purchases")
        opening_res = select_opening_cash(ctx, entity, cur)
        if opening_res is None:
            return decline("itemized cash spend requires one opening balance or gift")
        if opening_res.failure:
            return opening_res.decline()
        opening, cur = opening_res.value.value, opening_res.value.measure
        total_spend = (
            evaluate(str(spend_lines[0].value), {}, ctx.log, source="itemized-spend-total")
            if len(spend_lines) == 1
            else evaluate(
                " + ".join(str(s.value) for s in spend_lines),
                {},
                ctx.log,
                source="itemized-spend-total",
            )
        )
        if total_spend > opening:
            return decline("itemized spends exceed available cash")
        remaining = evaluate(f"{opening} - {total_spend}", {}, ctx.log, source="itemized-cash-left")
        selected = Selection(opening_res.value, opening_res.sources, tuple(spend_lines))
        return selected.project(
            ctx, "itemized-balance", remaining, f"remaining {cur} after itemized spends", unit=cur
        )

    return None


@consumer(
    "sequential-cash-balance",
    batch_kinds=(
        "cash-gift-received",
        "debt-payment-relative",
        "gross-receipt",
        "itemized-cash-spend-line",
        "sequential-remainder-fraction",
    ),
    fact_kinds=("Price", "Quantity"),
)
def resolve_sequential_cash_balance(ctx) -> Answer:
    """Dedicated consumer for `ask/money-left-in-unit-after-activity`."""
    if ctx.local("settlement-context", "event") is None:
        return decline("money-left-after-activity ask requires a settlement context clause")
    entity = ctx.query["entity"]
    unit = singular_form(ctx.reg, ctx.query["unit"])
    res = resolve_payment_balance(ctx, entity, unit)
    if res is None:
        return decline(f"no sequential payment balance found for {entity!r}")
    return res


def resolve_sequential_spend_remainder(ctx, entity: str, singular_currency: str) -> Answer | None:
    """Apply ordered opening/remainder fractional spend steps to one monetary budget."""
    steps = sorted(
        [
            b
            for b in ctx.store.by_kind(BatchEvidence)
            if b.kind == "sequential-spend-fraction" and b.entity == entity
        ],
        key=lambda b: (b.provenance.sentence, b.position),
    )
    if not steps:
        return None
    if any(
        b.kind == "sequential-spend-fraction" and b.entity != entity for b in ctx.store.by_kind(BatchEvidence)
    ):
        return decline(f"sequential spend fractions exist for a participant other than {entity!r}")

    openings = [
        q
        for q in ctx.store.by_kind(Quantity)
        if q.entity == entity
        and q.is_state
        and q.measure == singular_currency
        and not q.provenance.modal
        and not q.provenance.assumption
    ]
    if len(openings) != 1 or openings[0].value < 0:
        return decline(
            f"sequential spending requires one nonnegative opening {singular_currency} balance for {entity!r}"
        )
    opening = evaluate(str(openings[0].value), {}, ctx.log, source="sequential-spend-opening")
    allocation = FractionalAllocation(opening, ctx.log)
    for step in steps:
        if not 0 < step.value < 1:
            return decline("spend fraction must lie strictly between 0 and 1")
        try:
            basis = FractionBasis(step.measure)
        except ValueError:
            return decline(f"unsupported sequential spend basis {step.measure!r}")
        try:
            allocation.allocate(step.value, basis, source=f"sequential-spend-{basis.value}-share")
        except ValueError:
            return decline("sequential spending fractions exceed the available balance")
    remaining = allocation.balance
    ctx.log.consumed_batch_keys.update(s.key() for s in steps)
    return Answer(
        "number",
        remaining,
        f"{entity!r}'s remaining {singular_currency} after sequential fractional spending",
    )


def select_member_payment(ctx) -> Selection[BatchEvidence]:
    """Bind a payment to its participants before choosing the count, amount or total."""
    if unscoped(ctx):
        return Selection.blocked("the per-member payment needs an unambiguous event")
    role = ctx.query.get("role")
    actor = ctx.query_reference("actor")
    recipient = ctx.query_reference("recipient")

    def matches(row):
        event = row.provenance.attribution
        if (
            row.kind != "account-product"
            or not event
            or not event.actor
            or not event.subject
            or not event.recipient
            or not event.recipient.resolved
            or row.per_member <= 0
            or not ctx.reg.word_in_category(event.predicate, "tender_verb")
        ):
            return False
        if role == "actor":
            from ....kernel.temporal import PAST, logic_perspective

            return (
                event.subject == ctx.query_reference("subject")
                and logic_perspective(ctx.match.slots["action"].surface, ctx.reg) == PAST
            )
        if event.recipient != recipient:
            return False
        if role == "received":
            return True
        return (
            event.predicate == ctx.query["verb"]
            and event.actor == actor
            and (role != "givers" or event.subject == ctx.query_reference("item"))
        )

    row = select(ctx, (r for r in ctx.store.by_kind(BatchEvidence) if matches(r)), "member-payment")
    if not row:
        return Selection.blocked("one explicit payment must match both participants")
    if role and (
        row.attribute
        or row.value <= 0
        or not float(row.value).is_integer()
        or not closed_evidence(ctx, [row], [(row, [row.value, row.per_member])])
    ):
        return Selection.blocked("one explicitly distributed transfer must explain the receipt")
    return Selection(row, (row,))
