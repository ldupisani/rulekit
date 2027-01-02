"""Project debts, shortfalls, interest and balances from scoped accounts."""

from __future__ import annotations

from dataclasses import dataclass

from ....kernel.answer import Answer
from ....kernel.consumers import consumer, when_any_batch
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import Selection, decline, singular_form
from ....kernel.model import BatchEvidence, Expenditure, Quantity
from ....kernel.rate_calculation import convert_duration


@consumer("earnings-target-shortfall", batch_kinds=("relative-occasion-earning",),
    fact_kinds=("Quantity",),
)
def resolve_earnings_target_shortfall(ctx) -> Answer:
    """Sum multi-occasion + relative earnings and subtract from purchase target."""
    if ctx.local("purchase-target-goal", "goal") is None:
        return decline("earnings shortfall ask requires a purchase target clause")
    entity = ctx.query["entity"]
    target_amt = float(ctx.query["target_amt"])
    target_cur = singular_form(ctx.reg, ctx.query["target_currency"])
    batches = list(ctx.store.by_kind(BatchEvidence))
    bases = sorted(
        [
            q
            for q in ctx.store.by_kind(Quantity)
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
        q.entity
        for q in bases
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
        preceding = [q for q in bases if q.provenance.sentence <= rel.provenance.sentence]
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


@consumer("multi-account-balance",
    batch_kinds=(
        "account-share-of-reference", "reference-account-balance",
    ),
    fact_kinds=("Quantity",),
)
def resolve_multi_account_balance(ctx) -> Answer:
    """Combined balance of N accounts each holding a fraction of a reference account."""
    entity = ctx.query["entity"]
    batches = list(ctx.store.by_kind(BatchEvidence))
    ref_balances = [b for b in batches if b.kind == "reference-account-balance"]
    if len(ref_balances) != 1:
        return decline("multi-account balance ask requires one reference account balance premise")
    ref_bal = ref_balances[0]
    ref_owner = ref_bal.entity
    ref_amt = ref_bal.value
    ref_cur = singular_form(ctx.reg, ref_bal.measure)

    acct_counts = [
        q
        for q in ctx.store.by_kind(Quantity)
        if q.entity == entity
        and ctx.reg.word_in_category(q.measure, "bank_account_noun")
        and ctx.reg.word_in_category(q.verb, "state")
    ]
    shares = [b for b in batches if b.kind == "account-share-of-reference" and b.container == ref_owner]
    if len(acct_counts) != 1 or len(shares) != 1:
        return decline(
            f"multi-account balance requires one account count for {entity!r} and one share of {ref_owner!r}'s balance"
        )
    count = acct_counts[0].value
    share = shares[0]
    if count <= 0 or share.value <= 0:
        return decline("account count and balance share must be positive")
    per_acct = evaluate(f"{ref_amt} * {share.value}", {}, ctx.log, source="per-account-balance")
    combined = evaluate(f"{count} * {per_acct}", {}, ctx.log, source="combined-accounts-balance")
    ctx.log.consumed_batch_keys.update((share.key(), ref_bal.key()))
    return Answer("number", combined, f"combined {ref_cur} balance across {count:g} accounts for {entity!r}")


@dataclass(frozen=True)
class FeeAccount:
    fee: BatchEvidence
    deadline: BatchEvidence
    coverage: float
    income: tuple[BatchEvidence, ...]


def select_fee_account(ctx) -> Selection[FeeAccount] | None:
    entity = ctx.query.get("entity")
    batches = list(ctx.store.by_kind(BatchEvidence))
    fees = [b for b in batches if b.kind == "fee-liability" and b.entity == entity]
    deadlines = [b for b in batches if b.kind == "fee-payment-deadline"]
    if not deadlines:
        return None
    if len(fees) != 1 or len(deadlines) != 1:
        return Selection.blocked(
            f"fee shortfall requires one stated fee liability and one payment deadline for {entity!r}"
        )
    fee = fees[0]
    dl = deadlines[0]
    if dl.container != fee.container:
        return Selection.blocked("payment deadline fee disagrees with stated fee liability")
    if dl.entity and dl.entity != entity:
        return Selection.blocked(f"payment deadline does not belong to {entity!r}")
    covs = [b for b in batches if b.kind == "fee-coverage-percent" and b.container == fee.container]
    incomes = [b for b in batches if b.kind == "periodic-pay-income"]
    cur = fee.measure
    if any(inc.measure != cur for inc in incomes):
        return Selection.blocked("periodic income currency must match fee liability currency")

    total_pct = 0.0
    for c in covs:
        if not 0.0 <= c.value <= 1.0:
            return Selection.blocked("coverage percentage must lie between 0% and 100%")
        total_pct += c.value
    if total_pct > 1.0:
        return Selection.blocked("total percentage coverage cannot exceed 100%")

    if any(row.entity and row.entity != entity for row in (*covs, *incomes)):
        return Selection.blocked("fee adjustments belong to another participant")
    return Selection(FeeAccount(fee, dl, total_pct, tuple(incomes)), (fee, dl), (*covs, *incomes))


def resolve_fee_liability_shortfall(ctx) -> Answer | None:
    selected = select_fee_account(ctx)
    if selected is None:
        return None
    if selected.failure:
        return selected.decline()
    account = selected.value
    fee, total_pct = account.fee, account.coverage
    dur_val, dur_unit = account.deadline.value, account.deadline.measure
    if total_pct:
        cov_amt = evaluate(f"{fee.value} * {total_pct}", {}, ctx.log, source="fee-scholarship-coverage")
        after_cov = evaluate(f"{fee.value} - {cov_amt}", {}, ctx.log, source="fee-after-coverage")
    else:
        after_cov = evaluate(str(fee.value), {}, ctx.log, source="fee-base-liability")

    income_parts: list[float] = []
    for inc in account.income:
        periods = convert_duration(
            dur_val,
            dur_unit,
            inc.container,
            ctx.reg,
            ctx.log,
            source="fee-deadline-periods",
            allow_cadence=True,
        )
        if periods is None or periods < 0:
            return decline(f"cannot convert deadline {dur_unit!r} to pay period {inc.container!r}")
        income_parts.append(evaluate(f"{inc.value} * {periods}", {}, ctx.log, source="fee-deadline-earnings"))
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
    return selected.project(
        ctx,
        "fee-shortfall",
        still_need,
        f"remaining {fee.measure} {fee.entity!r} still needs to pay for {fee.container!r}",
        unit=fee.measure,
    )


@consumer(
    "simple-interest-balance",
    applicable=when_any_batch("simple-interest-rate"),
    batch_kinds=("account-balance-diff", "simple-interest-rate"),
    fact_kinds=("Quantity",),
    applicable_kinds=("simple-interest-rate",),
)
def resolve_simple_interest_balance(ctx) -> Answer:
    """Compute P * (1 + r * T) for an account explicitly earning simple interest."""
    horizon = ctx.local("interest-horizon", "input")
    if horizon is None:
        return decline("simple interest balance ask requires an explicit duration horizon")
    entity = ctx.query["entity"]
    h_val = float(horizon["horizon_value"])
    h_unit = singular_form(ctx.reg, str(horizon.get("horizon_unit", "")))
    if h_val <= 0 or not h_unit:
        return decline("interest duration horizon must be positive")

    batches = list(ctx.store.by_kind(BatchEvidence))
    rates = [b for b in batches if b.kind == "simple-interest-rate" and b.entity == entity]
    if len(rates) != 1:
        return decline(f"simple interest requires one rate owned by {entity!r}")
    rate = rates[0]
    # Strictly require pack-declared simple interest descriptor (declines compound interest!).
    if not rate.attribute or not ctx.reg.word_in_category(rate.attribute, "simple_interest_descriptor"):
        return decline(f"interest type {rate.attribute!r} is not simple interest")
    if rate.value <= 0:
        return decline("interest rate must be positive")

    factor = ctx.reg.unit_conversion_factor(h_unit, rate.measure, allow_cadence=True)
    if factor is None:
        return decline(f"cannot convert horizon {h_unit!r} to interest period {rate.measure!r}")
    periods = evaluate(f"{h_val} * {factor}", {}, ctx.log, source="simple-interest-periods")

    # Resolve principal either directly for `entity` or via an account-balance-diff from another holder.
    consumed = [rate]
    direct_qs = [
        q
        for q in ctx.store.by_kind(Quantity)
        if q.entity == entity
        and q.is_state
        and ctx.reg.word_in_category(q.measure, "currency")
        and not q.provenance.modal
    ]
    diffs = [
        b
        for b in batches
        if b.kind == "account-balance-diff" and (b.entity == entity or b.container == entity)
    ]

    if len(direct_qs) == 1 and not diffs:
        principal = evaluate(str(direct_qs[0].value), {}, ctx.log, source="simple-interest-principal")
    elif len(diffs) == 1:
        diff = diffs[0]
        other = diff.container if diff.entity == entity else diff.entity
        other_qs = [
            q
            for q in ctx.store.by_kind(Quantity)
            if q.entity == other and q.is_state and q.measure == diff.measure and not q.provenance.modal
        ]
        if len(other_qs) != 1:
            return decline(f"account balance comparison needs one opening balance for {other!r}")
        if ctx.reg.word_in_category(diff.marker, "higher"):
            sign = 1 if diff.entity == entity else -1
        elif ctx.reg.word_in_category(diff.marker, "lower"):
            sign = -1 if diff.entity == entity else 1
        else:
            return decline(f"unrecognized balance comparison direction {diff.marker!r}")
        op = "+" if sign == 1 else "-"
        principal = evaluate(
            f"{other_qs[0].value} {op} {diff.value}",
            {},
            ctx.log,
            source="simple-interest-principal",
        )
        consumed.append(diff)
    else:
        return decline(f"cannot determine unique opening principal for {entity!r}")

    if principal < 0:
        return decline("account principal cannot be negative")

    interest = evaluate(
        f"{principal} * {rate.value} * {periods}",
        {},
        ctx.log,
        source="simple-interest-accrued",
    )
    balance = evaluate(f"{principal} + {interest}", {}, ctx.log, source="simple-interest-closing-balance")
    ctx.log.consumed_batch_keys.update(b.key() for b in consumed)
    return Answer(
        "number",
        balance,
        f"{entity!r}'s balance after {h_val:g} {h_unit} at {rate.value * 100:g}% simple interest per {rate.measure}",
    )


@consumer(
    "loan-horizon-payment-diff",
    batch_kinds=("loan-principal", "loan-repayment-horizon", "simple-interest-rate"),
    fact_kinds=("Expenditure",),
)
def resolve_loan_horizon_payment_diff(ctx) -> Answer:
    """Compute P / periods(revised) - P / periods(baseline) for a zero-interest loan."""
    comp = ctx.local("horizon-comparison", "input")
    if comp is None:
        return decline("loan payment difference ask requires an explicit horizon comparison")
    entity = ctx.query["entity"]
    out_period = singular_form(ctx.reg, ctx.query["out_period"])
    new_val = float(comp["new_val"])
    new_unit = singular_form(ctx.reg, str(comp["new_unit"]))
    old_val = float(comp["old_val"])
    old_unit = singular_form(ctx.reg, str(comp["old_unit"]))

    batches = list(ctx.store.by_kind(BatchEvidence))
    # Never apply zero-interest division if any interest rate was stated!
    if any(b.kind == "simple-interest-rate" for b in batches):
        return decline("cannot compute zero-interest repayment difference when an interest rate is stated")

    principals = [b for b in batches if b.kind == "loan-principal" and b.entity == entity]
    purchase_exps = [
        e
        for e in ctx.store.by_kind(Expenditure)
        if e.entity == entity and e.basis == "purchase" and not e.provenance.modal
    ]
    horizons = [b for b in batches if b.kind == "loan-repayment-horizon" and b.entity == entity]
    if len(horizons) != 2:
        return decline(
            f"loan payment difference needs one principal and two repayment horizons for {entity!r}"
        )
    if len(principals) == 1 and not purchase_exps:
        principal_val = principals[0].value
        consumed_principals = [principals[0]]
    elif not principals and len(purchase_exps) == 1:
        principal_val = purchase_exps[0].value
        consumed_principals = []
    else:
        return decline(
            f"loan payment difference needs one principal and two repayment horizons for {entity!r}"
        )
    if principal_val <= 0:
        return decline("loan principal must be positive")

    # Verify both horizons specify full repayment and match the asked horizons.
    for h in horizons:
        if h.attribute and not ctx.reg.word_in_category(h.attribute, "complete_account_attribute"):
            return decline(f"repayment qualifier {h.attribute!r} does not establish full principal repayment")

    by_role = {h.marker: h for h in horizons}
    if "baseline" not in by_role or "revised" not in by_role:
        return decline("loan horizons must distinguish a baseline and revised repayment schedule")
    base_h, rev_h = by_role["baseline"], by_role["revised"]

    f_rev_stated = ctx.reg.unit_conversion_factor(rev_h.measure, out_period, allow_cadence=True)
    f_base_stated = ctx.reg.unit_conversion_factor(base_h.measure, out_period, allow_cadence=True)
    f_new_asked = ctx.reg.unit_conversion_factor(new_unit, out_period, allow_cadence=True)
    f_old_asked = ctx.reg.unit_conversion_factor(old_unit, out_period, allow_cadence=True)
    if None in (f_rev_stated, f_base_stated, f_new_asked, f_old_asked):
        return decline(f"cannot convert loan horizons into {out_period!r}")

    rev_periods = evaluate(f"{rev_h.value} * {f_rev_stated}", {}, ctx.log, source="loan-revised-periods")
    base_periods = evaluate(f"{base_h.value} * {f_base_stated}", {}, ctx.log, source="loan-baseline-periods")
    asked_new_p = new_val * f_new_asked
    asked_old_p = old_val * f_old_asked
    if abs(rev_periods - asked_new_p) > 1e-6 or abs(base_periods - asked_old_p) > 1e-6:
        return decline("asked loan horizons do not match the stated baseline and revised repayment periods")
    if rev_periods <= 0 or base_periods <= 0 or rev_periods >= base_periods:
        return decline(
            "revised repayment horizon must be positive and shorter than baseline for 'how much more'"
        )

    rev_payment = evaluate(
        f"{principal_val} / {rev_periods}",
        {},
        ctx.log,
        source="loan-revised-periodic-payment",
    )
    base_payment = evaluate(
        f"{principal_val} / {base_periods}",
        {},
        ctx.log,
        source="loan-baseline-periodic-payment",
    )
    diff = evaluate(
        f"{rev_payment} - {base_payment}",
        {},
        ctx.log,
        source="loan-periodic-payment-difference",
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in (*consumed_principals, base_h, rev_h))
    return Answer(
        "number",
        diff,
        f"extra per-{out_period} payment for {entity!r} paying {principal_val:g} over {rev_h.value:g} {rev_h.measure} instead of {base_h.value:g} {base_h.measure}",
    )


def initial_payment_balance(ctx):
    """A standalone initial payment reduces a single stated liability."""
    from ....kernel.resource_equations import resource_residual
    from ....kernel.source_coverage import uncovered_units

    entity = ctx.query.get("entity")
    costs = [b for b in ctx.store.by_kind(BatchEvidence) if b.kind == "definite-item-cost"]
    other_batches = [b for b in ctx.store.by_kind(BatchEvidence) if b.kind != "definite-item-cost"]
    payments = [
        q for q in ctx.store.by_kind(Quantity)
        if q.entity == entity
        and not q.is_state
        and ctx.reg.word_in_category(q.verb, "payment_verb")
        and not q.provenance.modal
        and not q.provenance.assumption
    ]
    if (len(costs) == 1 and not other_batches and len(payments) == 1
            and len(ctx.store.by_kind(Quantity)) == 1):
        cost_row = costs[0]
        pay_q = payments[0]
        pay_sent = next(
            (r for r in ctx.premises if r.sentence_index == pay_q.provenance.sentence),
            None,
        )
        has_initial_payment = pay_sent is not None and any(
            ctx.reg.unit_in_category(u, "initial_payment_noun") for u in pay_sent.units
        )
        if (has_initial_payment
                and cost_row.value > 0
                and pay_q.value > 0
                and pay_q.measure == cost_row.measure
                and pay_q.provenance.sentence > cost_row.provenance.sentence
                and not cost_row.provenance.modal
                and not cost_row.provenance.assumption
                and not uncovered_units(ctx.question, ctx.match.consumed)):
            if pay_q.value > cost_row.value:
                return decline("repayments cannot exceed the stated liability")
            result = resource_residual(
                [cost_row.value], [pay_q.value],
                ctx.log, source="downpayment-balance",
            )
            ctx.log.consumed_batch_keys.add(cost_row.key())
            return Answer("number", result, f"{result:g} {cost_row.measure} still owed")
    return None
