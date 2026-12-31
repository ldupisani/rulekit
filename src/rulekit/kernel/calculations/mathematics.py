"""Compile scoped mathematical declarations into bounded symbolic requests."""

from .values import require
from . import objects
from .adapter import evaluate
from .results import Computed, Derivation, Scalar
from .capabilities import CAPABILITIES


def run(action, obj, source, *, unit="", **options):
    result = evaluate(action, obj, **options)
    contract = CAPABILITIES[action]
    scalar = Scalar(**result["scalar"]) if "scalar" in result else None
    value = scalar.number() if scalar else result.get("verdict", result["display"])
    proof = Derivation(
        source,
        action,
        (scalar,) if scalar else (),
        unit,
        tuple(result.get("restrictions", ())),
        model=contract.family,
        expression=result["display"],
    )
    result.update(operation=action, verification=contract.verification, unit=unit)
    return Computed(
        value,
        (("verification", contract.verification),),
        unit=unit,
        symbolic=proof,
        structured=result,
    )


def calculate(ctx, d):
    a = d["action"]
    reg = ctx.reg
    source = CAPABILITIES[a].objects[0]
    fields = d[source]
    text = str(fields)
    if source == "equation":
        x = d.get("variable")
        if not x:
            from ..formal import tokens

            names = {
                t.group()
                for t in tokens(fields["lhs"] + "=" + fields["rhs"])
                if t.group().isalpha()
            }
            require(len(names) == 1)
            x = names.pop()
        obj = objects.relation(fields["lhs"], fields["rhs"], x, reg)
        opts = {"variable": x}
        if "parametersEvidence" in d:
            sub = d["parametersEvidence"]
            require({sub["left"], sub["right"]} == set(obj.names) - {x} and len(obj.names) == 3)
            from dataclasses import replace

            bindings = tuple(
                objects.relation(sub[k], sub[v], sub[k], reg).trees[0]
                for k, v in (("left", "a"), ("right", "b"))
            )
            obj = replace(obj, trees=obj.trees + bindings)
            text += " " + str(sub)
        if a == "satisfies":
            opts["point"] = objects.number(d["point"])
        else:
            opts["domain"] = d["domain"]
            if "sign" in d:
                opts["sign"] = d["sign"]
        return run(a, obj, text, **opts)
    if source == "assumption":
        label = d["label"]
        sign = d.get("signEvidence", {})
        require(sign.get("label", label) == label and d["power"] == "2")
        return run(
            a,
            objects.MathObject(source, (label,), (objects.tree(label, (label,), reg),)),
            text,
            sign=sign.get("sign", "real"),
        )
    if source == "matrix":
        return run(a, objects.matrix(fields["rows"], reg), text)
    if source in ("function", "field"):
        obj = objects.function(fields, reg)
        opts = {}
        if a == "compose":
            inner = objects.function(d["innerFunction"], reg)
            require(len(obj.names) == len(inner.names) == 1)
            obj = objects.MathObject(
                source, tuple(dict.fromkeys(obj.names + inner.names)), obj.trees + inner.trees
            )
            text += " " + str(d["innerFunction"])
            opts["point"] = objects.number(d["point"])
        elif a == "gradient":
            point = tuple(objects.tree(t, (), reg) for t in objects.parts(d["point"]))
            require(len(point) == len(obj.names))
            obj = objects.MathObject(source, obj.names, obj.trees + point)
        elif a == "partial":
            opts["variable"] = d["variable"]
        elif a == "inequality":
            require(obj.names == (d["variable"],) and d["domain"] in {"real", "integer"})
            opts.update(domain=d["domain"], sign=d["sign"])
        elif a == "slice":
            require(obj.names[0] == d["variable"])
            opts["point"] = objects.number(d["point"])
        elif a == "wave":
            require(
                len(obj.names) == 2
                and d["lhs"] == d["fn"] + "_" + obj.names[1] * 2
                and d["rhs"] == d["fn"] + "_" + obj.names[0] * 2
            )
            opts["coefficient"] = objects.number(d["coefficient"])
        return run(a, obj, text, **opts)
    return models(ctx, d, a, source, fields)


def models(ctx, d, a, source, fields):
    from ..formal import Expression
    from .objects import MathObject, number, tree

    reg = ctx.reg
    text = str(fields)
    opts = {}

    def scalars(*items, shape=(), names=()):
        return MathObject(source, names, tuple(Expression(str(v)) for v in items), shape)

    if source == "circle":
        line = d["line"]
        require(fields["label"] != line["label"])
        if "side" in d:
            require(d["axis"] == "vertical")
            opts["side"] = d["side"]
        obj = scalars(
            fields["x"],
            fields["y"],
            fields["radius"],
            line["offset"],
            shape=(int(line["axis"] == "vertical"),),
        )
        text += str(line)
    elif source == "intervals":
        require(
            {fields["first"], fields["second"]} == {d["first"], d["second"]}
            and d["first"] != d["second"]
        )
        bounds = []
        flags = []
        for key in ("left", "right"):
            raw = fields[key].strip()
            require(len(raw) > 2 and raw[0] in "[(" and raw[-1] in ")]")
            left, right = objects.parts(raw[1:-1])
            bounds.extend(tree(t, (), reg) for t in (left, right))
            flags.extend((int(raw[0] == "("), int(raw[-1] == ")")))
        obj = MathObject(source, (), tuple(bounds), tuple(flags))
    elif source == "distribution":
        if "trial" in d:
            obj = scalars(d["trial"]["sides"])
            text += str(d["trial"])
        else:
            obj = scalars(fields["mean"], fields["deviation"])
        if a == "probability":
            opts.update(comparison=d["comparison"], threshold=number(d["threshold"]))
    elif source == "propositions":
        ax = d["implication"]
        names = fields["first"], fields["second"]
        require(
            set(names) == {ax["left"], ax["right"]} and ax["given"] in names and d["label"] in names
        )
        obj = scalars(
            int(ax["truth"] == "yes"),
            int(d["truth"] == "yes"),
            shape=(int(ax["given"] == ax["right"]), int(d["label"] == ax["right"])),
        )
        text += str(ax)
    elif source == "selection":
        obj = scalars(fields["total"], fields["count"])
        opts["included"] = int("inclusionEvidence" in d)
    elif source == "gas":
        return heating(ctx, d, fields)
    elif source == "trajectory":
        require(fields["elapsedUnit"] == d.get("endUnit", fields["elapsedUnit"]))
        if "endUnit" in d:
            opts["end"] = 1
        obj = MathObject(
            source, (fields["variable"],), (tree(fields["expr"], (fields["variable"],), reg),)
        )
        return run(a, obj, text, unit=fields["axisUnit"], **opts)
    else:
        var = fields["variable"]
        require(d.get("variable", var) == var and var != fields["fn"])
        if source in {"signal", "transfer"}:
            require(number(fields.get("start", "0")) == 0)
            obj = MathObject(source, (var,), (tree(fields["expr"], (var,), reg),))
        elif source == "series":
            obj = scalars(fields["numerator"], fields["base"], names=(var,))
            opts.update({k: number(d[k]) for k in ("lower", "upper") if k in d})
        elif source in {"recurrence", "ode"}:
            if source == "recurrence":
                require(fields["start"] == "0" and fields["step"] == "1")
            obj = scalars(fields["initial"], fields["rate"], fields["start"], names=(var,))
            if "point" in d:
                opts["point"] = number(d["point"])
        else:
            raise ValueError("unsupported mathematical object")
    return run(a, obj, text, **opts)


def heating(ctx, d, fields):
    from .states import convert, check_scope

    change = d["change"]
    inputs = [("gasState", fields)]
    if "measurement" in d:
        measurement = d["measurement"]
        require("pressure" in measurement and "pressure" not in fields)
        inputs.append(("stateMeasurement", measurement))
        require(objects.number(measurement["pressure"]) > 0)
    check_scope(d, inputs)
    require(fields["model"] == "ideal_gas" and fields["phase"] == "gas")
    initial = convert(ctx.reg, fields["temperatureUnit"], objects.number(fields["temperature"]))
    final = convert(ctx.reg, change["finalScale"], objects.number(change["final"]))
    volume = objects.number(fields["volume"])
    require(final > initial > 0 and volume > 0)
    unit = ctx.reg.notation.units[fields["volumeUnit"]].symbols[0]
    result = Scalar.fraction(volume * final / initial)
    return Computed(
        result.number(),
        unit=unit,
        structured={
            "kind": "physical-quantity",
            "quantity": "volume",
            "exact": result.exact,
            "unit": unit,
        },
        symbolic=Derivation(
            "V2 T1 = V1 T2",
            "volume",
            (result,),
            unit,
            ("same sample, fixed pressure and amount", "absolute temperature"),
            fields["model"],
            expression="V2 = V1 T2/T1",
            substitution=f"{volume} * {final}/{initial}",
        ),
    )
