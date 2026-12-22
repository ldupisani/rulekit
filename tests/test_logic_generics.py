"""Synthetic tests of strict laws, generic claims and local exceptions."""
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/scratch"))


def ask(project, story, claim, choice=None):
    return solve(f"{story} Is it true that {claim}?", project.registry, interpretation=choice)


@pytest.mark.parametrize("law,witness", [
    ("Every teacher visits museums.", "Mira is a teacher. Mira does not visit museums."),
    ("No teachers visit museums.", "Mira is a teacher. Mira visits museums."),
    ("All dogs are friendly.", "Rex is a dog. Rex is not friendly."),
    ("Every teacher usually visits museums.", "Mira is a teacher. Mira does not usually visit museums."),
])
def test_strict_law_conflicts_with_counterexample(project, law, witness):
    for story in (f"{law} {witness}", f"{witness} {law}"):
        result = ask(project, story, law[:-1].lower())
        assert result.store.collisions and result.store.quarantined
        assert result.answer.kind == "decline"


def test_past_counterexample_does_not_refute_present_law(project):
    result = ask(project, "Every teacher visits museums. Mira was a teacher. Mira did not visit museums.",
                 "every teacher visits museums")
    assert result.value == "yes" and not result.store.collisions


@pytest.mark.parametrize("story,claim,expected", [
    ("Dogs are typically friendly. Rex is a dog.", "Rex is friendly", "undetermined"),
    ("Dogs are typically friendly. Rex is a dog.", "Rex is typically friendly", "undetermined"),
    ("Dogs are typically friendly. Rex is not typically friendly.", "Rex is a dog", "undetermined"),
    ("Dogs are typically friendly. Rex is a dog. Rex is not friendly.", "dogs are typically friendly", "yes"),
    ("Dogs are typically friendly. Rex is a dog. Rex is not friendly.", "all dogs are friendly", "no"),
    ("Dogs are typically friendly.", "all dogs are friendly", "undetermined"),
    ("Dogs are typically friendly.", "some dogs are friendly", "undetermined"),
    ("Dogs are typically friendly. All puppies are dogs.", "puppies are typically friendly", "undetermined"),
    ("Rex is a dog. Rex is friendly. Max is a dog. Max is friendly.", "dogs are typically friendly", "undetermined"),
    ("Dogs are typically not friendly.", "dogs are not typically friendly", "undetermined"),
    ("Dogs are not typically friendly.", "dogs are typically friendly", "no"),
    ("Dogs are typically friendly.", "dogs are not typically friendly", "no"),
    ("Teachers typically visit museums.", "teachers tend to visit museums", "yes"),
    ("A typical teacher visits museums.", "teachers typically visit museums", "yes"),
    ("Teachers typically visit museums.", "teachers do not typically visit museums", "no"),
    ("Teachers typically do not visit museums.", "teachers do not typically visit museums", "undetermined"),
    ("Teachers typically visit museums.", "teachers typically visited museums", "undetermined"),
    ("Teachers typically visited museums.", "teachers typically visit museums", "undetermined"),
    ("Teachers typically visit museums.", "some teachers visit museums", "undetermined"),
    ("Every teacher visits museums.", "teachers typically visit museums", "undetermined"),
    ("Teachers typically visit museums. Mira is a teacher.", "Mira visits museums", "undetermined"),
    ("Teachers typically visit museums. Mira is a teacher.", "Mira usually visits museums", "undetermined"),
    ("Teachers generally visit museums. Nora does not visit museums.", "Nora is a teacher", "undetermined"),
    ("Teachers typically visit museums. Mira is a teacher. Mira does not visit museums.",
     "teachers typically visit museums", "yes"),
    ("Teachers typically visit museums. Mira is a teacher. Mira does not visit museums.",
     "every teacher visits museums", "no"),
    ("Teachers typically visit museums regularly.", "teachers typically visit museums often", "undetermined"),
    ("Teachers typically visit museums every week.", "teachers typically visit museums every month", "undetermined"),
])
def test_characteristic_is_exact_and_exception_tolerant(project, story, claim, expected):
    result = ask(project, story, claim)
    assert result.value == expected
    assert not result.store.collisions


@pytest.mark.parametrize("law,exception", [
    ("Teachers typically visit museums.", "Mira is a teacher. Mira does not visit museums."),
    ("Dogs are typically friendly.", "Rex is a dog. Rex is not friendly."),
])
def test_exception_explains_compatibility_without_supporting_claim(project, law, exception):
    from rulekit.server.api import TraceBody, trace_project

    for story in (law + " " + exception, exception + " " + law, law + " " + exception + " " + law):
        t = trace_project(project, TraceBody(text=f"{story} Is it true that {law[:-1].lower()}?"))
        assert t["answer"]["value"] == "yes"
        support, detail = t["semantic"]["proof"]["steps"]
        assert support["rule"] == "generic-evidence" and len(support["evidence"]) == 1
        assert detail["rule"] == "compatible-exception" and len(detail["evidence"]) == 2
        assert {e["id"] for e in detail["evidence"]}.isdisjoint(e["id"] for e in support["evidence"])


def test_strict_conflict_and_explicit_denial_are_distinct(project):
    yes, no = "Dogs are typically friendly.", "Dogs are not typically friendly."
    for story in (yes + " " + no, no + " " + yes):
        result = ask(project, story, "dogs are typically friendly")
        assert result.store.collisions and result.answer.kind == "decline"


def test_no_cross_class_place_period_or_participant_projection(project):
    import json
    from rulekit.server.api import TraceBody, trace_project

    claim = "teachers in Rome typically visit museums in Paris on Fridays"
    story = "Teachers in Rome typically visit museums in Paris on Fridays."
    t = trace_project(project, TraceBody(text=f"{story} Is it true that {claim}?"))
    json.dumps(t)
    assert t["answer"]["value"] == "yes"
    fact, = t["semantic"]["facts"]
    fields = fact["fields"]
    assert fact["type"] == "Generic" and fields["genericity"] == "typical"
    assert fields["cls"] == "teacher in rome" and fields["pred"] == "visit museum in paris"
    assert fields["recurrence"] == "on friday" and fields["perspective"] == "present"
    field = t["deixis"]["field"]
    assert not field["person"]["candidates"]
    period, = field["time"]["periods"]
    assert period["role"] == "class-scope" and period["recurrence"] == "on friday"
    places = field["place"]["loci"]
    assert [(p["role"], p["object"]) for p in places] == [
        ("class-location", "rome"), ("predicate-location", "paris"),
    ]
    assert all(p["event"] is None and p["sentence"] == 0 for p in [period, *places])
    for other in (
        claim.replace("Rome", "London"), claim.replace("Paris", "London"),
        claim.replace("Fridays", "Mondays"), claim.replace(" in Rome", ""),
        claim.replace(" in Paris", ""), claim.replace(" on Fridays", ""),
        "Mira visits museums in Paris on Fridays", "Mira is in Paris",
        "every teacher in Rome visits museums in Paris on Fridays",
    ):
        result = ask(project, story + " Mira is a teacher in Rome.", other)
        assert result.value == "undetermined", other


def test_reading_policy_belongs_to_project_and_fingerprint(project, tmp_path):
    import os
    from rulekit.data.project import ValidationSession
    from rulekit.kernel.model import Generic, Quantified, UnresolvedClassClaim

    session = ValidationSession()
    fingerprints = set()
    for mode, fact_type, answer, tendency in [
        ("formal", Quantified, "yes", "undetermined"),
        ("ordinary", UnresolvedClassClaim, "undetermined", "undetermined"),
        ("generic", Generic, "undetermined", "yes"),
    ]:
        root = tmp_path / mode
        root.mkdir()
        packs = [os.path.relpath(p.root, root) for p in project.packs]
        (root / "project.yaml").write_text(
            f"format: rulekit/project@1\nname: example\npacks: {packs}\nbare_plural_reading: {mode}\n"
        )
        loaded = session.project(root)
        fingerprints.add(loaded.registry.fingerprint)
        story = "Teachers visit museums. Mira is a teacher."
        result = ask(loaded, story, "Mira visits museums")
        assert result.value == answer and result.store.by_kind(fact_type)
        assert ask(loaded, story, "teachers typically visit museums").value == tendency
        assert ask(loaded, "Every teacher visits museums. Mira is a teacher.", "Mira visits museums").value == "yes"
        assert ask(loaded, "Teachers typically visit museums.", "every teacher visits museums").value == "undetermined"
        assert ask(loaded, "Dogs are friendly. Rex is a dog.", "Rex is friendly").value == answer
    assert len(fingerprints) == 3
    assert project.registry.bare_plural_reading == "ordinary"


@pytest.mark.parametrize("story,claim", [
    ("Teachers usually visit museums. Mira is a teacher.", "Mira usually visits museums"),
    ("Teachers normally visit museums. Mira is a teacher.", "Mira visits museums"),
    ("Dogs are usually friendly. Rex is a dog.", "Rex is usually friendly"),
])
def test_frequency_cannot_be_silently_distributed_over_members(project, story, claim):
    from rulekit.kernel.model import UnresolvedClassClaim

    result = ask(project, story, claim)
    unresolved, = result.store.by_kind(UnresolvedClassClaim)
    assert result.value == "undetermined" and unresolved.readings == ("class-wide", "generic")


def test_confirming_a_question_does_not_reinterpret_its_premise(project):
    text = "Teachers typically visit museums. Is it true that a teacher visits museums?"
    waiting = solve(text, project.registry)
    assert not waiting.answer.committed
    assert [o.id for o in waiting.answer.clarification.options] == [
        "existential", "habitual", "class-wide", "generic",
    ]
    for reading in ("existential", "habitual", "class-wide", "generic"):
        decided = solve(text, project.registry, interpretation=reading)
        assert decided.value == ("yes" if reading == "generic" else "undetermined")
        assert decided.store.facts == waiting.store.facts
        assert decided.log.journal.observations == waiting.log.journal.observations
    ambiguous = "Teachers usually visit museums."
    for reading in ("generic", "class-wide"):
        assert ask(project, ambiguous, "teachers usually visit museums", reading).value == "undetermined"
