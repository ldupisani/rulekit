"""Synthetic controls for standalone asks and evidence-bearing readings."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from rulekit.data.project import load_project
from rulekit.data.schemas import AskGenerationDef, MatchToken
from rulekit.generation import generate_ask_scenario
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/curated"))


@pytest.mark.parametrize("text,expected", [
    ("Nora is 9 years old. How old will Nora be in 24 months?", 11),
    ("Nora is 9 years old. How old will Nora be 36 months from now?", 12),
    ("Nora is 9 years old. How old will Nora be in 3 weeks?", None),
    ("Nora is 9 years old. How old will Nora be 6 months from now?", None),
    ("Nora studies 30 minutes a day. How many minutes does Nora spend studying in a week with 7 days?", 210),
    ("Nora studies 30 minutes a day. How many minutes does Nora spend studying in a week with 8 days?", None),
    ("The teachers owed $24. How much does the teacher need to repay?", None),
    ("The teacher owed $24. How much do the teachers need to repay?", None),
    ("The teachers owed $24. How much do the teachers need to repay?", 24),
    ("The teachers started with 12 books. How many books did the teacher have to start with?", None),
    ("Mira is 12 years old. Nora is 8 years old. How much younger is Mira than Nora?", None),
    ("Mira is 12 years old. Nora is 8 years old. How much younger is Nora than Mira?", 4),
    ("Mira is 64 inches tall. Nora is 60 inches tall. How much shorter is Mira than Nora in inches?", None),
    ("Mira has 6 apples. How many do Mira and Mira have combined?", None),
    ("Mira's desk had 4 books. Nora's desk had 7 books. How many books were on Mira's desk?", 4),
    ("What is the total cost of 2 hours at 3 towns per minute?", None),
    ("What is the total cost of 2 hours at $3 per minute?", 360),
    ("What is the total for 3 books at 10 lights each with 20% off and 5% tax?", None),
    ("What is the total for 3 books at $10 each with 20% off?", 24),
    ("What is the total for 3 books at $10 each with 20% off and 5% tax?", 25.2),
    ("What is 10% off 20 books?", None),
])
def test_scope_and_direction(project, text, expected):
    result = solve(text, project.registry)
    if expected is None:
        assert not result.answer.committed
    else:
        assert result.answer.value == pytest.approx(expected)
        assert not result.deficiencies()


@pytest.mark.parametrize("predicate", ["own", "have"])
def test_location_cannot_supply_opening_possession_even_under_fallback(project, predicate):
    text = f"There are 12 books in the classroom. How many books did the classroom {predicate} to start with?"
    reg = project.registry
    for candidate in (reg, reg.without_ask("ask/how-many-entity-common-noun-start-state")):
        assert not solve(text, candidate).answer.committed


@pytest.mark.parametrize("premise,expected", [
    ("Mira had 12 pounds of wool. Mira gave 3 pounds of wool to Nora.", 9),
    ("Mira had 12 pounds. Mira gave 3 pounds to Nora.", None),
    ("Mira had 12 pounds of wool. Mira gave 3 pounds to Nora.", None),
    ("Mira had 12 pounds of wool. Mira gave 3 pounds of rice to Nora.", None),
])
def test_named_substance_needs_supported_content(project, premise, expected):
    result = solve(premise + " How many pounds of wool were left?", project.registry)
    assert result.answer.value == expected


def test_omitted_measure_inherits_content_only_from_its_unique_standard(project):
    text = "Nora has 9 pounds of wool. Mira has 2 fewer. How many pounds of wool do they have in all?"
    assert solve(text, project.registry).value == 16
    assert not solve(text.replace("of wool.", "of rice."), project.registry).answer.committed


@pytest.mark.parametrize("quality", ["", "useful "])
@pytest.mark.parametrize("scope", ["", " she downloaded in the second round"])
def test_batch_remainder_requires_a_possession_verb(project, quality, scope):
    text = (
        "Nora downloaded 300 files and deleted 60% of them because they were irrelevant. "
        "She downloaded 200 more files but again realized that 3/4 of them were irrelevant. "
        f"How many {quality}files does Nora have left after deleting the irrelevant files{scope}?"
    )
    r = solve(text, project.registry, retain_ask=True)
    assert r.value == 170
    assert r.matched_ask(project.registry)[0].id.endswith("removal")
    assert not solve(text.replace("have left", "left"), project.registry).answer.committed


@pytest.mark.parametrize("question,expected", [
    ("What is the median of 1, 100, and 8?", 8),
    ("What is the average of 3 and 7?", 5),
    ("What is the average of 5, 10, and 30?", 15),
    ("What is the average of 3 and 4 apples?", None),
    ("What is the average of 5 or 7?", None),
    ("What is the median of 3, and 4, and 7?", None),
    ("What is the magnitude of 90?", None),
    ("What is the magnitude of (5, 12)?", 13),
    ("What is the dot product of (1, 2) and (3, 4, 5, 6)?", None),
    ("What is the dot product of (1, 2, 3, 4)?", None),
    ("What is the dot product of (2, 3) and (4, 5)?", 23),
])
def test_explicit_operands(project, question, expected):
    r = solve(question, project.registry)
    assert r.value == expected
    if expected is not None:
        assert not r.deficiencies()


def test_recognition_is_distinct_from_resolving_a_group(project):
    target = "ask/how-many-all-combined"
    q = "How many books do all of them have in total?"
    alone = solve(q, project.registry, retain_ask=True)
    assert alone.matched_ask(project.registry)[0].id == target
    assert not alone.answer.committed
    resolved = solve("Mira has 4 books. Nora has 8 books. " + q, project.registry, retain_ask=True)
    assert resolved.matched_ask(project.registry)[0].id == target
    assert resolved.matched_ask(project.registry)[1]["holders"] == ["mira", "nora"]
    assert resolved.value == 12
    case = generate_ask_scenario(project, ask_id=target, seed=2, scenario_mode="answerable")
    assert case.premises and case.answer["committed"]


@pytest.mark.parametrize("target", [
    "vector-dot", "vector-magnitude", "list-statistic", "list-statistic-average",
    "how-many-each-named-list", "how-many-individually-named-list-postverbal",
    "how-old-will-be-projected-from-now", "how-much-need-repay",
    "how-many-combined-named-in-all", "measured-count-total-3-interrogative-elliptical",
])
def test_generated_operands_and_evidence_are_bound_by_the_ordinary_reader(project, target):
    c = generate_ask_scenario(project, ask_id="ask/" + target, seed=0, scenario_mode="answerable")
    result = solve(c.text, project.registry, retain_ask=True)
    assert result.answer.committed and result.value == c.answer["value"]
    assert result.matched_ask(project.registry)[0].id == c.target_ask
    assert not result.deficiencies()
    if "holders" in c.query:
        assert len(c.premises) == len(c.query["holders"])
        assert [row["entity"] for row in result.value] == c.query["holders"]
    if "left" in c.query:
        assert len(c.query["left"]) >= 2
        if "right" in c.query:
            assert len(c.query["left"]) == len(c.query["right"])
    if "operands" in c.query:
        assert len(c.query["operands"]) >= 2


def test_invalid_operand_and_evidence_contracts_are_rejected():
    with pytest.raises(ValidationError):
        MatchToken(slot="operands", numeric_sequence="list")
    with pytest.raises(ValidationError):
        MatchToken(slot="operands", span=True, numeric_sequence="list", generation_name_pair=True)
    with pytest.raises(ValidationError):
        AskGenerationDef(evidence_rules=[{"rule": "example", "for_each": "holders"}])
    with pytest.raises(ValidationError):
        AskGenerationDef(recognition_only=True, evidence_rules=[{"rule": "example"}])


def test_measurement_and_discard_questions_require_agreement(project):
    reading = (
        "Mary placed a jug on a scale, then poured enough water into the jug "
        "to bring the weight to 3 kilograms. What is the final weight measured on the scale?"
    )
    defects = (
        "An inspector discards every part that is scratched or bent. "
        "Of 100 parts, 10 are scratched, 6 are bent, and 4 are both. "
        "How many are discarded for either defect?"
    )
    assert solve(reading, project.registry).value == 3
    assert solve(defects, project.registry).value == 12
    for malformed in (
        reading.replace("weight measured", "weights measured"),
        reading.replace("weight measured", "weight measure"),
        defects.replace("many are", "many was"),
    ):
        assert not solve(malformed, project.registry).answer.committed


@pytest.mark.parametrize("target", [
    "composite-output-counted-duration-with-extent",
    "composite-output-duration",
])
def test_generated_products_have_positive_extents(project, target):
    for seed in range(4):
        case = generate_ask_scenario(project, ask_id="ask/" + target, seed=seed, scenario_mode="ask_only")
        assert float(case.query["count"]) > 1
        assert float(case.query["extent"]) > 0


@pytest.mark.parametrize("question", [
    "How many do Mary and John have in total?",
    "How many kilograms of wool do Mary and John have in total?",
    "How many minutes will it take Mary to write 2 books of 30 pages each?",
    "How many minutes will it take Mary to write 2 books that are 30 pages each?",
    "How long will it take Mary to write 2 books of 30 pages each?",
    "How long will it take Mary to write 2 books that are 30 pages each?",
])
def test_construction_local_roles_do_not_require_invented_context(project, question):
    result = solve(question, project.registry, retain_ask=True)
    assert result.matched_ask(project.registry)
    assert not result.deficiencies()
    assert not result.answer.committed
