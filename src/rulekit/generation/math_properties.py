"""Check a plan's operands before crediting an example. Never used by the reader."""

from ..kernel.calculations import objects, symbolic


def _hole(raw, root, variable, point):
    """Certify a vanishing numerator at a simple zero of the original denominator."""
    if root.op != "/":
        return False
    words = symbolic.tokens(raw)
    if words.count("/") != 1:
        return False
    split = words.index("/")
    top, bottom = (
        symbolic.polynomial(" ".join(side)) for side in (words[:split], words[split + 1 :])
    )
    return (
        all(set(term) <= {variable} for term in (*top, *bottom))
        and symbolic.at(top, point) == symbolic.at(bottom, point) == 0
        and sum(len(k) * c * point ** (len(k) - 1) for k, c in bottom.items() if k) != 0
    )


def accepts(registry, prop, question, source, *, operation=None):
    """Use actual declaration fields, including original divisors before cancellation."""
    if not prop and operation != "solve":
        return True
    try:
        variable = question.get("variable", source.get("variable"))
        if "variable" in source and variable != source["variable"]:
            return False
        if operation == "solve" or prop.kind == "parametric_linear":
            lhs, rhs = source["lhs"], source["rhs"]
            obj = objects.relation(lhs, rhs, variable, registry)
            if operation == "solve" and len(obj.names) == 1:
                return True
            poly = symbolic.equation(lhs, rhs)
            symbolic_factor = symbolic.has_symbolic_coefficient(poly, variable)
            if operation == "solve":
                return not symbolic_factor
            return symbolic_factor and all(k.count(variable) <= 1 for k in poly)
        raw = source["expr"]
        if prop.kind == "polynomial":
            poly = symbolic.polynomial(raw)
            names = {name for term in poly for name in term}
            return (
                bool(poly)
                and len(names) <= 1
                and (not variable or names <= {variable})
                and (not prop.degrees or max(map(len, poly)) in prop.degrees)
            )
        if not variable:
            names = {
                w
                for w in symbolic.tokens(raw)
                if w.isalpha() and w not in objects.functions(registry)
            }
            (variable,) = names
        root = objects.tree(raw, (variable,), registry)
        point = objects.number(question["point"])
        if prop.kind == "removable_limit":
            return _hole(raw, root, variable, point)
        if prop.kind == "elementary_series":
            return (
                point == 0
                and root.op in objects.functions(registry).values()
                and len(root.children) == 1
                and root.children[0].op == variable
            )
    except (ArithmeticError, KeyError, ValueError):
        return False
    return False
