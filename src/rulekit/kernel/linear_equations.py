"""Phase 5 resolvers: ratio+combined linear systems, reversible partition
pipelines, and forward/inverse percentage dimension comparisons on labeled cohorts.
"""

from __future__ import annotations

import math

from .answer import Answer, AnswerAssumption
from .consumers.stated import decline
from .evaluate import evaluate
from .model import BatchEvidence, Quantity


def resolve_ratio_combined_item_count(
    ctx, entity: str, measure: str, ask_verb: str
) -> Answer | None:
    """Solve `A = k * B, A + B = T` for a two-item ratio + combined total system."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    ratios = [b for b in batches if b.kind == "item-count-ratio" and b.entity == entity]
    totals = [b for b in batches if b.kind == "combined-item-pair-total" and b.entity == entity]
    if not ratios and not totals:
        return None
    if len(ratios) != 1 or len(totals) != 1:
        return decline(f"ratio-and-combined linear system for {entity!r} needs one ratio and one combined total")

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

    singular = ctx.reg.plural_to_singular.get(measure, measure)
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


def resolve_reverse_partition_removal(ctx) -> Answer:
    """Invert: pool T -> k equal parts -> remove x per part -> scale by m -> final R per part."""
    item = ctx.reg.plural_to_singular.get(ctx.query["item"], ctx.query["item"])
    asked_part = ctx.query["part"]
    batches = list(ctx.store.by_kind(BatchEvidence))

    pools = [b for b in batches if b.kind == "partition-combined-pool"]
    divs = [b for b in batches if b.kind == "partition-division"]
    rems = [b for b in batches if b.kind == "partition-unknown-removal"]
    scales = [b for b in batches if b.kind == "partition-scale-target"]

    if len(divs) != 1 or len(rems) != 1 or len(scales) != 1:
        return decline("reverse partition pipeline needs one division, one per-part removal, and one scaled target")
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
            q for q in ctx.store.by_kind(Quantity)
            if q.measure == item and q.value > 0 and not q.provenance.modal
        ]
        if not qs:
            return decline(f"no opening pool of {item!r} found for partition pipeline")
        if len(qs) == 1:
            total = evaluate(str(qs[0].value), {}, ctx.log, source="partition-single-pool")
        else:
            total = evaluate(
                " + ".join(str(q.value) for q in qs), {}, ctx.log, source="partition-sum-pool"
            )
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


def resolve_cohort_dimension(ctx) -> Answer:
    """Resolve forward or inverse percentage dimension comparisons between labeled cohorts."""
    src_clause = ctx.local("cohort-source", "input")
    if src_clause is None:
        return decline("cohort dimension ask requires an explicit labeled source")
    asked_item = ctx.reg.plural_to_singular.get(ctx.query["item"], ctx.query["item"])
    asked_adj = ctx.query["adjective"]
    asked_src = (str(src_clause["source_noun"]).casefold(), str(src_clause["source_label"]).casefold())
    if not asked_src[0] or not asked_src[1]:
        return decline("cohort source must name both container and label")

    batches = list(ctx.store.by_kind(BatchEvidence))
    comps = [b for b in batches if b.kind == "cohort-dimension-percent-comp"]
    vals = [b for b in batches if b.kind == "cohort-dimension-value"]
    intros = [b for b in batches if b.kind == "cohort-source-count"]
    if len(comps) != 1 or len(vals) != 1:
        return decline("cohort dimension inference needs one percent comparison and one anchored cohort value")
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
        f"1 + {pct}" if sign == 1 else f"1 - {pct}", {}, ctx.log,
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
