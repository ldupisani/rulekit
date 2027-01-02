"""Bounded forward and inverse affine recurrences."""

from math import isfinite

from .evaluate import EvaluationError, evaluate


MAX_TERMS = 1000


def affine_terms_from_first(first, count, factor, offset, log):
    """Bounded forward counterpart of the inverse affine sequence calculation."""
    if (
        not isinstance(count, int)
        or not 1 <= count <= MAX_TERMS
        or not all(isfinite(v) for v in (first, factor, offset))
        or first < 0
        or factor <= 0
    ):
        return None
    terms = [first]
    try:
        for _ in range(1, count):
            value = evaluate(
                "previous * factor + offset",
                {"previous": terms[-1], "factor": factor, "offset": offset},
                log,
                source="affine-sequence-term",
            )
            if not isfinite(value) or value < 0:
                return None
            terms.append(value)
    except (ArithmeticError, EvaluationError):
        return None
    return terms


def affine_terms_from_total(total, count, factor, offset, log):
    """Represent each term as a*x+b, sum coefficients, then solve once.

    The same calculation handles growing/shrinking ratios, additive steps,
    and constant sequences. It never creates anonymous Quantity holders.
    """
    if (not isinstance(count, int) or not 1 <= count <= MAX_TERMS
            or not all(isfinite(v) for v in (total, factor, offset))
            or total < 0 or factor <= 0):
        return None
    try:
        coefficients = [(1.0, 0.0)]
        for _ in range(1, count):
            a, b = coefficients[-1]
            a = evaluate(f"{a} * {factor}", {}, log, source="sequence-coefficient")
            b = evaluate(f"{b} * {factor} + {offset}", {}, log, source="sequence-offset")
            if not isfinite(a) or not isfinite(b):
                return None
            coefficients.append((a, b))
        a_sum = evaluate(" + ".join(str(a) for a, _ in coefficients), {}, log,
                         source="sequence-coefficient-sum")
        b_sum = evaluate(" + ".join(str(b) for _, b in coefficients), {}, log,
                         source="sequence-offset-sum")
        first = evaluate(f"({total} - {b_sum}) / {a_sum}", {}, log,
                         source="sequence-first-term")
        terms = [evaluate(f"{a} * {first} + {b}", {}, log,
                          source="sequence-term") for a, b in coefficients]
    except (ArithmeticError, EvaluationError, RecursionError):
        return None
    if any(not isfinite(v) or v < 0 for v in terms):
        return None
    return terms
