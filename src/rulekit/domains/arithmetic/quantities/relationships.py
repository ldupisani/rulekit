"""Solve linked counts, reversible partitions and comparisons between labeled cohorts."""

from __future__ import annotations

import math

from ....kernel.answer import Answer, AnswerAssumption
from ....kernel.consumers import consumer, when_any_batch
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import decline, singular_form
from ....kernel.model import BatchEvidence, GroupTotal, Quantity


@consumer(
    "paired-period-combined-total",
    applicable=when_any_batch("period-paired-multiple", "period-paired-offset"),
    batch_kinds=("period-paired-multiple", "period-paired-offset"),
    fact_kinds=(),
    applicable_kinds=("period-paired-multiple", "period-paired-offset"),
)
def resolve_paired_period_combined_total(ctx) -> Answer:
    """Sum paired actor amounts across distinct time-of-day periods."""
    asked_item = singular_form(ctx.reg, ctx.query["measure"])
    asked_qual = ctx.query.get("qualifier", "") or ""
    asked_verb = ctx.query["verb"]

    rows = [
        b
        for b in ctx.store.by_kind(BatchEvidence)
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
            a2_val = evaluate(
                f"{a1_val} * {row.per_member}", {}, ctx.log, source=f"paired-{row.container}-mult"
            )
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


@consumer(
    "three-var-affine-system",
    applicable=when_any_batch("three-var-affine-system"),
    batch_kinds=("three-var-affine-system",),
    fact_kinds=("GroupTotal",),
    applicable_kinds=("three-var-affine-system",),
)
def resolve_three_var_affine_system(ctx) -> Answer:
    """Solve 3-variable affine linear system A = m1*B, B = m2*C + s*off, A+B+C = T."""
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


def resolve_ratio_combined_item_count(ctx, entity: str, measure: str, ask_verb: str) -> Answer | None:
    """Solve `A = k * B, A + B = T` for a two-item ratio + combined total system."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    ratios = [b for b in batches if b.kind == "item-count-ratio" and b.entity == entity]
    totals = [b for b in batches if b.kind == "combined-item-pair-total" and b.entity == entity]
    if not ratios and not totals:
        return None
    if len(ratios) != 1 or len(totals) != 1:
        return decline(
            f"ratio-and-combined linear system for {entity!r} needs one ratio and one combined total"
        )

    ratio = ratios[0]
    total = totals[0]
    if ratio.verb != total.verb:
        return decline(f"ratio verb {ratio.verb!r} differs from combined total verb {total.verb!r}")
    if ask_verb and ask_verb != ratio.verb:
        return decline(f"asked verb {ask_verb!r} differs from ratio/total verb {ratio.verb!r}")
    if ratio.marker != total.marker:
        return decline("ratio and combined total carry inconsistent modality")

    pair_ratio = {ratio.measure, ratio.container}
    pair_total = {total.measure, total.container}
    if pair_ratio != pair_total or len(pair_ratio) != 2:
        return decline("ratio items do not match combined total items")

    singular = singular_form(ctx.reg, measure)
    if singular not in pair_ratio:
        return decline(f"asked item {singular!r} is not part of the stated ratio pair")

    k = ratio.value
    t = total.value
    if k <= 0 or t <= 0:
        return decline("ratio multiplier and combined total must both be positive")

    denom = evaluate(f"{k} + 1", {}, ctx.log, source="ratio-pair-denominator")
    smaller = evaluate(f"{t} / {denom}", {}, ctx.log, source="ratio-pair-base-item")
    if not math.isclose(smaller, round(smaller), abs_tol=1e-6):
        return decline("combined total does not divide evenly into whole items for the stated ratio")
    smaller = float(round(smaller))
    larger = evaluate(f"{smaller} * {k}", {}, ctx.log, source="ratio-pair-scaled-item")
    if not math.isclose(larger, round(larger), abs_tol=1e-6):
        return decline("scaled item count is not a whole number")
    larger = float(round(larger))

    result = larger if singular == ratio.measure else smaller

    assumptions: list[AnswerAssumption] = []
    ask_modality = ctx.query.get("modality", "actual")
    if ratio.marker == "need" and ask_modality != "need":
        assumptions.append(
            AnswerAssumption(
                "stated-need-fulfilled",
                "Treats the stated requirement ('needs to') as actually fulfilled.",
                (ratio.provenance.sentence, total.provenance.sentence),
            )
        )
    elif ratio.marker != "need" and ask_modality == "need":
        return decline("actual activity statements do not establish a stated requirement")

    ctx.log.consumed_batch_keys.update((ratio.key(), total.key()))
    return Answer(
        "number",
        result,
        f"solved {singular} count from {k:g}x ratio and combined total {t:g} for {entity!r}",
        assumptions=tuple(assumptions),
    )


@consumer(
    "reverse-partition-removal",
    time_scoped=False,
    batch_kinds=(
        "partition-combined-pool",
        "partition-division",
        "partition-unknown-removal",
        "partition-scale-target",
    ),
    fact_kinds=("Quantity",),
)
def resolve_reverse_partition_removal(ctx) -> Answer:
    """Invert: pool T -> k equal parts -> remove x per part -> scale by m -> final R per part."""
    item = singular_form(ctx.reg, ctx.query["item"])
    asked_part = ctx.query["part"]
    batches = list(ctx.store.by_kind(BatchEvidence))

    pools = [b for b in batches if b.kind == "partition-combined-pool"]
    divs = [b for b in batches if b.kind == "partition-division"]
    rems = [b for b in batches if b.kind == "partition-unknown-removal"]
    scales = [b for b in batches if b.kind == "partition-scale-target"]

    if len(divs) != 1 or len(rems) != 1 or len(scales) != 1:
        return decline(
            "reverse partition pipeline needs one division, one per-part removal, and one scaled target"
        )
    div, rem, scale = divs[0], rems[0], scales[0]

    # Verify equal-partition descriptor using pack category (no hardcoded words).
    if not div.attribute or not ctx.reg.word_in_category(div.attribute, "equal_partition_descriptor"):
        return decline("partition sizes are not stated to be equal")
    if div.measure != asked_part or rem.container != asked_part or scale.container != asked_part:
        return decline("partition unit noun does not match across pipeline steps")
    if rem.measure != item or scale.measure != item:
        return decline("item noun does not match across removal, target, and question")

    # Determine opening pool T from either a two-color combined pour or a single opening Quantity.
    consumed = [div, rem, scale]
    if len(pools) == 1:
        pool = pools[0]
        if pool.measure != item or (pool.attribute and pool.attribute != item):
            return decline("opening poured pool item differs from asked item")
        if pool.value <= 0 or pool.per_member <= 0:
            return decline("poured pool quantities must be positive")
        total = evaluate(f"{pool.value} + {pool.per_member}", {}, ctx.log, source="partition-combined-pool")
        consumed.append(pool)
    elif not pools:
        qs = [
            q
            for q in ctx.store.by_kind(Quantity)
            if q.measure == item and q.value > 0 and not q.provenance.modal
        ]
        if not qs:
            return decline(f"no opening pool of {item!r} found for partition pipeline")
        if len(qs) == 1:
            total = evaluate(str(qs[0].value), {}, ctx.log, source="partition-single-pool")
        else:
            total = evaluate(" + ".join(str(q.value) for q in qs), {}, ctx.log, source="partition-sum-pool")
    else:
        return decline("ambiguous multiple opening pools in partition pipeline")

    # Check step ordering: division before removal before scale.
    div_pos = (div.provenance.sentence, div.position)
    rem_pos = (rem.provenance.sentence, rem.position)
    scale_pos = (scale.provenance.sentence, scale.position)
    if not (div_pos < rem_pos < scale_pos):
        return decline("partition pipeline steps are not in division -> removal -> scale order")

    k = div.value
    if k < 2 or not float(k).is_integer():
        return decline("number of equal parts must be an integer >= 2")

    per_part = evaluate(f"{total} / {k}", {}, ctx.log, source="partition-initial-per-part")
    if not math.isclose(per_part, round(per_part), abs_tol=1e-6):
        return decline("opening total does not divide evenly into equal whole-item parts")
    per_part = float(round(per_part))

    factor = ctx.reg.attribute_value(scale.verb, "scale_factor")
    if factor is None or factor <= 0:
        return decline(f"scale verb {scale.verb!r} carries no positive scale_factor")

    before_scale = evaluate(f"{scale.value} / {factor}", {}, ctx.log, source="partition-before-scale")
    if not math.isclose(before_scale, round(before_scale), abs_tol=1e-6):
        return decline("final per-part count does not invert cleanly under the stated scaling")
    before_scale = float(round(before_scale))

    removed = evaluate(f"{per_part} - {before_scale}", {}, ctx.log, source="partition-removed-per-part")
    if removed < 0:
        return decline("inverted pre-scale remainder exceeds initial per-part count")

    ctx.log.consumed_batch_keys.update(b.key() for b in consumed)
    return Answer(
        "number",
        removed,
        f"removed {removed:g} {item}s from each of {k:g} equal {asked_part}s",
    )


def _dimension_axis(term: str, reg) -> str | None:
    if reg.word_in_category(term, "linear_dimension_comparative") or reg.word_in_category(
        term, "linear_unit_dimension_adjective"
    ):
        return "linear"
    if reg.word_in_category(term, "mass_dimension_comparative") or reg.word_in_category(
        term, "mass_unit_dimension_adjective"
    ):
        return "mass"
    return None


@consumer(
    "cohort-dimension",
    time_scoped=False,
    batch_kinds=(
        "cohort-source-count",
        "cohort-dimension-percent-comp",
        "cohort-dimension-value",
    ),
    fact_kinds=(),
)
def resolve_cohort_dimension(ctx) -> Answer:
    """Resolve forward or inverse percentage dimension comparisons between labeled cohorts."""
    src_clause = ctx.local("cohort-source", "input")
    if src_clause is None:
        return decline("cohort dimension ask requires an explicit labeled source")
    asked_item = singular_form(ctx.reg, ctx.query["item"])
    asked_adj = ctx.query["adjective"]
    asked_src = (str(src_clause["source_noun"]).casefold(), str(src_clause["source_label"]).casefold())
    if not asked_src[0] or not asked_src[1]:
        return decline("cohort source must name both container and label")

    batches = list(ctx.store.by_kind(BatchEvidence))
    comps = [b for b in batches if b.kind == "cohort-dimension-percent-comp"]
    vals = [b for b in batches if b.kind == "cohort-dimension-value"]
    intros = [b for b in batches if b.kind == "cohort-source-count"]
    if len(comps) != 1 or len(vals) != 1:
        return decline(
            "cohort dimension inference needs one percent comparison and one anchored cohort value"
        )
    comp, val = comps[0], vals[0]

    for intro in intros:
        if intro.entity == asked_item and intro.measure.casefold() in (
            comp.container.casefold(),
            comp.marker.casefold(),
        ):
            if intro.value < 2:
                return decline("introduced source count cannot support two distinct cohorts")
        else:
            return decline("introduced cohort source count disagrees with compared cohorts")

    if comp.entity != asked_item or val.entity != asked_item:
        return decline("labeled cohort items do not match the asked item")

    comp_axis = _dimension_axis(comp.measure, ctx.reg)
    val_axis = _dimension_axis(val.marker, ctx.reg)
    ask_axis = _dimension_axis(asked_adj, ctx.reg)
    if comp_axis is None or comp_axis != val_axis or comp_axis != ask_axis:
        return decline("dimension axes disagree across comparison, given measurement, and question")
    if not ctx.reg.attribute_applies_to(comp.measure, val.measure):
        return decline(f"comparative {comp.measure!r} is incompatible with unit {val.measure!r}")

    if ctx.reg.word_in_category(comp.measure, "dimension_more"):
        sign = 1
    elif ctx.reg.word_in_category(comp.measure, "dimension_less"):
        sign = -1
    else:
        return decline(f"comparative {comp.measure!r} has unknown direction polarity")

    pct = comp.value
    if pct <= 0:
        return decline("percentage difference must be positive")
    factor = evaluate(
        f"1 + {pct}" if sign == 1 else f"1 - {pct}",
        {},
        ctx.log,
        source="cohort-dimension-factor",
    )
    if factor <= 0:
        return decline("percentage decrease of 100% or more is non-invertible")

    subj_key = (comp.container.casefold(), comp.attribute.casefold())
    std_key = (comp.marker.casefold(), comp.site.casefold())
    val_key = (val.container.casefold(), val.attribute.casefold())
    if subj_key == std_key:
        return decline("cohort comparison compares a labeled cohort to itself")

    if val_key == subj_key and asked_src == std_key:
        # Inverse: subj = factor * std  =>  std = subj / factor
        result = evaluate(f"{val.value} / {factor}", {}, ctx.log, source="cohort-dimension-inverse")
    elif val_key == std_key and asked_src == subj_key:
        # Forward: subj = factor * std
        result = evaluate(f"{val.value} * {factor}", {}, ctx.log, source="cohort-dimension-forward")
    elif val_key == asked_src:
        result = evaluate(str(val.value), {}, ctx.log, source="cohort-dimension-direct")
    else:
        return decline("asked cohort is not connected to the measured cohort")

    ctx.log.consumed_batch_keys.update(b.key() for b in (comp, val, *intros))
    return Answer(
        "number",
        result,
        f"{asked_adj} measurement of {asked_item}s from {src_clause['source_noun']} {src_clause['source_label']}",
    )
