"""The mixed suite checks complete readings. Each source must also be necessary."""
from dataclasses import replace
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import list_ask_availability, list_rule_availability
from rulekit.kernel.engine import solve
from rulekit.kernel.model import Atom
from rulekit.validation.generation_coverage import inspect_target


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/curated"))


@pytest.fixture(scope="module")
def examples(project):
    return {row["id"].removeprefix("mixed-"): row["text"] for row in project.suite_items()
            if row["id"].startswith("mixed-")}


@pytest.mark.parametrize("case,kind,unit", [
    ("count", "number", "book"), ("verdict", "verdict", "book"),
    ("statistic", "number", "book"), ("geometry", "number", "meter"),
    ("physics", "number", "newton"), ("chemistry", "number", "moles"),
    ("reference", "number", "kit"), ("allocation", "number", "newton"),
])
def test_proof_uses_the_actual_sources(project, examples, case, kind, unit):
    text = examples[case]
    result = solve(text, project.registry)
    answer = result.answer
    assert answer.kind == kind and answer.proof and not result.deficiencies()
    assert dict(answer.proof.query.fields)["unit"] == unit
    evidence = [f for step in answer.proof.steps for f in step.evidence]
    sentences = text.split(". ")
    assert {f.provenance.sentence for f in evidence if f.provenance.sentence >= 0} == set(range(len(sentences)-1))
    for i in range(len(sentences)-1):
        reduced = ". ".join(sentences[:i] + sentences[i+1:])
        control = solve(reduced, project.registry)
        assert not control.answer.committed or control.value != result.value, reduced


@pytest.mark.parametrize("case,old,new,expected", [
    ("count", "4 books", "5 books", 7),
    ("purchase", "4 books", "8 books", 2),
    ("purchase", "2 books", "3 books", 3),
    ("class", "Mira is a reader?", "Mira is not a reader?", "no"),
    ("class", "Mira is a reader?", "Mira is a doctor?", "undetermined"),
    ("verdict", "6 books", "7 books", "no"),
    ("verdict", "6 books", "at least 6 books", "yes"),
    ("verdict", "6 books", "at most 5 books", "no"),
    ("verdict", "6 books", "more than 6 books", "no"),
    ("verdict", "6 books", "fewer than 7 books", "yes"),
    ("restriction", "teacher.", "teacher at the university.", 4),
    ("restriction", "teacher.", "teacher at the park.", None),
    ("statistic", "4 books", "9 books", 8),
    ("statistic", "Nora and Otis", "Mira and Otis", None),
    ("geometry", "3 meters", "3.0 meters", 10),
    ("geometry", "4 meters", "400 centimeters", 10),
    ("geometry", "3 meters", "0 meters", None),
    ("geometry", "4 meters", "6 meters", 2 * 45**0.5),
    ("geometry", "identical blue", "identical red", None),
    ("physics", "weight", "mass", 6),
    ("physics", "3 kilograms", "500 grams", 9.8),
    ("physics", "Mira's", "Nora's", None),
    ("chemistry", "H2O", "H2S", 36.03 / (2 * 1.008 + 32.06)),
    ("chemistry", "H2O does", "H2S does", None),
    ("chemistry", "H2O", "XxO", None),
    ("reference", "2020", "2010", 65),
    ("reference", "2020", "2011", None),
    ("reference", " in 2020", "", None),
    ("allocation", "2020", "2010", 65 * 2 * 18.015 * .001 * 9.8),
    ("allocation", " in 2020", "", None),
    ("allocation", "H2O", "H2S", None),
    ("allocation", "2 samples", "3 samples", 67 * 3 * 18.015 * .001 * 9.8),
])
def test_change_one_operand_or_scope(project, examples, case, old, new, expected):
    text = examples[case]
    assert old in text
    result = solve(text.replace(old, new), project.registry)
    if expected is None:
        assert not result.answer.committed, result.answer
    elif isinstance(expected, str):
        assert result.value == expected, result.answer
    else:
        assert result.value == pytest.approx(expected), result.answer


@pytest.mark.parametrize("premise", [
    "Mira had 4 books.", "Mira has 4 books at the park.",
    "Mira has 4 red books.", "Nora has 4 books.", "Mira might have 4 books.",
    "Mira has 4 books. Mira has 6 books.", "Mira has 4 books. She gives 2 books to Nora.",
    "All teachers have 4 books. Mira was a teacher.",
    "All teachers have 4 books. Mira is not a teacher.",
])
def test_no_binary_verdict_from_incomplete_accounts(project, premise):
    for count in (3, 4):
        answer = solve(f"{premise} Is it true that Mira has {count} books now?", project.registry).answer
        assert answer.value not in {"yes", "no"}, answer


def test_opening_depends_on_the_selected_reading(project):
    text = "Nora buys 3 pens. Is it true that Nora has 3 pens now?"
    result = solve(text, project.registry)
    assert result.value == "yes"
    assert [a.id for a in result.answer.assumptions] == ["zero-opening-balance"]
    reg = replace(project.registry, assumption_reading="ordinary")
    pending = solve(text, reg).answer
    assert not pending.committed and pending.clarification
    confirmed = solve(text, reg, interpretation=pending.clarification.options[0].id)
    assert confirmed.value == "yes" and confirmed.answer.assumptions[0].origin == "confirmed"


def test_membership_is_question_local(project, examples):
    result = solve(examples["hypothesis"], project.registry)
    assert result.value == 4 and any(a.provenance.assumption for a in result.store.by_kind(Atom))
    control = solve(examples["hypothesis"].replace("If Mira is a teacher, how many books does she",
                                                  "How many books does Mira"), project.registry)
    assert not control.answer.committed and not control.store.by_kind(Atom)


@pytest.mark.parametrize("case, expected, sentences", [
    ("purchase", 2, {3}), ("class", "yes", {0, 2}), ("hypothesis", 4, {0, 1, 2}),
])
def test_each_ask_cites_only_its_own_sources(project, examples, case, expected, sentences):
    text = examples[case]
    result = solve(text, project.registry)
    assert result.value == expected and result.answer.proof
    assert {f.provenance.sentence for s in result.answer.proof.steps
            for f in s.evidence if f.provenance.sentence >= 0} == sentences
    if case != "hypothesis":
        parts = text.split(". ")
        for i in sentences:
            changed = solve(". ".join(parts[:i] + parts[i + 1:]), project.registry)
            assert changed.value != expected
        # The opening quantity law contributes to neither of these answers.
        without_opening = ". ".join(parts[:1] + parts[2:])
        assert solve(without_opening, project.registry).value == expected


def test_allocation_needs_each_domain_and_declared_scale(project, examples):
    reg = project.registry
    text = examples["allocation"]
    result = solve(text, reg)
    assert result.value == pytest.approx(23.657298)
    steps = {s.rule: dict(s.conclusion.fields) for s in result.answer.proof.steps}
    assert steps["reference-allocation"]["year"] == 2020
    assert steps["chemical-amount"]["value"] == 134
    assert steps["mass-conversion"]["kilograms"] == pytest.approx(2.41401)
    for key in ("reference", "atomic_masses", "chemical_formulas", "conversions", "quantity_formulas"):
        assert not solve(text, replace(reg, **{key: {}})).answer.committed, key


def test_discount_retains_the_actual_buyer_and_amount(project):
    premise = "Mira bought a table for $200 at a 10% discount."
    question = " How much did Mira pay?"
    result = solve(premise + question, project.registry)
    assert result.value == 180
    assert any(f.provenance.source == "arithmetic/discount-percent-noun"
               for step in result.answer.proof.steps for f in step.evidence)
    assert solve(premise.replace("10%", "25%") + question, project.registry).value == 150
    assert not solve(premise + question.replace("Mira", "Sara"), project.registry).answer.committed


@pytest.mark.parametrize("statement, expected", [
    ("She is given a discount of 10%.", 180),
    ("Mira received a discount of 10%.", 180),
    ("There is a discount of 10%.", 180),
    ("Sara is given a discount of 10%.", None),
    ("Sara got a 10% discount.", None),
    ("She is not given a discount of 10%.", None),
    ("She may be given a discount of 10%.", None),
    ("She is given a discount of 10% tomorrow.", None),
    ("She gets a discount of 10% on the desk.", None),
    ("Sara has a $20 discount.", None),
])
def test_detached_discount_requires_a_compatible_recipient_and_scope(project, statement, expected):
    text = f"Mira buys a table for $200. {statement} How much did Mira pay?"
    answer = solve(text, project.registry).answer
    assert answer.committed == (expected is not None)
    assert answer.value == expected


def test_additional_activity_cannot_be_discarded_as_a_restatement(project):
    statement = ("Nora's box weighs 100 pounds. It increased its weight to 2 times its starting weight. "
                 "She is able to sell the box for $4 per pound. ")
    question = "How much more is it worth?"
    assert solve(statement + question, project.registry).value == 400
    assert not solve(statement + "She bought a hotel. " + question, project.registry).answer.committed


def test_mixed_families_round_trip_in_ordinary_reading(project):
    targets = {
        "chemistry/uniform-formula-content",
        "logic-arithmetic/paired-leg-lengths",
        "logic-arithmetic/uniform-contained-count",
        "logic-arithmetic/uniform-object-mass",
        "reference/dated-population-allocation",
        "ask/holding-list-statistic",
        "ask/owned-aggregate-mass",
        "ask/owned-chemical-amount",
        "ask/allocated-material-weight",
        "ask/combined-opposite-length",
        "ask/exact-current-holding",
        "ask/minimum-current-holding",
        "ask/maximum-current-holding",
        "ask/comparative-current-holding",
    }
    rows = {row.id: row for row in (*list_rule_availability(project), *list_ask_availability(project))}
    for rule in (*project.registry.rules, *project.registry.asks):
        if rule.id in targets:
            row = inspect_target(project, rule, rows[rule.id])
            assert row["status"] == "clean" and row["samples"] == 3, row
            targets.remove(rule.id)
    assert not targets
