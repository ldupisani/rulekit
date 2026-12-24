"""Project a time-scoped age by a whole number of calendar intervals.

The temporal origo restricts which age can serve as the starting value.
Partial intervals require a birthday anchor beyond the stated age.
"""

from __future__ import annotations

from . import ConsumerContext, consumer


@consumer("age-projected", time_scoped=True)
def age_projected(ctx: ConsumerContext):
    from ..answer import Answer
    from ..evaluate import evaluate
    from ..rate_calculation import convert_calendar_duration
    from ..totals import _entity_total

    entity, measure = ctx.query["entity"], ctx.query["measure"]
    offset_raw = ctx.query.get("offset")
    if offset_raw is None:
        return Answer(
            "decline", None, "projected age ask has no stated year offset",
        )

    unit = ctx.query.get("offset_unit")
    if not unit or not all(ctx.reg.attribute_value(u, "calendar_months") for u in (unit, measure)):
        return Answer("decline", None, "the age offset needs a known calendar relationship")
    offset = convert_calendar_duration(
        evaluate(str(offset_raw), {}, ctx.log, source="age-projected-offset"),
        unit, measure, ctx.reg, ctx.log, source="age-projected-calendar",
    )
    if offset is None or offset < 0 or not float(offset).is_integer():
        return Answer("decline", None, "a partial age interval needs a more precise birthday anchor")
    base = _entity_total(ctx.store, ctx.reg, entity, measure, ctx.log)
    if base is None:
        return Answer(
            "decline", None, f"no {measure} quantity known for {entity!r}",
        )
    return Answer(
        "number", base + offset,
        f"{entity!r}'s current {measure} {base} + stated offset {offset}",
    )
