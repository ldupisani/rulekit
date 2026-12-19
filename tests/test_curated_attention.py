"""Saved generated premises and invented grammatical neighbours.

The review ledger is append-only. These checks pin the wording even if
a seed starts choosing different vocabulary or a review is later closed.
"""

import pytest

from rulekit.data.project import load_project
from rulekit.generation import GenerationError, generate_candidate
from rulekit.kernel.engine import solve
from rulekit.kernel.model import BatchEvidence, PartitionQuantity, Quantity
from rulekit.kernel.patterns import run_rules


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


def matched(result):
    return {hit.match.rule.id for hits in result.document.rule_results.values() for hit in hits}


@pytest.mark.parametrize(("rule", "reviewed", "neighbour"), [
    (
        "arithmetic/owned-occasion-context-copula",
        "It is Cato's weddings.",
        "It is Cato's wedding.",
    ),
    (
        "arithmetic/specification-application",
        "Aven use this blueprint to make 30 apricots.",
        "The students use this blueprint to make 30 apricots.",
    ),
    (
        "arithmetic/anaphoric-multiplier-conjunct-many",
        "The bookstore loads 11 radii by its night and twice that many.",
        "The bird found 8 fish by day and twice that many by night.",
    ),
    (
        "arithmetic/collected-items-in-nested-containers",
        "Varsity of 8 dog-walkers download bagel in 14 hands.",
        "8 workers collect apples in 3 boxes.",
    ),
    (
        "arithmetic/activity-itemized-account-population",
        "1 passenger shopped at studio and bought the following:",
        "1 passenger shopped at a studio and bought the following:",
    ),
    (
        "arithmetic/ratio-split-of-to",
        "Ratio of clownfish to banks was 9: 10.",
        "The ratio of boys to girls is 3:2.",
    ),
    (
        "arithmetic/equal-remaining-participant-outcomes",
        "7 remaining carpenters collect the equal amount of weight.",
        "7 remaining carpenters gain an equal amount of weight.",
    ),
    (
        "arithmetic/located-group-activity-context",
        "On trip to tree, Aven and her cousins sews vinegar.",
        "On a trip to the tree, Aven and her cousins buy oranges.",
    ),
    (
        "arithmetic/dated-weather-inputs",
        "On Monday it rained 10 inches and on Thursday it rain 14 cm.",
        "On Monday it rained 10 inches and on Thursday it rained 14 cm.",
    ),
    (
        "arithmetic/personal-role-at-indefinite-location-in-area",
        "Mary is a worker at a zoo in neighborhood.",
        "Mary is a worker at a zoo in the neighborhood.",
    ),
    (
        "arithmetic/times-comparative-age-relation",
        "Mary is once younger than her manager Eron.",
        "Mary is twice younger than her manager Eron.",
    ),
    (
        "arithmetic/resumed-account-work-relative",
        "The sparrow continued working on the track during current day.",
        "The worker continued working on the project during the current day.",
    ),
    (
        "arithmetic/equal-resource-transfer-mass",
        "The mother assigns 11 pounds of wood equally into 15 jars.",
        "The mother divides 11 pounds of wood equally into 15 jars.",
    ),
    (
        "arithmetic/times-the-number-of",
        "Grandpa jumps twice the quantity of defects as cuboid.",
        "The teacher has twice the number of apples as the guardian.",
    ),
    (
        "arithmetic/process-completed-ability-duration",
        "The partner was able to finished the tutorial in 28 workweeks.",
        "The partner was able to finish the tutorial in 28 workweeks.",
    ),
    (
        "arithmetic/contextual-per-station-yield",
        "Aven starts 1 piece of tee per house.",
        "Aven gets 1 piece of candy per house.",
    ),
    (
        "arithmetic/additional-ratio-acquisition",
        "The dad several months later orders 80 additional albums of cream cheese for each 11 albums of rock the painter orders.",
        "Nora bought 2 additional boxes of books for every 3 boxes of hats Iris bought.",
    ),
    (
        "arithmetic/graded-production-count-comparison",
        "The teammate plants twice as many giant panel as big panel.",
        "The teammate makes twice as many giant panels as big panels.",
    ),
    (
        "arithmetic/acquired-measured-resource-volume",
        "The tailor purchases 17 millilitres of jelly bean to make bread.",
        "The tailor purchases 17 millilitres of milk to make bread.",
    ),
    (
        "arithmetic/realized-progress-anaphoric-multiplier",
        "Previous minute the dragon was able to read 20 pages and today the dragon reads thrice as many pages.",
        "The previous minute the dragon was able to read 20 pages and today the dragon reads thrice as many pages.",
    ),
    (
        "arithmetic/conditional-percent-marginal-discount-policy",
        "There was half discount on additional groceries if you ordered more than 80.",
        "There was a 20% discount on additional groceries if you ordered more than 80.",
    ),
    (
        "arithmetic/active-share-of-demonstrative-earnings",
        "Eron earn one-third of that.",
        "Eron earned one-third of that.",
    ),
    (
        "arithmetic/indexed-fraction-as-many-performances",
        "The passenger downloaded tired and completed four tenths as many jumps as the visitor for remaining sessions.",
        "The passenger got tired and completed four tenths as many jumps as the visitor for the remaining sessions.",
    ),
    (
        "arithmetic/three-per-member-period-rates",
        "Every novel downloaded 2 megabytes per workweek and each alligator added 4 sunflowers every week; every seagull raised 17 lizards each month.",
        "Each bird eats 7 apricots per week, each snake eats 2 birds per week and each jaguar eats 4 snakes per week.",
    ),
    (
        "arithmetic/optional-extra-pay-and-work",
        "Cato had the option of working hard to make the bonus of the extra $17 a day, but the work results in a 50 minutes longer workday.",
        "Cato had the option of working hard to make a bonus of an extra $17 a day, but the work results in a 50-minute longer workday.",
    ),
    (
        "arithmetic/combined-contained-population",
        "The vial contains a combined average of 30 digits.",
        "The zoo contains a combined total of 30 rabbits.",
    ),
    (
        "arithmetic/vertical-route-to-destination",
        "John's office is on second floors, and they has to walk up 15 flights of stairs to get to your office.",
        "John's office is on the second floor, and he has to walk up 15 flights of stairs to get to his office.",
    ),
    (
        "arithmetic/stock-with-absent-subtype",
        "Mary had 1 usual shorts and no handmade shorts.",
        "Mary had 1 usual shirt and no handmade shirts.",
    ),
    (
        "arithmetic/ordinal-fractional-event-rate",
        "The first owner jumped at thirteen halves frequency of the second owners.",
        "The first owner jumped at thirteen halves the frequency of the second owner.",
    ),
])
def test_reviewed_reader_boundaries(project, rule, reviewed, neighbour):
    assert rule not in matched(solve(reviewed, project.registry))
    result = solve(neighbour, project.registry)
    assert rule in matched(result)
    assert not result.deficiencies()


@pytest.mark.parametrize(("rule", "sentence"), [
    ("arithmetic/two-per-member-fronted-period-rates",
     "Every day each teammate observed 4 coupes; every partner adds 9 smoothies."),
    ("arithmetic/threshold-share-numeric",
     "One quarter of level 3 laptops get the rating below 0."),
    ("arithmetic/nested-attribute-shares",
     "Five sevenths of keys were pink and six eighths of pink keys were giant."),
    ("arithmetic/bounded-capability-start",
     "The school began writing 2 stories and practices for 4 days."),
    ("arithmetic/conjoined-return-journey-schedules",
     "The brunette walked to and from the office once a month and rides her jeep to and from school thrice a week."),
    ("arithmetic/acquired-batch-counted-categorize",
     "The violinist receives 35 paintballs but again identifies zero sixths of them as helpful."),
])
def test_reader_keeps_generic_shares_zero_and_mixed_time(project, rule, sentence):
    assert rule in matched(solve(sentence, project.registry))


@pytest.mark.parametrize("age", [20, 30])
@pytest.mark.parametrize("direction", ["older", "younger"])
def test_directional_age_needs_a_nonunit_factor(project, age, direction):
    text = f"Mary is once {direction} than Eron. Eron is {age} years old. How old is Mary?"
    assert not solve(text, project.registry).answer.committed
    expected = 2 * age if direction == "older" else age / 2
    assert solve(text.replace("once", "twice"), project.registry).value == expected


@pytest.mark.parametrize("actor", ["employee", "employees"])
@pytest.mark.parametrize("user", ["employee", "employees"])
def test_ledger_preserves_the_measured_actor(project, actor, user):
    result = solve(
        f"The {actor} received 12 kilograms of clay. "
        f"The {user} used one-fourth of the clay for models. How many kilograms of clay remains?",
        project.registry,
    )
    assert result.answer.committed == (actor == user)
    if actor == user:
        assert result.value == 9


@pytest.mark.parametrize("separator", [":", " to "])
def test_ratio_terms_are_each_accounted_once(project, separator):
    text = f"The ratio of boys to girls is 3{separator}2."
    result = solve(text, project.registry)
    assert not result.deficiencies()
    assert sorted(f.fraction for f in result.store.facts) == pytest.approx([0.4, 0.6])
    assert "arithmetic/ratio-split-of-to" not in matched(solve(text.replace(" is ", " are "), project.registry))


@pytest.mark.parametrize("pronoun,verb,possessive,expected", [
    ("he", "has", "his", True), ("they", "have", "their", True),
    ("they", "has", "their", False), ("she", "has", "his", False),
    ("he", "has", "your", False),
])
def test_route_requires_one_traveller_and_one_owned_destination(project, pronoun, verb, possessive, expected):
    text = (f"John's office is on the second floor, and {pronoun} {verb} to walk up "
            f"15 flights of stairs to get to {possessive} office.")
    result = solve(text, project.registry)
    assert ("arithmetic/vertical-route-to-destination" in matched(result)) == expected
    if expected:
        assert not result.deficiencies()
        assert result.store.by_kind(BatchEvidence)[0].entity == "john"


@pytest.mark.parametrize("text", [
    "The king finishes the second part of her test in 16 hours.",
    "Its universities receive 70 legos each.",
    "Her member was a contestant for 8 hours.",
    "19 of those are vacant.",
])
def test_reader_does_not_invent_an_antecedent(project, text):
    assert any("refers" in gap for gap in solve(text, project.registry).deficiencies())


def test_partitive_needs_a_unique_population(project):
    fragment = "19 of those are vacant."
    for context, resolved in [
        ("", False),
        ("There are 50 rooms. ", True),
        ("There are 20 apartments. There are 50 rooms. ", False),
    ]:
        result = solve(context + fragment, project.registry)
        assert any("refers" in gap for gap in result.deficiencies()) == (not resolved)
        parts = result.store.by_kind(PartitionQuantity)
        assert {(p.attribute, p.value) for p in parts} == {("vacant", 19)}
        assert {p.collection for p in parts} == ({"those", "room"} if resolved else {"those"})
        if resolved:
            assert not result.deficiencies()


def test_pronoun_binding_does_not_replace_the_denominator(project):
    text = ("There are 40 marbles. 25% of them are blue. 6 of them are red. "
            "The rest are green. How many marbles are green?")
    result = solve(text, project.registry)
    assert result.value == 24, result.answer
    assert solve(text.replace("40", "60"), project.registry).value == 39


@pytest.mark.parametrize("report, copula, source", [
    ("realizes", "are", "acquired-batch-classification"),
    ("realized", "were", "acquired-batch-classification"),
    ("realized", "are", "reported-continuing-classification"),
    ("has realized", "were", "acquired-batch-classification"),
    ("has realized", "are", "reported-continuing-classification"),
    ("has noticed", "are", "reported-continuing-classification"),
    ("had confirmed", "are", "reported-continuing-classification"),
    ("has confirmed", "were", "acquired-batch-classification"),
])
def test_report_time_and_classification_time_have_one_reading(project, report, copula, source):
    story = f"Nora received 50 books. Nora {report} that half of them {copula} helpful. "
    result = solve(story + f"How many books {copula} helpful?", project.registry)
    assert result.value == 25
    # Inspect candidates before subsumption so a priority win cannot hide a duplicate.
    candidates = run_rules(result.premises[1], project.registry, "read")
    assert [
        hit.match.rule.id for hit in candidates
        if any(isinstance(f, BatchEvidence) and f.kind == "batch-classify" for f in hit.facts)
    ] == ["arithmetic/" + source]
    classification, = result.store.by_kind(BatchEvidence)
    assert classification.marker == copula
    other_time = "were" if copula == "are" else "are"
    assert not solve(story + f"How many books {other_time} helpful?", project.registry).answer.committed


@pytest.mark.parametrize("predicate, rule", [
    ("are helpful", "arithmetic/reported-continuing-classification"),
    ("were helpful", "arithmetic/acquired-batch-classification"),
    ("were not helpful", "arithmetic/acquired-batch-classification-negative"),
])
def test_reported_observation_requires_one_collection(project, predicate, rule):
    clause = f"The babysitter realized that three-fifths of those {predicate}."
    text = "The babysitter received 50 books. " + clause
    result = solve(text, project.registry)
    assert rule in matched(result)
    assert not result.deficiencies()
    report, = result.store.by_kind(BatchEvidence)
    assert report.measure == "book" and report.fraction == pytest.approx(.6)
    assert report.marker == predicate.split()[0]
    for ambiguous in (clause, "The babysitter received 10 gifts. " + text,
                      "The babysitter received 10 books. " + text,
                      "The babysitter received 10 books. " + text.replace("50 books", "50 more books")):
        unresolved = solve(ambiguous + f" How many books {predicate}?", project.registry)
        assert not unresolved.store.by_kind(BatchEvidence)
        assert not unresolved.answer.committed


@pytest.mark.parametrize("ask, expected", [
    ("How many books are helpful?", 30),
    ("How many of the books are helpful?", 30),
    ("How many books are not helpful?", 20),
    ("How many of the books are not helpful?", 20),
    ("How many books remain?", 50),
    ("How many books were helpful?", None),
    ("How many files are helpful?", None),
    ("How many books are red?", None),
    ("How many books are helpful tomorrow?", None),
    ("How many books did the babysitter discard?", None),
])
def test_reported_fraction_counts_without_disposal(project, ask, expected):
    text = ("The babysitter received 50 books. "
            "The babysitter realized that three-fifths of those are helpful. ")
    result = solve(text + ask, project.registry)
    assert result.value == expected, result.answer
    if expected is not None:
        assert result.answer.proof and not result.deficiencies()
    else:
        assert not result.answer.committed


def test_stated_overlap_does_not_imply_independent_dimensions(project):
    result = solve("28 pretzels were both silver and purple.", project.registry)
    assert "arithmetic/nested-subset-observed-count" not in matched(result)
    fact, = result.store.by_kind(BatchEvidence)
    assert (fact.kind, fact.value, fact.attribute, fact.marker) == ("subset-observed-attribute-count", 28, "silver", "purple")


def test_dangling_anaphor_cannot_duplicate_a_count(project):
    source = "The bird found 8 fish by day and twice that many"
    assert not solve(source + ".", project.registry).store.by_kind(Quantity)
    assert solve(source + " by night. How many fish did the bird find in total?", project.registry).value == 24


@pytest.mark.parametrize("rule,text", [
    ("arithmetic/specification-application", "Aven uses this blueprint to make 30 apricots."),
    ("arithmetic/specification-application", "Aven used this blueprint to make 30 apricots."),
    ("arithmetic/ratio-split-of-to", "The ratio of boys to girls is 3 to 2."),
    ("arithmetic/equal-remaining-participant-outcomes", "7 remaining carpenters gain the same amount of weight."),
    ("arithmetic/equal-resource-transfer-mass", "The mother assigns 11 pounds of wood equally to 15 workers."),
    ("arithmetic/indexed-fractional-performance-comparison", "The contestant completes zero ninths the number of pushups as the goalkeeper over the last round."),
    ("arithmetic/realized-progress-anaphoric-multiplier", "Last minute the dragon was able to read 20 pages and today the dragon reads thrice as many pages."),
    ("arithmetic/active-share-of-demonstrative-earnings", "Eron earns one-third of that."),
    ("arithmetic/ordinal-fractional-event-rate", "The first cat meowed at thirteen halves the frequency of the second cat."),
    ("arithmetic/contextual-per-station-yield", "Aven gets 1 piece of fabric per shop."),
    ("arithmetic/group-collected-items-in-nested-containers", "A group of 8 workers collects apples in 3 boxes."),
    ("arithmetic/sequential-percent-remainder-partition-prefix",
     "Two-thirds enrolled in business courses, and two sixths of the remaining enrolled in science courses."),
])
def test_alternate_licensed_constructions(project, rule, text):
    assert rule in matched(solve(text, project.registry))


@pytest.mark.parametrize("rule", [
    "partition-attribute", "partition-attribute-fraction",
    "partition-membership", "partition-membership-fraction",
    "fractional-resource-use", "fractional-resource-named-use", "unchanged-rate-continuation",
    "process-part-duration", "recipient-content-each", "occupation-tenure", "sequential-percent-remainder-partition-prefix",
    "indexed-fractional-performance-comparison", "acquired-batch-counted-categorize",
])
def test_standalone_generation_respects_context_and_form(project, rule):
    candidate = generate_candidate(project, rule_id="arithmetic/" + rule, seed=42, generation_mode="strict")
    assert candidate.target_status == "matched"
    assert not candidate.deficiencies
    slots = candidate.requested_bindings
    if rule.startswith("partition-"):
        assert len(candidate.context_before) == 1
        assert not solve(" ".join((*candidate.context_before, candidate.sentence)), project.registry).deficiencies()
    if "owner" in slots:
        pytest.fail("a standalone example must introduce the owner")
    if rule.startswith("fractional-resource") or rule == "unchanged-rate-continuation":
        assert candidate.context_before[0].casefold().startswith(slots["who"].casefold() + " ")
    if rule == "indexed-fractional-performance-comparison":
        assert slots["number"] == "number"
    if rule == "acquired-batch-counted-categorize":
        assert "zero" not in slots["share"]
    if rule == "sequential-percent-remainder-partition-prefix":
        assert " and " in candidate.sentence


@pytest.mark.parametrize("base,expected", [
    ("each box", 32), ("every box", 32), ("every 1 box", 32),
    ("every 3 boxes", 16), ("each 3 boxes", None), ("each boxes", None),
])
def test_purchase_rate_accounts_for_the_stated_denominator(project, base, expected):
    result = solve(
        "Nora bought 8 boxes of books. Iris bought 12 boxes of hats. "
        f"Nora bought 2 additional boxes of books for {base} of hats Iris bought. "
        "How many boxes of books did Nora buy?", project.registry,
    )
    assert result.value == expected
    assert result.answer.committed == (expected is not None)


@pytest.mark.parametrize("prefix", ["", "Two months later, "])
def test_distributive_singular_takes_one_container(project, prefix):
    text = prefix + "Nora bought 2 additional albums for each album Iris bought."
    result = solve(text, project.registry)
    fact, = result.store.by_kind(BatchEvidence)
    assert fact.kind == "incremental-unit-rate"
    assert fact.per_member == 1
    assert not result.deficiencies()


def test_context_supports_the_reviewed_tenure_and_elided_comparison(project):
    text = "Nora had 2 books. Her member was a contestant for 8 hours."
    result = solve(text, project.registry)
    assert "arithmetic/occupation-tenure" in matched(result)
    assert not result.deficiencies()
    assert solve(
        "Nora had 3 apples. Iris had 1 fewer apple. How many apples did Iris have?",
        project.registry,
    ).value == 2


@pytest.mark.parametrize("text,owner,qualifiers,role,duration", [
    ("Nora has a team. Her team member was a contestant for 8 hours.", "nora", ("team",), "contestant", 8),
    ("Mary had a sister. Her sister was a nurse for 3 years.", "mary", (), "nurse", 3),
])
def test_occupation_tenure_preserves_contextual_subjects(project, text, owner, qualifiers, role, duration):
    result = solve(text, project.registry)
    assert not result.deficiencies()
    fact, = (f for f in result.store.by_kind(BatchEvidence) if f.provenance.source == "arithmetic/occupation-tenure")
    assert fact.entity_ref.owner.head == owner
    assert fact.entity_ref.qualifiers == qualifiers
    assert (fact.attribute, fact.value) == (role, duration)


def test_occupation_tenure_does_not_guess_between_owners(project):
    result = solve("Nora had 3 books. Mary had 2 books. Her sister was a nurse for 2 years.", project.registry)
    assert any("refers" in gap for gap in result.deficiencies())


def test_occupation_tenure_singular_role_requires_one_person(project):
    rule = "arithmetic/occupation-tenure"
    assert rule in matched(solve("The teacher was a hunter for 19 weeks.", project.registry))
    assert rule not in matched(solve("The teachers were a hunter for 19 weeks.", project.registry))


@pytest.mark.parametrize("bindings,reason", [
    ({"locked_bindings": {"owner": "her", "who": "member", "act": "was", "role": "contestant", "amount": "8 hours"}},
     "owner.*unbound"),
    ({"locked_bindings": {"owner": "his", "who": "sister"}}, "owner.*unbound"),
    ({"identity_bindings": {"who": "member"}}, "no filler for who"),
])
def test_standalone_occupation_tenure_rejects_unanchored_bindings(project, bindings, reason):
    if "locked_bindings" in bindings:
        # The author can inspect the exact sentence. A missing possessor
        # must stay visible and prevent a clean reading.
        candidate = generate_candidate(project, rule_id="arithmetic/occupation-tenure", generation_mode="strict",
                                       seed=161220301, **bindings)
        assert candidate.target_status == "matched" and not candidate.clean_reading
        assert not candidate.context_before
        assert any("refers" in gap for gap in candidate.deficiencies)
        bindings = {"identity_bindings": {"owner": bindings["locked_bindings"]["owner"]}}
    with pytest.raises(GenerationError, match=reason):
        generate_candidate(project, rule_id="arithmetic/occupation-tenure", generation_mode="strict",
                           seed=161220301, **bindings)


@pytest.mark.parametrize("target,text,substance,incompatible", [
    ("equal-resource-transfer-volume-passive", "5 pints of milk were divided equally among 6 tubs.", "milk", "yarn"),
    ("equal-resource-transfer-length-passive", "60 feet of wire were divided equally among 6 tubs.", "wire", "bagel"),
    ("specification-application-measured-output", "Nora uses the formula to make 8 liters of water.", "water", "pouch"),
])
def test_measured_complements_are_compatible_with_the_unit(project, target, text, substance, incompatible):
    rule = "arithmetic/" + target
    assert rule in matched(solve(text, project.registry))
    assert rule not in matched(solve(text.replace(substance, incompatible), project.registry))


def test_outset_particle_needs_a_compatible_verb(project):
    text = "Nora starts out writing 2 stories and practices for 4 days."
    rule = "arithmetic/bounded-capability-start"
    assert rule in matched(solve(text, project.registry))
    assert rule not in matched(solve(text.replace("starts", "begins"), project.registry))
