"""Temporal-offset age ratios, fractional age comparisons, and milestone ages."""

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_candidate
from rulekit.kernel.engine import solve

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def project():
    return load_project(REPO / "projects/curated")


@pytest.mark.parametrize(
    "text,expected",
    [
        # Future offset fractional possessive — leading & trailing, forward & inverse
        ("In 3 years, Nora will be half of Liam's age. If Liam is 11 years old, how many years old is Nora now?", 4.0),
        ("Liam is 11 years old. Nora will be half of Liam's age in 3 years. How old is Nora?", 4.0),
        ("In 3 years, Nora will be half of Liam's age. Nora is 4 years old. How old is Liam?", 11.0),
        ("In 6 years, Owen will be two-thirds of Clara's age. If Clara is 12 years old, how old is Owen?", 6.0),
        # Future offset equative & multiplier possessive — leading & trailing
        ("In 4 years, Nora will be half as old as Liam. If Liam is 12 years old, how old is Nora?", 4.0),
        ("Nora will be half as old as Liam in 4 years. Liam is 12 years old. How old is Nora?", 4.0),
        ("In 2 years, Nora will be twice Liam's age. If Liam is 5 years old, how old is Nora?", 12.0),
        ("Nora will be twice Liam's age in 2 years. Liam is 5 years old. How old is Nora?", 12.0),
        ("Liam is 5 years old. Nora will be twice as old as Liam in 2 years. How old is Nora?", 12.0),
        # Past offset fractional & multiplier — leading & trailing
        ("3 years ago, Nora was half of Liam's age. Liam is 15 years old. How old is Nora?", 9.0),
        ("Liam is 15 years old. Nora was half of Liam's age 3 years ago. How old is Nora?", 9.0),
        ("3 years ago, Nora was half as old as Liam. Liam is 15 years old. How old is Nora?", 9.0),
        ("Liam is 10 years old. Nora was twice as old as Liam 3 years ago. How old is Nora?", 17.0),
        # Static present fractional possessive & equative
        ("Nora is half of Liam's age. Liam is 16 years old. How old is Nora?", 8.0),
        ("Nora is half as old as Liam. Liam is 16 years old. How old is Nora?", 8.0),
        # Negative present age decline
        ("In 10 years, Nora will be half of Liam's age. If Liam is 2 years old, how old is Nora?", None),
    ],
)
def test_temporal_offset_and_fractional_age_ratios(project, text, expected):
    result = solve(text, project.registry)
    if expected is None:
        assert not result.answer.committed
    else:
        assert result.value == pytest.approx(expected), result.answer.reason


@pytest.mark.parametrize(
    "text,expected",
    [
        # Spelled compound count ('two dozen') + trailing inline unit ('in years')
        ("Nora is three years younger than Liam. When Liam is two dozen years old, how old will Nora be in years?", 21.0),
        # Bare future milestone ask & trailing 'when' clause
        ("Nora is three years younger than Liam. When Liam is 24 years old, how old will Nora be?", 21.0),
        ("Nora is three years younger than Liam. How old will Nora be in years when Liam is 24 years old?", 21.0),
        ("Nora is three years younger than Liam. How many years old will Nora be when Liam is 24 years old?", 21.0),
        # Multi-hop additive chain
        ("Nora is 2 years older than Owen. Owen is 5 years younger than Liam. When Liam is 20 years old, how old will Nora be?", 17.0),
        # Anchored multiplicative present relation projected to a future milestone
        ("Liam is 10 years old. Nora is twice as old as Liam. When Liam is 24 years old, how old will Nora be?", 34.0),
        # Unit conversion on milestone age ask ('in months')
        ("Nora is 1 year older than Liam. When Liam is 4 years old, how old will Nora be in months?", 60.0),
        # Decline boundaries: unanchored multiplicative ratio, negative resulting age, standalone fragment
        ("Nora is twice as old as Liam. When Liam is 24 years old, how old will Nora be?", None),
        ("Nora is 10 years younger than Liam. When Liam is 5 years old, how old will Nora be?", None),
        ("Liam is 30 years old. Nora is twice as old as Liam. When Liam is 24 years old, how old will Nora be?", None),
        ("When Liam is 24 years old. Nora is 3 years younger than Liam. How old is Nora?", None),
    ],
)
def test_milestone_age_projection_and_boundaries(project, text, expected):
    result = solve(text, project.registry)
    if expected is None:
        assert not result.answer.committed
    else:
        assert result.value == pytest.approx(expected), result.answer.reason


def test_milestone_question_frame_split_and_local_unit(project):
    text = "Nora is three years younger than Liam. When Liam is two dozen years old, how old will Nora be in years?"
    result = solve(text, project.registry)
    assert result.value == pytest.approx(21.0)
    assert result.question is not None
    assert result.question.text == "how old will Nora be in years?"
    frame = result.question_frame
    assert frame is not None
    assert frame.ask == "ask/how-old-will-be-at-milestone"
    kinds = {c.kind for c in frame.clauses}
    assert "milestone-age" in kinds
    assert "answer-unit" in kinds

    trailing = "Nora is three years younger than Liam. How old will Nora be in years when Liam is 24 years old?"
    tr = solve(trailing, project.registry)
    assert tr.value == pytest.approx(21.0)
    assert tr.question_frame is not None
    assert {c.kind for c in tr.question_frame.clauses} >= {"milestone-age", "answer-unit"}


@pytest.mark.parametrize(
    "rule_id",
    [
        "arithmetic/fraction-of-possessive-age",
        "arithmetic/fraction-as-old-as",
        "arithmetic/when-milestone-age",
        "arithmetic/temporal-offset-fraction-possessive-age-future",
        "arithmetic/temporal-offset-multiplier-possessive-age-future",
        "arithmetic/temporal-offset-fraction-as-old-as-future",
        "arithmetic/trailing-offset-fraction-possessive-age-future",
        "arithmetic/trailing-offset-multiplier-possessive-age-future",
        "arithmetic/trailing-offset-as-old-as-future",
        "arithmetic/trailing-offset-fraction-as-old-as-future",
        "arithmetic/temporal-offset-fraction-possessive-age-past",
        "arithmetic/trailing-offset-fraction-possessive-age-past",
        "arithmetic/temporal-offset-fraction-as-old-as-past",
        "arithmetic/trailing-offset-as-old-as-past",
    ],
)
def test_age_relation_rules_generate_cleanly(project, rule_id):
    for seed in (1, 7):
        candidate = generate_candidate(project, rule_id=rule_id, seed=seed, generation_mode="strict")
        assert candidate.clean_reading, f"{rule_id} seed={seed}: {candidate.text!r} defs={candidate.deficiencies}"
