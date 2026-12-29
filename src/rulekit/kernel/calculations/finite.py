"""Finite carriers and probability spaces with bounded enumeration."""

from __future__ import annotations

from collections import Counter
from fractions import Fraction as F
from itertools import combinations, product
from math import gcd

from ...data.notation import TOKEN
from .values import require
from .results import Computed


def parse_set(raw):
    tokens = TOKEN.findall(raw)
    require(len(tokens) <= 96)

    def parse():
        require(tokens)
        x = tokens.pop(0)
        if x == "∅":
            return frozenset()
        if x != "{":
            require(x.isdigit() or (x.isalpha() and len(x) == 1))
            return str(int(x)) if x.isdigit() else x
        members = []
        while tokens and tokens[0] != "}":
            if members:
                require(tokens.pop(0) == ",")
            members.append(parse())
        require(tokens and tokens.pop(0) == "}")
        return frozenset(members)

    result = parse()
    require(not tokens and isinstance(result, frozenset))
    return result


def show(x):
    if isinstance(x, frozenset):
        return "{" + ", ".join(sorted(map(show, x))) + "}" if x else "∅"
    if isinstance(x, tuple):
        return "(" + ", ".join(map(show, x)) + ")"
    return str(x)


def collection(value):
    def record(node):
        if isinstance(node, frozenset):
            return {"kind": "set", "members": [record(x) for x in sorted(node, key=show)]}
        if isinstance(node, tuple):
            return {"kind": "tuple", "items": [record(x) for x in node]}
        return node

    return Computed(show(value), structured=record(value))


def powerset(s):
    require(len(s) <= 8, "power set exceeds the rendering bound")
    return frozenset(frozenset(a) for i in range(len(s) + 1) for a in combinations(s, i))


def sets(ctx, d):
    def get(field, ref):
        return parse_set(d[field] if field in d else d["set_" + d[ref]])

    a = get("set", "ref")
    op = d["action"]
    if op == "size":
        return len(a)
    if op == "member":
        return str(int(d["x"])) in a
    if op == "powerset":
        return collection(powerset(a))
    b = get("other", "second")
    if op == "subset":
        return a < b
    require(len(a) * len(b) <= 256)
    return collection(frozenset(product(a, b)))


def overlap(ctx, d):
    action = d["action"]
    if "a" in d:
        a, b = int(d["a"]), int(d["b"])
        require(d["first"] != d["second"])
    else:
        names = {k[6:] for k in d if k.startswith("class_")}
        require(len(names) == 2 and d["first"] in names)
        (second,) = names - {d["first"]}
        require(d.get("second", second) == second)
        a, b = int(d["class_" + d["first"]]), int(d["class_" + second])
    common = int(d["intersection"])
    require(0 <= common <= min(a, b))
    count = a + b - common
    require("size" not in d or count <= int(d["size"]))
    if action == "only":
        return a - common
    return count if action == "union" else int(d["size"]) - count


def probability(ctx, d):
    op = d["action"]
    if op in ("complement", "event"):
        p = F(d["percent"])
        require(0 <= p <= 100)
        return Computed(100 - p if op == "complement" else p, unit="%")
    if op in ("one", "same"):
        if ctx.premises:
            require("trials" in d and "independent" in d and "low" not in d)
        return Computed(
            F(2 if op == "one" else 1, 4),
            conventions=()
            if ctx.premises
            else (("fair-independent", "Assume independent flips of a fair coin."),),
        )
    if ctx.premises:
        require("low" in d and ("trials" in d) == (op == "sum"))
    lo, hi = int(d.get("low", 1)), int(d.get("high", 6))
    require(hi - lo == 5)
    choices = (
        ()
        if ctx.premises
        else (
            (
                "standard-die",
                "Use six equally likely faces numbered 1 through 6, with independent rolls.",
            ),
        )
    )
    if op == "expect":
        return Computed(F(lo + hi, 2), conventions=choices)
    outcomes = range(lo, hi + 1)
    if op == "sum":
        count = sum(x + y == int(d["total"]) for x, y in product(outcomes, repeat=2))
        return Computed(F(count, 36), conventions=choices)
    return Computed(
        F(3 if op == "even" else int(int(d["face"]) in outcomes), 6), conventions=choices
    )


def frequency(ctx, d):
    action = d["action"]
    if action in ("fraction", "rest"):
        count, total = int(d["count"]), int(d["total"])
        require(total > 0 and 0 <= count <= total)
        return total - count if action == "rest" else F(count, total)
    if action in ("equilibrium", "complement"):
        if "model" not in d:
            require("equilibrium" in d and "alleles" in d)
        p = F(d["p"])
        require(0 <= p <= 1)
        q = 1 - p
        if action == "complement":
            return q
        return Computed(
            f"AA = {p * p}, Aa = {2 * p * q}, aa = {q * q}",
            conventions=()
            if "alleles" in d
            else (("biallelic", "Use two alleles under the stated equilibrium model."),),
        )
    a = d["parent"]
    b = d.get("mate", a)
    require(len(a) == len(b) == 2 and len(set((a + b).lower())) == 1)
    if ctx.premises:
        require("independent" in d)
    counts = Counter("".join(sorted(pair)) for pair in product(a, b))
    if action == "child":
        require(len(d["child"]) == 2 and d["child"].lower() == a.lower())
        return F(counts["".join(sorted(d["child"]))], 4)
    divisor = gcd(*counts.values())
    return Computed(
        " : ".join(f"{counts[k] // divisor} {k}" for k in sorted(counts)),
        conventions=()
        if ctx.premises
        else (
            (
                "genotype-ratio",
                "Expected genotype ratio with independent, equally likely contributions at one locus.",
            ),
        ),
    )
