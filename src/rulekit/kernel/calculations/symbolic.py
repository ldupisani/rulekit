"""Scoped polynomial algebra. Only validated trees cross the symbolic boundary."""

from fractions import Fraction as F
from math import factorial
import re

from . import mathematics, objects
from .values import require
from ..formal import expression, tokens as formal_tokens
from .adapter import compute
from .results import Computed, Derivation, Scalar


def tokens(raw):
    values = [t.group() for t in formal_tokens(raw)]
    require(0 < len(values) <= 60)
    return values


def polynomial(raw):
    """Sparse polynomials keyed by sorted tuples of single-letter variables."""
    seq = tokens(raw)
    require(
        all(
            t in ("+", "-", "^", "*", "(", ")")
            or re.fullmatch(r"[A-Za-z]|[0-9]{1,12}(?:\.[0-9]{1,10})?", t)
            for t in seq
        )
    )

    def mul(a, b):
        out = {}
        require(len(a) * len(b) <= 128)
        for x, c in a.items():
            for y, e in b.items():
                z = tuple(sorted(x + y))
                require(len(z) <= 12)
                out[z] = out.get(z, 0) + c * e
                require(
                    max(out[z].numerator.bit_length(), out[z].denominator.bit_length()) <= 512,
                    "polynomial coefficient exceeds the arithmetic bound",
                )
        return out

    def term():
        require(seq)
        token = seq.pop(0)
        if token == "(":
            base = add()
            require(seq and seq.pop(0) == ")")
        elif token.isalpha():
            base = {(token,): F(1)}
        else:
            base = {(): F(token)}
        if seq and seq[0] == "^":
            seq.pop(0)
            require(seq and seq[0].isdigit() and int(seq[0]) <= 12)
            result = {(): F(1)}
            for _ in range(int(seq.pop(0))):
                result = mul(result, base)
            base = result
        return base

    def add():
        out = {}
        while True:
            sign = 1
            if seq and seq[0] in ("+", "-"):
                sign = -1 if seq.pop(0) == "-" else 1
            value = term()
            while seq and (seq[0] in ("*", "(") or seq[0].isalpha()):
                if seq[0] == "*":
                    seq.pop(0)
                value = mul(value, term())
            for key, n in value.items():
                out[key] = out.get(key, 0) + sign * n
            if not seq or seq[0] not in ("+", "-"):
                break
        return out

    p = add()
    require(not seq)
    return {k: v for k, v in p.items() if v}


def render(poly):
    pieces = []
    for key, coef in sorted(poly.items(), key=lambda item: (-len(item[0]), item[0])):
        if not coef:
            continue
        term = "".join(
            x + (f"^{key.count(x)}" if key.count(x) > 1 else "") for x in sorted(set(key))
        )
        if abs(coef) != 1 or not key:
            magnitude = str(abs(coef))
            term = (f"({magnitude})" if key and "/" in magnitude else magnitude) + term
        pieces.append((" - " if coef < 0 else " + ") + term)
    if not pieces:
        return "0"
    first, *rest = pieces
    return first.strip().removeprefix("+ ").replace("- ", "-", 1) + "".join(rest)


def at(p, x):
    return sum((c * x ** len(key) for key, c in p.items()), F(0))


def equation(left, right):
    p = polynomial(left)
    for key, n in polynomial(right).items():
        p[key] = p.get(key, 0) - n
    return {k: v for k, v in p.items() if v}


def has_symbolic_coefficient(poly, variable):
    return any(variable in term and len(set(term)) > 1 for term in poly)


def algebra(ctx, d):
    if d["action"] == "system":
        rows = []
        current = []
        sequence = formal_tokens(d["equations"])
        require(0 < len(sequence) <= 60)
        for part in sequence:
            t = part.group()
            if (t.casefold(),) in ctx.reg.notation.terms["join"]:
                require(
                    not getattr(part, "math", False), "a mathematical symbol cannot join clauses"
                )
                rows.append(" ".join(current))
                current = []
            else:
                current.append(t)
        rows.append(" ".join(current))
        require(1 <= len(rows) <= 6 and all(r.count("=") == 1 for r in rows))
        names = sorted({v for r in rows for v in tokens(r) if v.isalpha()})
        trees = [expression(tokens(r), names) for r in rows]
        verified = compute("system", trees, names)["bindings"]
        result = {x: Scalar(**verified[x]) for x in names}
        var = d.get("variable")
        proof = Derivation(
            d["equations"],
            var or "system",
            (result[var],) if var else (),
            bindings=tuple(result.items()),
        )
        if var:
            return Computed(result[var].number(), symbolic=proof)
        bindings = {x: s.exact for x, s in result.items()}
        return Computed(
            ", ".join(f"{k} = {v}" for k, v in bindings.items()),
            structured={"kind": "solution", "bindings": bindings},
            symbolic=proof,
        )
    x = d["variable"]
    source = f"{d['lhs']} = {d['rhs']}"
    seq = tokens(source)
    if all(t == x or not t.isalpha() for t in seq):
        result = compute("solve", [expression(seq, {x})], [x], target=x)
        values = tuple(Scalar(**s) for s in result["roots"])
        conditions = tuple(f"{v} != 0" for v in result["exclusions"]) + tuple(result["rejected"])
        proof = Derivation(source, x, values, restrictions=conditions)
        return Computed(", ".join(f"{x} = {v.exact}" for v in values), symbolic=proof)
    # Parameter-dependent discriminants are conditional expressions, never
    # verified numerical roots. Keep the existing exact polynomial renderer.
    p = equation(d["lhs"], d["rhs"])
    if has_symbolic_coefficient(p, x):
        return mathematics.run(
            "rearrange", objects.relation(d["lhs"], d["rhs"], x, ctx.reg), source, variable=x
        )
    a, b = p.pop((x, x), F(0)), p.pop((x,), F(0))
    require(all(x not in k for k in p))
    if any(p):
        if not a:
            require(b)
            return f"{x} = " + render({k: -c / b for k, c in p.items()})
        disc = {k: -4 * a * c for k, c in p.items()}
        disc[()] = disc.get((), 0) + b * b
        expr = render(disc)
        return f"{x} = ({-b} ± √({expr})) / ({2 * a}), {expr} ≥ 0"
    raise ValueError("extraneous symbol in equation")


def calculus(ctx, d):
    op = d["action"]
    if op in ("term", "initialValue"):
        return mathematics.calculate(ctx, d)
    if "fn" in d:
        obj = objects.function(d, ctx.reg)
        require(len(obj.names) == 1, "one independent variable required")
    seq = tokens(d["expr"])
    require(
        len(seq) != 1 or not seq[0].isalpha() or "variable" in d,
        "a bare function name needs a definition or an explicit differentiation variable",
    )
    functions = ctx.reg.notation.terms["functionSymbol"]
    fn = functions.get((seq[0],))
    if op in {"limit", "value", "derivative", "second", "integral", "definite"} and (
        "/" in seq or any((w,) in functions for w in seq)
    ):
        if "fn" in d:
            var = obj.names[0]
        else:
            names = {w for w in seq if w.isalpha() and (w,) not in functions}
            if "variable" in d:
                names.add(d["variable"])
            require(len(names) == 1)
            var = next(iter(names))
            obj = objects.function(dict(variable=var, expr=d["expr"]), ctx.reg)
        opts = {k: objects.number(d[k]) for k in ("lower", "upper", "point") if k in d}
        if op != "value":
            opts["variable"] = var
        result = mathematics.run(op, obj, d["expr"], **opts)
        if op == "limit" and fn == "sin" and "/" in seq:
            from dataclasses import replace

            return replace(
                result, conventions=(("radian-limit", "Use radians for the trigonometric limit."),)
            )
        return result
    if fn:
        require(
            len(seq) == 4
            and seq[1] == "("
            and seq[3] == ")"
            and seq[2].isalpha()
            and len(seq[2]) == 1
            and d.get("variable", seq[2]) == seq[2]
        )
        require(op == "taylor", "this operation requires a polynomial")
        require(F(d["point"]) == 0, "expected expansion about zero")
        order = int(d["order"])
        require(0 <= order <= 12, "series order outside the supported range 0 to 12")
        p = {}
        for i in range(order + 1):
            c = {"exp": 1, "sin": (0, 1, 0, -1)[i % 4], "cos": (1, 0, -1, 0)[i % 4]}[fn]
            p[(seq[2],) * i] = F(c, factorial(i))
        return render(p) + f" + O({seq[2]}^{order + 1})"
    p = polynomial(d["expr"])
    names = {x for k in p for x in k}
    require(len(names) <= 1 and ("variable" not in d or names <= {d["variable"]}))
    if op == "degree":
        require(p, "the zero polynomial has no finite degree")
        return max(map(len, p))
    if op in ("value", "limit"):
        return at(p, F(d["point"]))
    if not names and "variable" not in d:
        require(op in ("derivative", "second"))
        return "0"
    var = d.get("variable") or min(names)
    operation = "integral" if op == "definite" else op
    result = compute(operation, [expression(seq, {var})], [var], target=var)
    if op == "critical":
        points = result["points"]
        labels = [f"({pt['x']['exact']}, {pt['y']['exact']})" for pt in points]
        return Computed(
            ", ".join(labels) or "EmptySet",
            steps=tuple(("stationary", label) for label in labels),
            structured={"kind": "stationary-points", "points": points},
            symbolic=Derivation(d["expr"], var, (), model=op, expression=result["equation"]),
        )
    dp = {(var,) * int(i): F(c) for i, c in result["coefficients"].items()}
    formula = render(dp)
    if op == "definite":
        lower, upper = F(d["lower"]), F(d["upper"])
        value = at(dp, upper) - at(dp, lower)
        return Computed(
            value,
            (("antiderivative", formula),),
            symbolic=Derivation(
                d["expr"],
                "integral",
                (Scalar.fraction(value),),
                restrictions=(f"bounds {lower} to {upper}",),
                model=op,
                expression=formula,
            ),
        )
    if op == "integral":
        formula += " + C"
    return Computed(formula, symbolic=Derivation(d["expr"], var, (), model=op, expression=formula))
