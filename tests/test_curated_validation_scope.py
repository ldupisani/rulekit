"""Cross-check the curated review examples and their deictic boundaries."""
import re
from pathlib import Path
from statistics import mean, median

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario
from rulekit.generation.ask_verification import AskVerification, verify_ask
from rulekit.kernel.engine import solve
from rulekit.kernel.model import Price, Quantity


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/curated"))


@pytest.mark.parametrize("premises, question, expected", [
    ("Mary has 4 pens. Each pen is worth 3 dollars.", "How much are Mary's pens worth?", 12),
    ("Tom has 6 coins. Each coin is worth 5 euros.", "How much are Tom's coins worth?", 30),
    ("Mary has 4 pens. Tom bought a pen for 3 dollars.", "How much are Mary's pens worth?", None),
    ("Mary has 4 pens. A pen costs 3 dollars.", "How much are Mary's pens worth?", None),
    ("Mary bought a pen for 3 dollars.", "How much are Mary's pens worth?", None),
    ("Mary bought a pen for 3 dollars. Each pen is worth 4 dollars.", "How much are Mary's pens worth?", None),
    ("Mary has 4 pens. Each pen is worth 3 dollars.", "How much does a pen cost?", None),
    ("Mary has 4 pens. Each pen is worth 3 dollars.", "How much are John's pens worth?", None),
    ("Mary has 4 pens. Each pen is worth 3 dollars.", "How much are Mary's books worth?", None),
    ("A pen costs 3 dollars.", "How much does a pen cost?", 3),
    ("Mary bought 4 pens. Each pen is worth 3 dollars.", "How much did Mary spend?", None),
    ("Each pen is worth 3 dollars.", "What is the cost of 5 pens?", None),
    ("A pen costs 3 dollars. Each pen is worth 5 dollars.", "How much does a pen cost?", 3),
    ("Mary has 4 pens. A pen costs 3 dollars. Each pen is worth 5 dollars.",
     "How much are Mary's pens worth?", 20),
])
def test_valuation_basis(project, premises, question, expected):
    r = solve(f"{premises} {question}", project.registry)
    assert r.value == expected, r.answer
    if expected in (12, 30):
        value, = r.store.by_kind(Price)
        assert value.basis == "valuation"
        assert r.store.by_kind(Quantity)[0].is_state


@pytest.mark.parametrize("day, expected", [
    ("", 9), (" on Monday", 4), (" on Tuesday", 5), (" on Friday", None),
    (" in Rome", None),
])
def test_coordinated_time_slices(project, day, expected):
    r = solve("Mira played 4 games on Monday and 5 games on Tuesday. "
              f"How many games did Mira play{day}?", project.registry)
    assert r.value == expected
    rows = r.store.by_kind(Quantity)
    assert {(row.time, row.value) for row in rows} == {("monday", 4), ("tuesday", 5)}
    assert {row.segment for row in rows} == {0, 1}


def test_equal_counts_keep_separate_days(project):
    text = "Nora played 3 matches on Friday and 3 matches on Sunday. "
    assert solve(text + "How many matches did Nora play?", project.registry).value == 6
    assert solve(text + "How many matches did Nora play on Friday?", project.registry).value == 3
    assert not solve(text + "How many matches did Mira play on Friday?", project.registry).answer.committed


@pytest.mark.parametrize("premise, grounded, unsupported, value", [
    ("Mira does not have any books.", "How many books does Mira have?", "How many books did Mira have?", 0),
    ("Mira did not have any pens.", "How many pens did Mira have?", "How many pens does Mira have?", 0),
    ("Mary does 3 puzzles.", "How many puzzles does Mary do?", "How many puzzles did Mary do?", 3),
    ("Mira did 5 chores.", "How many chores did Mira do?", "How many chores does Mira do?", 5),
    ("Mary has 4 pens and 5 pencils.", "How many pens and pencils does Mary have?",
     "How many pens and pencils did Mary have?", 9),
    ("Mira has 4 boxes of berries.", "How many boxes of berries does Mira have?",
     "How many boxes of berries would Mira have?", 4),
    ("The plane flew 300 miles.", "How many miles did the plane fly?", "How many miles would the plane fly?", 300),
    ("The teacher walked 4 miles.", "How many miles did the teacher walk?", "How many miles does the teacher walk?", 4),
    ("Tom stayed home because it rained.", "Why did Tom stay home?", "Why does Tom stay home?", "it rained"),
    ("Mary lives in Rome.", "Where does Mary live?", "Where did Mary live?", "Rome"),
    ("Tom has 3 feet of rope.", "How many inches of rope does Tom have?",
     "How many inches of rope would Tom have?", 36),
    ("Mira plays 4 games on Monday and 5 games on Tuesday.", "How many games does Mira play?",
     "How many games did Mira play?", 9),
    ("Mary has 4 pens. Each pen is worth 3 dollars.", "How much are Mary's pens worth?",
     "How much were Mary's pens worth?", 12),
])
def test_direct_recall_requires_supported_perspective(project, premise, grounded, unsupported, value):
    assert solve(f"{premise} {grounded}", project.registry).value == value
    assert not solve(f"{premise} {unsupported}", project.registry).answer.committed


@pytest.mark.parametrize("premises, per_bag, combined", [
    ("The bags can hold 17 apples.", None, 17),
    ("There are 3 bags. The bags can hold 17 apples.", None, 17),
    ("Each bag can hold 7 apples.", 7, None),
    ("There are 3 bags. Each bag can hold 7 apples.", 7, 21),
    ("The bag can hold 7 apples.", None, None),
    ("There are 3 bags. Each box can hold 7 apples.", None, None),
    ("There are 3 bags. Each bag can hold 7 oranges.", None, None),
    ("There are 3 bags. Each bag holds 7 apples.", None, None),
])
def test_capacity_is_scoped_to_the_named_population(project, premises, per_bag, combined):
    for holder, expected in (("each bag", per_bag), ("the bags", combined)):
        r = solve(f"{premises} How many apples can {holder} hold?", project.registry)
        assert r.value == expected
        if expected is not None:
            assert r.answer.proof and not r.answer.assumptions
    if "can hold" in premises:
        assert not solve(f"{premises} How many apples are there?", project.registry).answer.committed


def _extreme_holder(counts, text, statements):
    select = max if " most " in text or " oldest" in text else min
    return statements[counts.index(select(counts))].split()[0]


# Recalculate from the generated words, independently of the recorded
# answer, query and normalized evidence. Use several populations and seeds.
SCENARIOS = {
    "how-many-coordinated-pair-entity": lambda n, text, rows: sum(n),
    "how-many-distance-common-noun": lambda n, text, rows: n[0],
    "how-many-unit-of-substance-entity": lambda n, text, rows: n[0],
    "where-copular-participle": lambda n, text, rows: rows[0].split()[-1].rstrip("."),
    "why-did": lambda n, text, rows: rows[0].split(" because ")[1].rstrip("."),
    "how-long-is-each-piece": lambda n, text, rows: n[0] / n[1],
    "how-much-item-cost-in-total": lambda n, text, rows: n[0] * (1 + n[1] / 100),
    "what-is-shape-area": lambda n, text, rows: n[0] * n[1],
    "what-is-the-statistic": lambda n, text, rows: median(n) if "median" in text else mean(n),
    "what-was-entity-profit": lambda n, text, rows: n[1] - n[0],
    "where-does-verbal": lambda n, text, rows: rows[0].split()[-1].rstrip("."),
    "who-has-superlative-quantity": _extreme_holder,
    "who-is-superlative-dimension": _extreme_holder,
    "whose-item-is-attribute": lambda n, text, rows: rows[0].split()[0],
    "how-much-are-possessed-items-worth": lambda n, text, rows: n[0] * n[1],
    "how-many-did-entity-do": lambda n, text, rows: n[0],
    "calculate-total-number-of-item": lambda n, text, rows: sum(n),
}


# Change a participant, quantity basis, tense or comparison standard.
# The controls must still decline after removing the winning reader.
CONTRASTS = {
    "how-many-coordinated-pair-entity": (0, r"and \d+ \w+", "and 3 books"),
    "how-many-distance-common-noun": (0, r"^The \w+", "The pilot"),
    "how-many-unit-of-substance-entity": (0, r"of \w+", "of buttons"),
    "where-copular-participle": (0, r"^\w+", "Iris"),
    "why-did": (-1, r"did", "does"),
    "how-long-is-each-piece": (-1, r"piece", "slice"),
    "how-much-item-cost-in-total": (-1, r"the \w+ cost", "the hat cost"),
    "what-is-shape-area": (0, r"meters by", "feet by"),
    "what-is-the-statistic": (0, r"scored .+ points", "has 4 books"),
    "what-was-entity-profit": (0, r"^\w+", "Iris"),
    "where-does-verbal": (-1, r"does", "did"),
    "whose-item-is-attribute": (-1, r"is \w+\?", "is yellow?"),
    "how-much-are-possessed-items-worth": (0, r"^\w+", "Iris"),
    "how-many-did-entity-do": (-1, r"did", "does"),
    "calculate-total-number-of-item": (-1, r"of \w+", "of stamps"),
}


def _contrast(name, rows, question, numbers):
    statements = [*rows, question]
    if name in ("who-has-superlative-quantity", "who-is-superlative-dimension"):
        # A tie has no unique winner.
        statements[1] = statements[1].replace(str(numbers[1]), str(numbers[0]))
    else:
        index, pattern, replacement = CONTRASTS[name]
        statements[index], changed = re.subn(pattern, replacement, statements[index], count=1)
        assert changed == 1
    return " ".join(statements)


@pytest.mark.parametrize("name", SCENARIOS)
def test_answerable_examples_have_independent_support(project, name):
    target = f"ask/{name}"
    texts = set()
    for seed in (17, 29, 43):
        example = generate_ask_scenario(project, ask_id=target, scenario_mode="answerable", seed=seed)
        assert example.minimal and all(p["facts"] for p in example.premises)
        assert not re.search(r"\b(?:a|the) (?:a|the)\b", example.text, re.I)
        rows = [p["sentence"] for p in example.premises]
        numbers = [int(n) for n in re.findall(r"\b\d+\b", example.text)]
        result = solve(example.text, project.registry, retain_ask=True)
        # Attached premises occur inside example.question. The ordinary
        # reader exposes the core ask after evidence removal.
        without_evidence = example.question
        if not rows:
            assert result.assumptions and result.question_frame.clauses
            without_evidence = result.question.text
            assert without_evidence != example.question
        check = AskVerification(
            kind="synthetic", source="independent check of generated premises",
            expected=SCENARIOS[name](numbers, example.text, rows),
            declines=[without_evidence, _contrast(name, rows, example.question, numbers)],
        )
        assert not result.answer.assumptions
        assert result.matched_ask(project.registry)[0].id == target
        assert verify_ask(project.registry, result, example.to_json(), check) is None
        texts.add(example.text)
    assert len(texts) > 1


def test_cross_pack_evidence_does_not_change_recognition(project):
    from rulekit.data.registry import compile_registry

    standalone = compile_registry([p for p in project.packs if p.name in {"core-english", "arithmetic"}])
    for name in ("why-did", "where-copular-participle", "whose-item-is-attribute"):
        full, limited = (
            next(a for a in reg.asks if a.id == f"ask/{name}") for reg in (project.registry, standalone)
        )
        assert full.generation.scenario.requires_pack == "logic"
        assert limited.generation.scenario is None
        assert full.match == limited.match and full.resolves == limited.resolves


@pytest.mark.parametrize("text, expected", [
    ("Mira sells 3 books during the day and twice this many at night. "
     "In total, how many books did Mira sell?", 9),
    ("Mira has 3 bags of apples. Mira used 1 bag of apples. "
     "How many bags of apples does Mira have left?", 2),
])
def test_projection_preserves_periods_and_completed_changes(project, text, expected):
    assert solve(text, project.registry).value == expected
