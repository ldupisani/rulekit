"""Finite propositional evaluation, isolated from discourse truth."""

from itertools import product

from ...data.notation import TOKEN
from .values import require


def parse(ctx, text):
    terms = ctx.reg.notation.terms
    symbols = {**terms["binaryLogic"], **terms["unaryLogic"], **terms["truth"]}
    words = TOKEN.findall(text)
    require(0 < len(words) <= 64)
    tokens = [symbols.get((word.casefold(),), word) for word in words]
    names = set()
    precedence = {"implies": 1, "or": 2, "xor": 3, "and": 4}

    def expression(level=0):
        require(tokens)
        op = tokens.pop(0)
        if op == "(":
            node = expression()
            require(tokens and tokens.pop(0) == ")")
        elif op == "negate":
            node = (op, expression(5))
        elif op == "condition":
            left = expression(2)
            require(tokens and tokens.pop(0) == "implies")
            node = ("implies", left, expression())
        elif op in ("yes", "no"):
            node = op
        else:
            require(len(op) == 1 and op.isalpha())
            names.add(op)
            node = op
        while tokens and precedence.get(tokens[0], -1) >= level:
            op = tokens.pop(0)
            node = (op, node, expression(precedence[op] + 1))
        return node

    node = expression()
    require(not tokens and len(names) <= 10)
    return node, sorted(names)


def apply(node, env):
    if isinstance(node, str):
        return node == "yes" if node in ("yes", "no") else env[node]
    a = apply(node[1], env)
    if node[0] == "negate":
        return not a
    b = apply(node[2], env)
    return {"and": a and b, "or": a or b, "xor": a != b, "implies": not a or b}[node[0]]


def render(node):
    if isinstance(node, str):
        return node
    if node[0] == "negate":
        return "¬" + render(node[1])
    symbol = {"and": "∧", "or": "∨", "xor": "⊕", "implies": "→"}[node[0]]
    return f"({render(node[1])} {symbol} {render(node[2])})"


def logic(ctx, d):
    op = d["action"]
    if op == "literal":
        return apply((d["operator"], d["a"], d["b"]), {})
    if op == "lookup":
        return d["truth_" + d["ref"]] == "yes"
    node, names = parse(ctx, d.get("quoted") or d["proposition"])
    if op == "evaluate":
        if "left" in d:
            require(d["left"] != d["right"] and {d["left"], d["right"]} == set(names))
            env = {d["left"]: d["a"] == "yes", d["right"]: d["b"] == "yes"}
        else:
            env = {key: d["truth_" + key] == "yes" for key in names}
        return apply(node, env)
    if op == "negation":
        return render(("negate", node))
    if op in ("contra", "converse"):
        require(isinstance(node, tuple) and node[0] == "implies")
        left, right = node[2], node[1]
        if op == "contra":
            left, right = ("negate", left), ("negate", right)
        return render(("implies", left, right))
    outcomes = {
        apply(node, dict(zip(names, values)))
        for values in product((False, True), repeat=len(names))
    }
    return {
        "tautology": outcomes == {True},
        "contradiction": outcomes == {False},
        "satisfiable": True in outcomes,
    }[op]
