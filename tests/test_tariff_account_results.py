"""Each step of a fixed block and its excess rate can be asked for by name."""
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario
from rulekit.kernel.engine import solve

WAGE = ("Mira earns $300 if she works for 30 hours a week and gets an extra $18 for every hour of overtime. "
        "Mira worked 34 hours last week. ")
QUOTE = ("The gardener charges £200 for 20 hours of work per month. The gardener receives an additional £12 "
         "for every hour of overtime. The gardener worked 25 hours last month. ")


@pytest.fixture(scope="module")
def registry():
    return load_project(Path("projects/curated")).registry


@pytest.mark.parametrize("text,question,value", [
    (WAGE, "What was her total income?", 372),
    (WAGE, "What was her total pay last week?", 372),
    (WAGE, "How much did Mira earn?", 372),
    (WAGE, "How much did she earn during the last week?", 372),
    (WAGE, "How much did Mira receive from overtime last week?", 72),
    (WAGE, "Calculate her overtime pay.", 72),
    (WAGE, "Calculate her overtime income.", 72),
    (WAGE, "How many hours of overtime did Mira work?", 4),
    (WAGE, "How many minutes of overtime did she work last week?", 240),
    (QUOTE, "How much did the gardener earn last month?", 260),
    (QUOTE, "How much did the gardener earn from overtime?", 60),
    (QUOTE, "How many hours of overtime did the gardener work last month?", 5),
])
def test_a_question_selects_one_result(registry, text, question, value):
    assert solve(text + question, registry).value == pytest.approx(value)


@pytest.mark.parametrize("question", [
    "How much did Mira earn last month?",
    "How many hours of overtime did Mira work last month?",
    "How much did Iris earn last week?",
    # One observed week does not state what is earned in general or later.
    "How much does Mira earn?",
    "How much will Mira earn next week?",
    "How much did Mira earn from work?",
])
def test_another_period_person_or_source_declines(registry, question):
    assert not solve(WAGE + question, registry).answer.committed


@pytest.mark.parametrize("question", [
    "How much did Mira earn?", "How much did Mira earn from overtime?", "How many hours of overtime did Mira work?",
])
@pytest.mark.parametrize("old,new", [
    ("34 hours", "29 hours"),
    ("last week.", "last month."),
    ("$18", "£18"),
    ("Mira worked", "Iris worked"),
    ("last week. ", "last week. Mira has $7. "),
])
def test_every_result_requires_the_whole_account(registry, question, old, new):
    text = WAGE.replace(old, new)
    assert text != WAGE
    if old == "$18" and "hours of overtime" in question:
        pytest.skip("the time above the block does not depend on currency")
    assert not solve(text + question, registry).answer.committed


def test_usage_equal_to_the_block_has_no_excess(registry):
    text = WAGE.replace("34 hours", "30 hours")
    assert solve(text + "How many hours of overtime did Mira work?", registry).value == 0
    assert solve(text + "How much did Mira earn from overtime?", registry).value == 0
    assert solve(text + "How much did Mira earn?", registry).value == 300


def test_an_ordinary_wage_question_keeps_its_own_reader(registry):
    text = "Mira earns $9 per hour. Mira worked 4 hours. How much did Mira earn?"
    assert solve(text, registry).value == 36


@pytest.mark.parametrize("seed", range(4))
def test_overtime_pay_is_generated_as_a_noun(seed):
    question = generate_ask_scenario(
        load_project(Path("projects/curated")), ask_id="ask/computed-excess-income", seed=seed).question
    assert question.endswith(("overtime pay.", "overtime income."))
