"""A measured proposition keeps its subject, irrespective of grammatical position."""
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/curated"))


@pytest.mark.parametrize("subject,predicate,quantity,value", [
    ("a rhombus", "has a side of seven meters", "perimeter", 28),
    ("a square", "has a side of 9 inches", "area", 81),
    ("a regular hexagon", "has a side of 5 meters", "perimeter", 30),
    ("an equilateral triangle", "has a side of 8 feet", "perimeter", 24),
    ("a circle", "has a radius of 5 meters", "diameter", 10),
    ("a rectangle", "is 4 meters by 7 meters", "area", 28),
    ("a right triangle", "has legs of 5 inches and 12 inches", "hypotenuse", 13),
    ("a car", "travels 84 meters in 7 seconds", "speed", 12),
])
def test_same_reader_and_source_across_positions(project, subject, predicate, quantity, value):
    reg = project.registry
    question = f"What is the {quantity} of {subject}"
    definite = f"What is the {quantity} of the {subject.split(' ', 1)[1]}?"
    premise = f"{subject.capitalize()} {predicate}."
    actual = solve(premise + " " + definite, reg)
    assert actual.value == value, actual.answer.reason
    assert not actual.assumptions
    for text, body in [
        (f"If {subject} {predicate}, {definite.lower()}", f"{subject} {predicate}"),
        (f"If it {predicate}, {question.lower()}?", f"it {predicate}"),
        (f"{question} if it {predicate}?", f"it {predicate}"),
        (f"{question}, if it {predicate}?", f"it {predicate}"),
        (f"{question} that {predicate}?", f"that {predicate}"),
    ]:
        result = solve(text, reg)
        assert result.value == value, (text, result.answer.reason)
        assert not result.deficiencies(), result.deficiencies()
        frame = result.question_frame
        clause, = frame.clauses
        assert frame.source[clause.start:clause.end] == body
        assert any(f.provenance.source == clause.reader for f in actual.facts())
        assert any(frame.owns(f.provenance) and f.provenance.source == clause.reader
                   for step in result.answer.proof.steps for f in step.evidence)
        assert not solve(text, reg.without_rule(clause.reader)).answer.committed
    assert not solve(definite, reg).answer.committed


@pytest.mark.parametrize("text,value", [
    ("A rhombus has a side of 8 meters. What is the side length of the rhombus?", 8),
    ("What is the perimeter of a rhombus with a side of 9 inches?", 36),
    ("What is the area of a circle that has a radius of 4 yards?", 50.27),
    ("A circle has a radius of 4 meters. What is the circumference of the circle?", 25.13),
    ("A square has a side of 7 meters. What is the diagonal of the square?", 9.9),
    ("The rectangle is 6 meters by 8 meters. What is the diagonal of the rectangle?", 10),
    ("If a rhombus has a side of 7 meters, what is its perimeter?", 28),
    ("What is the perimeter of the rhombus if the rhombus has a side of seven meters?", 28),
    ("Mira draws a square. It has a side of 7 meters. What is its perimeter?", 28),
    ("A car is red. It travels 63 meters in 7 seconds. What is the speed of the car?", 9),
    ("An object travels 63 meters in 7 seconds. What is the speed of the object?", 9),
])
def test_read_and_derive(project, text, value):
    result = solve(text, project.registry)
    assert result.value == value, result.answer.reason


@pytest.mark.parametrize("text", [
    "What is the speed of a car if a train travels 80 meters in 5 seconds?",
    "A train travels 80 meters in 5 seconds. What is the speed of the car?",
    "What is the speed of a car if it travels 80 meters in 5 seconds and 8 seconds?",
    "What is the perimeter of a triangle if it has a side of 7 meters?",
    "What is the perimeter of a hexagon if it has a side of 7 meters?",
    "What is the area of a rhombus if it has a side of 7 meters?",
    "What is the perimeter of a square if they have a side of 7 meters?",
    "What is the perimeter of a square if it had a side of 7 meters?",
    "What is the perimeter of a square if it has a side of 7 seconds?",
    "What is the perimeter of a square if it has a side of 7 meters in July?",
    "A square has a side of 5 meters. What is the perimeter of the square if a rhombus has a side of 7 meters?",
    "A square has a side of 5 meters. What is the perimeter of the square if it has a side of 9 meters?",
    "A square has a side of 5 meters. A square has a side of 5 meters. What is its perimeter?",
    "A circle has a radius of 17 inches. A circle has a diameter of 12 inches. What is the circumference of the circle?",
    "What is the speed of a car if a car travels 80 meters in 5 seconds?",
    "A square is red. A square is blue. It has a side of 7 meters. What is the diagonal of the square?",
    "What is the speed of a car that a train travels 80 meters in 5 seconds?",
    "It has a side of 7 meters. What is the perimeter of the square?",
])
def test_scope_is_mandatory(project, text):
    assert not solve(text, project.registry).answer.committed


@pytest.mark.parametrize("question,expected", [
    ("How many meters does the car travel?", 72),
    ("How many seconds does the car travel?", 6),
    ("What is the speed of the car?", 12),
    ("How many seconds did the car travel?", None),
    ("How many meters does the bus travel?", None),
    ("What is the speed of the train?", None),
])
def test_interval_is_one_occurrence(project, question, expected):
    premise = "A car travels 72 meters in 6 seconds. "
    reg = project.registry
    result = solve(premise + question, reg)
    assert result.value == expected, result.answer.reason
    if expected is not None:
        assert not solve(premise + question, reg.without_rule("physics/stated-motion-interval")).answer.committed
        for duration in (3, 6):
            second = f"A car travels 36 meters in {duration} seconds. "
            assert not solve(premise + second + question, reg).answer.committed


def test_generation_varies_attachment_without_changing_the_supplier(project):
    from rulekit.generation import generate_ask_scenario

    positions = set()
    for seed in range(24):
        sample = generate_ask_scenario(project, ask_id="ask/what-is-equilateral-quadrilateral-perimeter",
                                       scenario_mode="answerable", seed=seed, max_attempts=1, max_search_attempts=1)
        result = solve(sample.text, project.registry)
        row, = result.facts()
        assert row.provenance.source == "arithmetic/stated-inherently-equilateral-polygon-side"
        assert result.value == 4 * row.value and sample.minimal and not result.deficiencies()
        if sample.premises:
            assert not result.assumptions and not row.provenance.assumption
            positions.add("standalone")
        else:
            frame = result.question_frame
            clause, = frame.clauses
            assert frame.owns(row.provenance) and clause.reader == row.provenance.source
            assert clause.status == ("specified" if clause.connector == "that" else "hypothetical")
            if clause.borrowed:
                written = dict(clause.bindings)["shape"]
                assert written["references"] == [dict(clause.borrowed)["shape"]["surface"]]
                positions.add("relative" if clause.connector == "that" else "trailing")
            else:
                assert sample.text.startswith("If ")
                positions.add("leading")
        if len(positions) == 4:
            break
    assert positions == {"standalone", "leading", "trailing", "relative"}


def test_designer_shows_original_reference_and_scope(project):
    from rulekit.server.api import TraceBody, trace_project

    text = "What is the perimeter of a square if it has a side of 9 inches?"
    trace = trace_project(project, TraceBody(text=text))
    assert trace["answer"]["value"] == 36
    frame = trace["question_frame"]
    assert frame["original"] == text and not frame["failure"]
    clause, = frame["clauses"]
    assert clause["bindings"]["shape"]["surface"] == "it"
    assert clause["bindings"]["shape"]["references"] == ["square"]
    assert clause["borrowed"]["shape"]["surface"] == "square"
    assert clause["text"] == "it has a side of 9 inches"


def test_generated_property_questions_keep_compatible_subjects(project):
    from rulekit.generation import generate_ask_scenario

    for seed in (17, 29, 43, 83):
        sample = generate_ask_scenario(project, ask_id="ask/what-is-derived-plane-length",
                                       scenario_mode="ask_only", seed=seed)
        assert project.registry.derived_attribute(sample.query["shape"], sample.query["quantity"])


def test_borrowing_requires_declared_subjects(project):
    from pydantic import ValidationError

    from rulekit.data.schemas import AskRule, ScenarioPlan

    ask = next(a for a in project.registry.asks if a.id == "ask/what-is-polygon-side-length")
    with pytest.raises(ValidationError, match="question_subject"):
        AskRule.model_validate({**ask.model_dump(), "question_subject": "absent"})
    plan = ask.generation.scenario.model_dump()
    plan["steps"][0]["attachment"] = "trailing"
    with pytest.raises(ValidationError, match="subject forms"):
        ScenarioPlan.model_validate(plan)
