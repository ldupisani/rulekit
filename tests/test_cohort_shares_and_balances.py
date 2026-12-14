"""Complements, missing contributions and deductions keep their original scope."""

import pytest

from rulekit.kernel.engine import solve
from rulekit.kernel.model import BatchEvidence


def check(text, registry, expected, **options):
    result = solve(text, registry, **options)
    if expected is None:
        assert not result.answer.committed
    else:
        assert result.answer.value == pytest.approx(expected), result.answer.reason
        assert not result.deficiencies()
    return result.answer


OBSERVATION = (
    "Nora is counting frogs in a pond. "
    "She noticed that 20% of frogs are at the surface and the rest are below the surface. "
    "Nora counts 11 frogs at the surface. How many frogs are below the surface?"
)


@pytest.mark.parametrize("report", ["knows", "noticed", "verified", "observes", "found"])
def test_reported_partition_uses_the_observers_count(registry, report):
    text = OBSERVATION.replace("noticed", report)
    answer = check(text, registry, 44)
    assert {a.id for a in answer.assumptions} == {"complete-visible-count"}
    check(text.replace("that 20%", "that only 20%"), registry, 44)


def test_direct_visibility_partition_with_only(registry):
    check(OBSERVATION.replace("She noticed that ", "Only "), registry, 44)


@pytest.mark.parametrize("report", ["believes", "might notice", "did not notice", "notice"])
def test_unlicensed_report_cannot_be_read_as_a_direct_partition(registry, report):
    result = solve(OBSERVATION.replace("noticed", report), registry)
    assert not result.answer.committed
    assert not any(f.kind == "visibility-partition" for f in result.store.by_kind(BatchEvidence))


@pytest.mark.parametrize("old,new", [
    ("Nora counts", "Iris counts"),
    ("11 frogs", "11 fish"),
    ("Nora counts 11 frogs at the surface. ", ""),
])
def test_partition_requires_the_same_observer_and_species(registry, old, new):
    check(OBSERVATION.replace(old, new), registry, None)


def test_complement_per_named_group(registry):
    text = ("Alice rejected half of the 40 students from Ashton. "
            "Alice rejected 25% of the 20 students from Clayton. How many students got in?")
    check(text, registry, 35)
    check(text.replace("Clayton", "Ashton"), registry, None)
    check(text.replace("20 students", "19 students"), registry, None)


def test_observed_share_requires_a_count_in_the_visible_part(registry):
    text = ("20% of fish are at the surface and the rest are below the surface. "
            "Anna counts 6 fish at the surface. How many fish are below the surface?")
    answer = check(text, registry, 24)
    assert {a.id for a in answer.assumptions} == {"complete-visible-count"}
    check(text.replace("6 fish at the surface", "6 fish"), registry, None)
    check(text.replace("6 fish", "6 frogs"), registry, None)


def test_overlapping_effects_report_the_assumed_denominator(registry):
    clauses = ("One filter removes 50% of particles. Another filter removes 30% of particles. ")
    ask = " What percentage of particles would be left after using both filters together?"
    explicit = "10% of all particles are removed by both filters."
    check(clauses + explicit + ask, registry, 30)
    check(clauses + explicit.replace("10%", "40%") + ask, registry, None)
    rel = clauses + "10% of the particles they remove are the same ones." + ask
    answer = check(rel, registry, 30)
    assert [a.id for a in answer.assumptions] == ["whole-population-overlap"]
    assert not check(clauses + explicit + ask, registry, 30).assumptions


def test_missing_supplier_uniform_package_mass(registry):
    text = ("Nora ordered flour in two-pound packages from three suppliers. "
            "The first supplier delivered 3 packages. The second supplier delivered 4 packages. "
            "All the flour delivered by the three suppliers weighed 20 pounds. "
            "How many packages did the third supplier deliver?")
    check(text, registry, 3)
    check(text.replace("20 pounds", "21 pounds"), registry, None)
    check(text.replace("second supplier", "first supplier"), registry, None)
    check(text.replace("flour delivered", "sugar delivered"), registry, None)
    check(text.replace("Nora ordered", "She ordered"), registry, None)
    check(text.replace("two-pound", "2-pound"), registry, 3)
    for container in ("packs", "cans", "drums", "sacks", "packets"):
        check(text.replace("packages", container), registry, 3)


def test_owned_subtypes_before_and_after_transfer(registry):
    text = ("Anna has 7 red marbles and 4 blue marbles. "
            "Anna gives 2 red marbles and 1 blue marble to Beth. How many marbles does Anna have left?")
    check(text, registry, 8)
    check(text.replace("does Anna", "does Beth"), registry, None)
    check(text.replace("gives 2", "gives 8"), registry, None)


def test_fixed_and_proportional_deductions(registry):
    text = ("Anna won $80 in a contest. Anna paid 25% for the tax. "
            "Anna paid $4 for the fee. How much did Anna take home?")
    check(text, registry, 56)
    check(text.replace("paid $4", "paid £4"), registry, None)
    check(text.replace("Anna paid $4", "Beth paid $4"), registry, None)
    check(text.replace("25% for the tax. Anna paid $4 for the fee",
                       "$4 for the fee. Anna paid 25% for the tax"), registry, None)


@pytest.mark.parametrize("frame", ["did Nora {}", "was Nora able to {}"])
@pytest.mark.parametrize("predicate", ["keep", "retain", "take home"])
def test_net_proceeds_accepts_plain_and_idiomatic_retention(registry, frame, predicate):
    text = "Nora won $60. Nora paid $8 for the fee. How much " + frame.format(predicate) + "?"
    check(text, registry, 52)


@pytest.mark.parametrize("ending", ["take", "take to Beth", "take home to Beth", "keep home",
                                    "go home", "take a book home", "kept"])
def test_net_proceeds_requires_a_complete_retention_predicate(registry, ending):
    text = f"Nora won $60. Nora paid $8 for the fee. How much did Nora {ending}?"
    check(text, registry, None)


@pytest.mark.parametrize(("text", "expected"), [
    ("If 40% of students play soccer, 30% play tennis, and 10% play both, what percentage play neither?", 40),
    ("Half of the students play soccer. A quarter play tennis. 5% play both sports. "
     "What percent of the students do not play either sport?", 30),
    ("60% of adults play piano; 30% of adults play violin; 10% play both violin and piano. "
     "What percentage play neither piano nor violin?", 20),
    ("60% of adults own cars. 30% own bicycles. 10% own both. What percentage own neither vehicle?", 20),
    ("60% of adults own books. 30% own novels. 30% own both. What percentage own neither?", 40),
    ("75% of adults play piano. 25% play violin. 0% play both. What percentage play neither instrument?", 0),
])
def test_complement_of_two_memberships(registry, text, expected):
    assert not check(text, registry, expected).assumptions


@pytest.mark.parametrize("share, accepted", [
    ("0%", True), ("100 percent", True), ("25%", True),
    ("125%", False), ("Three thirds", False), ("Zero thirds", False),
])
def test_membership_percentages_can_explicitly_report_endpoints(registry, share, accepted):
    result = solve(f"{share} of students play tennis.", registry)
    shares = [f for f in result.store.by_kind(BatchEvidence) if f.kind == "membership-share"]
    assert bool(shares) == accepted


def test_membership_percentage_requires_matching_groups_and_denominators(registry):
    text = ("40% of students play baseball. 30% play tennis. 10% play both sports. "
            "What percentage of students play neither sport?")
    for original, replacement in [
        ("10% play both sports.", ""),
        ("10% play both sports", "10% of adults play both sports"),
        ("10% play both sports", "10% of tennis players play both sports"),
        ("30% play tennis", "30% play baseball"),
        ("both sports", "both tennis and soccer"),
        ("neither sport", "neither instrument"),
        ("both sports", "both instruments"),
        ("of students play neither", "of teachers play neither"),
        ("10% play", "35% play"),
        ("40% of", "95% of"),
        ("play baseball", "play cars"),
        ("30% play tennis", "30% own bicycles"),
    ]:
        check(text.replace(original, replacement), registry, None)


@pytest.mark.parametrize(("context", "material", "containers", "purpose"), [
    ("The manager of the warehouse intended to prepare documents for the inspection.", "paper", "cartons", "inspection"),
    ("The owner of the shop wanted to prepare meals for a trip.", "flour", "baskets", "trip"),
    ("The manager of the school hoped to prepare supplies for the project.", "oil", "barrels", "project"),
    ("The manager of the school wanted to prepare food for a meeting.", "rice", "bags", "meeting"),
    ("The owner of the store wanted to prepare food for a celebration.", "rice", "boxes", "celebration"),
    ("The manager of the warehouse wanted to prepare supplies.", "oil", "barrels", ""),
])
def test_preparation_purpose_and_measured_shipping_units(registry, context, material, containers, purpose):
    text = (f"{context} She ordered {material} in two-pound {containers} from three suppliers. "
            f"The first supplier delivered 3 {containers}. The second supplier delivered 2 {containers}. "
            f"All the {material} delivered by the three suppliers weighed 18 pounds. "
            f"How many {containers} did the third supplier deliver?")
    result = solve(text, registry)
    assert result.answer.value == 4, result.answer.reason
    assert not result.deficiencies()
    [preparation] = [fact for fact in result.store.facts if getattr(fact, "kind", "") == "purchaser-context"]
    assert preparation.marker == purpose
    assert preparation.verb == "prepare"


def test_preparation_and_shipping_keep_their_semantic_roles(registry):
    text = ("The manager of the store wanted to prepare food for a meeting. "
            "She ordered rice in two-pound baskets from two suppliers. The first supplier delivered 2 baskets. "
            "All the rice delivered by the two suppliers weighed 16 pounds. How many baskets did the second supplier deliver?")
    check(text, registry, 6)
    for old, new in [
        ("to prepare", "to preparing"),
        ("to prepare", "to prepared"),
        ("two-pound baskets", "two-gallon baskets"),
        ("rice", "tuition"),
        ("for a meeting", "for a student"),
        ("for a meeting", "for two meetings"),
        ("How many baskets", "How many barrels"),
        ("delivered 2 baskets", "delivered 2 cartons"),
        ("baskets", "classrooms"),
    ]:
        check(text.replace(old, new), registry, None)
