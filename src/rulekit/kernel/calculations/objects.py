"""Mathematical values with declaration-local names and ordered parameter lists."""

from dataclasses import dataclass
from fractions import Fraction
import re

from ..formal import Expression, expression, tokens


@dataclass(frozen=True)
class MathObject:
    kind: str
    names: tuple[str, ...]
    trees: tuple[Expression, ...]
    shape: tuple[int, ...] = ()

    def __post_init__(self):
        if self.kind == "matrix" and (
            len(self.shape) != 2
            or any(type(n) is not int or not 1 <= n <= 6 for n in self.shape)
            or self.shape[0] * self.shape[1] != len(self.trees)
            or self.names
        ):
            raise ValueError("matrix shape does not match its entries")
        if (
            not 1 <= len(self.trees) <= 36
            or len(self.names) > 8
            or len(set(self.names)) != len(self.names)
            or any(not re.fullmatch(r"[a-zA-Z]", n) for n in self.names)
        ):
            raise ValueError("invalid mathematical dimensions or repeated parameter")


def number(raw):
    if not re.fullmatch(r"[+-]?\d{1,24}(?:\.\d{1,20})?", raw):
        raise ValueError("expected a finite scalar")
    return Fraction(raw)


def parts(raw):
    """Separate top-level arguments without taking commas from nested expressions."""
    start = 0
    stack = []
    for i, c in enumerate(raw):
        if c in "([{":
            stack.append({"(": ")", "[": "]", "{": "}"}[c])
        elif c in ")]}":
            if not stack or stack.pop() != c:
                raise ValueError("unbalanced mathematical tuple")
        elif c == "," and not stack:
            yield raw[start:i].strip()
            start = i + 1
    if stack:
        raise ValueError("unfinished mathematical tuple")
    yield raw[start:].strip()


def functions(reg):
    return {word: fn for (word,), fn in reg.notation.terms["functionSymbol"].items()}


def tree(raw, names, reg):
    value = expression([m.group() for m in tokens(raw)], names, functions=functions(reg))
    if value.op == "=":
        raise ValueError("expected a value, found an equation")
    return value


def function(fields, reg):
    names = (fields["x"], fields["t"]) if "x" in fields else tuple(parts(fields["variable"]))
    field = fields.get("object") == "field"
    terms = list(parts(fields["expr"])) if field else [fields["expr"]]
    if field and (len(terms) != 3 or len(names) != 3):
        raise ValueError("a Cartesian field requires three ordered coordinates and components")
    return MathObject(
        "field" if field else "function", names, tuple(tree(s, names, reg) for s in terms)
    )


def matrix(raw, reg):
    rows = []
    for row in parts(raw):
        if not row.startswith("[") or not row.endswith("]"):
            raise ValueError("expected matrix rows")
        cells = tuple(tree(v, (), reg) for v in parts(row[1:-1]))
        if not 1 <= len(cells) <= 6 or (rows and len(rows[0]) != len(cells)):
            raise ValueError("matrix rows must have the same bounded width")
        rows.append(cells)
    if not 1 <= len(rows) <= 6:
        raise ValueError("matrix height outside budget")
    return MathObject(
        "matrix", (), tuple(v for row in rows for v in row), (len(rows), len(rows[0]))
    )


def relation(lhs, rhs, variable, reg):
    words = [t.group() for t in tokens(lhs + "=" + rhs)]
    names = tuple(sorted({t for t in words if re.fullmatch("[A-Za-z]", t)}))
    if variable not in names:
        raise ValueError("unknown equation target")
    expr = expression(words, names, functions=functions(reg))
    if expr.op != "=":
        raise ValueError("expected an equation")
    return MathObject("equation", names, (expr,))
