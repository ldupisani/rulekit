"""Personal reference needs both an accessible identity and compatible local roles."""

import json
import subprocess
from pathlib import Path
from shutil import which

import pytest

from rulekit.data.project import load_project
from rulekit.harness.projection import project_result
from rulekit.kernel.engine import solve
from rulekit.kernel.model import Atom, TotalityEvent
from rulekit.kernel.reference_identity import reference_from_unit
from rulekit.server.api import _observation_json


@pytest.fixture(scope="module")
def reg():
    return load_project("projects/curated").registry


def people(reading):
    return [identity.head if (identity := reference_from_unit(u)).resolved else None
            for u in reading.units if any(o.need == "refers" for o in u.obligations())]


def observations(result, sentence=1):
    return [_observation_json(o) for o in result.log.journal.observations
            if o.source in {"bind-discourse", "bind-reflexive"} and o.origo.sentence == sentence]


@pytest.mark.parametrize("predicate,role", [
    ("He smiled at her", "recipient"),
    ("He yells at her", "recipient"),
    ("She yelled at her", "recipient"),
    ("She waved at her", "recipient"),
    ("She looked at her", "recipient"),
    ("He spoke to him", "recipient"),
    ("She gave 2 apples to her", "recipient"),
    ("He gave him 2 apples", "object"),
    ("She helped her", "object"),
    ("She helped him", "object"),
])
def test_one_candidate_cannot_fill_both_roles(reg, predicate, role):
    text = f"Mira is a teacher. {predicate}."
    out = solve(text, reg, tracing=True)
    assert people(out.premises[1]) == [None, None]
    assert people(solve(text, reg, tracing=False).premises[1]) == [None, None]
    first, second = observations(out)
    for obs, expected in ((first, "subject"), (second, role)):
        assert obs["reason"] == "filtered-out"
        assert obs["candidates"][0]["eliminated_by"] == "filter:no-compatible-assignment"
        [constraint] = obs["constraints"]
        assert constraint["role"] == expected
        assert constraint["relationship"] == "distinct"
        assert constraint["peer_uid"] != obs["origo"]["span"][0]


@pytest.mark.parametrize("statement,answer", [
    ("She helped her", "undetermined"),
    ("She helped himself", "undetermined"),
    ("She helped herself", "yes"),
    ("Mira helped herself", "yes"),
    ("Mira helped her", "undetermined"),
    ("She helped Mira", "undetermined"),
])
def test_direct_object_and_reflexive_have_opposite_identity_requirements(reg, statement, answer):
    out = solve(f"Mira is a teacher. {statement}. Did Mira help Mira?", reg, tracing=True)
    assert out.value == answer
    facts = {(a.entity, a.pred) for a in out.store.by_kind(Atom)}
    assert ("mira", "teacher") in facts
    if answer == "yes":
        assert ("mira", "help mira") in facts
        assert observations(out)[-1]["constraints"][0]["relationship"] == "same"
    else:
        assert all(key is None for key in people(out.premises[1]))
        assert not any("help" in pred for _, pred in facts)


def test_pmb_retains_local_roles_without_naming_the_participants():
    reg = load_project("projects/pmb").registry
    text = "Mira giggled. He smiled at her."
    out = solve(text, reg, tracing=True)
    assert people(out.premises[1]) == [None, None]
    edges = project_result(out, text, reg, allow_legacy_bridge=False).edge_keys()
    assert {("role", "x1", "x0", "agent"), ("role", "x1", "x3", "recipient"),
            ("type", "x0", "", "male"), ("type", "x3", "", "female")} <= set(edges)
    assert ("role", "x1", "const:mira", "recipient") not in edges


@pytest.mark.parametrize("clause", ["She said that she was tired", "He hid behind him"])
def test_no_blanket_distinctness_for_other_clauses_or_prepositions(reg, clause):
    out = solve(f"Mira is a teacher. {clause}.", reg, tracing=True)
    assert people(out.premises[1]) == ["mira", "mira"]
    assert not any(obs["constraints"] for obs in observations(out))


def test_possessor_is_not_the_object(reg):
    out = solve("Mira is a teacher. She helped her sister.", reg, tracing=True)
    assert people(out.premises[1]) == ["mira", "mira"]
    head = next(u for u in out.premises[1].units if "owner_ref_uid" in u.features)
    assert reference_from_unit(head).owner.head == "mira"
    assert observations(out)[-1]["constraints"][0]["relationship"] == "permitted"
    conflict = solve("Mira is a teacher. He packed her books.", reg)
    assert people(conflict.premises[1]) == [None, None]


def test_an_overt_second_subject_blocks_a_carried_subject(reg):
    result = solve("Nora washes one car and charges $5. She washed 4 cars and three customers "
                   "each gave her a $2 tip. How many dollars did Nora earn washing cars?", reg)
    assert people(result.premises[1]) == ["nora", "nora"]
    assert result.value == 26


@pytest.mark.parametrize("first,second", [("Mira", "Omar"), ("Omar", "Mira")])
def test_names_and_recency_do_not_break_a_tie_but_established_forms_can(reg, first, second):
    start = f"{first} is a teacher."
    end = f" {second} is a doctor. He helped her. Did {second} help {first}?"
    ambiguous = solve(start + end, reg, tracing=True)
    assert people(ambiguous.premises[2]) == [None, None]
    assert [o["reason"] for o in observations(ambiguous, 2)] == ["tie", "tie"]
    assert ambiguous.value == "undetermined"
    resolved = solve(start + " She smiled." + end, reg)
    assert people(resolved.premises[3]) == [second.casefold(), first.casefold()]
    assert resolved.value == "yes"


def test_reflexive_form_is_evidence_for_subsequent_personal_mentions(reg):
    result = solve("Mira helped herself. He smiled.", reg, tracing=True)
    assert people(result.premises[0]) == ["mira"]
    assert people(result.premises[1]) == [None]
    assert observations(result)[0]["candidates"][0]["eliminated_by"] == "filter:reference-form"


@pytest.mark.parametrize("actor,expected", [("Mira", 10), ("she", 10), ("he", None)])
def test_question_cannot_change_a_prior_commitment(reg, actor, expected):
    out = solve(f"Mira has 7 apples. She buys 3 apples. How many apples does {actor} have now?", reg)
    assert people(out.premises[1]) == ["mira"]
    assert out.value == expected
    if expected is None:
        assert people(out.question) == [None]


def test_an_unresolved_event_does_not_erase_independent_answers(reg):
    out = solve("Mira has 7 apples. He smiled at her. How many apples does Mira have?", reg)
    assert people(out.premises[1]) == [None, None]
    assert out.value == 7
    out = solve("Mira is a teacher. She helped her and she smiled.", reg)
    assert people(out.premises[1]) == [None, None, "mira"]


def test_the_question_itself_can_have_competing_participants(reg):
    result = solve("Mira is a teacher. Did he smile at her?", reg)
    assert people(result.question) == [None, None]
    assert result.value is None


def test_incompatible_actor_never_creates_a_named_event(reg):
    result = solve("Nora is wondering how much pizza he can eat in one day. "
                   "She ate it all. How many slices did Nora eat?", reg)
    assert people(result.premises[0]) == ["nora"]
    assert people(result.premises[1])[0] is None
    assert not result.store.by_kind(TotalityEvent)
    assert result.value is None


@pytest.mark.skipif(not which("node"), reason="Designer interaction check needs Node")
def test_designer_shows_why_the_binding_failed_and_links_both_tokens(reg, monkeypatch):
    from rulekit.kernel import participant_assignment as assignment

    scenarios = [
        ("Mira is a teacher. He smiled at her.", 1),
        ("Mira is a teacher. Nora is a doctor. She helped her.", 2),
        ("Mira is a teacher. She helped herself.", 1),
        ("Mira helped herself. He smiled.", 1),
        ("Mira introduced herself. Omar is a doctor. He packed her books.", 2),
    ]
    rows = [observations(solve(text, reg, tracing=True), sentence)[0]
            for text, sentence in scenarios]
    monkeypatch.setattr(assignment, "DEFAULT_LIMITS", assignment.AssignmentLimits(branches=0))
    limited = solve("Mira is a teacher. Nora is a doctor. She helped him and she thanked him.", reg)
    rows.append(observations(limited, 2)[0])
    subprocess.run(["node", Path(__file__).with_name("designer_participant_scope.cjs")],
                   input=json.dumps(rows), text=True, check=True)


@pytest.mark.parametrize("clause,anchor", [
    ("I helped myself", "i"),
    ("We helped ourselves", "we"),
    ("You helped yourself", "you"),
    ("You helped yourselves", "you"),
    ("The machine started itself", "machine"),
    ("The baker helped herself", "baker"),
    ("The boys helped themselves", "boy"),
    ("I helped herself", None),
    ("We helped myself", None),
    ("You helped ourselves", None),
    ("Mira helped myself", None),
    ("Mira helped itself", None),
])
def test_reflexive_anchor_must_match_the_utterance_role(reg, clause, anchor):
    out = solve(clause + ".", reg, tracing=True)
    assert people(out.premises[0])[-1] == anchor
    if anchor is None:
        [obs] = observations(out, 0)
        assert obs["candidates"][0]["eliminated_by"] == "filter:reflexive-anchor"


@pytest.mark.parametrize("clause,anchor", [
    ("I helped myself and thanked myself.", "i"),
    ("The machine started itself and stopped itself.", "machine"),
])
def test_repeated_reflexives_without_a_personal_paradigm_share_their_anchor(reg, clause, anchor):
    out = solve(clause, reg)
    assert people(out.premises[0])[-2:] == [anchor, anchor]


@pytest.mark.parametrize("reflexive,agrees", [("themselves", True), ("herself", False)])
def test_group_reflexive_cannot_reduce_a_roster_to_an_individual(reg, reflexive, agrees):
    out = solve(f"Mira and Nora are teachers. They helped {reflexive}.", reg)
    group, target = [o.target for u in out.premises[1].units
                     for o in u.obligations() if o.need == "refers"]
    assert isinstance(group, tuple) and len(group) == 2
    assert target is (group if agrees else None)


def test_pairwise_alternatives_need_a_complete_assignment_and_independent_components_survive():
    from rulekit.kernel.model import Unit
    from rulekit.kernel.participant_scope import _supported
    from rulekit.kernel.reference_identity import ReferenceIdentity

    a, b, c, independent = [Unit(i, ()) for i in range(4)]
    identities = {name: ReferenceIdentity(name) for name in ("mira", "nora")}
    # Each pair alone has two solutions. Three distinct participants cannot
    # be grounded in two names, even if the first pair looks promising.
    domains = {u: set(identities) for u in (a, b, c)}
    domains[independent] = {"mira"}
    links = [(a, b, "distinct"), (b, c, "distinct"), (c, a, "distinct")]
    support, exhausted = _supported(domains, links, identities)
    assert not exhausted
    assert support == {a: set(), b: set(), c: set(), independent: {"mira"}}
    # A binding shared by every assignment survives a tie elsewhere.
    identities["omar"] = ReferenceIdentity("omar")
    domains[c].add("omar")
    support, exhausted = _supported(domains, links, identities)
    assert not exhausted
    assert support[a] == support[b] == {"mira", "nora"}
    assert support[c] == {"omar"}


def test_previously_exhausted_chain_is_exact_without_branching():
    from rulekit.kernel.model import Unit
    from rulekit.kernel.participant_scope import _supported
    from rulekit.kernel.reference_identity import ReferenceIdentity

    identities = {name: ReferenceIdentity(name) for name in ("mira", "nora", "omar")}
    group = [Unit(i, ()) for i in range(16)]
    links = [(u, v, "distinct") for u, v in zip(group, group[1:])]
    proofs = {}
    support, exhausted = _supported({u: set(identities) for u in group}, links, identities,
                                    evidence=proofs)
    assert not exhausted
    assert all(values == set(identities) for values in support.values())
    assert all(p.branches == 0 and p.status == "ambiguous" for p in proofs.values())


@pytest.mark.parametrize("last", ["", " and watched her"])
def test_repeated_ambiguous_objects_cannot_hide_a_forced_subject(reg, last):
    # The previous search used 1,706 trials with five objects and exhausted
    # its 4,096-trial budget with six. Neither variant changes the subject.
    introductions = " ".join(f"{name} introduced herself." for name in ("Mira", "Nora", "Ava", "Kai"))
    text = (f"{introductions} Omar is a doctor. "
            f"He helped her and thanked her and smiled at her and waved at her and talked to her{last}.")
    out = solve(text, reg, tracing=True)
    expected = ["omar"] + [None] * (6 if last else 5)
    assert people(out.premises[-1]) == expected
    assert people(solve(text, reg, tracing=False).premises[-1]) == expected
    rows = observations(out, 5)
    assert rows[0]["winner"] == "omar"
    proof = rows[0]["assignment"]
    assert proof["branches"] == proof["cyclic"] == 0
    assert proof["witnessed"] == ("omar",)
    assert all(len(row["assignment"]["reduced"]) == 4 for row in rows[1:])
    assert all(row["reason"] == "tie" for row in rows[1:])


@pytest.mark.parametrize("clause", [
    "He packed her books", "He is taller than her sister",
    "He has 4 more apples than her sister", "He smiled and her sister waved",
])
def test_possessor_can_have_its_own_identity(reg, clause):
    out = solve(f"Mira introduced herself. Omar is a doctor. {clause}.", reg, tracing=True)
    assert people(out.premises[-1]) == ["omar", "mira"]
    owned = next(u for u in out.premises[-1].units if "owner_ref_uid" in u.features)
    assert reference_from_unit(owned).owner.head == "mira"
    assert not any(c["relationship"] == "same" for o in observations(out, 2) for c in o["constraints"])


def test_conflicting_requirements_are_conjunctive_and_order_independent():
    from rulekit.kernel.model import Unit
    from rulekit.kernel.participant_scope import _supported
    from rulekit.kernel.reference_identity import ReferenceIdentity

    a, b = Unit(0, ()), Unit(1, ())
    identities = {name: ReferenceIdentity(name) for name in ("mira", "omar")}
    domains = {a: {"omar"}, b: set(identities)}
    links = [(a, b, "same"), (b, a, "distinct"), (a, b, "permitted")]
    for constraints in (links, links[::-1]):
        support, incomplete = _supported(domains, constraints, identities)
        assert not incomplete and support == {a: set(), b: set()}


def test_later_round_cannot_turn_an_ambiguous_possessor_into_the_subject(reg):
    out = solve("Mira introduced herself. Nora introduced herself. Omar is a doctor. "
                "He packed her books.", reg, tracing=True)
    assert people(out.premises[-1]) == ["omar", None]
    owners = [o for o in observations(out, 3) if o["origo"]["span"][0] == 2]
    assert owners and all(o["reason"] == "tie" for o in owners)


def test_named_subject_is_only_one_possible_owner(reg):
    out = solve("Mira introduced herself. Omar introduced himself. Omar packed her books.", reg)
    assert people(out.premises[-1]) == ["mira"]


@pytest.mark.parametrize("determiner,owner", [("his", "omar"), ("her", "mira")])
def test_a_repeated_head_cannot_override_independent_owner_evidence(reg, determiner, owner):
    text = f"Mira has 3 books in her bag. Omar introduced himself. He packed {determiner} bag."
    for tracing in (False, True):
        clause = solve(text, reg, tracing=tracing).premises[-1]
        assert people(clause) == ["omar", owner]
        bag = next(u for u in clause.units if "owner_ref_uid" in u.features)
        assert reference_from_unit(bag).owner.head == owner


def test_search_cutoff_and_ambiguity_are_different_reasons(monkeypatch, reg):
    from rulekit.kernel import participant_assignment as assignment

    text = "Mira is a teacher. Nora is a doctor. She helped him and she thanked him."
    complete = solve(text, reg, tracing=True)
    assert all(row["reason"] == "tie" for row in observations(complete, 2))
    monkeypatch.setattr(assignment, "DEFAULT_LIMITS", assignment.AssignmentLimits(branches=0))
    limited = solve(text, reg, tracing=True)
    assert people(limited.premises[-1]) == people(solve(text, reg, tracing=False).premises[-1]) == [None] * 4
    for row in observations(limited, 2):
        assert row["reason"] == "assignment-limit"
        assert row["assignment"]["status"] == "incomplete"
        assert row["assignment"]["limit"] == "branches"
        assert row["assignment"]["limit_value"] == 0
        assert set(row["assignment"]["unproven"]) == {"mira", "nora"}


def test_a_new_nominal_holder_retains_its_own_scope(reg):
    out = solve("Aven has 3 books in his bag. Bira has 5 books in his bag.", reg)
    for sentence, owner in zip(out.premises, ("aven", "bira")):
        assert people(sentence) == [owner]
        bag = next(u for u in sentence.units if "owner_ref_uid" in u.features)
        assert reference_from_unit(bag).owner.head == owner
