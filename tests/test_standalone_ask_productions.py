"""A surface match cannot substitute for the selected reader in its document."""

from dataclasses import replace
import re

import pytest
from pydantic import ValidationError

from rulekit.data.project import load_project
from rulekit.data.schemas import AskGenerationDef
from rulekit.generation import GenerationError, generate_ask_scenario, list_ask_availability
from rulekit.kernel.engine import solve
from rulekit.validation.generation_coverage import SEEDS, _question_read

INDEPENDENT = (
    "ask/combined-ordinal-event-count",
    "ask/completed-extent-total",
    "ask/current-sales-value",
    "ask/cyclic-saving-average-tasks",
    "ask/cyclic-saving-average-tasks-funding-goal",
    "ask/equal-pooled-stock-imperative",
    "ask/how-many-active-one-period-span",
    "ask/how-many-active-per-period",
    "ask/how-many-combined-cardinal-pronoun",
    "ask/how-much-combined-cardinal-pronoun",
    "ask/joint-event-count",
    "ask/located-inventory-remainder-imperative",
    "ask/measured-count-total-2-imperative",
    "ask/measured-count-total-2-interrogative",
    "ask/measured-count-total-3-imperative",
    "ask/measured-count-total-3-imperative-elliptical",
    "ask/measured-count-total-3-interrogative",
    "ask/measured-count-total-3-interrogative-elliptical",
    "ask/measured-remainder-how-long-relative",
    "ask/measured-remainder-is-dimension-relative",
    "ask/opening-account-progress-current",
    "ask/opening-account-progress-deictic",
    "ask/opening-account-progress-relative",
    "ask/overlap-removal-total",
    "ask/partitioned-item-expenditure",
    "ask/population-total-periodic-amount",
    "ask/population-total-periodic-amount-rate",
    "ask/population-total-periodic-amount-rate-reference",
    "ask/population-total-periodic-amount-reference",
    "ask/projected-event-total",
    "ask/relative-window-event-total",
    "ask/remaining-holder-measured-share",
    "ask/remaining-holder-measured-share-units",
    "ask/stated-activity-duration-per-period",
    "ask/total-completed-content-extent",
    "ask/what-average-combined",
    "ask/what-average-combined-contracted",
    "ask/what-total-combined",
    "ask/what-total-combined-contracted",
    "ask/where-joint-event",
)
# Quantities in source order. Compute independently of the solver and its proof.
CONTEXT = {
    "ask/collection-member-count": lambda n: (n[0] + n[1] - n[2]) / 2,
    "ask/opening-account-stock-current": lambda n: n[3] + n[2] - n[0] * n[1],
    "ask/population-total-periodic-money": lambda n: n[0] * (n[1] + n[2]) / 2,
    "ask/population-total-periodic-money-interval": lambda n: n[0] * (n[1] + n[2]) / 2,
    "ask/population-total-periodic-money-interval-reference": lambda n: n[0] * (n[1] + n[2]) / 2,
    "ask/population-total-periodic-money-reference": lambda n: n[0] * (n[1] + n[2]) / 2,
    "ask/projected-nominal-measurement-at-event": lambda n: n[0] - n[1] * n[2],
    "ask/relative-window-event-total-past": lambda n: 3 * n[0],
    "ask/remaining-holder-holder_terminal_order-have": lambda n: n[2] - (n[0] - 1) * n[1],
    "ask/remaining-holder-holder_terminal_order-location": lambda n: n[2] - (n[0] - 1) * n[1],
    "ask/remaining-holder-qualified-ordinal-have": lambda n: n[2] - (n[0] - 1) * n[1],
    "ask/remaining-holder-qualified-ordinal-location": lambda n: n[2] - (n[0] - 1) * n[1],
    "ask/scoped-rate-total-count": lambda n: n[0] * n[2] * (1 + (1 + n[1] / 100) / 2),
    "ask/scoped-rate-total-money": lambda n: n[0] * n[2] * (1 + (1 - n[1] / 100) / 2),
    "ask/stated-activity-rate": lambda n: n[0],
    "ask/what-is-the-difference-pronoun": lambda n: abs(n[1] - n[0]),
}


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


@pytest.mark.parametrize("target", INDEPENDENT)
def test_independent_question_keeps_exact_form_query_and_grammar(project, target):
    for seed in SEEDS:
        case = generate_ask_scenario(project, ask_id=target, seed=seed)
        result, retained = _question_read(project, case)
        assert retained and not result.deficiencies(), case.text
        assert not result.premises and not result.facts() and not result.answer.committed
        assert case.question_status == dict(reader=target, unresolved_references=[], answered=False)
        if "owner" in case.query:
            assert case.query["owner"] == case.query["entity"]


@pytest.mark.parametrize("target", CONTEXT)
def test_linked_questions_need_their_real_antecedents_or_typed_evidence(project, target):
    entry = next(i for i in list_ask_availability(project) if i.id == target)
    assert not entry.supported and "answerable" in entry.supported_modes
    for mode in ("ask_only", "missing_evidence"):
        with pytest.raises(GenerationError):
            generate_ask_scenario(project, ask_id=target, scenario_mode=mode, seed=17)
    for seed in SEEDS:
        case = generate_ask_scenario(project, ask_id=target, scenario_mode="answerable", seed=seed)
        result, retained = _question_read(project, case)
        assert retained and not result.deficiencies() and case.minimal
        assert case.premises and all(row["facts"] for row in case.premises)
        assert case.question_status == dict(reader=target, unresolved_references=[], answered=True)
        quantities = [int(v) for row in case.premises for v in re.findall(r"\b\d+\b", row["sentence"])]
        assert result.value == pytest.approx(CONTEXT[target](quantities))
        bare = solve(case.question, project.registry)
        assert not bare.answer.committed
        assert bare.question_status()["reader"] != target or bare.question_status()["unresolved_references"]


def test_syntax_only_recognition_requires_one_complete_unopposed_reading(project):
    reg = project.registry
    question = "What is the total number of grams of sugar and grams of flour?"
    alone = solve(question, reg)
    assert alone.question_status()["reader"] == "ask/measured-count-total-2-interrogative"
    assert not alone.deficiencies() and not alone.answer.committed
    assert "supporting story evidence" in alone.answer.reason
    story = "Dena requires 4 grams of sugar and 3 grams of flour. "
    assert solve(story + question, reg).value == 7
    for text in ("Dena has 7 books. " + question, question[:-1] + " in Paris?"):
        r = solve(text, reg)
        assert not r.answer.committed and r.question_status()["reader"] != alone.question_status()["reader"]
    overlap = solve("How many apples did Cato collect?", reg)
    assert overlap.question_status()["reader"] == "ask/how-many-entity"

    # Two equally complete readings awaiting evidence cannot be selected by
    # declaration order, even when they would use the same consumer.
    original = next(ask for ask in reg.asks if ask.id == alone.question_status()["reader"])
    competitor = original.model_copy(update={"id": "ask/competing-measurements"})
    ambiguous = replace(reg, asks=(*reg.asks, competitor), fingerprint=reg.fingerprint + "-competing")
    result = solve(question, ambiguous)
    assert result.question_status()["reader"] is None and not result.answer.committed


def test_context_cannot_transfer_a_comparison_or_forecast(project):
    reg = project.registry
    for target, old, new in (
        ("ask/collection-member-count", "more", "fewer"),
        ("ask/projected-nominal-measurement-at-event", "weeks", "days"),
    ):
        case = generate_ask_scenario(project, ask_id=target, scenario_mode="answerable", seed=17)
        changed = case.text.replace(old, new)
        assert changed != case.text
        assert solve(changed, reg).value != case.answer["value"]
    roster = "Dena has 4 books. John has 8 books. "
    q = "What is the difference in the number of books they have?"
    assert solve(roster + q, reg).value == 4
    assert not solve(roster + "Cato has 12 books. " + q, reg).answer.committed


def test_standalone_production_cannot_supply_context_or_unsafe_text():
    with pytest.raises(ValidationError, match="one production"):
        AskGenerationDef(standalone={"question": {}}, context_required=True, context_strategy="evidence")
    with pytest.raises(ValidationError, match="nonempty phrases"):
        AskGenerationDef(standalone={"question": {"who": "Dena? Cato"}})
    with pytest.raises(ValidationError, match="same roles"):
        AskGenerationDef(standalone={"variants": [[{"who": "Dena"}, {"actor": "Cato"}]], "question": {}})
