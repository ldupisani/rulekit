"""Bounded domain computations using the worker's exact arithmetic and checks."""

import sympy as sp


def evaluate_model(p):
    a, o, v, check = p.action, p.options, p.values, p.check
    if a == "maximum":
        (t,) = p.vars
        h = v[0]
        check(
            not p.divisors[0] and h.is_polynomial(t) and sp.degree(h, t) == 2 and h.diff(t, 2) < 0
        )
        peak = -h.diff(t).subs(t, 0) / h.diff(t, 2)
        check(h.diff(t).subs(t, peak) == 0)
        points = [sp.S.Zero, max(peak, 0)]
        if "end" in o:
            points = [pt for pt in points if pt <= o["end"]] + [o["end"]]
        time = max(points, key=lambda pt: h.subs(t, pt))
        p.restrictions.append(f"0 <= {t}" + (f" <= {o['end']}" if "end" in o else ""))
        return p.number(h.subs(t, time), time=str(time))
    if a == "intersections":
        x, y, r, k = v
        check(r > 0)
        (vertical,) = p.shape
        origin, fixed = (x, y) if vertical else (y, x)
        delta = r**2 - (fixed - k) ** 2
        points = []
        if delta >= 0:
            for free in sp.FiniteSet(origin - sp.sqrt(delta), origin + sp.sqrt(delta)):
                u, w = (free, k) if vertical else (k, free)
                check(sp.simplify((u - x) ** 2 + (w - y) ** 2 - r**2) == 0)
                if "side" not in o or (u > 0 if o["side"] == "right" else u < 0):
                    points.append((u, w))
        check("side" not in o or len(points) == 1)
        return p.out(
            "points", sp.FiniteSet(*points), points=[[str(t) for t in pair] for pair in points]
        )
    if a in ("union", "intersection"):
        check(all(t.is_Rational for t in v) and v[0] <= v[1] and v[2] <= v[3])
        x, y = [sp.Interval(*v[i : i + 2], *map(bool, p.shape[i : i + 2])) for i in (0, 2)]
        result = x.union(y) if a == "union" else x.intersect(y)
        for endpoint in v:
            check(
                (endpoint in result)
                == (any if a == "union" else all)(endpoint in s for s in (x, y))
            )
        return p.out("set", result)
    if a in ("expectation", "variance", "probability"):
        return distribution(p)
    if a in ("possible", "necessary"):
        labels = sp.symbols("p q")
        given, requested = [labels[i] for i in p.shape]
        facts = sp.Implies(*labels) & (given if v[0] else ~given)
        claim = requested if v[1] else ~requested
        check(sp.satisfiable(facts) is not False, "inconsistent assumptions")
        if a == "necessary":
            return p.verdict(sp.satisfiable(facts & ~claim) is False)
        return p.verdict(sp.satisfiable(facts & claim) is not False)
    if a == "combinations":
        n, k = v
        m = o["included"]
        check(0 <= m <= k <= n <= 500)
        value = sp.binomial(n - m, k - m)
        check(value * sp.factorial(k - m) * sp.factorial(n - k) == sp.factorial(n - m))
        return p.number(value)
    if a in ("term", "sequence", "summation"):
        return sequence(p)
    if a in ("solution", "initialValue"):
        (t,) = p.vars
        initial, rate, start = v
        solution = initial * sp.exp(rate * (t - start))
        check(
            solution.subs(t, start) == initial
            and sp.simplify(solution.diff(t) - rate * solution) == 0
        )
        if a == "initialValue":
            return p.number(solution.subs(t, o["point"]))
        return p.expression(solution)
    if a in ("laplace", "convergence"):
        (t,) = p.vars
        check(not p.divisors[0] and v[0].func == sp.exp and sp.degree(v[0].args[0], t) == 1)
        s = sp.Symbol("s" if str(t) != "s" else "z")
        transform, bound, condition = sp.laplace_transform(v[0], t, s)
        check(condition == sp.true and bound.is_finite and not transform.has(sp.LaplaceTransform))
        exponent = v[0].args[0]
        check(
            bound == exponent.diff(t)
            and sp.simplify((s - bound) * transform - v[0].subs(t, 0)) == 0
        )
        region = f"Re({s}) > {bound}"
        p.restrictions.extend([f"{t} >= 0", region])
        return p.out("transform", transform if a == "laplace" else region, region=region)
    if a in ("poles", "gain"):
        (s,) = p.vars
        num, den = sp.cancel(v[0]).as_numer_denom()
        check(num.is_polynomial(s) and den.is_polynomial(s) and sp.degree(den, s) <= 4)
        if a == "gain":
            check(p.allowed({s: 0}))
            return p.number(v[0].subs(s, 0))
        roots = sp.roots(den, s)
        check(
            sum(roots.values()) == sp.degree(den, s)
            and all(
                sp.simplify(den.subs(s, r)) == 0 and num.subs(s, r).is_zero is False for r in roots
            )
        )
        return p.out(
            "spectrum",
            sp.FiniteSet(*roots),
            multiplicities={str(r): int(n) for r, n in roots.items()},
        )
    raise ValueError("unknown domain operation")


def sequence(p):
    x, b = p.values[:2]
    n = sp.Symbol(str(p.vars[0]), integer=True, nonnegative=True)
    if p.action == "summation":
        lo = p.options.get("lower", sp.S.One)
        hi = p.options.get("upper", sp.oo)
        p.check(
            lo.is_Integer
            and 1 <= lo <= 100
            and b > 0
            and (hi == sp.oo and b > 1 or hi.is_Integer and lo <= hi <= 100)
        )
        p.restrictions.append(f"{lo} <= {n} <= {hi}")
        value = sp.summation(x / b**n, (n, lo, hi))
        if hi == sp.oo:
            p.check(value * (1 - 1 / b) == x / b**lo)
        else:
            p.check(value == sum(x / b**i for i in range(int(lo), int(hi) + 1)))
        return p.number(value)
    p.check(b != 0)
    formula = x * b**n
    p.check(formula.subs(n, 0) == x and sp.simplify(formula.subs(n, n + 1) - b * formula) == 0)
    p.restrictions.append(f"{n} nonnegative integer")
    if p.action == "term":
        k = p.options["point"]
        p.check(k.is_Integer and 0 <= k <= 100)
        return p.number(formula.subs(n, k))
    return p.expression(formula)


def distribution(p):
    from sympy.stats import Die, E, Normal, P, variance

    if len(p.values) == 1:
        (sides,) = p.values
        p.check(2 <= sides <= 100 and sides.is_Integer)
        p.restrictions.append(f"uniform labels 1 through {sides}")
        rv = Die("X", sides)
    else:
        mean, sigma = p.values
        p.check(sigma > 0)
        rv = Normal("X", mean, sigma)
    if p.action == "expectation":
        value = E(rv)
    elif p.action == "variance":
        value = variance(rv)
    else:
        v = p.options["threshold"]
        value = P(rv > v if p.options["comparison"] == "gt" else rv < v)
        p.check(0 <= value <= 1)
    return p.number(value)
