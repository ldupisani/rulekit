"""Phase 6 (GSM8K 201–300): Periodic activity schedules, multi-stage mastery
schedules, remaining-rate quotas, vehicle fuel deficits, constant-vs-max speed
distances, venue workout schedules, time-bounded production stock remainders,
periodic service bills, device-setting frequency totals, and multi-occasion
packaged consumption.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import (
    generate_ask_scenario,
    generate_candidate,
    list_ask_availability,
    list_rule_availability,
)
from rulekit.kernel.engine import solve

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def project():
    return load_project(REPO / "projects/curated")


@pytest.mark.parametrize(
    "text,expected",
    [
        # Periodic frequency × session duration -> annual total
        (
            "Bram volunteers at a shelter twice a month for 4 hours at a time. "
            "How many minutes does he volunteer per year?",
            5760.0,
        ),
        (
            "Maren practices at a gym twice a week for 2 hours at a time. "
            "How many hours does she practice per year?",
            208.0,
        ),
        # Age span + mastery duration goal + weekday/vacation schedule
        (
            "Toby just turned 10 and started playing the guitar. "
            "His friend Maren told him about the 3920-hour rule which says, "
            "after 3920 hours of practice, you become an expert or master in your field. "
            "If Toby wants to become a guitar expert before he is 20, "
            "how many hours a day will he need to practice if he practices every day, "
            "Tuesday – Friday, and takes three weeks off for vacation each year?",
            2.0,
        ),
        # Target age <= current age declines safely
        (
            "Toby just turned 20 and started playing the guitar. "
            "His friend Maren told him about the 3920-hour rule which says, "
            "after 3920 hours of practice, you become an expert or master in your field. "
            "If Toby wants to become a guitar expert before he is 18, "
            "how many hours a day will he need to practice if he practices every day, "
            "Tuesday – Friday, and takes three weeks off for vacation each year?",
            None,
        ),
        # Record quota + halfway progress -> remaining rate
        (
            "Maren has decided to try and match Owen Reed's record of eating 60 burgers in 10 minutes. "
            "Halfway through the time Maren has eaten 25 burgers. "
            "How many burgers will she have to eat per minute to at least tie Owen Reed's record?",
            7.0,
        ),
        # Assignment obligation + completed count + remaining duration
        (
            "Sora had to read 240 pages for science class. "
            "She read 60 pages over the weekend and has 6 days left to finish her reading. "
            "How many pages will she need to read each day for 6 days to complete her assignment?",
            30.0,
        ),
        # Horizon disagreement declines safely
        (
            "Sora had to read 240 pages for science class. "
            "She read 60 pages over the weekend and has 6 days left to finish her reading. "
            "How many pages will she need to read each day for 4 days to complete her assignment?",
            None,
        ),
        # Vehicle fuel rate (owned directly -> unconditional) + round-trip vs one-way
        (
            "Bram's van uses 10 gallons of fuel to travel 200 miles. "
            "Bram's van has 5 gallons in it. "
            "How many more gallons of fuel does he need to travel 300 miles, back and forth?",
            25.0,
        ),
        (
            "Bram's van uses 10 gallons of fuel to travel 200 miles. "
            "Bram's van has 5 gallons in it. "
            "How many more gallons of fuel does he need to travel 300 miles?",
            10.0,
        ),
        # Already enough fuel declines safely (negative deficit)
        (
            "Bram's van uses 10 gallons of fuel to travel 200 miles. "
            "Bram's van has 25 gallons in it. "
            "How many more gallons of fuel does he need to travel 200 miles?",
            None,
        ),
        # Constant speed stated directly -> unconditional distance
        (
            "A deer can run at the constant speed of 40 kilometers per hour. "
            "Considering the deer would run at a constant speed, "
            "what distance would he make during 180 minutes?",
            120.0,
        ),
        # Time-bounded production + bulk ingredient stock -> extra makeable items
        (
            "The market only gave him 4 hours to do so. "
            "He bought a 15kg sack of flour to make his pies and he takes 15 min to make each pie for the customers. "
            "At the end of the 4 hours, he saw some flour was left. "
            "Knowing that each pie needs 0.5kg of flour to make, "
            "how many pies can he make to bring home with the flour left?",
            14.0,
        ),
        # Insufficient raw stock declines safely
        (
            "The market only gave him 4 hours to do so. "
            "He bought a 5kg sack of flour to make his pies and he takes 15 min to make each pie for the customers. "
            "At the end of the 4 hours, he saw some flour was left. "
            "Knowing that each pie needs 0.5kg of flour to make, "
            "how many pies can he make to bring home with the flour left?",
            None,
        ),
        # Device setting frequency + percent faster/slower + usage duration
        (
            "Maren buys a massager. "
            "At the lowest setting, it vibrates at 1000 vibrations per second. "
            "At the highest setting, it vibrates 50% faster. "
            "Maren uses it for 2 minutes at the highest setting. "
            "How many vibrations does she experience?",
            180000.0,
        ),
        (
            "Maren buys a massager. "
            "At the lowest setting, it vibrates at 1000 vibrations per second. "
            "At the highest setting, it vibrates 50% faster. "
            "Maren uses it for 2 minutes at the lowest setting. "
            "How many vibrations does she experience?",
            120000.0,
        ),
        # Non-exact package division rounds up with ceiling (25 * 2 = 50 cookies / 20 per bag -> 3 bags)
        (
            "Sora gets 1/2 of a dog cookie in the morning and before bed. "
            "She gets 1 whole cookie during the day. "
            "Sora's cookies are packaged with 20 cookies per bag. "
            "How many bags will she need to last her for 25 days?",
            3.0,
        ),
    ],
)
def test_phase6_schedules_rates_and_consumption(project, text, expected):
    res = solve(text, project.registry)
    if expected is None:
        assert res.value is None, f"expected decline, got {res.value}"
    else:
        assert res.value is not None, f"declined: {res.answer.reason if res.answer else None}"
        assert abs(res.value - expected) < 1e-6


def test_generic_vehicle_fuel_rate_word_problem_vs_ordinary(project):
    text = (
        "A van uses 10 gallons of fuel to travel 200 miles. "
        "Bram's van has 5 gallons in it. "
        "How many more gallons of fuel does he need to travel 300 miles, back and forth?"
    )
    wp = solve(text, project.registry)
    assert wp.value == 25.0
    assert any(a.id == "generic-vehicle-fuel-rate" for a in wp.answer.assumptions)

    ord_reg = replace(project.registry, assumption_reading="ordinary")
    ordinary = solve(text, ord_reg)
    assert ordinary.value is None
    assert ordinary.answer.clarification is not None
    opt_id = ordinary.answer.clarification.options[0].id
    confirmed = solve(text, ord_reg, interpretation=opt_id)
    assert confirmed.value == 25.0


def test_constant_speed_at_stated_maximum_word_problem_vs_ordinary(project):
    text = (
        "A deer can run at the maximum speed of 40 kilometers per hour. "
        "Considering the deer would run at a constant speed, "
        "what distance would he make during 180 minutes?"
    )
    wp = solve(text, project.registry)
    assert wp.value == 120.0
    assert any(a.id == "constant-speed-at-stated-maximum" for a in wp.answer.assumptions)

    ord_reg = replace(project.registry, assumption_reading="ordinary")
    ordinary = solve(text, ord_reg)
    assert ordinary.value is None
    assert ordinary.answer.clarification is not None
    opt_id = ordinary.answer.clarification.options[0].id
    confirmed = solve(text, ord_reg, interpretation=opt_id)
    assert confirmed.value == 120.0


def test_activity_session_day_scope_word_problem_vs_ordinary(project):
    text = (
        "Maren goes to the gym 4 times a week. "
        "She spends 2 hours each day lifting weight. "
        "Additionally, she also spends a quarter of her weightlifting time warming up and doing cardio each day. "
        "How many hours does she spend at the gym a week?"
    )
    wp = solve(text, project.registry)
    assert wp.value == 10.0
    assert any(a.id == "activity-session-day-scope" for a in wp.answer.assumptions)

    ord_reg = replace(project.registry, assumption_reading="ordinary")
    ordinary = solve(text, ord_reg)
    assert ordinary.value is None
    assert ordinary.answer.clarification is not None
    opts = {o.id.partition("/")[0]: o.id for o in ordinary.answer.clarification.options}
    assert "visit-days" in opts and "all-week-days" in opts
    assert solve(text, ord_reg, interpretation=opts["visit-days"]).value == 10.0
    assert solve(text, ord_reg, interpretation=opts["all-week-days"]).value == 17.5


def test_four_week_month_word_problem_vs_ordinary(project):
    text = (
        "Each phone call is charged 10 cents per minute. "
        "If each call lasts 1 hour, what's the phone bill at the end of the month "
        "if she manages to talk to 25 customers a week?"
    )
    wp = solve(text, project.registry)
    assert wp.value == 600.0
    assert any(a.id == "four-week-month" for a in wp.answer.assumptions)

    ord_reg = replace(project.registry, assumption_reading="ordinary")
    ordinary = solve(text, ord_reg)
    assert ordinary.value is None
    assert ordinary.answer.clarification is not None
    opt_id = ordinary.answer.clarification.options[0].id
    confirmed = solve(text, ord_reg, interpretation=opt_id)
    assert confirmed.value == 600.0

    # Asking for the weekly bill commits unconditionally without four-week-month.
    weekly = solve(
        "Each phone call is charged 10 cents per minute. "
        "If each call lasts 1 hour, what is the phone bill at the end of the week "
        "if she manages to talk to 25 customers a week?",
        ord_reg,
    )
    assert weekly.value == 150.0
    assert not weekly.answer.assumptions


def test_distributive_occasion_dose_word_problem_vs_ordinary(project):
    text_diff = (
        "Sora gets 1/2 of a dog cookie in the morning and before bed. "
        "She gets 1 whole cookie during the day. "
        "Sora's cookies are packaged with 15 cookies per bag. "
        "How many bags will she need to last her for 20 days?"
    )
    wp = solve(text_diff, project.registry)
    assert wp.value == 3.0
    assert any(a.id == "distributive-occasion-dose" for a in wp.answer.assumptions)

    ord_reg = replace(project.registry, assumption_reading="ordinary")
    ordinary = solve(text_diff, ord_reg)
    assert ordinary.value is None
    assert ordinary.answer.clarification is not None
    opts = {o.id.partition("/")[0]: o.id for o in ordinary.answer.clarification.options}
    assert "per-occasion" in opts and "combined" in opts
    assert solve(text_diff, ord_reg, interpretation=opts["per-occasion"]).value == 3.0
    assert solve(text_diff, ord_reg, interpretation=opts["combined"]).value == 2.0


PHASE6_RULES = [
    "arithmetic/frequency-and-session-duration",
    "arithmetic/turned-age-and-started-activity",
    "arithmetic/mastery-duration-rule",
    "arithmetic/target-mastery-before-age",
    "arithmetic/weekly-practice-and-vacation-schedule",
    "arithmetic/record-quota-in-duration",
    "arithmetic/record-quota-in-duration-named",
    "arithmetic/partial-progress-done-count",
    "arithmetic/obligation-quota-for-context",
    "arithmetic/progress-and-remaining-duration",
    "arithmetic/vehicle-fuel-distance-rate",
    "arithmetic/motion-speed-capability",
    "arithmetic/constant-speed-regime-assumption",
    "arithmetic/periodic-venue-visit-frequency",
    "arithmetic/per-day-workout-duration",
    "arithmetic/per-day-fractional-addon-duration",
    "arithmetic/venue-allotted-duration",
    "arithmetic/bought-measured-container-ingredient",
    "arithmetic/unit-production-duration",
    "arithmetic/unit-ingredient-requirement",
    "arithmetic/end-of-duration-leftover-ingredient",
    "arithmetic/unit-service-charge-rate",
    "arithmetic/periodic-customer-contact-count",
    "arithmetic/setting-frequency-rate",
    "arithmetic/setting-percent-speed-delta",
    "arithmetic/device-usage-duration-at-setting",
    "arithmetic/multi-occasion-fractional-dose",
    "arithmetic/daytime-whole-dose",
    "arithmetic/packaged-count-per-container",
]

PHASE6_ASKS = [
    "ask/periodic-activity-duration-rate",
    "ask/required-daily-hours-under-schedule",
    "ask/required-rate-to-match-record",
    "ask/required-rate-over-remaining-duration",
    "ask/more-fuel-needed-for-trip",
    "ask/constant-speed-distance",
    "ask/weekly-venue-duration",
    "ask/items-makeable-from-remaining-stock",
    "ask/periodic-service-bill-contracted",
    "ask/periodic-service-bill",
    "ask/total-device-events-experienced",
    "ask/containers-needed-for-duration",
]


def test_phase6_strict_generation(project):
    ravail = {entry.id: entry for entry in list_rule_availability(project)}
    for rid in PHASE6_RULES:
        assert ravail[rid].supported, f"{rid} blocked: {ravail[rid].blockers}"
        cand = generate_candidate(project, rule_id=rid, seed=0, generation_mode="strict")
        assert cand and cand.sentence

    aavail = {entry.id: entry for entry in list_ask_availability(project)}
    for aid in PHASE6_ASKS:
        assert aavail[aid].supported, f"{aid} blocked: {aavail[aid].blockers}"
        scen = generate_ask_scenario(project, ask_id=aid, seed=0, scenario_mode="ask_only")
        assert scen and scen.question
