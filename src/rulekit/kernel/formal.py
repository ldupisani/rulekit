"""Bounded mathematical surfaces and expressions. No evaluation of input code.

A token keeps the interval in the original sentence. The mathematical alphabet
is separate from the pack's unit symbols, material names and formula bindings.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import re

from ..data.notation import TOKEN

_SUB = "₀₁₂₃₄₅₆₇₈₉"
_SUP = "⁰¹²³⁴⁵⁶⁷⁸⁹"
_DIGITS = "0123456789"
_SPECIAL = re.compile(
    r"\\mathrm\{\s*(?:\\?~)?\s*([A-Za-z]+)\s*\}|\\(?:,|;|!| |quad\b)|\\?~"
    r"|\^\{\\circ\}|\\(?:times|cdot)\b|\\frac\b"
    r"|\\?_(?:\{(\d{1,3})\}|(\d))|\^\{([+-]?\d{1,3})\}"
    r"|[" + _SUB + r"]+|[" + _SUP + r"]+|[·×−]"
)
_MARKUP = re.compile(r"\\[a-zA-Z]|[=_^°" + _SUB + _SUP + "]")
_SEGMENT = re.compile(
    r"""'[^'\n]*'|"[^"\n]*"|\$((?=[^$\n]*(?:""" + _MARKUP.pattern +
    r"))[^$\n]+|\d+(?:\.\d+)?)\$"
)


@dataclass(frozen=True)
class Token:
    value: str
    left: int
    right: int
    math: bool = False

    def group(self):
        return self.value

    def start(self):
        return self.left

    def end(self):
        return self.right


def _surface(raw, offset, latex):
    """Transcribe markup, retaining a per-character origin for merged symbols."""
    parts, origins = [], []

    def add(text, a, b):
        parts.append(text)
        origins.extend([(offset + a, offset + b)] * len(text))

    pos = 0
    for m in _SPECIAL.finditer(raw):
        if not latex and m.group().startswith(("\\", "_", "~")):
            continue
        for i in range(pos, m.start()):
            add(raw[i], i, i + 1)
        marker = m.group()
        if m[1]:
            # Adjacent elements with subscripts belong to the same formula.
            if parts and parts[-1].isspace() and re.fullmatch("[A-Z][a-z]?", m[1]):
                i = len(parts) - 1
                while i >= 0 and parts[i].isspace():
                    i -= 1
                element = i - 1 if i >= 0 and parts[i].isdigit() else i
                if (element >= 0 and re.fullmatch("[A-Z][a-z]?", parts[element])
                        and (element < i or re.match(r"\\?_", raw[m.end():]))):
                    while len(parts) > i + 1:
                        del origins[-len(parts.pop()):]
            value = m[1]
        elif m[2] or m[3] or marker[0] in _SUB:
            if not parts or not parts[-1].isalpha():
                raise ValueError("subscript requires a preceding symbol")
            value = m[2] or m[3] or marker.translate(str.maketrans(_SUB, _DIGITS))
        elif m[4]:
            value = "^" + m[4]
        elif marker[0] in _SUP:
            value = "^" + marker.translate(str.maketrans(_SUP, _DIGITS))
        elif marker == r"^{\circ}":
            value = "°"
        elif marker in ("×", "·", r"\times", r"\cdot"):
            value = "*"
        elif marker == "−":
            value = "-"
        elif marker == r"\frac":
            value = "÷"
        else:
            value = " "
        add(value, m.start(), m.end())
        pos = m.end()
    for i in range(pos, len(raw)):
        add(raw[i], i, i + 1)
    text = "".join(parts)
    if latex and ("\\" in text or "_" in text or "~" in text):
        raise ValueError("unsupported mathematical command")
    return [Token(t.group(), origins[t.start()][0], origins[t.end()-1][1], latex)
            for t in TOKEN.finditer(text)]


def tokens(text):
    """Leave ordinary vocabulary, quoted operands and monetary amounts intact."""
    if not _MARKUP.search(text) and not any(c in text for c in "·×−$"):
        return list(TOKEN.finditer(text))
    result = []
    cursor = 0
    for m in _SEGMENT.finditer(text):
        result.extend(_surface(text[cursor:m.start()], cursor, False))
        if m[1]:
            group = _surface(m[1], m.start(1), True)
            if not group:
                raise ValueError("empty math span")
            first = group[0]
            group[0] = Token(first.value, m.start(), first.right, True)
            last = group[-1]
            group[-1] = Token(last.value, last.left, m.end(), True)
            result.extend(group)
        else:
            result.append(Token(m.group(), m.start(), m.end()))
        cursor = m.end()
    result.extend(_surface(text[cursor:], cursor, False))
    return result


@dataclass(frozen=True)
class Expression:
    op: str
    children: tuple[Expression, ...] = ()

    def monomial(self, variables):
        """Return exact coefficient and signed powers for a product or ratio."""
        if not self.children:
            if self.op in variables:
                return Fraction(1), {self.op: 1}
            return Fraction(self.op), {}
        left, right = self.children
        a, terms = left.monomial(variables)
        b, other = right.monomial(variables)
        if self.op == "^":
            if other or b.denominator != 1 or abs(b) > 12:
                raise ValueError("unsupported exponent")
            if a.numerator.bit_length() + a.denominator.bit_length() > 256:
                raise ValueError("large coefficient")
            return a ** int(b), {k: n * int(b) for k, n in terms.items()}
        if self.op not in ("*", "/", "="):
            raise ValueError("expected a multiplicative relationship")
        sign = 1 if self.op == "*" else -1
        for k, v in other.items():
            if k in terms and self.op == "=":
                raise ValueError("variable on both sides")
            terms[k] = terms.get(k, 0) + sign * v
        return (a * b if sign == 1 else a / b), terms


def expression(words, variables=(), *, functions=None):
    """Parse one complete expression. Juxtaposition is limited to known variables."""
    functions = functions or {}
    seq = []
    for w in words:
        if w not in functions and w.isalpha() and len(w) > 1 and all(c in variables for c in w):
            seq.extend(w)
        else:
            seq.append(w)
    if not 0 < len(seq) <= 64 or any(len(w) > 32 for w in seq):
        raise ValueError("expression size")
    pos = 0

    def peek():
        return seq[pos] if pos < len(seq) else None

    def take():
        nonlocal pos
        if peek() is None:
            raise ValueError("incomplete expression")
        pos += 1
        return seq[pos-1]

    def primary():
        w = take()
        if w in functions:
            if peek() not in ("(", "{"):
                raise ValueError("a function requires a delimited argument")
            return Expression(functions[w], (primary(),))
        if w in ("(", "{"):
            child = parse(1)
            if take() != (")" if w == "(" else "}"):
                raise ValueError("unbalanced expression")
            return child
        if w == "÷":
            if peek() != "{":
                raise ValueError("missing numerator")
            numerator = primary()
            if peek() != "{":
                raise ValueError("missing denominator")
            return Expression("/", (numerator, primary()))
        if w in ("+", "-"):
            return Expression("*", (Expression(w + "1"), parse(4)))
        if w in variables or re.fullmatch(r"\d+(?:\.\d+)?", w):
            return Expression(w)
        raise ValueError("unbound symbol")

    def parse(minimum):
        left = primary()
        while peek():
            implicit = peek() in variables or peek() in functions or peek() == "("
            op = "*" if implicit else peek()
            precedence = {"=": 0, "+": 1, "-": 1, "*": 2, "/": 2, "^": 4}.get(op, -1)
            if precedence < minimum:
                break
            if not implicit:
                take()
            if op == "=" and left.op == "=":
                raise ValueError("chained relation")
            right = parse(precedence + (op != "^"))
            left = Expression(op, (left, right))
        return left

    result = parse(0)
    if peek():
        raise ValueError("unconsumed expression")
    return result
