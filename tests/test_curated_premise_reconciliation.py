"""Generation and document boundaries from the curated premise review."""

import pytest
from pydantic import ValidationError

from rulekit.data.project import load_project
from rulekit.data.schemas import MatchToken
from rulekit.generation import generate_candidate
from rulekit.kernel.engine import solve
from rulekit.kernel.model import (
    Atom, BatchEvidence, CommercialTerm, ContainerContent, MeasuredContentChange, PopulationEvidence,
    Relation, ServiceScope,
)


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


def _generate(project, rule, seed=17, **locks):
    candidate = generate_candidate(
        project, rule_id="arithmetic/" + rule, seed=seed, generation_mode="strict",
        locked_bindings=locks or None,
    )
    assert candidate.target_status == "matched"
    assert candidate.clean_reading and not candidate.grammar_deficiencies
    assert not candidate.collisions
    return candidate


def _pronoun_target(result):
    (obligation,) = (
        ob for unit in result.premises[-1].units if unit.sense() == "pronoun"
        for ob in unit.obligations() if ob.need == "refers"
    )
    return obligation.target


@pytest.mark.parametrize("product", ["book", "notebook"])
def test_sale_pronoun_identifies_the_priced_product(project, product):
    result = solve(
        f"Each {product} costs 5 dollars to make. Mira sold it for twice that much.",
        project.registry,
    )
    assert not result.deficiencies()
    assert _pronoun_target(result).surface == product


@pytest.mark.parametrize("prefix", [
    "",
    "Each book costs 2 dollars to make. Each notebook costs 5 dollars to make. ",
    "Each notebook costs 5 dollars to make. Aven owns a box. ",
])
def test_missing_remote_or_competing_cost_does_not_select_the_seller(project, prefix):
    result = solve(prefix + "Mira sold it for twice that much.", project.registry)
    assert _pronoun_target(result) is None
    assert result.deficiencies()


@pytest.mark.parametrize("object_form", ["him", "her", "them"])
def test_a_personal_or_plural_object_cannot_continue_a_single_product_price(project, object_form):
    result = solve(
        f"Each notebook costs 2 dollars to make. Mira sold {object_form} for twice that much.",
        project.registry,
    )
    assert not any(term.basis == "sale-factor" for term in result.store.by_kind(CommercialTerm))


def test_nonpersonal_carrier_requires_a_unique_antecedent(project):
    first = "The dog delivered a basket once every 2 hours. "
    second = "The horse delivered a basket once every 2 hours. "
    total = "Over 4 hours, it delivered 12 notebooks."
    assert _pronoun_target(solve(first + total, project.registry)).surface == "dog"
    for opening in ("", first + second):
        assert _pronoun_target(solve(opening + total, project.registry)) is None


def test_service_subject_is_shared_only_when_supplied(project):
    activity = "by shoveling and washing the driveway."
    anchored = solve("Mira earned money " + activity, project.registry)
    assert not anchored.deficiencies()
    assert [(s.entity, s.verb) for s in anchored.store.by_kind(ServiceScope)] == [
        ("mira", "shovel"), ("mira", "wash"),
    ]
    fragment = solve(activity.capitalize(), project.registry)
    assert [s.entity for s in fragment.store.by_kind(ServiceScope)] == ["", ""]
    assert len(fragment.deficiencies()) == 2


def test_verb_normalisation_preserves_adjective_identity(project):
    result = solve("Mira left 3 more than twice as much money as Cato.", project.registry)
    relation, = result.store.by_kind(Relation)
    assert relation.verb == "leave"
    state = solve("Four of the books are left.", project.registry)
    adjective, = (u for u in state.premises[0].units if u.sense() == "adjective")
    assert adjective.features["lemma"] == "left"


def test_grades_belong_to_their_respective_product_references(project):
    result = solve("Mira made twice as many large cookies as small cookies.", project.registry)
    row, = result.store.by_kind(BatchEvidence)
    assert row.container_ref.head == row.acquisition_ref.head == "cookie"
    assert row.container_ref.qualifiers == ("large",)
    assert row.acquisition_ref.qualifiers == ("small",)


def test_descriptive_subset_retains_explicit_overlap(project):
    def evidence(attribute):
        return solve(f"Half of the red pencils are {attribute}.", project.registry).store.by_kind(BatchEvidence)

    row, = evidence("large")
    assert row.container_ref.qualifiers == ("red",)
    assert row.marker == "large"
    overlap, = evidence("blue")
    assert overlap.container_ref.qualifiers == ("red",)
    assert overlap.marker == "blue"


def test_precipitation_is_distinct_from_a_container_description(project):
    result = solve("Mira owns a rainwater barrel.", project.registry)
    row, = result.store.by_kind(BatchEvidence)
    assert (row.container, row.acquisition) == ("barrel", "rainwater")
    plain = solve("The teacher has the large barrel.", project.registry)
    plain_row, = plain.store.by_kind(BatchEvidence)
    assert plain_row.container == "barrel" and not plain_row.acquisition


@pytest.mark.parametrize("label", [3, 7])
def test_indexed_reports_preserve_the_batch_without_a_corrupted_prose_atom(project, label):
    result = solve(
        f"Mira noticed that half of batch {label} notebooks got the rating under 3.",
        project.registry,
    )
    row, = result.store.by_kind(PopulationEvidence)
    assert row.scope == f"batch:{label}"
    assert row.value == 0.5
    assert not list(result.store.by_kind(Atom))


def test_dangling_comparison_is_diagnostic_only(project):
    candidate = generate_candidate(
        project, rule_id="arithmetic/dangling-comparative-relation", seed=17,
        locked_bindings={"dir": "wider"},
    )
    assert candidate.target_status == "matched"
    assert not candidate.clean_reading and not candidate.facts
    assert any("standard" in message for message in candidate.deficiencies)
    assert not solve("The board was 6 inches wider. How wide was the board?", project.registry).answer.committed


@pytest.mark.parametrize("seed", [17, 29])
def test_generated_offsets_and_classifications_keep_their_operands(project, seed):
    comparison = _generate(project, "affine-times-as-much", seed)
    amount = comparison.target_bindings["n"]
    assert amount[0] in project.registry.currencies
    assert int(amount[1:]) > 0
    for ending in ("reason", "negative-reason"):
        sample = _generate(project, "acquired-batch-more-discard-" + ending, seed)
        row, = sample.to_json()["facts"]
        fields = row["fields"]
        assert 0 < fields["fraction"] < 1
        assert fields["sign"] == -1
        assert fields["value"] * fields["fraction"] == pytest.approx(
            round(fields["value"] * fields["fraction"])
        )


def test_author_can_exercise_a_nondefault_dimension_and_verb(project):
    comparative = _generate(project, "anchored-relation-postfix-dimension", dir="heavier")
    assert comparative.target_bindings["dir"] == "heavier"
    comparison = _generate(project, "times-as-much", verb="bought")
    assert comparison.target_bindings["verb"] == "bought"


@pytest.mark.parametrize("opening, expected", [
    ("The jug contains 2 litres of juice. ", "jug"),
    ("The bucket contains 2 litres of juice. ", "bucket"),
    ("The jug contains 2 litres of juice. The bucket contains 2 litres of juice. ", None),
    ("", None),
])
def test_spill_does_not_supply_its_own_container(project, opening, expected):
    result = solve(
        opening + "While the teacher's gone, their friend spills half of the juice in it.",
        project.registry,
    )
    pronoun = next(unit for unit in result.premises[-1].units if unit.surface == "it")
    refers, = (ob for ob in pronoun.obligations() if ob.need == "refers")
    if expected is None:
        assert not refers.met and result.deficiencies()
        return
    assert refers.target.surface == expected
    for kind in (MeasuredContentChange, ContainerContent):
        fact, = result.store.by_kind(kind)
        assert fact.container == expected


@pytest.mark.parametrize("rule", ["partitive-stock-loss", "shared-stock-mixed-roster"])
def test_generated_stock_references_have_an_explicit_holder_and_stock(project, rule):
    candidate = _generate(project, rule)
    opening, *changes = candidate.to_json()["facts"]
    assert opening["type"] == "Quantity"
    assert changes and all(
        change["fields"]["entity"] == opening["fields"]["entity"] for change in changes
    )
    if rule == "partitive-stock-loss":
        loss = changes[0]["fields"]["value"] * opening["fields"]["value"]
        assert 0 < loss < opening["fields"]["value"] and loss.is_integer()
        assert "one day" in candidate.sentence
        assert _generate(project, rule, period="1 day").sentence.endswith("1 day.")


def test_amount_first_budget_keeps_the_account_with_its_holder(project):
    example = _generate(project, "resource-budget-amount-first")
    allocation, balance = example.to_json()["facts"]
    assert balance["fields"]["entity"] == example.target_bindings["holder"].lower()
    for key in ("account", "measure", "value"):
        assert allocation["fields"][key] == balance["fields"][key]


@pytest.mark.parametrize("seed", [17, 29, 56])
def test_every_generated_spill_profile_selects_liquids(project, seed):
    for rule in ("contextual-spill-from-referenced-container", "fractional-container-spill"):
        candidate = _generate(project, rule, seed)
        assert project.registry.word_in_category(candidate.target_bindings["content"], "beverage")


@pytest.mark.parametrize("clause", [
    "The farmer grew 3 more notebooks.",
    "The house grows twice as many jeans as burgers.",
    "The farmer grows triple as many apples as pears.",
    "The farmer grew twice as many spoons as canteens.",
    "The farmer grew 1 fewer book and twice as many pears as oranges.",
    "The farmer grew 1 fewer apple and twice as many dice as oranges.",
    "The farmer grew 1 fewer apple and twice as many pears as coats.",
])
def test_cultivation_checks_every_item_in_the_comparison(project, clause):
    result = solve(clause, project.registry)
    assert not any(f.kind == "item-relation" for f in result.store.by_kind(BatchEvidence))


def test_cultivation_accepts_named_crops_beyond_the_sampling_profile(project):
    result = solve("The farmer grew twice as many roses as nuts.", project.registry)
    relation, = result.store.by_kind(BatchEvidence)
    assert (relation.measure, relation.container, relation.fraction) == ("rose", "nut", 2)


@pytest.mark.parametrize("opening, expected", [
    ("The farmer grew 10 apples. ", 12),
    ("The worker grew 10 apples. ", None),
    ("The farmer bought 10 apples. ", None),
    ("The farmer grew 10 apples. The farmer grew 8 lemons. ", None),
    ("", None),
])
def test_implicit_inventory_standard_needs_one_matching_activity(project, opening, expected):
    text = opening + (
        "The farmer grew 4 fewer oranges and twice as many pears as oranges. "
        "How many pears did the farmer grow?"
    )
    answer = solve(text, project.registry).answer
    if expected is None:
        assert not answer.committed
    else:
        assert answer.committed and answer.value == expected


@pytest.mark.parametrize("variant", ["difference", "multiple", "difference-and-multiple"])
def test_generated_cultivation_comparisons_use_compatible_items(project, variant):
    for seed in (17, 29):
        example = _generate(project, "continued-relative-item-" + variant, seed)
        for fact in example.to_json()["facts"]:
            fields = fact["fields"]
            for item in (fields["measure"], fields["container"]):
                if item:
                    assert project.registry.word_in_category(item, "plantable_quantity_object")


@pytest.mark.parametrize("options", [
    {"lit": ["and", ","], "generation_literal": "or"},
    {"lit": "then", "generation_omit": True},
    {"opt": [{"lit": "then"}], "generation_omit": True, "generation_include": True},
    {"slot": "n", "type": "number", "standalone": True, "generation_currency_symbol": True},
    {"slot": "n", "type": "number", "generation_word_count": True},
])
def test_sampling_preferences_cannot_create_new_reader_alternatives(options):
    with pytest.raises(ValidationError):
        MatchToken.model_validate(options)
