"""Visibility requires an explicit state or a sight threshold on the right subject."""

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve
from rulekit.kernel.model import BatchEvidence


@pytest.fixture(scope="module")
def reg():
    return load_project("projects/curated").registry


@pytest.mark.parametrize("statement,question,expected", [
    ("The coin is too small to be seen.", "Is the coin visible?", "no"),
    ("The coin is too small to see.", "Is the coin invisible?", "yes"),
    ("The star is bright enough to be seen.", "Is the star visible?", "yes"),
    ("The star was bright enough to see.", "Was the star hidden?", "no"),
    ("The bird is too distant to be seen.", "Is the bird visible?", "no"),
    ("The kite is not visible.", "Is the kite visible?", "no"),
    ("The red marbles are visible. The blue marbles are hidden.", "Are the blue marbles visible?", "no"),
])
def test_visible_subject(reg, statement, question, expected):
    result = solve(f"{statement} {question}", reg)
    assert (result.answer.kind, result.value) == ("verdict", expected)
    assert not result.deficiencies()
    assert all(row.kind == "visibility-condition" for row in result.store.by_kind(BatchEvidence))


@pytest.mark.parametrize("statement,question", [
    ("The coin is small.", "Is the coin visible?"),
    ("The star is bright.", "Is the star visible?"),
    ("The coin is too small to carry.", "Is the coin visible?"),
    ("The student is too small to see.", "Is the student invisible?"),
    ("The star is bright enough to seen.", "Is the star visible?"),
    ("The star is bright enough to be see.", "Is the star visible?"),
    ("The star was bright enough to see.", "Is the star visible?"),
    ("The coin is visible.", "Is the ball visible?"),
    ("The red marbles are visible.", "Are the blue marbles visible?"),
    ("The red marbles are visible.", "Are the marbles visible?"),
    ("Only the red marbles are visible.", "Are the red marbles visible?"),
    ("Mira thinks that the coin is visible.", "Is the coin visible?"),
    ("The red marbles are visible. The marbles are hidden.", "Are the red marbles visible?"),
    ("The star is visible. The star is too faint to be seen.", "Is the star visible?"),
])
def test_visibility_requires_an_unambiguous_sight_condition(reg, statement, question):
    assert not solve(f"{statement} {question}", reg).answer.committed


@pytest.mark.parametrize("split,count,question,expected", [
    ("visible", "sees 8 stars", "How many stars are not visible?", 24),
    ("visible and the rest are hidden", "counts 8 visible stars", "How many are hidden?", 24),
    ("visible and the rest are not visible", "sees 8 stars", "How many are not visible?", 24),
    ("hidden and the rest are visible", "sees 9 stars", "How many stars are hidden?", 3),
    ("visible and the rest are invisible", "counts 9 invisible stars", "How many stars are visible?", 3),
    ("visible and the rest are too faint to be seen", "sees 8 stars", "How many stars are invisible?", 24),
    ("bright enough to see and the rest are too faint to see", "sees 8 stars", "How many are hidden?", 24),
    ("bright enough to be seen and the rest are too dim to be seen", "sees 8 stars",
     "How many stars are visible?", 8),
])
def test_observation_recovers_either_side_of_a_partition(reg, split, count, question, expected):
    result = solve(f"25% of the stars are {split}. Mira {count}. {question}", reg)
    assert result.value == pytest.approx(expected), result.answer.reason
    assert not result.deficiencies()
    assert {a.id for a in result.answer.assumptions} == {"complete-visible-count"}


CLASSES = (
    "25% of the marbles are red and the rest are blue. "
    "The red marbles are visible. The blue marbles are hidden. "
    "Mira counts 8 red marbles. How many marbles are hidden?"
)


@pytest.mark.parametrize("first,second", [("red", "blue"), ("large", "small")])
def test_stated_classes_determine_visibility_in_either_direction(reg, first, second):
    text = CLASSES.replace("red", first).replace("blue", second)
    original = solve(text, reg)
    assert original.value == 24
    assert not original.deficiencies()
    # The same counted property can be the hidden group.
    swapped = text.replace("are visible.", "are hidden.").replace(f"{second} marbles are hidden.",
                                                                 f"{second} marbles are visible.")
    assert solve(swapped, reg).value == 8
    limited = text.replace("are hidden.", "are too small to be seen.")
    assert solve(limited, reg).value == 24


@pytest.mark.parametrize("old,new", [
    ("The blue marbles are hidden. ", ""),
    ("The red marbles are visible. ", ""),
    ("The blue marbles are hidden.", "The blue marbles are visible."),
    ("The blue marbles are hidden.", "The blue marble is hidden."),
    ("The blue marbles are hidden.", "The blue marbles were hidden."),
    ("blue", "large"),
    ("8 red marbles", "8 green marbles"),
    ("8 red marbles", "8 marbles"),
    ("8 red marbles", "8 red coins"),
    ("The blue marbles", "The blue coins"),
    ("Mira counts", "Mira might count"),
    ("25%", "30%"),
])
def test_classification_cannot_supply_a_missing_link(reg, old, new):
    assert not solve(CLASSES.replace(old, new), reg).answer.committed


def test_position_and_visibility_are_independent(reg):
    text = ("25% of fish are at the surface and the rest are below the surface. "
            "Nora counts 8 fish at the surface. How many fish are hidden?")
    assert not solve(text, reg).answer.committed
    assert solve(text.replace("hidden?", "below the surface?"), reg).value == 24
    assert not solve(text.replace("counts 8 fish at the surface", "sees 8 fish"), reg).answer.committed


def test_reported_visibility_requires_the_same_observer(reg):
    text = ("Nora is counting frogs in a pond. She noticed that 20% of frogs are visible "
            "and the rest are hidden. Nora sees 11 frogs. How many frogs are hidden?")
    result = solve(text, reg)
    assert result.value == 44
    assert not result.deficiencies()
    assert not solve(text.replace("Nora sees", "Mira sees"), reg).answer.committed
    assert not solve(text.replace("noticed", "believes"), reg).answer.committed


@pytest.mark.parametrize("member,reference,first,second", [
    ("fish", "surface", "at", "below"),
    ("kites", "line", "above", "below"),
    ("balloons", "waterline", "above", "at"),
    ("lights", "horizon", "at", "above"),
    ("marbles", "circle", "inside", "outside"),
    ("balls", "fence", "outside", "inside"),
    ("boats", "range", "within", "beyond"),
    ("stars", "limit", "beyond", "within"),
])
def test_count_and_question_bind_either_side_of_the_same_boundary(reg, member, reference, first, second):
    a, b = f"{first} the {reference}", f"{second} the {reference}"
    split = f"25% of the {member} are {a} and the rest are {b}. "
    for count, counted, asked, expected in [(8, a, b, 24), (9, b, a, 3), (9, b, b, 9)]:
        result = solve(split + f"Mira counts {count} {member} {counted}. How many {member} are {asked}?", reg)
        assert result.value == expected, result.answer.reason
        assert not result.deficiencies()
    assert not solve(split + f"Mira counts 8 {member} {a}. How many {member} are hidden?", reg).answer.committed
    assert not solve(split + f"Mira sees 8 {member}. How many {member} are {b}?", reg).answer.committed


@pytest.mark.parametrize("member,reference,first,limit", [
    ("birds", "horizon", "at", "high above"),
    ("lights", "line", "above", "low below"),
    ("fish", "surface", "at", "deep below"),
    ("boats", "range", "within", "far beyond"),
    ("balls", "circle", "inside", "far outside"),
    ("kites", "line", "below", "far above"),
])
def test_boundary_visibility_requires_a_visual_consequence(reg, member, reference, first, limit):
    text = (f"25% of {member} are {first} the {reference} and the rest are too {limit} the {reference} "
            f"to be seen. Mira sees 8 {member}. How many {member} are hidden?")
    result = solve(text, reg)
    assert result.value == 24, result.answer.reason
    assert not result.deficiencies()
    assert not solve(text.replace(" to be seen", ""), reg).answer.committed
    assert not solve(text.replace("to be seen", "to reach"), reg).answer.committed


@pytest.mark.parametrize("first,second,count,query", [
    ("above the line", "below the mark", "above the line", "below the line"),
    ("above the line", "below the line", "above the mark", "below the line"),
    ("above the line", "below the line", "above the line", "below the mark"),
    ("above the line", "below the line", "at the line", "below the line"),
    ("above the line", "below the line", "above the line", "at the line"),
    ("above the line", "above the line", "above the line", "above the line"),
    ("inside the circle", "above the circle", "inside the circle", "above the circle"),
    ("at the surface", "too high below the surface to be seen", "at the surface", "below the surface"),
    ("at the line", "too deep above the line to be seen", "at the line", "above the line"),
])
def test_observation_does_not_mix_axes_landmarks_or_groups(reg, first, second, count, query):
    text = (f"25% of the balls are {first} and the rest are {second}. "
            f"Mira counts 8 balls {count}. How many balls are {query}?")
    assert not solve(text, reg).answer.committed


def test_reported_range_preserves_observer_scope(reg):
    text = ("Nora is counting boats in a lake. She verified that only 25% of boats are within the range "
            "and the rest are too far beyond the range to be seen. Nora sees 8 boats. How many are beyond the range?")
    result = solve(text, reg)
    assert result.value == 24
    assert not result.deficiencies()
    assert not solve(text.replace("Nora sees", "Mira sees"), reg).answer.committed
    assert not solve(text.replace("verified", "imagined"), reg).answer.committed
