"""Invented controls for scoped equations, real roots and verified transformations."""

from fractions import Fraction
import json
import math
from pathlib import Path
import subprocess

import pytest

from rulekit.data.project import load_project
from rulekit.generation.ask_generation import _answer_json
from rulekit.kernel.calculations import adapter
from rulekit.kernel.engine import solve
from rulekit.kernel.formal import Expression, expression, tokens
from rulekit.server.api import TraceBody, trace_project


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/curated"))


@pytest.fixture(scope="module")
def reg(project):
    return project.registry


def tree(raw, names="x"):
    return expression([t.group() for t in tokens(raw)], names)


def test_symbolic_worker_only_receives_validated_trees(monkeypatch):
    def forbidden(*a, **kw):
        pytest.fail("invalid input reached the symbolic process")

    monkeypatch.setattr(subprocess, "run", forbidden)
    for malformed in [
        Expression("__import__"),
        Expression("sin", (Expression("x"),)),
        tree("x^13"),
        tree("x^x"),
        tree("x=y", "xy"),
        Expression("1" * 30),
    ]:
        with pytest.raises(ValueError):
            adapter.compute("solve", [malformed], "x", target="x")
    with pytest.raises(ValueError):
        adapter.compute("system", [tree("x=1")] * 7, "x")
    with pytest.raises(ValueError):
        adapter.compute("solve", [tree("x=1")], "x", target="x", bindings={"x": 3})


def test_worker_timeout_is_a_decline_and_never_an_unverified_fallback(monkeypatch, reg):
    def expire(*a, **kw):
        assert kw["timeout"] > 0
        raise subprocess.TimeoutExpired("worker", 1)

    monkeypatch.setattr(subprocess, "run", expire)
    answer = solve("Solve 7z + 2 = 311 for z.", reg).answer
    assert not answer.committed and "budget" in answer.reason


def test_zeros_in_original_denominator_are_excluded(reg):
    answer = solve("Solve (x^2 - 1)/(x - 1) = 3 for x.", reg).answer
    assert answer.value == "x = 2"
    assert "x - 1 != 0" in answer.symbolic.restrictions
    for eq in ("(x^2 - 1)/(x - 1) = 2", "x^2 + 3 = 0", "x = x", "x^3 = 8", "x/0 = 1"):
        assert not solve(f"Solve {eq} for x.", reg).answer.committed


def test_real_roots_are_sorted_verified_and_lossless(reg):
    answer = solve("Solve x^2 = 2 for x.", reg).answer
    negative, positive = answer.symbolic.solutions
    assert [negative.exact, positive.exact] == ["-sqrt(2)", "sqrt(2)"]
    assert negative.approximate == pytest.approx(-math.sqrt(2))
    assert answer.exact_value is None
    assert solve("Solve (x - 2)^2 = 0 for x.", reg).value == "x = 2"


def test_verified_system_and_calculus(reg):
    result = solve("Solve the system 2u + v = 4 and u - v = 1.", reg).answer
    assert result.structured == {"kind": "solution", "bindings": {"u": "5/3", "v": "2/3"}}
    assert dict(result.symbolic.bindings)["u"].number() == Fraction(5, 3)
    for other in ("4u + 2v = 8", "2u + v = 5", "u * v = 4", "u + v + w = 2"):
        assert not solve(f"Solve the system 2u + v = 4 and {other}.", reg).answer.committed
    assert solve("What is the second derivative of 7z^5 + 2z?", reg).value == "140z^3"
    assert solve("What is the integral of 5z^2?", reg).value == "(5/3)z^3 + C"
    area = solve("What is the integral of 5z^2 from 2 to 3?", reg).answer
    assert area.exact_value == "95/3"
    assert area.symbolic.expression == "(5/3)z^3"


MASS = "A car has a mass of 3 kg. "
ENERGY = "Its kinetic energy is 0.05 kJ. "
SPEED = "What is the speed of the car?"


def test_kinetic_energy_projection_and_designer(project):
    text = MASS + ENERGY + SPEED
    result = solve(text, project.registry)
    assert not result.deficiencies()
    answer = result.answer
    assert answer.exact_value == "10*sqrt(3)/3"
    assert answer.value == pytest.approx(10 / math.sqrt(3))
    assert answer.symbolic.expression.startswith("v = ")
    assert answer.symbolic.unit == "m/s"
    assert any("nonnegative" in c for c in answer.symbolic.restrictions)
    assert [r.provenance.sentence for r in answer.proof.steps[-1].evidence] == [0, 1]
    data = trace_project(project, TraceBody(text=text))["answer"]
    assert json.loads(json.dumps(data))["symbolic"] == _answer_json(answer)[0]["symbolic"]
    assert data["symbolic"]["solutions"][0]["exact"] == answer.exact_value


def test_physical_roles_and_zero_boundary(reg):
    assert solve(MASS + ENERGY.replace("0.05", "0") + SPEED, reg).value == 0
    assert (
        solve(MASS + "It moves at 6 m/s. What is the kinetic energy of the car?", reg).value == 54
    )
    assert (
        solve(
            "A car has a kinetic energy of 54 J. It moves at 6 m/s. What is the mass of the car?",
            reg,
        ).value
        == 3
    )
    assert solve(MASS + ENERGY + "What is the mass of the car?", reg).value == 3
    for case in [
        ENERGY + MASS + SPEED,
        MASS + MASS + ENERGY + SPEED,
        MASS + ENERGY + SPEED.replace("car", "bus"),
        MASS + ENERGY.replace("kJ", "kg") + SPEED,
        MASS + ENERGY.replace("0.05", "-1") + SPEED,
        MASS + ENERGY + SPEED.replace("speed", "velocity"),
        MASS + SPEED,
        MASS + ENERGY + "It moves at 4 m/s. " + SPEED,
    ]:
        assert not solve(case, reg).answer.committed, case


def test_scalar_motion_cannot_supply_a_signed_component(reg):
    motion = "It moves at 8 m/s. "
    result = solve(MASS + motion + SPEED, reg)
    assert result.value == 8
    assert dict(result.premises[1].declaration.fields) == {"speed": "8", "speedUnit": "SI"}
    assert solve(MASS + motion.replace("8", "0") + SPEED, reg).value == 0
    for query in (
        "What is its velocity?",
        "What is its velocity along the x-axis?",
        "What is the momentum of the car?",
    ):
        assert not solve(MASS + motion + query, reg).answer.committed
    for sign in ("-", "−", "+"):
        assert not solve(MASS + motion.replace("8", sign + "8") + SPEED, reg).answer.committed


def test_signed_components_keep_their_axis_and_path(reg):
    component = "Its velocity along the y axis is -8 m/s. "
    path = "It moves at −8 m/s along the y-axis. "
    momentum = "What is the momentum of the car?"
    energy = "What is the kinetic energy of the car?"
    for fact in (component, path):
        query = "What is its velocity along the y-axis?"
        result = solve(MASS + fact + query, reg)
        assert result.value == -8, result.answer.reason
        assert not result.deficiencies()
        assert result.answer.structured == {
            "kind": "velocity-component",
            "axis": "y",
            "unit": "m/s",
        }
        assert not solve(MASS + fact + query.replace("y-axis", "x-axis"), reg).answer.committed
        assert not solve(fact + query, reg).answer.committed
    for query in (SPEED, momentum, energy, "What is its velocity?"):
        assert not solve(MASS + component + query, reg).answer.committed
    assert solve(MASS + path + "What is its velocity?", reg).value == -8
    assert solve(MASS + path + SPEED, reg).value == 8
    assert solve(MASS + path + energy, reg).value == 96
    answer = solve(MASS + path + momentum, reg).answer
    assert answer.value == -24 and answer.structured["axis"] == "y"


def test_speed_obeys_body_and_interval_scope(reg):
    motion = "It moves at 8 meters per second. "
    ask = "What is the kinetic energy of the car?"
    assert solve(MASS + motion + ask, reg).value == 96
    for context in (
        motion,
        motion + MASS,
        MASS + MASS.replace("car", "bus") + motion,
        MASS + motion.replace("It", "The bus"),
        MASS + motion.replace("It", "The object"),
        MASS + motion + motion,
        MASS + "Its velocity changes from 2 to 8 m/s in 3 seconds. ",
    ):
        assert not solve(context + ask, reg).answer.committed, context
    local = solve(MASS + "What is the kinetic energy of the car if it moves at 8 m/s?", reg)
    assert local.value == 96, local.answer.reason
    assert local.question_frame.owns(local.answer.proof.steps[-1].evidence[-1].provenance)
    assert not solve(MASS + ask, reg).answer.committed


LAW = "The height of the stone in meters after u seconds is 16u - 4u^2. "


@pytest.mark.parametrize(
    "query,expected",
    [
        ("When is the stone 12 meters above the ground?", "1, 3"),
        ("When does the stone first reach 12 meters?", 1),
        ("When does the stone last reach 12 meters?", 3),
        ("When is it falling through 12 meters?", 3),
        ("When is the stone ascending through 12 meters?", 1),
        ("When is the stone 12 meters high after 1 second?", 3),
        ("When is it 16 meters high?", 2),
        ("When is the stone descending through 16 meters?", None),
        ("When is it 12 meters high after 3 seconds?", None),
        ("When is the ball 12 meters high?", None),
        ("When is the stone 20 meters high?", None),
        ("When is the stone 12 seconds high?", None),
    ],
)
def test_crossing_scope_and_qualifiers(reg, query, expected):
    result = solve(LAW + query, reg)
    assert result.value == expected, result.answer.reason
    if expected is not None:
        assert not result.deficiencies()
        assert result.answer.symbolic.unit == "s"
    assert not solve(query, reg).answer.committed


def test_order_and_direction_are_independent_on_a_reversed_curve(reg):
    law = "The height of the ball in m after t s is t^2 - 6t + 10. "
    for query, expected in [
        ("When is it 5 meters high?", "1, 5"),
        ("When does the ball first reach 5 meters?", 1),
        ("When is it descending through 5 meters?", 1),
        ("When is it rising through 5 meters?", 5),
        ("When is it 5 meters high after 1 second?", 5),
        ("When is it descending through 1 meter?", None),
        ("When is it 10 meters high?", "0, 6"),
        ("When is it 10 meters high after 0 seconds?", 6),
    ]:
        answer = solve(law + query, reg).answer
        assert answer.value == expected, (query, answer.reason)
    assert not solve(law + LAW + "When is it 5 meters high?", reg).answer.committed


def test_launch_is_context_and_never_supplies_an_equation(reg):
    opening = "A rocket is launched vertically. "
    law = "Its height in meters after r seconds is 9r - r^2. "
    ask = "When is the rocket 14 meters high?"
    result = solve(opening + law + ask, reg)
    assert result.value == "2, 7"
    assert [s.exact for s in result.answer.symbolic.solutions] == ["2", "7"]
    for prefix in (
        opening,
        law,
        law + opening,
        opening + opening + law,
        opening + law.replace("9r", "9t"),
    ):
        assert not solve(prefix + ask, reg).answer.committed


def test_typesetting_is_limited_to_the_declared_math(reg):
    for equation in ("x² - 4 = 0", r"$x^{2} - 4 = 0$", "x^2 = 4"):
        assert solve(f"Solve {equation} for x.", reg).value == "x = -2, x = 2"
    assert solve(r"Solve $\frac{x}{3}=2$ for x.", reg).value == "x = 6"
    assert solve("Solve the system $x+y=5$ and $x-y=1$.", reg).value == "x = 3, y = 2"
    hidden = r"Solve the system $x+y=5 \mathrm{and} x-y=1$."
    assert not solve(hidden, reg).answer.committed
    with pytest.raises(ValueError, match="nested power"):
        adapter.compute("solve", [tree("(x^12)^12 = 0")], "x", target="x")


def test_stationary_points_keep_each_pair_together(reg):
    answer = solve("What are the critical points of 2w^3 - 24w + 7?", reg).answer
    assert answer.value == "(-2, 39), (2, -25)"
    assert [(p["x"]["exact"], p["y"]["exact"]) for p in answer.structured["points"]] == [
        ("-2", "39"),
        ("2", "-25"),
    ]


def test_question_local_evidence_and_pronoun_order(reg):
    state = "a car has a mass of 4 kg and a kinetic energy of 50 J"
    assert solve(f"If {state}, what is its speed?", reg).value == 5
    assert not solve(f"What is its speed if {state}?", reg).answer.committed
    assert solve(f"What is the speed of the car if {state}?", reg).value == 5
    other = state.replace("car", "bus")
    assert not solve(f"What is the speed of the car if {other}?", reg).answer.committed
    assert not solve("What is its speed?", reg).answer.committed
    assert solve(MASS + ENERGY + "What is its speed?", reg).value == pytest.approx(
        10 / math.sqrt(3)
    )
    issue = solve(MASS + "What is the speed of the car if its kinetic energy is 54 J?", reg)
    assert issue.value == 6
    source, local = issue.answer.proof.steps[-1].evidence
    assert not source.provenance.assumption and issue.question_frame.owns(local.provenance)
    assert not solve(MASS + SPEED, reg).answer.committed


def test_symbolic_proof_is_checked_independently_of_evidence(reg):
    from rulekit.generation.calculations import proof_record
    from rulekit.generation.reviews import ask_changes

    result = solve("Solve x^2 = 2 for x.", reg, retain_ask=True)
    query = result.matched_ask(reg)[1]
    answer = result.answer
    payload, shape = _answer_json(answer)
    scenario = {"query": query, "answer": payload, "answer_shape": shape}
    assert not ask_changes(query, answer, scenario)
    assert len(proof_record(answer)) == 1
    detailed = list(answer.proof.inspection_steps())
    assert sum(step.rule == "calculation/verified" for step in detailed) == 2
    payload["symbolic"]["solutions"].pop()
    assert ask_changes(query, answer, scenario) == ["the reviewed symbolic derivation changed"]
