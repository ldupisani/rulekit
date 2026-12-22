"""Invented temporal contrasts. A date belongs to one predicate occurrence."""
import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def reg():
    return load_project("projects/curated").registry


def episode(source="", result="", count=20):
    return (f"Mira and Leo collected shells together{source} and took home "
            f"{count} shells total{result}. ")


def question(time):
    return f"How many shells did Mira and Leo take home {time}?"


@pytest.mark.parametrize("earlier", ["yesterday", "last week", "last month", "the previous year"])
def test_reversed_chronology_never_licenses_a_projection(reg, earlier):
    story = episode(" today", " " + earlier).replace("20 shells total", "their entire collection of 20 shells")
    for ask in (question(earlier), "How many shells did Mira and Leo collect today?",
                "If Mira collected 4 more shells today than Leo, how many shells did Leo collect today?"):
        assert not solve(story + ask, reg).answer.committed


@pytest.mark.parametrize("earlier,expected", [
    ("Last week", 24), ("The previous month", 24), ("Last hour", None), ("Last minute", None),
])
def test_current_day_cannot_exclude_an_overlapping_period(reg, earlier, expected):
    story = f"{earlier} Nora was able to read 12 pages, and today Nora read twice as many pages. "
    assert solve(story + "How many pages did Nora read in total today?", reg).value == expected


@pytest.mark.parametrize("first,second,expected", [
    ("today", "last week", 20), ("last month", "today", 20),
    ("yesterday", "last week", None), ("today", "last hour", None),
    ("yesterday", "in the morning", None), ("last week", "last month", None),
])
def test_only_demonstrably_disjoint_rivals_can_be_excluded(reg, first, second, expected):
    a, b = episode(result=" " + first), episode(result=" " + second, count=12)
    for story in (a + b, b + a):
        assert solve(story + question(first), reg).value == expected


def test_equal_periods_bind_independently(reg):
    assert solve(episode(result=" last week") + question("the previous week"), reg).value == 20
    story = episode(" last week") + "They took home every shell they collected the previous week. "
    ask = "If Mira collected 4 more shells the previous week than Leo, how many shells did Leo collect last week?"
    assert solve(story + ask, reg).value == 8
    assert not solve(story + ask.replace("previous week", "previous month"), reg).answer.committed


@pytest.mark.parametrize("wording,criterion,other", [
    ("yesterday morning", "yesterday", "yesterday afternoon"),
    ("yesterday in the morning", "in the morning", "today"),
    ("this morning", "today", "yesterday"),
    ("this afternoon", "in the afternoon", "this morning"),
    ("on Monday morning", "on Monday", "on Tuesday"),
    ("last week on Friday", "last week", "on Thursday"),
])
def test_compound_restriction_entails_broader_scope(reg, wording, criterion, other):
    text = episode(result=" " + wording)
    assert solve(text + "When did they take the shells home?", reg).value == wording.casefold()
    for t, count in ((wording, 20), (criterion, 20), (other, None)):
        assert solve(text + question(t), reg).value == count
        purchase = f"Nora bought 8 books {wording}. How many books did Nora buy {t}?"
        assert solve(purchase, reg).value == (8 if count else None)
    for story in (episode(result=" " + criterion), episode()):
        assert not solve(story + question(wording), reg).answer.committed


@pytest.mark.parametrize("time", ["yesterday morning", "on Monday morning", "last week on Friday"])
def test_relative_and_comparison_retain_their_own_constraints(reg, time):
    text = (episode(" " + time) + f"They took home every shell they collected {time}. "
            f"If Mira collected 4 more shells {time} than Leo, how many shells did Leo collect {time}?")
    assert solve(text, reg).value == 8
    for wrong in (text.replace(time + " than", "this afternoon than"),
                  text.replace("collected " + time + ".", "collected this afternoon.")):
        assert solve(wrong, reg).value is None


def test_calendar_origins_are_evidence_and_never_ambient(reg):
    from datetime import date

    text = episode(result=" yesterday") + question("last week")
    assert solve(text, reg).value is None
    assert solve("Today is Monday. " + text, reg).value == 20
    assert solve("Today is Wednesday. " + text, reg).value is None
    assert solve("Today is Wednesday. Today is Monday. " + text, reg).value is None
    assert solve("Today is Monday. " + text, reg, reference_date=date(2024, 1, 3)).value is None
    assert solve(text, reg, reference_date=date(2024, 1, 1)).value == 20
    assert solve(text, reg, reference_date=date(2024, 1, 2)).value is None
    month = text.replace("week", "month")
    assert solve(month, reg, reference_date=date(2024, 3, 1)).value == 20
    assert solve(month, reg, reference_date=date(2024, 2, 29)).value is None
    assert solve("Today is Monday. " + month, reg).value is None
    assert solve(episode(result=" on Monday") + question("today"), reg,
                 reference_date=date(2024, 1, 1)).value is None


def test_order_needs_a_common_week_or_a_calendar_origin(reg):
    first = " last week on Monday"
    last = " last week on Friday"
    assert solve(episode(first, last) + question("last week"), reg).value == 20
    assert solve(episode(last, first) + question("last week"), reg).value is None
    assert solve(episode(first + " afternoon", first + " morning") + question("last week"), reg).value is None
    # Saturday of this week follows last Friday even when the origo is supplied later.
    text = episode(" yesterday", last) + "Today is Sunday. " + question("last week")
    assert solve(text, reg).value is None


def test_anaphoric_day_and_order_in_the_designer():
    from rulekit.server.api import TraceBody, trace_project

    project = load_project("projects/curated")
    story = episode(" yesterday afternoon", " the following morning")
    trace = trace_project(project, TraceBody(text=story + question("this morning")))
    assert trace["answer"]["value"] == 20
    periods = trace["deixis"]["field"]["time"]["periods"]
    result = next(e for e in periods if e.get("source_event"))
    assert result["temporal"]["antecedent"] == result["source_event"]
    assert result["temporal"]["period"]["offset"] == 0
    assert result["source_time_relation"] == "before"
    assert solve(story + question("the following morning"), project.registry).value == 20
    assert solve(story + question("the following afternoon"), project.registry).value is None
    for source in (" today", "", " in the morning"):
        assert solve(episode(source, " the following morning") + question("today"), project.registry).value is None
    assert solve(episode(" yesterday afternoon", " yesterday morning") + question("yesterday"), project.registry).value is None
    earlier = (episode(" yesterday morning", " yesterday") +
               "They took home every shell they collected earlier that day. "
               "How many shells did Mira and Leo collect yesterday?")
    assert solve(earlier, project.registry).value == 20
    assert solve(earlier.replace("total yesterday", "total today"), project.registry).value is None


def test_day_choice_is_premise_local_and_replayable(reg):
    story = episode(result=" yesterday") + episode(result=" in the morning", count=12)
    text = story + question("yesterday")
    answer = solve(text, reg).answer
    request = answer.clarification
    assert not answer.committed and request.premise_id
    assert {o.id for o in request.options} == {"today", "yesterday", "other-day", "unresolved"}
    readings = {request.premise_id: "today"}
    assert solve(text, reg, premise_readings=readings).value == 20
    assert solve(story + question("today"), reg, premise_readings=readings).value == 12
    assert not solve(text, reg, premise_readings={request.premise_id: "unresolved"}).answer.committed
    assert not solve(text, reg, premise_readings={request.premise_id: "yesterday"}).answer.committed
    with pytest.raises(ValueError):
        solve(text.replace("12", "14"), reg, premise_readings=readings)
    located = text.replace("total yesterday", "total in Rome yesterday").replace(
        "total in the morning", "total in Paris in the morning")
    assert solve(located.replace("home yesterday?", "home in Rome yesterday?"), reg).value == 20


def test_a_time_confirmation_cannot_reverse_the_source_and_result(reg):
    text = episode(" today", " in the morning") + question("today")
    choice = solve(text, reg).answer.clarification
    assert {o.id for o in choice.options} == {"today", "other-day", "unresolved"}
    assert solve(text, reg, premise_readings={choice.premise_id: "today"}).value == 20
    with pytest.raises(ValueError):
        solve(text, reg, premise_readings={choice.premise_id: "yesterday"})


def test_report_identity_and_counting_basis_have_separate_authority(reg):
    story = episode(result=" yesterday") * 2
    text = story + question("in total")
    first = solve(text, reg).answer.clarification
    assert first.premise_id
    assert solve(text, reg, premise_readings={first.premise_id: "repeated"}).value == 20
    choices = {first.premise_id: "separate"}
    second = solve(text, reg, premise_readings=choices).answer.clarification
    assert not second.premise_id
    option = next(o for o in second.options if o.query.kind == "sum-event-counts")
    confirmed = solve(text, reg, premise_readings=choices, interpretation=option.id)
    assert confirmed.value == 40
    assert len(confirmed.answer.proof.steps[-1].evidence) == 2
    assert solve(text, reg, interpretation=option.id).value is None
    assert solve(story + question("today"), reg, premise_readings=choices, interpretation=option.id).value is None


def test_subperiod_is_not_a_duration_total_and_mixed_precision_is_not_additive(reg):
    story = "Nora inspected for 10 minutes during the previous week. "
    assert solve(story + "How many minutes did Nora inspect during last week?", reg).value == 10
    assert solve(story + "How many minutes did Nora inspect during last month?", reg).value is None
    story = "Nora bought 8 books yesterday morning. Nora bought 10 books yesterday afternoon. "
    assert solve(story + "How many books did Nora buy yesterday?", reg).value == 18
    assert solve(story + "How many books did Nora buy yesterday morning?", reg).value == 8
    overlap = story.replace("yesterday afternoon", "yesterday")
    assert not solve(overlap + "How many books did Nora buy yesterday morning?", reg).answer.committed
    assert solve(episode(result=" today") + question("this week"), reg).value == 20


@pytest.mark.parametrize("narrow,broad", [
    ("last week on Friday", "last week"), ("on Monday morning", "on Monday"),
    ("this morning", "this week"), ("yesterday morning", "yesterday"),
])
def test_filtering_to_a_broader_period_cannot_count_a_subperiod_twice(reg, narrow, broad):
    first = f"Nora bought 8 books {narrow}. "
    second = f"Nora bought 10 books {broad}. "
    for story in (first + second, second + first):
        for suffix in ("", " " + broad, " " + narrow):
            assert solve(story + f"How many books did Nora buy{suffix}?", reg).value is None
    assert solve(first + "How many books did Nora buy then?", reg).value == 8


def test_calendar_disjointness_can_authorize_an_activity_sum(reg):
    from datetime import date

    text = ("Nora bought 8 books last week. Nora bought 10 books last month. "
            "How many books did Nora buy?")
    assert solve(text, reg).value is None
    assert solve(text, reg, reference_date=date(2024, 3, 1)).value is None
    assert solve(text, reg, reference_date=date(2024, 3, 25)).value == 18
    with pytest.raises(ValueError):
        solve(text, reg, reference_date=date(2024, 3, 1), reference_year=2023)


def test_temporal_choices_and_boundaries_are_visible_in_trace():
    from rulekit.server.api import TraceBody, trace_project
    project = load_project("projects/curated")
    text = episode(result=" in the morning") + question("yesterday")
    t = trace_project(project, TraceBody(text=text))
    day = t["answer"]["clarification"]["premise_id"]
    assert any(r["id"] == day and r["dimension"] == "temporal" for r in t["premise_readings"])
    again = trace_project(project, TraceBody(text=text, premise_readings={day: "yesterday"}))
    assert again["answer"]["value"] == 20
    time = next(r["temporal"] for r in again["deixis"]["field"]["time"]["periods"] if r.get("temporal"))
    assert time["period"] == {"unit": "day", "offset": -1} and time["origin"] == "confirmed"
    dated = trace_project(project, TraceBody(text=episode(result=" yesterday") + question("last week"),
                                             reference_date="2024-01-01"))
    assert dated["answer"]["value"] == 20
    assert dated["deixis"]["field"]["time"]["calendar"]["date"] == "2024-01-01"
