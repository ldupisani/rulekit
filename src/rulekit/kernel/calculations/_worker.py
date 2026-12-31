"""Short-lived symbolic worker. Input is a finite JSON tree of primitive operators."""

import json
import math
import operator
import sys


def _limits():
    try:
        import resource
    except ImportError:
        return
    # Even worker startup and systems with no resource module have the
    # parent's wall deadline. Do not increase any inherited hard limit.
    limits = [(resource.RLIMIT_CPU, 4)]
    if sys.platform.startswith("linux"):
        limits.append((resource.RLIMIT_AS, 512 * 1024**2))
    for key, value in limits:
        soft, hard = resource.getrlimit(key)
        bound = min(x for x in (value, soft, hard) if x != resource.RLIM_INFINITY)
        resource.setrlimit(key, (bound, hard))


def check(ok, message="unsupported symbolic problem"):
    if not ok:
        raise ValueError(message)


def build(node, env, denominators):
    if isinstance(node, str):
        return env[node]
    if len(node) == 2:
        return sp.Rational(*node)
    op, lhs, rhs = node
    if op == "call":
        arg = build(rhs, env, denominators)
        return {"sin": sp.sin, "cos": sp.cos, "exp": sp.exp}[lhs](arg)
    a, b = build(lhs, env, denominators), build(rhs, env, denominators)
    if op == "/":
        check(b != 0, "division by zero")
        denominators.append(b)
    if op == "^":
        check(b.is_Integer and 0 <= b <= 12, "unsupported exponent")
        check(a != 0 or b != 0, "indeterminate power")
        if b == 0 and a.free_symbols:
            denominators.append(a)
    if op == "=":
        return a, b
    value = {
        "+": operator.add,
        "-": operator.sub,
        "*": operator.mul,
        "/": operator.truediv,
        "^": operator.pow,
    }[op](a, b)
    check(value.is_finite is not False)
    for q in value.atoms(sp.Rational):
        check(
            max(int(q.p).bit_length(), int(q.q).bit_length()) <= 512, "coefficient exceeds budget"
        )
    return value


def scalar(value):
    check(value.is_real is True and value.is_finite is True and not value.free_symbols)
    number = float(value) if value.is_Rational else float(value.evalf(18))
    check(math.isfinite(number) and (number or value == 0), "unrepresentable approximation")
    return dict(exact=str(value), approximate=number, rational=bool(value.is_Rational))


def solve_one(equation, target, divisors, opts, *, curve=None):
    check(isinstance(equation, tuple) and target is not None)
    left, right = equation
    if opts.get("polynomial"):
        check(
            left.is_polynomial(target) and not any(d.free_symbols for d in divisors),
            "expected a polynomial relationship",
        )
    residual = left - right
    if curve is not None and not residual.free_symbols:
        check(residual.is_zero is False, "every point is stationary")
        return dict(points=[], equation=f"{left} = {right}")
    check(residual.free_symbols == {target}, "target is missing or underdetermined")
    numerator = sp.together(residual).as_numer_denom()[0]
    check(1 <= sp.degree(numerator, target) <= 2, "expected a linear or quadratic equation")
    solutions = sp.solveset(numerator, target, domain=sp.S.Reals)
    if curve is not None and solutions == sp.S.EmptySet:
        return dict(points=[], equation=f"{left} = {right}")
    check(isinstance(solutions, sp.FiniteSet), "no complete finite real solution")
    accepted = []
    rejected = []
    direction, order = opts.get("direction"), opts.get("order")
    check(direction in (None, "increasing", "decreasing") and order in (None, "first", "last"))
    lower = sp.Rational(*opts["after"]) if "after" in opts else None
    if direction:
        check(not right.free_symbols and left.is_polynomial(target))
        rate = sp.diff(left, target)
    for root in solutions:
        subs = {target: root}
        if any(d.subs(subs).is_zero is True for d in divisors):
            rejected.append(f"{root} makes a denominator zero")
            continue
        check(all(d.subs(subs).is_zero is False for d in divisors), "unverified denominator")
        check((left.subs(subs) - right.subs(subs)).is_zero is True, "unverified solution")
        domain = opts.get("domain", "real")
        check(domain in ("positive", "nonnegative", "real"))
        if domain != "real":
            valid = root.is_positive if domain == "positive" else root.is_nonnegative
            check(valid is not None, "undetermined domain")
            if not valid:
                rejected.append(f"{root} outside {domain} domain")
                continue
        if lower is not None and not root > lower:
            rejected.append(f"{root} is not after {lower}")
            continue
        if direction:
            slope = rate.subs(subs)
            valid = slope.is_positive if direction == "increasing" else slope.is_negative
            check(valid is not None)
            if not valid:
                rejected.append(f"{root} has slope {slope}")
                continue
        accepted.append(root)
    check(accepted, "no admissible real solution")
    accepted.sort()
    if order and len(accepted) > 1:
        rejected.append(f"{accepted[-1 if order == 'first' else 0]} is not {order}")
        accepted = [accepted[0 if order == "first" else -1]]
    if curve is not None:
        return dict(
            points=[dict(x=scalar(x), y=scalar(curve.eval(x))) for x in accepted],
            equation=f"{left} = {right}",
        )
    return dict(
        roots=[scalar(x) for x in accepted],
        equation=f"{left} = {right}",
        exclusions=[str(d) for d in divisors],
        rejected=rejected,
    )


def simultaneous(expressions, env, divisors):
    variables = tuple(env.values())
    check(len(variables) == len(expressions) and all(isinstance(e, tuple) for e in expressions))
    check(not any(d.free_symbols for d in divisors), "variable divisor in linear system")
    residuals = [lhs - rhs for lhs, rhs in expressions]
    check(all(sp.Poly(r, *variables).total_degree() <= 1 for r in residuals), "nonlinear system")
    solutions = sp.linsolve(residuals, variables)
    check(isinstance(solutions, sp.FiniteSet) and len(solutions) == 1, "inconsistent system")
    (row,) = solutions
    check(all(x.is_Rational for x in row), "underdetermined system")
    subs = dict(zip(variables, row, strict=True))
    check(all(r.subs(subs).is_zero is True for r in residuals), "unverified solution")
    return dict(bindings={str(k): scalar(v) for k, v in subs.items()})


def transform(operation, value, variable, divisors):
    check(variable is not None and not isinstance(value, tuple))
    check(not any(d.free_symbols for d in divisors), "variable divisor in polynomial")
    check(value.free_symbols <= {variable} and value.is_polynomial(variable))
    polynomial = sp.Poly(value, variable, domain=sp.QQ)
    check(polynomial.degree() <= 12)
    if operation == "integral":
        result = polynomial.integrate()
        check(result.diff() == polynomial, "unverified antiderivative")
    else:
        result = polynomial.diff()
        if operation == "second":
            result = result.diff()
    if operation == "critical":
        return solve_one((result.as_expr(), sp.S.Zero), variable, divisors, {}, curve=polynomial)
    return dict(coefficients={str(i): str(c) for (i,), c in result.terms() if c})


def execute(operation, trees, symbols, target, bindings, options):
    if operation == "mathematics":
        from _math_worker import evaluate

        return evaluate(trees, symbols, options, build, scalar, check)
    env = {k: sp.Symbol(k, real=True) for k in symbols}
    env.update({k: sp.Rational(*v) for k, v in bindings.items()})
    divisors = []
    expressions = [build(t, env, divisors) for t in trees]
    variable = env.get(target)
    if operation == "solve" and len(trees) == 1:
        result = solve_one(expressions[0], variable, divisors, options)
        if options.get("isolate"):
            # Only declared models request an additional symbolic rearrangement.
            # Check it against the complete, independently verified numeric set.
            check(set(bindings) == set(symbols) - {target} and len(result["roots"]) == 1)
            domains = options["isolate"]
            check(all(d in ("positive", "nonnegative", "real") for d in domains.values()))
            formal = {k: sp.Symbol(k, **{domains.get(k, "positive"): True}) for k in symbols}
            left, right = build(trees[0], formal, [])
            candidates = sp.solve(left - right, formal[target])
            matches = []
            for candidate in candidates:
                value = candidate.subs({formal[k]: env[k] for k in bindings})
                if (
                    value.is_finite is True
                    and value.is_real is True
                    and scalar(value) == result["roots"][0]
                ):
                    matches.append(candidate)
            if len(matches) > 1 and domains[target] == "nonnegative":
                # The two branches can coincide at the boundary (zero).
                matches = [m for m in matches if m.is_nonnegative is True]
            check(len(matches) == 1, "no unique verified rearrangement")
            result["isolated"] = f"{target} = {matches[0]}"
        return result
    if operation in ("derivative", "second", "integral", "critical") and len(trees) == 1:
        return transform(operation, expressions[0], variable, divisors)
    if operation == "system" and not bindings:
        return simultaneous(expressions, env, divisors)
    raise ValueError("unknown symbolic operation")


if __name__ == "__main__":
    _limits()
    import sympy as sp
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))

    try:
        result = json.dumps(execute(**json.loads(sys.stdin.buffer.read(12289))), allow_nan=False)
        check(len(result) <= 16384, "result exceeds budget")
    except ValueError as exc:
        result = json.dumps({"error": str(exc)[:160]})
    except Exception:
        result = json.dumps({"error": "symbolic result could not be verified"})
    print(result)
