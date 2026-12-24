"""Phase 3 everyday arithmetic rules & ask shapes tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def curated():
    return load_project(Path("projects/curated"))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # 3.1 Core transfer, negation, and remainders
        ("Mary had 4 apples. The boy gave Mary 3 apples. How many apples does Mary have?", 7.0),
        ("Tom has no apples. How many apples does Tom have?", 0.0),
        ("Tom does not have any apples. How many apples does Tom have?", 0.0),
        ("Tom had 10 apples. He still has 4 apples. How many apples did Tom lose?", 6.0),
        ("Tom had 10 apples. He still has 4 apples. How many apples does Tom have?", 4.0),
        ("Tom had 10 apples. He gave 6 away and kept the rest. How many apples did Tom keep?", 4.0),
        # 3.2 Equality, joint holders, containers, placement, and coordinated counts
        ("Tom has the same number of books as Mary. Mary has 6 books. How many books does Tom have?", 6.0),
        ("Tom and Mary both have 5 books. How many books do they have altogether?", 10.0),
        ("Mary had 10 marbles. 4 are red and the other marbles are blue. How many blue marbles does Mary have?", 6.0),
        ("Tom has 4 bags with 5 apples each. How many apples does Tom have?", 20.0),
        ("Tom put 6 peaches in the jar. How many peaches are in the jar?", 6.0),
        ("Tom played 4 games on Monday and 5 games on Tuesday. How many games did Tom play?", 9.0),
        # 3.3 Rate x duration, equal splits, metric deltas, geometry, statistics lists
        ("Tom works 8 hours a day for 5 days. How many hours does Tom work?", 40.0),
        ("Mary divided 12 apples evenly between 3 children. How many apples did each child get?", 4.0),
        ("Tom cut a 12-meter rope into 4 equal pieces. How long is each piece?", 3.0),
        ("Tom cut a 12 meter rope into 3 equal pieces. How long is each piece?", 4.0),
        ("Tom had 10 points. His score increased by 5 points. How many points does Tom have?", 15.0),
        ("The yard is 4 meters by 6 meters. What is the area of the yard?", 24.0),
        ("The room is 5 meters by 7 meters. What is the area of the room?", 35.0),
        ("Tom scored 10, 20, and 30 points. What is the mean?", 20.0),
        ("Tom scored 10 points. How many points did Tom score?", 10.0),
        # 3.4 Ask shapes over synthesized facts
        ("Mary had 8 cups of flour. She used 3 cups of flour. How many cups of flour does Mary have left?", 5.0),
        ("There are 4 boxes. Each box can hold 6 toys. How many toys can the boxes hold?", 24.0),
        ("Mary has 10 apples. 3 of those are red. How many red apples does Mary have?", 3.0),
        ("Mary has 4 apples and 6 oranges. How many apples and oranges does Mary have?", 10.0),
        ("Mary has 4 toy cars and 6 toy soldiers. How many toys does Mary have?", 10.0),
    ],
)
def test_phase3_everyday_arithmetic_constructions(curated, text: str, expected: float):
    res = solve(text, curated.registry)
    assert res.answer.committed, (text, res.answer.reason, res.deficiencies())
    assert res.answer.value == pytest.approx(expected), (text, res.answer)


@pytest.mark.parametrize(
    "text",
    [
        # Remaining balance larger than opening must decline
        "Tom had 4 apples. He still has 10 apples. How many apples did Tom lose?",
        # Reversed temporal order (event before past state) stays declined
        "The boy gave Mary 3 apples. Mary had 4 apples. How many apples does Mary have?",
        # Coordinated ask requires both items to be held
        "Mary has 4 apples. How many apples and oranges does Mary have?",
        # Mixed length units in rectangle dimensions stay declined
        "The yard is 4 meters by 6 feet. What is the area of the yard?",
    ],
)
def test_phase3_decline_boundaries(curated, text: str):
    res = solve(text, curated.registry)
    assert not res.answer.committed, (text, res.answer)
