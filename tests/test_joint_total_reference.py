"""Anaphoric joint holdings, ordered shares and the limits of a count."""
from fractions import Fraction

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario, generate_candidate, retest_candidate
from rulekit.kernel.engine import solve
from rulekit.kernel.model import AllocationRatio, BatchEvidence, GroupTotal, Quantity
from rulekit.validation.generation_coverage import SEEDS


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


@pytest.fixture(scope="module")
def reg(project):
    return project.registry


COMPARISON = "Dena has 4 more books than Fia."
ASK = "How many books does Dena have?"
RATIO = "Paige and Quinn have coins in the ratio 2:3."
WITHDRAWAL = "Quinn spends half of her coins on toys."
REMAINDER = "How many coins will Quinn have left over?"
MARKERS = ["total", "in total", "together", "all together", "altogether", "combined", "in all"]


def joint(result, amount, names, measure, assumed=False):
    assert not result.deficiencies()
    total, = result.store.by_kind(GroupTotal)
    assert (total.value, total.measure, total.members) == (amount, measure, names)
    assert total.provenance.assumption is assumed
    assert not any(row.kind == "ratio-pool" for row in result.store.by_kind(BatchEvidence))
    return total


@pytest.mark.parametrize("marker", MARKERS)
def test_joint_count_uses_one_pair_and_one_measure(reg, marker):
    s = solve(f"{COMPARISON} They have 12 books {marker}. {ASK}", reg)
    assert s.value == 8
    total = joint(s, 12, ("dena", "fia"), "book")
    assert total.provenance.temporal_perspective == "present"
    assert s.premises[1].units[0].features["referent_group"] == total.members
    assert sorted(q.value for q in s.store.by_kind(Quantity)) == [4, 8]
    assert any(o.source == "total-participants" and o.outcome == "bound"
               for o in s.log.journal.observations)


@pytest.mark.parametrize("total", [
    "They have 12 books in total.", "The total number of books they have is 12.",
    "They have a total of 12 books.", "They have 12 in total.",
])
def test_a_pronoun_without_members_is_pending(reg, total):
    s = solve(f"{total} {ASK}", reg)
    assert not s.answer.committed and not s.store.by_kind(GroupTotal)
    assert not s.store.by_kind(BatchEvidence)
    assert any(not ob.met and ob.need == "refers" for u in s.premises[0].units for ob in u.obligations())


@pytest.mark.parametrize("total", [
    "They have 12 in total.", "They had 12 books in total.", "They have 12 red books in total.",
    "They have 12 books in total in Paris.", "They have 12 books in total yesterday.",
    "They sold 12 books in total.", "They have 12 books all total.", "They have 12 books in combined.",
    "The total number of books they have was 12.",
    "They have 12 pencils in total.", "They have 12 books in total. They have 18 books in total.",
    "Iris has 2 more books than Kim. They have 12 books in total.",
    "Iris and Kim have books in the ratio 2:3. They have 12 books in total.",
])
def test_no_unlicensed_splits(reg, total):
    result = solve(f"{COMPARISON} {total} {ASK}", reg)
    assert not result.answer.committed
    assert not any(q.is_state for q in result.store.by_kind(Quantity))


def test_count_head_and_conditional_scope(reg):
    result = solve(f"{COMPARISON} The total number of books they have is 12. {ASK}", reg)
    assert result.value == 8
    joint(result, 12, ("dena", "fia"), "book")
    text = "Mira has twice as many pencils as Leo. If they have 12 pencils in total, how many pencils does Leo have?"
    result = solve(text, reg)
    assert result.value == 4
    joint(result, 12, ("mira", "leo"), "pencil", True)
    assert all(q.provenance.assumption for q in result.store.by_kind(Quantity))


@pytest.mark.parametrize("total", [f"they have 120 coins {m}" for m in MARKERS] + [
    "they have 120 in total", "the total number of coins they have is 120",
    "they have a total of 120 coins",
])
def test_conditional_ratio_uses_the_same_resolved_total(reg, total):
    text = f"{RATIO} If {total}, and {WITHDRAWAL[:-1]}, {REMAINDER[0].lower() + REMAINDER[1:]}"
    s = solve(text, reg)
    assert s.value == 36
    joint(s, 120, ("paige", "quinn"), "coin", True)
    assert len(s.assumptions) == 2
    assert not s.store.by_kind(Quantity)


@pytest.mark.parametrize("holders", ["Paige and Quinn", "Quinn and Paige"])
def test_joint_roster_cannot_reverse_the_ratio(reg, holders):
    s = solve(f"{RATIO} {holders} have 120 coins in total. {WITHDRAWAL} {REMAINDER}", reg)
    assert s.value == 36
    ratio, = s.store.by_kind(AllocationRatio)
    assert (ratio.first, ratio.second) == ("paige", "quinn")


@pytest.mark.parametrize("phrase", [
    "They have 120 beads in total.", "They have 121 coins in total.", "They had 120 coins in total.",
    "They have 120 red coins in total.", "Quinn and Mia have 120 coins in total.",
    "They have 120 coins in total in Paris.", "Paige and Quinn had 120 coins in total.",
    "Mia and Leo have coins in the ratio 2:3. They have 120 in total.",
    "Paige and Quinn have books in the ratio 2:3. They have 120 in total.",
])
def test_no_unsupported_allocation(reg, phrase):
    assert not solve(f"{RATIO} {phrase} {WITHDRAWAL} {REMAINDER}", reg).answer.committed


@pytest.mark.parametrize("marker", ["in total", "altogether"])
def test_indivisible_shares_are_never_rounded(reg, marker):
    text = f"Mira has 3 more books than Leo. They have 12 books {marker}. How many books does Mira have?"
    s = solve(text, reg)
    assert not s.answer.committed and not s.store.by_kind(Quantity)


@pytest.mark.parametrize("unit", ["dollars", "pizzas", "miles", "hours"])
def test_divisible_quantities_keep_exact_shares(reg, unit):
    result = solve(f"Mira has 3 more {unit} than Leo. They have 12 {unit} in total. "
                   f"How many {unit} does Mira have?", reg)
    assert result.value == 7.5
    shares = {q.entity: q.value.ratio for q in result.store.by_kind(Quantity)}
    assert shares == {"mira": Fraction(15, 2), "leo": Fraction(9, 2)}


def test_tense_of_holding_is_independent_of_reporting_verb(reg):
    ratio = "The ratio of coins that Paige had to that which Quinn had is 2:3."
    result = solve(f"{ratio} They had 120 in total.", reg)
    prior, = result.store.by_kind(AllocationRatio)
    assert prior.holding and prior.provenance.temporal_perspective == "past"
    total = joint(result, 120, ("paige", "quinn"), "coin")
    assert total.provenance.temporal_perspective == "past"
    assert not solve(f"{ratio} They have 120 in total.", reg).store.by_kind(GroupTotal)
    assert not solve(ratio.replace("Quinn had", "Quinn has"), reg).store.by_kind(AllocationRatio)


def test_coordinated_common_nouns_are_both_holders(reg):
    text = "The coworker and the artist have coins in the ratio 2:3. They have 120 in total."
    result = solve(text, reg)
    joint(result, 120, ("coworker", "artist"), "coin")
    assert result.premises[1].units[0].features["referent_measure"] == "coin"
    assert not result.store.by_kind(Quantity)


def test_ordered_distribution_does_not_assert_a_holding(reg):
    text = "The prize is shared among 2 coworkers Bira and Mary in the ratio 2:3 respectively."
    result = solve(f"{text} They have 120 in total.", reg)
    ratio, = result.store.by_kind(AllocationRatio)
    assert not ratio.holding and not result.store.by_kind(GroupTotal)


@pytest.mark.parametrize("rival", [
    "Dena and Fia have coins in the ratio 1:2.",
    "Dena has 4 more coins than Fia.",
    "Paige and Quinn have beads in the ratio 1:2.",
])
def test_competing_antecedents_are_visible_and_do_not_resolve(reg, rival):
    result = solve(f"{rival} {RATIO} They have 120 in total.", reg)
    assert not result.store.by_kind(GroupTotal)
    assert any(o.source == "total-participants" and o.outcome == "declined"
               for o in result.log.journal.observations)


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("suffix", ["resource-count", "count-total", "elided-count"])
def test_generated_joint_counts_require_their_antecedent(project, suffix, seed):
    rule = "arithmetic/joint-holder-" + suffix
    generated = generate_candidate(project, rule_id=rule, seed=seed, generation_mode="strict")
    assert generated.context_before and generated.clean_reading and not generated.deficiencies
    assert generated.target_status == "matched"
    reading = solve(generated.to_json()["text"], project.registry)
    total, = reading.store.by_kind(GroupTotal)
    assert len(total.members) == 2 and total.measure and total.provenance.source == rule
    if suffix == "elided-count":
        ratio, = reading.store.by_kind(AllocationRatio)
        assert ratio.holding and ratio.resource == total.measure
        assert total.identifies_pair(ratio.first, ratio.second)
        for part in (ratio.numerator, ratio.denominator):
            share = Fraction(total.value) * Fraction(part) / Fraction(ratio.numerator + ratio.denominator)
            assert share.denominator == 1 and share > 0
    else:
        shares = reading.store.by_kind(Quantity)
        assert len(shares) == 2 and sum(q.value for q in shares) == total.value
    options = dict(rule_id=rule, seed=seed, sentence=generated.sentence)
    assert retest_candidate(project, **options, context_before=generated.context_before).target_status == "matched"
    assert retest_candidate(project, **options).target_status == "absent"


def test_replay_rejects_an_impossible_whole_item_ratio(project):
    options = dict(rule_id="arithmetic/joint-holder-elided-count", seed=161220290,
                   sentence="They have 40 in total.")
    for parts, status in (("1:17", "absent"), ("1:3", "matched")):
        context = (f"Dena and John have clamps in the ratio {parts}.",)
        assert retest_candidate(project, **options, context_before=context).target_status == status


@pytest.mark.parametrize("total", ["They have 120 coins in total.", "They have 120 in total."])
def test_possessive_ratio_binds_the_owners_as_antecedents(reg, total):
    text = f"The ratio of Paige's coins to Quinn's coins is 2:3. {total} {WITHDRAWAL} {REMAINDER}"
    s = solve(text, reg)
    assert s.value == 36
    joint(s, 120, ("paige", "quinn"), "coin")
    targets, = [o.target for o in s.premises[1].units[0].obligations() if o.need == "refers"]
    assert [u.surface for u in targets] == ["Paige", "Quinn"]


def test_sum_of_ages_requires_two_feasible_ages_in_generation(project):
    rule = "arithmetic/group-total-sum-of-age"
    for seed in SEEDS:
        generated = generate_candidate(project, rule_id=rule, seed=seed, generation_mode="strict")
        assert generated.clean_reading and generated.target_status == "matched"
        result = solve(generated.to_json()["text"], project.registry)
        total, = result.store.by_kind(GroupTotal)
        ages = [q.value for q in result.store.by_kind(Quantity)]
        assert len(ages) == 2 and sum(ages) == total.value
        assert all(age.is_integer() and age > 0 for age in ages)
    context = ("Mary is 16 years younger than Eron.",)
    for amount, status in ((14, "absent"), (36, "matched")):
        pinned = retest_candidate(project, rule_id=rule, seed=43, context_before=context,
                                  sentence=f"The sum of ages is {amount}.")
        assert pinned.target_status == status


@pytest.mark.parametrize("phrase", ["They has", "They having", "Dena and Fia has", "Dena and Fia having"])
@pytest.mark.parametrize("marker", ["in total", "altogether", "in all"])
def test_trailing_marker_cannot_rescue_invalid_group_agreement(reg, phrase, marker):
    result = solve(f"{COMPARISON} {phrase} 12 books {marker}. {ASK}", reg)
    assert not result.answer.committed and not result.store.by_kind(GroupTotal)
    assert not result.store.by_kind(Quantity)


@pytest.mark.parametrize("premise", [
    "Dena and Fia have 12 books in total.",
    f"{COMPARISON} They have 12 books in total.",
])
@pytest.mark.parametrize("marker", ["in total", "together"])
def test_joint_recall_survives_without_a_split(reg, premise, marker):
    result = solve(f"{premise} How many books do Dena and Fia have {marker}?", reg)
    assert result.value == 12
    joint(result, 12, ("dena", "fia"), "book")
    individual = solve(f"{premise} {ASK}", reg)
    if premise.startswith(COMPARISON):
        assert individual.value == 8
    else:
        assert not individual.answer.committed


def test_named_list_recall_discharges_only_the_matched_roster(reg):
    premise = "Dena, Fia and Mira have a total of 12 books."
    result = solve(f"{premise} How many books do Fia, Mira and Dena have in total?", reg)
    assert result.value == 12 and not result.deficiencies()
    wrong = solve(f"{premise} How many books do Fia, Leo and Dena have in total?", reg)
    assert not wrong.answer.committed


@pytest.mark.parametrize("ask", ["ask/how-many-combined-named", "ask/how-many-combined-named-list"])
@pytest.mark.parametrize("seed", SEEDS)
def test_generated_joint_questions_have_an_agreeing_subject(project, ask, seed):
    candidate = generate_ask_scenario(project, ask_id=ask, seed=seed)
    result = solve(candidate.question, project.registry)
    assert candidate.target_ask == ask and not result.deficiencies()
    assert not result.answer.committed
    verb, = [u for u in result.question.units if u.sense() == "verb"]
    assert project.registry.unit_in_category(verb, "coordinated_possession_state")
