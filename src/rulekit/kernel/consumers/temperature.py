"""`temperature-convert` — Premise-based affine temperature scale conversion.

Reads a unique stated-temperature BatchEvidence fact emitted by a premise rule
and converts its value into the requested target scale using the pack-declared
`rulekit/affine-conversions@1` table (`ctx.reg.affine_scales`) and any
pack-declared `min_physical_value` bounds. No English scale names appear in
Python.
"""

from __future__ import annotations

from . import ConsumerContext, consumer


@consumer("temperature-convert",
    batch_kinds=("stated-temperature",),
    fact_kinds=(),
)
def temperature_convert(ctx: ConsumerContext):
    from ..answer import Answer
    from ..evaluate import evaluate
    from .stated import scoped_measurements, stated

    rows = scoped_measurements(ctx, "stated-temperature")
    if not rows:
        return Answer("decline", None, "no stated temperature available")
    if len(rows) > 1:
        return Answer("decline", None, "multiple stated temperatures compete")

    row = rows[0]
    src = (row.measure or "").lower()
    dst = (ctx.query.get("to") or "").lower()
    value = float(row.value)

    src_min = ctx.reg.attribute_value(src, "min_physical_value")
    if src_min is not None and value < float(src_min):
        return Answer(
            "decline", None,
            f"temperature {value} is below the physical minimum for {src!r}",
        )
    if not dst or not ctx.reg.word_in_category(src, "temperature_scale_unit"):
        return Answer("decline", None, "a licensed temperature scale is required")
    if src == dst:
        ctx.log.consumed_batch_keys.add(row.key())
        return stated(ctx, row, row.value, "temperature", unit=src)

    pair = ctx.reg.affine_scales.get((src, dst))
    if pair is None:
        return Answer(
            "decline", None,
            f"no known temperature conversion from {src!r} to {dst!r}",
        )
    offset, factor = pair
    result = evaluate(
        f"({value} + {offset}) * {factor}",
        {},
        ctx.log,
        source="temperature-convert",
    )

    dst_min = ctx.reg.attribute_value(dst, "min_physical_value")
    if dst_min is not None and result < float(dst_min):
        return Answer(
            "decline", None,
            f"converted temperature {result} is below the physical minimum for {dst!r}",
        )

    ctx.log.consumed_batch_keys.add(row.key())
    rounded = round(float(result), 6)
    return Answer(
        "number",
        rounded,
        f"temperature-convert: {value} {src} -> {dst} = {rounded}",
    )
