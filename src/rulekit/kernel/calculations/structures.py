"""Operations over explicitly finite groups and spaces."""

from itertools import combinations
from math import gcd, factorial

from .finite import parse_set, show, collection
from .results import Computed
from .values import require


def topology(ctx, d):
    def named(key):
        return parse_set(d["set_" + d[key]])

    space = parse_set(d["carrier"]) if "carrier" in d else named("universe")
    opens = parse_set(d["opens"]) if "opens" in d else named("family")
    require(len(space) <= 16 and len(opens) <= 64, "finite topology bound")
    # Pairwise closure suffices on a finite carrier.
    valid = (
        frozenset() in opens
        and space in opens
        and all(isinstance(s, frozenset) and s <= space for s in opens)
        and all((a | b) in opens and (a & b) in opens for a, b in combinations(opens, 2))
    )
    if d["action"] == "test":
        return valid
    require(valid, "the given family is not a topology on this space")
    s = parse_set(d["set"]) if "set" in d else named("ref")
    require(s <= space)

    def interior(a):
        return frozenset().union(*(u for u in opens if u <= a))

    exterior = interior(space - s)
    return {
        "open": s in opens,
        "dense": not exterior,
        "closure": collection(space - exterior),
        "interior": collection(interior(s)),
        "exterior": collection(exterior),
    }[d["action"]]


def groups(ctx, d):
    action = d["action"]
    if "groupRef" in d:
        require(d["label"] == d["groupRef"])
    if "cycle" in d:
        require(action in ("size", "image", "cycle"))
        xs = [int(v) for v in d["cycle"].split(",")]
        require(len(xs) == len(set(xs)) and len(xs) <= 48)
        if action == "image":
            return xs[(xs.index(int(d["element"])) + 1) % len(xs)]
        return Computed(
            len(xs),
            conventions=()
            if "notation" in d
            else (("cycle-notation", "Read the ordered symbols as a single cycle."),),
        )
    symbol, size = d["group"].split("_")
    structure = ctx.reg.notation.terms["groupSymbol"][(symbol.lower(),)]
    require(d.get("structure", structure) == structure)
    n = int(size)
    require(1 <= n <= 128)
    if structure == "symmetric":
        require(action in ("size", "abelian"))
        return n <= 2 if action == "abelian" else factorial(n)
    if structure == "dihedral":
        require(n >= 3 and int(d.get("sides", n)) == n and action in ("size", "abelian"))
        if action == "abelian":
            return False
        return Computed(
            2 * n,
            conventions=()
            if "sides" in d
            else (
                (
                    "polygon-symmetries",
                    "The index denotes the number of sides of the regular polygon.",
                ),
            ),
        )
    policy = (
        () if "structure" in d else (("additive-group", "Use addition modulo the group size."),)
    )
    if action == "abelian":
        return True
    if action == "size":
        return n
    if action == "generators":
        return Computed(show(frozenset(k for k in range(n) if gcd(k, n) == 1)), conventions=policy)
    k = int(d["element"])
    values = {
        "inverse": (-k) % n,
        "order": n // gcd(k, n),
        "subgroup": show(frozenset(range(0, n, gcd(k, n)))),
    }
    return Computed(values[action], conventions=policy)
