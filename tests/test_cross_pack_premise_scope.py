"""A second description must preserve the authority and scope of the first."""
from dataclasses import replace

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_candidate
from rulekit.kernel.engine import solve
from rulekit.kernel.model import (
    Atom, Goal, Membership, MixtureEvidence, Predication, Quantified, Quantity,
    Relation, SpecificationEvidence, VerbalRelation,
)


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


def without(reg, *readers):
    rules = tuple(r for r in reg.rules if r.id not in readers)
    assert len(rules) == len(reg.rules) - len(readers)
    return replace(reg, rules=rules)


@pytest.mark.parametrize("profession,place", [
    ("carpenter", "the patio in the neighborhood"), ("teacher", "a university"),
])
def test_current_class_quantity_requires_a_current_witness(project, profession, place):
    reg = project.registry
    law = f"All {profession}s have 4 books. "
    role = f"John is the {profession} at {place}. "
    past = role.replace(" is ", " was ")
    count = "How many books does John have now?"
    claim = "Is it true that John has 4 books now?"
    for question, value in [(count, 4), (claim, "yes"), (claim.replace("4", "3"), "no")]:
        result = solve(law + role + question, reg)
        assert result.value == value, result.answer
        sources = result.answer.proof.steps[0].evidence
        assert any(isinstance(f, Atom) and f.site for f in sources)
        assert any(isinstance(f, Membership) for f in sources)
        assert len(result.store.by_kind(Quantity)) == 1
    assert solve(law + past + claim, reg).value == "undetermined"
    assert solve(past + f"Was John a {profession}?", reg).value == "yes"
    assert solve(past + f"Is John a {profession}?", reg).value == "undetermined"
    for context in [role, law, law + past, law + f"John may be a {profession}. ",
                    law + f"John is not a {profession}. "]:
        result = solve(context + count, reg)
        assert not result.answer.committed and not result.store.by_kind(Quantity)
    assert solve(law + past + role + count, reg).value == 4


def test_restricted_class_cannot_borrow_a_site_or_an_indefinite_witness(project):
    law = "All teachers at the university have 4 books. "
    ask = "Is it true that Mira has 4 books now?"
    for site, expected in [("the university", "yes"), ("a university", "undetermined"),
                           ("the school", "undetermined"), ("the university in Chicago", "undetermined")]:
        assert solve(law + f"Mira is a teacher at {site}. " + ask, project.registry).value == expected


@pytest.mark.parametrize("aux,amount", [("did", 1), ("does", 2)])
def test_comparative_goals_are_selected_before_arithmetic(project, registry, aux, amount):
    story = "Dena needed 1 fewer packet than John. Dena needs 2 fewer packets than John. "
    for reg in [project.registry, registry]:
        for question in [f"How many fewer packets {aux} Dena need than John?",
                         f"How many more packets {aux} John need than Dena?"]:
            result = solve(story + question, reg)
            assert result.value == amount, result.answer
            assert len(result.store.by_kind(Relation)) == 2 and not result.store.collisions
            assert not result.store.by_kind(Quantity)
            source, = result.answer.proof.steps[0].evidence
            assert source.provenance.sentence == amount - 1
        assert not solve(story + f"How many more packets {aux} Dena need than John?", reg).answer.committed


@pytest.mark.parametrize("text", [
    "Dena needed 1 fewer packet than John. How many fewer packets does Dena need than John?",
    "Mira requires 3 more books than Anna. How many more books did Mira require than Anna?",
    "Dena needs 1 fewer packet than John. How many fewer packets will Dena need than John?",
    "Dena needed 1 fewer packet than John. How many fewer packets did Dena have than John?",
    "Dena needed 1 fewer packet than John. How many packets did Dena need?",
    "Dena needed 1 fewer packet than John. Dena needed 3 fewer packets than John. "
    "How many fewer packets did Dena need than John?",
    "Dena needed 5 packets. How many packets does Dena need?",
])
def test_goal_recall_cannot_change_time_or_invent_values(project, text):
    assert not solve(text, project.registry).answer.committed


def test_derived_goal_needs_a_contemporaneous_standard(project):
    story = ("John needs 8 packets. Dena requires 1 fewer packet than John. "
             "Dena has 2 packets. How many more packets does Dena require?")
    assert solve(story, project.registry).value == 5
    for old, new in [("needs", "needed"), ("requires", "required"), ("needs", "has")]:
        result = solve(story.replace(old, new), project.registry)
        assert not result.answer.committed
        assert not any(g.entity == "dena" for g in result.store.by_kind(Goal))


@pytest.mark.parametrize("aux,expected", [("did", "fia"), ("does", "nora")])
def test_encounter_reference_uses_the_requested_event(project, registry, aux, expected):
    story = "Aven met Fia. Aven meets Nora. "
    question = f"Who {aux} Aven meet?"
    for reg in [project.registry, registry]:
        result = solve(story + question, reg)
        assert result.value == expected
        event, = result.answer.proof.steps[0].evidence
        assert isinstance(event, Predication) and event.dobj == expected
        assert solve(story.replace("Nora", "Fia") + question, reg).value == "fia"
    assert not solve(story + question, without(project.registry, "arithmetic/named-encounter")).answer.committed


def test_encounter_has_one_occurrence_and_no_implicit_reverse(project):
    story = "Aven meets Fia. "
    result = solve(story + "Who does Aven meet?", project.registry)
    for kind in (Predication, VerbalRelation, Atom):
        row, = result.store.by_kind(kind)
        assert row.provenance.sentence == 0
    for question in ["Who did Aven meet?", "Who does Fia meet?", "Who will Aven meet?",
                     "Aven meets Nora. Who does Aven meet?"]:
        assert not solve(story + question, project.registry).answer.committed
    assert solve(story + "Is it true that Aven met Fia?", project.registry).value == "undetermined"


@pytest.mark.parametrize("statement", [
    "Bira was president at the auditorium", "Fia was president at a museum",
    "Mary was president at a studio in Chicago", "Mira is a teacher at an auditorium",
    "John is the carpenter at the patio in the neighborhood",
])
def test_copular_verification_cites_the_situated_role(project, statement):
    result = solve(f"{statement}. Is it true that {statement}?", project.registry)
    assert result.value == "yes"
    role, = result.answer.proof.steps[0].evidence
    assert role.role and role.site and role.site_relation
    control = solve(f"{statement}. Is it true that {statement}?",
                    without(project.registry, role.provenance.source))
    assert not any(a.site and a.role for a in control.store.by_kind(Atom))


@pytest.mark.parametrize("claim,expected", [
    ("Mary was president", "yes"),
    ("Mary was not president at a studio in Chicago", "no"),
    ("Mary is president", "undetermined"),
    ("Mary was president at the studio in Chicago", "undetermined"),
    ("Mary was president at a studio in Rome", "undetermined"),
    ("John was president at a studio in Chicago", "undetermined"),
    ("Mary was president at a school in Chicago", "undetermined"),
    ("Mary was in Chicago", "undetermined"),
])
def test_role_verification_preserves_scope(project, claim, expected):
    scene = "Mary was president at a studio in Chicago. "
    assert solve(scene + f"Is it true that {claim}?", project.registry).value == expected


def test_additivity_is_local_and_requires_agreement(project):
    base = "Nora has 2 liters of brine. The brine is 20% salt by volume. "
    action = "Nora adds 2 liters of pure water to the brine. What percentage of the brine is salt?"
    rule = "arithmetic/mixture-volume-additivity"
    for seed in (17, 29, 43):
        c = generate_candidate(project, rule_id=rule, seed=seed, generation_mode="strict")
        assert c.clean_reading and c.target_status == "matched" and c.sentence == "Volumes are additive."
    text = base + "Volumes are additive. " + action
    result = solve(text, project.registry)
    assert result.value == 10 and not result.store.by_kind(Quantified)
    for control in [solve(text, without(project.registry, rule)),
                    solve(text.replace("Volumes are", "Volumes is"), project.registry)]:
        assert not control.answer.committed
        assert not any(f.kind == "additive" for f in control.store.by_kind(MixtureEvidence))


def test_reuse_cannot_supply_its_own_ratio_or_transfer_ownership(project):
    reuse = "Bira used the same ratio for Eron's crew. "
    reference = "Bira knows a machine produces an 8-kilogram box of clay and uses 1 kilogram of water. "
    story = ("Bira is making clay for Eron's crew. " + reference + reuse +
             "Eron's crew has 12 workers and each of them needs a 6-kilogram box of clay. "
             "How many kilograms of water does Bira need?")
    result = solve(story, project.registry)
    assert result.value == 9
    adoption, = [f for f in result.store.by_kind(SpecificationEvidence) if f.kind == "reuse"]
    assert (adoption.entity, adoption.scope_ref.owner.head) == ("bira", "eron")
    for text in [story.replace(reuse, ""), story.replace(reference, ""),
                 story.replace(reference + reuse, reuse + reference),
                 story.replace(reuse, reuse.replace("Eron", "Mary")),
                 story.replace(reuse, reuse.replace("Bira", "Mary"))]:
        assert not solve(text, project.registry).answer.committed
    assert not solve(story, without(project.registry, adoption.provenance.source)).answer.committed


@pytest.mark.parametrize("question", ["Was Mary president?", "Is it true that Mary was president?"])
def test_contradictory_membership_must_share_a_perspective(project, question):
    role = "Mary was president at a studio in Chicago. "
    assert solve(role + "Mary is not president. " + question, project.registry).value == "yes"
    denial = "Mary was not president. "
    for scene in (role + denial, denial + role):
        assert not solve(scene + question, project.registry).answer.committed


def test_historical_role_is_excluded_explicitly_from_current_count_proof(project):
    result = solve("All teachers have 4 books. Mira was a teacher at the school. "
                   "Mira is a teacher at the school. Is it true that Mira has 4 books now?",
                   project.registry)
    assert result.value == "yes"
    opening, excluded, _ = result.answer.proof.steps
    assert all(f.provenance.sentence != 1 for f in opening.evidence)
    assert excluded.rule == "exclude-historical-membership"
    assert {f.provenance.sentence for f in excluded.evidence} == {1}


@pytest.mark.parametrize("claim,expected", [
    ("a teacher at the school", "yes"),
    ("a teacher at a school", "yes"),
    ("the teacher at the school", "undetermined"),
    ("the teacher at a school", "undetermined"),
])
def test_site_definiteness_cannot_identify_a_unique_role_holder(project, claim, expected):
    scene = "Mira was a teacher at the school. "
    assert solve(scene + f"Is it true that Mira was {claim}?", project.registry).value == expected
