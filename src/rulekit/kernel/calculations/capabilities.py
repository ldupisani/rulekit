"""Closed, language-independent contracts for scoped symbolic requests.

An operation is selected by a grammar role. Its input types, finite work
limits and mathematical evidence requirements are shared with the Designer.
"""

from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class Capability:
    family: str
    objects: tuple[str, ...]
    result: str
    verification: str
    options: tuple[str, ...] = ()
    budget: int = 36

    def public(self):
        return dict(
            family=self.family,
            objects=list(self.objects),
            result=self.result,
            verification=self.verification,
            options=list(self.options),
            operand_limit=self.budget,
        )


def _contracts():
    def group(family, objects, result, check, actions, options="", budget=36):
        for name in actions.split():
            yield (
                name,
                Capability(
                    family, tuple(objects.split()), result, check, tuple(options.split()), budget
                ),
            )

    yield from group(
        "Functions",
        "function",
        "scalar",
        "substitution in the original domain",
        "value compose",
        "point",
    )
    yield from group(
        "Calculus",
        "function",
        "expression",
        "differentiate or verify a primitive",
        "derivative second integral partial",
        "variable",
    )
    yield from group(
        "Calculus",
        "function",
        "scalar",
        "check bounds and singularities",
        "definite limit",
        "variable lower upper point",
    )
    yield from group(
        "Calculus", "function", "series", "coefficient and remainder order", "taylor", "point order"
    )
    yield from group("Calculus", "function", "points", "stationary roots", "critical")
    yield from group(
        "Algebra",
        "equation",
        "solution set",
        "original equation and exclusions",
        "solve roots rearrange",
        "variable domain sign",
    )
    yield from group("Algebra", "system", "bindings", "substitution in every row", "system")
    yield from group(
        "Algebra", "equation", "verdict", "substitution", "satisfies", "variable point"
    )
    yield from group("Algebra", "function", "integer", "polynomial degree", "degree")
    yield from group(
        "Algebra", "function", "expression", "polynomial identity", "factor expand simplify"
    )
    yield from group(
        "Algebra", "function", "set", "domain and endpoint signs", "inequality", "sign domain"
    )
    yield from group(
        "Assumptions", "assumption", "expression", "refine under local signs", "squareRoot", "sign"
    )
    yield from group(
        "Linear algebra",
        "matrix",
        "scalar",
        "exact matrix reduction",
        "determinant rank",
        budget=36,
    )
    yield from group(
        "Linear algebra", "matrix", "matrix", "two-sided identity", "inverse", budget=36
    )
    yield from group(
        "Linear algebra",
        "matrix",
        "spectrum",
        "characteristic polynomial and multiplicity",
        "eigenvalues",
        budget=16,
    )
    yield from group(
        "Vector calculus", "function", "vector", "ordered partial derivatives", "gradient"
    )
    yield from group("Vector calculus", "field", "expression", "Cartesian components", "divergence")
    yield from group("Vector calculus", "field", "vector", "Cartesian components", "curl")
    yield from group(
        "Geometry", "circle line", "points", "substitute in both loci", "intersections", "side"
    )
    yield from group(
        "Sets", "intervals", "set", "ordered endpoints and inclusivity", "union intersection"
    )
    yield from group(
        "Probability",
        "distribution",
        "scalar",
        "distribution parameters and event",
        "expectation variance probability",
        "comparison threshold",
    )
    yield from group(
        "Logic",
        "propositions implication",
        "verdict",
        "countermodel satisfiability",
        "necessary possible",
    )
    yield from group(
        "Combinatorics",
        "selection",
        "integer",
        "cardinality and mandatory members",
        "combinations",
        "included",
    )
    yield from group(
        "Sequences", "recurrence", "expression", "initial value and recurrence residual", "sequence"
    )
    yield from group(
        "Sequences", "recurrence", "scalar", "nonnegative integer index", "term", "point"
    )
    yield from group(
        "Sequences", "series", "scalar", "index range and convergence", "summation", "lower upper"
    )
    yield from group(
        "Differential equations", "ode", "expression", "ODE residual and initial value", "solution"
    )
    yield from group(
        "Differential equations",
        "ode",
        "scalar",
        "ODE residual and initial value",
        "initialValue",
        "point",
    )
    yield from group(
        "Differential equations",
        "function",
        "verdict",
        "partial differential residual",
        "wave",
        "coefficient",
    )
    yield from group(
        "Functions", "function", "expression", "parameter substitution", "slice", "point"
    )
    yield from group(
        "Transforms",
        "signal",
        "transform",
        "causality and convergence half-plane",
        "laplace convergence",
    )
    yield from group("Control", "transfer", "spectrum", "uncancelled denominator roots", "poles")
    yield from group("Control", "transfer", "scalar", "finite zero-frequency response", "gain")
    yield from group(
        "Mechanics",
        "trajectory",
        "quantity",
        "domain, endpoints and stationary points",
        "maximum",
        "end",
    )
    yield from group(
        "Thermodynamics",
        "gas",
        "quantity",
        "same sample, pressure and amount",
        "heatedVolume",
        "temperature",
    )


CAPABILITIES = MappingProxyType(dict(_contracts()))


MATH_READERS = ("mathematics", "calculus", "algebra")
SPECIALIZATIONS = MappingProxyType({"initialValue": "value", "term": "value", "rearrange": "solve"})


def value_operation(kinds):
    """Select one kind of value supplier. Identity still requires local resolution."""
    for name in ("value", *SPECIALIZATIONS):
        if SPECIALIZATIONS.get(name, name) == "value" and set(CAPABILITIES[name].objects) == kinds:
            return name
    raise ValueError("missing or competing value definitions")


BOUNDS = MappingProxyType({
    "second": "One independent variable and a supported differentiable expression.",
    "integral": "A checked primitive with a free additive constant. Logarithmic branches remain unresolved.",
    "degree": "One nonzero polynomial in at most one variable, through degree 12.",
    "critical": "Real stationary points of polynomials with derivative degree at most two.",
    "limit": "Both one-sided limits must agree at the stated finite point.",
    "taylor": "Elementary functions of one variable about zero, orders 0 through 12.",
    "term": "Geometric recurrence starting at zero with unit steps, integer indices 0 through 100.",
    "initialValue": "First-order homogeneous constant-rate equation with an explicit initial condition.",
    "rearrange": "Linear in the requested variable with a symbolic coefficient and no divisors.",
})


def inventory(grammar):
    """Expose direct, conditional and generated coverage separately from reviews."""
    if not grammar:
        return []
    readers = {}
    forms = {}
    paths = {}
    for production in grammar.productions():
        if production.key not in MATH_READERS:
            continue
        for part in production.sequence:
            if part.startswith("action="):
                actions = [part.split("=")[1]]
            elif part.startswith("action:"):
                actions = grammar.terms[part.partition(":")[2]].values()
            else:
                continue
            for action in actions:
                readers.setdefault(action, set()).add(production.rule_id)
    for family in MATH_READERS:
        for plan in grammar.generation.get(family, ()):
            forms.setdefault(plan.expected_operation, set()).add(plan.form)
            paths.setdefault(plan.expected_operation, []).append(dict(
                reader=plan.question.production.rule_id, form=plan.form,
                generation_path=plan.generation_path, modes=list(plan.modes),
                scope=plan.scope, property=plan.math_property.model_dump() if plan.math_property else None,
            ))
    return [
        dict(
            operation=name,
            **info.public(),
            readers=sorted(readers[SPECIALIZATIONS.get(name, name)]),
            specializes=SPECIALIZATIONS.get(name),
            forms=sorted(forms.get(name, ())),
            paths=paths.get(name, []),
            bounds=BOUNDS.get(name),
        )
        for name, info in sorted(CAPABILITIES.items())
        if SPECIALIZATIONS.get(name, name) in readers
    ]
