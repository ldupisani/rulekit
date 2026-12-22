"""Reading a class does not select its distribution or introduce a participant."""
from dataclasses import replace
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve
from rulekit.kernel.model import Conditional, Quantified, QuantifiedDisjunction, UnresolvedClassClaim


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/scratch"))


def answer(project, story, claim, mode="ordinary", **kwargs):
    return solve(f"{story} Is it true that {claim}?",
                 replace(project.registry, bare_plural_reading=mode), **kwargs)


@pytest.mark.parametrize("story,claim", [
    ("Teachers who are artists are friendly. Mira is a teacher. Mira is an artist.", "Mira is friendly"),
    ("Teachers are friendly or smart. Mira is a teacher. Mira is not friendly.", "Mira is smart"),
    ("Doctors are either artists or writers. Nora is a doctor. Nora is not an artist.", "Nora is a writer"),
])
def test_compound_laws_require_licensed_scope(project, story, claim):
    for mode in ("ordinary", "generic"):
        result = answer(project, story, claim, mode)
        assert result.value == "undetermined"
        assert result.store.by_kind(UnresolvedClassClaim)
    assert answer(project, story, claim, "formal").value == "yes"


@pytest.mark.parametrize("story", [
    "Teachers who are artists are typically friendly.",
    "Teachers are typically friendly or smart.",
])
def test_marker_cannot_become_a_strict_branch(project, story):
    for mode in ("formal", "ordinary", "generic"):
        result = answer(project, story + " Mira is a teacher. Mira is an artist. Mira is not smart.",
                        "Mira is typically friendly", mode)
        assert not result.answer.committed
        assert not any(isinstance(f, (Conditional, Quantified, QuantifiedDisjunction))
                       for f in result.store.facts)


def test_class_emissions_are_reviewed(project):
    from rulekit.validation.inventory import approved

    expected = approved("logic-class-scope")
    actual = {}
    for rule in project.registry.rules:
        if not rule.id.startswith("logic/"):
            continue
        for emission in rule.emits:
            if emission.fact in {"quantified", "conditional", "quantified_disjunction", "existential", "generic"}:
                actual[rule.id] = emission.bare_class or emission.fact
                first = rule.match["sentence"][0]
                if first.type == "bare_plural" or first.plural_class:
                    assert emission.bare_class or emission.fact in {"generic", "existential"}
    assert actual == expected


def test_local_choices_and_duplicate_occurrences(project):
    from rulekit.server.api import TraceBody, trace_project

    story = "Teachers visit museums. Teachers visit museums."
    question = " Is it true that teachers visit museums?"
    def trace(readings, choice):
        return trace_project(project, TraceBody(text=story + question, premise_readings=readings,
                                                interpretation=choice))
    first, second = trace({}, None)["premise_readings"]
    assert first["id"] != second["id"] and not first["selected"]
    assert trace({}, "generic")["answer"]["value"] == "undetermined"
    readings = {first["id"]: "generic"}
    generic = trace(readings, "generic")
    strict = trace(readings, "class-wide")
    assert generic["answer"]["value"] == "yes"
    assert strict["answer"]["value"] == "undetermined"
    assert generic["premise_readings"][0]["origin"] == "confirmed"
    assert generic["premise_readings"][1]["selected"] is None
    assert generic["deixis"] == strict["deixis"]
    assert trace({**readings, second["id"]: "class-wide"}, "class-wide")["answer"]["value"] == "yes"
    with pytest.raises(ValueError, match="stale"):
        solve("Artists visit museums." + question, project.registry, premise_readings=readings)
    with pytest.raises(ValueError, match="unsupported"):
        solve(story, project.registry, premise_readings={first["id"]: "invented"})


def test_confirmed_law_stays_at_its_explicit_perspective(project):
    story = "Teachers visit museums."
    key, = solve(story, project.registry).document.class_readings
    past = " Mira was a teacher. Is it true that Mira visited museums?"
    r = solve(story + past, project.registry, premise_readings={key: "class-wide"})
    assert r.value == "undetermined"
    assert answer(project, story + " Mira was a teacher.", "Mira visited museums", "formal").value == "yes"
    assert solve(story + " Mira is a teacher. Is it true that Mira visits museums?",
                 project.registry, premise_readings={key: "class-wide"}).value == "yes"


@pytest.mark.parametrize("sentence,direct,embedded", [
    ("Teachers visit museums.", "Do teachers visit museums?", "teachers visit museums"),
    ("Doctors are friendly.", "Are doctors friendly?", "doctors are friendly"),
    ("Dogs are not friendly.", "Are dogs not friendly?", "dogs are not friendly"),
    ("Artists do not visit parks.", "Do artists not visit parks?", "artists do not visit parks"),
    ("Doctors have tickets.", "Do doctors have tickets?", "doctors have tickets"),
    ("Teachers are in Paris.", "Are teachers in Paris?", "teachers are in Paris"),
    ("Doctors visit museums every week.", "Do doctors visit museums every week?",
     "doctors visit museums every week"),
    ("Artists in Rome inspect parks in Paris on Fridays.",
     "Do artists in Rome inspect parks in Paris on Fridays?",
     "artists in Rome inspect parks in Paris on Fridays"),
    ("Teachers in Rome are not friendly.", "Are teachers in Rome not friendly?", "teachers in Rome are not friendly"),
    ("Teachers in Rome are in Paris.", "Are teachers in Rome in Paris?", "teachers in Rome are in Paris"),
    ("Teachers are not in Paris.", "Are teachers not in Paris?", "teachers are not in Paris"),
    ("Teachers are usually in Paris.", "Are teachers usually in Paris?", "teachers are usually in Paris"),
    ("Doctors in Rome are friendly.", "Are doctors in Rome friendly?", "doctors in Rome are friendly"),
    ("Teachers usually visit museums.", "Do teachers usually visit museums?", "teachers usually visit museums"),
])
def test_each_supported_scope_has_the_same_direct_and_embedded_ask(project, sentence, direct, embedded):
    reg = project.registry
    premise = solve(sentence, reg)
    reading, = premise.document.class_readings.values()
    assert reading.selected is None
    for question in (direct, f"Is it true that {embedded}?"):
        text = sentence + " " + question
        waiting = solve(text, reg)
        assert not waiting.question.deficiencies()
        assert not waiting.answer.committed
        assert tuple(o.id for o in waiting.answer.clarification.options) == reading.options
        for choice in reading.options:
            # Even a verbatim echo of an ambiguous premise cannot decide its meaning.
            unchanged = solve(text, reg, interpretation=choice)
            assert unchanged.value == "undetermined"
            assert unchanged.store.facts == waiting.store.facts
            assert unchanged.log.journal.observations == waiting.log.journal.observations
            choices = {reading.id: choice}
            confirmed = solve(text, reg, premise_readings=choices, interpretation=choice)
            assert confirmed.value == "yes"
            assert confirmed.answer.proof
            assert confirmed.store.facts[0].provenance.class_reading.selected == choice
            for other in reading.options:
                if choice != other:
                    assert solve(text, reg, premise_readings=choices, interpretation=other).value == "undetermined"


def test_class_frequency_and_exception_are_independent(project):
    story = "Teachers typically visit museums. Mira is a teacher. Mira does not visit museums."
    for text in ("Do teachers visit museums?", "Is it true that teachers visit museums?"):
        question = story + " " + text
        assert solve(question, project.registry).answer.clarification
        assert solve(question, project.registry, interpretation="generic").value == "yes"
        assert solve(question, project.registry, interpretation="class-wide").value == "no"
    assert solve(story + " Do all teachers visit museums?", project.registry).value == "no"
    assert solve(story + " Do teachers typically visit museums?", project.registry).value == "yes"


@pytest.mark.parametrize("sentence,question,other", [
    ("Teachers visited museums yesterday.", "Did teachers visit museums yesterday?",
     "Did teachers visit museums today?"),
    ("Artists inspected parks on Friday.", "Is it true that artists inspected parks on Friday?",
     "Did artists inspect parks on Monday?"),
    ("Teachers are visiting museums.", "Are teachers visiting museums?", "Were teachers visiting museums?"),
    ("Doctors were inspecting parks.", "Is it true that some doctors were inspecting parks?",
     "Did doctors inspect parks?"),
])
def test_anonymous_occurrence_never_supplies_an_identity(project, sentence, question, other):
    from rulekit.kernel.model import Atom, Existential

    for mode in ("formal", "ordinary", "generic"):
        reg = replace(project.registry, bare_plural_reading=mode)
        hit = solve(sentence + " " + question, reg)
        assert hit.value == "yes" and not hit.question.deficiencies()
        assert hit.store.by_kind(Existential)
        assert not hit.store.by_kind(Atom) and not hit.store.by_kind(Quantified)
        assert solve(sentence + " " + other, reg).value == "undetermined"
        assert not hit.document.premise_readings
        key, = hit.document.class_readings
        with pytest.raises(ValueError, match="no selectable scope"):
            solve(sentence, reg, premise_readings={key: "class-wide"})


def test_spatial_roles_survive_all_selections(project):
    from rulekit.server.api import TraceBody, trace_project

    story = "Teachers in Rome visit museums in Paris on Fridays."
    question = " Do teachers in Rome visit museums in Paris on Fridays?"
    key, = solve(story, project.registry).document.class_readings
    for reading in (None, "existential", "class-wide", "generic"):
        choices = {key: reading} if reading else {}
        t = trace_project(project, TraceBody(text=story + question, premise_readings=choices,
                                              interpretation=reading))
        field = t["deixis"]["field"]
        assert not field["person"]["candidates"]
        places = field["place"]["loci"]
        assert [(r["role"], r["object"]) for r in places] == [
            ("class-location", "rome"), ("predicate-location", "paris"),
        ]
        scope, = field["time"]["periods"]
        assert scope["recurrence"] == "on friday" and scope["perspective"] == "present"
        assert all(row["event"] is None and row["sentence"] == 0 for row in [scope, *places])
        for different in (question.replace("Rome", "London"), question.replace("Paris", "London"),
                          question.replace("Fridays", "Mondays"), question.replace(" in Rome", ""),
                          question.replace(" in Paris", "")):
            assert not solve(story + different, project.registry, premise_readings=choices,
                             interpretation=reading).answer.committed


def test_location_is_neither_a_person_nor_a_named_observation(project):
    from rulekit.server.api import TraceBody, trace_project

    story = "Teachers are in Paris."
    key, = solve(story, project.registry).document.class_readings
    for reading in (None, "existential", "class-wide", "generic"):
        choices = {key: reading} if reading else {}
        trace = trace_project(project, TraceBody(text=story + " Are teachers in Paris?",
                                                  premise_readings=choices, interpretation=reading))
        field = trace["deixis"]["field"]
        assert not field["person"]["candidates"]
        place, = field["place"]["loci"]
        assert place["role"] == "predicate-location" and place["object"] == "paris"
        named = story + " Mira is a teacher. Is it true that Mira is in Paris?"
        assert solve(named, project.registry, premise_readings=choices).value == (
            "yes" if reading == "class-wide" else "undetermined"
        )
        past = story + " Mira was a teacher. Is it true that Mira was in Paris?"
        assert solve(past, project.registry, premise_readings=choices).value == "undetermined"
        some = solve(story + " Are some teachers in Paris?", project.registry, premise_readings=choices)
        assert some.value == ("yes" if reading == "existential" else "undetermined")


@pytest.mark.parametrize("sentence", [
    "The teachers visited museums.", "Three teachers visited museums.", "Mira's teachers visited museums.",
    "Teachers visited museums on Fridays.", "Teachers are not visiting museums.",
    "Doctors and artists are in Paris.", "They are in Paris.", "The dogs are friendly.",
])
def test_rejects_fragments_and_non_bare_subjects(project, sentence):
    assert not solve(sentence, project.registry).document.class_readings


def test_taxonomy_and_characteristics_require_independent_evidence(project):
    for pred in ("animals", "friendly"):
        text = f"Dogs are {pred}. Are dogs {pred}?"
        result = solve(text, project.registry)
        assert result.answer.clarification
        assert result.document.class_readings
        assert result.value is None
    story = "All dogs are animals. Rex is a dog."
    assert solve(story + " Are all dogs animals?", project.registry).value == "yes"
    assert solve(story + " Is it true that Rex is an animal?", project.registry).value == "yes"


def test_no_induction_or_conflict_repair(project):
    for story in ("Dogs are friendly. Rex is a dog. Rex is not friendly.",
                  "Rex is not friendly. Rex is a dog. Dogs are friendly."):
        key, = solve(story, project.registry).document.class_readings
        for choice, expected in [(None, "undetermined"), ("generic", "yes"), ("class-wide", None)]:
            result = solve(story + " Are dogs typically friendly?", project.registry,
                           premise_readings={key: choice} if choice else {})
            assert result.value == expected
            assert bool(result.store.collisions) == (choice == "class-wide")


def test_time_anchor_survives_without_current_whereabouts(project):
    from rulekit.kernel.model import EventTime
    from rulekit.server.api import TraceBody, trace_project

    text = "Teachers are in Paris today. Mira was a teacher. Is it true that Mira was in Paris today?"
    for mode in ("ordinary", "formal", "generic"):
        p = replace(project, registry=replace(project.registry, bare_plural_reading=mode))
        r = solve(text, p.registry)
        assert r.value == "undetermined" and not r.store.by_kind(EventTime)
        field = trace_project(p, TraceBody(text=text))["deixis"]["field"]
        scope, = field["time"]["periods"]
        assert scope["anchor"] == "today" and scope["perspective"] == "present"
        assert field["place"]["loci"][0]["object"] == "paris"


def test_location_predicate_is_disjoint_only_from_incompatible_spans(project):
    from rulekit.data.schemas import MatchToken
    from rulekit.lint.overlap import _tokens_intersect

    def token(role):
        return MatchToken(slot="x", span=True, span_location=role)
    for role in ("whole", "attached", "exclude_whole", None):
        assert _tokens_intersect(token(role), token(None), project.registry)
        assert _tokens_intersect(token(role), token(role), project.registry)
    for role in ("attached", "exclude_whole"):
        assert not _tokens_intersect(token("whole"), token(role), project.registry)
        assert not _tokens_intersect(token(role), token("whole"), project.registry)


@pytest.mark.parametrize("subject", ["Teachers", "Some teachers", "All teachers"])
def test_locations_remain_restrictions_for_explicit_and_implicit_scopes(project, subject):
    from rulekit.kernel.model import LocationEvent, VerbalRelation
    from rulekit.server.api import TraceBody, trace_project

    story = f"{subject} in Rome are in Paris."
    result = solve(story, project.registry)
    choices = [{}]
    for reading in result.document.class_readings.values():
        choices.extend({reading.id: choice} for choice in reading.options)
    for choice in choices:
        store = solve(story, project.registry, premise_readings=choice).store
        assert not store.by_kind(LocationEvent) and not store.by_kind(VerbalRelation)
        assert not store.references
        field = trace_project(project, TraceBody(text=story, premise_readings=choice))["deixis"]["field"]
        assert not field["person"]["candidates"]
        assert [(row["role"], row["object"]) for row in field["place"]["loci"]] == [
            ("class-location", "rome"), ("predicate-location", "paris")
        ]


@pytest.mark.parametrize("sentence,question", [
    ("Teachers were typically in Paris.", "Is it true that teachers were typically in Paris?"),
    ("Teachers are typically not in Paris.", "Are teachers typically not in Paris?"),
    ("Teachers are not typically in Paris.", "Are teachers not typically in Paris?"),
    ("A typical teacher is in Paris.", "Is it true that a typical teacher is in Paris?"),
])
def test_marked_locations_do_not_lose_explicit_evidence(project, sentence, question):
    result = solve(sentence + " " + question, project.registry)
    assert result.value == "yes"
    assert not any(r.options for r in result.document.class_readings.values())


def test_unknown_plural_class_cannot_become_a_person(project):
    from rulekit.server.api import TraceBody, trace_project

    field = trace_project(project, TraceBody(text="Wugs are animals."))["deixis"]["field"]
    assert not field["person"]["candidates"]
