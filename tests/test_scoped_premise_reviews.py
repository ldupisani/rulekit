"""Synthetic checks for the boundaries between scoped reading and sampling."""
import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_candidate
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


@pytest.fixture(scope="module")
def reg(project):
    return project.registry


@pytest.mark.parametrize("period, days, possible", [
    ("week", 7, True), ("week", 8, False), ("month", 31, True),
    ("month", 32, False), ("year", 366, True), ("year", 367, False),
])
def test_reporting_budget_is_an_upper_bound(reg, period, days, possible):
    text = (f"Nora can inspect 1 part per minute. This {period}, Nora continued working "
            f"on a batch she started last {period}. Nora inspected for {days} days this {period}. "
            f"In all, Nora had inspected 600000 parts by the end of this {period}. "
            f"How many parts had Nora inspected at the beginning of this {period}?")
    assert solve(text, reg).value == (600000 - days * 1440 if possible else None)
    if days == 32:
        assert not solve(text.replace("32 days this month.", "16 days. Nora inspected for 16 days."), reg).answer.committed


@pytest.mark.parametrize("hours, expected", [(2, 24), (8, 96), (9, None), (13, None)])
def test_shared_schedule_budget(reg, hours, expected):
    text = (f"Nora practices the piano for {hours} hours a day and the guitar for twice as long. "
            "How many hours does Nora practice in 4 days?")
    assert solve(text, reg).value == expected


@pytest.mark.parametrize("extent, expected", [("more", 7.5), ("longer", 7.5), ("older", None), ("richer", None)])
def test_duration_comparative(reg, extent, expected):
    text = ("Nora earns $48 a day and works for 6 hours. "
            f"She earns an extra $12 a day and works 2 hours {extent} for the bonus. "
            "How much does Nora earn per hour with the bonus?")
    assert solve(text, reg).value == expected


@pytest.mark.parametrize("change, factor, expected", [
    ("increased", "2 times", 400), ("increased", "once", None),
    ("increased", "1 times", None), ("lost", "2 times", None),
])
def test_valuation_direction(reg, change, factor, expected):
    text = (f"Nora's box weighs 100 pounds. It {change} its weight to {factor} its starting weight. "
            "She is able to sell the box for $4 per pound. How much more is it worth?")
    assert solve(text, reg).value == expected


@pytest.mark.parametrize("group, direction, expected", [
    ("the other", "more", 180), ("the remaining", "more", 180),
    ("other", "more", None), ("some other", "more", None), ("the other", "older", None),
])
def test_price_offset_requires_an_exhaustive_complement(reg, group, direction, expected):
    text = ("Selene took 8 pills a day for 5 days. Of these 8 pills, 3 pills cost $2 each, "
            f"and {group} pills each cost $4 {direction}. How much did Selene spend in total on the pills?")
    assert solve(text, reg).value == expected


def evidence(reg, rule, text):
    return [fact for fact in solve(text, reg).facts()
            if fact.provenance.source == f"arithmetic/{rule}"]


@pytest.mark.parametrize("recipient, payment, unit", [
    ("the clerk", "£2", "pound sterling"), ("the cashier", "12 cents", "cent"),
])
def test_recipient_is_not_a_currency_modifier(reg, recipient, payment, unit):
    fact, = evidence(reg, "group-cash-tender", f"They gave {recipient} {payment}.")
    assert fact.entity == recipient.split()[-1]
    assert fact.measure == unit


@pytest.mark.parametrize("rule, sentence, good, bad", [
    ("calendar-group-daily-quantity", "On the weekend, traffic drops to 8 taxis per {}.", "day", "semester"),
    ("calendar-group-daily-quantity", "On the {}, traffic drops to 8 taxis per day.", "weekend", "evening"),
    ("installment-payment-policy-with",
     "The shop accepts payment in installments of £15 per {} with a one fifth initial payment.", "month", "months"),
    ("discovered-object-resource-assessment",
     "The worker discovered the heater in the studio and thought {} just required some fuel to work well again.",
     "it", "its"),
    ("retained-and-shared-remainder",
     "The worker kept 8 coins and shared {} coins evenly among 2 parents.", "the remaining", "remaining"),
    ("three-per-member-daily-rates",
     "Each student sold 6 coins daily, each member {} 3 buttons daily and each worker cleaned 4 erasers daily.",
     "discarded", "put"),
    ("resumed-account-work-deictic", "The worker {} working on the record yesterday.", "resumed", "resumes"),
    ("unavailable-capacity-groups-counted",
     "Because of both {}, 3 buildings are closed for booking.", "rain and wind", "rain"),
    ("carrier-scheduled-event-rate", "The bicycle {} 4 trips per day.", "makes", "make"),
    ("dispatch-material-context",
     "The worker needs to place {} on the envelope she is about to send.", "a stamp", "stamp"),
    ("relative-additive-rate-premium",
     "{}, which is paid at your hourly wage plus one half of your hourly wage.",
     "The worker is eligible for overtime", "Overtime"),
    ("named-joint-plan-context",
     "Aven and Eron made {} to go on a trip at the start of the year.", "a plan", "plan"),
    ("seller-periodic-complimentary-item",
     "The worker had a store and every second buyer {} a free coupon.", "received", "bought"),
    ("named-excess-payment-rate",
     "The worker gets {} of 15 dollars for each hour of overtime.", "a bonus", "bonus"),
    ("explicit-proportion-adoption-population", "Aven used {} for everyone.", "this same ratio", "same ratios"),
    ("fixed-work-duration-with-named-supplement",
     "The worker earned $50 for 8 hours of work per day, and received {} of $15 for every hour of overtime.",
     "a tip", "tip"),
    ("counted-group-stay", "4 groups shared {} for 2 days.", "a cabin", "cabin"),
    ("uniform-section-duration", "Each chapter in {} lasts 10 minutes.", "the recording", "recording"),
    ("appositive-stock-processing-context",
     "The worker, {}, is shelving the books from a box.", "a librarian", "librarian"),
    ("owned-provision-responsibility",
     "It was Eron's turn to provide a meal for the team after the trip and they decided to bring {}.",
     "an apple", "apple"),
    ("location-contains-population", "{} contains 7 workers.", "The camp", "Camp"),
    ("ordered-batch-accomplished-share",
     "Of the first 6 plates Nora managed to {} half of them.", "break", "broke"),
    ("container-content-scale-after-return",
     "When Nora comes back, she {} the amount of water in the tank.", "halves", "halve"),
    ("container-content-scale-after-return",
     "When Nora comes back, they {} the amount of water in the tank.", "halve", "halves"),
    ("container-content-scale-after-return",
     "When Nora comes back, {} halves the amount of water in the tank.", "she", "it"),
    ("population-output-demand",
     "The team has 2 members and each of them {} the 8-kilogram box of clay.", "wants", "want"),
    ("unavailable-capacity-groups-counted",
     "Because of both rain and wind, 2 buildings {} closed for booking.", "are", "is"),
    ("contextual-activity-rate",
     "The worker inspects 3 books per {} at the main job.", "hour", "hours"),
    ("holder-prefix-combined-0-bare",
     "There are 4 bags and each of the first {} bags had 2 coins.", "4", "5"),
    ("holder-prefix-combined-0-bare",
     "There are 4 bags and each of the first 2 bags {} 2 coins.", "had", "owned"),
    ("periodic-resource-indexed-transfer-purpose",
     "During the first month, Nora received 7 coins but Nora gave {} of them "
     "to her friend so she could buy the book.", "7", "8"),
    ("explicit-equal-bill-division", "They split {} equally.", "the check", "check"),
    ("explicit-equal-bill-division", "They share {} equally.", "the bill", "bill"),
    ("device-process-interruption",
     "A router {} paused the transfer for 3 seconds.", "reboot", "wind"),
    ("unattributed-fractional-content-loss",
     "Half the water in {} spilled.", "the jug", "jug"),
    ("explicit-result-content-spill",
     "The gardener drops the jug, spilling half the water in {}.", "it", "its"),
    ("measured-component-comparison-2-multiplier",
     "Mira needs 20 grams of flour, 10 grams of butter and {} as many grams of sugar as grams of flour.",
     "three times", "triple"),
])
def test_premise_boundary(reg, rule, sentence, good, bad):
    assert evidence(reg, rule, sentence.format(good))
    assert not evidence(reg, rule, sentence.format(bad))


@pytest.mark.parametrize("ratio, first, scoped, second, item", [
    ("thirty-six sixths times", "green", "next", "defective", "versions"),
    ("eleven fifths", "red", "remaining", "uncut", "plastic beads"),
])
def test_comparison_classes_do_not_absorb_sequence_or_remainder(reg, ratio, first, scoped, second, item):
    rule = "coordinated-stock-comparison-parallel"
    text = f"The seller has {ratio} as many {{}} {item} and thrice as many {second} {item}."
    assert len(evidence(reg, rule, text.format(first))) == 2
    assert not evidence(reg, rule, text.format(scoped))


def test_an_improper_fraction_is_still_a_valid_comparison(reg):
    text = ("Nora has 5 green books and 4 red books. "
            "Her friend Iris has eleven fifths times as many green books as Nora "
            "and twice the number of red books. How many books do they have together?")
    assert solve(text, reg).value == 28


def generate(project, rule, seed):
    candidate = generate_candidate(project, rule_id=f"arithmetic/{rule}", seed=seed, generation_mode="strict")
    assert candidate.target_status == "matched" and candidate.clean_reading
    assert not candidate.grammar_deficiencies
    return candidate.to_json()["text"]


@pytest.mark.parametrize("seed", range(4))
@pytest.mark.parametrize("rule, whole, part", [
    ("holder-prefix-combined-0-bare", "holder-population", "holder-share"),
    ("periodic-resource-indexed-transfer", "periodic-resource-gain", "periodic-resource-transfer"),
    ("periodic-resource-indexed-transfer-purpose", "periodic-resource-gain", "periodic-resource-transfer"),
])
def test_generated_subsets_have_a_local_population(project, reg, seed, rule, whole, part):
    text = generate(project, rule, seed)
    amounts = {fact.kind: fact.value for fact in evidence(reg, rule, text)}
    assert 0 < amounts[part] <= amounts[whole]


@pytest.mark.parametrize("seed", range(6))
def test_generated_intersection_is_feasible(project, reg, seed):
    rule = "classification-counts-with-shared-members"
    row, = evidence(reg, rule, generate(project, rule, seed))
    assert row.attribute != row.marker
    assert 0 <= row.content_count <= min(row.per_member, row.subtotal)
    assert row.per_member + row.subtotal - row.content_count <= row.value


@pytest.mark.parametrize("seed", range(4))
def test_generated_named_comparisons_supply_both_classes(project, reg, seed):
    text = generate(project, "associated-stock-comparison-named-or-implicit", seed)
    facts = solve(text, reg).facts()
    links = [f for f in facts if getattr(f, "kind", "") == "qualified-relative"]
    assert len(links) == 2
    for link in links:
        base, = [q for q in facts if getattr(q, "measure_qualifier", None) == link.attribute]
        assert base.entity == link.container and base.entity != link.entity
        assert base.measure.split("[")[0] == link.measure
        assert base.value * link.fraction == pytest.approx(round(base.value * link.fraction))


@pytest.mark.parametrize("form", ["counted", "attributive", "measured"])
@pytest.mark.parametrize("position", ["leading", "trailing"])
def test_generated_period_has_one_owner_and_a_bounded_duration(project, reg, form, position):
    rule = f"periodic-purpose-expense-{form}-period-{position}"
    text = generate(project, rule, 2)
    facts = evidence(reg, rule, text)
    period, = [f for f in facts if getattr(f, "kind", "") == "active-period"]
    assert period.measure == "month" and 1 < period.value < 12
    expense, = [f for f in facts if getattr(f, "kind", "") == "expense-active-period"]
    assert period.container == expense.container == "season"
    assert period.entity == expense.attribute


def test_bare_cause_does_not_absorb_an_unlicensed_device(reg):
    rule = "measured-process-interruption"
    assert evidence(reg, rule, "A failure paused the transfer for 4 minutes.")
    assert not evidence(reg, rule, "A router wind paused the transfer for 4 minutes.")


@pytest.mark.parametrize("noun, label", [("vases", "break"), ("books", "inspect")])
def test_accomplishment_requires_bare_infinitive(reg, noun, label):
    rule = "ordered-batch-accomplished-share"
    sentence = f"Of the first 8 {noun} Nora managed to {{}} half of them."
    assert evidence(reg, rule, sentence.format(label))
    assert not evidence(reg, rule, sentence.format(label + "s"))


@pytest.mark.parametrize("subject, action", [("she", "halves"), ("they", "halve")])
def test_return_preserves_the_actor_and_scaling_basis(reg, subject, action):
    text = f"When Nora comes back, {subject} {action} the amount of water in the tank."
    change, = evidence(reg, "container-content-scale-after-return", text)
    assert change.value == 0.5 and change.container == "tank" and change.content == "water"


@pytest.mark.parametrize("place", ["camp", "school"])
def test_bare_site_cannot_fall_back_to_an_unqualified_count(reg, place):
    question = f" contains 7 workers. How many workers are in the {place}?"
    assert solve("The " + place + question, reg).value == 7
    assert not solve(place.capitalize() + question, reg).answer.committed


@pytest.mark.parametrize("place", ["Each camp", "Camp A", "The camp", "The camps"])
def test_counted_population_keeps_a_licensed_reference(reg, place):
    verb = "contain" if place == "The camps" else "contains"
    rows = solve(f"{place} {verb} 7 workers.", reg).facts()
    assert any(getattr(row, "measure", None) == "worker" and row.value == 7 for row in rows)


@pytest.mark.parametrize("complement", [
    "in a box", "on the table", "into the jar", "there", "daily", "yesterday", "in a month", "",
])
def test_placement_cannot_borrow_a_destination_from_time(reg, complement):
    text = f"Nora put 3 buttons {complement}".rstrip() + "."
    rows = solve(text, reg).facts()
    amounts = [row.value for row in rows if getattr(row, "measure", None) == "button"]
    assert amounts == ([3] if complement in {"in a box", "on the table", "into the jar", "there"} else [])


def test_parallel_clauses_do_not_lend_each_other_a_destination(reg):
    text = "Each student sold 6 coins daily, each member put 3 buttons daily and each worker cleaned 4 erasers daily."
    rows = solve(text, reg).facts()
    assert {getattr(row, "measure", None) for row in rows} == {"coin", "eraser"}


def test_agreement_error_does_not_supply_a_schedule_via_a_fallback_rate(reg):
    text = ("The bus makes 5 journeys per day. The bus can carry 13 people per journey. "
            "How many people can the bus carry in 96 hours?")
    assert solve(text, reg).value == 260
    assert not solve(text.replace("makes", "make"), reg).answer.committed
