"""Resolve declaration identities before building any mathematical expression."""

from .. import deixis
from .capabilities import CAPABILITIES
from .values import require


def resolve(ctx, rows, inputs, data):
    """Return just the used declarations, preserving their original provenance."""
    selected = []
    candidates = []
    for row, (kind, fields) in zip(rows, inputs, strict=True):
        kind = fields.get("object", kind)
        candidates.append(
            deixis.Referent(
                deixis.DISCOURSE,
                (kind, row.provenance.sentence),
                (row, kind, fields),
                row.provenance.sentence,
            )
        )

    def one(kind, label=None, key="label"):
        def identifies(ref, origin):
            _, role, fields = ref.payload
            return role == kind and (label is None or fields.get(key) == label)

        match = deixis.resolve(
            candidates,
            deixis.Origo(ctx.question.sentence_index),
            filters=(identifies,),
            dimension=deixis.DISCOURSE,
            journal=ctx.log.journal,
            source=ctx.reg.notation.readers[ctx.query["operation"]].id,
        )
        require(match is not None, "no unique in-scope " + kind)
        row, _, fields = match.payload
        if row not in selected:
            selected.append(row)
        return dict(fields)

    kinds = {ref.payload[1] for ref in candidates}
    order = [ref.payload[1] for ref in candidates]
    for dependent, antecedent in (("score", "trial"), ("heating", "gasState")):
        if dependent in order:
            require(
                antecedent in order and order.index(antecedent) < order.index(dependent),
                "unresolved prior source for " + dependent,
            )
    action = data["action"]
    if ctx.query["operation"] == "calculus" and action == "value" and "function" not in kinds:
        require(kinds in ({"recurrence"}, {"ode"}), "missing function definition")
        action = data["action"] = "term" if "recurrence" in kinds else "initialValue"
    if ctx.query["operation"] == "calculus" and action not in ("term", "initialValue"):
        name = data.get("fn", data.get("expr"))
        fields = one("function", name, "fn")
        require(kinds == {"function"}, "incompatible function context")
        if "variable" in data:
            require(data["variable"] == fields.get("variable"), "different function parameter")
        data.update(fields)
        if "x" in fields:
            data["variable"] = fields["x"] + "," + fields["t"]
    else:
        roles = CAPABILITIES[action].objects
        for kind in roles:
            if kind == "function":
                fields = one(kind, data["fn"], "fn")
                data[kind] = fields
                if action == "compose":
                    data["innerFunction"] = one(kind, data["inner"], "fn")
            elif kind == "trajectory":
                data[kind] = one("body", data.get("owner"), "owner")
            elif kind == "gas":
                data[kind] = one("gasState")
                if "stateMeasurement" in kinds:
                    data["measurement"] = one("stateMeasurement")
                data["change"] = one("heating")
            elif kind == "distribution" and "score" in kinds:
                data[kind] = one("score", data["label"])
                data["trial"] = one("trial")
            elif kind in {"recurrence", "ode", "series", "field", "signal", "transfer"}:
                data[kind] = one(kind, data.get("fn"), "fn")
            elif kind in {"circle", "line"}:
                data[kind] = one(kind, data.get(kind + "Ref"))
            elif kind in {"assumption", "matrix", "distribution"}:
                data[kind] = one(kind, data["label"])
            else:
                data[kind] = one(kind)
        for role, base in (
            ("sign", "assumption"),
            ("parameters", "equation"),
            ("inclusion", "selection"),
        ):
            if role in kinds and base in roles:
                data[role + "Evidence"] = one(role)

    # Only an independently named object in the same namespace can be set
    # aside. A local condition cannot silently disappear, even if irrelevant.
    for ref in candidates:
        row, kind, fields = ref.payload
        if row in selected:
            continue
        require(
            not row.provenance.assumption
            and kinds in ({"function"}, {"matrix"})
            and all(fields.get(k) != data.get(k) for k in ("fn", "label") if k in fields),
            "unconsumed mathematical evidence",
        )
    return data, tuple(sorted(selected, key=lambda r: r.provenance.sentence))
