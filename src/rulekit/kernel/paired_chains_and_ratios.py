"""Phase 7 (GSM8K 201–300): Paired multi-period comparisons, simultaneous future
age chains, inverse speed-ratio duration averages, ordinal birth-chain ages,
annual occasion gift accumulation, relative container capacity fit ratios,
created-work percentage duration adjustments, and 3-variable affine systems.
"""

from __future__ import annotations

import math

from .answer import Answer, AnswerAssumption
from .consumers.stated import decline
from .evaluate import evaluate
from .model import BatchEvidence, GroupTotal
from .rate_calculation import convert_duration, convert_exact_duration


def _norm(reg, word: str) -> str:
    return reg.plural_to_singular.get(word, word)


def _duration_ratio(value: float, src_unit: str, dst_unit: str, reg, log, *, source: str) -> float | None:
    if src_unit == dst_unit:
        return value
    res = convert_exact_duration(value, src_unit, dst_unit, reg, log, source=source)
    if res is not None:
        return res
    return convert_duration(value, src_unit, dst_unit, reg, log, source=source, allow_cadence=True)


def resolve_paired_period_combined_total(ctx) -> Answer:
    """Sum paired actor amounts across distinct time-of-day periods (r0=213)."""
    asked_item = _norm(ctx.reg, ctx.query["measure"])
    asked_qual = ctx.query.get("qualifier", "") or ""
    asked_verb = ctx.query["verb"]

    rows = [
        b for b in ctx.store.by_kind(BatchEvidence)
        if b.kind in ("period-paired-multiple", "period-paired-offset")
        and b.measure == asked_item
        and b.verb == asked_verb
        and (not asked_qual or not b.attribute or b.attribute == asked_qual)
    ]
    if not rows:
        return decline(f"no paired-period evidence found for {asked_item!r}/{asked_verb!r}")

    seen_periods: set[str] = set()
    period_totals: list[float] = []
    pair_ref: frozenset[str] | None = None
    for row in rows:
        if row.container in seen_periods:
            return decline(f"duplicate paired-period entries for {row.container!r}")
        seen_periods.add(row.container)
        cur_pair = frozenset((row.entity, row.site))
        if pair_ref is None:
            pair_ref = cur_pair
        elif cur_pair != pair_ref:
            return decline("paired-period statements name inconsistent participant pairs")

        a1_val = row.value
        if row.kind == "period-paired-multiple":
            a2_val = evaluate(f"{a1_val} * {row.per_member}", {}, ctx.log, source=f"paired-{row.container}-mult")
        else:
            sign = ctx.reg.attrs.get(row.marker, {}).get("count_dir_sign")
            if sign is None:
                return decline(f"unsupported comparison direction {row.marker!r}")
            expr = f"{a1_val} + {row.per_member}" if sign > 0 else f"{a1_val} - {row.per_member}"
            a2_val = evaluate(expr, {}, ctx.log, source=f"paired-{row.container}-offset")
        if a2_val < 0:
            return decline(f"computed negative amount in {row.container!r}")
        period_sum = evaluate(f"{a1_val} + {a2_val}", {}, ctx.log, source=f"paired-{row.container}-sum")
        period_totals.append(period_sum)

    total = period_totals[0]
    for pt in period_totals[1:]:
        total = evaluate(f"{total} + {pt}", {}, ctx.log, source="paired-periods-grand-total")

    ctx.log.consumed_batch_keys.update(r.key() for r in rows)
    return Answer("number", total, f"combined {asked_item} total across {len(rows)} periods")


def resolve_simultaneous_future_age(ctx) -> Answer:
    """Solve simultaneous future age ratio chain A = m1*B, B = m2*C (r0=217)."""
    target = ctx.query["entity"]
    batches = list(ctx.store.by_kind(BatchEvidence))
    chains = [b for b in batches if b.kind == "simultaneous-age-chain"]
    anchors = [b for b in batches if b.kind == "future-age-anchor"]
    if len(chains) != 1 or len(anchors) != 1:
        return decline("simultaneous age query requires one ratio chain and one future age anchor")
    chain, anchor = chains[0], anchors[0]

    a, b, c = chain.entity, chain.container, chain.site
    m1, m2 = chain.value, chain.per_member
    if m1 <= 0 or m2 <= 0 or anchor.value <= 0:
        return decline("age ratios and anchor age must be positive")
    if target not in (a, b, c) or anchor.entity not in (a, b, c):
        return decline("asked or anchored person is not part of the stated age ratio chain")

    # Convert anchor to chain's unit if needed
    anchor_val = _duration_ratio(anchor.value, anchor.measure, chain.measure, ctx.reg, ctx.log, source="age-anchor-unit")
    if anchor_val is None:
        return decline(f"cannot convert {anchor.measure!r} into {chain.measure!r}")

    if anchor.entity == c:
        b_age = evaluate(f"{anchor_val} * {m2}", {}, ctx.log, source="age-chain-middle")
        a_age = evaluate(f"{b_age} * {m1}", {}, ctx.log, source="age-chain-top")
        ages = {a: a_age, b: b_age, c: anchor_val}
    elif anchor.entity == b:
        a_age = evaluate(f"{anchor_val} * {m1}", {}, ctx.log, source="age-chain-top")
        c_age = evaluate(f"{anchor_val} / {m2}", {}, ctx.log, source="age-chain-bottom")
        ages = {a: a_age, b: anchor_val, c: c_age}
    else:
        b_age = evaluate(f"{anchor_val} / {m1}", {}, ctx.log, source="age-chain-middle")
        c_age = evaluate(f"{b_age} / {m2}", {}, ctx.log, source="age-chain-bottom")
        ages = {a: anchor_val, b: b_age, c: c_age}

    ctx.log.consumed_batch_keys.update((chain.key(), anchor.key()))
    return Answer("number", ages[target], f"simultaneous future age of {target}")


def resolve_inverse_speed_pair_average(ctx) -> Answer:
    """Average completion duration of two participants given inverse speed multiple (r0=230).

    Explicitly named duration holders resolve unconditionally (`a1` -> slower
    is `mult * dur`; `a2` -> faster is `dur / mult`). When the coordinated
    duration clause uses an ambiguous pronoun ('her'/'him') with both names
    in scope, `ordinary` mode prompts for clarification while `word-problem`
    discloses `coordinated-clause-subject-antecedent` (binding to the subject
    of the preceding speed-ratio clause).
    """
    asked_unit = _norm(ctx.reg, ctx.query["asked_unit"])
    pair_count = float(ctx.query["pair_count"])
    asked_verb = ctx.query.get("verb", "")
    asked_obj = _norm(ctx.reg, ctx.query.get("object", ""))
    if abs(pair_count - 2.0) > 1e-9:
        return decline("inverse speed pair average requires pair count 2")

    batches = list(ctx.store.by_kind(BatchEvidence))
    ratios = [
        b for b in batches
        if b.kind == "activity-speed-ratio"
        and (not asked_verb or b.verb == asked_verb)
    ]
    durs = [
        b for b in batches
        if b.kind == "work-activity-duration"
        and (not asked_verb or b.verb == asked_verb)
        and (not asked_obj or b.container == asked_obj)
    ]
    if len(ratios) != 1 or len(durs) != 1:
        return decline("inverse speed pair average requires one speed ratio and one activity duration")
    ratio, dur = ratios[0], durs[0]
    mult = ratio.value
    if mult <= 0 or dur.value <= 0:
        return decline("speed multiplier and duration must be positive")

    stated_dur = _duration_ratio(dur.value, dur.measure, asked_unit, ctx.reg, ctx.log, source="speed-pair-stated-unit")
    if stated_dur is None:
        return decline(f"cannot convert {dur.measure!r} into {asked_unit!r}")

    ctx.log.consumed_batch_keys.update((ratio.key(), dur.key()))
    sentences = tuple(sorted({ratio.provenance.sentence, dur.provenance.sentence}))
    a1, a2 = ratio.entity, ratio.site

    # Explicit named actor: unambiguous in both reading modes.
    if dur.entity == a1:
        slow_dur = evaluate(f"{stated_dur} * {mult}", {}, ctx.log, source="speed-pair-slow-duration")
        total_dur = evaluate(f"{stated_dur} + {slow_dur}", {}, ctx.log, source="speed-pair-total")
        avg_dur = evaluate(f"{total_dur} / {pair_count}", {}, ctx.log, source="speed-pair-average")
        return Answer("number", avg_dur, f"average {asked_unit}s for {a1} and {a2}")

    if dur.entity == a2:
        fast_dur = evaluate(f"{stated_dur} / {mult}", {}, ctx.log, source="speed-pair-fast-duration")
        total_dur = evaluate(f"{fast_dur} + {stated_dur}", {}, ctx.log, source="speed-pair-total")
        avg_dur = evaluate(f"{total_dur} / {pair_count}", {}, ctx.log, source="speed-pair-average")
        return Answer("number", avg_dur, f"average {asked_unit}s for {a1} and {a2}")

    # Pronoun in coordinated clause ('her'/'him'): genuinely ambiguous between
    # first-clause subject `a1` and nearer object `a2`.
    if not ctx.reg.word_in_category(dur.entity, "singular_animate_object_pronoun"):
        return decline(f"duration holder {dur.entity!r} does not match {a1!r} or {a2!r}")

    slow_if_a1 = evaluate(f"{stated_dur} * {mult}", {}, ctx.log, source="speed-pair-slow-if-subject")
    tot_if_a1 = evaluate(f"{stated_dur} + {slow_if_a1}", {}, ctx.log, source="speed-pair-total-if-subject")
    avg_if_a1 = evaluate(f"{tot_if_a1} / {pair_count}", {}, ctx.log, source="speed-pair-avg-if-subject")

    fast_if_a2 = evaluate(f"{stated_dur} / {mult}", {}, ctx.log, source="speed-pair-fast-if-nearest")
    tot_if_a2 = evaluate(f"{fast_if_a2} + {stated_dur}", {}, ctx.log, source="speed-pair-total-if-nearest")
    avg_if_a2 = evaluate(f"{tot_if_a2} / {pair_count}", {}, ctx.log, source="speed-pair-avg-if-nearest")

    if ctx.reg.assumption_reading == "ordinary":
        from .assumptions import alternatives
        req = alternatives(
            ctx,
            f"Does '{dur.entity}' refer to {a1} (subject of the speed comparison, average {avg_if_a1:g} {asked_unit}s) or {a2} (average {avg_if_a2:g} {asked_unit}s)?",
            [
                ("subject-antecedent", f"{a1} ({avg_if_a1:g} {asked_unit}s)", f"Bind '{dur.entity}' to the first-clause subject {a1}."),
                ("nearest-antecedent", f"{a2} ({avg_if_a2:g} {asked_unit}s)", f"Bind '{dur.entity}' to the nearer antecedent {a2}."),
            ],
        )
        if not req.selected:
            return Answer("decline", None, req.prompt, clarification=req)
        choice = req.selected.partition("/")[0]
        if choice == "nearest-antecedent":
            return Answer("number", avg_if_a2, f"average {asked_unit}s for {a1} and {a2}", clarification=req)
        return Answer(
            "number",
            avg_if_a1,
            f"average {asked_unit}s for {a1} and {a2}",
            clarification=req,
            assumptions=(
                AnswerAssumption(
                    "coordinated-clause-subject-antecedent",
                    f"Bind '{dur.entity}' in the coordinated duration clause to the subject '{a1}' of the preceding speed comparison.",
                    sentences,
                    origin="confirmed",
                ),
            ),
        )

    return Answer(
        "number",
        avg_if_a1,
        f"average {asked_unit}s for {a1} and {a2}",
        assumptions=(
            AnswerAssumption(
                "coordinated-clause-subject-antecedent",
                f"Bind '{dur.entity}' in the coordinated duration clause to the subject '{a1}' of the preceding speed comparison.",
                sentences,
            ),
        ),
    )


def resolve_ordinal_birth_chain_age(ctx) -> Answer:
    """Propagate child ages along an ordinal birth-interval chain (r0=232)."""
    target_ord = ctx.query["ordinal"]
    asked_unit = _norm(ctx.reg, ctx.query.get("unit") or "year")
    batches = list(ctx.store.by_kind(BatchEvidence))

    totals = [b for b in batches if b.kind == "birth-chain-total"]
    anchors = [b for b in batches if b.kind == "birth-chain-anchor"]
    gaps = [b for b in batches if b.kind in ("birth-chain-gap", "birth-chain-birthday-gap")]
    if len(anchors) != 1:
        return decline("birth-chain age requires exactly one anchor birth duration ago")
    anchor = anchors[0]

    anchor_age = _duration_ratio(anchor.value, anchor.measure, asked_unit, ctx.reg, ctx.log, source="birth-anchor-age")
    if anchor_age is None or anchor_age < 0:
        return decline("invalid anchor birth duration")
    known: dict[str, float] = {anchor.attribute: anchor_age}

    edges: list[tuple[str, str, float, BatchEvidence]] = []
    for g in gaps:
        if g.kind == "birth-chain-gap":
            delta = _duration_ratio(g.value, g.measure, asked_unit, ctx.reg, ctx.log, source=f"birth-gap-{g.attribute}")
        else:
            bday_idx = ctx.reg.attrs.get(g.container, {}).get("ordinal_index")
            if bday_idx is None or bday_idx <= 0:
                return decline(f"unsupported birthday ordinal {g.container!r}")
            delta = _duration_ratio(float(bday_idx), "year", asked_unit, ctx.reg, ctx.log, source=f"birth-bday-{g.attribute}")
        if delta is None or delta < 0:
            return decline("invalid birth interval gap")
        edges.append((g.site, g.attribute, delta, g))

    changed = True
    while changed:
        changed = False
        for prev_ord, new_ord, delta, _ in edges:
            if prev_ord in known and new_ord not in known:
                age = evaluate(f"{known[prev_ord]} - {delta}", {}, ctx.log, source=f"birth-age-{new_ord}")
                if age < 0:
                    return decline(f"birth chain yields negative age for {new_ord!r}")
                known[new_ord] = age
                changed = True

    if target_ord not in known:
        return decline(f"birth chain does not determine age of {target_ord!r} child")

    # Verify target ordinal does not exceed stated total children if given.
    target_idx = ctx.reg.attrs.get(target_ord, {}).get("ordinal_index")
    for t in totals:
        if target_idx is not None and target_idx > t.value + 1e-9:
            return decline("asked child ordinal exceeds stated family size")

    ctx.log.consumed_batch_keys.update(b.key() for b in (anchor, *totals, *gaps))
    return Answer("number", known[target_ord], f"age of {target_ord} child in {asked_unit}s")


def resolve_annual_gift_accumulation(ctx, entity: str, measure: str, ask_verb: str) -> Answer | None:
    """Solve recurring annual gift schedule + end-of-period multiplicative bonus gift (r0=235)."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    scheds = [b for b in batches if b.kind == "annual-gift-schedule"]
    horizons = [b for b in batches if b.kind == "annual-gift-horizon" and b.entity == entity]
    bonuses = [b for b in batches if b.kind == "end-of-period-multiple-gift"]
    if not scheds and not horizons and not bonuses:
        return None
    if len(scheds) != 1 or len(horizons) != 1 or len(bonuses) != 1:
        return decline("annual gift accumulation requires one schedule, one horizon, and one bonus gift")
    sched, horizon, bonus = scheds[0], horizons[0], bonuses[0]

    asked_item = _norm(ctx.reg, measure)
    if bonus.measure != asked_item:
        return decline(f"bonus gift item {bonus.measure!r} differs from asked item {asked_item!r}")

    span_years = _duration_ratio(horizon.value, horizon.measure, horizon.container, ctx.reg, ctx.log, source="gift-horizon-periods")
    bonus_years = _duration_ratio(bonus.value, bonus.container, horizon.container, ctx.reg, ctx.log, source="gift-bonus-period-check")
    if span_years is None or bonus_years is None or abs(span_years - bonus_years) > 1e-6:
        return decline("bonus gift timing disagrees with annual gift horizon")

    per_year = evaluate(f"{sched.value} + {sched.per_member}", {}, ctx.log, source="gift-per-year")
    accumulated = evaluate(f"{per_year} * {span_years}", {}, ctx.log, source="gift-accumulated")
    bonus_amt = evaluate(f"{accumulated} * {bonus.per_member}", {}, ctx.log, source="gift-bonus-amount")
    total = evaluate(f"{accumulated} + {bonus_amt}", {}, ctx.log, source="gift-final-total")

    ctx.log.consumed_batch_keys.update(b.key() for b in (sched, horizon, bonus))
    sentences = tuple(sorted({b.provenance.sentence for b in (sched, horizon, bonus)}))
    return Answer(
        "number",
        total,
        f"total {asked_item}s for {entity} after {span_years:g} {horizon.container}s and bonus gift",
        assumptions=(
            AnswerAssumption(
                "zero-opening-balance",
                f"The starting balance for {entity} ({asked_item}) was zero before the stated gifts.",
                sentences,
            ),
        ),
    )


def resolve_capacity_fit_multiple(ctx) -> Answer:
    """How many times current contents of container B fit into full container A (r0=262)."""
    src_owner = ctx.query["source_owner"]
    dst_owner = ctx.query["dest_owner"]
    item = _norm(ctx.reg, ctx.query["item"])
    cont = _norm(ctx.reg, ctx.query["container"])

    batches = list(ctx.store.by_kind(BatchEvidence))
    rels = [
        b for b in batches
        if b.kind == "relative-full-capacity"
        and b.container == cont
        and b.entity == dst_owner
        and b.site == src_owner
    ]
    caps = [
        b for b in batches
        if b.kind == "capacity-and-free-space"
        and b.container == cont
        and b.entity == src_owner
        and b.measure == item
    ]
    if len(rels) != 1 or len(caps) != 1:
        return decline("capacity fit ratio requires one relative full-capacity ratio and one full/free-space state")
    rel, cap = rels[0], caps[0]

    current_amt = evaluate(f"{cap.value} - {cap.per_member}", {}, ctx.log, source="capacity-current-amount")
    if current_amt <= 0:
        return decline("current contents must be strictly positive to compute fit multiple")
    dest_full = evaluate(f"{cap.value} * {rel.value}", {}, ctx.log, source="capacity-dest-full")
    ratio = evaluate(f"{dest_full} / {current_amt}", {}, ctx.log, source="capacity-fit-multiple")

    ctx.log.consumed_batch_keys.update((rel.key(), cap.key()))
    return Answer("number", ratio, f"times {src_owner}'s {item}s fit into {dst_owner}'s {cont}")


def resolve_work_duration_after_changes(ctx) -> Answer:
    """Duration of a created work after a percentage shortening or lengthening (r0=273)."""
    work = _norm(ctx.reg, ctx.query["work"])
    batches = list(ctx.store.by_kind(BatchEvidence))
    inits = [b for b in batches if b.kind == "work-initial-duration" and b.container == work]
    chgs = [b for b in batches if b.kind == "work-duration-percent-change" and b.container == work]
    if len(inits) != 1 or len(chgs) != 1:
        return decline(f"work duration adjustment requires one initial duration and one change directive for {work!r}")
    init, chg = inits[0], chgs[0]

    sign = ctx.reg.attrs.get(chg.verb, {}).get("duration_delta_sign")
    if sign is None:
        return decline(f"unsupported duration adjustment verb {chg.verb!r}")
    delta = evaluate(f"{init.value} * {chg.fraction}", {}, ctx.log, source="work-duration-delta")
    expr = f"{init.value} + {delta}" if sign > 0 else f"{init.value} - {delta}"
    final_dur = evaluate(expr, {}, ctx.log, source="work-duration-final")
    if final_dur <= 0:
        return decline("adjusted duration would be non-positive")

    ctx.log.consumed_batch_keys.update((init.key(), chg.key()))
    return Answer("number", final_dur, f"duration of {work} in {init.measure}s after adjustment")


def resolve_three_var_affine_system(ctx) -> Answer:
    """Solve 3-variable affine linear system A = m1*B, B = m2*C + s*off, A+B+C = T (r0=289* clean)."""
    entity = ctx.query["entity"]
    target = ctx.query["target"]

    batches = list(ctx.store.by_kind(BatchEvidence))
    systems = [b for b in batches if b.kind == "three-var-affine-system" and b.entity == entity]
    totals = list(ctx.store.by_kind(GroupTotal))
    if len(systems) != 1 or len(totals) != 1:
        return decline("3-variable affine system requires one comparative system and one group total")
    sys_b, total = systems[0], totals[0]

    a_name, b_name, c_name = sys_b.measure, sys_b.container, sys_b.site
    if target not in (a_name, b_name, c_name):
        return decline(f"asked class {target!r} is not in stated system {(a_name, b_name, c_name)}")

    m1, m2, off = sys_b.value, sys_b.per_member, sys_b.subtotal
    sign = ctx.reg.attrs.get(sys_b.marker, {}).get("count_dir_sign")
    if sign is None or m1 <= 0 or m2 <= 0 or off < 0:
        return decline("invalid coefficients in 3-variable affine system")

    # A = m1 * B, B = m2 * C + sign * off
    # A + B + C = (m1 * m2 + m2 + 1) * C + (m1 + 1) * sign * off = T
    coeff_c = evaluate(f"{m1} * {m2} + {m2} + 1", {}, ctx.log, source="three-var-coeff-c")
    const_shift = evaluate(f"({m1} + 1) * {off}", {}, ctx.log, source="three-var-const-shift")
    rhs = (
        evaluate(f"{total.value} - {const_shift}", {}, ctx.log, source="three-var-rhs")
        if sign > 0
        else evaluate(f"{total.value} + {const_shift}", {}, ctx.log, source="three-var-rhs")
    )
    if rhs < 0 or coeff_c <= 0:
        return decline("3-variable affine system has no non-negative solution")
    c_val = evaluate(f"{rhs} / {coeff_c}", {}, ctx.log, source="three-var-c")
    if not math.isclose(c_val, round(c_val), abs_tol=1e-6) or c_val < 0:
        return decline("3-variable affine system yields non-integer or negative count")
    c_val = float(round(c_val))

    b_expr = f"{m2} * {c_val} + {off}" if sign > 0 else f"{m2} * {c_val} - {off}"
    b_val = evaluate(b_expr, {}, ctx.log, source="three-var-b")
    if b_val < 0 or not math.isclose(b_val, round(b_val), abs_tol=1e-6):
        return decline("3-variable affine system yields invalid intermediate count")
    b_val = float(round(b_val))

    a_val = evaluate(f"{m1} * {b_val}", {}, ctx.log, source="three-var-a")
    vals = {a_name: a_val, b_name: b_val, c_name: c_val}

    ctx.log.consumed_batch_keys.add(sys_b.key())
    return Answer("number", vals[target], f"solved {target} count from 3-variable affine system")
