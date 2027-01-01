"""Phase 2 (GSM8K 201–300): Relative payment chains, sequential remainder-fraction
spends/losses, itemized spend lists, earnings shortfalls, multi-account shares,
and scholarship/earnings fee shortfalls.
"""

from __future__ import annotations

from .answer import Answer
from .consumers.stated import decline
from .evaluate import evaluate
from .model import BatchEvidence, Price, Quantity
from .rate_calculation import convert_duration


def _find_opening_cash(ctx, entity: str, currency_hint: str | None = None) -> tuple[float, str, list[BatchEvidence]] | None:
    """Resolve one opening cash balance from holdings, gross receipts, or gifts."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    gifts = [b for b in batches if b.kind in ("cash-gift-received", "gross-receipt")]
    if currency_hint == "currency":
        currency_hint = None
    # Check Quantity holdings or winning/gross-receipt quantities.
    q_funds = [
        q for q in ctx.store.by_kind(Quantity)
        if q.entity == entity
        and ctx.reg.word_in_category(q.measure, "currency")
        and (
            ctx.reg.word_in_category(q.verb, "state")
            or ctx.reg.word_in_category(q.verb, "acquire")
        )
    ]
    if q_funds:
        if len(q_funds) != 1 or gifts:
            return None
        q = q_funds[0]
        if currency_hint and q.measure != currency_hint:
            return None
        return q.value, q.measure, []
    if len(gifts) == 1:
        g = gifts[0]
        if currency_hint and g.measure != currency_hint:
            return None
        return g.value, g.measure, [g]
    return None


def resolve_phase2_cash_left(ctx, entity: str, currency: str | None = None) -> Answer | None:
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
    # --- Case 1: Relative payment chain (r0=227) ---
    if debt_rels:
        from .consumers.settlement import _payment_scope

        base_payments: list[tuple[Quantity, str]] = []
        for q in ctx.store.by_kind(Quantity):
            if (
                not q.is_state
                and ctx.reg.word_in_category(q.measure, "currency")
                and ctx.reg.word_in_category(q.verb, "payment_verb")
            ):
                ok, recip_ref = _payment_scope(ctx, q)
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
        opening_res = _find_opening_cash(ctx, payer, cur)
        if opening_res is None:
            # Find sole non-recipient entity holding currency or a gross receipt
            recipients = {base_recip, *(r.container for r in debt_rels), *(r.marker for r in debt_rels)}
            holders = sorted({
                q.entity for q in ctx.store.by_kind(Quantity)
                if ctx.reg.word_in_category(q.measure, "currency")
                and q.entity not in recipients
                and (
                    ctx.reg.word_in_category(q.verb, "state")
                    or ctx.reg.word_in_category(q.verb, "acquire")
                )
            } | {
                b.entity for b in batches
                if b.kind == "gross-receipt" and b.entity and b.entity not in recipients
            })
            if len(holders) == 1:
                payer = holders[0]
                opening_res = _find_opening_cash(ctx, payer, cur)
        if opening_res is None:
            return decline("relative payment chain requires one opening fund")
        opening, cur, used_gifts = opening_res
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
                        {}, ctx.log, source="debt-relative-payment",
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
                {}, ctx.log, source="debt-payments-total",
            )
        )
        if total_paid > opening:
            return decline("total debt payments exceed opening fund")
        remaining = evaluate(f"{opening} - {total_paid}", {}, ctx.log, source="debt-payments-remaining")
        ctx.log.consumed_batch_keys.update(
            b.key() for b in (*debt_rels, *used_gifts)
        )
        return Answer("number", remaining, f"remaining {cur} for {payer!r} after relative payments")

    # --- Case 2: Sequential spend + "what's left" fractional deductions (r0=236) ---
    if rem_fracs:
        if list(ctx.store.by_kind(Price)):
            return decline("sequential remainder cannot combine with unhandled priced purchases")
        opening_res = _find_opening_cash(ctx, entity, currency)
        if opening_res is None:
            return decline(f"sequential remainder requires one opening cash balance for {entity!r}")
        balance, cur, used_gifts = opening_res
        # Collect ordered deductions: flat currency spend/loss Quantities + remainder fractions.
        flat_spends = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == entity
            and q.measure == cur
            and (
                ctx.reg.word_in_category(q.verb, "spend_verb")
                or ctx.reg.word_in_category(q.verb, "lose")
            )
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
        current = evaluate(str(balance), {}, ctx.log, source="sequential-opening-cash")
        for _, _, kind, val in events:
            if kind == "flat":
                if val > current:
                    return decline("flat spend exceeds current remaining balance")
                current = evaluate(f"{current} - {val}", {}, ctx.log, source="sequential-flat-spend")
            else:
                deduct = evaluate(f"{current} * {val}", {}, ctx.log, source="sequential-remainder-deduct")
                current = evaluate(f"{current} - {deduct}", {}, ctx.log, source="sequential-remainder-after")
        ctx.log.consumed_batch_keys.update(b.key() for b in (*rem_fracs, *used_gifts))
        return Answer("number", current, f"remaining {cur} for {entity!r} after sequential deductions")

    # --- Case 3: Cash gift + result-clause itemized spend list (r0=294) ---
    if spend_lines:
        cur = spend_lines[0].measure
        if currency and cur != currency:
            return decline("itemized spend currency disagrees with asked currency")
        if any(s.measure != cur for s in spend_lines):
            return decline("all itemized spends must share one currency")
        if list(ctx.store.by_kind(Price)):
            return decline("itemized cash spend cannot ignore separate priced purchases")
        opening_res = _find_opening_cash(ctx, entity, cur)
        if opening_res is None:
            return decline("itemized cash spend requires one opening balance or gift")
        opening, cur, used_gifts = opening_res
        total_spend = (
            evaluate(str(spend_lines[0].value), {}, ctx.log, source="itemized-spend-total")
            if len(spend_lines) == 1
            else evaluate(
                " + ".join(str(s.value) for s in spend_lines),
                {}, ctx.log, source="itemized-spend-total",
            )
        )
        if total_spend > opening:
            return decline("itemized spends exceed available cash")
        remaining = evaluate(f"{opening} - {total_spend}", {}, ctx.log, source="itemized-cash-left")
        ctx.log.consumed_batch_keys.update(b.key() for b in (*spend_lines, *used_gifts))
        return Answer("number", remaining, f"remaining {cur} after itemized spends")

    return None


def resolve_sequential_cash_balance(ctx) -> Answer:
    """Dedicated consumer for `ask/money-left-in-unit-after-activity`."""
    if ctx.local("settlement-context", "event") is None:
        return decline("money-left-after-activity ask requires a settlement context clause")
    entity = ctx.query["entity"]
    unit = ctx.reg.plural_to_singular.get(ctx.query["unit"], ctx.query["unit"])
    res = resolve_phase2_cash_left(ctx, entity, unit)
    if res is None:
        return decline(f"no sequential payment balance found for {entity!r}")
    return res


def resolve_earnings_target_shortfall(ctx) -> Answer:
    """Sum multi-occasion + relative earnings and subtract from purchase target (r0=269)."""
    if ctx.local("purchase-target-goal", "goal") is None:
        return decline("earnings shortfall ask requires a purchase target clause")
    entity = ctx.query["entity"]
    target_amt = float(ctx.query["target_amt"])
    target_cur = ctx.reg.plural_to_singular.get(ctx.query["target_currency"], ctx.query["target_currency"])
    batches = list(ctx.store.by_kind(BatchEvidence))
    bases = sorted(
        [
            q for q in ctx.store.by_kind(Quantity)
            if not q.is_state
            and ctx.reg.word_in_category(q.verb, "income_action")
            and ctx.reg.word_in_category(q.measure, "currency")
        ],
        key=lambda q: (
            q.provenance.sentence,
            q.occurrence if q.occurrence is not None else -1,
        ),
    )
    rels = sorted(
        [b for b in batches if b.kind == "relative-occasion-earning"],
        key=lambda b: (b.provenance.sentence, b.position),
    )
    if not bases:
        return decline("earnings shortfall requires at least one base earning event")
    if any(q.measure != target_cur for q in bases):
        return decline("earning currencies must match the target purchase currency")
    # Check entity consistency when explicit names are used
    named_earners = {
        q.entity for q in bases
        if q.entity and not ctx.reg.word_in_category(q.entity, "clause_subject_personal_pronoun")
    }
    if (
        not ctx.reg.word_in_category(entity, "clause_subject_personal_pronoun")
        and named_earners
        and entity not in named_earners
    ):
        return decline(f"no earnings recorded for {entity!r}")

    amounts: list[float] = []
    for q in bases:
        amounts.append(evaluate(str(q.value), {}, ctx.log, source="occasion-earning"))
    for rel in rels:
        preceding = [
            q for q in bases
            if q.provenance.sentence <= rel.provenance.sentence
        ]
        if not preceding:
            return decline("relative earning needs a preceding base earning")
        anchor = preceding[-1]
        amounts.append(
            evaluate(f"{anchor.value} * {rel.value}", {}, ctx.log, source="relative-occasion-earning")
        )
    earned_total = (
        amounts[0]
        if len(amounts) == 1
        else evaluate(" + ".join(str(a) for a in amounts), {}, ctx.log, source="total-occasion-earnings")
    )
    if earned_total > target_amt:
        return decline("total earnings already exceed target amount")
    shortfall = evaluate(f"{target_amt} - {earned_total}", {}, ctx.log, source="earnings-target-shortfall")
    ctx.log.consumed_batch_keys.update(b.key() for b in rels)
    return Answer("number", shortfall, f"additional {target_cur} needed to reach {target_amt:g}")


def resolve_multi_account_balance(ctx) -> Answer:
    """Combined balance of N accounts each holding a fraction of a reference account (r0=281)."""
    entity = ctx.query["entity"]
    batches = list(ctx.store.by_kind(BatchEvidence))
    ref_balances = [b for b in batches if b.kind == "reference-account-balance"]
    if len(ref_balances) != 1:
        return decline("multi-account balance ask requires one reference account balance premise")
    ref_bal = ref_balances[0]
    ref_owner = ref_bal.entity
    ref_amt = ref_bal.value
    ref_cur = ctx.reg.plural_to_singular.get(ref_bal.measure, ref_bal.measure)

    acct_counts = [
        q for q in ctx.store.by_kind(Quantity)
        if q.entity == entity
        and ctx.reg.word_in_category(q.measure, "bank_account_noun")
        and ctx.reg.word_in_category(q.verb, "state")
    ]
    shares = [
        b for b in batches
        if b.kind == "account-share-of-reference" and b.container == ref_owner
    ]
    if len(acct_counts) != 1 or len(shares) != 1:
        return decline(f"multi-account balance requires one account count for {entity!r} and one share of {ref_owner!r}'s balance")
    count = acct_counts[0].value
    share = shares[0]
    if count <= 0 or share.value <= 0:
        return decline("account count and balance share must be positive")
    per_acct = evaluate(f"{ref_amt} * {share.value}", {}, ctx.log, source="per-account-balance")
    combined = evaluate(f"{count} * {per_acct}", {}, ctx.log, source="combined-accounts-balance")
    ctx.log.consumed_batch_keys.update((share.key(), ref_bal.key()))
    return Answer("number", combined, f"combined {ref_cur} balance across {count:g} accounts for {entity!r}")


def resolve_fee_liability_shortfall(ctx) -> Answer | None:
    """Fee liability minus percentage scholarship coverage minus periodic pay over deadline (r0=287)."""
    entity = ctx.query.get("entity")
    batches = list(ctx.store.by_kind(BatchEvidence))
    fees = [b for b in batches if b.kind == "fee-liability" and b.entity == entity]
    deadlines = [b for b in batches if b.kind == "fee-payment-deadline"]
    if not deadlines:
        return None
    if len(fees) != 1 or len(deadlines) != 1:
        return decline(f"fee shortfall requires one stated fee liability and one payment deadline for {entity!r}")
    fee = fees[0]
    dl = deadlines[0]
    if dl.container != fee.container:
        return decline("payment deadline fee disagrees with stated fee liability")
    if dl.entity and dl.entity != entity:
        return decline(f"payment deadline does not belong to {entity!r}")
    dur_val = dl.value
    dur_unit = dl.measure
    covs = [b for b in batches if b.kind == "fee-coverage-percent" and b.container == fee.container]
    incomes = [b for b in batches if b.kind == "periodic-pay-income"]
    cur = fee.measure
    if any(inc.measure != cur for inc in incomes):
        return decline("periodic income currency must match fee liability currency")

    total_pct = 0.0
    for c in covs:
        if not 0.0 <= c.value <= 1.0:
            return decline("coverage percentage must lie between 0% and 100%")
        total_pct += c.value
    if total_pct > 1.0:
        return decline("total percentage coverage cannot exceed 100%")

    if covs:
        cov_amt = evaluate(f"{fee.value} * {total_pct}", {}, ctx.log, source="fee-scholarship-coverage")
        after_cov = evaluate(f"{fee.value} - {cov_amt}", {}, ctx.log, source="fee-after-coverage")
    else:
        after_cov = evaluate(str(fee.value), {}, ctx.log, source="fee-base-liability")

    income_parts: list[float] = []
    for inc in incomes:
        periods = convert_duration(
            dur_val, dur_unit, inc.container, ctx.reg, ctx.log,
            source="fee-deadline-periods", allow_cadence=True,
        )
        if periods is None or periods < 0:
            return decline(f"cannot convert deadline {dur_unit!r} to pay period {inc.container!r}")
        income_parts.append(
            evaluate(f"{inc.value} * {periods}", {}, ctx.log, source="fee-deadline-earnings")
        )
    total_income = (
        0.0
        if not income_parts
        else income_parts[0]
        if len(income_parts) == 1
        else evaluate(" + ".join(str(p) for p in income_parts), {}, ctx.log, source="fee-total-earnings")
    )
    if total_income > after_cov:
        return decline("earnings exceed remaining fee liability after coverage")
    still_need = evaluate(f"{after_cov} - {total_income}", {}, ctx.log, source="fee-remaining-shortfall")
    ctx.log.consumed_batch_keys.update(b.key() for b in (fee, dl, *covs, *incomes))
    return Answer("number", still_need, f"remaining {cur} {entity!r} still needs to pay for {fee.container!r}")
