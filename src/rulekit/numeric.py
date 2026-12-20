"""Carry a proven rational alongside the numeric interface used by facts and JSON."""
from __future__ import annotations

from fractions import Fraction


class ExactNumber(float):
    """The float is for legacy callers and display. Arithmetic uses the ratio.

    Construct from source spelling or rational arithmetic only. Never infer a
    denominator from an approximate result (e.g. a trigonometric function).
    """

    __slots__ = ("ratio",)
    ratio: Fraction

    def __new__(cls, ratio: Fraction | int):
        if isinstance(ratio, int):
            ratio = Fraction(ratio)
        if not isinstance(ratio, Fraction):
            raise TypeError("exact values require a rational source")
        obj = super().__new__(cls, ratio)
        obj.ratio = ratio
        return obj

    def __reduce__(self):
        return type(self), (self.ratio,)

    def is_integer(self):
        return self.ratio.denominator == 1

    def __round__(self, ndigits=None):
        if ndigits is None:
            return round(self.ratio)
        return ExactNumber(round(self.ratio, ndigits))

    def __neg__(self):
        return ExactNumber(-self.ratio)

    def __pos__(self):
        return self

    def __abs__(self):
        return ExactNumber(abs(self.ratio))


def rational(value: float) -> Fraction | None:
    """Counts and exact literals can participate in exact operations."""
    if isinstance(value, ExactNumber):
        return value.ratio
    if isinstance(value, int) or (value.is_integer() and abs(value) < 2**53):
        return Fraction(value)
    return None


def magnitude(value: float) -> Fraction | float:
    """Compare against bounds using the original rational when available."""
    return value.ratio if isinstance(value, ExactNumber) else value


def exact_value(value: object) -> str | None:
    if isinstance(value, ExactNumber):
        return str(value.ratio)
    return None


def scaled_fraction(count: float, unit: float) -> float:
    """Combine a stated count with its declared fractional unit."""
    numerator, multiplier = rational(count), rational(unit)
    if numerator is None or multiplier is None:
        return count * unit
    return ExactNumber(numerator * multiplier)


def whole_product(left: float | None, right: float | None) -> bool:
    if left is None or right is None:
        return False
    a, b = rational(left), rational(right)
    if a is not None and b is not None:
        return (a * b).denominator == 1
    return float(left * right).is_integer()


def whole_partition(total: float | None, *shares: float | None) -> bool:
    """Can successive shares of the shrinking pool be assigned without splitting a member?"""
    if total is None or total < 0 or not whole_product(total, 1):
        return False
    remaining = int(total)
    for share in shares:
        if share is None or not 0 <= magnitude(share) <= 1 or not whole_product(remaining, share):
            return False
        remaining -= int(remaining * magnitude(share))
    return True


def subset_counts(total: float | None, subset: float | None) -> bool:
    """A discrete subset cannot be larger than its own source population."""
    return (isinstance(total, (int, float)) and isinstance(subset, (int, float))
            and float(total).is_integer() and float(subset).is_integer()
            and 0 <= subset <= total)
