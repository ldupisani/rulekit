"""Generated evidence must support the selected reading in its own discourse."""

from math import ceil, prod
import re

import pytest

from rulekit.generation import GenerationError, generate_ask_scenario
from rulekit.generation.ask_generation import (
    _minimal_committed_premises, _query_identity_values,
)
from rulekit.generation.ask_verification import AskVerification, verify_ask
from rulekit.validation.generation_coverage import SEEDS

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def curated():
    return load_project("projects/curated")


@pytest.mark.parametrize("first, second", [
    ("teacher", "teachers"), ("teachers", "teacher"), ("teacher", "teacher"),
    ("teachers", "teachers"),
])
def test_measured_balance_requires_same_actor_number(curated, first, second):
    result = solve(f"The {first} had 14 meters of rope. The {second} cut 12 meters of rope "
                   "for a repair. What total length of rope remained in the end?", curated.registry)
    assert result.value == (2 if first == second else None)


@pytest.mark.parametrize("actor, expected", [("teacher", 16), ("teachers", None), ("student", None)])
def test_screener_identity_includes_number(curated, actor, expected):
    result = solve("The teacher was checking ID to get into the show. "
                   f"The {actor} rejected half of 16 students from Mary and one third of "
                   "12 students from Iris. How many students got into the show?", curated.registry)
    assert result.value == expected


@pytest.mark.parametrize("property_word, expected", [("taller", 4), ("wider", None), ("farther", None)])
def test_unit_does_not_select_dimension(curated, property_word, expected):
    result = solve("Mira is 64 inches tall. Nora is 60 inches tall. "
                   f"How much {property_word} is Mira than Nora in inches?", curated.registry)
    assert result.value == expected


# Calculate from the numbers printed in the invented document. The check
# never consults the plan's variables, a generated answer, or the ledger.
# Each contrast changes one claim in the question or an indexed premise.
CASES = {
    "ask/admitted-group-count": (
        lambda n, text: n[0] / 2 + 2 * n[1] / 3,
        -1, r"the (show|event)\?", "the concert?",
    ),
    "ask/attendance-from-occupied-capacity": (
        lambda n, text: n[0] * (1.5 if "quarter" in text else 1),
        -1, r"the meeting", "the concert",
    ),
    "ask/basket-discount-savings": (
        lambda n, text: (n[0] - n[1]) * n[3] + n[2] * n[4],
        -1, r"will \w+", "will Iris",
    ),
    "ask/budget-purpose-amount": (
        lambda n, text: n[0],
        -1, r"on (food|clothing|transport|entertainment|accommodation|rent|tuition)\?", "on books?",
    ),
    "ask/complete-process-duration": (
        lambda n, text: n[2] / n[1] + (n[0] - n[2]) / n[3],
        -1, r"fill", "download",
    ),
    "ask/composite-output-counted-duration-with-extent": (
        lambda n, text: n[1] * n[2] / n[0] * (60 if "minutes" in text else 1),
        -1, r"take \w+", "take Iris",
    ),
    "ask/composite-output-duration": (
        lambda n, text: n[1] * n[2] / n[0],
        -1, r"take \w+", "take Iris",
    ),
    "ask/discarded-batch-with-stated-reason": (
        lambda n, text: n[0] * n[1] / 100,
        -1, r"first", "third",
    ),
    "ask/equal-resource-allocation-money": (
        lambda n, text: (n[0] - n[1]) / n[2],
        -1, r"account", "student",
    ),
    "ask/owned-exchanged-money-value": (
        lambda n, text: n[0] * 5 * (0.05 + n[1] / 100 * (n[2] - 0.05)),
        -1, r"(his|her|\w+'s) money", "my money",
    ),
    "ask/how-long-is-total-dimension": (
        lambda n, text: sum(n),
        1, r"(minutes|hours)\.$", "books.",
    ),
    "ask/how-many-combined-named-partitive": (
        lambda n, text: sum(n),
        -1, r"and \w+", "and Iris",
    ),
    "ask/how-many-combined-partitive-in-all": (
        lambda n, text: sum(n),
        -1, r"wool", "rice",
    ),
    "ask/how-many-left-entityless-partitive": (
        lambda n, text: n[0] - n[1],
        -1, r"wool", "rice",
    ),
    "ask/how-much-combined-in-all": (
        lambda n, text: sum(n),
        -1, r"money", "milk",
    ),
    "ask/how-much-combined-named-in-all": (
        lambda n, text: sum(n),
        -1, r"and \w+", "and Iris",
    ),
    "ask/how-much-dimension-comparative-than-unit": (
        lambda n, text: n[0] - n[1],
        -1, r"taller", "wider",
    ),
    "ask/how-much-rate-span": (
        lambda n, text: prod(n),
        -1, r"does \w+", "does Iris",
    ),
    "ask/joint-calendar-savings": (
        lambda n, text: sum(n) * 365 / 2,
        0, r" for a trip", "",
    ),
    "ask/measured-remainder-total-length": (
        lambda n, text: n[0] - n[1] - n[2],
        -1, r"wire|rope", "ribbon",
    ),
    "ask/media-consumption-duration": (
        lambda n, text: (n[0] + 2 * n[1]) * n[2],
        -1, r"watch", "read",
    ),
    "ask/stated-equal-bill-person": (
        lambda n, text: n[0] * n[1] / (n[2] + n[3]),
        -1, r"players", "teams",
    ),
    "ask/opening-account-stock-relative": (
        lambda n, text: n[3] - n[0] * n[1] + n[2],
        -1, r"week", "month",
    ),
    "ask/overlap-removal-total": (
        lambda n, text: n[1] + n[2] - n[3],
        1, r", and \d+ are both", "",
    ),
    "ask/owner-inventory-remainder-anaphoric": (
        lambda n, text: n[0] + n[1] - n[2],
        -1, r"balls|marbles", "books",
    ),
    "ask/path-distance-unit-after-numeric": (
        lambda n, text: n[2] * 1000 - n[1],
        -1, r"2nd", "4th",
    ),
    "ask/path-distance-unit-after-numeric-reference": (
        lambda n, text: n[2] * 1000 - n[1],
        -1, r"2nd", "4th",
    ),
    "ask/path-distance-unit-after-word-reference": (
        lambda n, text: n[2] * 1000 - n[1],
        -1, r"second", "fourth",
    ),
    "ask/physics-quantity-change": (
        lambda n, text: n[0] / n[1],
        -1, r"kelvin", "meters",
    ),
    "ask/physics-quantity-imperative": (
        lambda n, text: n[0] / n[1],
        -1, r"seconds", "kilograms",
    ),
    "ask/process-part-remainder-how-long": (
        lambda n, text: n[2] * 60 - n[0] - n[1],
        -1, r"did \w+", "did Iris",
    ),
    "ask/projected-dimension": (
        lambda n, text: n[0] + n[1] * n[2],
        -1, r"(his|her) height", "my height",
    ),
    "ask/remaining-holder-holder_terminal_order-location": (
        lambda n, text: n[2] - (n[0] - 1) * n[1],
        -1, r"apples|oranges", "pears",
    ),
    "ask/remaining-measured-container-amount": (
        lambda n, text: n[0] - n[1] - n[2],
        -1, r"milk|water", "juice",
    ),
    "ask/scheduled-activity-duration-enclosing-period-nominal": (
        lambda n, text: prod(n),
        -1, r"7 days", "10 days",
    ),
    "ask/sufficient-processing-batches": (
        lambda n, text: ceil(prod(n[:-1]) / n[-1]),
        2, r".*", "",
    ),
    "ask/threshold-population-count-strict": (
        lambda n, text: n[0] * n[2] / 100,
        -1, r"[BC]\?", "D?",
    ),
    "ask/total-number-passive-per-period": (
        lambda n, text: prod(n),
        -1, r"apricots|berries", "apples",
    ),
    "ask/what-is-the-cost-of-quantity": (
        lambda n, text: n[1] * n[2] / n[0],
        -1, r"kites|pencils", "books",
    ),
}

ASSUMPTIONS = {
    "ask/admitted-group-count": ['screening-complement'],
    "ask/attendance-from-occupied-capacity": ['occupied-places-belong-to-group'],
    "ask/budget-purpose-amount": ["expenditure-classification"],
    "ask/joint-calendar-savings": ['annual-daily-earnings'],
    "ask/opening-account-stock-relative": ['constant-stated-output-rate'],
    "ask/owner-inventory-remainder-anaphoric": ['continuing-inventory-holder'],
    "ask/sufficient-processing-batches": ['distinct-supply-per-period'],
    "ask/total-number-passive-per-period": ['closed-quota-chain'],
    "ask/what-is-the-cost-of-quantity": ['complete-purchase-list', 'uniform-lot-price'],
}


@pytest.mark.parametrize("target", CASES)
def test_automatic_evidence_is_scoped_and_independently_answerable(curated, target):
    calculate, index, pattern, replacement = CASES[target]
    values = set()
    for seed in SEEDS:
        example = generate_ask_scenario(
            curated, ask_id=target, scenario_mode="answerable", seed=seed, reference_year=2026,
        )
        assert example.minimal and 0 < example.search_attempts <= 48
        assert all(p["facts"] and p["scenario_context"] for p in example.premises)
        numbers = list(map(int, re.findall(r"\b\d+\b", example.text)))
        expected = calculate(numbers, example.text)
        values.add(expected)
        assert example.answer["value"] == pytest.approx(expected)
        result = solve(example.text, curated.registry, retain_ask=True, reference_year=2026)
        ask, query, _ = result.matched_ask(curated.registry)
        assert ask.id == target and query == example.query
        assert [a.id for a in result.answer.assumptions] == ASSUMPTIONS.get(target, [])
        statements = [p["sentence"] for p in example.premises] + [example.question]
        assert example.text == " ".join(statements)
        statements[index], count = re.subn(pattern, replacement, statements[index], count=1)
        assert count == 1
        controls = [" ".join(filter(None, statements))]
        if example.premises:
            controls.append(example.question)
        elif target == "ask/physics-quantity-imperative":
            clause, = result.question_frame.clauses
            assert clause.reader == "physics/stated-motion-interval"
            assert result.assumptions and all(result.question_frame.owns(f.provenance) for f in result.facts())
        else:
            assert not result.premises and not result.facts()
        check = AskVerification(kind="synthetic", source="independent generated arithmetic",
                                expected=expected, declines=controls)
        alternate = verify_ask(curated.registry, result, example.to_json(), check)
        assert alternate is None
    assert len(values) > 1


def test_scenario_bindings_budget_and_missing_values(curated):
    assert _query_identity_values({"owner": "", "actors": [], "level": 0}) == {"level": ("0",)}
    options = dict(ask_id="ask/how-much-combined-named-in-all", scenario_mode="answerable", seed=17)
    with pytest.raises(GenerationError, match="budget"):
        generate_ask_scenario(curated, **options, max_search_attempts=1)
    with pytest.raises(GenerationError, match="locked"):
        generate_ask_scenario(curated, **options, locked_bindings={"item": "cash"})
    c = generate_ask_scenario(curated, **options, locked_bindings={"a": "Iris"})
    assert c.premises[0]["sentence"].startswith("Iris ")
    assert c.target_bindings["a"] == "Iris"


@pytest.mark.parametrize("target", [
    "ask/owner-inventory-remainder-anaphoric",
    "ask/opening-account-stock-relative",
    "ask/measured-remainder-total-length",
    "ask/remaining-measured-container-amount",
    "ask/how-many-left-entityless-partitive",
])
def test_a_changed_commitment_cannot_shorten_the_scenario(curated, target):
    c = generate_ask_scenario(curated, ask_id=target, scenario_mode="answerable", seed=17)
    rows, result, _ = _minimal_committed_premises(curated, list(c.premises), c.question)
    assert rows == list(c.premises)
    assert result.matched_ask(curated.registry)[0].id == target
    assert result.value == c.answer["value"]


@pytest.mark.parametrize("axis, expected", [("long", 2300), ("wide", None)])
def test_mixed_fold_and_pattern_comparison_uses_the_observed_axis(curated, axis, expected):
    text = (f"Oak Road goes through several towns and is 3 kilometers {axis}. "
            "Pine Road is 700 meters long. How many meters longer is Oak Road than Pine Road?")
    assert solve(text, curated.registry).value == expected


def test_plans_reject_unscoped_and_untyped_constructions():
    from pydantic import ValidationError
    from rulekit.data.schemas import ScenarioPlan

    with pytest.raises(ValidationError, match="fact kinds"):
        ScenarioPlan(question={}, steps=[{"fold": ["@actor", "works"]}])
    with pytest.raises(ValidationError, match="separate tokens"):
        ScenarioPlan(question={}, operands=["the entire document @measure"])
    with pytest.raises(ValidationError, match="same roles"):
        ScenarioPlan(question={}, operands=["@a"], variants=[[{"a": "one"}, {"b": "two"}]])
    with pytest.raises(ValidationError, match="preceding production"):
        ScenarioPlan(question={}, steps=[{"rule": "example", "continuation": True}])


def test_fold_review_retests_in_its_document_only(curated, tmp_path):
    from dataclasses import replace
    from rulekit.generation.review_workflow import retest_saved_review
    from rulekit.generation.reviews import append_review, validated_premise_candidates
    from rulekit.generation.workbench import build_review_record_from_candidate

    c = generate_ask_scenario(curated, ask_id="ask/how-much-rate-span",
                              scenario_mode="answerable", seed=17)
    record = build_review_record_from_candidate(c.to_json(), verdict="unclear")
    project = replace(curated, root=tmp_path)
    saved = append_review(project, record)
    assert saved["ask_scenario"]["premise_rules"] == ["fold"]
    assert not retest_saved_review(project, saved["id"])["validation_blockers"]
    assert not validated_premise_candidates(project)


def test_owner_link_requires_a_bound_premise_participant(curated):
    from dataclasses import replace
    from rulekit.data.registry import CompileError, compile_registry

    # Mutate a copy. The normal plan links this possession to step zero.
    packs = list(curated.packs)
    for i, pack in enumerate(packs):
        for j, doc in enumerate(pack.rules):
            if any(a.generation.scenario and a.generation.scenario.owner_links for a in doc.asks):
                packs[i] = replace(pack, rules=list(pack.rules))
                copy = packs[i].rules[j] = doc.model_copy(deep=True)
                plan = next(a.generation.scenario for a in copy.asks
                            if a.generation.scenario and a.generation.scenario.owner_links)
                plan.owner_links[next(iter(plan.owner_links))] = (len(plan.steps), "unbound")
                with pytest.raises(CompileError, match="scenario owner link"):
                    compile_registry(packs)
                return
    pytest.fail("missing a compiled ownership example")


def test_generated_spending_has_product_evidence_and_survives_only_independent_distractors(curated):
    from rulekit.kernel.model import Expenditure

    headings = set()
    for seed in range(1, 33):
        scenario = generate_ask_scenario(
            curated, ask_id="ask/budget-purpose-amount", scenario_mode="answerable", seed=seed,
            reference_year=2026,
        )
        assert scenario.minimal and scenario.search_attempts == 1
        heading = scenario.query["purpose"]
        headings.add(heading)
        result = solve(scenario.text, curated.registry)
        row, = result.store.by_kind(Expenditure)
        assert row.basis == "payment" and result.value == row.value
        assert result.answer.assumptions[0].scope.sources[0].item == row.item
        assert not solve(scenario.question, curated.registry).answer.committed
        # Keep these contrasts outside the removal-minimal generated document.
        extra = "Nora bought a hat." if row.entity != "nora" else "Mira bought a hat."
        story = scenario.premises[0]["sentence"]
        assert solve(f"{story} {extra} {scenario.question}", curated.registry).value == row.value
        unresolved = f"{row.entity.capitalize()} bought a ticket for $3."
        assert not solve(f"{story} {unresolved} {scenario.question}", curated.registry).answer.committed
    assert headings == set(curated.registry.category_members["spending_purpose"])
