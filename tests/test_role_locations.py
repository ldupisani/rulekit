"""Role/location language retains exact restrictions across unrelated domains."""
import pytest
from rulekit.data.project import load_project
from rulekit.kernel.engine import solve
from rulekit.kernel.model import Atom, Membership, VerbalRelation

@pytest.fixture(scope="module")
def reg():
    return load_project("projects/curated").registry

@pytest.mark.parametrize("role,place", [("student", "school"), ("teacher", "university"), ("worker", "company"), ("painter", "park")])
@pytest.mark.parametrize("article", ["a", "the"])
@pytest.mark.parametrize("suffix", ["", " in Chicago", " in the town"])
def test_role_and_full_location_survive(reg, role, place, article, suffix):
    result = solve(f"Mira is a {role} at {article} {place}{suffix}. Is Mira a {role}?", reg)
    assert result.answer.value == "yes", result.answer
    assert all(not reading.deficiencies() for reading in result.premises)
    expected = f"{role} at " + ("a " if article == "a" else "") + place + suffix.lower().replace("the town", "town")
    assert any(a.entity == "mira" and a.pred == expected and a.indef_obj == (article == "a") for a in result.store.by_kind(Atom))
    assert not list(result.store.by_kind(VerbalRelation))
    assert not any(m.collection == place for m in result.store.by_kind(Membership))

@pytest.mark.parametrize("role,place", [("student", "school"), ("worker", "company"), ("painter", "park"), ("gardener", "garden")])
@pytest.mark.parametrize("balance", ["rest", "remainder"])
def test_role_context_composes_with_budget(reg, role, place, balance):
    text = (f"Mira is a {role} at a {place} in Chicago. "
            f"Mira has a budget of $900. She spends 20% on food, 10% on rent, and the {balance} on books. "
            "How much money does she spend on books?")
    result = solve(text, reg)
    assert result.answer.value == 630, result.answer
    assert not result.deficiencies(), result.deficiencies()


@pytest.mark.parametrize("allocation", [
    "The remainder on books.",
    "She does not spend 20% on food and the remainder on books.",
    "She spends 80% on food, 30% on rent, and the remainder on books.",
])
def test_remainder_needs_an_affirmative_allocation_within_the_budget(reg, allocation):
    text = f"Mira has a budget of $900. {allocation} How much money does she spend on books?"
    assert not solve(text, reg).answer.committed

@pytest.mark.parametrize("description", ["a university", "the school", "the university in Chicago"])
def test_restricted_role_does_not_inherit_a_different_class(reg, description):
    result = solve("All teachers at the university have 16 books. "
                   f"Mira is a teacher at {description}. How many books does Mira have?", reg)
    assert not result.answer.committed, result.answer


def test_exact_role_restriction_still_inherits(reg):
    result = solve("All teachers at the university have 16 books. Mira is a teacher at the university. How many books does Mira have?", reg)
    assert result.answer.value == 16, result.answer


def test_role_modifier_is_preserved(reg):
    result = solve("Mira is a head teacher at the university. Is Mira a teacher?", reg)
    assert result.answer.value == "yes", result.answer
    assert any(a.pred == "head teacher at university" for a in result.store.by_kind(Atom))

@pytest.mark.parametrize("text", [
    "Mira is not a teacher at the university.",
    "Mira is a teacher near the university.",
    "Mira is a teacher at the university in a town.",
    "Mira is a teacher at 3 universities.",
])
def test_unlicensed_context_is_not_consumed_as_role_location(reg, text):
    result = solve(text, reg)
    assert not any(a.provenance.source.startswith("arithmetic/personal-role-at-") for a in result.store.by_kind(Atom))


def test_role_location_variants_round_trip_through_generation():
    from rulekit.generation import generate_candidate
    project = load_project("projects/curated")
    for suffix in ("definite-location", "indefinite-location", "definite-location-in-area", "indefinite-location-in-area"):
        rule_id = "arithmetic/personal-role-at-" + suffix
        candidate = generate_candidate(project, rule_id=rule_id, seed=0)
        assert candidate.target_status == "matched", candidate


def test_definite_role_determiner_keeps_the_role_location(reg):
    result = solve("Mira is the teacher at the school. Is Mira a teacher?", reg)
    assert result.answer.value == "yes"
    assert any(a.pred == "teacher at school" for a in result.store.by_kind(Atom))


@pytest.mark.parametrize("question, expected", [
    ("Was Mary president?", "yes"),
    ("Was Mary a president?", "yes"),
    ("Is Mary a president?", "undetermined"),
    ("In which city was the studio where Mary was president?", "chicago"),
    ("In which city was the studio where Mary was a president?", "chicago"),
])
def test_office_title_and_role_location_keep_their_perspective(reg, question, expected):
    result = solve(f"Mary was president at a studio in Chicago. {question}", reg)
    assert result.answer.value == expected, result.answer
    assert not result.deficiencies()


@pytest.mark.parametrize("question", [
    "In which city is the studio where Mary is president?",
    "In which city was the studio where Mary is president?",
    "In which city was the studio where John was president?",
    "In which city was the school where Mary was president?",
    "Was Mary a president last year?",
    "Was Mary a president at a school?",
    "Where was Mary?",
])
def test_office_title_does_not_license_a_different_or_unread_restriction(reg, question):
    assert not solve(f"Mary was president at a studio in Chicago. {question}", reg).answer.committed


@pytest.mark.parametrize("question", [
    "Was Mira teacher?",
    "Was Mira his teacher?",
    "In which city was the school where Mira was teacher?",
])
def test_ordinary_role_still_needs_an_article(reg, question):
    assert not solve(f"Mira was a teacher at a school in Chicago. {question}", reg).answer.committed


@pytest.mark.parametrize("statement, past, present", [
    ("Mira was an artist.", "yes", "undetermined"),
    ("Mira was a head teacher at a school.", "yes", "undetermined"),
    ("Mira is a teacher at the school.", "undetermined", "yes"),
    ("Mira was not a teacher.", "no", "undetermined"),
    ("Mira will be a teacher.", "undetermined", "undetermined"),
])
def test_role_membership_requires_matching_evidence(reg, statement, past, present):
    role = "an artist" if "artist" in statement else "a teacher"
    assert solve(f"{statement} Was Mira {role}?", reg).value == past
    assert solve(f"{statement} Is Mira {role}?", reg).value == present


@pytest.mark.parametrize("be", ["was", "is"])
def test_repeated_role_in_both_tenses_supports_both_questions(reg, be):
    premises = "Mira was a teacher at a school in Chicago. Mira is a teacher at a school in Chicago."
    assert solve(f"{premises} {be.title()} Mira a teacher?", reg).value == "yes"
    assert solve(f"{premises} In which city {be} the school where Mira {be} a teacher?", reg).value == "chicago"


def test_named_city_generation_and_explorer_agree_on_the_same_site():
    from rulekit.generation import generate_candidate
    from rulekit.generation.rule_explorer import ExploreIndex, verify_use

    project = load_project("projects/curated")
    rule_id = "arithmetic/office-role-at-indefinite-location-in-area"
    candidate = generate_candidate(
        project, rule_id=rule_id, seed=0, generation_mode="strict",
        locked_bindings=dict(who="Mary", copula="was", role="president", prep="at", place="studio", area="chicago"),
    )
    assert candidate.clean_reading and candidate.target_status == "matched"
    assert candidate.sentence == "Mary was president at a studio in Chicago."
    assert candidate.target_bindings["area"] == "Chicago"
    result = solve(candidate.sentence, project.registry)
    assert any((a.role, a.site, a.area, a.site_relation) == ("president", "studio", "chicago", "at")
               for a in result.store.by_kind(Atom))
    catalog = ExploreIndex(project)
    area = next(p for p in catalog.positions[rule_id] if p.token.slot == "area")
    target = catalog.selected_use(rule_id, area.scope, area.path, "chicago", "category")
    assert target is not None
    assert verify_use(catalog, *target, candidate.sentence, None)["status"] == "confirmed"
