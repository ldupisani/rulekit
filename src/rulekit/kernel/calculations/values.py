"""Bounded operations over scalar, lexical and collection values."""

from __future__ import annotations

from fractions import Fraction as F
import math
import re
from .results import Computed
from statistics import geometric_mean
from ..operands import numeric_list


def require(condition, reason="incompatible operands"):
    if not condition:
        raise ValueError(reason)


def text(ctx, d):
    s = d["text"]
    action = d.get("action", d.get("count"))
    if action == "occurrences":
        require(d["needle"])
        return Computed(
            s.count(d["needle"]),
            conventions=(
                ("literal-occurrences", "Count non-overlapping, case-sensitive literal matches."),
            ),
        )
    if action in ("consonant", "vowel"):
        require(s.isascii(), "letter classes require an alphabet")
        vowels = ctx.reg.notation.terms["vowels"]
        count = sum(c.isalpha() and ((c,) in vowels) == (action == "vowel") for c in s.lower())
        return Computed(
            count,
            conventions=(
                (
                    "written-alphabet",
                    "Use written letters and the vowel set "
                    + ", ".join(c for (c,) in vowels)
                    + ".",
                ),
            ),
        )
    if action in ("long", "short", "word"):
        words = re.findall(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", s)
        if action == "word":
            return len(words)
        n = (max if action == "long" else min)(map(len, words))
        tied = list(dict.fromkeys(w for w in words if len(w) == n))
        return Computed(", ".join(tied), structured={"kind": "extrema", "words": tied, "length": n})
    return {
        "reverse": lambda: s[::-1],
        "title": s.title,
        "upper": s.upper,
        "lower": s.lower,
        "palindrome": lambda: s == s[::-1],
        "character": lambda: len(s),
    }[action]()


def sequence(ctx, d):
    from ..consumers.list_statistic import aggregate

    parts = numeric_list(d["sequence"], ctx.reg)
    require(parts)
    nums = [F(v) for v in parts]
    action = d["action"]
    if action == "percentile":
        p = F(d["percentile"])
        require(0 < p <= 100)
        return Computed(
            sorted(nums)[math.ceil(len(nums) * p / 100) - 1],
            conventions=(("nearest-rank", "Use the nearest-rank percentile convention."),),
        )
    if action == "geomean":
        return geometric_mean(nums)
    return aggregate(action, nums)


def relative(ctx, d):
    x, y = F(d["x"]), F(d["y"])
    op = d["action"]
    if op == "delta":
        return y - x
    require(x > 0, "a positive baseline is required")
    diff = (y - x) * 100 / x
    require(
        op == "signed" or (diff >= 0 if op == "gain" else diff <= 0),
        "stated direction conflicts with values",
    )
    return diff if op == "signed" else abs(diff)


def integer(ctx, d):
    require(F(d["x"]).denominator == 1, "an integer is required")
    n = int(F(d["x"]))
    op = d["action"]
    require(abs(n) <= 10**9, "integer search bound")
    if op in ("factorial", "gcd", "lcm"):
        from ..consumers.number_theory import integer_operation

        result = integer_operation(op, n, int(d["y"]) if "y" in d else None)
        require(result is not None)
        return result
    if op in ("even", "odd"):
        return n % 2 == int(op == "odd")
    if op in ("square", "root"):
        if op == "square":
            return n >= 0 and math.isqrt(n) ** 2 == n
        return math.sqrt(n)
    if op == "prime" and n < 2:
        return False
    require(n > 0)
    factors = {}
    for k in range(2, math.isqrt(n) + 1):
        if k * k > n:
            break
        while n % k == 0:
            factors[k] = factors.get(k, 0) + 1
            n //= k
    if n > 1:
        factors[n] = 1
    if op == "prime":
        return sum(factors.values()) == 1
    if op == "divisors":
        return math.prod(c + 1 for c in factors.values())
    require(factors)
    return " × ".join(str(x) if k == 1 else f"{x}^{k}" for x, k in factors.items())


def arrange(ctx, d):
    n = int(d["size"])
    require(0 <= n <= 170)
    action = d["action"]
    if action == "size":
        return n
    if action == "permutation":
        return math.factorial(n)
    k = int(d["pick"])
    require(0 <= k <= n)
    return math.comb(n, k) if action == "select" else n - k


def radix(ctx, d):
    origin = int(d.get("radix", 10))
    require(2 <= origin <= 36 and len(d["digits"]) <= 64)
    n = int(d["digits"], origin)
    if d.get("action") == "source":
        return origin
    base = int(d["base"])
    if base == 10:
        return n
    return format(n, {2: "b", 8: "o", 16: "X"}[base])


def rational(ctx, d):
    if "parts" in d:
        require(d["action"] in ("reduce", "part"))
        x, y = map(int, d["parts"].split(":"))
        v = F(x, y)
        return F(x, x + y) if d["action"] == "part" else f"{v.numerator}:{v.denominator}"
    require(d["action"] in ("decimal", "denominator"))
    v = F(int(d["x"]), int(d["y"]))
    return int(d["y"]) if d["action"] == "denominator" else v


def expression(ctx, d):
    a = F(d["symbol_" + d["left"]])
    if d["action"] == "lookup":
        return a
    b = F(d["symbol_" + d["right"]])
    if d["action"] == "power":
        require(b.denominator == 1 and abs(b) <= 64)
        return a ** int(b)
    return {
        "sum": lambda: a + b,
        "difference": lambda: a - b,
        "product": lambda: a * b,
        "quotient": lambda: a / b,
    }[d["action"]]()


OPERATIONS = {
    "text": text,
    "statistics": sequence,
    "relative": relative,
    "integer": integer,
    "arrange": arrange,
    "radix": radix,
    "rational": rational,
    "expression": expression,
}
