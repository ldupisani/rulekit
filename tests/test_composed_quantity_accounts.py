"""Invented compositions of comparisons, cash, measurements and counted units."""

from dataclasses import replace
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def reg():
    return load_project(Path("projects/curated")).registry


def number(reg, text, value, **kwargs):
    result = solve(text, reg, **kwargs)
    assert result.answer.committed, result.answer
    assert result.value == pytest.approx(value)
    assert not result.deficiencies()
    return result


@pytest.mark.parametrize("delta", ["fewer", "less"])
def test_coordinated_subject_comparison(reg, delta):
    text = (
        f"Nora has 12 {delta} pears than Iris, and Theo has half as many pears as Nora. "
        "If Iris has 54 pears, how many pears does Theo have?"
    )
    number(reg, text, 21)


@pytest.mark.parametrize(
    "suffix",
    [
        "Given that Iris has 54 pears, how many pears does Theo have?",
        "Given  that Iris has 54 pears, determine how many pears Theo has.",
        "If Iris has 54 pears, calculate how many pears Theo has.",
    ],
)
def test_nominal_count_fraction_and_question_frames(reg, suffix):
    premises = "Nora has 12 fewer pears than Iris, and Theo has half the number of pears as Nora. "
    number(reg, premises + suffix, 21)
    assert not solve(
        (premises + suffix).replace("54 pears", "54 oranges"), reg
    ).answer.committed


def cash():
    return (
        "At a market, Nora sells handmade books for 8 dollars per book. "
        "Today, Nora sells 5 books and is given an extra 6 dollars from an appreciative customer. "
        "Later on, Nora deposits 11 dollars from today's profits into her bank account. "
        "How many dollars is Nora left with after making the deposit?"
    )


@pytest.mark.parametrize(
    "old,new,value",
    [
        ("8 dollars", "8 dollars", 35),
        ("handmade books", "books", 35),
        ("extra 6", "additional 6", 35),
        ("Later on, ", "", 35),
        ("11 dollars", "46 dollars", 0),
    ],
)
def test_sale_cash_and_deposit(reg, old, new, value):
    number(reg, cash().replace(old, new), value)


@pytest.mark.parametrize(
    "old,new",
    [
        ("11 dollars", "47 dollars"),
        ("5 books", "5 apples"),
        ("per book", "per apple"),
        ("her bank account", "Iris's bank account"),
        ("8 dollars", "8 kilograms"),
    ],
)
def test_cash_account_boundaries(reg, old, new):
    assert not solve(cash().replace(old, new), reg).answer.committed


@pytest.mark.parametrize("source", ["from her daily profits", "of her profits", ""])
def test_cash_deposit_source_and_short_remainder_questions(reg, source):
    text = cash().replace("per book", "each")
    text = text.replace("from today's profits ", f"{source} " if source else "")
    for question in (
        "How many dollars does Nora have left?",
        "How many dollars is Nora left with?",
        "How many dollars does Nora have left with after making the deposit?",
    ):
        result = number(reg, text.rsplit("How many", 1)[0] + question, 35)
        assert [a.id for a in result.answer.assumptions] == (
            [] if source else ["deposit-from-stated-proceeds"]
        )
    wrong_source = text.replace("into her bank account", "into Iris's bank account")
    assert not solve(wrong_source, reg).answer.committed


def breakfast():
    return (
        "Nora and Iris had lunch at a cafe. "
        "A slice of bread costs £2, and eggs cost £4 each. "
        "Nora had 3 slices of bread and 1 egg. Iris had 2 slices of bread and 3 eggs. "
        "How much did their lunch cost?"
    )


@pytest.mark.parametrize(
    "old,new,value",
    [
        ("lunch", "lunch", 26),
        ("lunch", "meeting", 26),
        ("£", "$", 26),
        ("cafe", "restaurant", 26),
    ],
)
def test_named_activity_quotes(reg, old, new, value):
    number(reg, breakfast().replace(old, new), value)


@pytest.mark.parametrize(
    "old,new",
    [
        ("£4", "4 kilograms"),
        ("£4", "$4"),
        ("1 egg. Iris had", "1 egg. Theo had"),
        ("A slice of bread", "A cup of bread"),
    ],
)
def test_named_cost_scope_and_units(reg, old, new):
    assert not solve(breakfast().replace(old, new), reg).answer.committed


def outcomes():
    return (
        "Four people gained a total of 86 kilograms of weight. "
        "The first person gained 18 kilograms. "
        "The second person gained 6 kilograms less than the first person. "
        "The two remaining people gained the same amount. "
        "How many kilograms did each of the last two people gain?"
    )


@pytest.mark.parametrize(
    "old,new,value",
    [
        ("6 kilograms less", "6 kilograms less", 28),
        ("6 kilograms less", "6 kilograms more", 22),
        ("kilograms", "grams", 28),
        ("same amount", "equal amount", 28),
    ],
)
def test_relative_member_partition(reg, old, new, value):
    number(reg, outcomes().replace(old, new), value)


@pytest.mark.parametrize(
    "old,new",
    [
        ("Four people", "Five people"),
        ("second person", "fourth person"),
        ("first person.", "third person."),
        ("6 kilograms less", "26 kilograms less"),
        ("same amount", "amount"),
        ("last two people", "last three people"),
    ],
)
def test_partition_completeness(reg, old, new):
    assert not solve(outcomes().replace(old, new), reg).answer.committed


@pytest.mark.parametrize(
    "text,value",
    [
        (
            "A farm produced 40 carrots, 8 fewer potatoes and twice as many peppers as the potatoes. "
            "How many vegetables did the farm produce?",
            136,
        ),
        (
            "A garden produced 40 roses and 10 fewer tulips. How many flowers did the garden produce?",
            70,
        ),
        (
            "A garden produced 40 roses, 10 more tulips and twice as many pears as the tulips. "
            "How many flowers did the garden produce?",
            90,
        ),
    ],
)
def test_relative_item_category_accounts(reg, text, value):
    number(reg, text, value)


@pytest.mark.parametrize(
    "text,value",
    [
        ("A farm produced 23 carrots, 4 fewer potatoes and twice as many peppers than the potatoes. "
         "How many vegetables did the farm produce?", 80),
        ("A store sold 16 shirts, 3 more pants and three times as many coats than the shirts. "
         "How many clothes did the store sell?", 83),
    ],
)
def test_mixed_comparison_needs_a_named_local_standard(reg, text, value):
    mixed = number(reg, text, value)
    assert [(a.id, a.sentences) for a in mixed.answer.assumptions] == [
        ("local-multiplier-standard", (0,))
    ]
    canonical = number(reg, text.replace(" than ", " as "), value)
    assert not canonical.answer.assumptions


def test_mixed_comparison_cannot_borrow_a_standard_from_another_clause(reg):
    text = (
        "A farm produced 7 onions. A farm produced 23 carrots, 4 fewer potatoes "
        "and twice as many peppers than the onions. How many vegetables did the farm produce?"
    )
    assert not solve(text, reg).answer.committed
    number(reg, text.replace("than the onions", "as the onions"), 63)


@pytest.mark.parametrize(
    "before,after",
    [
        ("the potatoes", "the peppers"),
        ("the potatoes", "the onions"),
        ("the farm", "the garden"),
        ("twice", "once"),
        ("twice", "double"),
        ("4 fewer potatoes and ", ""),
        ("23 carrots,", "23 carrots. It produced"),
        ("4 fewer potatoes", "4 fewer potato"),
        ("4 fewer potatoes", "4 fewer carrots"),
    ],
)
def test_mixed_comparison_rejects_incomplete_or_inconsistent_lists(reg, before, after):
    text = (
        "A farm produced 23 carrots, 4 fewer potatoes and twice as many peppers than the potatoes. "
        "How many vegetables did the farm produce?"
    )
    assert not solve(text.replace(before, after), reg).answer.committed


@pytest.mark.parametrize(
    "text",
    [
        "A garden produced 5 apples and 8 fewer pears. How many flowers did the garden produce?",
        "A garden produced 5 apples and twice as many pears as the potatoes. How many flowers did the garden produce?",
        "A garden produced 5 apples and 2 fewer pears. It lost 1 apple. How many flowers did the garden produce?",
    ],
)
def test_relative_inventory_boundaries(reg, text):
    assert not solve(text, reg).answer.committed


def forecast():
    return (
        "A painter weighs 75 kg at 5 weeks from a race. "
        "He is on a plan that allows him to lose 2 kg per week until the day of the race. "
        "How much will he weigh on the day of the race?"
    )


@pytest.mark.parametrize(
    "old,new,value",
    [
        ("plan", "plan", 65),
        ("plan", "diet", 65),
        ("lose", "gain", 85),
        ("weeks from", "months from", None),
    ],
)
def test_measurement_projection(reg, old, new, value):
    text = forecast().replace(old, new)
    if value is None:
        assert not solve(text, reg).answer.committed
    else:
        number(reg, text, value)


def tank():
    return (
        "Nora is filling a tank. She fills it halfway. "
        "She spills half the water in the tank. "
        "Nora triples the amount of water in the tank. "
        "The tank is 2 feet long, 3 feet wide, and 4 feet high. "
        "How many cubic feet of water are in the tank?"
    )


def test_three_axis_container_interpretation_is_reported(reg):
    result = number(reg, tank(), 18)
    assert not result.answer.clarification
    assert "interpreting" in result.answer.reason
    assert "rectangular prism" in result.answer.reason
    assert [a.id for a in result.answer.assumptions] == ["rectangular-container"]
    number(reg, tank(), 18, interpretation="rectangular-container")


@pytest.mark.parametrize(
    "change,amount",
    [
        ("Nora doubled the amount of water in the tank.", 12),
        ("Nora quadrupled the amount of water in the tank.", 24),
        ("When Nora came back, she halved the amount of water in the tank.", 3),
        ("Nora multiplied the amount of water in the tank by 1.5.", 9),
        ("Nora scaled the amount of water in the tank by 3/4.", 4.5),
    ],
)
def test_container_scaling_uses_the_declared_or_stated_factor(reg, change, amount):
    text = tank().replace("Nora triples the amount of water in the tank.", change)
    number(reg, text, amount)


def test_container_scaling_uses_the_verb_lemma_and_requires_a_factor(reg):
    text = tank().replace("tank", "bucket").replace("water", "oil")
    attrs = dict(reg.attrs)
    attrs["triple"] = {**attrs["triple"], "scaling_factor": 1.5}
    number(replace(reg, attrs=attrs), text, 9)
    attrs.pop("triple")
    assert not solve(text, replace(reg, attrs=attrs)).answer.committed


@pytest.mark.parametrize(
    "change",
    [
        "Nora scaled the amount of water in the tank.",
        "Nora multiplied the amount of water in the tank by 2 liters.",
        "Nora tripled the amount of water in the tank by 2.",
        "Nora scaled the amount of water in the tank by -1.",
    ],
)
def test_container_scaling_does_not_infer_or_ignore_a_factor(reg, change):
    text = tank().replace("Nora triples the amount of water in the tank.", change)
    assert not solve(text, reg).answer.committed


def test_named_fill_separate_departure_and_referenced_spill(reg):
    text = (
        "Nora fills her tank halfway. She then goes to answer the phone. "
        "While she's gone, her dog spills half the water in it. "
        "When Nora comes back, she triples the amount of water in the tank. "
        "The tank is 2 feet long, 3 feet wide, and 4 feet high. "
        "How many cubic feet of water are in the tank?"
    )
    number(reg, text, 18)
    assert not solve(
        text.replace("water in it", "water in the bucket"), reg
    ).answer.committed


@pytest.mark.parametrize(
    "cause",
    ["knocked the tank over", "hit the tank", "dropped the tank"],
)
def test_container_disturbance_uses_the_explicit_spill_fraction(reg, cause):
    text = tank().replace(
        "She spills half the water in the tank.",
        f"While she's gone, her dog {cause} and spilled half the water in it.",
    )
    number(reg, text, 18)


def test_container_disturbance_requires_a_measured_loss_of_its_contents(reg):
    text = (
        "Nora fills her bucket halfway. "
        "While she's gone, her brother drops the bucket and spills a quarter of the oil in it. "
        "Nora doubles the amount of oil in the bucket. "
        "The bucket is 2 feet long, 3 feet wide, and 4 feet high. "
        "How many cubic feet of oil are in the bucket?"
    )
    number(reg, text, 18)
    for change in (
        text.replace("a quarter of the oil", "the oil"),
        text.replace(" and spills a quarter of the oil in it", ""),
        text.replace("drops the bucket", "drops the tank"),
        text.replace("in it.", "in the tank."),
    ):
        assert not solve(change, reg).answer.committed


@pytest.mark.parametrize("axis,volume", [("wide", 27), ("long", 18)])
def test_relative_container_axis_and_fractional_evaporation(reg, axis, volume):
    text = tank().replace(
        "She spills half the water in the tank.",
        "While she's gone, half the water in the tank evaporates.",
    )
    text = text.replace("feet", "metres").replace(
        "4 metres high", f"twice as high as it is {axis}"
    )
    number(reg, text.replace("cubic metres", "cubic meters"), volume)
    assert not solve(
        text.replace("3 metres wide", "3 kilograms wide"), reg
    ).answer.committed


@pytest.mark.parametrize(
    "dimensions,volume",
    [
        ("half as long as it is wide, 4 feet wide, and 3 feet high", 18),
        ("4 feet long, 50% as wide as it is long, and 3 feet high", 18),
        ("4 feet long, 3 feet wide, and 1/2 as tall as it is long", 18),
        ("three fourths as wide as it is high, twice as tall as it is long, and 2 feet long", 18),
        ("2 feet high, 18 inches wide, and 3/2 as long as it is wide", 5.0625),
        ("half as wide as it is long, 4 feet long, and 1.5 times as tall as it is wide", 18),
        ("4 feet long, half as wide as it is long, and 1.5 times as tall as it is wide", 18),
    ],
)
def test_any_container_axis_can_use_a_fraction_or_multiplier(reg, dimensions, volume):
    number(reg, tank().replace("2 feet long, 3 feet wide, and 4 feet high", dimensions), volume)


@pytest.mark.parametrize(
    "dimensions",
    [
        "4 feet long, half as wide as it is high, and twice as high as it is wide",
        # An independent height cannot anchor either a contradictory
        # cycle or two mutually consistent ratios with no stated scale.
        "six fourths as long as it is wide, 1 foot high, and eighty fifths as wide as it is long",
        "half as wide as it is long, 4 feet high, and twice as long as it is wide",
        "4 feet long, half as wide as it is wide, and 3 feet high",
        "4 feet long, 3 feet high, and half as tall as it is long",
        "4 feet long, half as wide as the bucket is long, and 3 feet high",
        "4 feet long, half as wide as it is long, and 3 kilograms high",
    ],
)
def test_relative_axes_require_distinct_compatible_dimensions_of_one_container(reg, dimensions):
    text = tank().replace("2 feet long, 3 feet wide, and 4 feet high", dimensions)
    assert not solve(text, reg).answer.committed


def pieces():
    return (
        "Nora had 4 cookie pies to share with her 15 classmates and her teacher, Ms. Iris. "
        "If each of the cookie pies were cut into 6 slices and Nora, her classmates, and Ms. Iris all had 1 piece, "
        "how many slices are left?"
    )


def test_counted_group_named_individual_and_owner(reg):
    number(reg, pieces(), 7)


def test_distribution_stock_shortfall_and_alias_boundaries(reg):
    assert not solve(
        pieces().replace("4 cookie pies", "2 cookie pies"), reg
    ).answer.committed
    assert not solve(
        pieces().replace("and Ms. Iris all", "and Ms. Theo all"), reg
    ).answer.committed


def test_partition_retains_the_whole_reference(reg):
    number(reg, pieces().replace("4 cookie pies", "4 birthday cookie pies"), 7)
    assert not solve(
        pieces().replace("4 cookie pies", "4 apple pies"), reg
    ).answer.committed
    assert not solve(
        pieces()
        .replace("4 cookie pies", "4 cookie pies A")
        .replace("each of the cookie pies", "each of the cookie pies B"),
        reg,
    ).answer.committed


def packages():
    return (
        "It is Ira's turn to provide a snack for the baseball team after the game and he has decided to bring rice. "
        "The rice comes in packs of 4 individual pouches. "
        "Ira has 9 members on his baseball team, plus 2 coaches and 1 helper. "
        "How many packs of rice does he need to buy?"
    )


def test_individual_unit_interpretation_and_whole_rounding(reg):
    result = number(reg, packages(), 3)
    assert not result.answer.clarification
    assert "complete roster" in result.answer.reason
    assert "one individual unit per recipient" in result.answer.reason
    number(reg, packages(), 3, interpretation="one-unit-each")
    number(
        reg,
        packages().replace("9 members", "10 members"),
        4,
    )


def test_unspecified_package_units_still_need_a_requirement(reg):
    text = packages().replace("individual pouches", "pouches")
    result = solve(text, reg)
    assert not result.answer.committed
    assert result.answer.clarification
    number(reg, text, 3, interpretation="one-unit-each")


@pytest.mark.parametrize(
    "provision",
    [
        "It is Ira's turn to provide lunch for the baseball team after the game and he has decided to bring rice.",
        "Ira is providing a snack for the baseball team after the game and he has decided to bring rice.",
        "Ira is providing rice for his baseball team.",
    ],
)
def test_provision_contexts_and_named_portions(reg, provision):
    text = provision + ".".join(packages().split(".")[1:])
    number(reg, text.replace("individual pouches", "portions"), 3)
    other_group = text.replace("on his baseball team", "on his softball team")
    assert not solve(other_group, reg).answer.committed


@pytest.mark.parametrize(
    "old,new",
    [
        ("4 feet high", "4 feet long"),
        ("3 feet wide, and 4 feet high", "3 feet wide"),
        ("The tank is", "The tank is a cylinder. The tank is"),
        ("The tank is", "The round tank is"),
    ],
)
def test_rectangular_interpretation_needs_complete_uncontradicted_dimensions(
    reg, old, new
):
    assert not solve(tank().replace(old, new), reg).answer.committed


@pytest.mark.parametrize("old", ["The tank is", "water in the tank."])
def test_unmodeled_container_descriptor_preserves_shape_clarification(reg, old):
    text = tank().replace(old, old.replace("tank", "round tank"))
    result = solve(text, reg)
    assert not result.answer.committed
    assert result.answer.clarification


def test_explicit_serving_requirement(reg):
    text = packages().replace(
        "How many packs", "Each person needs 2 pouches. How many packs"
    )
    number(reg, text, 6)
    assert not solve(text.replace("Each person", "Each coach"), reg).answer.committed


def test_currency_and_mass_remain_distinct(reg):
    result = solve("A box costs £3. How many grams does the box weigh?", reg)
    assert not result.answer.committed
    number(
        reg,
        breakfast()
        .replace("£", "£")
        .replace("£2", "2 pounds sterling")
        .replace("£4", "4 pounds sterling"),
        26,
    )


def test_relative_retail_inventory(reg):
    number(
        reg,
        "A store sold 24 shirts, 4 fewer pants and twice as many coats as the pants. "
        "How many clothes did the store sell?",
        84,
    )


def test_plain_production_remains_an_ordinary_quantity(reg):
    result = solve(
        "A garden produced 20 potatoes. How many potatoes did the garden produce?", reg
    )
    from rulekit.kernel.model import BatchEvidence

    assert not result.document.store.by_kind(BatchEvidence)


def test_container_overflow_and_competing_content(reg):
    assert not solve(
        tank().replace("half the water", "one-tenth of the water"),
        reg,
        interpretation="rectangular-container",
    ).answer.committed
    assert not solve(
        tank().replace("amount of water", "amount of oil"),
        reg,
        interpretation="rectangular-container",
    ).answer.committed


def test_explicit_rectangular_container(reg):
    result = number(reg, tank().replace("The tank is", "The rectangular tank is"), 18)
    assert "interpreting" not in result.answer.reason
    assert not result.answer.assumptions


@pytest.mark.parametrize("role", ["boxer", "collector"])
def test_measured_role_does_not_change_global_person_classification(reg, role):
    text = (
        f"A {role} weighs 80 kg at 3 weeks from a race. "
        "He is on a diet that allows him to lose 2 kg per week until the day of the race. "
        "How much will he weigh on the day of the race?"
    )
    assert not reg.word_in_category(role, "animate")
    assert not reg.category_terms_disjoint("flower", role)
    number(reg, text, 74)


def test_competing_measured_subjects_do_not_resolve_by_recency(reg):
    text = (
        "A boxer weighs 80 kg at 3 weeks from a race. "
        "A collector weighs 70 kg at 3 weeks from a race. "
        "He is on a diet that allows him to lose 2 kg per week until the day of the race. "
        "How much will he weigh on the day of the race?"
    )
    assert not solve(text, reg).answer.committed


@pytest.mark.parametrize("phrase", ["The slice of bread", "Slices of bread"])
def test_serving_quote_needs_a_generic_unit_or_explicit_distributor(reg, phrase):
    assert not solve(
        breakfast().replace("A slice of bread", phrase), reg
    ).answer.committed


def test_fill_object_refers_to_the_container(reg):
    from rulekit.kernel.reference_identity import reference_from_unit

    result = number(reg, tank(), 18, interpretation="rectangular-container")
    object_unit = next(u for u in result.premises[1].units if u.surface == "it")
    assert reference_from_unit(object_unit).head == "tank"


def test_unresolved_container_is_not_replaced_by_the_person(reg):
    text = tank().replace(
        "Nora is filling a tank.", "Nora is filling a tank. Nora is filling a bucket."
    )
    assert not solve(text, reg, interpretation="rectangular-container").answer.committed


def test_plural_role_does_not_imply_one_named_recipient(reg):
    assert not solve(
        pieces().replace("her teacher,", "her teachers,"), reg
    ).answer.committed


def test_comparison_questions_keep_their_existing_reference_contract(reg):
    number(
        reg,
        "The teacher has 12 cards and 4 fewer books. How many cards does the teacher have?",
        12,
    )
    assert not solve(
        "A garden produced 8 roses and 2 fewer tulips. "
        "How many flowers did the garden produce yesterday?",
        reg,
    ).answer.committed


def test_missing_participant_order_is_not_zero(reg):
    assert not solve(
        breakfast().replace("Iris had 2 slices of bread and 3 eggs. ", ""), reg
    ).answer.committed


def test_explicitly_different_container_label_is_preserved(reg):
    text = (
        tank()
        .replace("a tank.", "a tank A.")
        .replace("water in the tank.", "water in the tank B.", 1)
    )
    assert not solve(text, reg, interpretation="rectangular-container").answer.committed


def test_unknown_class_membership_cannot_be_excluded(reg):
    assert not solve(
        "A garden produced 20 roses and 5 fewer backpacks. "
        "How many flowers did the garden produce?",
        reg,
    ).answer.committed


@pytest.mark.parametrize(
    "old,new",
    [
        ("18 kilograms.", "18 kilograms of weight."),
        ("same amount.", "same amount of weight."),
        ("than the first person", "than the first"),
    ],
)
def test_measured_partition_property_and_ordinal_ellipsis(reg, old, new):
    number(reg, outcomes().replace(old, new), 28)


def test_measured_partition_cannot_attach_weight_to_a_nonmass_measure(reg):
    text = outcomes().replace("18 kilograms.", "18 liters of weight.")
    assert not solve(text, reg).answer.committed


@pytest.mark.parametrize(
    "old,new",
    [
        ("had lunch", "ate lunch"),
        ("had lunch", "shared lunch"),
        ("had lunch", "bought lunch"),
        ("eggs cost", "eggs are"),
        ("How much did", "What did"),
        ("A slice", "One slice"),
        ("lunch", "meeting"),
    ],
)
def test_named_activity_cost_wording(reg, old, new):
    number(reg, breakfast().replace(old, new), 26)


def test_a_multiunit_quote_is_not_a_single_unit_quote(reg):
    assert not solve(breakfast().replace("A slice of bread", "Two slices of bread"), reg).answer.committed


@pytest.mark.parametrize(
    "text,value",
    [
        ("A garden produced 30 roses. It produced 6 fewer tulips and twice as many lilies as tulips. "
         "How many flowers did the garden produce?", 102),
        ("A gardener grew 30 roses, 6 fewer tulips and twice as many lilies as tulips. "
         "How many flowers did the gardener grow?", 102),
        ("A factory produced 20 shirts and 4 fewer coats. It produced twice as many pants as coats. "
         "How many clothes did the factory produce?", 68),
    ],
)
def test_continued_relative_inventory(reg, text, value):
    number(reg, text, value)


@pytest.mark.parametrize(
    "opening",
    [
        "A factory produced 20 shirts and 16 coats.",
        "A factory produced 20 shirts. A workshop produced 16 coats.",
    ],
)
def test_continued_inventory_requires_a_unique_source_and_difference_standard(reg, opening):
    assert not solve(
        f"{opening} It produced 4 fewer pants. How many clothes did the factory produce?", reg
    ).answer.committed


@pytest.mark.parametrize(
    "old,new",
    [
        ("weighs 75 kg at", "weighs in at 75 kg,"),
        ("weeks from", "weeks before"),
        ("He is on a plan that allows him to lose", "He is on a plan and loses"),
        ("He is on a plan that allows him to lose", "He loses"),
        ("He is on a plan that allows him to lose", "If he loses"),
        ("He is on a plan that allows him to lose", "He is on a plan that makes him lose"),
        ("allows him to", "causes him to"),
        ("is on a plan that allows him to lose", "goes on a plan that results in him losing"),
        ("He is on a plan that allows him to lose", "Through exercise he loses"),
        ("He is on a plan that allows him to lose", "By restricting his diet he loses"),
        ("How much will he weigh", "What will his weight be"),
    ],
)
def test_measured_deadline_forecast_wording(reg, old, new):
    number(reg, forecast().replace(old, new), 65)


@pytest.mark.parametrize(
    "old,new",
    [
        ("weeks from", "weeks after"),
        ("until the day of the race", "until the day of the game"),
        ("allows him to lose", "makes him to lose"),
        ("on the day of the race?", "on the week of the race?"),
    ],
)
def test_measurement_deadline_and_causative_boundaries(reg, old, new):
    assert not solve(forecast().replace(old, new), reg).answer.committed


@pytest.mark.parametrize(
    "old,new",
    [
        ("her 15 classmates", "15 classmates"),
        ("her 15 classmates", "15 of her classmates"),
        ("were cut into", "were divided into"),
        ("were cut into", "were partitioned into"),
        ("all had 1 piece", "each had 1 slice"),
        ("are left?", "remain?"),
        ("had 4 cookie pies", "starts with 4 cookie pies"),
        ("had 4 cookie pies to share", "had 4 cookie pies. She shared them"),
    ],
)
def test_shared_stock_roster_partition_and_remainder_wording(reg, old, new):
    number(reg, pieces().replace(old, new), 7)


@pytest.mark.parametrize("predicate", ["take home", "keep", "retain"])
def test_owner_can_take_the_unallocated_units_with_stated_assumption(reg, predicate):
    text = pieces().replace("are left?", f"can Nora {predicate}?")
    result = number(reg, text, 7)
    assert [a.id for a in result.answer.assumptions] == ["stock-holder-keeps-unallocated-units"]
    assert not solve(text.replace("can Nora", "can Iris"), reg).answer.committed


def test_split_roster_requires_one_compatible_opening_stock(reg):
    text = pieces().replace(
        "had 4 cookie pies to share", "had 4 cookie pies and 4 cakes. She shared them"
    )
    assert not solve(text, reg).answer.committed


def test_continued_inventory_cannot_reuse_a_different_indefinite_source(reg):
    text = (
        "A factory produced 20 shirts. A factory produced 4 fewer coats. "
        "How many clothes did the factory produce?"
    )
    assert not solve(text, reg).answer.committed


def test_measured_deadline_projects_a_nonliving_subject(reg):
    number(
        reg,
        "A box weighs 65 kg, 3 weeks before a delivery. "
        "The box gains 2 kg per week until the delivery. "
        "How much will the box weigh at the delivery?",
        71,
    )


def test_means_frame_preserves_the_action_and_specification(reg):
    from rulekit.kernel.model import BatchEvidence

    text = forecast().replace(
        "He is on a plan that allows him to lose", "By restricting his diet, he loses"
    )
    result = number(reg, text, 65)
    rate = next(row for row in result.store.by_kind(BatchEvidence) if row.kind == "forecast-rate")
    assert (rate.entity, rate.attribute, rate.marker) == ("painter", "diet", "restrict")
    assert not solve(text.replace("his diet", "her diet"), reg).answer.committed


def test_shared_stock_distribution_on_divisible_materials(reg):
    number(
        reg,
        "Nora had 3 panels. She shared them with her 4 friends and her teacher, Ms. Iris. "
        "If each of the panels were divided into 4 pieces and Nora, her friends, and Ms. Iris "
        "each had 1 piece, how many pieces remain?",
        6,
    )


def test_activity_cost_keeps_selectional_roles(reg):
    assert not solve(breakfast().replace("had lunch", "ate meeting"), reg).answer.committed


@pytest.mark.parametrize("opening,activity,item,verb", [
    ("attended a meeting at the library", "meeting", "pens", "attend"),
    ("had a meeting at school", "meeting", "pens", "have"),
    ("took a trip", "trip", "tickets", "take"),
    ("shared a tour", "tour", "tickets", "share"),
    ("purchased a tour", "tour", "tickets", "purchase"),
    ("attended a tournament at the stadium", "tournament", "tickets", "attend"),
    ("ate lunch at a cafe", "lunch", "eggs", "eat"),
    ("shared a meal at a cafe", "meal", "eggs", "share"),
])
def test_named_activity_cost_uses_the_same_item_ledger(reg, opening, activity, item, verb):
    from rulekit.kernel.model import BatchEvidence

    text = (f"Nora and Iris {opening}. {item.capitalize()} cost $4 each. "
            f"Nora had 2 {item}. Iris had 3 {item}. What did their {activity} cost?")
    result = number(reg, text, 20)
    account, = result.store.by_kind(BatchEvidence)
    assert (account.verb, account.measure, account.members) == (verb, activity, ("nora", "iris"))


def test_named_activity_cost_accepts_purchases_without_double_counting_holdings(reg):
    text = ("Nora and Iris took a trip. Tickets cost $4 each. "
            "Nora bought 2 tickets. Iris purchased 3 tickets. How much did their trip cost?")
    number(reg, text, 20)
    assert not solve(text.replace("Iris purchased", "Iris had"), reg).answer.committed
    assert not solve(text.replace("Nora bought", "Nora ordered"), reg).answer.committed


@pytest.mark.parametrize("old,new", [
    ("attended a meeting", "ate a meeting"),
    ("attended a meeting", "bought a meeting"),
    ("attended a meeting", "attended two meetings"),
    ("at the library", "at a jar"),
    ("their meeting cost", "their trip cost"),
    ("their meeting cost", "their meetings cost"),
    ("2 pens.", "2 pens at home."),
    ("Iris had", "Theo had"),
    ("Pens cost $4 each.", ""),
    ("Pens cost $4 each.", "Nora and Iris took a trip. Pens cost $4 each."),
    ("How much did their meeting cost?", "How much did Nora pay?"),
])
def test_named_activity_needs_one_compatible_account_and_complete_costs(reg, old, new):
    text = ("Nora and Iris attended a meeting at the library. Pens cost $4 each. "
            "Nora had 2 pens. Iris had 3 pens. How much did their meeting cost?")
    assert not solve(text.replace(old, new), reg).answer.committed
