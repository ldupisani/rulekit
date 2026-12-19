"""Occurrence identity is independent of the amount, sentence order and tracing."""
import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve
from rulekit.kernel.event_evidence import quantity_events


@pytest.fixture(scope="module")
def reg():
    return load_project("projects/curated").registry


@pytest.mark.parametrize("tracing", [True, False])
def test_event_links_survive_equal_counts_and_different_roles(reg, tracing):
    text = ("Nora bought 8 books at the store. Nora bought 8 books at the market. "
            "Dara sold 8 books yesterday. Dara sold 8 books today. How many books did Nora buy?")
    a = solve(text, reg, tracing=tracing)
    rows = quantity_events(a.premises, a.store)
    assert len({row.event for row in rows}) == 4
    assert [r.places("spatial-location") for r in rows[:2]] == [{"store"}, {"market"}]
    assert [r.moments for r in rows[2:]] == [{"yesterday"}, {"today"}]
    assert all(not r.times for r in rows[:2])
    assert all(not r.relations for r in rows[2:])
    assert all(not r.event and not r.times and not r.relations for r in quantity_events([], a.store))


SALES = "Dara sold 4 books yesterday. Dara sold 6 books today. "
SITES = "Nora bought 8 books at the store. Nora bought 5 books at the market. "
WEEK = "Dara sold 4 books on Monday. Dara sold 6 books on Tuesday. "


@pytest.mark.parametrize("facts,question,value", [
    (SALES, "How many books did Dara sell yesterday?", 4),
    (SALES, "How many books did Dara sell today?", 6),
    (SALES, "How many books did Dara sell before today?", 4),
    (SALES, "How many books did Dara sell after yesterday?", 6),
    (SALES, "How many books did Dara sell?", 10),
    (SALES, "How many books did Dara sell tomorrow?", None),
    (SALES, "How many books did Dara sell then?", None),
    (WEEK, "How many books did Dara sell before Tuesday?", None),
    (WEEK, "How many books did Dara sell after Monday?", None),
    (WEEK, "How many books did Dara sell then?", None),
    (WEEK, "How many books did Dara sell on Tuesday?", 6),
    (WEEK, "How many books did Dara sell on Tuesday and on Monday?", None),
    (SITES, "How many books did Nora buy?", 13),
    (SITES, "How many books did Nora buy at the store?", 8),
    (SITES, "How many books did Nora buy at the market?", 5),
    (SITES, "How many books did Nora buy at the park?", None),
    (SITES, "How many books did Nora buy there?", None),
    (SITES.replace("market", "store"), "How many books did Nora buy there?", 13),
    (SITES.replace("market", "store"), "How many books did Nora buy at the market?", None),
    ("Dara sold 4 books on Monday. ", "How many books did Dara sell then?", 4),
    ("Dara sold 4 books. ", "How many books did Dara sell on Tuesday?", None),
    ("Dara sold 4 books today. Dara sold 6 books. ", "How many books did Dara sell today?", None),
    ("Dara sold 4 books today. Dara sold 6 books. ", "How many books did Dara sell?", None),
])
def test_only_compatible_event_counts_contribute(reg, facts, question, value):
    for tracing in (True, False):
        a = solve(facts + question, reg, tracing=tracing)
        assert a.value == value, a.answer.reason
        assert a.answer.committed == (value is not None)
        if value is not None:
            assert not a.deficiencies()


def test_field_projects_the_same_selection_as_accounting(reg):
    from rulekit.server.api import _field_json
    a = solve(SITES + "How many books did Nora buy at the market?", reg)
    field = _field_json(a)
    rows = field["selection"]["counts"]
    assert [(r["value"], r["outcome"]) for r in rows] == [(8, "excluded"), (5, "included")]
    assert [(p["object"], p["sentence"], p["event"]) for p in field["place"]["loci"]] == [
        ("store", 0, rows[0]["event"]), ("market", 1, rows[1]["event"])]
    assert sum(r["value"] for r in rows if r["outcome"] == "included") == a.value
    field = _field_json(solve(SALES + "How many books did Dara sell yesterday?", reg))
    assert [r["times"] for r in field["selection"]["counts"]] == [["yesterday"], ["today"]]


def test_field_keeps_conjunct_sites_and_their_owners(reg):
    from rulekit.server.api import _field_json
    result = solve("Nora picked 8 apples in her garden and twice as many at the park. "
                   "How many apples did Nora pick at the park?", reg)
    assert result.value == 16
    field = _field_json(result)
    counts = field["selection"]["counts"]
    assert [(r["places"], r["outcome"]) for r in counts] == [
        (["in garden"], "excluded"), (["at park"], "included")]
    places = field["place"]["loci"]
    assert [p["event"] for p in places] == [r["event"] for r in counts]
    assert places[0]["reference"]["owner"]["head"] == "nora"
    assert places[1]["reference"]["owner"] is None


def test_field_distinguishes_people_from_inferred_item_counts(reg):
    from rulekit.server.api import _field_json
    result = solve("Mira sold stickers to 32 students in March, and then she sold "
                   "one fourth as many stickers in April. How many students did Mira sell stickers to in March?", reg)
    field = _field_json(result)
    group, = field["discourse"]["groups"]
    assert (group["object"], group["value"]) == ("student", 32)
    initial, later = field["selection"]["counts"]
    assert group["event"] == initial["event"] != later["event"]
    assert initial["assumption"] == later["assumption"] == "one-item-per-recipient"
    assert not result.answer.assumptions


def test_field_distinguishes_landmarks_from_visibility_and_occupancy(reg):
    from rulekit.server.api import _field_json
    f = _field_json(solve(
        "25% of the kites are above the line and the rest are below the line. "
        "Mira counts 8 kites above the line. How many are hidden?", reg))
    assert [(x["relation"], x["object"]) for x in f["place"]["loci"]] == [
        ("above", "line"), ("below", "line")]
    assert [(x["fraction"], x["visibility"]) for x in f["discourse"]["groups"]] == [
        (0.25, 0), (0.75, 0)]
    f = _field_json(solve("Dara traveled toward the garden yesterday. Where did Dara travel?", reg))
    assert [x["role"] for x in f["place"]["loci"]] == ["spatial-goal"]


ARRIVALS = (
    "Nora arrived at the garden yesterday. Iris will arrive at the garden tomorrow. "
    "Tess arrived at the garden today. Nobody left the garden. "
)
PARALLEL = "Nora bought 8 books at the store yesterday and 5 books at the market today. "
DATED_SITES = "Nora bought 8 books at the store yesterday. Nora bought 5 books at the market today. "


@pytest.mark.parametrize("facts", [PARALLEL, DATED_SITES])
@pytest.mark.parametrize("question,expected", [
    ("How many books did Nora buy at the market today?", 5),
    ("How many books did Nora buy at the store yesterday?", 8),
    ("How many books did Nora buy at the store today?", None),
    ("How many books did Nora buy at the market yesterday?", None),
    ("How many books did Nora buy there?", None),
    ("How many books did Nora buy?", 13),
    ("Where did Nora buy 5 books?", "market"),
    ("Where did Nora buy books yesterday?", "store"),
    ("At which place did Nora buy 8 books?", "store"),
    ("When did Nora buy 8 books?", "yesterday"),
])
def test_two_restrictions_belong_to_the_same_event(reg, facts, question, expected):
    a = solve(facts + question, reg)
    assert a.value == expected, a.answer.reason
    rows = quantity_events(a.premises, a.store)
    assert len(rows) == len({row.event for row in rows}) == 2
    assert all(row.times[0].event == row.relations[0].event == row.event for row in rows)
    if expected is not None:
        assert not a.deficiencies()


@pytest.mark.parametrize("facts,question,expected", [
    ("In 4 years, Priya will be 19 years old. ", "How old is Priya now?", 15),
    ("Dara sold 4 books yesterday and 6 books today. ", "How many books did Dara sell yesterday?", 4),
    ("Dara sold 4 books yesterday and 4 books today. ", "How many books did Dara sell today?", 4),
    ("Dara sold 4 books and 6 books today. ", "How many books did Dara sell today?", None),
    ("Nora bought 8 books at the store and 5 books at the market. ", "How many books did Nora buy at the store?", 8),
    ("Nora bought 8 books at the store and 5 books. ", "How many books did Nora buy at the store?", None),
    (SITES, "Where did Nora buy books?", None),
    (SITES, "Where did Nora buy 8 books today?", None),
    (SITES, "Where did Dara buy 5 books?", None),
    (WEEK, "On which day did Dara sell 6 books?", "tuesday"),
    (WEEK.replace("6", "4"), "On which day did Dara sell 4 books?", None),
    (WEEK, "In which month did Dara sell 6 books?", None),
    ("Dara sold 4 books in June. ", "In which month did Dara sell 4 books?", "june"),
    ("Dara sold 4 books in June. ", "On which day did Dara sell 4 books?", None),
    (ARRIVALS, "When did Nora arrive at the garden?", "yesterday"),
    (ARRIVALS, "Who arrived at the garden today?", "tess"),
    (ARRIVALS, "Where did Tess arrive today?", "garden"),
    (ARRIVALS, "Where was Nora yesterday?", "garden"),
    (ARRIVALS, "Who arrived before Tess?", "nora"),
    (ARRIVALS, "Who arrived after Nora?", "tess"),
    (ARRIVALS, "Who arrived before Iris?", None),
    (ARRIVALS, "Who arrived at the park today?", None),
    (ARRIVALS, "When did Iris arrive?", None),
    (ARRIVALS.replace("yesterday", "today"), "Who arrived before Tess?", None),
    (ARRIVALS.replace("yesterday", "today"), "Who arrived today?", None),
    ("Nora arrived at the park yesterday. " + ARRIVALS, "Who arrived after Nora?", None),
    ("Mira traveled from the park yesterday. ", "Where did Mira travel from yesterday?", "park"),
    ("Mira traveled from the park yesterday. ", "Where did Mira travel to yesterday?", None),
    ("Mira traveled toward the park yesterday. ", "Where was Mira yesterday?", None),
    ("Mira walked through the garden yesterday. ", "Where is Mira today?", None),
    ("Mira is inside the park. ", "Where is Mira?", "park"),
    ("Mira is not inside the park. ", "Where is Mira?", None),
    ("Mira is inside the park. Mira is inside the garden. ", "Where is Mira?", None),
])
def test_reference_questions_require_grounded_evidence(reg, facts, question, expected):
    a = solve(facts + question, reg)
    assert a.value == expected, a.answer.reason
    if expected is not None:
        assert not a.deficiencies()
    if isinstance(expected, str):
        assert a.answer.proof.steps[0].evidence


def test_arriving_and_remaining_are_distinct(reg):
    def supported(question):
        answer = solve(ARRIVALS + question, reg).answer
        assert answer.kind == "witnesses"
        return {r["entity"] for r in answer.value if r["status"] == "supported"}

    assert supported("Which of them arrived at the garden today?") == {"tess"}
    assert supported("Which of them are at the garden today?") == {"nora", "tess"}


SESSIONS = (
    "The test has two sessions. Nora completed 2 fewer situps than Iris in the first session. "
    "Nora completed one third as many situps as Iris in the last session. "
    "Iris completed 12 situps during each session. "
)
GOAL = "Nora's daily goal is 20 pages. On Monday, Nora did 7 pages. On Tuesday, Nora did 9 pages. "
JOURNEY = (
    "It takes Mira one hour to walk to school and 30 minutes to ride her bike to school. "
    "Mira walks to and from school twice a week and rides her bike to and from school three times a week. "
)
ROLE = "Mira is a teacher at a school in Chicago. "
PLACEMENT = (
    "In a park, 24 benches with a capacity of 3 people each were placed for the meeting of a school, "
    "whose number of members was the same as the benches' capacity. "
)


@pytest.mark.parametrize("facts,question,expected", [
    (SESSIONS, "How many situps did Nora complete in the first session?", 10),
    (SESSIONS, "How many situps did Nora complete in the last session?", 4),
    (SESSIONS, "How many situps did Nora complete in the second session?", 4),
    (SESSIONS, "How many situps did Nora complete in the third session?", None),
    (SESSIONS, "How many situps did Nora complete in the first round?", None),
    (SESSIONS, "How many situps did Nora average per session?", 7),
    (GOAL, "How many pages did Nora do on Tuesday?", 9),
    (GOAL, "How many pages short of her goal was Nora on Monday?", 13),
    (GOAL, "How many pages short was Nora on Monday?", 13),
    (GOAL, "How many pages short was Nora on Wednesday?", None),
    (GOAL, "Which day did Nora do more pages?", "tuesday"),
    (GOAL, "Which day did Nora do fewer pages?", "monday"),
    (GOAL.replace("9", "7"), "Which day did Nora do more pages?", None),
    (GOAL.replace("Tuesday", "Monday"), "How many pages did Nora do on Monday?", None),
    (JOURNEY, "Where does Mira walk to?", "school"),
    (JOURNEY, "Where is Mira?", None),
    (JOURNEY, "How long does she spend walking each week?", 4),
    (JOURNEY, "How many hours does Mira spend walking to and from school a week?", 4),
    (JOURNEY, "How long does Mira spend walking each day?", None),
    (ROLE, "In which city is the school where Mira is a teacher?", "chicago"),
    (ROLE, "In which city is the school where Mira is a student?", None),
    (ROLE, "Where is Mira?", None),
    (PLACEMENT, "Where were the benches placed?", "park"),
    (PLACEMENT, "Where was the meeting held?", None),
    (PLACEMENT, "Where were the chairs placed?", None),
    (PLACEMENT.split(", ", 1)[1], "Where were the benches placed?", None),
])
def test_local_periods_and_sites(reg, facts, question, expected):
    a = solve(facts + question, reg)
    assert a.value == expected, a.answer.reason
    if expected is not None:
        assert not a.deficiencies()
    if facts == JOURNEY and expected == 4:
        assert [x.id for x in a.answer.assumptions] == ["equal-return-leg-duration"]


def test_sources_and_unresolved_references_in_field(reg):
    from rulekit.server.api import _field_json
    for text, role, expected in [
        (ROLE, "site-area", "chicago"),
        (PLACEMENT, "placement", "park"),
        (JOURNEY, "journey-destination", "school"),
    ]:
        field = _field_json(solve(text + "Where is Mira?", reg))
        assert any(r["role"] == role and r["object"] == expected and r["sentence"] == 0
                   for r in field["place"]["loci"])
    a = solve(SITES + "How many books did Nora buy there?", reg, tracing=True)
    selection = _field_json(a)["selection"]
    assert selection["failure"]
    assert [r["outcome"] for r in selection["counts"]] == ["unresolved", "unresolved"]


@pytest.mark.parametrize("day", ["today", "on Monday", "in June"])
def test_calendar_frames_can_overlap_without_a_shared_date(reg, day):
    text = ("Dara sold 2 books on Monday. Dara sold 3 books today. Dara sold 5 books in June. "
            f"How many books did Dara sell {day}?")
    assert not solve(text, reg).answer.committed


def test_a_purpose_clause_has_its_own_location(reg):
    text = ("Nora brought 9 books to share in class. "
            "How many books did Nora bring to share in class?")
    assert solve(text, reg).value == 9
    assert not solve("Nora brought 9 books to share in class. "
                     "How many books did Nora bring in class?", reg).answer.committed
