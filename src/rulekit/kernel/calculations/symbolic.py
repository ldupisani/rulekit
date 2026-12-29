"""Small exact polynomial algebra. Source is never executed or passed to a CAS."""

from fractions import Fraction as F
from math import factorial, isqrt, sin, cos, exp
import re

from ...data.notation import TOKEN
from .values import require
from .results import Computed


def tokens(raw):
    values = TOKEN.findall(raw)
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


def roots(a, b, c):
    if not a:
        require(b, "no unique solution")
        return [-c / b]
    delta = b * b - 4 * a * c
    require(delta >= 0, "no real roots")
    n, m = isqrt(delta.numerator), isqrt(delta.denominator)
    if F(n * n, m * m) != delta:
        return f"({-b} ± √({delta})) / ({2 * a})"
    return sorted({(-b + s * F(n, m)) / (2 * a) for s in (-1, 1)})


def equation(left, right):
    p = polynomial(left)
    for key, n in polynomial(right).items():
        p[key] = p.get(key, 0) - n
    return {k: v for k, v in p.items() if v}


def algebra(ctx, d):
    if d["action"] == "system":
        rows = []
        current = []
        for t in tokens(d["equations"]):
            if (t.casefold(),) in ctx.reg.notation.terms["join"]:
                rows.append(" ".join(current))
                current = []
            else:
                current.append(t)
        rows.append(" ".join(current))
        require(1 <= len(rows) <= 6 and all(r.count("=") == 1 for r in rows))
        ps = [equation(*r.split("=")) for r in rows]
        require(all(len(k) <= 1 for p in ps for k in p))
        names = sorted({v for p in ps for k in p for v in k})
        require(len(names) == len(ps))
        matrix = [[p.get((x,), F(0)) for x in names] + [-p.get((), F(0))] for p in ps]
        for i in range(len(ps)):
            pivots = [j for j in range(i, len(ps)) if matrix[j][i]]
            require(pivots, "system has no unique solution")
            j = pivots[0]
            matrix[i], matrix[j] = matrix[j], matrix[i]
            matrix[i] = [x / matrix[i][i] for x in matrix[i]]
            for k, row in enumerate(matrix):
                if k != i:
                    matrix[k] = [x - row[i] * y for x, y in zip(row, matrix[i])]
        result = {x: r[-1] for x, r in zip(names, matrix)}
        require(all(sum(p.get((x,), 0) * result[x] for x in names) == -p.get((), 0) for p in ps))
        if "variable" in d:
            return result[d["variable"]]
        return Computed(
            ", ".join(f"{k} = {v}" for k, v in result.items()),
            structured={"kind": "solution", "bindings": {k: str(v) for k, v in result.items()}},
        )
    x = d["variable"]
    p = equation(d["lhs"], d["rhs"])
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
    solutions = roots(a, b, p.get((), F(0)))
    if isinstance(solutions, str):
        return f"{x} = {solutions}"
    require(all(at(equation(d["lhs"], d["rhs"]), v) == 0 for v in solutions))
    return ", ".join(f"{x} = {v}" for v in solutions)


def calculus(ctx, d):
    op = d["action"]
    seq = tokens(d["expr"])
    require(
        len(seq) != 1 or not seq[0].isalpha() or "variable" in d,
        "a bare function name needs a definition or an explicit differentiation variable",
    )
    functions = ctx.reg.notation.terms["functionSymbol"]
    fn = functions.get((seq[0],))
    if fn:
        require(
            len(seq) in (4, 6)
            and seq[1] == "("
            and seq[3] == ")"
            and seq[2].isalpha()
            and len(seq[2]) == 1
            and d.get("variable", seq[2]) == seq[2]
        )
        quotient = len(seq) == 6
        require(not quotient or seq[4:] == ["/", seq[2]])
        x = F(d["point"])
        if op == "limit" and x == 0 and quotient and fn == "sin":
            return Computed(
                1, conventions=(("radian-limit", "Use radians for the trigonometric limit."),)
            )
        if op == "taylor":
            order = int(d["order"])
            require(0 <= order <= 12 and x == 0 and not quotient)
            p = {}
            for i in range(order + 1):
                c = {"exp": 1, "sin": (0, 1, 0, -1)[i % 4], "cos": (1, 0, -1, 0)[i % 4]}[fn]
                p[(seq[2],) * i] = F(c, factorial(i))
            return render(p) + f" + O({seq[2]}^{order + 1})"
        require(op in ("value", "limit"))
        return {"exp": exp, "sin": sin, "cos": cos}[fn](x) / (x if quotient else 1)
    p = polynomial(d["expr"])
    names = {x for k in p for x in k}
    require(len(names) <= 1 and ("variable" not in d or names <= {d["variable"]}))
    if op == "degree":
        return max(map(len, p))
    if op in ("value", "limit"):
        return at(p, F(d["point"]))
    if op in ("integral", "definite"):
        require(names or "variable" in d)
        var = d.get("variable") or min(names)
        antiderivative = {key + (var,): v / (len(key) + 1) for key, v in p.items()}
        if op == "integral":
            return render(antiderivative) + " + C"
        return Computed(
            at(antiderivative, F(d["upper"])) - at(antiderivative, F(d["lower"])),
            (("antiderivative", render(antiderivative)),),
        )
    dp = p
    for _ in range(2 if op == "second" else 1):
        dp = {key[1:]: v * len(key) for key, v in dp.items() if key}
    if op == "critical":
        require(max(map(len, dp)) <= 2)
        coeffs = {len(k): v for k, v in dp.items()}
        points = roots(*(coeffs.get(i, F(0)) for i in (2, 1, 0)))
        require(isinstance(points, list))
        return ", ".join(f"({x}, {at(p, x)})" for x in points)
    return render(dp)
