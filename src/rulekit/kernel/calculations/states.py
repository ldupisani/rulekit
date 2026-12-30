"""One sample in one state. A relationship is licensed separately from its facts."""

from fractions import Fraction

from .adapter import compute
from .results import Computed, Derivation, Scalar
from .values import require


def check_scope(request, inputs):
    samples = [fields for kind, fields in inputs if kind == "gasState"]
    require(len(samples) == 1, "identify exactly one sample and state")
    sample = samples[0]
    for fields in (request, *(fields for _, fields in inputs)):
        require(
            "owner" not in fields or fields["owner"] == sample.get("owner"),
            "different or unidentified sample",
        )
    require(
        "modality" not in sample or len(inputs) == 1,
        "cannot import an independent statement into a hypothetical state",
    )


def convert(reg, name, value, *, inverse=False):
    unit = reg.notation.units[name]
    if unit.affine_to:
        offset, factor = (Fraction(str(n)) for n in reg.affine_scales[name, unit.affine_to])
        return value / factor - offset if inverse else (value + offset) * factor
    scale = Fraction(unit.scale) ** unit.power
    return value / scale if inverse else value * scale


def project(model, values, target):
    """Bind a declared model in canonical units and require a unique physical root."""
    definition = model.definition
    roles = {role: symbol for symbol, role in definition.variables.items()}
    require(
        target in roles and values.keys() == roles.keys() - {target},
        "missing or extraneous model operands",
    )
    bindings = {symbol: Fraction(value) for symbol, value in definition.constants.items()}
    for role, value in values.items():
        domain = definition.domains.get(role, "positive")
        require(
            domain == "real" or value > 0 or domain == "nonnegative" and value == 0,
            "measurement outside the model domain",
        )
        bindings[roles[role]] = value
    domain = definition.domains.get(target, "positive")
    domains = {
        k: definition.domains.get(role, "positive") for k, role in definition.variables.items()
    }
    result = compute(
        "solve",
        [model.tree],
        model.powers,
        target=roles[target],
        bindings=bindings,
        domain=domain,
        isolate=domains,
    )
    require(len(result["roots"]) == 1, "no unique physical solution")
    restrictions = (f"{target} {domain} in canonical units", *result["rejected"])
    return Scalar(**result["roots"][0]), result["equation"], restrictions, result["isolated"]


def physical_state(ctx, data):
    target = data["action"]
    require(
        "target" not in data or data["target"] == data.get("species"),
        "the requested material does not identify this sample",
    )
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
    projection = None
    if target in values:
        result = values[target]
        output = data[target + "Unit"]
    else:
        require("model" in data, "no physical relationship in scope")
        model = grammar.models[data["model"]]
        require(data["phase"] == model.definition.phase, "incompatible phase")
        solution, bound, restrictions, isolated = project(model, values, target)
        require(solution.rational, "unsupported gas-state scale")
        result = solution.number()
        projection = (model.definition.equation, restrictions, isolated)
        output = model.definition.units[target]
        steps.append((data["model"], result))
    output = data.get("output", output)
    unit = grammar.units[output]
    require(unit.dimension == target, "requested unit has the wrong dimension")
    symbol = unit.symbols[0] + (f"^{unit.power}" if unit.power != 1 else "")
    displayed = convert(ctx.reg, output, result, inverse=True)
    derivation = None
    if projection:
        equation, restrictions, isolated = projection
        derivation = Derivation(
            equation,
            target,
            (Scalar.fraction(displayed),),
            symbol,
            restrictions,
            data["model"],
            expression=isolated,
            substitution=bound,
        )
    return Computed(
        displayed,
        tuple(steps),
        unit=symbol,
        symbolic=derivation,
        structured={
            "kind": "physical-quantity",
            "quantity": target,
            "unit": symbol,
            "canonical_value": str(result),
            "model": data.get("model"),
            "method": "measurement" if target in values else "projection",
        },
    )
