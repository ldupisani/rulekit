"""Exact operations. Loaded only by the resource-limited worker."""

import sympy as sp


class Problem:
    def __init__(self, trees, names, options, build, scalar, check):
        self.action = options.pop("action")
        self.shape = options.pop("shape")
        self.options = {
            k: sp.Rational(*v) if isinstance(v, list) else v for k, v in options.items()
        }
        self.check, self.scalar = check, scalar
        self.env = {
            k: sp.Symbol(k, **({} if options.get("domain") == "complex" else {"real": True}))
            for k in names
        }
        self.vars = tuple(self.env.values())
        self.divisors = [[] for t in trees]
        self.values = [build(t, self.env, d) for t, d in zip(trees, self.divisors, strict=True)]
        self.restrictions = list(
            dict.fromkeys(f"{v} != 0" for group in self.divisors for v in group)
        )
        if any(t.has(sp.sin, sp.cos) for t in self.values if isinstance(t, sp.Expr)):
            self.restrictions.append("angles in radians")

    def out(self, kind, display, **extra):
        return dict(kind=kind, display=str(display), restrictions=self.restrictions, **extra)

    def number(self, value, **extra):
        return self.out("scalar", value, scalar=self.scalar(value), **extra)

    def verdict(self, value):
        self.check(value in (True, False))
        return self.out("verdict", bool(value), verdict=bool(value))

    def expression(self, value):
        self.check(not value.has(sp.nan, sp.zoo, sp.oo, -sp.oo, sp.Integral, sp.Derivative, sp.Sum))
        return self.out("expression", value)

    def allowed(self, subs, index=0):
        for div in self.divisors[index]:
            zero = div.subs(subs).is_zero
            self.check(zero is not None, "unverified denominator")
            if zero:
                return False
        return True


def equation(p):
    a, o, check = p.action, p.options, p.check
    ((lhs, rhs), *bindings) = p.values
    x = p.env[o["variable"]]
    check(not any(d.free_symbols for group in p.divisors[1:] for d in group))
    bound = dict(bindings)
    check(len(bound) == len(bindings) and bound.keys() <= set(p.vars) - {x})
    if a == "satisfies":
        sub = {x: o["point"]}
        check(len(p.vars) == 1 and p.allowed(sub))
        return p.verdict((lhs - rhs).subs(sub).is_zero)
    f = (lhs - rhs).subs(bound)
    check(f.free_symbols <= {x} or a == "rearrange")
    num, den = f.as_numer_denom()
    check(sp.Poly(num, x).degree() <= 6 and sp.Poly(den, x).degree() <= 6)
    if a == "rearrange":
        check(not p.divisors[0] and sp.Poly(f, x).degree() == 1)
        k = f.diff(x)
        b = -f.subs(x, 0)
        check(
            k.free_symbols and sp.simplify(f.subs(x, b / k)) == 0 and sp.expand(f - k * x + b) == 0
        )
        cases = [
            (f"{k} != 0", str(b / k)),
            (f"{k} = 0 and {b} = 0", "Reals"),
            (f"{k} = 0 and {b} != 0", "EmptySet"),
        ]
        return p.out("conditional", ", ".join(f"{v} if {c}" for c, v in cases), cases=cases)
    domain = {"real": sp.S.Reals, "complex": sp.S.Complexes, "integer": sp.S.Integers}[o["domain"]]
    p.restrictions.append(f"{x} in {domain}")
    if num == 0:
        check("sign" not in o, "a sign does not select a unique solution")
        result = domain
        for divisor in p.divisors[0]:
            excluded = sp.solveset(divisor.subs(bound), x, domain)
            check(not excluded.has(sp.ConditionSet))
            result = result - excluded
        return p.out("solution-set", result, domain=str(domain))
    roots = sp.solveset(num, x, domain)
    check(
        isinstance(roots, sp.FiniteSet) or roots == sp.S.EmptySet, "no verified finite solution set"
    )
    valid = []
    for r in roots:
        sub = {**bound, x: r}
        if not p.allowed(sub):
            continue
        check(r.is_finite is True and sp.simplify((lhs - rhs).subs(sub)) == 0)
        if "sign" in o:
            sign = r.is_positive if o["sign"] == "positive" else r.is_negative
            check(sign is not None)
            if not sign:
                continue
        valid.append(r)
    if "sign" in o:
        check(len(valid) == 1, "not a unique signed solution")
        return p.number(valid[0])
    return p.out("solution-set", sp.FiniteSet(*valid), items=[str(v) for v in valid])


def matrices(p):
    a, check = p.action, p.check
    check(all(v.is_Rational for v in p.values))
    m = sp.Matrix(*p.shape, p.values)
    if a == "rank":
        return p.number(sp.Integer(len(m.rref()[1])))
    check(m.is_square, "expected square matrix")
    if a == "determinant":
        det = m.det()
        check(det == (-1) ** m.rows * m.charpoly().all_coeffs()[-1])
        return p.number(det)
    if a == "inverse":
        check(m.det() != 0, "singular matrix")
        inv = m.inv()
        check(m * inv == inv * m == sp.eye(m.rows))
        return p.out("matrix", inv, rows=[[str(x) for x in row] for row in inv.tolist()])
    t = sp.Dummy()
    poly = m.charpoly(t)
    roots = sp.roots(poly.as_expr(), poly.gen)
    check(
        sum(roots.values()) == m.rows
        and sp.simplify(sp.prod((poly.gen - v) ** k for v, k in roots.items()) - poly.as_expr())
        == 0
    )
    return p.out("spectrum", roots, multiplicities={str(k): int(v) for k, v in roots.items()})


def calculus(p):
    a, o, check = p.action, p.options, p.check
    x, *rest = p.vars
    f = p.values[0]
    if a == "compose":
        check(len(rest) <= 1 and len(p.values) == 2)
        y = rest[0] if rest else x
        g = p.values[1]
        sub = {y: o["point"]}
        if not p.allowed(sub, 1):
            return p.out("undefined", "undefined at the inner argument")
        o["point"] = g.subs(sub)
        check(o["point"].is_finite is True)
    if a in ("compose", "value"):
        sub = {x: o["point"]}
        if not p.allowed(sub):
            return p.out("undefined", "undefined at the original denominator zero")
        return p.number(f.subs(sub))
    if a == "limit":
        v = sp.limit(f, x, o["point"], dir="+")
        check(v == sp.limit(f, x, o["point"], dir="-"), "unequal one-sided limits")
        return p.number(v)
    if a in ("derivative", "second", "partial"):
        return p.expression(sp.diff(f, p.env[o["variable"]], 2 if a == "second" else 1))
    if a in ("integral", "definite"):
        primitive = sp.integrate(f, x)
        check(sp.simplify(primitive.diff(x) - f) == 0 and not primitive.has(sp.Integral))
        if a == "integral":
            check(not primitive.has(sp.log), "a logarithmic primitive requires a branch")
            return p.out("expression", f"{primitive} + C")
        lo, hi = o["lower"], o["upper"]
        interval = sp.Interval(min(lo, hi), max(lo, hi))
        for divisor in p.divisors[0]:
            check(
                sp.solveset(divisor, x, interval) == sp.S.EmptySet,
                "the original integrand must be defined throughout the interval",
            )
        from sympy.calculus.util import continuous_domain

        check(continuous_domain(primitive, x, interval) == interval)
        return p.number(primitive.subs(x, hi) - primitive.subs(x, lo))
    if a in ("factor", "expand", "simplify"):
        v = {"factor": sp.factor, "expand": sp.expand, "simplify": sp.cancel}[a](f)
        check(sp.simplify(v - f) == 0)
        return p.expression(v)
    if a == "inequality":
        check(f.is_polynomial(x) and sp.degree(f, x) <= 6)
        domain = sp.S.Reals if o["domain"] == "real" else sp.S.Integers
        relation = f < 0 if o["sign"] == "negative" else f > 0
        result = sp.solve_univariate_inequality(relation, x, relational=False).intersect(domain)
        check(not result.has(sp.ConditionSet))
        for div in p.divisors[0]:
            excluded = sp.solveset(div, x, domain)
            check(not excluded.has(sp.ConditionSet))
            result = result - excluded
        return p.out("set", result, domain=str(domain))
    if a == "gradient":
        check(len(p.values) == len(p.vars) + 1)
        sub = dict(zip(p.vars, p.values[1:], strict=True))
        check(p.allowed(sub))
        vec = [p.scalar(f.diff(t).subs(sub))["exact"] for t in p.vars]
        return p.out("vector", "(" + ", ".join(vec) + ")", items=vec, coordinates=list(p.env))
    if a in ("divergence", "curl"):
        x, y, z = p.vars
        u, v, w = p.values
        if a == "divergence":
            return p.expression(u.diff(x) + v.diff(y) + w.diff(z))
        vec = list(map(str, (w.diff(y) - v.diff(z), u.diff(z) - w.diff(x), v.diff(x) - u.diff(y))))
        return p.out("vector", "(" + ", ".join(vec) + ")", items=vec, coordinates=list(p.env))
    if a == "slice":
        check(len(rest) == 1 and not p.divisors[0])
        return p.expression(f.subs(rest[0], o["point"]))
    if a == "wave":
        check(len(rest) == 1 and not p.divisors[0] and o["coefficient"] > 0)
        residual = sp.simplify(f.diff(rest[0], 2) - o["coefficient"] * f.diff(x, 2))
        return p.verdict(residual.equals(0))
    raise ValueError("unsupported function operation")


def evaluate(trees, names, options, build, scalar, check):
    p = Problem(trees, names, options, build, scalar, check)
    a = p.action
    if a in {"roots", "satisfies", "rearrange"}:
        return equation(p)
    if a in {"rank", "determinant", "inverse", "eigenvalues"}:
        return matrices(p)
    if a == "squareRoot":
        (x,) = p.vars
        sign = p.options["sign"]
        p.restrictions.append(f"{x} {sign}")
        return p.expression(
            sp.refine(
                sp.sqrt(x**2),
                {"positive": sp.Q.positive, "negative": sp.Q.negative, "real": sp.Q.real}[sign](x),
            )
        )
    if a in {
        "value",
        "derivative",
        "second",
        "partial",
        "integral",
        "definite",
        "limit",
        "compose",
        "factor",
        "expand",
        "simplify",
        "inequality",
        "gradient",
        "divergence",
        "curl",
        "wave",
        "slice",
    }:
        return calculus(p)
    from _models_worker import evaluate_model

    return evaluate_model(p)
