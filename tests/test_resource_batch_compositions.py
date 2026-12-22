"""Invented partitions, resource plans, opening stocks and finite daily accounts."""

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve, analyze
from rulekit.kernel.patterns import match_ask
from rulekit.generation.ask_generation import generate_ask_scenario
from rulekit.generation.sample import generate_candidate
from rulekit.kernel.affine_graph import AffineError
from rulekit.kernel.evaluate import ArithmeticLog
from rulekit.kernel.quantity_ratios import quantity_through_ratios


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/curated"))


@pytest.fixture(scope="module")
def reg(project):
    return project.registry


def number(reg, text, value):
    result = solve(text, reg)
    assert result.value == pytest.approx(value), result.answer
    assert not result.deficiencies()
    return result


def test_quantity_ratios_convert_units_only_within_the_same_resource(reg):
    links = [
        (("bottle", "paint"), ("box", "paint"), 2, 1),
        (("milliliter", "paint"), ("bottle", "paint"), 250, 1),
    ]
    assert (
        quantity_through_ratios(
            4,
            ("box", "paint"),
            ("liter", "paint"),
            links,
            reg,
            ArithmeticLog(),
        )
        == 2
    )
    assert (
        quantity_through_ratios(
            2,
            ("liter", "paint"),
            ("box", "paint"),
            links,
            reg,
            ArithmeticLog(),
        )
        == 4
    )
    for target in (("liter", "glue"), ("meter", "paint")):
        with pytest.raises(AffineError):
            quantity_through_ratios(
                4, ("box", "paint"), target, links, reg, ArithmeticLog()
            )
    with pytest.raises(AffineError):
        quantity_through_ratios(
            4,
            ("box", "paint"),
            ("liter", "paint"),
            [*links, (("gram", "glue"), ("jar", "glue"), 50, 1)],
            reg,
            ArithmeticLog(),
        )


@pytest.mark.parametrize(
    "text,head,sense",
    [
        ("Leto continued writing a book.", "write", "verb"),
        ("Leto continued painting a wall.", "paint", "verb"),
        ("Leto continued the painting.", "painting", "noun"),
        ("Leto studies writing.", "writing", "noun"),
        ("The boat can transport in three days.", "transport", "verb"),
        ("The transport costs $5.", "transport", "noun"),
    ],
)
def test_governed_predicates_and_nominal_compounds_stay_distinct(
    reg, text, head, sense
):
    reading = analyze(text, reg)
    assert any(
        u.features.get("lemma") == head and u.sense() == sense for u in reading.units
    )


def scoped_sales():
    return (
        "A store makes a fifth of its sales in the book section, a quarter of its sales "
        "in the toy section, and the rest in the garden section. They made 40 sales today. "
        "How many sales were in the garden section?"
    )


def test_fractional_output_sections_and_original_basis(reg):
    number(reg, scoped_sales(), 22)
    number(reg, scoped_sales().replace(" today.", "."), 22)
    number(reg, scoped_sales().replace("garden section?", "book section?"), 8)
    number(reg, scoped_sales().replace("garden section?", "toy section?"), 10)
    number(
        reg,
        scoped_sales().replace(
            "quarter of its sales", "quarter of its remaining sales"
        ),
        24,
    )


def test_physical_stock_uses_the_same_scoped_partition(reg):
    text = (
        "Selene has a quarter of her toys in the first section, a fifth of her toys "
        "in the second section, and the rest in the third section. Selene made 80 toys. "
        "How many toys were in the third section?"
    )
    number(reg, text, 44)
    number(reg, text.replace("made 80 toys", "has 80 toys"), 44)
    for event in ("lost", "sold", "wants"):
        assert not solve(
            text.replace("made 80 toys", f"{event} 80 toys"), reg
        ).answer.committed


@pytest.mark.parametrize(
    "before,after",
    [
        ("a fifth", "four fifths"),
        ("40 sales", "41 sales"),
        ("toy section", "book section"),
        ("its sales", "its red sales"),
        ("garden section?", "fabric section?"),
        ("They made", "He made"),
    ],
)
def test_scoped_partition_does_not_erase_restrictions_or_overlap(reg, before, after):
    assert not solve(scoped_sales().replace(before, after), reg).answer.committed


def classified():
    return (
        "Selene buys 4 boxes of magic cards. Each box has 12 cards and one third of those "
        "cards are uncommon. How many uncommon cards did Selene get?"
    )


@pytest.mark.parametrize(
    "question,expected",
    [
        ("How many uncommon cards did Selene get?", 16),
        ("How many cards did Selene get?", 48),
        ("How many uncommon magic cards did Selene get?", 16),
        ("How many magic cards did Selene get?", 48),
    ],
)
def test_classification_preserves_package_basis_and_whole_queries(
    reg, question, expected
):
    number(reg, classified().rsplit("How many", 1)[0] + question, expected)


def test_package_classification_also_counts_defective_supplies(reg):
    text = classified().replace("magic cards", "stickers").replace("cards", "stickers")
    number(reg, text.replace("uncommon", "defective"), 16)


@pytest.mark.parametrize(
    "before,after",
    [
        ("12 cards", "5 cards"),
        ("uncommon cards did", "uncommon red cards did"),
        ("uncommon cards did", "Selene's uncommon cards did"),
        ("Selene get?", "Daro get?"),
        ("one third", "four thirds"),
        ("those cards", "those marbles"),
        ("magic cards.", "magic cards and 2 boxes of marbles."),
    ],
)
def test_classification_requires_integral_and_identified_item_shares(
    reg, before, after
):
    assert not solve(classified().replace(before, after), reg).answer.committed


def repeated_prices():
    return (
        "Selene took 8 pills a day for 5 days. Of these 8 pills, 3 pills cost $2 each, "
        "and the other pills each cost $4 more. "
        "How much did Selene spend in total on the pills?"
    )


def test_repeated_exhaustive_partition_prices(reg):
    r = number(reg, repeated_prices(), 180)
    assert "repeated-partition-composition" in {a.id for a in r.answer.assumptions}
    number(reg, repeated_prices().replace("8 pills", "7 pills"), 150)
    number(reg, repeated_prices().replace("a day", "per day"), 180)


def test_repeated_supply_prices_apply_across_complete_calendar_periods(reg):
    text = repeated_prices().replace("took", "used").replace("pills", "stickers")
    text = text.replace("a day for 5 days", "per month for one year")
    number(reg, text, 432)
    number(reg, text.replace("one year", "0.5 years"), 216)
    assert not solve(text.replace("used", "took"), reg).answer.committed
    assert not solve(text.replace("one year", "60 days"), reg).answer.committed


@pytest.mark.parametrize(
    "before,after",
    [
        ("Of these 8", "Of these 9"),
        ("on the pills?", "on the red pills?"),
        ("on the pills?", "on the cards?"),
        ("3 pills cost", "9 pills cost"),
        ("Selene spend", "Daro spend"),
        ("$4 more", "$4 less"),
    ],
)
def test_partition_prices_need_a_complete_matching_population(reg, before, after):
    assert not solve(repeated_prices().replace(before, after), reg).answer.committed


def spending_question(scope):
    return repeated_prices().replace("in total on the pills", scope)


@pytest.mark.parametrize("scope,expected", [
    ("on the pills", 180),
    ("on the pills in total", 180),
    ("over the five days", 180),
    ("in total over the 5 days", 180),
    ("per day", 36),
    ("a day on the pills", 36),
    ("on the pills each day", 36),
    ("in total on the pills per day", 36),
    ("on the 3 pills", 30),
    ("on these 3 pills each day", 6),
    ("on the 3 pills over the 5 days", 30),
    ("on the specified pills per day", 6),
    ("on the other pills in total", 150),
    ("in total on the other pills", 150),
    ("on the remaining pills", 150),
    ("per day on the other 5 pills", 30),
    ("during the 5 days on the remaining pills", 150),
    ("on the remaining 5 pills over the 5 days", 150),
    ("on the remaining pills over 120 hours", 150),
])
def test_price_scope_preserves_partition_and_period(reg, scope, expected):
    r = number(reg, spending_question(scope), expected)
    assert match_ask(r.question, reg, store=r.store)[0].id == "ask/partitioned-item-expenditure"
    assert [a.id for a in r.answer.assumptions] == ["repeated-partition-composition"]
    assert not r.deficiencies()


@pytest.mark.parametrize("wording,basis,target,subtotal,selected", [
    ("on the stickers", "activity-total", "whole", 36, 5),
    ("on the other stickers each day", "per-period", "remaining", 30, 1),
    ("on the specified stickers over 120 hours", "explicit-span", "specified", 6, 5),
])
def test_recurring_expenditure_proof_and_time_field(project, wording, basis, target, subtotal, selected):
    from rulekit.server.api import TraceBody, trace_project

    text = spending_question(wording).replace("took", "used").replace("pills", "stickers")
    trace = trace_project(project, TraceBody(text=text))
    answer = trace["answer"]
    assert answer["value"] == subtotal * selected
    assumption, = answer["assumptions"]
    assert assumption["sentences"] == [0, 1]
    time = trace["deixis"]["field"]["time"]
    rate, span = time["periods"]
    assert (rate["role"], rate["value"], rate["period"]) == ("recurrence", 8, "day")
    assert (span["role"], span["duration"], span["unit"]) == ("activity-duration", 5, "day")
    assert (rate["surface"], span["surface"]) == ("stickers", "days")
    assert rate["sentence"] == span["sentence"] == 0
    assert not time["ordered"] and not time["events"]
    assert time["selections"] == [{**assumption, "sentence": 2}]
    assert assumption["scope"] == dict(
        actor="selene", activity="used", item="sticker", items_per_period=8, period="day",
        duration=5, duration_unit="day", activity_periods=5, selected_periods=selected,
        basis=basis, target=target, unit="dollar",
    )
    proof = trace["semantic"]["proof"]
    assert proof["query"]["fields"]["basis"] == basis
    if basis == "explicit-span":
        assert proof["query"]["fields"]["requested_unit"] == "hour"
        assert proof["query"]["fields"]["requested_duration"] == 120
    cost, repetitions, total = proof["steps"]
    assert [step["conclusion"]["kind"] for step in proof["steps"]] == [
        "PeriodSubtotal", "RepetitionCount", "Expenditure",
    ]
    assert cost["conclusion"]["fields"]["subtotal"] == subtotal
    if target == "whole":
        assert "3 × 2" in cost["detail"] and "5 × 6" in cost["detail"]
    assert repetitions["conclusion"]["fields"]["selected_periods"] == selected
    assert total["conclusion"]["fields"] == dict(
        subtotal=subtotal, periods=selected, unit="dollar", value=answer["value"],
    )
    facts = {f["id"]: f for f in trace["semantic"]["facts"]}
    assert {f["id"] for f in cost["evidence"]} == set(facts)
    pool, = repetitions["evidence"]
    assert facts[pool["id"]]["fields"]["kind"] == "partition-pool"
    assert all(f["id"] in facts for step in proof["steps"] for f in step["evidence"])
    assert all(f["type"] == "BatchEvidence" for f in facts.values())
    assert [n["id"] for n in trace["provenance_dag"]["nodes"] if n["kind"] == "proof"] == [
        step["id"] for step in proof["steps"]
    ]


def test_recurrence_preserves_original_duration_and_converted_periods(reg):
    text = repeated_prices().replace("took", "used").replace("pills", "stickers")
    text = text.replace("a day for 5 days", "per month for one year")
    answer = solve(text, reg).answer
    scope = answer.assumptions[0].scope
    assert (scope.duration, scope.duration_unit, scope.period) == (1, "year", "month")
    assert scope.activity_periods == scope.selected_periods == 12
    assert dict(answer.proof.steps[-1].conclusion.fields)["value"] == answer.value == 432


def test_declined_period_preserves_duration_without_a_selection(project):
    from rulekit.server.api import TraceBody, trace_project

    trace = trace_project(project, TraceBody(text=spending_question("on the pills over 4 days")))
    time = trace["deixis"]["field"]["time"]
    assert [row["role"] for row in time["periods"]] == ["recurrence", "activity-duration"]
    assert not time["selections"] and not trace["answer"]["assumptions"]
    assert trace["answer"]["value"] is None and trace["semantic"]["proof"] is None


@pytest.mark.parametrize("scope", [
    "per week", "during the 4 days", "over the 6 days", "over 0 days",
    "on the pills over the next 5 days", "on the pills last month",
    "on the pills per day over 5 days", "per day per week",
    "on a pill", "in total on the other pill", "on the first 3 pills",
    "on 3 pills", "on the 4 pills", "on the 5 pills", "on other pills",
    "on the remaining 3 pills", "on the specified 5 pills", "on the red other pills",
    "on the other cards", "on the other pills over 4 days",
])
def test_price_scope_never_substitutes_a_convenient_total(reg, scope):
    assert not solve(spending_question(scope), reg).answer.committed


def test_equal_partition_sizes_need_a_role(reg):
    def paired(scope):
        return spending_question(scope).replace("8 pills", "6 pills")

    assert not solve(paired("on the 3 pills per day"), reg).answer.committed
    number(reg, paired("on the specified 3 pills per day"), 6)
    number(reg, paired("on the other 3 pills per day"), 18)


def test_calendar_partition_and_pronoun_select_the_same_evidence(reg):
    def stickers(scope):
        return (spending_question(scope).replace("took", "used").replace("pills", "stickers")
                .replace("a day for 5 days", "per month for one year")
                .replace("did Selene", "did she"))

    number(reg, stickers("per month"), 36)
    number(reg, stickers("on the other stickers each month"), 30)
    number(reg, stickers("on the other stickers over 12 months"), 360)
    for scope in ("per year", "over 365 days", "over 11 months"):
        assert not solve(stickers(scope), reg).answer.committed


@pytest.mark.parametrize("before,after", [
    ("did Selene", "did Daro"), ("did Selene", "will Selene"),
    ("took", "takes"), ("took", "might take"), ("took", "will take"),
    ("$4 more", "$4 less"), ("Of these 8", "Of these 9"),
    ("$4 more.", "$4 more. Selene bought 2 books."),
    ("$4 more.", "$4 more. Selene took 6 pills a day for 5 days."),
])
def test_selecting_a_share_still_requires_one_complete_account(reg, before, after):
    text = spending_question("on the specified pills each day")
    assert not solve(text.replace(before, after), reg).answer.committed


def test_ordinary_budget_spending_keeps_its_own_reader(reg):
    text = ("Mira has a budget of $150. Mira spent $20 on a hat and $35 on a coat. "
            "Mira purchased shoes. Mira has $25 left from her budget. "
            "How much did Mira spend on the shoes?")
    result = number(reg, text, 70)
    assert match_ask(result.question, reg, store=result.store)[0].id == "ask/how-much-pay-for-item"


def test_new_lot_count_keeps_the_quantity_price_reader(reg):
    r = solve("How much did Selene spend on 3 stickers?", reg)
    assert match_ask(r.question, reg)[1]["consumer"] == "cost-of-quantity"


@pytest.mark.parametrize("form", [
    "default", "per-period", "full-span", "item-first", "counted-item-first", "partition-first",
])
def test_partitioned_expenditure_ask_generation(project, form):
    rule = "ask/partitioned-item-expenditure"
    for seed in range(5):
        candidate = generate_ask_scenario(project, ask_id=rule, ask_form=form, seed=seed)
        r = solve(candidate.question, project.registry)
        chosen = match_ask(r.question, project.registry)
        assert chosen and (chosen[0].id, chosen[0].question_form) == (rule, form)
        assert not r.deficiencies(), candidate.question
        assert " an day" not in candidate.question and " 0 " not in candidate.question


def test_generated_repetitions_have_positive_complete_periods(project):
    for seed in range(8):
        c = generate_candidate(project, rule_id="arithmetic/repeated-item-population",
                               seed=seed, generation_mode="strict")
        assert c.target_status == "matched" and c.clean_reading
        assert not c.grammar_deficiencies
        (fact,) = c.facts
        pool = fact["fields"]
        assert pool["marker"] == pool["attribute"]
        assert pool["value"] > 0 and pool["per_member"] > 0


def supply():
    return (
        "Selene decides to bring 3 boxes of juice. Each box holds 2 bottles of juice. "
        "Each bottle of juice serves 4 people. How many people can Selene serve?"
    )


def test_nested_supply_units_support_recipient_capacity(reg):
    r = number(reg, supply(), 24)
    assert "full-capacity-plan" in {a.id for a in r.answer.assumptions}
    number(reg, supply().replace("3 boxes", "5 boxes"), 40)


def exact_service_plan(package="bottle", packages="bottles", *, plan=None):
    capacity = f"Each {package} of juice will hold enough juice for 3 people's meal. "
    if plan is None:
        plan = (
            f"Selene decides to bring 3 boxes of juice, each of which holds 2 {packages} of juice, "
            "and this will be the exact amount she needs for everyone's meal. "
        )
    question = "How many people is Selene serving with the meal?"
    return capacity + plan + question


def test_exact_service_plan_can_supply_a_meal(reg):
    text = exact_service_plan()
    number(reg, text, 18)
    cosmetics = text.replace("juice", "lip gloss").replace("meal", "makeup")
    number(reg, cosmetics.replace("serving", "painting"), 18)
    assert not solve(text.replace("serving", "painting"), reg).answer.committed
    assert not solve(text.replace("the meal?", "makeup?"), reg).answer.committed
    assert not solve(
        exact_service_plan(plan=supply().split("Each bottle")[0]), reg
    ).answer.committed


def limited_stock_plan(package="pouch", packages="pouches"):
    return (
        f"The only meal Selene has limited stock of is juice so she counts how many {packages} she needs. "
        + exact_service_plan(package, packages)
    )


def test_counting_context_follows_the_package_in_the_supply_chain(reg):
    text = limited_stock_plan()
    number(reg, text, 18)
    number(reg, text.replace("many pouches", "many boxes"), 18)
    cosmetics = (
        limited_stock_plan("tube", "tubes")
        .replace("juice", "lip gloss").replace("meal", "makeup").replace("serving", "painting")
    )
    number(reg, cosmetics, 18)
    # The application is a valid material in its own right, but the tubes
    # here contain lip gloss. Finding both words in the plan is insufficient.
    mismatched = solve(cosmetics.replace("is lip gloss so", "is makeup so"), reg)
    assert not mismatched.answer.committed
    assert "counted package" in mismatched.answer.reason


@pytest.mark.parametrize("before,after", [
    ("many pouches", "many jars"),
    ("is juice so", "is water so"),
    ("only meal Selene", "only meal Nora"),
    ("only meal", "only makeup"),
    ("she counts", "he counts"),
    ("she counts", "she counted"),
])
def test_counting_context_cannot_reassign_participants_materials_or_package(reg, before, after):
    assert not solve(limited_stock_plan().replace(before, after), reg).answer.committed


@pytest.mark.parametrize(
    "before,after",
    [
        ("bottles of juice", "bottles of water"),
        ("2 bottles", "2 tubes"),
        ("Selene serve?", "Daro serve?"),
        ("can Selene serve?", "did Selene serve?"),
        ("3 boxes", "1.5 boxes"),
    ],
)
def test_supply_capacity_is_not_actual_usage_or_an_unconnected_unit_chain(
    reg, before, after
):
    assert not solve(supply().replace(before, after), reg).answer.committed


def repair(object="bicycle"):
    return (
        f"Selene is fixing a {object}. Selene needs 2 ml of oil to fix each wheel. "
        f"Selene needs 3 ml of oil to fix the rest of the {object}. "
        f"How much oil does Selene need in total to fix the {object}?"
    )


@pytest.mark.parametrize(
    "object,expected", [("bicycle", 7), ("tricycle", 9), ("car", 11), ("boat", 3)]
)
def test_shared_component_attributes_supply_requirement_populations(
    reg, object, expected
):
    r = number(reg, repair(object), expected)
    assert "ordinary-component-count" in {a.id for a in r.answer.assumptions}


def test_requirement_unit_question_converts_declared_aliases(reg):
    number(reg, repair().replace("How much oil", "How many milliliters of oil"), 7)


def test_component_work_reuses_counts_for_repairs_and_cleaning(reg):
    text = repair().replace("fixing", "repairing").replace("fix", "repair")
    text = text.replace("ml of oil", "meters of tape").replace(
        "How much oil", "How much tape"
    )
    number(reg, text, 7)

    text = repair("cow").replace("fixing", "cleaning").replace("fix", "clean")
    text = text.replace("wheel", "leg").replace("ml of oil", "liters of water")
    text = text.replace("How much oil", "How much water")
    number(reg, text, 11)

    for clause in (
        "is cleaning",
        "to clean each",
        "to clean the rest",
        "to clean the cow?",
    ):
        mixed = text.replace(clause, clause.replace("clean", "repair"))
        assert not solve(mixed, reg).answer.committed


@pytest.mark.parametrize(
    "before,after",
    [
        ("a bicycle", "a box"),
        ("fix the bicycle?", "fix the car?"),
        ("3 ml of oil", "3 ml of water"),
        ("each wheel", "each wing"),
    ],
)
def test_unknown_components_or_other_resources_are_not_assumed(reg, before, after):
    assert not solve(repair().replace(before, after), reg).answer.committed


def transport():
    return (
        "The boat makes 3 trips per day. The boat can carry 8 people per trip. "
        "How many people can the boat transport in 3 days?"
    )


def test_scheduled_operation_capacity_uses_complete_periods(reg):
    r = number(reg, transport(), 72)
    assert "full-capacity-plan" in {a.id for a in r.answer.assumptions}
    number(reg, transport().replace("transport", "carry"), 72)
    number(reg, transport().replace("3 days?", "72 hours?"), 72)
    number(
        reg,
        transport().replace("trips", "journeys").replace("per trip", "per journey"),
        72,
    )


def test_scheduled_capacity_can_cross_exact_duration_units(reg):
    text = transport().replace("boat", "train").replace("per day", "per month")
    number(reg, text.replace("3 days?", "one year?"), 288)
    number(reg, text.replace("3 days?", "0.5 years?"), 144)
    assert not solve(text.replace("3 days?", "60 days?"), reg).answer.committed
    text = transport().replace("per day", "per hour")
    number(reg, text.replace("3 days?", "7200 seconds?"), 48)
    assert not solve(text.replace("3 days?", "5400 seconds?"), reg).answer.committed


@pytest.mark.parametrize(
    "before,after",
    [
        ("can the boat transport", "did the boat transport"),
        ("3 days?", "1.5 days?"),
        ("3 days?", "3 meters?"),
        ("per trip", "per boat"),
    ],
)
def test_transport_capacity_does_not_claim_actual_passengers(reg, before, after):
    assert not solve(transport().replace(before, after), reg).answer.committed


def constrained(item="fish", loss=False):
    query = f"How many more {item} would Selene have in the first bucket than the second bucket"
    if loss:
        query += f" if one of the first bucket {item} destroys another"
    return (
        f"Selene has two buckets. The first bucket is twice the size of the second bucket. "
        f"There are 36 liters of water in the first bucket. Selene follows the rule of "
        f"one liter of water per inch of {item}. If Selene keeps three-inch {item} "
        f"in the second bucket and four-inch {item} in the first bucket, " + query + "?"
    )


def test_resource_constrained_populations_keep_ordinal_scope_identity(reg):
    r = number(reg, constrained(), 3)
    assert "proportional-fully-stocked-containers" in {
        a.id for a in r.answer.assumptions
    }
    number(reg, constrained(loss=True), 2)
    number(reg, constrained("cars"), 3)
    number(reg, constrained("cars", True), 2)
    text = constrained("cars").replace("water", "sand")
    number(reg, text.replace("liters", "kilograms").replace("liter", "kilogram"), 3)


@pytest.mark.parametrize(
    "before,after",
    [
        ("twice the size", "twice the length"),
        ("two buckets", "three buckets"),
        ("in the second bucket and", "in the first bucket and"),
        ("There are 36 liters", "There are 0 liters"),
        ("rule of one liter", "rule of zero liters"),
    ],
)
def test_container_comparisons_do_not_merge_scopes_or_invent_geometry(
    reg, before, after
):
    assert not solve(
        constrained(loss=True).replace(before, after), reg
    ).answer.committed


def opening():
    return (
        "Leto can write 4 pages per minute. Leto continued writing a book today. "
        "Leto wrote for 10 minutes. Leto removed 6 pages. "
        "In all, the book had 70 pages by the end of today. "
        "How many pages did Leto start with today?"
    )


def test_opening_content_is_closing_less_output_plus_corrections(reg):
    r = number(reg, opening(), 36)
    assert "constant-stated-output-rate" in {a.id for a in r.answer.assumptions}
    number(reg, opening().replace("10 minutes", "0.25 hours"), 16)
    number(reg, opening().replace("10 minutes", "600 seconds"), 36)


def test_manufacturing_project_reuses_the_content_balance(reg):
    text = (
        "Leto can produce 3 toys per minute. Today at work, Leto continued working on a project "
        "he started producing yesterday. Leto produced for 8 minutes. Leto removed 4 toys. "
        "In all, the project had 41 toys by the end of today. "
        "How many toys did Leto start with today?"
    )
    number(reg, text, 21)


def test_future_output_cannot_fund_an_earlier_removal(reg):
    text = opening().replace("removed 6 pages", "removed 100 pages")
    text = text.replace("In all,", "Leto wrote for 25 minutes. In all,")
    assert not solve(text, reg).answer.committed


@pytest.mark.parametrize(
    "before,after",
    [
        ("70 pages", "20 pages"),
        ("removed 6 pages", "removed 6 sentences"),
        ("the book had", "the paper had"),
        ("start with today?", "start with yesterday?"),
        ("Leto start", "Selene start"),
        ("can write", "cannot write"),
        ("the end of", "the beginning of"),
    ],
)
def test_opening_balance_requires_same_actor_resource_product_and_period(
    reg, before, after
):
    assert not solve(opening().replace(before, after), reg).answer.committed


def daily():
    return (
        "There is very little car traffic on Birch Road. During the week, most cars pass it "
        "on Tuesday - 30. On Monday, 20% less than on Tuesday, and on Wednesday, 2 more cars "
        "than on Monday. On Thursday and Friday, it is about 8 cars each day. "
        "On the weekend, traffic drops to 4 cars per day. "
        "How many cars travel down Birch Road from Monday through Sunday?"
    )


def test_explicit_calendar_graph_reports_approximations(reg):
    r = number(reg, daily(), 104)
    assert "Approximate" in r.answer.reason
    assert "approximate-calendar-total" in {a.id for a in r.answer.assumptions}
    number(reg, daily().replace("During the week", "Over the week"), 104)


def test_exact_daily_counts_do_not_report_an_estimate(reg):
    r = number(reg, daily().replace("about 8", "8"), 104)
    assert not r.answer.assumptions


def test_direct_pedestrian_counts_use_the_same_finite_calendar(reg):
    text = (
        "On Monday, 5 people passed Birch Road. On Tuesday, 6 people passed Birch Road. "
        "How many people travel down Birch Road from Monday through Tuesday?"
    )
    r = number(reg, text, 11)
    assert not r.answer.assumptions


@pytest.mark.parametrize(
    "before,after",
    [
        ("Thursday and Friday", "Thursday and Thursday"),
        ("During the week", "During the month"),
        ("8 cars each day", "8 cars each hour"),
        ("2 more cars", "20 more cars"),
        ("Monday through Sunday", "Monday through Friday"),
        ("4 cars per day", "4 cars per hour"),
        ("on Monday.", "on Wednesday."),
    ],
)
def test_calendar_accounts_need_consistent_anchored_complete_days(reg, before, after):
    assert before in daily()
    assert not solve(daily().replace(before, after), reg).answer.committed


def test_existing_combined_comparison_keeps_grammar_coverage(reg):
    number(
        reg,
        "Selene has 18 more hamsters than Daro. Daro has 32 hamsters. "
        "How many hamsters do they have in total?",
        82,
    )


def test_container_holdings_keep_the_ordinary_quantity_contract(reg):
    from rulekit.kernel.model import Quantity, BatchEvidence

    result = number(
        reg,
        "Selene has 4 boxes. Daro has 7 boxes. How many boxes do they have in total?",
        11,
    )
    assert len(list(result.store.by_kind(Quantity))) == 2
    assert not list(result.store.by_kind(BatchEvidence))
