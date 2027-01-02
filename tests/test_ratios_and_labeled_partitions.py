"""Phase 3 (GSM8K 201–300): Fleet capacity complements, bare percent & fraction
class partitions, colon ratios in groups, shared subgroup payouts, and
labeled-group ('class A/B/C') cohort partitions.
"""

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import (
    generate_ask_scenario,
    generate_candidate,
    list_ask_availability,
    list_rule_availability,
)
from rulekit.kernel.engine import solve
from rulekit.kernel.model import BatchEvidence

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def project():
    return load_project(REPO / "projects/curated")


@pytest.mark.parametrize("rule", [
    "arithmetic/bare-fraction-are-class",
    "arithmetic/fraction-of-possessed-sales-are-class",
])
@pytest.mark.parametrize("seed", [17, 29, 43])
def test_standalone_fraction_generation(project, rule, seed):
    candidate = generate_candidate(project, rule_id=rule, seed=seed, generation_mode="strict")
    assert candidate.target_status == "matched" and candidate.clean_reading, candidate.deficiencies
    assert candidate.sentence.endswith(".") and "," not in candidate.sentence
    result = solve(candidate.sentence, project.registry)
    share, = result.store.by_kind(BatchEvidence)
    assert share.provenance.source == rule and share.kind == "cohort-fraction-share"
    assert 0 < share.value < 1 and not result.deficiencies()


@pytest.mark.parametrize("text,value", [
    ("One-third are netbooks.", 1 / 3),
    ("Half were girls.", 0.5),
    ("40% are men.", 0.4),
    ("Half of their sales are laptops, one-third are netbooks, and the rest are desktops.", 1 / 3),
])
def test_bare_fraction_is_the_local_subject(project, text, value):
    result = solve(text, project.registry)
    share, = [b for b in result.store.by_kind(BatchEvidence)
              if b.provenance.source == "arithmetic/bare-fraction-are-class"]
    assert share.value == pytest.approx(value)
    units = result.premises[0].units
    index = max(i for i, u in enumerate(units) if u.sense() == "fraction")
    subject, = [ob for ob in units[index + 1].obligations() if ob.need == "subject"]
    assert subject.target is units[index]


def test_fraction_subject_does_not_supply_a_missing_population(project):
    text = "One-third are boys. The rest are girls. How many fewer boys are there than girls?"
    assert not solve(text, project.registry).answer.committed
    negative = solve("Half are not girls.", project.registry)
    assert not any(b.kind == "cohort-fraction-share" for b in negative.store.by_kind(BatchEvidence))


@pytest.mark.parametrize("story,smaller,larger,delta,form", [
    ("A library has 150 visitors. 40% are men. The rest are women.", "men", "women", 30,
     "{} are there than {}"),
    ("A school has 80 students. 25% are boys. The rest are girls.", "boys", "girls", 40,
     "{} than {} are there"),
    ("A library has 60 men. A library has 90 women.", "men", "women", 30,
     "{} are there than {}"),
    ("Nora has 6 books. Nora has 10 pens.", "books", "pens", 4, "{} than {} does Nora have"),
    ("Maren bought 8 packs of red balls and 5 packs of blue balls. Each pack contained 12 balls.",
     "blue balls", "red balls", 36, "{} than {} did Maren buy"),
])
def test_label_differences_respect_the_requested_order(project, story, smaller, larger, delta, form):
    for direction, first, second in (("more", larger, smaller), ("fewer", smaller, larger)):
        stem = f"{story} How many {direction} "
        assert solve(stem + form.format(first, second) + "?", project.registry).value == delta
        assert not solve(stem + form.format(second, first) + "?", project.registry).answer.committed


@pytest.mark.parametrize("story,expected", [
    ("A library has 150 visitors. 50% are men. The rest are women.", 0),
    ("A library has 100 visitors. 29% are men. The rest are women.", 42),
    ("A library has 101 visitors. 40% are men. The rest are women.", None),
    ("A library has 101 visitors. 50% are men. The rest are women.", None),
    ("A library has 150 visitors. 40% are men.", None),
    ("A library has 150 visitors. 40% are men. The rest are girls.", None),
    ("A library has 150 visitors. 40% are men. 20% are men. The rest are women.", None),
    ("A library has 150 visitors. 30% are men. 20% are women. The rest are women.", None),
    ("A library has 150 visitors. A school has 80 students. 40% are men. The rest are women.", None),
])
def test_class_comparison_requires_unique_whole_counts(project, story, expected):
    for question in ("How many fewer men are there than women?", "How many more women are there than men?"):
        result = solve(f"{story} {question}", project.registry)
        assert result.value == expected, result.answer.reason
        assert result.answer.committed == (expected is not None)


def test_count_comparison_excludes_mass_comparatives(project):
    text = "A library has 150 visitors. 40% are men. The rest are women. How many less men are there than women?"
    assert not solve(text, project.registry).answer.committed


def test_held_comparison_requires_the_stated_population(project):
    stem = "A library has 150 visitors. 40% are men. The rest are women. How many fewer men than women "
    assert solve(stem + "does the library have?", project.registry).value == 30
    assert not solve(stem + "does Dana have?", project.registry).answer.committed
    assert not solve(stem + "did the library sell?", project.registry).answer.committed


@pytest.mark.parametrize(
    "text,expected",
    [
        # Fleet capacity minus binary complement class
        (
            "Four buses are used to transport passengers. "
            "Each bus carries 30 passengers, 50 of which are boys. "
            "How many are girls?",
            70.0,
        ),
        (
            "Three vans are used to carry visitors. "
            "Each van seats 16 visitors, 18 of which are women. "
            "How many are men?",
            30.0,
        ),
        # Non-complement class or subset exceeding total must decline
        (
            "Four buses are used to transport passengers. "
            "Each bus carries 30 passengers, 50 of which are boys. "
            "How many are adults?",
            None,
        ),
        (
            "Four buses are used to transport passengers. "
            "Each bus carries 10 passengers, 50 of which are boys. "
            "How many are girls?",
            None,
        ),
        # Clean percentage + rest class difference (duplicated-word typo declines)
        (
            "A library has 150 visitors. 40% are men. The rest are women. "
            "How many more women are there than men?",
            30.0,
        ),
        (
            "A library has 150 visitors. 40% are men. The rest are women. "
            "How many women more women are there than men?",
            None,
        ),
        # Fractional sales breakdown + conditional total (both able-to-sell and direct sold)
        (
            "Maren owns a shop. Half of their sales are laptops, one-third are netbooks, "
            "and the rest are desktops. "
            "If Maren's shop was able to sell a total of 60 computers, how many of them are desktops?",
            10.0,
        ),
        (
            "Maren owns a shop. Half of their sales are laptops, one-third are netbooks, "
            "and the rest are desktops. "
            "If Maren's shop sold a total of 60 computers, how many of them are laptops?",
            30.0,
        ),
        # Fractions summing > 1 must decline
        (
            "Maren owns a shop. Half of their sales are laptops, two-thirds are netbooks, "
            "and the rest are desktops. "
            "If Maren's shop sold a total of 60 computers, how many of them are desktops?",
            None,
        ),
        # Colon ratio in group + total population + equal share payout
        (
            "The ratio of boys to girls in a group is 3:5. "
            "The total number of children in the group is 80. "
            "If the boys are given $1200 to share, how much money does each boy receive?",
            40.0,
        ),
        # Reordered premises: total stated before ratio
        (
            "The total number of children in the group is 120. "
            "The ratio of boys to girls in a group is 2:3. "
            "If the girls are given $1440 to share, how much money does each girl receive?",
            20.0,
        ),
        # Non-divisible ratio must decline
        (
            "The ratio of boys to girls in a group is 3:5. "
            "The total number of children in the group is 82. "
            "If the boys are given $1200 to share, how much money does each boy receive?",
            None,
        ),
        # Labeled-group ('group A/B/C') cohort partition with fewer and more offsets
        (
            "Bram attends a small academy, which teaches 100 students in three groups. "
            "30% of the students are in group A, and group B has 10 students fewer than group A. "
            "The rest are in group C. "
            "How many students are in this group?",
            50.0,
        ),
        (
            "A college teaches 120 visitors in three groups. "
            "25% of the visitors are in group A, and group B has 15 visitors more than group A. "
            "The rest are in group C. "
            "How many visitors are in this group?",
            45.0,
        ),
        # Ambiguous demonstrative antecedent (two groups in last sentence) declines
        (
            "A college teaches 100 students in three groups. "
            "The rest are in group C. "
            "30% of the students are in group A, and group B has 10 students fewer than group A. "
            "How many students are in this group?",
            None,
        ),
    ],
)
def test_phase3_ratios_and_labeled_partitions(project, text, expected):
    res = solve(text, project.registry)
    if expected is None:
        assert not res.answer.committed, f"unexpected commit {res.value} for: {text}"
    else:
        assert res.value == pytest.approx(expected), f"got {res.value} ({res.answer.reason}) for: {text}"


PHASE3_RULES = [
    "arithmetic/fleet-used-to-transport",
    "arithmetic/of-which-subset-are-class",
    "arithmetic/fraction-of-possessed-sales-are-class",
    "arithmetic/bare-fraction-are-class",
    "arithmetic/able-to-sell-total-items",
    "arithmetic/store-sold-total-items",
    "arithmetic/colon-ratio-of-subgroups-in-group",
    "arithmetic/total-number-of-group-is",
    "arithmetic/subgroup-given-amount-to-share",
    "arithmetic/institution-teaches-cohort-in-groups",
    "arithmetic/percent-of-cohort-in-labeled-group",
    "arithmetic/labeled-group-comparative-offset",
    "arithmetic/rest-in-labeled-group",
]

PHASE3_ASKS = [
    "ask/complement-class-count",
    "ask/partition-class-difference",
    "ask/how-many-of-them-are-class",
    "ask/each-subgroup-member-receives-money",
    "ask/how-many-in-demonstrative-group",
]


def test_phase3_all_rules_and_asks_generate(project):
    rule_av = {item.id: item for item in list_rule_availability(project)}
    for rid in PHASE3_RULES:
        assert rule_av[rid].supported, f"{rid} not generative: {rule_av[rid].reason}"
        cand = generate_candidate(project, rule_id=rid, seed=0, generation_mode="strict")
        assert cand.target_rule == rid

    ask_av = {item.id: item for item in list_ask_availability(project)}
    for aid in PHASE3_ASKS:
        assert ask_av[aid].supported, f"{aid} not generative: {ask_av[aid].reason}"
        scen = generate_ask_scenario(project, ask_id=aid, seed=0, scenario_mode="ask_only")
        assert scen.target_ask == aid
