"""Synthetic boundaries for finite activities, recurrence and quantifier choice."""

import json
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve
from rulekit.kernel.model import Atom
from rulekit.kernel.models.core import VerbalPredicate
from rulekit.server.api import TraceBody, trace_project


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/scratch"))


def ask(project, evidence, claim, choice=None):
    return solve(f"{evidence} Is it true that {claim}?", project.registry, interpretation=choice)


@pytest.mark.parametrize("evidence,claim,expected", [
    ("Every teacher visited museums. Mira is a teacher.", "Mira visits museums", "undetermined"),
    ("All teachers visited museums. Mira was a teacher.", "Mira visited museums", "yes"),
    ("Every teacher visited museums. Mira was a teacher.", "Mira visited museums", "yes"),
    ("Every teacher visits museums. Mira was a teacher.", "Mira visited museums", "undetermined"),
    ("Every teacher is visiting museums. Mira is a teacher.", "Mira visits museums", "undetermined"),
    ("Every teacher has visited museums. Mira is a teacher.", "Mira visits museums", "undetermined"),
    ("Teachers visit museums. Mira is a teacher.", "Mira visits museums", "undetermined"),
    ("Mira is visiting museums.", "Mira visits museums", "undetermined"),
    ("Mira is not visiting museums.", "Mira visits museums", "undetermined"),
    ("Mira is not visiting museums.", "Mira is visiting museums", "no"),
    ("Mira does not visit museums.", "Mira is visiting museums", "undetermined"),
    ("Mira was visiting museums.", "Mira is visiting museums", "undetermined"),
    ("Mira has visited museums.", "Mira visits museums", "undetermined"),
    ("Mira visits museums.", "Mira has visited museums", "undetermined"),
    ("Mira has visited museums.", "Mira has visited museums", "yes"),
    ("Mira used to visit museums.", "Mira visits museums", "undetermined"),
    ("Mira used to visit museums.", "Mira used to visit museums", "yes"),
    ("Mira usually visits museums.", "Mira regularly visits museums", "undetermined"),
    ("Mira visits museums regularly.", "Mira regularly visits museums", "yes"),
    ("Mira rarely visits museums.", "Mira never visits museums", "no"),
    ("Mira rarely visits museums.", "Mira usually visits museums", "undetermined"),
    ("Mira does not usually visit museums.", "Mira usually visits museums", "no"),
    ("Mira does not usually visit museums.", "Mira never visits museums", "undetermined"),
    ("Mira never visits museums.", "Mira usually visits museums", "no"),
    ("Mira never visits museums.", "Mira visits museums every week", "no"),
    ("Mira never visits museums.", "Nora visits museums every week", "undetermined"),
    ("Mira visits museums every month.", "Mira visits museums every week", "undetermined"),
    ("Mira visits museums on Fridays.", "Mira visits museums on Friday", "undetermined"),
    ("Mira visits museums on Friday.", "Mira visits museums on Fridays", "undetermined"),
    ("Mira visits museums every Friday.", "Mira visits museums every Monday", "undetermined"),
    ("Mira usually visits museums in Paris on Fridays.",
     "Mira usually visits museums in Rome on Fridays", "undetermined"),
    ("Mira usually visits museums in Paris on Fridays.",
     "Mira usually visits museums in Paris", "undetermined"),
    ("Mira usually visits museums in Paris on Fridays.",
     "Mira usually visits museums on Fridays", "undetermined"),
    ("Mira visits museums on Fridays. Mira visits museums in Paris.",
     "Mira visits museums in Paris on Fridays", "undetermined"),
    ("Every teacher usually visits museums. Nora is a teacher.",
     "Nora usually visits museums", "yes"),
    ("Every teacher usually visits museums. Nora is a teacher.",
     "Nora visits museums", "undetermined"),
    ("No teachers usually visit museums. Nora is a teacher.",
     "Nora usually visits museums", "no"),
    ("No teachers usually visit museums. Nora is a teacher.",
     "Nora never visits museums", "undetermined"),
    ("Every teacher visits museums every week.",
     "some teachers visit museums every week", "undetermined"),
    ("Some teachers visit museums every week.",
     "all teachers visit museums every week", "undetermined"),
    ("Every teacher visits museums.", "all teachers visit museums", "yes"),
    ("No teachers visit museums.", "some teachers visit museums", "no"),
    ("No teachers visited museums.", "some teachers visit museums", "undetermined"),
    ("No teacher visited museums. Nora was a teacher.", "Nora visited museums", "no"),
    ("No teachers visited museums. Nora is a teacher.", "Nora visits museums", "undetermined"),
    ("Some teachers visited museums.", "some teachers visited museums", "yes"),
    ("Every teacher visited museums.", "all teachers visited museums", "yes"),
    ("Every teacher visited museums.", "every teacher visits museums", "undetermined"),
    ("Nora was a teacher. Nora visited museums.", "some teacher visited museums", "yes"),
    ("Nora is a teacher. Nora visits museums.", "some teacher visits museums", "yes"),
    ("Nora is a teacher. Nora visits museums.", "no teacher visits museums", "no"),
    ("Nora was a teacher. Nora visited museums.", "a teacher visited museums", "yes"),
    ("Nora is a teacher. Nora visits museums today.", "a teacher visits museums today", "yes"),
    ("Nora is a teacher. Nora is visiting museums.", "a teacher is visiting museums", "yes"),
    ("Nora was a teacher. Nora used to visit museums.", "a teacher used to visit museums", "yes"),
    ("Nora is a teacher. Nora has visited museums.", "a teacher has visited museums", "yes"),
])
def test_activity_scope(project, evidence, claim, expected):
    result = ask(project, evidence, claim)
    assert not result.answer.clarification
    assert result.value == expected


U = "undetermined"


@pytest.mark.parametrize("story,simple,habit,law", [
    ("Mira is a teacher. Mira visits museums. Nora is a teacher. Nora does not visit museums.",
     "yes", U, "no"),
    ("Mira is a teacher. Mira visits museums. Mira visits museums.", "yes", U, U),
    ("Mira is a teacher. Mira visits museums today. Mira visited museums.", U, U, U),
    ("Mira is a teacher. Mira usually visits museums.", U, "yes", U),
    ("Mira is a teacher. Mira visits museums every week.", U, "yes", U),
    ("Mira is a teacher. Mira visits museums on Fridays.", U, "yes", U),
    ("Mira is a teacher. Mira visits museums on Friday.", U, U, U),
    ("Mira is a teacher. Mira used to visit museums.", U, U, U),
    ("Mira is a teacher. Mira does not usually visit museums.", U, U, U),
    ("Mira is a teacher. Mira never visits museums.", U, U, U),
    ("Mira is a teacher. Nora habitually visits museums.", U, U, U),
    ("Mira was a teacher. Mira regularly visits museums.", U, U, U),
    ("Mira is a teacher. Mira visits museums in Paris every week.", U, U, U),
    ("Some teachers usually visit museums.", U, "yes", U),
    ("Every teacher visits museums.", U, U, "yes"),
    ("No teachers visit museums.", "no", U, U),
    ("A teacher visits museums.", U, U, U),
])
def test_quantification_is_independent_of_the_evidence(project, story, simple, habit, law):
    claim = "a teacher visits museums"
    undecided = ask(project, story, claim)
    assert not undecided.answer.committed
    assert undecided.answer.clarification.selected is None
    choices = [option.id for option in undecided.answer.clarification.options]
    assert choices == ["existential", "habitual", "class-wide", "generic"]
    for choice, expected in zip(choices, (simple, habit, law, U), strict=True):
        decided = ask(project, story, claim, choice)
        assert decided.value == expected
        assert decided.store.facts == undecided.store.facts
        assert decided.log.journal.observations == undecided.log.journal.observations


@pytest.mark.parametrize("predicate", [
    "usually visits museums", "visits museums every month", "visits museums on Fridays",
    "usually visits museums on Fridays",
])
def test_marked_habits_still_require_a_quantifier(project, predicate):
    claim = "a teacher " + predicate
    story = f"Mira is a teacher. Mira {predicate}."
    choice = ask(project, story, claim).answer.clarification
    expected = ["existential", "class-wide"]
    if predicate == "usually visits museums":
        expected.append("generic")
        assert ask(project, story, claim, "generic").value == U
    assert [option.id for option in choice.options] == expected
    assert ask(project, story, claim, "existential").value == "yes"
    assert ask(project, story, claim, "class-wide").value == U
    assert ask(project, story, "every teacher " + predicate).value == U
    assert ask(project, story, "a teacher visits museums", "habitual").value == "yes"


@pytest.mark.parametrize("a,b", [
    ("Mira never visits museums.", "Mira visits museums every week."),
    ("Mira visits museums on Fridays.", "Mira never visits museums."),
    ("Mira usually visits museums.", "Mira does not usually visit museums."),
])
def test_contradiction_quarantines_both_orders(project, a, b):
    for story in (a + " " + b, b + " " + a):
        result = ask(project, story, "Mira usually visits museums")
        assert result.store.collisions and not result.answer.committed


def test_activity_restrictions_are_explanations_not_new_events(project):
    claim = "Mira usually visits museums in Paris on Fridays"
    text = f"{claim}. Is it true that {claim}?"
    result = solve(text, project.registry)
    fact, = result.store.by_kind(Atom)
    assert fact.pred == VerbalPredicate("visit museum in paris", "habitual", "usually", "on friday")
    trace = trace_project(project, TraceBody(text=text))
    json.dumps(trace)
    field = trace["deixis"]["field"]
    period, = field["time"]["periods"]
    locus, = field["place"]["loci"]
    assert period["role"] == "activity-scope" and period["event"] is None
    assert period["recurrence"] == "on friday" and period["frequency"] == "usually"
    assert locus["role"] == "activity-restriction" and locus["object"] == "paris"
    assert locus["activity"] == fact.pred.phrase and locus["event"] is None
    assert trace["semantic"]["facts"][0]["fields"]["aspect"] == "habitual"
    step, = trace["semantic"]["proof"]["steps"]
    assert step["rule"] == "verbal-evidence"
    assert [f["id"] for f in step["evidence"]] == ["f0"]


def test_proof_keeps_real_support_for_less_specific_habit(project):
    text = ("Mira is a teacher. Mira visits museums every week. "
            "Is it true that a teacher visits museums?")
    assert trace_project(project, TraceBody(text=text))["semantic"]["proof"] is None
    trace = trace_project(project, TraceBody(text=text, interpretation="habitual"))
    sem = trace["semantic"]
    assert sem["interpretation"]["query"]["fields"]["aspect"] == "habitual"
    assert sem["proof"]["interpretation"] == sem["interpretation"]
    assert sem["facts"][1]["fields"]["recurrence"] == "every week"
    step, = sem["proof"]["steps"]
    assert [f["id"] for f in step["evidence"]] == ["f0", "f1"]
