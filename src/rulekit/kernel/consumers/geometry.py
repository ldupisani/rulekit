"""Shape properties use the shared typed-property resolver and arithmetic log."""
from __future__ import annotations

from dataclasses import replace
from math import isclose, isfinite

from . import ConsumerContext, consumer
from .stated import has_uncounted_entity_mutation, owns_measurement, property_result, stated
from ..answer import Answer
from ..properties import Measurement, evaluate_property
from ..evaluate import EvaluationError
from ...data.properties import PropertyError


def displayed_property(value):
    """Round only at the answer boundary and keep the computed magnitude."""
    shown = round(value, 2)
    detail = None if shown == value else {
        "kind": "rounded-property", "unrounded": value, "decimal_places": 2,
    }
    return shown, detail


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


def _polygon(ctx, shape, quantity, side, unit, *, source=None):
    from ..evaluate import evaluate

    count = ctx.reg.attribute_value(shape, "side_count")
    if quantity != "perimeter" or count is None or side <= 0:
        return Answer("decline", None, f"no geometry formula for {quantity!r} of a {shape!r}")
    value = evaluate("side * count", {"side": side, "count": count}, ctx.log,
                     source="geometry-regular-polygon-perimeter")
    reason = f"geometry: perimeter of {shape} = {value:g} {unit}".rstrip()
    return property_result(shape, quantity, value, reason, source=source)


def _from_measurement(ctx, shape, quantity):
    from ..evaluate import evaluate
    from .stated import scoped_measurements

    anaphoric = ctx.query.get("anaphoric") == "true"
    if quantity == "hypotenuse":
        kind = "right-triangle-legs"
    elif anaphoric or ctx.reg.word_in_category(shape, "equal_side_shape"):
        kind = "regular-polygon-side"
    elif ctx.reg.word_in_category(shape, "circle_shape_noun"):
        kind = "circle-measure"
    else:
        kind = "rectangle-area"
    rows = scoped_measurements(ctx, kind, entity=None if anaphoric else shape)
    if len(rows) != 1:
        if kind == "right-triangle-legs":
            return Answer("decline", None, "no unique stated right triangle legs")
        if anaphoric:
            return Answer("decline", None, "no unique stated side length for anaphoric polygon")
        if kind == "regular-polygon-side":
            return Answer("decline", None, f"no unique stated side length for {shape!r}")
        return Answer("decline", None, f"no unique stated dimensions for {shape!r}")
    row, = rows
    if not owns_measurement(ctx, row):
        return Answer("decline", None, "the measurement does not belong to this subject and condition")
    if has_uncounted_entity_mutation(
        ctx,
        row.entity,
        row.entity_ref,
        row.provenance.sentence,
        source_assumption=row.provenance.assumption,
        metric_categories=(
            "geometry_dimension",
            "circle_radial_measure",
            "geometry_quantity",
            "dimension_metric_noun",
        ),
        extra_entities=(shape,) if shape else (),
    ):
        return Answer("decline", None, "measured shape was altered by an uncounted change")
    ctx.log.consumed_batch_keys.add(row.key())
    if kind == "right-triangle-legs":
        if row.per_member <= 0 or row.content_count <= 0:
            return Answer("decline", None, "right triangle legs must be positive")
        val = evaluate("(a**2 + b**2) ** 0.5", {"a": row.per_member, "b": row.content_count},
                       ctx.log, source="geometry-right-triangle-hypotenuse")
        rounded = round(val, 2)
        relation = "=" if rounded == val else "≈"
        reason = f"geometry: hypotenuse {relation} {rounded:g} {row.measure}"
        return property_result(row.entity, quantity, rounded, reason, source=row)
    if kind == "regular-polygon-side":
        if quantity == "side":
            return stated(ctx, row, row.value, "side-length", unit=row.measure)
        if quantity == "perimeter":
            return _polygon(ctx, row.entity, quantity, row.value, row.measure, source=row)
        inputs = {"side": Measurement(row.value, row.measure)}
    elif kind == "circle-measure":
        if ctx.reg.word_in_category(quantity, "circle_radial_measure"):
            expr = "x" if row.marker == quantity else (
                "x / 2" if ctx.reg.word_in_category(row.marker, "circle_diameter_noun") else "x * 2")
            value = evaluate(expr, {"x": row.value}, ctx.log, source="geometry-circle-measure")
            reason = f"geometry: {quantity} of {shape} = {value:g} {row.measure}"
            return property_result(shape, quantity, round(value, 2), reason, source=row)
        radius = row.value
        if ctx.reg.word_in_category(row.marker, "circle_diameter_noun"):
            radius = evaluate("x / 2", {"x": radius}, ctx.log, source="geometry-circle-measure")
        inputs = {"radius": Measurement(radius, row.measure)}
    else:
        sides = _rectangle_sides(ctx, row)
        if not sides:
            return Answer("decline", None, f"no unique stated dimensions for {shape!r}")
        if quantity in ("area", "perimeter"):
            expr = "a * b" if quantity == "area" else "2 * (a + b)"
            value = evaluate(expr, dict(zip(("a", "b"), sides)), ctx.log,
                             source=f"geometry-rectangle-{quantity}")
            reason = f"geometry: {quantity} of {shape} = {value:g}"
            return property_result(shape, quantity, round(value, 2), reason, source=row)
        inputs = {key: Measurement(value, row.measure) for key, value in zip(("length", "width"), sides)}
    # A stated length fixes the display basis too. For example an area
    # derived from sides in inches is expressed in square inches.
    return _property_answer(ctx, shape, quantity, inputs, row.measure, source=row)


@consumer("geometry",
    batch_kinds=("circle-measure", "rectangle-area", "regular-polygon-side", "right-triangle-legs"),
    fact_kinds=("Predication", "Quantity", "VerbalRelation"),
)
def geometry(ctx: ConsumerContext):
    shape, quantity = ctx.query.get("shape"), ctx.query.get("quantity")
    if ctx.query.get("from_premises") == "true":
        return _from_measurement(ctx, shape, quantity)
    definition = ctx.reg.derived_attribute(shape or "", quantity or "")
    values = {}
    units_present = []
    for index in range(1, 4):
        role, raw = ctx.query.get(f'dim{index}'), ctx.query.get(f'val{index}')
        if not role or raw in (None, ""):
            continue
        if definition is not None and role not in definition.inputs:
            alias_role = ctx.reg.property_aliases.get(role)
            if alias_role:
                role = alias_role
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
    if (definition is None and quantity == "perimeter"
            and ctx.reg.word_in_category(shape, "equilateral_quadrilateral_noun")
            and set(values) == {"side"} and not output_unit):
        side = values["side"]
        return _polygon(ctx, shape, quantity, side.value, side.unit or "")
    return _property_answer(ctx, shape, quantity, values, output_unit)


def _property_answer(ctx, shape, quantity, values, output_unit, *, source=None):
    definition = ctx.reg.derived_attribute(shape or "", quantity or "")
    legacy = ctx.reg.geometry_formulas.get((shape, quantity))
    if definition is None and legacy is None:
        return Answer("decline", None, f"no geometry formula for {quantity!r} of a {shape!r}")
    try:
        if definition is None:
            # Existing external packs retain the legacy geometry table. It is
            # deliberately unitless: typed inheritance is opt-in, never guessed.
            if any(m.unit for m in values.values()) or output_unit:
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
    description = "; ".join(f'{origin.pack}:{origin.kind}:{origin.owner}' for origin in sources)
    reason = f"geometry: {quantity} of {shape} = {value:g}"
    shown, detail = displayed_property(value)
    answer = property_result(shape, quantity, shown, reason, source=source, detail=description)
    return replace(answer, structured=detail) if ctx.reg.notation and detail else answer
