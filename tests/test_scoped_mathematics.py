"""Synthetic operation contracts. Expected values never come from the worker."""

from fractions import Fraction
from math import exp, sqrt

import pytest

from rulekit.data.project import load_project
from rulekit.generation.calculations import ask_availability
from rulekit.kernel.calculations import adapter, objects
from rulekit.kernel.calculations.capabilities import CAPABILITIES, inventory
from rulekit.kernel.engine import solve
from rulekit.kernel.formal import Expression


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


@pytest.fixture(scope="module")
def reg(project):
    return project.registry


def answer(reg, text):
    result = solve(text, reg, retain_ask=True)
    assert result.answer.committed, (text, result.answer.reason)
    assert result.answer.proof and not result.deficiencies()
    return result.answer


def test_catalogue_covers_the_active_language_and_designer_forms(project):
    grammar = project.registry.notation
    rows = {row["operation"]: row for row in inventory(grammar)}
    assert set(rows) == set(CAPABILITIES)
    assert not inventory(None)
    assert rows["term"]["specializes"] == "value"
    assert rows["rearrange"]["specializes"] == "solve"
    reader = grammar.readers["mathematics"].id
    availability = next(row for row in ask_availability(project) if row.id == reader)
    for form in availability.forms:
        record = rows[form["operation"]]
        assert form["id"] in record["forms"]
        assert form["capability"]["verification"] == record["verification"]
        assert "validated_premises" in form["supported_modes"]


def test_only_bounded_typed_operands_reach_worker(monkeypatch, reg):
    def forbidden(*args, **kwargs):
        pytest.fail("an invalid request crossed the process boundary")

    monkeypatch.setattr(adapter, "_run", forbidden)
    for bad in ("__import__(x)", "g(x)", "sin()", "sin(x,y)", "cos(x", "x[1]", "x;y"):
        with pytest.raises(ValueError):
            objects.tree(bad, ("x",), reg)
    for bad in ("[1,2],[3]", "[1,,2]", "[1,2", "[1,2,3,4,5,6,7]"):
        with pytest.raises(ValueError):
            objects.matrix(bad, reg)
    obj = objects.function(dict(variable="x", expr="cos(x)"), reg)
    for action, options in [
        ("eval", {}),
        ("determinant", {}),
        ("value", {"point": "x"}),
        ("value", {"command": 1}),
    ]:
        with pytest.raises(ValueError):
            adapter.evaluate(action, obj, **options)
    with pytest.raises(ValueError):
        adapter.evaluate(
            "value",
            objects.MathObject("function", ("x",), (Expression("other", (Expression("x"),)),)),
            point=0,
        )


def test_named_definitions_and_local_declarations(reg):
    story = "Let h(z) = z^2. Let k(z) = z - 1. "
    single = answer(reg, story + "What is h(4)?")
    assert single.value == 16
    assert [r.provenance.sentence for r in single.proof.steps[-1].evidence] == [0]
    both = answer(reg, story + "What is h(k(4))?")
    assert both.value == 9
    assert [r.provenance.sentence for r in both.proof.steps[-1].evidence] == [0, 1]
    for text in ("If h(z) = z^2, what is h(4)?", "What is h(4) if h(z) = z^2?"):
        local = answer(reg, text)
        assert local.value == 16 and local.proof.steps[-1].evidence[0].provenance.assumption
    assert not solve("What is h(4)?", reg).answer.committed


def test_original_domain_survives_rewriting(reg):
    story = "Let g(r) = (r^2-9)/(r-3). "
    assert answer(reg, story + "What is g(3)?").structured["kind"] == "undefined"
    assert answer(reg, story + "What is the limit of g as r approaches 3?").exact_value == "6"
    simplified = answer(reg, story + "Simplify g?")
    assert simplified.value == "r + 3"
    assert "r - 3 != 0" in simplified.symbolic.restrictions


def test_assumptions_are_scoped_to_one_argument_and_question(reg):
    premise = "Let z be a real number. "
    question = "What is the square root of z^2?"
    assert answer(reg, premise + "If z is negative, " + question).value == "-z"
    assert answer(reg, premise + question).value == "Abs(z)"
    assert answer(reg, premise + "If z is positive, " + question).value == "z"


def test_domain_and_parameter_cases(reg):
    story = "The equation is z^2 + 1 = 0. "
    assert answer(reg, story + "Solve the equation for z over the reals.").structured["items"] == []
    pair = answer(reg, story + "Solve the equation for z over the complex numbers.")
    assert set(pair.structured["items"]) == {"I", "-I"}
    story = "The equation is c*y = d. "
    cases = answer(reg, story + "Solve the equation for y.")
    assert [v for _, v in cases.structured["cases"]] == ["d/c", "Reals", "EmptySet"]
    assert answer(reg, story + "If c = 3 and d = 6, which real y satisfy the equation?").structured[
        "items"
    ] == ["2"]


def test_exact_rich_results(reg):
    story = "Let B = [[3,1],[1,3]]. "
    assert answer(reg, story + "What is the inverse of B?").structured["rows"] == [
        ["3/8", "-1/8"],
        ["-1/8", "3/8"],
    ]
    assert answer(reg, "Let M = [[5,1],[0,5]]. What are the eigenvalues of M?").structured[
        "multiplicities"
    ] == {"5": 2}
    grad = answer(reg, "Let f(v,u) = v^2*u. What is the gradient of f at (3,2)?")
    assert grad.structured["coordinates"] == ["v", "u"] and grad.structured["items"] == ["12", "9"]
    roots = answer(reg, "The equation is x^2 = 7. What is the positive solution of the equation?")
    assert roots.exact_value == "sqrt(7)" and roots.value == pytest.approx(sqrt(7))


@pytest.mark.parametrize(
    "story, first, want, reuse, other",
    [
        ("Let g(t) = sin(t).", "What is the derivative of g?", "cos(t)", "What is g(0)?", 0),
        (
            "Let f(x) = x^2 - 9.",
            "Factor f?",
            "(x - 3)*(x + 3)",
            "For which real x is f(x) negative?",
            "Interval.open(-3, 3)",
        ),
        (
            "Let u(x,t) = sin(x) cos(3t) for real x and t.",
            "Does u satisfy the equation u_tt = 9u_xx?",
            "yes",
            "Does u satisfy the equation u_tt = 5u_xx?",
            "no",
        ),
        (
            "Let A = [1,5] and B = (3,7].",
            "What is the union of A and B?",
            "Interval(1, 7)",
            "What is the intersection of A and B?",
            "Interval.Lopen(3, 5)",
        ),
        (
            "In Cartesian coordinates, let F(x,y,z) = (y,z,x).",
            "What is the divergence of F?",
            "0",
            "What is the curl of F?",
            "(-1, -1, -1)",
        ),
        (
            "Circle C has center (0,1) and radius 5. Line L has equation y = 5.",
            "Where do C and L intersect?",
            "{(-3, 5), (3, 5)}",
            "Which intersection is to the left of the y-axis?",
            "{(-3, 5)}",
        ),
        (
            "Let X be normally distributed with mean 7 and standard deviation 3.",
            "What is the variance of X?",
            9,
            "What is the probability that X exceeds 7?",
            0.5,
        ),
        (
            "A fair 8-sided die is rolled once. Let X be its score.",
            "What is the expected value of X?",
            4.5,
            "What is the probability that X exceeds 6?",
            0.25,
        ),
        (
            "Let p and q be propositions. Assume p implies q and q is true.",
            "Must p be true?",
            "no",
            "Can p be false?",
            "yes",
        ),
        (
            "A team of 2 people is chosen from 7 distinct volunteers.",
            "How many teams are possible?",
            21,
            "How many teams are possible if one particular volunteer must be included?",
            6,
        ),
        (
            "Let b(0) = 4 and b(n+1) = 2b(n) for every nonnegative integer n.",
            "What is b(3)?",
            32,
            "What is the closed form of b(n)?",
            "4*2**n",
        ),
        (
            "For positive integers k, let b(k) = 1/3^k.",
            "What is the sum from k = 1 to infinity?",
            0.5,
            "What is the sum of the first three terms?",
            Fraction(13, 27),
        ),
        (
            "Let y be a function of t with y′(t) = −3y(t) and y(0) = 2.",
            "What is y(t)?",
            "2*exp(-3*t)",
            "What is y(1)?",
            2 * exp(-3),
        ),
        (
            "For t ≥ 0, let f(t) = exp(−3t).",
            "What is the unilateral Laplace transform of f?",
            "1/(s + 3)",
            "Where does that transform converge?",
            "Re(s) > -3",
        ),
        (
            "The continuous-time transfer function is G(s) = 6/(s + 3).",
            "What are the poles of G?",
            "{-3}",
            "What is the DC gain of G?",
            2,
        ),
        (
            "The height of the ball in meters after t seconds is 20t - 5t^2.",
            "What is the maximum height of the ball?",
            20,
            "What is the maximum height in the first second?",
            15,
        ),
        (
            "An ideal gas occupies 8 liters at 250 kelvin.",
            "What is the volume of the gas?",
            8,
            "If its temperature rises to 500 kelvin at constant pressure with no change in amount, what is its new volume?",
            16,
        ),
    ],
)
def test_independent_queries_reuse_one_statement(reg, story, first, want, reuse, other):
    for ask, expected in ((first, want), (reuse, other)):
        result = answer(reg, story + " " + ask)
        assert not solve(ask, reg).answer.committed
        if isinstance(expected, str):
            assert result.value == expected
        else:
            assert result.value == pytest.approx(float(expected))
            if isinstance(expected, Fraction):
                assert result.exact_value == str(expected)


@pytest.mark.parametrize(
    "text",
    [
        "Let f(x) = x^2. Let f(y) = y+1. What is f(3)?",
        "Let f(x) = x^2. What is f(2) if g(x) = x+1?",
        "Let f(x) = x^2. What is f(g(2))?",
        "Let f(x) = x^2. What is F(3)?",
        "Let f(x,y) = x*y. What is f(1)?",
        "Let f(x,x) = x. What is the gradient of f at (1,2)?",
        "Let h(t) = 1/t. What is the limit of h as t approaches 0?",
        "Let h(t) = 1/t. What is the integral of h from -1 to 1?",
        "Let z be a real number. If r is negative, what is the square root of z^2?",
        "Let z be a real number. What is the square root of z^3?",
        "Let A = [[1,0],[0,0]]. What is the inverse of A?",
        "Let A = [[2,3]]. What is the determinant of A?",
        "Let A = [[1]]. Let A = [[2]]. What is the rank of A?",
        "Let A = [[1]]. What is the rank of B?",
        "Let X be normally distributed with mean 1 and standard deviation -1. What is the variance of X?",
        "Let X be its score. A fair six-sided die is rolled once. What is the expected value of X?",
        "For positive integers k, let a(k) = 1/1^k. What is the sum from k = 1 to infinity?",
        "Let p and q be propositions. Assume p implies r and p is true. Must q be true?",
        "Let u(x,t) = sin(x) cos(t) for real x and t. Does u satisfy the equation v_tt = 2u_xx?",
        "An ideal gas occupies 4 liters at 300 kelvin. If its temperature rises to 350 kelvin, what is its new volume?",
        "The height of the ball in meters after t seconds is 20t - 5t^2. What is the maximum height of the stone?",
    ],
)
def test_incompatible_unresolved_and_out_of_domain_inputs_decline(reg, text):
    assert not solve(text, reg).answer.committed


def test_all_parameters_must_be_considered_and_denominators_rechecked(reg):
    all_real = answer(
        reg, "The equation is a*x = b. If a = 0 and b = 0, which real x satisfy the equation?"
    )
    assert all_real.value == "Reals"
    nil = answer(
        reg, "The equation is a*x = b. If a = 0 and b = 3, which real x satisfy the equation?"
    )
    assert nil.value == "EmptySet"
    assert answer(reg, "Let f(x) = 1/2. What is f(4)?").exact_value == "1/2"
    assert answer(reg, "Let f(x) = x/2. What is the integral of f from 1 to 3?").exact_value == "2"
    assert not solve(
        "Let f(x) = (x^2-4)/(x-2). What is the integral of f from 1 to 3?", reg
    ).answer.committed
    assert not solve("Let f(x) = x/z. What is f(2)?", reg).answer.committed
