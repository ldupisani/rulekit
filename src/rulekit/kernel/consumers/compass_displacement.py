"""`compass-displacement` — Net signed travel displacement along a compass axis.

Reads `compass_axis` and `compass_sign` attributes from pack data rather than
enumerating direction words in kernel code. Legs on the same axis combine with
their declared signs; orthogonal legs on a perpendicular axis are accounted for
without altering displacement along the queried axis. Declines when no leg lies
on the requested axis, when units cannot be converted, or when net displacement
points opposite to the queried direction.
"""

from __future__ import annotations

from . import ConsumerContext, consumer


@consumer("compass-displacement", time_scoped=True, batch_kinds=("compass-leg",), fact_kinds=())
def compass_displacement(ctx: ConsumerContext):
    from ..answer import Answer
    from ..dimensions import conversion_factor
    from ..evaluate import evaluate
    from ..model import BatchEvidence

    entity = ctx.query["entity"]
    direction = ctx.query["direction"]
    ask_verb = ctx.query.get("verb", "")

    req_axis = ctx.reg.attribute_value(direction, "compass_axis")
    req_sign = ctx.reg.attribute_value(direction, "compass_sign")
    if req_axis is None or req_sign is None or req_sign == 0:
        return Answer("decline", None, f"no compass axis metadata declared for {direction!r}")

    all_batches = list(ctx.store.by_kind(BatchEvidence))
    legs = [b for b in all_batches if b.kind == "compass-leg" and b.entity == entity]
    from ..temporal import finite_source_agrees

    perspective = ctx.query.get("evidence_temporal_perspective")
    if (not legs or len(legs) != len(all_batches)
            or perspective and any(not finite_source_agrees(ctx, leg, perspective) for leg in legs)):
        return Answer("decline", None, f"no unique compass legs known for {entity!r}")

    hypernym = ctx.reg.word_in_category(ask_verb, "motion_hypernym_verb")
    for leg in legs:
        if not hypernym and ask_verb and leg.verb and leg.verb != ask_verb:
            return Answer(
                "decline", None,
                f"compass leg verb {leg.verb!r} does not match asked verb {ask_verb!r}",
            )

    axis_legs = []
    for leg in legs:
        leg_axis = ctx.reg.attribute_value(leg.marker, "compass_axis")
        leg_sign = ctx.reg.attribute_value(leg.marker, "compass_sign")
        if leg_axis is None or leg_sign is None or leg_sign == 0:
            return Answer("decline", None, f"missing compass axis metadata for {leg.marker!r}")
        if leg_axis == req_axis:
            axis_legs.append((leg, 1 if leg_sign == req_sign else -1))

    if not axis_legs:
        return Answer("decline", None, f"no travel legs lie along the {direction!r} axis")

    target_unit = axis_legs[0][0].measure
    terms: list[str] = []
    for leg, rel_sign in axis_legs:
        val = leg.value
        if leg.measure != target_unit:
            factor = conversion_factor(ctx.reg, leg.measure, target_unit, category="length_measure")
            if factor is None:
                return Answer(
                    "decline", None,
                    f"cannot convert {leg.measure!r} to {target_unit!r}",
                )
            val = evaluate(f"{val} * {factor}", {}, ctx.log, source="compass-unit-convert")
        prefix = "" if rel_sign > 0 else "-"
        terms.append(f"{prefix}{val}")

    expr = " + ".join(terms).replace("+ -", "- ")
    net = evaluate(expr, {}, ctx.log, source="compass-displacement")
    if net < 0:
        return Answer(
            "decline", None,
            f"net displacement ({net}) points opposite to {direction!r}",
        )
    ctx.log.consumed_batch_keys.update(leg.key() for leg in legs)
    return Answer("number", net, f"net {direction!r} displacement for {entity!r} in {target_unit!r}")
