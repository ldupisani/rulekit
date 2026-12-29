"""Vocabulary-independent goal constructions and their inference boundary."""

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_candidate
from rulekit.kernel.engine import solve
from rulekit.kernel.model import BatchEvidence, Goal, Predication, Quantity, Relation, Unit


PROJECT = Path(__file__).resolve().parents[1] / "projects" / "curated"


@pytest.fixture(scope="module")
def project():
    return load_project(PROJECT)


@pytest.mark.parametrize(
    ("premise_predicate", "ask_predicate"),
    [("needs", "need"), ("requires", "require")],
)
def test_direct_quantity_predicates_share_one_goal_contract(
    project, premise_predicate: str, ask_predicate: str
) -> None:
    result = solve(
        f"Dena {premise_predicate} 30 books. Dena has 12 books. "
        f"How many more books does Dena {ask_predicate}?",
        project.registry,
    )

    assert result.answer.kind == "number"
    assert result.answer.value == 18
    assert [(goal.entity, goal.measure, goal.value) for goal in result.store.by_kind(Goal)] == [
        ("dena", "book", 30)
    ]


@pytest.mark.parametrize("predicate", ["wants", "hopes", "intends"])
def test_infinitival_predicates_normalize_to_the_same_goal(
    project, predicate: str
) -> None:
    result = solve(
        f"Dena {predicate} to buy 30 books. Dena has 12 books. "
        "How many more books does Dena require?",
        project.registry,
    )

    assert result.answer.kind == "number"
    assert result.answer.value == 18
    goals = list(result.store.by_kind(Goal))
    assert [(goal.entity, goal.measure, goal.value) for goal in goals] == [
        ("dena", "book", 30)
    ]


def test_goal_predicate_never_changes_the_ordinary_holding(project) -> None:
    result = solve(
        "Dena hopes to buy 30 books. Dena has 12 books. "
        "How many books does Dena have?",
        project.registry,
    )

    assert result.answer.kind == "number"
    assert result.answer.value == 12


@pytest.mark.parametrize("text", [
    "The violinist needs 2 millilitres of ice to clean each lip.",
    "The teacher requires 2 millilitres of yarn to clean each wheel.",
    "Nora needs water to clean each wheel.",
    "The teacher needs a brush to quickly clean the table.",
    "Nora bought a brush to clean the wheel.",
])
def test_purpose_clause_does_not_take_its_subject_from_the_resource(project, text):
    result = solve(text, project.registry)
    action, = (u for u in result.premises[0].units if u.features.get("lemma") == "clean")
    assert not any(ob.need == "subject" and isinstance(ob.target, Unit) for ob in action.obligations())
    assert not any(f.verb == "clean" for f in result.store.by_kind(Predication))
    assert not result.store.by_kind(BatchEvidence)


@pytest.mark.parametrize("text,resource,action,component", [
    ("The violinist needs 2 millilitres of water to clean each lip.", "water", "clean", "lip"),
    ("Dena needs 2 millilitres of oil to repair each wheel.", "oil", "repair", "wheel"),
])
def test_explicit_resource_requirement_keeps_the_intended_action(project, text, resource, action, component):
    result = solve(text, project.registry)
    fact, = result.store.by_kind(BatchEvidence)
    assert (fact.kind, fact.value, fact.measure) == ("unit-plan-link", 2, "milliliter")
    assert (fact.attribute, fact.verb, fact.container) == (resource, action, component)
    assert not result.store.by_kind(Predication)
    assert not result.deficiencies()


@pytest.mark.parametrize("text,question", [
    ("Nora needs 3 dollars to buy 4 books.", "How many books did Nora buy?"),
    ("Nora needs 3 apples to make 2 pies.", "How many pies did Nora make?"),
    ("Nora requires 2 liters of milk to bake 3 cakes.", "How many cakes did Nora bake?"),
])
def test_resource_goals_do_not_assert_completed_events(project, text, question):
    result = solve(f"{text} {question}", project.registry)
    assert not result.store.by_kind(Quantity)
    assert not result.answer.committed


def test_counted_purpose_keeps_its_object_without_creating_a_purchase(project):
    result = solve("Nora needs 3 dollars to buy 4 books.", project.registry)
    goal, = result.store.by_kind(Goal)
    assert (goal.entity, goal.measure, goal.value) == ("nora", "dollar", 3)
    purpose, = (hit.match.slots for hit in result.document.rule_results[0]
                if hit.match.rule.id == "arithmetic/goal-need-quantity")
    assert purpose["output"].features["value"] == 4
    assert any(ob.need == "dobj" and ob.target is purpose["output"]
               for ob in purpose["action"].obligations())
    assert not result.deficiencies()


def test_infinitive_boundary_preserves_the_main_verb_and_finite_actions(project):
    text = "Nora bought a brush to clean the wheel. The teacher cleans the table."
    result = solve(text, project.registry)
    assert {(f.subject, f.verb, f.dobj) for f in result.store.by_kind(Predication)} == {
        ("nora", "buy", "brush"), ("teacher", "clean", "table"),
    }
    assert not result.deficiencies()


def test_purpose_preserves_the_resource_goal_and_independent_purchase(project):
    goal = "Nora needs 3 apples to make 2 pies. Nora has 1 apple. How many more apples does Nora need?"
    assert solve(goal, project.registry).value == 2
    purchase = "Nora needs 3 dollars to buy 4 books. Nora bought 2 books. How many books did Nora buy?"
    assert solve(purchase, project.registry).value == 2


@pytest.mark.parametrize("activity", ["saving", "raising"])
def test_priced_purpose_activities_share_one_targeted_goal(
    project, activity: str
) -> None:
    result = solve(
        f"Dena is {activity} money for new shoes which cost $600. "
        "Dena has $250. How much more money does Dena require to buy the shoes?",
        project.registry,
    )

    assert result.answer.kind == "number"
    assert result.answer.value == 350
    goals = list(result.store.by_kind(Goal))
    assert [
        (goal.entity, goal.measure, goal.value, goal.target) for goal in goals
    ] == [("dena", "dollar", 600, "shoe")]


def test_comparative_goal_anchors_only_on_another_goal(project) -> None:
    result = solve(
        "Cato needs 30 pencils. Fia requires 5 fewer pencils than Cato. "
        "Fia has 10 pencils. How many more pencils does Fia require?",
        project.registry,
    )

    assert result.answer.kind == "number"
    assert result.answer.value == 15
    assert {
        (goal.entity, goal.measure, goal.value)
        for goal in result.store.by_kind(Goal)
    } == {("cato", "pencil", 30), ("fia", "pencil", 25)}
    relation = next(iter(result.store.by_kind(Relation)))
    assert relation.verb == "require"
    assert not any(
        quantity.provenance.source == "synth/relation"
        and quantity.entity == "fia"
        for quantity in result.store.by_kind(Quantity)
    )


def test_comparative_goal_does_not_borrow_an_actual_holding(project) -> None:
    result = solve(
        "Cato has 30 pencils. Fia requires 5 fewer pencils than Cato. "
        "Fia has 10 pencils. How many more pencils does Fia require?",
        project.registry,
    )

    assert result.answer.kind == "decline"
    assert not result.store.by_kind(Goal)
    assert not any(
        quantity.provenance.source == "synth/relation"
        and quantity.entity == "fia"
        for quantity in result.store.by_kind(Quantity)
    )


@pytest.mark.parametrize(
    "text",
    [
        "Dena received 30 books. Dena has 12 books. "
        "How many more books does Dena require?",
        "Dena raised $100. Dena has $20. "
        "How much more money does Dena require to buy the shoes?",
    ],
)
def test_actual_events_do_not_invent_goals(project, text: str) -> None:
    result = solve(text, project.registry)

    assert result.answer.kind == "decline"
    assert not result.store.by_kind(Goal)


@pytest.mark.parametrize(
    ("rule_id", "bindings"),
    [
        (
            "arithmetic/goal-desire-quantity",
            {"who": "Dena", "want": "hopes", "verb": "buy", "item": "30 books"},
        ),
        (
            "arithmetic/goal-need-quantity",
            {"who": "Dena", "need": "requires", "item": "30 books"},
        ),
        (
            "arithmetic/goal-need-comparative-quantity",
            {
                "who": "Dena",
                "need": "requires",
                "n": "5",
                "dir": "fewer",
                "item": "books",
                "std": "Cato",
            },
        ),
        (
            "arithmetic/savings-goal-priced-target",
            {
                "who": "Dena",
                "aux": "is",
                "save": "raising",
                "measure": "money",
                "target": "shoes",
                "cost": "cost",
                "amount": "$90",
            },
        ),
    ],
)
def test_generic_goal_vocabulary_round_trips_through_generation(
    project, rule_id: str, bindings: dict[str, str]
) -> None:
    candidate = generate_candidate(
        project,
        rule_id=rule_id,
        seed=7411,
        locked_bindings=bindings,
    )

    assert candidate.target_status in {"matched", "shadowed"}
    assert any(fact["type"] in {"Goal", "Relation"} for fact in candidate.facts)


@pytest.mark.parametrize("head,verb,item", [("desires", "desire", "apples"), ("wants", "want", "books")])
def test_direct_preferences_are_recalled_once_and_never_become_requirements(project, head, verb, item):
    premise = f"Aven {head} 9 {item}"
    single = solve(premise, project.registry)
    goal, = single.store.by_kind(Goal)
    assert goal.is_direct_preference(project.registry) and goal.verb == verb
    assert not single.store.by_kind(Quantity)
    question = f"How many {item} does Aven {verb}?"
    repeated = solve(f"{premise}. {premise}. {question}", project.registry)
    assert repeated.value == 9 and repeated._reader == "ask/stated-goal"
    assert not solve(f"{premise}. Aven {head} 6 {item}. {question}", project.registry).answer.committed
    context = f"Aven has 3 {item}. {premise}. "
    assert solve(context + f"How many {item} does Aven have?", project.registry).value == 3
    assert not solve(context + f"How many more {item} does Aven need?", project.registry).answer.committed
    assert not solve(context + f"How many {item} does Mira {verb}?", project.registry).answer.committed


def test_preferences_keep_their_predicate_action_and_perspective(project):
    reg = project.registry
    p = "Mira desires 9 apples. Mira needs 6 apples. Mira has 2 apples. "
    assert solve(p + "How many apples does Mira desire?", reg).value == 9
    assert solve(p + "How many more apples does Mira need?", reg).value == 4
    p = "Mira wants 9 books. Mira wants to buy 7 books. "
    assert solve(p + "How many books does Mira want?", reg).value == 9
    assert solve(p + "How many books does Mira want to buy?", reg).value == 7
    assert solve("Mira desired 5 books. How many books did Mira desire?", reg).value == 5
    for verb in ("desired", "will desire", "did not desire", "desiring"):
        result = solve(f"Mira {verb} 5 books. How many books does Mira desire?", reg)
        assert not result.answer.committed and not result.store.by_kind(Quantity)
    result = solve("Cato wants 9 books. Fia needs 2 fewer books than Cato. Fia has 3 books. "
                   "How many more books does Fia need?", reg)
    assert not result.answer.committed
