"""Role-bound physical measurements. Constants and tabulated masses live in packs."""

from fractions import Fraction as F
from math import log10
from .results import Computed, conventions as model_conventions
from .values import require
from .states import convert
from ..evaluate import evaluate
from ..consumers.molar_mass import _PART


def mechanical(ctx, d):
    op = d["action"]

    def n(key):
        return F(d[key])

    for key in ("mass", "time", "area", "volume", "grams", "distance", "resistance"):
        if key in d:
            require(n(key) > 0)
    if op == "mass" and "grams" in d:
        return Computed(n("grams"), unit="g")
    if op in ("mass", "volume", "velocity", "energy", "current", "resistance"):
        return n(op)
    steps = []
    conventions = []
    if op == "density":
        volume = convert(ctx.reg, d["volumeUnit"], n("volume"))
        basis = convert(ctx.reg, d["volumeBasis"], volume, inverse=True)
        return Computed(n("grams") / basis, unit="g/cm³")
    if op == "work":
        require(n("force") >= 0)
        if not ctx.premises:
            conventions.append(
                ("parallel-constant", "Assume a constant force along the displacement.")
            )
        return Computed(n("force") * n("distance"), conventions=tuple(conventions), unit="J")
    if op in ("force", "acceleration", "pressure", "mean_force"):
        if "force" in d and op == "force":
            return n("force")
        if "start" in d:
            require("acceleration" not in d)
            acceleration = (n("velocity") - n("start")) / n("time")
            if op == "force":
                conventions.append(
                    ("mean-net", "Use the mean net force along the stated velocity axis.")
                )
        else:
            acceleration = n("acceleration")
        if op == "acceleration":
            return Computed(acceleration, unit="m/s²")
        steps.append(("acceleration", acceleration))
        value = acceleration * n("mass")
        if op == "pressure":
            require(value >= 0)
            if d.get("application") == "implicit":
                conventions.append(
                    ("uniform-normal", "Apply the full force uniformly, normal to the area.")
                )
            steps.append(("force", value))
            value /= convert(ctx.reg, d["areaUnit"], n("area"))
        return Computed(value, tuple(steps), tuple(conventions), "Pa" if op == "pressure" else "N")
    if op in ("weight", "potential") and d.get("gravity") != "earth":
        require(n("gravity") > 0)
        value = n("mass") * n("gravity")
        return value if op == "weight" else value * n("distance")
    if op == "weight":
        require(d.get("gravity") == "earth")
        conventions.extend(model_conventions(ctx.reg, "surface", d["gravity"]))
    keys = {
        "weight": ["mass"],
        "kinetic_energy": ["mass", "velocity"],
        "momentum": ["mass", "velocity"],
        "power": ["energy", "time"],
        "voltage": ["resistance", "current"],
    }[op]
    quantity = op.replace("_", " ")
    expr = ctx.reg.quantity_formulas[quantity]
    return Computed(
        evaluate(expr, {k: float(n(k)) for k in keys}, ctx.log, source="physical-property"),
        conventions=tuple(conventions),
    )


def chemical(ctx, d):
    op = d["action"]
    for key in ("basis", "grams", "moles", "initial", "final", "concentration"):
        if key in d:
            require(F(d[key]) > 0)
    if op in ("amount", "basis", "elements", "grams"):
        require(not ("formula" in d and "substance" in d), "conflicting sample descriptions")
        if op == "grams":
            return F(d["grams"])
        if "basis" in d and op != "elements":
            basis = F(d["basis"])
        else:
            parts = _PART.findall(d["formula"])
            require(parts and all(int(count or 1) > 0 for _, count in parts))
            basis = sum(
                F(str(ctx.reg.atomic_masses[sym])) * int(count or 1) for sym, count in parts
            )
            if op == "elements":
                return len({sym for sym, _ in parts})
        if op == "basis":
            return Computed(basis, unit="g/mol")
        return Computed(F(d["grams"]) / basis, (("molar-mass", basis),), unit="mol")
    if op == "moles":
        return F(d["moles"])
    if op in ("ph", "ion"):
        require("ion" in d)
        n = F(d["concentration"])
        if op == "ion":
            return n
        return Computed(
            -log10(n),
            conventions=()
            if "ideal" in d
            else (
                ("ideal-solution", "Use the ideal concentration approximation for the solution."),
            ),
        )
    if op == "initial":
        return F(d["concentration"])

    def liters(role):
        return F(d[role]) / (1000 if d[role + "Unit"] == "mL" else 1)

    initial = liters("initial")
    if op == "molarity":
        return Computed(F(d["moles"]) / initial, unit="mol/L")
    final = liters("final")
    require(final >= initial)
    mol = F(d["concentration"]) * initial
    return Computed(
        mol / final,
        (("solute-amount", mol),),
        (("solute-retained", "Dilution retains all of the original solute."),),
        "mol/L",
    )


def profile(ctx, d):
    op = d["action"]
    if op in ("index", "height"):
        h, m = F(d["height"]), F(d["mass"])
        require(h > 0 and m > 0)
        return h if op == "height" else Computed(m / h**2, unit="kg/m²")
    age = F(d["age"])
    require(age > 0)
    if op == "age":
        return age
    require("intercept" in d, "specify the heart-rate estimation formula and intensity basis")
    maximum = F(d["intercept"]) - age
    require(maximum > 0)
    if op == "target":
        pct = F(d["percent"])
        require(0 <= pct <= 100)
        return Computed(
            maximum * pct / 100, (("estimated-maximum", maximum),), unit="bpm (estimate)"
        )
    return Computed(maximum, unit="bpm (estimate)")


def pace(ctx, d):
    t, x = F(d["duration"]), F(d["distance"])
    require(t > 0 and x > 0)
    if d["action"] == "speed":
        return Computed(x * 60 / t, unit="km/h")
    return Computed(t / x, unit="min/km")


OPERATIONS = {"mechanical": mechanical, "chemical": chemical, "profile": profile, "pace": pace}
