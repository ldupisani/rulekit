"""Pair the original evidence with a supported reading of the same construction."""
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_candidate, retest_candidate
from rulekit.generation.reviews import read_review_history
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/curated"))


@pytest.fixture(scope="module")
def reviewed(project):
    return {row.get("resolves") or row["id"]: row for row in read_review_history(project, 10000)}


def sources(registry, text):
    return {f.provenance.source for f in solve(text, registry).store.facts}


@pytest.mark.parametrize("review_id,control", [
    ("rev-ea6fcbfe5e024693",
     "Mary gets 90 pieces of peach per house in her subdivision."),
    ("rev-c9796bb85a33415e",
     "There are a fifth as many gold crayons as there are black-and-white and brown crayons."),
    ("rev-ec392b31adfe4dd6",
     "The only meal the worker has limited stock of is frosting so she counts how many jars she needs."),
    ("rev-34682b9ca5e04086",
     "The farmer grew 1 fewer apple and twice as many pears as oranges."),
    ("rev-e90213a78a684e1e",
     "The worker writes for 35 minutes."),
    ("rev-5fdb41a7058d429c",
     "Bira traded the rest."),
    ("rev-6d08383e82a54e17",
     "1 filter eliminated six ninths of germs and another filter eliminated one quarter of germs."),
    ("rev-36f831a739084a1d",
     "The first 20 wardrobes have a total of 36 fans."),
    ("rev-7e9daf676a2d4018",
     "The worker worked 7 minutes each hour in the main shifts and three tenths that amount on the second project."),
    ("rev-1f86daba9f2e429b",
     "The car traveled a total of 5 miles around the ring."),
    ("rev-cac34a9552c54b62",
     "Aven knew the shopkeeper produced 1-ounce platters of gummy worms and needed 4 oz of candy."),
    ("rev-e4c946ab79e541a1",
     "The grandma sells 9 pounds sterling worth of coupons."),
    ("rev-0c6ce31a07674bb5",
     "The daughter paid an additional 6 cents for the initial payment."),
    ("rev-37d7fdf61ac24b99",
     "The worker needed 5 gallons of vinegar to repair the rest of the panel."),
    ("rev-dbfac29e934c408d",
     "The second dog jumped 4 times per year."),
    ("rev-b078af37a0e34979",
     "The worker also spent half the week thrice a year feeding his chihuahua."),
    ("rev-b4437b2a2743447e",
     "Arden paid twice this much."),
    ("rev-fd448fa575a54b63",
     "12 of the goats stay in their own cage, and the remaining goats go into a display cage."),
    ("rev-8a24c2f700704967",
     "The worker removed 19 grams of water from the solution in the pool without losing salt."),
    ("rev-9230716225b14078",
     "One half of 14 workers receive an average of 13 cents each year while the rest receive an average of 6 cents each year."),
    ("rev-a99bc02d25bb4ea3",
     "The worker averages 28 tasks each second over the first 12 years."),
    ("rev-9355a289042c4d55",
     "The technician bought cards at the post office."),
    ("rev-b782e442d11648f6",
     "The tank contains 3 kilograms of alloy which is 80% tin by mass."),
    ("rev-6446e790f0884d2e",
     "The athlete uses an eighth of the original chocolate for the bread."),
    ("rev-610bbc49e0844dad",
     "The machine cuts an 80-yard by 1-centimeter rectangle of paper."),
    ("rev-c3edd582edbf4321",
     "After getting back from the bank, the goalkeeper finds that eight ninths of the dimes are silver dimes worth $1 each."),
    ("rev-f963409bf3694058",
     "The solution contained 5% plastic beads."),
    ("rev-e977b4d8a9424401",
     "The aunt sells twice as much this day."),
    ("rev-62435d3dbc704148",
     "The table had twice that many."),
    ("rev-b024dc96c3e24dcc",
     "Dena uses the same ratio for the crew."),
    ("rev-9bc9dee725114923",
     "The first 2 boxes have 70 jackets each upon the van."),
    ("rev-5d72ddd95d344503",
     "The person had 8 ft of fabric."),
    ("rev-597fca9fb1c04d54",
     "The shop paid a quarter for tax."),
    ("rev-4833568d76a44773",
     "The conch contains 2 less than thirty-six fifths as many bookings aboard the van as the grandmother contains."),
])
def test_reader_boundaries(project, reviewed, review_id, control):
    row = reviewed[review_id]

    def matches(sentence):
        candidate = retest_candidate(
            project, rule_id=row["target_rule"], sentence=sentence, seed=0,
            context_before=tuple(row["context_before"]), context_after=tuple(row["context_after"]),
        )
        return candidate.target_status == "matched"

    assert not matches(row["sentence"])
    assert matches(control)


@pytest.mark.parametrize("review_id", [
    "rev-4675da75b10b441d",
    "rev-9fc3c9b0b81d46ad",
    "rev-b91fa3eb0591478e",
    "rev-f010b955dde94e66",
    "rev-4a77c1f574084fcd",
    "rev-f5a7d1dc484b4a4b",
])
def test_generation_preferences_preserve_the_reader(project, reviewed, review_id):
    row = reviewed[review_id]
    target = row["target_rule"]
    text = " ".join([*row["context_before"], row["sentence"], *row["context_after"]])
    assert target in sources(project.registry, text)
    for seed in (1, 2):
        candidate = generate_candidate(project, rule_id=target, seed=seed, generation_mode="strict")
        assert candidate.clean_reading and candidate.target_status == "matched"
        assert not candidate.grammar_deficiencies


def test_names_retain_an_unresolved_extent(project):
    result = solve("Vega is twice as long as Orion.", project.registry)
    assert [r.kind for r in result.store.facts] == ["relative-named-extent"]
    assert not result.answer.committed


@pytest.mark.parametrize("opening,expected", [
    ("", False),
    ("Mira can inspect 5 toys per hour.", True),
    ("Nora can inspect 5 toys per hour.", False),
    ("Mira can repair 5 toys per hour.", False),
    ("Mira can inspect 5 toys per hour. Mira can inspect 4 books per hour.", False),
])
def test_omitted_object_requires_one_matching_rate(project, opening, expected):
    facts = sources(project.registry, f"{opening} Mira inspected for 9 minutes.")
    assert ("arithmetic/account-activity-duration" in facts) == expected


@pytest.mark.parametrize("phrase,expected", [
    ("6 additional cents", True), ("an additional 6 cents", True),
    ("an 6 additional cents", False), ("a additional 6 cents", False),
])
def test_the_article_introduces_the_modifier(project, phrase, expected):
    facts = sources(project.registry, f"The worker paid {phrase} for the initial payment.")
    assert ("arithmetic/additional-initial-payment" in facts) == expected


def test_ordinal_frequency_needs_an_appropriate_actor(project):
    rule = "arithmetic/ordinal-event-rate"
    assert rule in sources(project.registry, "The first cat meows twice per month.")
    assert rule not in sources(project.registry, "The first scanner meows twice per month.")
    assert rule not in sources(project.registry, "The first cat meows triple per month.")


def test_usable_rectangles_have_two_positive_axes(project):
    rule = "arithmetic/cut-measured-region"
    for first, second, expected in [(3, 4, True), (0, 4, False), (3, 0, False)]:
        facts = sources(project.registry, f"Mira cuts a {first}-foot by {second}-foot rectangle of paper.")
        assert (rule in facts) == expected


def test_trace_exposes_the_share_and_its_numeric_approximation(project):
    from rulekit.server.api import TraceBody, trace_project

    result = trace_project(project, TraceBody(text=(
        "Nora denied one third of the 15 students from Ashton. "
        "What fraction of the students did Nora deny?"
    )))
    assert result["answer"]["exact_value"] == "1/3"
    assert result["answer"]["value"] == pytest.approx(1 / 3)
    assert result["facts"][0]["exact_fields"] == {"fraction": "1/3"}


def test_archived_comparison_still_requires_a_coherent_period(project, reviewed):
    row = reviewed["rev-83792ae5fadb4dc9"]
    assert row["verdict"] == "invalid"
    candidate = retest_candidate(
        project, rule_id=row["target_rule"], sentence=row["sentence"], seed=0,
    )
    assert candidate.target_status == "absent"
