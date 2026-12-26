"""Synthetic evidence for independent quantifier choice and discourse scope."""
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.data.schemas import AskRule
from rulekit.generation import GenerationError, generate_ask_scenario
from rulekit.kernel.engine import solve
from rulekit.kernel.model import PATTERN
from rulekit.kernel.patterns import match_ask
from rulekit.server.api import TraceBody, trace_project


TARGET = "ask/logic-ambiguous-indefinite-has"
QUESTION = "Is it true that a teacher has a ticket?"
MIXED = "Mira is a teacher. Mira has a ticket. Nora is a teacher. Nora does not have a ticket."


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/scratch"))


@pytest.mark.parametrize("story,some,every", [
    (MIXED, "yes", "no"),
    ("Mira is a teacher. Mira has a ticket.", "yes", "undetermined"),
    ("Mira is a teacher. Nora has a ticket.", "undetermined", "undetermined"),
    ("Mira was a teacher. Mira has a ticket.", "undetermined", "undetermined"),
    ("Nora is a teacher. Nora does not have a ticket.", "undetermined", "no"),
    ("Every teacher has a ticket.", "undetermined", "yes"),
    ("No teacher has a ticket.", "no", "undetermined"),
    ("Every teacher has a ticket. Mira is a teacher.", "yes", "yes"),
    ("No teacher has a ticket. Mira is a teacher.", "no", "no"),
    ("A teacher has a ticket.", "undetermined", "undetermined"),
    ("No teacher has the ticket.", "undetermined", "undetermined"),
    ("All teachers have the ticket.", "undetermined", "undetermined"),
    ("Every teacher in Rome has a ticket.", "undetermined", "undetermined"),
    ("Every teacher has a ticket in Rome.", "undetermined", "undetermined"),
])
def test_evidence_never_chooses_the_quantifier(project, story, some, every):
    text = f"{story} {QUESTION}"
    paused = solve(text, project.registry)
    assert paused.answer.clarification.selected is None
    assert not paused.answer.committed and paused.answer.proof is None
    for reading, expected in [("class-wide", every), ("existential", some)]:
        result = solve(text, project.registry, interpretation=reading)
        assert result.answer.clarification.selected == reading
        assert result.value == expected
        assert result.store.facts == paused.store.facts
        assert result.log.journal.observations == paused.log.journal.observations


@pytest.mark.parametrize("question,value", [
    ("every teacher has a ticket", "no"), ("all teachers have tickets", "no"),
    ("no teacher has a ticket", "no"), ("no teachers have tickets", "no"),
    ("some teachers have tickets", "yes"), ("some teacher has a ticket", "yes"),
    ("Nora does not have a ticket", "yes"), ("Mira does not have a ticket", "no"),
    ("Nora has a ticket", "no"), ("Nora does not have a bicycle", "undetermined"),
])
def test_explicit_possession_readings(project, question, value):
    result = solve(f"{MIXED} Is it true that {question}?", project.registry)
    assert result.answer.clarification is None
    assert result.value == value


@pytest.mark.parametrize("claim", [
    "every teachers has a ticket", "all teacher have tickets", "no teachers has a ticket",
    "no teacher have tickets", "every teacher has 3 tickets", "every teacher has the ticket",
    "some teacher has the ticket", "Nora does not have a ticket or a badge",
    "Nora does not have a ticket in Rome", "all teachers have tickets and cars",
])
def test_no_commitment_from_a_fragment_or_known_disagreement(project, claim):
    result = solve(f"{MIXED} Is it true that {claim}?", project.registry)
    assert not result.answer.committed


@pytest.mark.parametrize("denial", [
    "does not have the ticket", "does not have a red ticket", "did not have a ticket",
    "does not have a ticket in Rome", "does not have a ticket or a badge",
])
def test_qualified_denial_cannot_supply_a_counterexample(project, denial):
    text = f"Nora is a teacher. Nora {denial}. {QUESTION}"
    assert not solve(text, project.registry, interpretation="class-wide").answer.committed


def test_restrictions_stay_attached_to_their_own_role(project):
    for claim, expected in [
        ("a teacher in Rome has a ticket", "yes"),
        ("a teacher in Lima has a ticket", "undetermined"),
        ("a teacher has a ticket in Rome", "undetermined"),
    ]:
        text = f"Every teacher in Rome has a ticket. Is it true that {claim}?"
        assert solve(text, project.registry, interpretation="class-wide").value == expected
    other = ("Nadia is an otter. Nadia does not have a badge. "
             "Is it true that an otter has a badge?")
    assert solve(other, project.registry, interpretation="class-wide").value == "no"


@pytest.mark.parametrize("story,reading,rule,ids", [
    (MIXED, "existential", "existential-introduction", ["f0", "f1"]),
    (MIXED, "class-wide", "universal-counterexample", ["f3", "f4"]),
    ("Every teacher has a ticket.", "class-wide", "universal-entailment", ["f0"]),
    ("No teacher has a ticket.", "existential", "negative-universal-refutation", ["f0"]),
])
def test_designer_records_scope_and_links_the_decisive_evidence(project, story, reading, rule, ids):
    text = f"{story} {QUESTION}"
    pending = trace_project(project, TraceBody(text=text))
    assert pending["semantic"]["interpretation"]["status"] == "pending"
    assert pending["semantic"]["proof"] is None
    confirmed = trace_project(project, TraceBody(text=text, interpretation=reading))
    sem = confirmed["semantic"]
    scope = sem["interpretation"]
    assert scope["selected"] == reading and scope["status"] == "confirmed"
    assert scope["query"]["fields"]["evidence_temporal_perspective"] == "present"
    assert scope == sem["proof"]["interpretation"]
    step, = sem["proof"]["steps"]
    assert step["rule"] == rule
    assert [f["id"] for f in step["evidence"]] == ids
    if story == MIXED:
        # The separate arithmetic fold on the affirmative possession is
        # not a premise of either quantifier proof.
        assert [(f["type"], f["sentence"]) for f in step["evidence"]] == (
            [("Atom", 0), ("Atom", 1)] if reading == "existential" else [("Atom", 2), ("Atom", 3)]
        )
    assert {e["from"] for e in confirmed["provenance_dag"]["edges"]
            if e["to"] == step["id"] and e["label"] == "evidence"} == set(ids)
    assert any(e["from"] == "confirmed_interpretation" and e["to"] == step["id"]
               for e in confirmed["provenance_dag"]["edges"])


def test_wrapper_reference_is_structural_only_on_a_matching_ask(project):
    for ask in project.registry.asks:
        if not ask.id.startswith("ask/logic-"):
            continue
        question = generate_ask_scenario(project, ask_id=ask.id, seed=17).question
        for prefix in ("", "Mira is a teacher. ", "Mira is a teacher. Nora is a doctor. "):
            result = solve(prefix + question, project.registry)
            unit = result.question.units[1]
            if not any(t.slot == "expletive" for t in ask.match["question"]):
                # Direct inversion has a real subject (named or generic article-led) at this position.
                assert unit.sense() in {"name", "article"} and unit.features.get("local_binder") is not True, ask.id
                continue
            assert any(ob.target is PATTERN for ob in unit.obligations()), ask.id
            assert not any(
                ob.dimension == "person" and ob.origo.span == unit.span
                and ob.origo.sentence == result.question.sentence_index
                for ob in result.log.journal.observations
            ), ask.id
    actual = solve("Mira has 3 apples. How many apples does she have?", project.registry)
    assert actual.value == 3
    assert any(o.dimension == "person" and o.winner == "mira" for o in actual.log.journal.observations)


def test_indefinite_subject_inventory(project):
    def introduces_subject(rule):
        tokens = rule.match.get("sentence") or rule.match["question"]
        if rule.id.startswith("ask/"):
            tokens = tokens[4:]  # Skip the common impersonal wrapper.
        elif tokens[0].lit == "if":
            tokens = tokens[1:]
        return tokens and isinstance(tokens[0].lit, list) and set(tokens[0].lit) == {"a", "an"}

    rules = [*project.registry.asks, *project.registry.rules]
    assert {r.id for r in rules if r.id.startswith(("logic/", "ask/logic-"))
            and introduces_subject(r)} == {
        "ask/logic-generic-member-verbal", "ask/logic-generic-member-copular",
        "ask/logic-generic-indefinite-verbal", "logic/generic-indefinite-verbal",
        "logic/generic-member-verbal", "logic/generic-member-copular",
        "ask/logic-ambiguous-individual-frequency",
        "ask/logic-ambiguous-verbal", "ask/logic-ambiguous-frequency",
        "ask/logic-ambiguous-recurring", "ask/logic-ambiguous-weekday",
        "ask/logic-ambiguous-frequency-weekday", "ask/logic-indefinite-former",
        "ask/logic-indefinite-progressive",
        TARGET, "ask/logic-existential-verbal", "ask/logic-existential-indefinite-was",
        "logic/universal-indefinite-copular", "logic/universal-indefinite-copular-not",
        "logic/universal-indefinite-future-not-verbal",
        "logic/qdisj-indefinite-copular-either", "logic/qdisj-indefinite-copular-bare",
        "logic/conditional-indefinite-verbal-then-they-verbal-then",
        "logic/conditional-indefinite-verbal-comma-they-verbal",
        "logic/conditional-indefinite-verbal-comma-they-verbal-free-relative",
        "logic/conditional-indefinite-pp-is-then-they-do-not-verbal",
        "logic/conditional-indefinite-is-repeated-definite-is",
    }
    for claim in ("a teacher is a worker", "a teacher is not a worker"):
        result = solve(f"Is it true that {claim}?", project.registry)
        assert match_ask(result.question, project.registry) is None


def test_plans_require_declared_readings(project):
    for target, choice in [
        (TARGET, None), (TARGET, "unknown"), ("ask/logic-universal-every-has", "existential"),
    ]:
        ask = next(r for r in project.registry.asks if r.id == target)
        raw = ask.model_dump()
        raw["generation"]["evidence_plans"][0]["interpretation"] = choice
        with pytest.raises(ValueError, match="declared interpretation"):
            AskRule.model_validate(raw)
    with pytest.raises(GenerationError, match="unknown interpretation"):
        generate_ask_scenario(project, ask_id=TARGET, interpretation="unknown", seed=17)
