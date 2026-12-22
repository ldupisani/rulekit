"""Group identity, collective predication and licensed member projections."""
from dataclasses import replace
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve
from rulekit.kernel.model import Atom, GroupTotal


@pytest.fixture(scope="module")
def logic():
    return load_project(Path("projects/scratch"))


@pytest.fixture(scope="module")
def arithmetic():
    return load_project(Path("projects/curated"))


@pytest.mark.parametrize("group", ["Mira and Leo", "Mira, Leo and Nora", "Mira, Leo, Nora, Sam"])
@pytest.mark.parametrize("desc", ["the team", "a team", "the winning team", "the majority", "the committee"])
def test_collective_is_never_an_individual(logic, group, desc):
    result = solve(f"{group} are {desc}. Is it true that Mira is {desc}?", logic.registry)
    assert not result.answer.committed
    assert not result.store.by_kind(Atom)
    chain = solve(f"{group} are {desc}. Every {desc.split()[-1]} has a car. "
                  "Is it true that Mira has a car?", logic.registry)
    assert not chain.answer.committed


@pytest.mark.parametrize("prefix", ["Teachers", "All teachers", "Some teachers"])
@pytest.mark.parametrize("mode", ["ordinary", "formal", "generic"])
def test_quantification_never_distributes_a_group_predicate(logic, prefix, mode):
    reg = replace(logic.registry, bare_plural_reading=mode)
    premise = f"{prefix} are a team. Every team has a car. Mira is a teacher. "
    for q in ("Mira has a car", "some teachers have a car", "Mira is a team"):
        text = premise + f"Is it true that {q}?"
        result = solve(text, reg)
        assert not result.answer.committed
        for reading in result.document.class_readings.values():
            for op in reading.options:
                assert not solve(text, reg, premise_readings={reading.id: op}).answer.committed


@pytest.mark.parametrize("marker", ["together", "in total", "in all", "all together"])
@pytest.mark.parametrize("group", ["Nora and Sam", "Mira and Nora", "Mira, Leo and Nora", "Leo and Mira"])
def test_total_cannot_change_groups_or_activities(arithmetic, marker, group):
    for verb in ("have", "picked"):
        total = f"{group} {verb} 12 apples {marker}."
        relation = "Mira has 4 more apples than Leo."
        for left, right in ((total, relation), (relation, total)):
            r = solve(f"{left} {right} How many apples does Leo have?", arithmetic.registry)
            assert r.value == (4 if verb == "have" and group == "Leo and Mira" else None)
            fact, = r.store.by_kind(GroupTotal)
            assert fact.members and len(fact.members) == (3 if "," in group else 2)
            assert fact.verb == ("have" if verb == "have" else "pick")


@pytest.mark.parametrize("premise,question,expected", [
    ("Mira and Leo are teachers.", "Is it true that Leo is a teacher?", "yes"),
    ("Mira and Leo are teachers. They have 12 apples together.",
     "How many apples do Mira and Leo have in total?", 12),
    ("Mira and Leo are teachers. Nora and Sam are artists. They have 12 apples together.",
     "How many apples do Mira and Leo have in total?", None),
    ("Mira and Leo are both teachers.", "Are Leo and Mira teachers?", "yes"),
    ("Mira and Leo are friendly.", "Is it true that Leo is friendly?", "yes"),
    ("Mira and Leo are a team.", "Are Leo and Mira a team?", "yes"),
    ("Mira and Leo are a team.", "Are Leo and Mira the team?", None),
    ("Mira and Leo are the committee.", "Is it true that Mira and Leo are the committee?", "yes"),
    ("Mira and Leo are the team.", "Are Leo and Nora the team?", None),
    ("Mira and Leo are friends.", "Are Leo and Mira friends?", "yes"),
    ("Mira and Leo are friends.", "Is it true that Leo is a friend of Mira?", "yes"),
    ("Mira and Leo are friends.", "Is it true that Leo is a friend of Nora?", None),
    ("Mira, Nora and Leo are friends.", "Is it true that Leo is a friend of Mira?", None),
    ("Mira and Leo are in Paris today.", "Where is Leo today?", "paris"),
    ("Mira and Leo are in Paris today.", "Where is Mira yesterday?", None),
    ("Mira and Leo are teachers in Paris.", "Where is Mira?", None),
    ("Mira and Leo carried a piano together.", "Did Mira carry a piano?", None),
    ("Mira and Leo carried a piano together.", "Did Mira and Leo each carry a piano?", None),
    ("Mira and Leo carried a piano together.", "Did Mira and Leo carry the piano together?", None),
    ("Mira and Leo individually carried a box.", "Did Leo carry a box?", "yes"),
    ("Mira and Leo each carried a box.", "Is it true that Leo carried a box?", "yes"),
    ("Mira and Leo each carried a box.", "Did Leo and Mira each carry a box?", "yes"),
    ("Mira and Leo jointly lifted a piano.", "Did Mira and Leo lift a piano together?", "yes"),
    ("Mira and Leo jointly lifted a piano.", "Did Mira and Nora lift a piano together?", None),
    ("Mira and Leo jointly lifted a piano.", "Did Mira and Leo carry a piano together?", None),
    ("Mira and Leo jointly lifted a piano.", "Did Mira lift a piano?", None),
    ("Mira and Leo carried a piano together in Rome yesterday.",
     "Did Leo and Mira carry a piano together in Rome yesterday?", "yes"),
    ("Mira and Leo carried a piano together in Rome yesterday.",
     "Did Leo and Mira carry a piano together in Paris yesterday?", None),
    ("Mira and Leo carried a piano together in Rome yesterday.",
     "Did Leo and Mira carry a piano together in Rome today?", None),
    ("Mira and Leo carried a piano together in Rome yesterday.", "Where is Mira today?", None),
    ("Mira or Leo carried a box.", "Did Leo carry a box?", None),
    ("Mira and Mira carried a box together.", "Did Mira carry a box?", None),
])
def test_named_group(logic, premise, question, expected):
    result = solve(f"{premise} {question}", logic.registry)
    assert (result.value if result.answer.committed else None) == expected, result.answer.reason


@pytest.mark.parametrize("where", ["together in Paris", "in Paris together"])
def test_class_and_predicate_restrictions_keep_their_roles(logic, where):
    from rulekit.server.field import field_evidence

    text = f"Teachers in Rome visited museums {where} yesterday. "
    r = solve(text + f"Did teachers in Rome visit museums {where} yesterday?", logic.registry)
    assert r.value == "yes" and r.answer.proof
    group, = r.document.group_readings.values()
    assert group.selected == "collective" and group.cardinality is None
    assert (group.class_site, group.site, group.anchor) == ("rome", "paris", "yesterday")
    assert not group.event and not r.store.by_kind(Atom)
    field = field_evidence(r)
    assert {x["object"] for x in field["loci"]} == {"rome", "paris"}
    assert not any(x["event"] for x in field["groups"])
    assert not solve(text + "Did teachers in Rome visit museums together in Lima yesterday?",
                     logic.registry).answer.committed


@pytest.mark.parametrize("query", ["Did Leo and Mira carry a piano?",
                                   "Is it true that Mira and Leo carried a piano?"])
def test_independent_premise_and_ask_choices(logic, query):
    from rulekit.server.api import TraceBody, trace_project

    premise = "Mira and Leo carried a piano. "
    text = premise + query
    result = solve(text, logic.registry)
    scope, = result.document.group_readings.values()
    assert not result.document.class_readings
    assert not scope.selected and scope.members == ("mira", "leo")
    assert tuple(o.id for o in result.answer.clarification.options) == scope.options
    for choice in scope.options:
        readings = {scope.id: choice}
        assert not solve(text, logic.registry, interpretation=choice).answer.committed
        for asked in scope.options:
            r = solve(text, logic.registry, interpretation=asked, premise_readings=readings)
            assert r.value == ("yes" if choice == asked else "undetermined")
        trace = trace_project(logic, TraceBody(text=text, interpretation=choice, premise_readings=readings))
        assert trace["answer"]["value"] == "yes"
        group, = trace["deixis"]["field"]["discourse"]["groups"]
        assert group["distribution"] == choice and group["cardinality"] == 2
        assert group["origin"] == "confirmed" and group["event"]
        assert trace["premise_readings"][0]["id"] == scope.id
        member = solve(premise + "Did Leo carry a piano?", logic.registry, premise_readings=readings)
        assert member.answer.committed == (choice == "distributive")
        with pytest.raises(ValueError):
            solve(text.replace("Leo", "Sam"), logic.registry, premise_readings=readings)
    fixed = solve(premise.replace("carried", "each carried") + query, logic.registry)
    key, = fixed.document.group_readings
    with pytest.raises(ValueError):
        solve(premise.replace("carried", "each carried") + query, logic.registry,
              premise_readings={key: "collective"})


@pytest.mark.parametrize("premise,question,expected", [
    ("Mira and Leo have 12 apples together.", "How many apples do they have together?", 12),
    ("Mira and Leo have 12 apples together.", "How many apples does Leo have?", None),
    ("Mira and Leo picked 12 apples together.", "How many apples did Leo and Mira pick together?", 12),
    ("Mira and Leo picked 12 apples together.", "How many apples do Leo and Mira have together?", None),
    ("Mira and Leo each have 12 apples.", "How many apples do Mira and Leo have in total?", 24),
    ("Mira and Leo each have 3 cans.", "How many cans do Mira and Leo have together?", 6),
    ("Mira and Leo can buy 3 cans.", "How many cans did Mira and Leo buy together?", None),
    ("Mira and Leo each have 12 apples.", "How many apples do the two of them have in total?", 24),
    ("Mira and Leo each have 12 apples.", "How many apples do the three of them have in total?", None),
    ("Mira and Leo each have 12 apples.", "How many apples will Leo have?", None),
    ("Mira and Leo have 12 red apples together.", "How many apples do they have together?", None),
    ("Mira and Leo have 12 apples together yesterday.", "How many apples do they have together?", None),
    ("Mira and Leo have 12 apples together in Rome.", "How many apples do they have together?", None),
    ("Mira and Leo each own 1 car.", "How many cars do they own together?", None),
    ("Mira and Leo each own 1 car.", "How many cars does Leo own?", 1),
    ("Mira and Leo each bought 12 tickets.", "How many tickets does Leo buy?", None),
    ("Mira and Leo bought 12 tickets each.", "How many tickets did Leo buy?", 12),
    ("Mira and Leo shared 3 pizzas equally.", "How much pizza did Leo receive?", 1.5),
    ("Mira and Leo share 5 tickets equally.", "How many tickets does Leo have?", None),
    ("Mira and Leo share 12 apples equally.", "How many apples does Leo have?", 6),
    ("Mira, Leo and Nora share 12 apples equally.", "How many apples does Nora have?", 4),
    ("Mira and Leo have 12 apples together. Nora and Sam have 4 pears together.",
     "How many apples do they have together?", None),
    ("Mira or Leo have 12 apples together.", "How many apples do Mira and Leo have in total?", None),
    ("Mira and Leo have 12 apples together.", "How many apples do Mira and Nora have in total?", None),
    ("Mira and Leo have 12 apples together.", "How many apples do Mira and Leo each have?", None),
])
def test_numeric_projection(arithmetic, premise, question, expected):
    result = solve(f"{premise} {question}", arithmetic.registry)
    assert result.value == expected, result.answer.reason
    if expected is not None:
        assert result.answer.proof and result.answer.proof.steps[0].evidence
    if expected == 1.5:
        assert result.answer.exact_value == "3/2"


def test_labels_preserve_requested_order(arithmetic):
    for group, expected in (("they", ["mira", "leo"]), ("Leo and Mira", ["leo", "mira"])):
        r = solve(f"Mira and Leo each have 12 apples. How many apples do {group} each have?", arithmetic.registry)
        assert r.value == [dict(entity=x, measure="apple", value=12) for x in expected]


def test_unmarked_purchase_requires_occurrence_confirmation(arithmetic):
    text = "Mira and Leo bought 12 tickets. "
    q = "How many tickets did Mira and Leo buy together?"
    r = solve(text + q, arithmetic.registry)
    assert not r.answer.committed
    key, = r.document.group_readings
    for mode, total, share in (("collective", 12, None), ("distributive", 24, 12), ("unresolved", None, None)):
        readings = {key: mode}
        assert solve(text + q, arithmetic.registry, premise_readings=readings).value == total
        assert solve(text + "How many tickets did Leo buy?", arithmetic.registry,
                     premise_readings=readings).value == share


def test_constraint_requires_one_compatible_whole(arithmetic):
    text = "Mira and Leo have 12 apples. Mira has 4 more apples than Leo. How many apples does Leo have?"
    r = solve(text, arithmetic.registry)
    assert not r.answer.committed
    key, = r.document.group_readings
    for op, value in (("collective", 4), ("distributive", None)):
        assert solve(text, arithmetic.registry, premise_readings={key: op}).value == value


def test_participation_inventory(logic):
    """Every explicit roster and whole has a reviewed scope contract."""
    from rulekit.validation.inventory import approved

    actual = {}
    for rule in logic.registry.rules:
        if rule.group_subjects:
            actual[rule.id] = f"shared predicate over {len(rule.group_subjects)} names"
        for emission in rule.emits:
            if emission.fact == "group_total":
                actual[rule.id] = ("capture subject and activity" if emission.total_item else
                                   "explicit roster" if "members" in emission.fields else
                                   "scoped whole" if "scope" in emission.fields else "anonymous whole")
            if emission.participation:
                actual[rule.id] = " ".join(filter(None, (emission.fields["kind"], emission.participation,
                                                         emission.fields.get("allocation"))))
    assert actual == approved("group-scope")


@pytest.mark.parametrize("action, past, goods", [("collect", "collected", "shells"), ("pick", "picked", "pears")])
def test_retention_bridge_is_local_and_explicit(arithmetic, action, past, goods):
    text = (f"Nora and Sam {action} {goods} together and take home 20 {goods} total. "
            f"If Nora {past} 4 more {goods} than Sam, how many {goods} did Sam {action}?")
    assert not solve(text, arithmetic.registry).answer.committed
    controlled = replace(arithmetic.registry, retention_reading="word-problem")
    result = solve(text, controlled)
    assert result.value == 8
    assert [a.id for a in result.answer.assumptions] == ["full-collection-retained"]
    assert not result.store.by_kind(GroupTotal)
    for altered in (text.replace("Nora and Sam", "Nora and Mira"),
                    text.replace(f"20 {goods}", "20 coins"),
                    text.replace("take home", "sell"),
                    text.replace("together and", "separately and"),
                    text.replace("20 ", "21 ")):
        assert not solve(altered, controlled).answer.committed, altered


def test_roster_with_site_restriction(arithmetic):
    text = ("Mira and Leo in Paris have 18 pencils combined. Mira has 4 more pencils than Leo. "
            "How many pencils does Leo have?")
    r = solve(text, arithmetic.registry)
    assert r.value == 7
    scope, = r.document.group_readings.values()
    assert scope.site == "paris" and scope.members == ("mira", "leo")
    assert not solve(text.replace("Mira and Leo", "Nora and Leo"), arithmetic.registry).answer.committed


@pytest.mark.parametrize("target", [
    "named-shared-quantity", "named-distributed-count", "named-distributed-count-trailing",
    "named-group-holding", "named-equal-allocation", "group-collection-result", "named-joint-holder-count",
])
def test_numeric_generation_preserves_group_scope(arithmetic, target):
    from rulekit.generation import generate_candidate
    from rulekit.validation.generation_coverage import SEEDS

    for seed in SEEDS:
        c = generate_candidate(arithmetic, rule_id="arithmetic/" + target, seed=seed, generation_mode="strict")
        assert c.clean_reading and not c.grammar_deficiencies and c.target_status == "matched", c.sentence
        if target == "named-equal-allocation":
            r = solve(c.sentence, arithmetic.registry)
            fact, = r.store.facts
            assert fact.value % len(fact.members) == 0
