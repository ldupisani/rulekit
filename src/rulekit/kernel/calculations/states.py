"""One sample in one state. A relationship is licensed separately from its facts."""

from fractions import Fraction

from .results import Computed
from .values import require


def check_scope(request, inputs):
    samples = [fields for kind, fields in inputs if kind == "gasState"]
    require(len(samples) == 1, "identify exactly one sample and state")
    sample = samples[0]
    for fields in (request, *(fields for _, fields in inputs)):
        require("owner" not in fields or fields["owner"] == sample.get("owner"),
                "different or unidentified sample")
    require("modality" not in sample or len(inputs) == 1,
            "cannot import an independent statement into a hypothetical state")


def convert(reg, name, value, *, inverse=False):
    unit = reg.notation.units[name]
    if unit.affine_to:
        offset, factor = (Fraction(str(n)) for n in reg.affine_scales[name, unit.affine_to])
        return value / factor - offset if inverse else (value + offset) * factor
    scale = Fraction(unit.scale) ** unit.power
    return value / scale if inverse else value * scale


def _derive(model, values, target):
    """Isolate the only missing factor of a verified multiplicative equation."""
    product = Fraction(1)
    unknown = None
    for symbol, power in model.powers.items():
        if symbol in model.definition.constants:
            product *= Fraction(model.definition.constants[symbol]) ** power
        else:
            dim = model.definition.variables[symbol]
            if dim == target:
                unknown = power
            else:
                require(dim in values, f"missing {dim}")
                product *= values[dim] ** power
    require(unknown in (-1, 1), "no unique model variable")
    return product ** -unknown


def physical_state(ctx, data):
    target = data["action"]
    require("target" not in data or data["target"] == data.get("species"),
            "the requested material does not identify this sample")
    require(data.get("phase") == "gas", "a gas state is required")
    grammar = ctx.reg.notation
    values = {}
    for key, unit in data.items():
        if key.endswith("Unit"):
            dim = key[:-4]
            require(grammar.units[unit].dimension == dim, "incompatible state measurement")
            values[dim] = convert(ctx.reg, unit, Fraction(data[dim]))
            require(values[dim] > 0, f"nonpositive absolute {dim}")
    if target in ("species", "phase"):
        return Computed(data[target])
    steps = list(values.items())
    if target in values:
        result = values[target]
        output = data[target + "Unit"]
    else:
        require("model" in data, "no physical relationship in scope")
        model = grammar.models[data["model"]]
        require(data["phase"] == model.definition.phase, "incompatible phase")
        result = _derive(model, values, target)
        output = model.definition.units[target]
        steps.append((data["model"], result))
    output = data.get("output", output)
    unit = grammar.units[output]
    require(unit.dimension == target, "requested unit has the wrong dimension")
    symbol = unit.symbols[0] + (f"^{unit.power}" if unit.power != 1 else "")
    displayed = convert(ctx.reg, output, result, inverse=True)
    return Computed(displayed, tuple(steps), unit=symbol, structured={
        "kind": "physical-quantity", "quantity": target, "unit": symbol,
        "canonical_value": str(result), "model": data.get("model"),
        "method": "measurement" if target in values else "projection",
    })
