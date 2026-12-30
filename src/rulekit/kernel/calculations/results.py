"""Traceable intermediate values and project-scoped model choices."""

from dataclasses import asdict, dataclass
from fractions import Fraction
from math import isfinite


@dataclass(frozen=True)
class Scalar:
    """An exact expression and a finite presentation value for the same number."""

    exact: str
    approximate: float
    rational: bool

    def __post_init__(self):
        if not isfinite(self.approximate):
            raise ValueError("nonfinite symbolic value")
        if self.rational and float(Fraction(self.exact)) != self.approximate:
            raise ValueError("inconsistent exact and approximate values")

    @classmethod
    def fraction(cls, value):
        return cls(str(value), float(value), True)

    def number(self):
        return Fraction(self.exact) if self.rational else self.approximate


@dataclass(frozen=True)
class Derivation:
    """Evidence belongs to proof steps. This record describes the math alone."""

    equation: str
    target: str
    solutions: tuple[Scalar, ...]
    unit: str = ""
    restrictions: tuple[str, ...] = ()
    model: str = ""
    bindings: tuple[tuple[str, Scalar], ...] = ()
    expression: str = ""
    substitution: str = ""

    def public(self):
        return dict(
            equation=self.equation,
            target=self.target,
            model=self.model,
            solutions=[asdict(s) for s in self.solutions],
            unit=self.unit,
            restrictions=list(self.restrictions),
            bindings={k: asdict(v) for k, v in self.bindings},
            expression=self.expression,
            substitution=self.substitution,
        )

    def steps(self):
        yield "equation", self.equation
        if self.expression:
            yield "symbolic-result", self.expression
        if self.substitution:
            yield "substitute", self.substitution
        for condition in self.restrictions:
            yield "constraint", condition
        for name, value in self.bindings:
            yield "verified", f"{name} = {value.exact}"
        if self.bindings:
            return
        for value in self.solutions:
            yield "verified", f"{self.target} = {value.exact} {self.unit}".strip()


@dataclass(frozen=True)
class Computed:
    value: object
    steps: tuple = ()
    conventions: tuple = ()
    unit: str = ""
    structured: dict | None = None
    symbolic: Derivation | None = None


def conventions(reg, kind, *keys):
    if not reg.notation:
        return ()
    table = reg.notation.conventions.get(kind, {})
    return tuple((table[k].id, table[k].description) for k in dict.fromkeys(keys) if k in table)


def assumptions(ctx, kind, *keys):
    from ..answer import AnswerAssumption

    return tuple(
        AnswerAssumption(key, note, (ctx.question.sentence_index,))
        for key, note in conventions(ctx.reg, kind, *keys)
    )
