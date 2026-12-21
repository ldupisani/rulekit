"""Synthetic contracts for tense, polarity, aliases and passive evidence."""
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve
from rulekit.kernel.model import Atom
from rulekit.kernel.patterns import _ask_rank, match_ask, rule_specificity


@pytest.fixture(scope="module")
def reg():
    return load_project(Path("projects/scratch")).registry


def verdict(reg, story, claim):
    return solve(f"{story} Is it true that {claim}?", reg, tracing=False).value


@pytest.mark.parametrize("source,other", [("was", "is"), ("is", "was")])
@pytest.mark.parametrize("negation", ["", "not "])
def test_polarity_is_relative_to_the_embedded_clause(reg, source, other, negation):
    story = f"Mira {source} {negation}a teacher."
    assert verdict(reg, story, f"Mira {source} a teacher") == ("no" if negation else "yes")
    assert verdict(reg, story, f"Mira {other} a teacher") == "undetermined"
    assert verdict(reg, story, f"Mira {other} not a teacher") == "undetermined"


@pytest.mark.parametrize("story", [
    "Mira was a teacher. Mira is not a teacher.",
    "Mira is not a teacher. Mira was a teacher.",
])
def test_separate_periods_before_conflict_detection(reg, story):
    assert verdict(reg, story, "Mira was a teacher") == "yes"
    assert verdict(reg, story, "Mira is a teacher") == "no"
    assert verdict(reg, story, "Mira is not a teacher") == "yes"
    assert verdict(reg, "Mira is a teacher. Mira is not a teacher.", "Mira is a teacher") is None


@pytest.mark.parametrize("alias", ["Mira was known as Nora.", "Nora is also known as Mira."])
def test_alias_preserves_source_role_time_and_restrictions(reg, alias):
    story = alias + " Nora was a teacher."
    assert verdict(reg, story, "Mira is a teacher") == "undetermined"
    assert verdict(reg, story, "Mira was a teacher") == "yes"
    assert verdict(reg, story, "Mira was a teacher at a school") == "undetermined"
    assert verdict(reg, story, "Iris was a teacher") == "undetermined"
    assert verdict(reg, alias + " Nora is not a teacher.", "Mira is a teacher") == "no"


def test_appointment_does_not_supply_continuity(reg):
    story = "Mira was appointed as a teacher."
    assert verdict(reg, story, "Mira is a teacher") == "undetermined"
    assert verdict(reg, story, "Mira was a teacher") == "yes"
    assert verdict(reg, story + " Mira is a teacher.", "Mira is a teacher") == "yes"


def test_universal_instantiation_keeps_its_witness_time(reg):
    story = "Every dog is an animal. Rex was a dog."
    assert verdict(reg, story, "Rex was an animal") == "yes"
    assert verdict(reg, story, "Rex is an animal") == "undetermined"
    both = solve(story + " Rex is a dog.", reg, tracing=False)
    assert {f.provenance.temporal_perspective for f in both.store.by_kind(Atom)
            if f.pred == "animal"} == {"past", "present"}


@pytest.mark.parametrize("form", ["build", "builds", "building", "built"])
def test_only_participles_can_query_the_passive_agent(reg, form):
    story = "Nash built Orion. Nash is a farmer."
    assert verdict(reg, story, f"Orion is {form} by a farmer") == (
        "yes" if form == "built" else None
    )


def test_agent_class_evidence_cannot_cross_roles_or_time(reg):
    story = "Nash built Orion. Nash was a farmer. Iris is a farmer."
    assert verdict(reg, story, "Orion is built by a farmer") == "undetermined"
    assert verdict(reg, story, "Orion was built by a farmer") == "yes"


def test_grammatical_choices_preserve_existing_rank(reg):
    for text, name, consumed in [
        ("Mira is a teacher", "logic-embedded-copular", 8),
        ("Mira was not a teacher", "logic-embedded-copular-not", 9),
        ("Orion was built by a farmer", "logic-passive-agent", 11),
    ]:
        result = solve(f"Is it true that {text}?", reg, tracing=False)
        ask, _, match = match_ask(result.question, reg)
        assert ask.id == f"ask/{name}"
        assert _ask_rank(match, ask, reg) == (consumed, 0)
    expected = {"logic/alias-known-as": (5, 0, 0), "logic/enumeration-of-types": (7, 2, 0),
                "logic/passive-appointive-as": (5, 2, 0)}
    assert {r.id: rule_specificity(r, reg) for r in reg.rules if r.id in expected} == expected


def test_origin_is_a_historical_classification_not_current_presence(reg):
    story = "Orion was created in Rome."
    assert verdict(reg, story, "Orion was created in Rome") == "yes"
    assert verdict(reg, story, "Orion is in Rome") == "undetermined"
    assert verdict(reg, story, "Orion was created in Lima") == "undetermined"
    assert verdict(reg, "Mira was a teacher in Rome.", "Mira is a teacher in Rome") == "undetermined"


def test_intersective_role_and_class_consequences_keep_their_date(reg):
    story = "Mira was an architect after her promotion. Every architect is a designer."
    for noun in ("an architect", "a designer"):
        assert verdict(reg, story, f"Mira was {noun}") == "yes"
        assert verdict(reg, story, f"Mira is {noun}") == "undetermined"
    assert verdict(reg, "Mira was appointed as a teacher after her promotion.",
                   "Mira is a teacher") == "undetermined"
