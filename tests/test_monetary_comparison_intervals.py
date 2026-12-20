"""A repeated event supplies a duration for one operand of a comparison."""

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_candidate
from rulekit.kernel.engine import solve
from rulekit.kernel.model import Quantity, Rate, Relation
from rulekit.server.api import _field_json


RULE = "arithmetic/affine-item-relation-clause"
COMPARISON = "Talia spent $5 more than twice the money Mira spent in 3 days."
RATE = "Mira spent 200 cents per day."
ASK = "How much money did Talia spend?"


@pytest.mark.parametrize("verb,base", [("spent", "spend"), ("received", "receive")])
@pytest.mark.parametrize("offset,rate,requested,unit,expected", [
    ("$5", "200 cents", "much money", "dollar", 17),
    ("$5", "200 cents", "many cents", "cent", 1700),
    ("$5", "200 cents", "much money in cents", "cent", 1700),
    ("5 cents", "$2", "many dollars", "dollar", 12.05),
    ("5 cents", "$2", "much money", "cent", 1205),
    ("£5", "£2", "many pounds sterling", "pound sterling", 17),
    ("£5", "£2", "much money", "pound sterling", 17),
    ("$5", "5 cents", "much money", "dollar", 5.30),
])
def test_comparison_keeps_denomination_and_both_sources(
    registry, verb, base, offset, rate, requested, unit, expected,
):
    result = solve(
        f"Mira {verb} {rate} per day. "
        f"Talia {verb} {offset} more than twice the money Mira {verb} in 3 days. "
        f"How {requested} did Talia {base}?", registry,
    )
    assert result.value == pytest.approx(expected), result.answer
    relation, = result.store.by_kind(Relation)
    anchor, = result.store.by_kind(Rate)
    assert relation.standard_span == ("day", 3)
    assert relation.offset_unit == {"5 cents": "cent", "£5": "pound sterling", "$5": "dollar"}[offset]
    step, = result.answer.proof.steps
    assert step.evidence == (relation, anchor)
    assert dict(step.conclusion.fields)["unit"] == unit
    assert not result.store.by_kind(Quantity)


def test_hypothetical_rate_only_supports_the_asked_amount(registry):
    result = solve(COMPARISON + " If Mira spent $2 per day, how much money did Talia spend?", registry)
    assert result.value == 17
    relation, anchor = result.answer.proof.steps[0].evidence
    assert anchor.provenance.assumption and not relation.provenance.assumption
    assert not result.store.by_kind(Quantity)
    assert not solve(f"{COMPARISON} {ASK}", registry).answer.committed


@pytest.mark.parametrize("rate", [
    "Mira spent $2 per week.",
    "Mira received $2 per day.",
    "Mira spent $2.",
    "Mira spent £2 per day.",
    "Mira spent 2 hours per day.",
    "Mira spent $2 per day in the park.",
    "Mira spent $2 per day on Monday.",
    "Mira could spend $2 per day.",
    "Mira spent $2 per day. Mira spent $2 per day.",
    "Mira spent $2 per day. Mira spent $2 per week.",
    "Mira spent $2 per day. Mira spent £2 per day.",
])
def test_incomplete_ambiguous_or_restricted_basis_declines(registry, rate):
    result = solve(f"{COMPARISON} {rate} {ASK}", registry)
    assert not result.answer.committed, result.answer


@pytest.mark.parametrize("question", [
    "How many pounds sterling did Talia spend?",
    "How much money in pounds sterling did Talia spend?",
    "How much time in dollars did Talia spend?",
    "How much money did Talia spend in 3 days?",
    "How much money did Talia spend at the park?",
    "How much money did Talia spend yesterday?",
    "How much money will Talia spend?",
    "How much money does Talia spend?",
    "How much money did Talia receive?",
    "How much money did Mira spend?",
    "How much money does Talia have?",
    "How many dollars did Talia spend per day?",
])
def test_duration_cannot_move_to_the_other_event_or_supply_a_rate(registry, question):
    result = solve(f"{COMPARISON} {RATE} {question}", registry)
    assert not result.answer.committed, result.answer


@pytest.mark.parametrize("action,standard,anchor,support,expected", [
    ("spent", "spends", "spends", "did", 17),
    ("spends", "spent", "spent", "does", 17),
    ("spends", "spends", "spends", "did", None),
    ("spent", "spends", "spent", "did", None),
    ("spent", "spent", "spends", "did", None),
])
def test_each_predicate_has_its_own_tense(registry, action, standard, anchor, support, expected):
    result = solve(
        f"Talia {action} $5 more than twice the money Mira {standard} in 3 days. "
        f"Mira {anchor} $2 per day. How much money {support} Talia spend?", registry,
    )
    assert result.value == expected, result.answer


@pytest.mark.parametrize("who,standard,expected", [
    ("teacher", "students", 17), ("teachers", "students", None), ("teacher", "student", None),
])
def test_participant_number_is_local_to_each_role(registry, who, standard, expected):
    result = solve(
        "The teacher spent $5 more than twice the money the students spent in 3 days. "
        f"The {standard} spent $2 per day. How much money did the {who} spend?", registry,
    )
    assert result.value == expected, result.answer


@pytest.mark.parametrize("amount,expected", [(2, 7), (0, None)])
def test_negative_event_total_is_unsupported(registry, amount, expected):
    text = COMPARISON.replace("more", "less")
    result = solve(f"{text} Mira spent ${amount} per day. {ASK}", registry)
    assert result.value == expected, result.answer


@pytest.mark.parametrize("text,actor,verb,compared,unit,amount", [
    ("Bira sold $70 less than thrice the money the violinist sells in 50 minutes.",
     "violinist", "sell", "bira", "minute", 50),
    ("Cato sold $14 less than triple the money the gardener sells in 20 years.",
     "gardener", "sell", "cato", "year", 20),
    ("Talia sells 2 more than twice the number of boxes Mira sells in 3 days.",
     "mira", "sell", "talia", "day", 3),
])
def test_unanchored_interval_is_deictic_evidence_only(registry, text, actor, verb, compared, unit, amount):
    result = solve(text, registry)
    relation, = result.store.by_kind(Relation)
    hit, = [h for h in result.document.rule_results[0] if relation in h.facts]
    slots = hit.match.slots
    time = _field_json(result)["time"]
    period, = time["periods"]
    assert period == {
        "role": "comparison-standard-duration", "source": relation.provenance.source,
        "sentence": 0, "assumed": False, "event": f"s0:u{slots['echo_verb'].uid}",
        "subject": actor, "relation": verb, "compared": compared, "measure": relation.measure,
        "duration": amount, "unit": unit, "object": slots["echo_span"].surface,
    }
    assert not any(time[k] for k in ("ordered", "events", "before", "labels"))
    assert not result.store.by_kind(Quantity)
    without = solve(text.partition(" in ")[0] + ".", registry)
    assert not _field_json(without)["time"]["periods"]


def test_durations_keep_distinct_sentences_and_assumptions(registry):
    result = solve(COMPARISON + " Mira spent $1 less than twice the money Nora spent in 1 day.", registry)
    first, second = _field_json(result)["time"]["periods"]
    assert (first["subject"], first["duration"], first["sentence"]) == ("mira", 3, 0)
    assert (second["subject"], second["duration"], second["sentence"]) == ("nora", 1, 1)
    assert first["event"] != second["event"]
    hypothetical = solve(f"{RATE} If {COMPARISON[:-1]}, how much money did Talia spend?", registry)
    period, = _field_json(hypothetical)["time"]["periods"]
    assert period["assumed"] and period["sentence"] == 1


def test_standalone_money_generation_uses_ordinary_activities():
    project = load_project(Path(__file__).resolve().parents[1] / "projects" / "curated")
    for seed in (0, 3, 9, 12):
        sample = generate_candidate(project, rule_id=RULE, seed=seed, generation_mode="strict")
        assert sample.clean_reading and sample.target_status == "matched", sample.sentence
        relation, = solve(sample.sentence, project.registry).store.by_kind(Relation)
        assert project.registry.word_in_category(relation.verb, "standalone_currency_predicate")
        assert project.registry.word_in_category(relation.measure, "uncountable_currency_noun")
        assert relation.factor > 1 and relation.offset != 0
