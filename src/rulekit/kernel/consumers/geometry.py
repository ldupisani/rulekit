"""Shape properties use the shared typed-property resolver and arithmetic log."""
from __future__ import annotations

from math import isclose, isfinite

from . import ConsumerContext, consumer
from ..answer import Answer, AnswerProof, ProofStep, SemanticNode
from ..properties import Measurement, evaluate_property
from ..evaluate import EvaluationError
from ...data.properties import PropertyError


def _rectangle_sides(ctx: ConsumerContext, row) -> tuple[float, float] | None:
    if row.per_member > 0 and row.content_count > 0:
        return float(row.per_member), float(row.content_count)
    if 0 <= row.provenance.sentence < len(ctx.premises):
        sent = ctx.premises[row.provenance.sentence]
        counted = [
            u for u in sent.units
            if u.features.get("value_kind") == "count"
            and u.features.get("lemma") == row.measure
            and isinstance(u.features.get("value"), (int, float))
        ]
        if len(counted) == 2 and counted[0].span[0] == row.position:
            a = float(counted[0].features["value"])
            b = float(counted[1].features["value"])
            if a > 0 and b > 0 and isclose(a * b, row.value):
                return a, b
    return None


@consumer("geometry")
def geometry(ctx: ConsumerContext):
    shape, quantity = ctx.query.get("shape"), ctx.query.get("quantity")
    if ctx.query.get("from_premises") == "true":
        from ..model import BatchEvidence
        from ..evaluate import evaluate
        from .stated import scoped_measurements

        if quantity == "hypotenuse":
            rows = scoped_measurements(ctx, "right-triangle-legs")
            if len(rows) == 1:
                row = rows[0]
                if row.per_member <= 0 or row.content_count <= 0:
                    return Answer("decline", None, "right triangle legs must be positive")
                ctx.log.consumed_batch_keys.add(row.key())
                val = evaluate(
                    f"({row.per_member}**2 + {row.content_count}**2) ** 0.5",
                    {},
                    ctx.log,
                    source="geometry-right-triangle-hypotenuse",
                )
                rounded = round(val, 2)
                relation = "=" if rounded == val else "≈"
                return Answer("number", rounded, f"geometry: hypotenuse {relation} {rounded:g} {row.measure}")
            return Answer("decline", None, "no unique stated right triangle legs")
        if quantity == "perimeter" and ctx.query.get("anaphoric") == "true":
            rows = scoped_measurements(ctx, "regular-polygon-side")
            if len(rows) == 1 and rows[0].value > 0:
                row = rows[0]
                side_count = ctx.reg.attribute_value(row.entity, "side_count")
                if side_count is not None:
                    ctx.log.consumed_batch_keys.add(row.key())
                    val = evaluate(
                        f"{row.value} * {side_count}",
                        {},
                        ctx.log,
                        source="geometry-regular-polygon-perimeter",
                    )
                    return Answer("number", val, f"geometry: perimeter of {row.entity} = {val:g} {row.measure}")
            return Answer("decline", None, "no unique stated side length for anaphoric polygon")
        if quantity == "perimeter" and shape and (
            ctx.reg.word_in_category(shape, "regular_polygon_noun")
            or ctx.reg.word_in_category(shape, "triangle_shape_noun")
            or ctx.reg.word_in_category(shape, "equilateral_quadrilateral_noun")
        ):
            rows = scoped_measurements(ctx, "regular-polygon-side", entity=shape)
            side_count = ctx.reg.attribute_value(shape, "side_count")
            if len(rows) == 1 and side_count is not None and rows[0].value > 0:
                row = rows[0]
                ctx.log.consumed_batch_keys.add(row.key())
                val = evaluate(
                    f"{row.value} * {side_count}",
                    {},
                    ctx.log,
                    source="geometry-regular-polygon-perimeter",
                )
                return Answer("number", val, f"geometry: perimeter of {shape} = {val:g} {row.measure}")
            return Answer("decline", None, f"no unique stated side length for {shape!r}")
        if quantity in ("area", "perimeter"):
            rows = [
                r for r in ctx.store.by_kind(BatchEvidence)
                if r.kind == "rectangle-area" and r.entity == shape
            ]
            if len(rows) == 1:
                row = rows[0]
                if quantity == "area":
                    ctx.log.consumed_batch_keys.add(row.key())
                    val = evaluate(f"{row.value}", {}, ctx.log, source="geometry-rectangle-area")
                else:
                    sides = _rectangle_sides(ctx, row)
                    if sides is None:
                        return Answer("decline", None, f"no unique stated dimensions for {shape!r}")
                    ctx.log.consumed_batch_keys.add(row.key())
                    val = evaluate(
                        f"2 * ({sides[0]} + {sides[1]})",
                        {},
                        ctx.log,
                        source="geometry-rectangle-perimeter",
                    )
                return Answer("number", round(val, 2), f"geometry: {quantity} of {shape} = {val:g}")
            return Answer("decline", None, f"no unique stated dimensions for {shape!r}")
        if quantity and ctx.reg.word_in_category(quantity, "circle_radial_measure"):
            rows = [
                r for r in ctx.store.by_kind(BatchEvidence)
                if r.kind == "circle-measure" and r.entity == shape
            ]
            if len(rows) == 1:
                row = rows[0]
                if row.marker == quantity:
                    expr = f"{row.value}"
                elif (
                    ctx.reg.word_in_category(row.marker, "circle_diameter_noun")
                    and ctx.reg.word_in_category(quantity, "circle_radius_noun")
                ):
                    expr = f"{row.value} / 2"
                elif (
                    ctx.reg.word_in_category(row.marker, "circle_radius_noun")
                    and ctx.reg.word_in_category(quantity, "circle_diameter_noun")
                ):
                    expr = f"{row.value} * 2"
                else:
                    return Answer("decline", None, f"no unique stated dimensions for {shape!r}")
                ctx.log.consumed_batch_keys.add(row.key())
                val = evaluate(expr, {}, ctx.log, source="geometry-circle-measure")
                return Answer("number", round(val, 2), f"geometry: {quantity} of {shape} = {val:g}")
            return Answer("decline", None, f"no unique stated dimensions for {shape!r}")
    definition = ctx.reg.derived_attribute(shape or "", quantity or "")
    legacy = ctx.reg.geometry_formulas.get((shape, quantity))
    if definition is None and legacy is None:
        return Answer("decline", None, f"no geometry formula for {quantity!r} of a {shape!r}")
    values = {}
    units_present = []
    for index in range(1, 4):
        role, raw = ctx.query.get(f'dim{index}'), ctx.query.get(f'val{index}')
        if not role or raw in (None, ""):
            continue
        if role in values:
            return Answer("decline", None, "each geometry parameter must be stated once")
        value = float(raw)
        if not isfinite(value) or value < 0:
            return Answer("decline", None, "geometry measurements must be finite and nonnegative")
        slot = ctx.match.slots.get(f'val{index}') if ctx.match is not None else None
        features = slot.features if slot is not None else {}
        unit = features.get("lemma") if features.get("value_kind") == "count" else None
        if unit == role and ctx.reg.word_in_category(unit, "geometry_dimension"):
            unit = None
        power = ctx.reg.attribute_value(features.get("qualifier", ""), "measurement_power") or 1
        values[role] = Measurement(value, unit, power)
        units_present.append(bool(unit))
    if any(units_present) and not all(units_present):
        return Answer("decline", None, "geometry measurements need an explicit common unit basis")
    output_unit = ctx.query.get("output_unit")
    if output_unit:
        slot = ctx.match.slots.get("output_unit") if ctx.match is not None else None
        qualifier = ctx.query.get("output_power") or (slot.features.get("qualifier", "") if slot is not None else "")
        power = ctx.reg.attribute_value(qualifier, "measurement_power") or 1
        if (not units_present or not all(units_present) or definition is None
                or len(definition.result_dimension) != 1 or definition.result_dimension[0][1] != power):
            return Answer("decline", None, "requested geometry units must match the measured result dimension")
    try:
        if definition is None:
            # Existing external packs retain the legacy geometry table. It is
            # deliberately unitless: typed inheritance is opt-in, never guessed.
            if any(units_present) or output_unit:
                raise PropertyError("a legacy formula has no declared unit contract")
            from ..evaluate import evaluate
            value = evaluate(legacy, {**ctx.reg.formula_constants,
                                     **{key: measurement.value for key, measurement in values.items()}},
                             ctx.log, source="geometry")
            sources = ()
        else:
            result = evaluate_property(ctx.reg, shape, quantity, values, ctx.log, output_unit=output_unit)
            value, sources = result.value, result.sources
    except (PropertyError, ArithmeticError, ValueError, EvaluationError) as exc:
        return Answer("decline", None,
                      f"{quantity!r} of a {shape!r} needs dimensions its given ones do not supply: {exc}")
    node = SemanticNode("derived-property", (("subject", shape), ("property", quantity)))
    description = "; ".join(f'{origin.pack}:{origin.kind}:{origin.owner}' for origin in sources)
    return Answer("number", round(value, 2), f'geometry: {quantity} of {shape} = {value:g}',
                  AnswerProof(node, (ProofStep("derived-property", node, detail=description),)))
