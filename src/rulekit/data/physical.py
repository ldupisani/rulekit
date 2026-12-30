"""Compile scoped physical relationships over canonical dimensions."""

from dataclasses import dataclass
from fractions import Fraction

from .notation import TOKEN
from .schemas import PhysicalRelation
from ..kernel.formal import Expression, expression


@dataclass(frozen=True)
class Relationship:
    definition: PhysicalRelation
    powers: dict[str, int]
    factor: Fraction
    tree: Expression

    def recognizes(self, words):
        equation = expression(words, self.powers)
        if equation.op != "=":
            return False
        factor, powers = equation.monomial(self.powers)
        return (factor == self.factor and powers == self.powers) or (
            factor * self.factor == 1 and powers == {k: -v for k, v in self.powers.items()}
        )


def scientific_terms(physics, chemistry, affine, terms, symbols):
    units, models, phases = {}, {}, {}
    ordinary = set(terms)

    def add(group, form, value, exact):
        if group in ordinary:
            raise ValueError(f"reserved scientific atom {group}")
        # Keep case-distinct symbols in separate entries in the common
        # output table even when their dimensions differ.
        key = tuple(TOKEN.findall(form if exact else form.casefold()))
        if not key or terms.setdefault(group, {}).setdefault(key, value) != value:
            raise ValueError(f"ambiguous physical spelling {form!r}")
        if exact:
            symbols.setdefault((group, key), set()).add(tuple(TOKEN.findall(form)))

    for doc in chemistry:
        for code, name in doc.phases.items():
            if not code.isalpha() or phases.setdefault(code, name) != name:
                raise ValueError(f"invalid phase {code!r}")
            add("phase", code, name, True)
    for doc in physics:
        for key, unit in doc.physical_units.items():
            if key in units or Fraction(unit.scale) <= 0:
                raise ValueError(f"invalid unit {key}")
            if unit.affine_to and (
                (key, unit.affine_to) not in affine or unit.scale != "1" or unit.power != 1
            ):
                raise ValueError(f"missing or compound affine scale {key}")
            units[key] = unit
            for group in ("unit." + unit.dimension, "physicalUnit"):
                for symbol in unit.symbols:
                    spelling = symbol if unit.power == 1 else f"{symbol}^{unit.power}"
                    add(group, spelling, key, True)
                for name in unit.names:
                    add(group, name, key, False)
    for doc in physics:
        for key, definition in doc.relations.items():
            variables = definition.variables
            names = variables.keys() | definition.constants.keys()
            if (
                key in models
                or (definition.phase is not None and definition.phase not in phases.values())
                or (definition.domains.keys() - definition.units.keys())
                or len(names) > 8
                or variables.keys() & definition.constants.keys()
                or set(variables.values()) != definition.units.keys()
                or len(variables) != len(definition.units)
                or any(len(v) != 1 or not v.isalpha() for v in names)
                or any(Fraction(c) <= 0 for c in definition.constants.values())
            ):
                raise ValueError(f"invalid physical model {key}")
            for dim, name in definition.units.items():
                if (
                    name not in units
                    or units[name].dimension != dim
                    or units[name].affine_to
                    or Fraction(units[name].scale) != 1
                ):
                    raise ValueError(f"{key} needs a canonical {dim} unit")
            equation = expression(TOKEN.findall(definition.equation), names)
            factor, powers = equation.monomial(names)
            if (
                equation.op != "="
                or factor <= 0
                or powers.keys() != names
                or any(abs(v) not in (1, 2) for v in powers.values())
            ):
                raise ValueError(f"{key} requires a bounded monomial equation")
            models[key] = Relationship(definition, powers, factor, equation)
    return units, models
