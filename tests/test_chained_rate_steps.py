"""Single rate steps answer on their own and chain into longer accounts."""
import ast
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario, generate_candidate
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/curated"))


def answer(project, text):
    return solve(text, project.registry).answer


def assert_declines(project, text):
    result = answer(project, text)
    assert not result.committed, (text, result)


# A stated total over an interval supplies the rate for one of its periods.

@pytest.mark.parametrize("text,value", [
    ("Aven rakes 24 lawns in 6 weeks. How many lawns does Aven rake per week?", 4),
    ("Mira ran 35 miles in 5 days. How many miles did Mira run per day?", 7),
    ("Lena reads 48 pages in 3 hours. How many pages does Lena read per hour?", 16),
])
def test_a_counted_interval_answers_for_one_period(project, text, value):
    assert answer(project, text).value == pytest.approx(value)


@pytest.mark.parametrize("text", [
    "Mira did not run 35 miles in 5 days. How many miles did Mira run per day?",
    "Mira never runs 35 miles in 5 days. How many miles does Mira run per day?",
    "Mira might run 35 miles in 5 days. How many miles does Mira run per day?",
    "Mira ran about 35 miles in 5 days. How many miles did Mira run per day?",
    "Mira ran 35 miles in 5 days in Rome. How many miles did Mira run per day?",
    "Mira ran 35 miles in 5 days. How many miles did Mira run per week?",
    "Mira ran 35 miles in 5 days. How many miles did Aven run per day?",
    "Mira ran 35 miles in 5 days. How many pages did Mira read per day?",
])
def test_an_interval_rate_keeps_its_polarity_condition_and_period(project, text):
    assert_declines(project, text)


# A recurring cost answers only for its own purpose.

@pytest.mark.parametrize("text,value", [
    ("Aven spends $40 per week on fuel. How much does Aven spend on fuel in 5 weeks?", 200),
    ("Mira spends $30 per month on clothes. How much does Mira spend on clothes in 2 years?", 720),
    ("Mira spends $30 per month on tennis supplies. How much does Mira spend on tennis supplies in 4 months?", 120),
])
def test_a_recurring_purpose_cost_spans_the_requested_periods(project, text, value):
    assert answer(project, text).value == pytest.approx(value)


@pytest.mark.parametrize("text", [
    "Aven spends $40 per week on fuel. How much does Aven spend on clothes in 5 weeks?",
    "Aven spends $40 per week on fuel. How much does Aven spend in 5 weeks?",
    "Aven spends $40 per week on fuel. How much does Mira spend on fuel in 5 weeks?",
    "Aven does not spend $40 per week on fuel. How much does Aven spend on fuel in 5 weeks?",
    "Aven spends $40 per month on tennis supplies. How much does Aven spend on supplies in 5 months?",
    "Aven spends $40 per month on fuel only during his three-month season. "
    "How much does Aven spend on fuel in 6 months?",
])
def test_a_purpose_cost_is_not_borrowed_or_unscoped(project, text):
    assert_declines(project, text)


# A money goal and a price per unit establish the required work.

@pytest.mark.parametrize("text,value", [
    ("Aven charges $8 for each car. Aven wants to save $96. How many cars does Aven need to wash?", 12),
    ("Aven wants to save $96. He charges $8 for each car. How many cars must he wash?", 12),
    ("Aven charges $8 to wash a car. Aven wants to save $96. How many cars does Aven need to wash?", 12),
    ("Mira earns $15 per hour. Mira wants to earn $120. How many hours does Mira need to work?", 8),
    ("Mira earns $15 per hour. Mira needs $120. How many hours must Mira work?", 8),
    ("Mira earns $30 in 2 hours. Mira wants to earn $120. How many hours does Mira need to work?", 8),
])
def test_a_money_goal_and_price_give_the_required_work(project, text, value):
    assert answer(project, text).value == pytest.approx(value)


GOAL = "Aven charges $8 for each car. Aven wants to save $96. How many cars does Aven need to wash?"


@pytest.mark.parametrize("before,after", [
    ("Aven charges", "Mira charges"),
    ("Aven charges", "Aven does not charge"),
    ("Aven charges", "Aven might charge"),
    ("each car", "each lawn"),
    ("each car", "each red car"),
    ("$8", "$0"),
    ("$8", "€8"),
    ("$96", "$97"),
    ("wants to save", "does not want to save"),
    ("wants to save", "wants to spend"),
    ("$96.", "$96 by Friday."),
    ("$96.", "$96 each month."),
    ("$96.", "$96. Aven has $20."),
    ("$96.", "$96. Aven washed 2 cars."),
    ("$96.", "$96. Aven charges $5 for each lawn."),
    ("$96.", "$96. Aven wants to save $40."),
    ("does Aven need", "does Mira need"),
    # A price for each car does not say that buying or breaking one is paid.
    ("to wash", "to buy"),
    ("to wash", "to break"),
    ("to wash", "to mow"),
])
def test_required_work_declines_when_goal_and_price_do_not_close(project, before, after):
    assert before in GOAL
    assert_declines(project, GOAL.replace(before, after))


@pytest.mark.parametrize("activity", ["sleep", "rest", "buy"])
def test_an_hourly_wage_pays_only_for_work(project, activity):
    assert_declines(project, "Mira earns $15 per hour. Mira wants to earn $120. "
                             f"How many hours does Mira need to {activity}?")


# The same steps chain, in any order the facts are stated.

SEASON = ("Dena spends $60 per month on tennis supplies. ", "Her season is 3 months long. ",
          "She wants to save during the remaining months by washing cars. ")
QUESTION = "How many jobs does Dena need to average per month to save for her supplies?"


@pytest.mark.parametrize("text", [
    "".join(SEASON) + "She charges $5 for each. " + QUESTION,
    "".join(SEASON) + "She charges $5 for each car. " + QUESTION,
    "Dena charges $5 for each car. " + "".join(SEASON) + QUESTION,
])
def test_a_seasonal_cost_chains_the_same_steps_in_any_order(project, text):
    result = answer(project, text)
    assert result.value == pytest.approx(4), result
    assert [a.id for a in result.assumptions] == ["activity-enclosing-cycle"]


@pytest.mark.parametrize("text", [
    "She charges $5 for each. " + "".join(SEASON) + QUESTION,
    "Dena charges $5 for each lawn. " + "".join(SEASON) + QUESTION,
    "Cato charges $5 for each car. " + "".join(SEASON) + QUESTION,
    "Dena charges $5 for each car. Dena wants to save $90. " + "".join(SEASON) + QUESTION,
])
def test_a_chain_does_not_borrow_an_unrelated_price_or_goal(project, text):
    assert_declines(project, text)


def test_new_readers_generate_clean_examples(project):
    candidate = generate_candidate(project, rule_id="arithmetic/unit-tariff", seed=1423)
    assert candidate.target_status == "matched"
    assert candidate.clean_reading and not candidate.grammar_deficiencies


@pytest.mark.parametrize("ask_id", ["ask/required-work-units", "ask/how-much-purpose-rate-span"])
@pytest.mark.parametrize("seed", [17, 29, 43])
def test_new_questions_generate_answerable_scenarios(project, ask_id, seed):
    candidate = generate_ask_scenario(project, ask_id=ask_id, seed=seed, scenario_mode="answerable")
    assert candidate.answer["kind"] == "number"
    assert all(premise["clean_reading"] for premise in candidate.premises)


# Every way a step can decline is reached from ordinary text. The guard scan in
# test_consumer_golden_master cannot see reasons raised as a StepError.

def season(before="", after="", source=None):
    text = source or "".join(SEASON) + "She charges $5 for each. " + QUESTION
    assert before in text
    return text.replace(before, after)


BASEBALL = "She wants to use the months she is not playing baseball to save by mowing lawns. "
FUEL = QUESTION.replace("supplies", "fuel")

STEP_DECLINES = {
    "one recurring cost is required": season(SEASON[0]),
    "one active period with a stated duration is required": season(SEASON[1]),
    "one plan to save outside the active period is required": season(SEASON[2]),
    "one uniform price per unit of work is required": season("She charges $5 for each. "),
    "one stated money goal is required": GOAL.replace("$96.", "$96. Mira wants to save $50."),
    "the recurring cost needs one stated purpose": season(
        "Her season", "Dena spends $20 per month on fuel. Her season"),
    "the recurring cost has a different purpose": season("her supplies?", "her fuel?"),
    "the recurring cost must be positive": season("$60", "$0"),
    "the cost, period and plan must belong to one participant": season("does Dena", "does Cato"),
    "the cost period and its extent need compatible units": season("3 months", "90 days"),
    "the active period must have a positive duration": season("3 months", "0 months"),
    "the active period must leave a positive compatible saving window": season("3 months", "12 months"),
    "the activity period needs an explicit declared enclosing cycle": season("3 months", "12 weeks").replace(
        "$60 per month", "$60 per week"),
    "the requested average period must match the saving window": season("average per month", "average per week"),
    "the offered activities must be part of the saving plan": season(
        "months by washing cars.", "months. She washes cars."),
    "the expense must explicitly name the same owned active period":
        "During her baseball season, Dena spends $60 per month on fuel. Her tennis season is 3 months long. "
        + SEASON[2] + "She charges $5 for each. " + FUEL,
    "the expense period and saving activity must agree":
        "During her baseball season, Dena spends $60 per month on fuel. Her baseball season is 3 months long. "
        + BASEBALL.replace("baseball", "tennis") + "She charges $5 for each. " + FUEL,
    "the expense and saving plan name different activities": season(SEASON[2], BASEBALL),
    "a named activity does not establish when an unrelated recurring expense is incurred":
        "Dena spends $60 per month on fuel. " + SEASON[1] + BASEBALL + "She charges $5 for each. " + FUEL,
    "a price for each needs the activities it covers": GOAL.replace("each car", "each"),
    "the price must cover the requested unit of work": GOAL.replace("each car", "each lawn"),
    "the price must cover every offered activity": season("for each.", "for each lawn."),
    "the price per unit of work must be positive": GOAL.replace("$8", "$0"),
    "the amount and the price need the same currency": GOAL.replace("$8", "€8"),
    "the same participant must be paid for the work": GOAL.replace("Aven charges", "Mira charges"),
    "the offered activities must belong to one participant": GOAL.replace("$96.", "$96. Mira washes cars."),
    "the goal must be money this participant intends to gather": GOAL.replace("does Aven", "does Mira"),
    "the goal must be a positive amount": GOAL.replace("$96", "$0"),
    "the target is not reached by a whole number of paid units": GOAL.replace("$96", "$97"),
    "an additional stated fact is outside the target and its paid work": GOAL.replace("$96.", "$96. Aven has $20."),
    "every cost, activity and saving condition must be represented": GOAL.replace("$96.", "$96 by Friday."),
}


@pytest.mark.parametrize("reason,text", STEP_DECLINES.items())
def test_each_step_decline_is_reached_from_text(project, reason, text):
    result = answer(project, text)
    assert (result.kind, result.reason) == ("decline", reason)


def test_every_step_decline_has_a_probe():
    kernel = Path("src/rulekit/kernel")
    declared = {
        node.args[-1].value
        for source in (kernel / "rate_steps.py", kernel / "consumers" / "required_work.py")
        for node in ast.walk(ast.parse(source.read_text()))
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("StepError", "only", "positive")
        and isinstance(node.args[-1], ast.Constant)
    }
    assert declared == set(STEP_DECLINES)
