"""Synthetic controls for scoped logic generation and ordinary reading."""
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve
from rulekit.kernel.model import Atom, Quantified, UnresolvedClassClaim, VerbalRelation


@pytest.fixture(scope="module")
def reg():
    return load_project(Path("projects/scratch")).registry


@pytest.mark.parametrize("tail,claim", [
    ("then they visit parks", "Nora visits parks"),
    ("they visit parks", "Nora visits parks"),
    ("they read what Mira writes about music", "Nora reads what Mira writes about music"),
])
def test_restrictor_and_event_require_same_witness(reg, tail, claim):
    for support, expected in [
        ("Nora is a teacher.", "yes"), ("", "undetermined"),
        ("Nora is not a teacher.", "undetermined"), ("Mira is a teacher.", "undetermined"),
    ]:
        result = solve(
            f"If a teacher visits museums, {tail}. {support} Nora visits museums. "
            f"Is it true that {claim}?", reg, tracing=False,
        )
        assert result.value == expected


@pytest.mark.parametrize("determiner", ["Every", "Each"])
def test_distributive_determiner_requires_agreement(reg, determiner):
    result = solve(f"{determiner} teacher are artists. Mira is a teacher. "
                   "Is it true that Mira is an artist?", reg, tracing=False)
    assert not result.answer.committed
    assert not list(result.store.by_kind(Quantified))


@pytest.mark.parametrize("pronoun", ["they", "we", "you", "him"])
def test_equivalence_needs_singular_subject_anaphor(reg, pronoun):
    result = solve(f"Mira is either both a teacher and an artist or {pronoun} is neither. "
                   "Mira is a teacher. Is it true that Mira is an artist?", reg, tracing=False)
    assert not result.answer.committed


def test_plural_class_does_not_assert_a_named_actor(reg):
    result = solve("Novans visit museums.", reg, tracing=False)
    assert list(result.store.by_kind(UnresolvedClassClaim))
    assert not list(result.store.by_kind(Quantified))
    assert not list(result.store.by_kind(Atom))
    assert not list(result.store.by_kind(VerbalRelation))


@pytest.mark.parametrize("evidence,claim", [
    ("If Mira is not a teacher, then Mira is an artist. Mira was not a teacher.",
     "Mira was an artist"),
    ("Mira is either both a teacher and an artist or neither. Mira was a teacher.",
     "Mira was an artist"),
    ("If a teacher visits museums, they no longer visit parks. Mira was a teacher. "
     "Mira visited museums.", "Mira visited parks"),
    ("Mira is a teacher. Mira is an artist.", "a teacher was an artist"),
    ("Mira was a teacher. Mira is an artist.", "a teacher was an artist"),
    ("Mira was a teacher. Mira has a car.", "some teacher has a car"),
    ("Mira visited museums.", "Mira visits museums"),
    ("Mira visits museums.", "Mira visited museums"),
    ("There was a library near the park.", "some libraries are near the park"),
    ("A teacher will not visit museums. Mira is a teacher.", "Mira visits museums"),
    ("Teachers will either visit museums or inspect parks. Mira is a teacher. "
     "Mira does not visit museums.", "Mira inspects parks"),
    ("Mira is a teacher who works at Acme. Acme was a school.", "Mira does not work at a school"),
    ("Orion was a building built near Rome.", "Orion is a building built near Rome"),
    ("Some boxes were made by Mira.", "some boxes can be made by Mira"),
    ("Some boxes can be made by Mira.", "some boxes were made by Mira"),
])
def test_no_time_or_modality_transfer(reg, evidence, claim):
    result = solve(f"{evidence} Is it true that {claim}?", reg, tracing=False)
    assert result.value == "undetermined"


@pytest.mark.parametrize("evidence,claim", [
    ("Mira was a teacher. Mira visited museums.", "a teacher visited museums"),
    ("Mira was a teacher. Mira was an artist.", "a teacher was an artist"),
    ("Mira visited museums.", "Mira visited museums"),
    ("Orion is a building built near the park.", "Orion is a building built near the park"),
    ("Nora is a teacher. Nora visits museums.", "some teachers visit museums"),
])
def test_supported_perspective(reg, evidence, claim):
    assert solve(f"{evidence} Is it true that {claim}?", reg, tracing=False).value == "yes"


def test_reduced_passive_does_not_identify_an_indefinite_site(reg):
    result = solve("Orion is a building built near a park. "
                   "Is it true that Orion is a building built near the park?", reg, tracing=False)
    assert result.value == "undetermined"


def test_local_variables_are_distinct_from_discourse_antecedents(reg):
    result = solve(
        "Mira is an artist. If a teacher in Rome is a doctor, then they do not visit parks. "
        "If a teacher visits museums, they visit parks. Is it true that Mira visits parks?", reg,
    )
    assert result.value == "undetermined"
    variables = []
    for reading in result.premises[1:]:
        subject = next(u for u in reading.units if u.surface == "teacher")
        pronoun = next(u for u in reading.units if u.surface == "they")
        assert subject.features["local_binder"] == pronoun.features["local_binder"]
        assert not pronoun.features.get("referent")
        assert not pronoun.unmet()
        variables.append(subject.features["local_binder"])
    assert len(set(variables)) == 2
    assert len([o for o in result.log.journal.observations if o.dimension == "variable"]) == 2


@pytest.mark.parametrize("site,verdict", [("in Rome", "no"), ("in Lima", "undetermined"), ("", "undetermined")])
def test_qualified_class_stays_intact(reg, site, verdict):
    result = solve(
        f"If a teacher in Rome is a doctor, then they do not visit parks. Mira is a teacher {site}. "
        "Mira is a doctor. Is it true that Mira visits parks?", reg, tracing=False,
    )
    assert result.value == verdict


@pytest.mark.parametrize("sentence", ["Mira visit museums.", "Nora are artists.", "Ivo are not farmers."])
def test_disagreement_does_not_promote_a_name_to_a_class(reg, sentence):
    result = solve(sentence, reg, tracing=False)
    assert not any(isinstance(f, (Quantified, Atom, VerbalRelation)) for f in result.store.facts)


@pytest.mark.parametrize("event,present", [("read books", "reads books"), ("cut paper", "cuts paper")])
def test_singular_agreement_dates_an_invariant_past(reg, event, present):
    story = f"Nora {event}. "
    for claim, verdict in [(event, "yes"), (present, "undetermined")]:
        result = solve(f"{story}Is it true that Nora {claim}?", reg, tracing=False)
        assert result.value == verdict
        assert any(f.provenance.temporal_perspective == "past" for f in result.store.by_kind(Atom))


def test_invariant_spelling_does_not_date_a_plural_question(reg):
    result = solve("Mira was a teacher. Mira read books. Is it true that some teachers read books?",
                   reg, tracing=False)
    assert not result.answer.committed
