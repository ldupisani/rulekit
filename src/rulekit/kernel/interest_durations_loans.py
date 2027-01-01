"""Phase 8 resolvers: simple-interest balances, compound-duration activity counts,
scaled work production costs, and zero-interest loan horizon payment differences.
"""

from __future__ import annotations

import math

from .answer import Answer
from .consumers.stated import decline
from .evaluate import evaluate
from .model import BatchEvidence, Expenditure, Quantity


def resolve_simple_interest_balance(ctx) -> Answer:
    """Compute P * (1 + r * T) for an account explicitly earning simple interest."""
    horizon = ctx.local("interest-horizon", "input")
    if horizon is None:
        return decline("simple interest balance ask requires an explicit duration horizon")
    entity = ctx.query["entity"]
    h_val = float(horizon["horizon_value"])
    h_unit = ctx.reg.plural_to_singular.get(
        str(horizon.get("horizon_unit", "")), str(horizon.get("horizon_unit", ""))
    )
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
        q for q in ctx.store.by_kind(Quantity)
        if q.entity == entity
        and q.is_state
        and ctx.reg.word_in_category(q.measure, "currency")
        and not q.provenance.modal
    ]
    diffs = [b for b in batches if b.kind == "account-balance-diff" and (b.entity == entity or b.container == entity)]

    if len(direct_qs) == 1 and not diffs:
        principal = evaluate(str(direct_qs[0].value), {}, ctx.log, source="simple-interest-principal")
    elif len(diffs) == 1:
        diff = diffs[0]
        other = diff.container if diff.entity == entity else diff.entity
        other_qs = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == other
            and q.is_state
            and q.measure == diff.measure
            and not q.provenance.modal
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
            f"{other_qs[0].value} {op} {diff.value}", {}, ctx.log, source="simple-interest-principal",
        )
        consumed.append(diff)
    else:
        return decline(f"cannot determine unique opening principal for {entity!r}")

    if principal < 0:
        return decline("account principal cannot be negative")

    interest = evaluate(
        f"{principal} * {rate.value} * {periods}", {}, ctx.log, source="simple-interest-accrued",
    )
    balance = evaluate(f"{principal} + {interest}", {}, ctx.log, source="simple-interest-closing-balance")
    ctx.log.consumed_batch_keys.update(b.key() for b in consumed)
    return Answer(
        "number",
        balance,
        f"{entity!r}'s balance after {h_val:g} {h_unit} at {rate.value * 100:g}% simple interest per {rate.measure}",
    )


def _same_single_participant(asked: str, stated: str, all_stated: set[str]) -> bool:
    if asked == stated:
        return True
    # Allow title/prefix match ('grandpa' -> 'grandpa lou') ONLY when the document has one participant.
    return len(all_stated) == 1 and asked in stated.split()


def resolve_max_items_over_days(ctx) -> Answer:
    """Compute floor(day1_duration / item_duration) * (1 + sum(relative multipliers))."""
    horizon = ctx.local("day-count-horizon", "input")
    if horizon is None:
        return decline("maximum items ask requires an explicit day-count horizon")
    asked_entity = ctx.query["entity"]
    asked_item = ctx.reg.plural_to_singular.get(ctx.query["item"], ctx.query["item"])
    asked_days = float(horizon["day_count"])
    day_unit = ctx.reg.plural_to_singular.get(
        str(horizon.get("day_unit", "")), str(horizon.get("day_unit", ""))
    )
    if asked_days < 2 or not float(asked_days).is_integer() or day_unit != "day":
        return decline("day-count horizon must name an integer number of days >= 2")

    batches = list(ctx.store.by_kind(BatchEvidence))
    item_durs = [
        b for b in batches
        if (
            b.kind in ("media-item-duration", "scheduled-event-duration")
            and b.entity == asked_item
        )
        or (
            b.kind == "uniform-section-size"
            and b.container == asked_item
        )
    ]
    sessions = [b for b in batches if b.kind == "day-activity-duration"]
    rels = [b for b in batches if b.kind == "day-relative-item-count"]

    if len(item_durs) != 1 or len(sessions) != 1:
        return decline("max-items calculation needs one per-item duration and one base day duration")
    item_dur = item_durs[0]
    session = sessions[0]
    if item_dur.value <= 0:
        return decline("per-item duration must be positive")
    if session.marker != asked_item:
        return decline(f"session item {session.marker!r} differs from asked {asked_item!r}")

    all_entities = {session.entity, *(r.entity for r in rels)}
    if not _same_single_participant(asked_entity, session.entity, all_entities):
        return decline(f"session participant {session.entity!r} differs from asked {asked_entity!r}")

    # Convert compound duration (d1 + d2) into item_dur's unit.
    f1 = ctx.reg.unit_conversion_factor(session.measure, item_dur.measure, allow_cadence=False)
    if f1 is None:
        return decline(f"cannot convert {session.measure!r} to {item_dur.measure!r}")
    total_dur = evaluate(f"{session.value} * {f1}", {}, ctx.log, source="activity-duration-part1")
    if session.attribute and session.per_member > 0:
        f2 = ctx.reg.unit_conversion_factor(session.attribute, item_dur.measure, allow_cadence=False)
        if f2 is None:
            return decline(f"cannot convert {session.attribute!r} to {item_dur.measure!r}")
        part2 = evaluate(f"{session.per_member} * {f2}", {}, ctx.log, source="activity-duration-part2")
        total_dur = evaluate(f"{total_dur} + {part2}", {}, ctx.log, source="activity-duration-total")

    raw_day1 = evaluate(f"{total_dur} / {item_dur.value}", {}, ctx.log, source="activity-day1-raw-items")
    day1_count = float(math.floor(raw_day1 + 1e-9))
    if day1_count <= 0:
        return decline("session duration is shorter than a single full-length item")

    day_counts: dict[str, float] = {session.container.casefold(): day1_count}
    consumed = [item_dur, session]
    for rel in rels:
        if rel.measure != asked_item:
            return decline(f"relative day item {rel.measure!r} differs from asked {asked_item!r}")
        if not _same_single_participant(asked_entity, rel.entity, all_entities):
            return decline("relative day activity names a different participant")
        ref_day = rel.marker.casefold()
        cur_day = rel.container.casefold()
        if ref_day not in day_counts or cur_day in day_counts:
            return decline("relative day count references an unknown or duplicate weekday")
        if rel.value <= 0:
            return decline("relative day multiplier must be positive")
        day_counts[cur_day] = evaluate(
            f"{day_counts[ref_day]} * {rel.value}", {}, ctx.log, source="activity-relative-day-items",
        )
        consumed.append(rel)

    if len(day_counts) != int(asked_days):
        return decline(f"recorded {len(day_counts)} days, expected {int(asked_days)}")

    total_items = (
        day1_count
        if len(day_counts) == 1
        else evaluate(
            " + ".join(str(v) for v in day_counts.values()), {}, ctx.log, source="activity-max-items-total",
        )
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in consumed)
    return Answer(
        "number",
        total_items,
        f"maximum full-length {asked_item}s watched across {int(asked_days)} days",
    )


def _works_compatible(a: str, b: str, reg) -> bool:
    if a == b:
        return True
    # Two works in the same commercial_product_family (e.g., 'movie' and 'film' in 'audiovisual_product').
    for cat in ("audiovisual_product", "audio_product", "publication_product"):
        if reg.word_in_category(a, cat) and reg.word_in_category(b, cat):
            return True
    return False


def resolve_scaled_work_total_cost(ctx) -> Answer:
    """Compute (L_old * (1 ± p) converted to cost unit) * (C_old * k) for a new work."""
    goal = ctx.local("production-target", "goal")
    if goal is None:
        return decline("scaled work cost ask requires an explicit target work goal")
    owner = str(goal.get("owner", ""))
    asked_work = str(goal.get("work_noun", ""))

    batches = list(ctx.store.by_kind(BatchEvidence))
    durs = [b for b in batches if b.kind == "scaled-work-duration"]
    priors = [b for b in batches if b.kind == "prior-work-unit-cost"]
    scaleds = [b for b in batches if b.kind == "scaled-work-unit-cost"]
    if len(durs) != 1 or len(priors) != 1 or len(scaleds) != 1:
        return decline("scaled work total cost needs duration change, prior unit cost, and scaled unit cost")
    dur, prior, scaled = durs[0], priors[0], scaleds[0]

    if owner and dur.entity != owner:
        return decline(f"work owner {dur.entity!r} differs from asked owner {owner!r}")
    if not _works_compatible(dur.container, asked_work, ctx.reg) or not _works_compatible(
        scaled.entity, asked_work, ctx.reg
    ):
        return decline("target work type disagrees with the duration and cost statements")
    if prior.container != scaled.measure:
        return decline("prior and scaled unit costs use different per-unit duration measures")
    if dur.value <= 0 or prior.value <= 0 or scaled.value <= 0:
        return decline("duration, prior unit cost, and cost multiplier must all be positive")

    if ctx.reg.word_in_category(dur.marker, "dimension_more"):
        factor = evaluate(f"1 + {dur.fraction}", {}, ctx.log, source="scaled-work-duration-factor")
    elif ctx.reg.word_in_category(dur.marker, "dimension_less"):
        factor = evaluate(f"1 - {dur.fraction}", {}, ctx.log, source="scaled-work-duration-factor")
        if factor <= 0:
            return decline("duration reduction of 100% or more is invalid")
    else:
        return decline(f"unrecognized duration comparative {dur.marker!r}")

    unit_conv = ctx.reg.unit_conversion_factor(dur.measure, prior.container, allow_cadence=False)
    if unit_conv is None:
        return decline(f"cannot convert work duration unit {dur.measure!r} to cost unit {prior.container!r}")

    new_dur_in_orig = evaluate(f"{dur.value} * {factor}", {}, ctx.log, source="scaled-work-new-duration")
    new_dur_in_cost_unit = evaluate(
        f"{new_dur_in_orig} * {unit_conv}", {}, ctx.log, source="scaled-work-duration-converted",
    )
    new_unit_cost = evaluate(
        f"{prior.value} * {scaled.value}", {}, ctx.log, source="scaled-work-new-unit-cost",
    )
    total_cost = evaluate(
        f"{new_dur_in_cost_unit} * {new_unit_cost}", {}, ctx.log, source="scaled-work-total-cost",
    )
    ctx.log.consumed_batch_keys.update((dur.key(), prior.key(), scaled.key()))
    return Answer(
        "number",
        total_cost,
        f"total cost for {owner or dur.entity!r}'s new {asked_work} ({new_dur_in_cost_unit:g} {prior.container}s at {new_unit_cost:g}/{prior.container})",
    )


def resolve_loan_horizon_payment_diff(ctx) -> Answer:
    """Compute P / periods(revised) - P / periods(baseline) for a zero-interest loan."""
    comp = ctx.local("horizon-comparison", "input")
    if comp is None:
        return decline("loan payment difference ask requires an explicit horizon comparison")
    entity = ctx.query["entity"]
    out_period = ctx.reg.plural_to_singular.get(ctx.query["out_period"], ctx.query["out_period"])
    new_val = float(comp["new_val"])
    new_unit = ctx.reg.plural_to_singular.get(str(comp["new_unit"]), str(comp["new_unit"]))
    old_val = float(comp["old_val"])
    old_unit = ctx.reg.plural_to_singular.get(str(comp["old_unit"]), str(comp["old_unit"]))

    batches = list(ctx.store.by_kind(BatchEvidence))
    # Never apply zero-interest division if any interest rate was stated!
    if any(b.kind == "simple-interest-rate" for b in batches):
        return decline("cannot compute zero-interest repayment difference when an interest rate is stated")

    principals = [b for b in batches if b.kind == "loan-principal" and b.entity == entity]
    purchase_exps = [
        e for e in ctx.store.by_kind(Expenditure)
        if e.entity == entity and e.basis == "purchase" and not e.provenance.modal
    ]
    horizons = [b for b in batches if b.kind == "loan-repayment-horizon" and b.entity == entity]
    if len(horizons) != 2:
        return decline(f"loan payment difference needs one principal and two repayment horizons for {entity!r}")
    if len(principals) == 1 and not purchase_exps:
        principal_val = principals[0].value
        consumed_principals = [principals[0]]
    elif not principals and len(purchase_exps) == 1:
        principal_val = purchase_exps[0].value
        consumed_principals = []
    else:
        return decline(f"loan payment difference needs one principal and two repayment horizons for {entity!r}")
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
        return decline("revised repayment horizon must be positive and shorter than baseline for 'how much more'")

    rev_payment = evaluate(
        f"{principal_val} / {rev_periods}", {}, ctx.log, source="loan-revised-periodic-payment",
    )
    base_payment = evaluate(
        f"{principal_val} / {base_periods}", {}, ctx.log, source="loan-baseline-periodic-payment",
    )
    diff = evaluate(
        f"{rev_payment} - {base_payment}", {}, ctx.log, source="loan-periodic-payment-difference",
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in (*consumed_principals, base_h, rev_h))
    return Answer(
        "number",
        diff,
        f"extra per-{out_period} payment for {entity!r} paying {principal_val:g} over {rev_h.value:g} {rev_h.measure} instead of {base_h.value:g} {base_h.measure}",
    )
