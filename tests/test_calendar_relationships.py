"""Calendar scope in invented acquisition and collection stories."""
from datetime import date

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def reg():
    return load_project("projects/curated").registry


def bought(when, count=8):
    return f"Nora bought {count} books {when}. "


def purchase(when):
    return f"How many books did Nora buy {when}?"


def episode(when, count=20, source=""):
    return (f"Mira and Leo collected shells together{source} and took home "
            f"{count} shells total {when}. ")


def home(when):
    return f"How many shells did Mira and Leo take home {when}?"


@pytest.mark.parametrize("restriction", [
    "on 2024-02-28", "on 2024-02-30", "last Friday", "last weekend", "last night",
])
def test_unread_or_excluded_period_cannot_return_all_events(reg, restriction):
    for story, ask in ((bought("yesterday") + bought("today", 10), purchase),
                       (episode("yesterday") + episode("today", 10), home)):
        result = solve(story + ask(restriction), reg, reference_date=date(2024, 3, 1))
        assert not result.answer.committed


@pytest.mark.parametrize("when", ["on Monday", "yesterday", "in February", "last weekend", "on 2024-03-01"])
def test_unqualified_state_cannot_answer_calendar_lookup(reg, when):
    question = f"How many shells does Mira have {when}?"
    assert solve("Mira has 5 shells. " + question, reg).value is None
    if when in ("on Monday", "in February"):
        assert solve(f"Mira has 5 shells {when}. " + question, reg).value == 5


def test_present_perspective_supports_only_the_current_day(reg):
    story = "Ivo is 11 years old. Rune is twice as old as Ivo. "
    for when, expected in (("today", 22), ("yesterday", None), ("on Tuesday", None)):
        assert solve(story + f"How old is Rune {when}?", reg).value == expected


def test_calendar_invariants_need_no_supplied_date(reg):
    assert solve(bought("this month") + purchase("this year"), reg).value == 8
    assert solve(bought("this year") + purchase("this month"), reg).value is None
    for story, question, count in ((bought, purchase, 8), (episode, home, 20)):
        for day in ("Friday", "Saturday", "Sunday"):
            rival = story("last week on " + day, 12)
            for pair in (story("yesterday") + rival, rival + story("yesterday")):
                text = pair + question("yesterday")
                assert solve(text, reg).value == (None if day == "Sunday" else count)
                for i in range(7):
                    result = solve(text, reg, reference_date=date(2024, 1, i + 1))
                    assert result.value == (None if day == "Sunday" and i == 0 else count)


@pytest.mark.parametrize("source,result", [
    ("this month", "last year"), ("yesterday", "last week on Friday"),
])
def test_impossible_conservation_without_a_date(reg, source, result):
    story = episode(result, source=" " + source).replace("20 shells total", "their entire collection of 20 shells")
    assert not solve(story + f"How many shells did Mira and Leo collect {source}?", reg).answer.committed


@pytest.mark.parametrize("origin", ["Today is Monday.", "Yesterday was Sunday.", "Tomorrow is Tuesday."])
def test_equivalent_origins(reg, origin):
    assert solve(origin + " " + episode("yesterday") + home("last week"), reg).value == 20
    assert solve(origin + " " + bought("yesterday") + purchase("last week"), reg).value == 8


@pytest.mark.parametrize("origin", [
    "Today is 2024-03-01.", "Today is March 1, 2024.", "Today is 1 March 2024.",
    "Today is March 1.", "Today is the first day of the month.",
])
def test_month_boundary_from_partial_or_full_assertions(reg, origin):
    text = bought("yesterday") + purchase("last month")
    result = solve(origin + " " + text, reg)
    assert result.value == 8
    assert bool(result.question.calendar.reference_date) == ("2024" in origin)
    assert solve("Today is March 2. " + text, reg).value is None


@pytest.mark.parametrize("when", ["on 2024-02-29", "on 29 February 2024", "on February 29, 2024",
                                  "on February 29", "in February", "in February 2024"])
def test_leap_day_selection(reg, when):
    for story, ask, value in ((bought, purchase, 8), (episode, home, 20)):
        text = story("yesterday") + story("today", 10) + ask(when)
        assert solve(text, reg, reference_date=date(2024, 3, 1)).value == value
    if "2024" not in when:
        assert solve(bought(when) + purchase("yesterday"), reg, reference_date=date(2024, 3, 1)).value is None


def test_groups_and_years_preserve_their_own_grain(reg):
    assert solve(bought("yesterday") + purchase("in 2024"), reg, reference_date=date(2024, 3, 1)).value == 8
    assert solve("Today is Monday. " + bought("yesterday") + purchase("last weekend"), reg).value == 8
    assert solve(episode("last week on Friday") + home("last weekend"), reg).value is None
    assert solve(episode("last week on Sunday") + home("last weekend"), reg).value == 20
    assert solve(episode("last weekend") + home("last week"), reg).value == 20
    assert solve(episode("last week") + home("last weekend"), reg).value is None


@pytest.mark.parametrize("origin,when,wanted", [
    ("This year is 2024.", "this month", "in 2024"),
    ("This month is March.", "last month", "in February"),
    ("Today is March 1.", "yesterday", "in February"),
    ("Today is Monday. Today is Tuesday. Today is March 1.", "yesterday", "last month"),
])
def test_only_required_coordinates_must_be_known(reg, origin, when, wanted):
    assert solve(origin + " " + bought(when) + purchase(wanted), reg).value == 8
    assert solve(bought(when) + purchase(wanted), reg).value is None
    assert solve(origin + " " + bought(when) + purchase("on 2024-02-29"), reg).value is None


@pytest.mark.parametrize("day,delay,target", [
    ("Friday", "the following morning", "last week"),
    ("Friday", "two days later", "last week"),
    ("Sunday", "the next day", "this week"),
    ("Sunday", "the following morning", "this week"),
])
def test_cross_week_relative_evidence_is_local(reg, day, delay, target):
    source = "last week on " + day
    story = episode(delay, source=" " + source)
    rival = "last week" if target == "this week" else "this week"
    for prefix, suffix in [("", ""), ("Today is Wednesday. ", ""), ("", "Today is Wednesday. ")]:
        assert solve(prefix + story + suffix + home(target), reg).value == 20
        assert solve(prefix + story + suffix + home(rival), reg).value is None
    text = bought(source) + bought(delay, 10) + purchase(target)
    assert solve(text, reg).value == (10 if target == "this week" else 18)
    assert solve(bought("yesterday", 7) + text, reg).value is None


def test_relative_period_requires_the_appropriate_antecedent(reg):
    story = episode("later that month", source=" yesterday")
    assert solve(story + "Today is March 2, 2024. " + home("this month"), reg).value == 20
    assert solve(story + "Today is March 1, 2024. " + home("this month"), reg).value is None
    assert solve(episode("later that month") + home("this month"), reg).value is None
    story = episode("today", source=" yesterday afternoon")
    all_items = "They took home every shell they collected the previous afternoon. "
    query = "How many shells did Mira and Leo collect yesterday?"
    assert solve(story + all_items + query, reg).value == 20
    assert solve(story.replace("afternoon", "morning") + all_items + query, reg).value is None


@pytest.mark.parametrize("observed,wanted,yes,no,stamp", [
    ("yesterday", "last week", "monday", "another", None),
    ("yesterday", "last month", "first", "later", None),
    ("last month", "this year", "later", "first", None),
    ("last hour", "today", "same-day", "previous-day", None),
    ("on Monday", "today", "same", "another", date(2024, 1, 1)),
    ("in February", "last month", "same", "another", date(2024, 3, 1)),
    ("last Friday", "yesterday", "recent", "prior-week", date(2024, 3, 2)),
])
def test_clarification_is_bounded_and_stale_choices_are_rejected(reg, observed, wanted, yes, no, stamp):
    text = bought(observed) + purchase(wanted)
    result = solve(text, reg, reference_date=stamp)
    request = result.answer.clarification
    assert not result.answer.committed and request.premise_id
    assert {option.id for option in request.options} == {yes, no, "unresolved"}
    for option, expected in ((yes, 8), (no, None), ("unresolved", None)):
        selected = {request.premise_id: option}
        assert solve(text, reg, premise_readings=selected, reference_date=stamp).value == expected
    with pytest.raises(ValueError):
        solve(text.replace("8", "9"), reg, premise_readings=selected, reference_date=stamp)


def test_relative_weekday_reading_belongs_to_the_question(reg):
    text = bought("yesterday") + purchase("last Friday")
    options = dict(reference_date=date(2024, 3, 2))
    request = solve(text, reg, **options).answer.clarification
    assert not request.premise_id
    recent = next(o.id for o in request.options if o.id.endswith("/recent"))
    assert solve(text, reg, interpretation=recent, **options).value == 8
    assert solve(text.replace("Friday", "Thursday"), reg, interpretation=recent, **options).value is None
    unambiguous = solve(text, reg, reference_date=date(2024, 3, 1))
    assert unambiguous.value is None and not unambiguous.answer.clarification


def test_one_question_interpretation_selects_between_all_rivals(reg):
    for story in (bought("yesterday") + bought("last week on Friday", 10),
                  bought("last week on Friday", 10) + bought("yesterday")):
        text = story + purchase("last Friday")
        options = dict(reference_date=date(2024, 3, 2))
        request = solve(text, reg, **options).answer.clarification
        assert not request.premise_id
        assert {o.id.split("/")[-1]: solve(text, reg, interpretation=o.id, **options).value
                for o in request.options} == {"recent": 8, "prior-week": 10, "unresolved": None}


def test_reference_and_origin_can_be_confirmed_independently(reg):
    text = bought("last Friday") + purchase("yesterday")
    which = solve(text, reg).answer.clarification
    selected = {which.premise_id: "recent"}
    day = solve(text, reg, premise_readings=selected).answer.clarification
    assert day.premise_id != which.premise_id
    left_open = solve(text, reg, premise_readings={which.premise_id: "unresolved"})
    assert left_open.value is None and not left_open.answer.clarification
    for weekday, expected in (("saturday", 8), ("sunday", None)):
        assert solve(text, reg, premise_readings={**selected, day.premise_id: weekday}).value == expected


def test_leaving_week_boundary_open_does_not_prompt_for_the_same_fact(reg):
    text = bought("yesterday") + purchase("last week")
    request = solve(text, reg).answer.clarification
    result = solve(text, reg, premise_readings={request.premise_id: "unresolved"})
    assert result.value is None and not result.answer.clarification


def test_partial_february_does_not_manufacture_a_leap_year(reg):
    for stamp, day in ((date(2023, 3, 1), 28), (date(2024, 3, 1), 29)):
        for candidate in (28, 29):
            text = bought("yesterday") + purchase(f"on February {candidate}")
            assert solve(text, reg, reference_date=stamp).value == (8 if candidate == day else None)
            assert solve("Today is March 1. " + text, reg).value is None
    conflict = "This year is 2023. Today is February 29. "
    result = solve(conflict + bought("yesterday") + purchase("last month"), reg)
    assert result.value is None and result.question.calendar.conflict


def test_earlier_period_retains_its_week_and_rejects_reversed_conservation(reg):
    previous = "last week on Tuesday"
    text = episode("earlier that week", source=" " + previous)
    assert solve(text + home("last week"), reg).value is None
    # A week-wide report can overlap a named day in the same week.
    text = bought(previous) + bought("earlier that week", 10)
    assert solve(text + purchase("last week"), reg).value is None


def test_conflict_blocks_only_conclusions_depending_on_the_disputed_calendar(reg):
    conflict = "Today is Monday. Today is Tuesday. "
    for prefix in (conflict, "Today is Tuesday. Today is Monday. "):
        assert solve(prefix + episode("") + home("in total"), reg).value == 20
        assert solve(prefix + bought("yesterday") + purchase("yesterday"), reg).value == 8
        for make, ask in ((bought, purchase), (episode, home)):
            result = solve(prefix + make("yesterday") + ask("last week"), reg)
            assert not result.answer.committed and not result.answer.clarification
            assert result.question.calendar.conflicts == ("weekday",)


def test_designer_explains_rival_exclusion_and_conflict():
    from rulekit.server.api import trace_project, TraceBody
    project = load_project("projects/curated")
    text = episode("yesterday") + episode("last week on Friday", 12) + home("yesterday")
    trace = trace_project(project, TraceBody(text=text))
    calendar = trace["deixis"]["field"]["time"]["calendar"]
    assert calendar["weekday_options"] == list(range(7))
    assert calendar["weekday_names"][0] == "monday"
    assert [(row["sentence"], row["decision"], row["relation"]) for row in calendar["decisions"]] == [
        (0, "included", "equivalent"), (1, "excluded", "before")]
    conflict = "Today is Monday. Today is Tuesday. " + episode("") + home("in total")
    trace = trace_project(project, TraceBody(text=conflict))
    calendar = trace["deixis"]["field"]["time"]["calendar"]
    assert calendar["sentences"] == [0, 1] and calendar["conflicts"] == ["weekday"]
    assert trace["answer"]["value"] == 20


def test_every_day_of_leap_year_and_both_directions(reg):
    from datetime import timedelta
    from rulekit.kernel.reporting_periods import ReportingPeriod
    from rulekit.kernel.temporal_scope import CalendarFrame, Relation, TemporalScope, relate
    yesterday = TemporalScope("yesterday", ReportingPeriod("day", -1))
    for i in range(366):
        today = date(2024, 1, 1) + timedelta(days=i)
        frame = CalendarFrame(today.weekday(), today)
        for unit, boundary in (("week", today.weekday() == 0), ("month", today.day == 1), ("year", i == 0)):
            previous = TemporalScope("previous " + unit, ReportingPeriod(unit, -1))
            assert relate(yesterday, previous, reg, frame) == (Relation.WITHIN if boundary else Relation.AFTER)
            assert relate(previous, yesterday, reg, frame) == (Relation.CONTAINS if boundary else Relation.BEFORE)
