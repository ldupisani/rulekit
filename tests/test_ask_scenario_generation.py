"""Ask scenarios generated from declared contracts."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from rulekit.data.project import load_project
from rulekit.data.schemas import AskGenerationDef
from rulekit.generation import (
    GenerationError,
    generate_ask_scenario,
    list_ask_availability,
)
from rulekit.generation.ask_generation import _answer_json
from rulekit.kernel.engine import solve
from rulekit.server.api import AskGenerationBody, ServerState, build_router


CURATED = Path("projects/curated")
GSM8K = Path("projects/gsm8k")
SCRATCH = Path("projects/scratch")


@pytest.fixture(scope="module")
def curated():
    return load_project(CURATED)


@pytest.fixture(scope="module")
def gsm8k():
    return load_project(GSM8K)


def test_generation_excludes_self_comparisons_but_reader_explains_them(curated):
    bindings = {"dir": "more", "item": "books", "aux": "does",
                "a": "Mary", "verb": "have", "b": "Dena"}
    options = dict(ask_id="ask/how-many-more", seed=2,
                   scenario_mode="ask_only", max_attempts=1)
    case = generate_ask_scenario(curated, **options, locked_bindings=bindings)
    assert case.question == "How many more books does Mary have than Dena?"
    with pytest.raises(GenerationError):
        generate_ask_scenario(curated, **options, locked_bindings={**bindings, "b": "Mary"})
    result = solve("Mary has 5 books. How many more books does Mary have than Mary?",
                   curated.registry)
    assert not result.answer.committed and "self-comparison" in result.answer.reason


def test_service_ask_generation_accepts_a_meal_application(curated):
    case = generate_ask_scenario(
        curated,
        ask_id="ask/material-service-recipient-count",
        seed=0,
        scenario_mode="ask_only",
        locked_bindings={
            "unit": "people", "be": "is", "who": "Cato", "act": "serving", "service": "meal",
        },
    )
    assert case.target_ask == "ask/material-service-recipient-count"
    assert case.query["resource"] == "meal"


@pytest.mark.parametrize("subject,phrase", [
    ("tip", "a tip?"), ("incentive payment", "an incentive payment?"),
])
def test_generated_explanation_agrees_with_the_following_noun(curated, subject, phrase):
    for seed in range(3):
        scenario = generate_ask_scenario(
            curated, ask_id="ask/transfer-explanation", seed=seed,
            scenario_mode="ask_only", locked_bindings={"subject": subject},
        )
        assert scenario.question.endswith(phrase)
        assert not solve(scenario.text, curated.registry).deficiencies()


def test_ask_availability_keeps_independent_and_contextual_contracts_explicit(
    curated,
) -> None:
    availability = {item.id: item for item in list_ask_availability(curated)}

    assert availability["ask/how-old-is"].supported
    assert availability["ask/how-many-entity"].supported
    assert availability["ask/how-many-each-named-list"].supported
    contextual = availability["ask/which-discourse-group-at-day"]
    assert not contextual.supported
    assert contextual.supported_modes == (
        "answerable",
        "validated_premises",
    )
    assert any("antecedent discourse group" in blocker for blocker in contextual.blockers)
    # A named activity rate competes with the general entity reader.
    # Only the stated cadence selects this specific recall route.
    assert not availability["ask/stated-activity-rate"].supported
    assert all(item.supported for key, item in availability.items()
               if key.startswith("ask/stated-") and key != "ask/stated-activity-rate")
    assert availability["ask/counted-observation-at-boundary"].supported
    assert availability["ask/how-many-each-container-can-hold"].supported
    for reader in ("geometry-named-length", "what-is-derived-plane-length", "what-is-polygon-side-length",
                   "stated-motion-duration"):
        assert availability[f"ask/{reader}"].supported
    assert availability["ask/calculation-physical-state"].supported
    mathematics = availability["ask/calculation-mathematics"]
    assert mathematics.supported and mathematics.supports("answerable")
    # Only forms carrying their own conditions are generatable without a preceding story.
    assert all(("ask_only" in f["supported_modes"]) == bool(f.get("local_source"))
               for f in mathematics.forms)
    assert availability["ask/transfer-count-from-source"].supported
    assert sum(item.supported for item in availability.values()) == 989
    assert "ask/how-many-data-units-does-device-hold" not in availability
    measurement = "ask/how-many-measure-units-does-entity-verb"
    assert availability[measurement].supported
    assert {a.question_form for a in curated.registry.ask_forms if a.id == measurement} == {
        "default", "storage",
    }
    assert "ask/how-many-linear-units-is-entity" not in availability
    assert "answerable" in availability["ask/stated-axis-extent"].supported_modes
    assert "ask/exchanged-money-value" not in availability
    valuation = availability["ask/owned-exchanged-money-value"]
    assert valuation.supported and "answerable" in valuation.supported_modes
    for rule_id in (
        "ask/stated-equal-bill-person-modal",
        "ask/stated-equal-bill-person",
        "ask/stated-equal-bill-group",
        "ask/scoped-capacity-population-difference",
    ):
        assert availability[rule_id].supported
    assert availability["ask/how-many-of-collection-are-label"].supported
    assert availability["ask/how-many-of-collection-are-label"].supported_modes == (
        "ask_only",
        "answerable",
        "validated_premises",
        "missing_evidence",
    )
    assert availability[
        "ask/final-instrument-measurement-reading"
    ].supported
    assert availability["ask/measured-content-in-container"].blockers == (
        "ask requires generated premise evidence; standalone realization is disabled",
    )
    assert availability[
        "ask/measured-content-in-container"
    ].supported_modes == (
        "answerable",
        "validated_premises",
        "missing_evidence",
    )
    assert availability["ask/measured-content-in-container-unit"].blockers == (
        "ask requires generated premise evidence; standalone realization is disabled",
    )
    assert {a.id for a in curated.registry.asks} == set(availability)
    assert len(availability) == 1036
    assert {item.id for item in availability.values() if not item.supported} == {
        'ask/collection-member-count',
        'ask/opening-account-stock-current',
        'ask/population-total-periodic-money',
        'ask/population-total-periodic-money-interval',
        'ask/population-total-periodic-money-interval-reference',
        'ask/population-total-periodic-money-reference',
        'ask/projected-nominal-measurement-at-event',
        'ask/relative-window-event-total-past',
        'ask/remaining-holder-holder_terminal_order-have',
        'ask/remaining-holder-holder_terminal_order-location',
        'ask/remaining-holder-qualified-ordinal-have',
        'ask/remaining-holder-qualified-ordinal-location',
        'ask/scoped-rate-total-count',
        'ask/scoped-rate-total-money',
        'ask/stated-activity-rate',
        'ask/scheduled-work-duration',
        'ask/scheduled-unit-pay',
        'ask/total-payments',
        'ask/paired-cohort-total',
        'ask/total-repayments',
        'ask/how-old-named-now',
        'ask/activity-after-pause',
        'ask/total-activity-duration',
        'ask/specification-input-basis',
        'ask/distributed-receipt-total',
        'ask/indexed-population-size',
        'ask/what-is-the-difference-pronoun',
        'ask/calculation-expression',
        'ask/nested-equal-distribution',
        'ask/nested-equal-distribution-pronoun',
        'ask/discourse-joint-event-count',
        'ask/where-discourse-joint-event',
        'ask/when-discourse-joint-event',
        'ask/when-discourse-joint-result-separated',
        'ask/how-many-content-progress-fraction-of-remainder',
        'ask/how-many-content-progress-fraction-of-remainder-with-of',
        'ask/how-many-each-discourse-group',
        'ask/how-many-individually-discourse-group',
        'ask/how-many-individually-discourse-group-postverbal',
        'ask/how-much-noun-entity-uninverted',
        'ask/how-old-discourse-group-now',
        'ask/if-content-progress-fraction-of-remainder-how-many',
        'ask/measured-content-in-container',
        'ask/measured-content-in-container-unit',
        'ask/what-combined-age-at-year',
        'ask/which-group-arrived-on-day',
        'ask/which-discourse-group-at-day',
    }
    deadline_asks = {
        "ask/how-much-credit-need-pay", "ask/how-much-need-pay", "ask/how-much-need-repay",
    }
    indexed_asks = {
        "ask/path-distance-after-numeric",
        "ask/path-distance-after-numeric-reference",
        "ask/path-distance-unit-after-numeric",
        "ask/path-distance-unit-after-numeric-reference",
        "ask/process-part-remainder-how-long-numeric-index",
        "ask/process-part-remainder-in-duration-numeric-index",
        "ask/process-part-remainder-numeric-index",
        "ask/process-part-remainder-time-spent-numeric-index",
        "ask/threshold-population-count-inclusive",
        "ask/threshold-population-count-strict",
    }
    for ask_id in sorted(indexed_asks):
        assert availability[ask_id].supported and not availability[ask_id].blockers
        example = generate_ask_scenario(curated, ask_id=ask_id, seed=0, scenario_mode="ask_only")
        assert example.target_ask == ask_id
        assert not example.answer["committed"]
        if "label" in example.target_bindings:
            assert "students" in example.question and "a grade" in example.question
        else:
            assert "the " + next(v for k, v in example.target_bindings.items()
                                 if k in {"point_index", "part_index"}) in example.question
    for ask_id in (
        "ask/relative-purchase-budget-conditional-new-collection",
        "ask/relative-purchase-budget-new-collection",
        "ask/actor-attributed-cubic-loss",
        "ask/container-content-cubic-amount",
        "ask/available-unit-assignments-with-vacancy",
        "ask/measured-remainder-after-production-varieties",
        "ask/combined-ordinal-event-count",
        "ask/how-many-owner-has-in-owned-place",
        "ask/category-population-percentage-complement",
        "ask/scaled-specification-input-measure",
        "ask/how-many-output-rate-span-one",
        *(key for key in availability if key.endswith("-qualified-unit")),
    ):
        assert availability[ask_id].supported and not availability[ask_id].blockers
        for seed in (17, 29, 43):
            generated = generate_ask_scenario(curated, ask_id=ask_id, seed=seed, scenario_mode="ask_only")
            assert generated.target_ask == ask_id
    for ask_id in ("ask/neither-class-member-percentage", "ask/neither-named-group-percentage"):
        assert availability[ask_id].supported
        assert "ask_only" in availability[ask_id].supported_modes
        assert not availability[ask_id].blockers
    service = availability["ask/material-service-recipient-count"]
    assert service.supported
    assert not service.blockers
    assert service.supported_modes == (
        "ask_only", "answerable", "validated_premises", "missing_evidence",
    )
    assert all(
        "answerable" in item.supported_modes
        for item in availability.values()
        if not item.supported
    )
    for ask_id in deadline_asks:
        assert availability[ask_id].supported
        assert availability[ask_id].blockers == ()
        assert availability[ask_id].supported_modes == (
            "ask_only", "answerable", "validated_premises", "missing_evidence",
        )
    assert all(
        item.supported and not item.blockers
        for item in availability.values()
        if item.id.startswith("ask/chem-")
    )


@pytest.mark.parametrize("suffix, part", [("in-duration", "second"), ("how-long", "first"), ("how-long", "second")])
def test_process_duration_paraphrases_generate_the_shared_remainder_contract(curated, suffix, part):
    locks = {"who": "Cato", "aux": "did", "part": f"the {part} part", "whole": "project",
             "owner": "his", "unit": "minutes", "finish": "finish"}
    if suffix.startswith("how-long"):
        locks.update(long="long", take="take")
    candidate = generate_ask_scenario(
        curated,
        ask_id=f"ask/process-part-remainder-{suffix}",
        seed=1423,
        scenario_mode="ask_only",
        locked_bindings=locks,
    )
    assert candidate.consumer == "process-part-remainder"
    assert not candidate.answer["committed"]
    known = "second" if part == "first" else "first"
    result = solve("Cato's project had three parts. "
                   f"Cato finished the {known} part in 30 minutes. "
                   "Cato finished the third part in 50 minutes. "
                   "Cato finished the project in 2 hours. " + candidate.question, curated.registry)
    assert result.value == 40
    assert result.deficiencies() == []


@pytest.mark.parametrize(
    "suffix, material, quantity",
    [
        ("how-long-prenominal", "remaining wire", "length"),
        ("how-long-postnominal", "wire", "length"),
        ("how-long-relative", "wire", "length"),
        ("is-dimension-postnominal", "foam", "volume"),
        ("is-dimension-prenominal", "remaining foam", "volume"),
        ("is-dimension-relative", "foam", "volume"),
        ("dimension-is-left", "foam", "volume"),
    ],
)
def test_remnant_measurement_asks_generate_the_existing_balance_contract(
    curated, suffix, material, quantity
) -> None:
    locks = {"be": "is", "material": material}
    if quantity == "length":
        locks.update(extent="long", unit="meters")
    else:
        locks["dimension"] = "volume"
    if suffix.endswith("relative"):
        locks["remain"] = "remains"
    if suffix.endswith(("postnominal", "is-left")):
        locks["remnant"] = "left"
    candidate = generate_ask_scenario(
        curated,
        ask_id=f"ask/measured-remainder-{suffix}",
        seed=1423,
        scenario_mode="ask_only",
        locked_bindings=locks,
    )
    assert candidate.consumer == "material-region-remainder"
    assert candidate.query["material"] == material.removeprefix("remaining ")
    assert candidate.query["quantity"] == quantity
    assert not candidate.answer["committed"]
    if quantity == "length":
        premises = (
            "A spool holds 24 meters of wire. A technician cuts off 9 meters. "
        )
        expected = 15
    else:
        premises = (
            "A rectangular block of foam measures 8 by 5 by 4 centimeters. "
            "A block measuring 2 by 3 by 4 centimeters is removed. "
        )
        expected = 136
    result = solve(premises + candidate.question, curated.registry)
    assert result.answer.committed
    assert result.value == expected
    assert result.deficiencies() == []


def test_core_complement_label_ask_is_independently_generatable(curated) -> None:
    candidate = generate_ask_scenario(
        curated,
        ask_id="ask/how-many-of-collection-are-label",
        seed=8242026,
        scenario_mode="ask_only",
    )

    assert candidate.target_ask == "ask/how-many-of-collection-are-label"
    assert candidate.target_bindings["label"] in {"boys", "girls"}


@pytest.mark.parametrize("named", [False, True], ids=["class", "named-pair"])
@pytest.mark.parametrize(("act", "family", "first", "second", "first_share", "expected"), [
    ("play", "sport", "soccer", "tennis", 50, 30),
    ("play", "instrument", "violin", "piano", 60, 20),
    ("own", "instrument", "pianos", "violins", 35, 45),
    ("own", "vehicle", "cars", "bicycles", 40, 40),
])
def test_neither_asks_generate_independently_and_solve_with_evidence(
    curated, named, act, family, first, second, first_share, expected,
):
    if named:
        ask_id = "ask/neither-named-group-percentage"
        objects = f"neither {first} nor {second}"
        locks = {"first": f"neither {first}", "second": second}
    else:
        ask_id = "ask/neither-class-member-percentage"
        objects = f"neither {family}"
        locks = {"family": objects}

    candidate = generate_ask_scenario(
        curated, ask_id=ask_id, seed=2, scenario_mode="ask_only",
        locked_bindings={**locks, "act": act, "population": "adults", "percentage": "percentage"},
    )
    assert candidate.question == f"What percentage of adults {act} {objects}?"
    assert candidate.target_ask == ask_id
    assert candidate.consumer == "two-set-remainder"
    assert candidate.query["class"] == ("" if named else family)
    singular = curated.registry.plural_to_singular
    assert (candidate.query["first"], candidate.query["second"]) == (
        (singular.get(first, first), singular.get(second, second)) if named else ("", "")
    )
    assert not candidate.premises
    assert not candidate.answer["committed"]
    # Reverse the order of the premises so the two names identify the groups.
    evidence = f"25% of adults {act} {second}. {first_share}% {act} {first}. 5% {act} both. "
    result = solve(evidence + candidate.question, curated.registry)
    assert result.value == pytest.approx(expected)
    assert result.deficiencies() == []


@pytest.mark.parametrize(("ask_id", "locks"), [
    ("ask/neither-class-member-percentage", {"act": "play", "family": "neither vehicle"}),
    ("ask/neither-named-group-percentage", {"act": "play", "first": "neither piano", "second": "cars"}),
    ("ask/neither-named-group-percentage", {"act": "own", "first": "neither cars", "second": "car"}),
])
def test_neither_ask_rejects_incompatible_or_repeated_groups(curated, ask_id, locks):
    with pytest.raises(GenerationError):
        generate_ask_scenario(curated, ask_id=ask_id, seed=2, locked_bindings=locks, max_attempts=1)


def test_grammatical_modifiers_require_an_explicit_uncounted_noun_slot(curated):
    from rulekit.data.schemas import MatchToken
    from rulekit.generation.sample import _domain, _load_fixtures

    reg = curated.registry
    fixtures = _load_fixtures(curated.root)
    for token in [
        MatchToken(slot="noun", cat="membership_object", qualified=True, uncounted=True),
        MatchToken(slot="noun", cat="membership_object", qualified=True, counted=True,
                   qualifier_cat="negative_pair_modifier"),
    ]:
        assert all(filler.qualifier != "neither" for filler in _domain(token, reg, fixtures))


def test_discourse_group_ask_generation_uses_real_antecedent_evidence(curated) -> None:
    candidate = generate_ask_scenario(
        curated,
        ask_id="ask/how-many-combined",
        seed=8242026,
        scenario_mode="answerable",
        locked_bindings={
            "item": "apples",
            "aux": "do",
            "who": "they",
            "verb": "have",
            "agg": "combined",
        },
        max_search_attempts=160,
    )

    assert candidate.target_ask == "ask/how-many-combined"
    assert len(candidate.query["holders"]) >= 2
    assert candidate.answer["committed"]
    assert candidate.premises


@pytest.mark.parametrize(
    ("ask_id", "locks"),
    [
        (
            "ask/measured-content-in-container",
            {
                "content": "sugar",
                "copula": "is",
                "container": "the bucket",
            },
        ),
        (
            "ask/how-many-content-progress-fraction-of-remainder",
            {
                "item": "pages",
                "aux": "should",
                "who": "Aven",
                "verb": "read",
                "target_time": "tomorrow",
                "want": "wants",
                "goal_item": "remaining pages",
            },
        ),
    ],
)
def test_evidence_required_asks_generate_answerable_context(
    curated, ask_id: str, locks: dict[str, str]
) -> None:
    candidate = generate_ask_scenario(
        curated,
        ask_id=ask_id,
        seed=8242026,
        scenario_mode="answerable",
        locked_bindings=locks,
        max_search_attempts=192,
    )

    assert candidate.target_ask == ask_id
    assert candidate.answer["committed"]
    assert candidate.premises


def test_uninverted_ask_is_generated_inside_a_conditional_clause(curated) -> None:
    candidate = generate_ask_scenario(
        curated,
        ask_id="ask/how-much-noun-entity-uninverted",
        seed=8242026,
        scenario_mode="answerable",
        locked_bindings={
            "item": "money",
            "who": "Aven",
            "aux": "will",
            "verb": "have",
        },
        max_search_attempts=128,
    )

    assert candidate.target_ask == "ask/how-much-noun-entity-uninverted"
    assert candidate.text.startswith("If ")
    assert ", " + candidate.question in candidate.text
    assert candidate.question.endswith(" how much money Aven will have?")
    assert candidate.premises[0]["sentence"].startswith("Aven has ")
    assert not solve(candidate.text, curated.registry).deficiencies()
    assert candidate.answer["committed"]


@pytest.mark.parametrize(
    "ask_id",
    [
        "ask/how-many-all-combined",
        "ask/how-many-combined-in-all",
        "ask/how-many-each-discourse-group",
        "ask/how-many-individually-discourse-group",
        "ask/how-many-individually-discourse-group-postverbal",
        "ask/how-many-content-progress-fraction-of-remainder-with-of",
        "ask/if-content-progress-fraction-of-remainder-how-many",
        "ask/measured-content-in-container-unit",
        "ask/how-old-discourse-group-now",
        "ask/what-combined-age-at-year",
        "ask/which-discourse-group-at-day",
    ],
)
def test_contextual_ask_families_round_trip_through_ordinary_documents(
    curated, ask_id: str
) -> None:
    # Volume vocabulary also includes units without a declared density bridge.
    # This fixture tests contextual composition with an available conversion.
    locks = {"unit": "liters"} if ask_id == "ask/measured-content-in-container-unit" else {}
    candidate = generate_ask_scenario(
        curated,
        ask_id=ask_id,
        seed=8242026,
        scenario_mode="answerable",
        reference_year=2026,
        locked_bindings=locks,
        max_search_attempts=192,
    )

    assert candidate.target_ask == ask_id
    assert candidate.reference_year == 2026
    assert candidate.answer["committed"]
    assert len(candidate.premises) >= 2
    if ask_id == "ask/which-discourse-group-at-day":
        assert all(
            row["status"] != "unknown" for row in candidate.answer["value"]
        )


def test_qualified_measurement_dimension_ask_round_trips(curated) -> None:
    candidate = generate_ask_scenario(
        curated,
        ask_id="ask/final-instrument-measurement-reading",
        seed=8242026,
        scenario_mode="ask_only",
        locked_bindings={
            "dimension": "the final weight",
            "observed": "measured",
            "prep": "on",
            "instrument": "the scale",
        },
    )

    assert candidate.question == "What is the final weight measured on the scale?"
    assert candidate.target_ask == "ask/final-instrument-measurement-reading"
    assert candidate.query == {
        "consumer": "measurement-reading",
        "dimension": "weight",
        "instrument": "scale",
        "relation": "on",
    }


@pytest.mark.parametrize(
    "ask_id",
    [
        "ask/calendar-day-of-year",
        "ask/calendar-span-between",
        "ask/chem-cost-of-moles",
        "ask/chem-molar-mass",
        "ask/chem-moles-from-grams",
        "ask/chem-weight-of-moles",
        "ask/coord-distance-between",
        "ask/coord-distance-from",
        "ask/coord-slope-between",
    ],
)
def test_project_declared_structural_ask_values_round_trip(
    gsm8k, ask_id: str
) -> None:
    availability = {item.id: item for item in list_ask_availability(gsm8k)}
    assert availability[ask_id].supported

    candidate = generate_ask_scenario(
        gsm8k,
        ask_id=ask_id,
        seed=8242026,
        scenario_mode="ask_only",
    )

    assert candidate.target_ask == ask_id
    assert candidate.question.endswith("?")
    assert candidate.target_bindings.keys() >= {
        slot
        for slot in ("d1", "f", "p1")
        if slot in candidate.requested_bindings
    }
    if ask_id == "ask/calendar-span-between":
        assert candidate.target_bindings["unit"].endswith("s")
    if ask_id == "ask/calendar-day-of-year":
        assert candidate.question.startswith("What is the day of the year")
    if ask_id.startswith("ask/coord-"):
        assert candidate.question.startswith("What is the ")
    if ask_id in {
        "ask/chem-cost-of-moles",
        "ask/chem-weight-of-moles",
    }:
        assert " moles of " in candidate.question
        assert candidate.query["amount"]
    if ask_id == "ask/chem-moles-from-grams":
        assert " grams of " in candidate.question
        assert candidate.query["amount"]


@pytest.mark.parametrize(
    "ask_id",
    [
        "ask/earn-span",
        "ask/how-many-capacity",
        "ask/how-many-entity-common-noun-start-state",
        "ask/how-many-in-place-start-state",
        "ask/how-many-more-goal-need",
        "ask/how-much-each-item-cost",
        "ask/how-much-item-cost",
        "ask/mean-indexed-performance-active",
        "ask/average-performance-per-period",
        "ask/both-months-resource-requirement",
        "ask/section-stock-at-start",
        "ask/how-much-pay-for-quantity",
    ],
)
def test_general_english_ask_frontier_round_trips(curated, ask_id: str) -> None:
    candidate = generate_ask_scenario(
        curated,
        ask_id=ask_id,
        seed=8112026,
        scenario_mode="ask_only",
    )

    assert candidate.target_ask == ask_id
    assert candidate.question.endswith("?")
    assert candidate.answer_shape == "decline"


def test_auxiliary_ask_verbs_are_generated_in_the_bare_form(curated) -> None:
    candidates = [
        generate_ask_scenario(
            curated,
            ask_id=ask_id,
            seed=seed,
            scenario_mode="ask_only",
        )
        for ask_id, seed in [
            ("ask/earn-span", 12),
            ("ask/how-many-capacity", 13),
            ("ask/how-many-more-goal-need", 14),
            ("ask/how-much-item-cost", 15),
            ("ask/how-much-pay-for-quantity", 16),
        ]
    ]

    for candidate in candidates:
        verb = candidate.target_bindings["verb"]
        assert curated.registry.verb_lemmas.get(verb, verb) == verb
        if candidate.target_ask == "ask/how-much-pay-for-quantity":
            assert (verb, candidate.target_bindings["prep"]) in {("pay", "for"), ("spend", "on")}
        else:
            assert verb in {"buy", "cost", "earn", "make", "need", "require"}


def test_ask_surface_is_exact_and_deterministic(curated) -> None:
    kwargs = {
        "ask_id": "ask/how-old-is",
        "seed": 731,
        "scenario_mode": "ask_only",
        "locked_bindings": {"verb": "is", "who": "Cato"},
    }

    first = generate_ask_scenario(curated, **kwargs)
    second = generate_ask_scenario(curated, **kwargs)

    assert first == second
    assert first.question == "How old is Cato?"
    assert first.target_ask == "ask/how-old-is"
    assert first.target_bindings == {"verb": "is", "who": "Cato"}
    assert first.query == {
        "consumer": "single-entity",
        "entity": "cato",
        "evidence_measure_category": "age_measure",
        "evidence_temporal_perspective": "is",
        "evidence_entity_reference": {
            "head": "cato", "owner": None, "label": None,
            "qualifiers": [], "resolved": True,
        },
        "measure": "year",
        "verb": "be",
    }
    assert first.answer_shape == "decline"
    assert first.premises == ()
    assert first.minimal


def test_factual_auxiliaries_and_declared_plural_surfaces_are_realizable(
    curated,
) -> None:
    candidate = generate_ask_scenario(
        curated,
        ask_id="ask/how-many-entity",
        seed=812,
        scenario_mode="ask_only",
        locked_bindings={
            "item": "apples",
            "aux": "does",
            "who": "Cato",
            "verb": "have",
        },
    )

    assert candidate.question == "How many apples does Cato have?"
    assert candidate.target_bindings["aux"] == "does"
    assert candidate.query["measure"] == "apple"


@pytest.mark.parametrize("unit", ["seconds", "minutes"])
def test_personal_task_ask_generates_lexical_and_inflected_plurals(curated, unit):
    # Both a noun declared plural directly and an inflected singular can
    # answer "how many". The number constraint applies to both sources.
    candidate = generate_ask_scenario(
        curated,
        ask_id="ask/group-personal-time-per-period",
        seed=13,
        locked_bindings={
            "unit": unit, "participants": "3", "activity": "feeding",
            "target": "jays", "each": "each", "period": "hour",
        },
    )
    assert candidate.question == f"How many {unit} do all 3 spend feeding their jays each hour?"
    assert candidate.consumer == "group-task-time"


@pytest.mark.parametrize("copula", ["is", "was"])
def test_answerable_scenario_uses_one_generated_removal_minimal_premise(
    curated, copula,
) -> None:
    candidate = generate_ask_scenario(
        curated,
        ask_id="ask/how-old-is",
        seed=42,
        scenario_mode="answerable",
        locked_bindings={"verb": copula, "who": "Cato"},
    )

    assert candidate.question == f"How old {copula} Cato?"
    assert candidate.answer_shape == "number"
    assert candidate.answer["committed"] is True
    assert candidate.minimal
    assert len(candidate.premises) == 1
    assert candidate.premises[0]["target_status"] == "matched"
    replay = solve(candidate.text, curated.registry)
    assert replay.answer.kind == "number"
    assert replay.answer.value == candidate.answer["value"]
    assert not solve(candidate.question, curated.registry).answer.committed


def test_answerable_scenario_locks_normalized_counted_measure_identity(
    curated,
) -> None:
    candidate = generate_ask_scenario(
        curated,
        ask_id="ask/how-many-entity",
        seed=812,
        scenario_mode="answerable",
        locked_bindings={
            "item": "apples",
            "aux": "does",
            "who": "Cato",
            "verb": "have",
        },
    )

    assert candidate.question == "How many apples does Cato have?"
    assert candidate.answer["committed"] is True
    assert candidate.minimal
    assert candidate.premises
    assert any(
        fact["type"] == "Quantity"
        and fact["fields"]["entity"] == "cato"
        # Distinct subtypes can have separate storage keys for the same item.
        and fact["fields"]["measure"].split("[", 1)[0] == "apple"
        for premise in candidate.premises
        for fact in premise["facts"]
    )


def test_random_answerable_mode_skips_plans_too_large_for_the_budget(
    curated, monkeypatch,
) -> None:
    from rulekit.generation import ask_generation

    # The first plan needs two steps. The next can answer using one quote.
    first = "ask/projected-installment-balance"
    second = "ask/how-many-capacity"
    targets = {ask.id: ask for ask in curated.registry.asks}
    monkeypatch.setattr(ask_generation, "_answerable_frontier", lambda ordered, *, planned_ids: [targets[first], targets[second]])
    candidate = generate_ask_scenario(
        curated, seed=42, scenario_mode="answerable", max_search_attempts=1,
    )
    assert candidate.target_ask == second
    assert candidate.answer["committed"] and len(candidate.premises) == 1
    assert candidate.search_attempts == 1

    with pytest.raises(GenerationError, match="insufficient budget") as raised:
        generate_ask_scenario(
            curated, ask_id=first, seed=2, scenario_mode="answerable", max_search_attempts=1,
        )
    assert {d["form"] for d in raised.value.diagnostics} == {"default", "named-owner"}
    for report in raised.value.diagnostics:
        assert report["ask"] == first
        assert report["used"] == 0 and report["limit"] == 1
        assert not report["exhausted"]
        assert report["failures"][0]["stage"] == "incomplete plan"


def test_missing_evidence_is_deliberate_and_separate_from_answerable_coverage(
    curated,
) -> None:
    candidate = generate_ask_scenario(
        curated,
        ask_id="ask/how-old-is",
        seed=81,
        scenario_mode="missing_evidence",
        locked_bindings={"verb": "is", "who": "Cato"},
    )

    assert candidate.question == "How old is Cato?"
    assert candidate.text == candidate.question
    assert candidate.premises == ()
    assert candidate.answer_shape == "decline"
    assert candidate.answer["committed"] is False
    assert candidate.search_attempts == 0


@pytest.mark.parametrize(
    ("project_root", "text", "shape"),
    [
        (
            CURATED,
            "Cato is 8 years old. How old is Cato?",
            "number",
        ),
        (
            CURATED,
            "Aven has 3 apples. Bira has 5 apples. "
            "How many apples do Aven and Bira each have?",
            "series",
        ),
        (
            CURATED,
            "Tom arrived at the garden yesterday. "
            "Sally will arrive at the garden tomorrow. "
            "Bob arrived at the garden today. Nobody left the garden. "
            "Which of them are at the garden today?",
            "witnesses",
        ),
        (
            SCRATCH,
            "Rex is a dog. Is it true that Rex is a dog?",
            "verdict",
        ),
        (
            SCRATCH,
            "Nadia is an otter. Nadia has a badge. "
            "Is it true that an otter has a badge?",
            "clarification",
        ),
        (
            CURATED,
            "How old is Cato?",
            "decline",
        ),
    ],
)
def test_scenario_serialization_preserves_every_answer_shape(
    project_root: Path,
    text: str,
    shape: str,
) -> None:
    project = load_project(project_root)
    payload, actual_shape = _answer_json(solve(text, project.registry).answer)

    assert actual_shape == shape
    assert payload["kind"] in {
        "number",
        "series",
        "witnesses",
        "verdict",
        "decline",
    }
    assert (payload["clarification"] is not None) == (shape == "clarification")


def test_designer_exposes_separate_ask_routes_and_controls(curated) -> None:
    router = build_router(ServerState(CURATED))
    routes = {(route.path, frozenset(route.methods)) for route in router.routes}
    assert ("/api/generation/asks", frozenset({"GET"})) in routes
    assert ("/api/generation/composition", frozenset({"GET"})) in routes
    assert ("/api/generation/review/{review_id}/premises", frozenset({"POST"})) in routes
    assert ("/api/generation/ask", frozenset({"POST"})) in routes

    endpoint = next(
        route.endpoint
        for route in router.routes
        if route.path == "/api/generation/ask" and "POST" in route.methods
    )
    import json
    failure = endpoint(AskGenerationBody(
        ask_id="ask/mixture-component-after-solvent-removal", scenario_mode="answerable",
        locked_bindings={"component": "resin"}, seed=17,
    ))
    assert failure.status_code == 422
    report, = json.loads(failure.body)["diagnostics"]
    assert report["exhausted"] and report["failures"][0]["count"] > 1
    payload = endpoint(
        AskGenerationBody(
            ask_id="ask/how-old-is",
            seed=997,
            scenario_mode="missing_evidence",
            reference_year=2026,
            locked_bindings={"verb": "is", "who": "Cato"},
        )
    )
    assert payload["target_ask"] == "ask/how-old-is"
    assert payload["scenario_mode"] == "missing_evidence"
    assert payload["reference_year"] == 2026

    for ask_id in ("ask/neither-class-member-percentage", "ask/neither-named-group-percentage"):
        generated = endpoint(AskGenerationBody(ask_id=ask_id, scenario_mode="ask_only", seed=2))
        assert generated["target_ask"] == ask_id
        assert " neither " in generated["question"]
        assert (" nor " in generated["question"]) == bool(generated["query"]["second"])
        assert not generated["premises"]

    html = Path("src/rulekit/server/static/index.html").read_text()
    script = Path("src/rulekit/server/static/app.js").read_text()
    for control_id in (
        "generation-ask",
        "generation-ask-mode",
        "generation-ask-seed",
        "generation-ask-next",
        "generation-ask-progress",
        "generation-ask-candidate",
        "generation-ask-reading",
        "generation-ask-verdicts",
        "generation-ask-defects",
        "generation-ask-note",
        "generation-ask-save-review",
    ):
        assert f'id="{control_id}"' in html
    assert '"/api/generation/asks"' in script
    assert '"/api/generation/ask"' in script
    assert 'review_kind: "ask"' in script
    assert "ask_scenario:" in script
    assert "premise_review_ids:" in script
    assert "Validate as reusable premise evidence" in script
    assert 'review_kind: "premise"' in script
    assert "supported_modes" in script
    assert "reference_year: new Date().getFullYear()" in script


def test_ask_request_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        AskGenerationBody.model_validate(
            {"ask_id": "ask/how-old-is", "benchmark_answer": 8}
        )


def test_contextual_ask_generation_contract_requires_an_explicit_strategy() -> None:
    aligned = AskGenerationDef(
        validated_slot_bindings={
            "span": {"identity_field": "per", "value_field": "denominator"}
        },
        validated_source_bindings={"aux": "premise_aux"},
    )
    assert aligned.validated_slot_bindings["span"].identity_field == "per"
    assert aligned.validated_source_bindings == {"aux": "premise_aux"}

    with pytest.raises(ValidationError, match="must be declared together"):
        AskGenerationDef(context_required=True)
    with pytest.raises(ValidationError, match="must be declared together"):
        AskGenerationDef(context_strategy="evidence")
    with pytest.raises(ValidationError, match="at least one evidence rule"):
        AskGenerationDef(
            context_required=True,
            context_strategy="evidence",
        )

    contract = AskGenerationDef(
        context_required=True,
        context_strategy="evidence",
        evidence_rules=[
            {
                "rule": "invented/support",
                "bindings": {"who": "holders.0"},
            }
        ],
    )
    assert contract.evidence_rules[0].bindings == {"who": "holders.0"}


def test_generated_question_preserves_the_missing_part_and_actor(curated):
    story = ("Cato's project had three parts. Cato finished the first part in 30 minutes. "
             "Cato finished the third part in 50 minutes. Cato finished the project in 2 hours. ")
    question = "How many minutes did Cato take to finish the 2nd part of his project?"
    result = solve(story + question, curated.registry)
    assert result.value == 40 and result.deficiencies() == []
    assert not solve(story + question.replace("Cato", "Mira"), curated.registry).answer.committed
    assert not solve(story + question.replace("2nd", "4th"), curated.registry).answer.committed


def test_failed_singles_pairs_and_triples_share_one_search_budget(curated, monkeypatch):
    from types import SimpleNamespace
    from rulekit.generation import ask_generation as gen

    # Every generated sentence is distinct. No combination can commit.
    generated, checks = [], []

    def candidate(*args, **kwargs):
        generated.append(kwargs["rule_id"])
        if len(generated) == 1:
            raise GenerationError("failed before reaching the solver")
        row = {"sentence": f"Fia has {len(generated)} books."}
        return SimpleNamespace(to_json=lambda: row)

    def reject(project, premises, question, **kwargs):
        checks.append((len(premises), kwargs["reference_year"]))

    monkeypatch.setattr(gen, "generate_candidate", candidate)
    monkeypatch.setattr(gen, "_emit_lock_variants", lambda *args: [(1, {})])
    monkeypatch.setattr(gen, "_emit_feature_surface_locks", lambda *args: {})
    monkeypatch.setattr(gen, "_try_solve_text", reject)
    with pytest.raises(GenerationError, match="after 12 deterministic checks") as caught:
        gen.generate_ask_scenario(
            curated, ask_id="ask/how-much-item-cost", seed=2,
            scenario_mode="answerable", max_search_attempts=12, reference_year=2032,
        )
    report, = caught.value.diagnostics
    assert report["used"] == 12 and report["exhausted"]
    assert {entry["stage"] for entry in report["failures"]} == {"solver", "realization"}
    assert len(generated) == 8
    assert checks == [(1, 2032)] * 7 + [(2, 2032)] * 2 + [(3, 2032)] * 2


def test_automatic_frontier_reaches_plans_without_losing_least_reviewed(curated):
    from rulekit.generation.ask_generation import _answerable_frontier

    ordered = sorted(curated.registry.asks, key=lambda ask: bool(
        ask.generation.evidence_plans or ask.generation.evidence_rules or ask.generation.scenario))
    selected = _answerable_frontier(ordered)
    assert selected[0] == ordered[0]
    planned = selected[1].generation
    assert planned.evidence_plans or planned.evidence_rules or planned.scenario
    assert selected[2] == ordered[1]
    assert len(selected) == len({ask.id for ask in selected}) == 8


def test_automatic_search_counts_failed_forms_and_replays_in_scope(curated, monkeypatch):
    from rulekit.generation import ask_generation as gen

    # Use one unsupported open-ended target followed by a declared plan.
    targets = {ask.id: ask for ask in curated.registry.asks}
    open_ask = targets["ask/how-much-item-cost"]
    planned = targets["ask/logic-activity-all-frequency-weekday"]
    monkeypatch.setattr(gen, "_answerable_frontier", lambda ordered, *, planned_ids: [open_ask, planned])
    spent = []

    def fail(*args, budget, **kwargs):
        for _ in range(budget.limit):
            budget.spend()
            spent.append(1)
        raise GenerationError("no evidence")

    monkeypatch.setattr(gen, "_search_answerable_scenario", fail)
    result = gen.generate_ask_scenario(curated, scenario_mode="answerable", seed=42,
                                       reference_year=2027, max_search_attempts=10)
    assert result.target_ask == planned.id
    assert result.minimal and result.answer["committed"]
    assert len(spent) == 5 < result.search_attempts <= 10
    replay = solve(result.text, curated.registry, reference_year=2027)
    assert replay.answer.committed and replay.answer.value == result.answer["value"]


def test_designer_replaces_stale_results_while_generating():
    import shutil
    import subprocess

    if not shutil.which("node"):
        pytest.skip("Designer control test requires Node")
    subprocess.run(["node", Path(__file__).with_name("designer_ask_generation.cjs")], check=True)
