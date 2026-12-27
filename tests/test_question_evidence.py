"""Question ownership, independent removal and local process controls."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from rulekit.data.project import load_project
from rulekit.data.schemas import AskRule, ScenarioPlan
from rulekit.generation import generate_ask_scenario
from rulekit.generation.ask_verification import verification_changes
from rulekit.generation.workbench import build_review_record_from_candidate
from rulekit.kernel.engine import solve
from rulekit.server.api import trace_project, TraceBody


@pytest.fixture(scope="module")
def project():
    return load_project(Path(__file__).resolve().parents[1] / "projects/curated")


@pytest.mark.parametrize("action,expected", [
    ("", 4),
    ("one of the first bucket fish eats another", 3),
    ("1 of the second bucket fish eats another", 5),
    ("one of the second bucket frogs eats another", None),
    ("one of the third bucket fish eats another", None),
    ("one of the first bucket fish does not eat another", None),
    ("one of the first bucket fish eats another twice", None),
    ("one of the first bucket fish eats another if one of the second bucket fish eats another", None),
])
def test_membership_and_patient_are_consequential(project, action, expected):
    story = ("Rina has two buckets. The first bucket is twice the size of the second bucket. "
             "There are 48 liters of water in the first bucket. "
             "Rina follows the rule of one liter of water per inch of fish. ")
    sizes = "If she keeps two-inch fish in the second bucket and three-inch fish in the first bucket, "
    core = "how many more fish would Rina have in the first bucket than the second bucket"
    text = story + sizes + core + (" if " + action if action else "") + "?"
    result = solve(text, project.registry, retain_ask=True)
    assert result.value == expected, result.answer.reason
    if expected is None:
        return
    assert result.question.text == core + "?"
    assert [a.id for a in result.answer.assumptions] == ["proportional-fully-stocked-containers"]
    frame = result.question_frame
    assert frame.original == text[len(story):]
    assert frame.ask == "ask/scoped-capacity-population-difference"
    assert "loss" not in frame.project()
    assert len(frame.clauses) == len(result.assumptions) == 1 + bool(action)
    if action:
        event = frame.clauses[-1]
        assert frame.source[event.start:event.end] == action
        assert (event.role, event.status) == ("event", "hypothetical")
        assert not solve(text, project.registry.without_rule(event.reader)).answer.committed
        assert not solve(story + text.split(", ")[-1], project.registry).answer.committed
        assert solve(story + sizes + core + "?", project.registry).value == 4
        assert any(o.source == event.reader for o in result.log.journal.observations)


def test_policy_can_move_but_never_leaves_the_account(project):
    story = "Three friends buy 6 books that cost $4 each. "
    core = "How much will each friend pay"
    policy = "they share the bill equally"
    for question in (f"{core} if {policy}?", f"If {policy}, {core}?"):
        result = solve(story + question, project.registry)
        assert result.value == 8, result.answer.reason
        clause, = result.question_frame.clauses
        assert (clause.kind, clause.role) == ("bill-division", "policy")
        assert "equal" not in result.question_frame.project()
        assert result.question_frame.original == question
        assert not solve(story + question, project.registry.without_rule(clause.reader)).answer.committed
    assert not solve(story + core + "?", project.registry).answer.committed
    assert not solve(story + core + " if the teachers split the bill equally?", project.registry).answer.committed


@pytest.mark.parametrize("suffix,reader", [
    ("person", "arithmetic/named-equal-account-division"),
    ("person-modal", "arithmetic/explicit-equal-bill-division"),
])
def test_generated_division_is_attached_to_the_question(project, suffix, reader):
    scenario = generate_ask_scenario(project, ask_id="ask/stated-equal-bill-" + suffix,
                                     seed=43, scenario_mode="answerable")
    assert scenario.minimal
    result = solve(scenario.text, project.registry)
    clause, = result.question_frame.clauses
    assert (clause.reader, clause.role) == (reader, "policy")
    assert scenario.question.endswith(clause.record(scenario.text)["text"] + "?")
    assert not solve(scenario.text, project.registry.without_rule(reader)).answer.committed


def test_process_and_retention_keep_distinct_sources(project):
    text = ("Nora has 400 grams of resin solution in ethanol. The resin solution is 15% resin by mass. "
            "How many grams of resin will Nora get after all the ethanol is removed without losing resin?")
    result = solve(text, project.registry)
    assert result.value == 60
    frame = result.question_frame
    event, = frame.clauses
    assert event.kind == "explicit-recovery" and event.connector == "after"
    assert dict(event.fields)["retained"] == "resin" and "retained" not in dict(frame.query)
    assert not result.answer.assumptions
    assert not solve(text.replace("losing resin", "losing ethanol"), project.registry).answer.committed
    implicit = solve("Mira collects 4 liters of brine. The brine is 25% sugar. "
                     "How many ml of sugar will Mira get when all the water evaporates?", project.registry)
    assert implicit.value == 1000
    assert implicit.question_frame.clauses[0].kind == "evaporation"
    assert "aqueous-component-retention" in {a.id for a in implicit.answer.assumptions}


def test_disposal_does_not_modify_the_story(project):
    story = ("Nora downloaded 100 files and deleted 3/5 of them because they were irrelevant. "
             "She downloaded 160 more files but again realized that 3/4 of them were irrelevant. ")
    ask = "How many files does Nora have left"
    process = " after deleting the irrelevant files"
    result = solve(story + ask + process + "?", project.registry)
    plain = solve(story + ask + "?", project.registry)
    assert (result.value, plain.value) == (80, 200)
    assert result.facts() == plain.facts()
    clause, = result.question_frame.clauses
    assert dict(clause.borrowed)["who"]["surface"] == "Nora"
    assert not solve(story + ask + process + " she downloaded in the first round?", project.registry).answer.committed


@pytest.mark.parametrize("end", [".", "?"])
def test_formula_owns_its_dimensional_operands(project, end):
    question = "Calculate the change in entropy if 900 joules of heat is transferred at 300 kelvin"
    result = solve(question + end, project.registry)
    assert result.value == 3 and not result.premises
    clause, = result.question_frame.clauses
    assert clause.role == "input"
    assert not solve(question + " and 5 seconds" + end, project.registry).answer.committed


def test_review_preserves_attached_sources_and_does_not_export_them(project):
    scenario = generate_ask_scenario(project, ask_id="ask/scoped-capacity-population-difference",
                                     seed=29, scenario_mode="answerable")
    assert scenario.minimal and len(scenario.premises) == 4
    result = solve(scenario.text, project.registry)
    assert len(result.assumptions) == 2
    assert scenario.text.endswith(scenario.question)
    assert scenario.answer["value"] == result.value
    trace = trace_project(project, TraceBody(text=scenario.text))
    assert trace["question_frame"] == scenario.question_frame
    saved = build_review_record_from_candidate(scenario.to_json(), verdict="unclear").ask_scenario.model_dump()
    assert verification_changes(project.registry, result, saved) == []
    saved["question_frame"]["clauses"][-1]["role"] = "state"
    assert verification_changes(project.registry, result, saved)


def test_duplicate_projection_and_unowned_steps_are_rejected(project):
    ask = next(a for a in project.registry.asks if a.id == "ask/weekly-open-day-schedule")
    raw = ask.model_dump()
    raw["local_evidence"] *= 2
    with pytest.raises(ValidationError, match="multiply owned"):
        AskRule.model_validate(raw)
    with pytest.raises(ValidationError, match="attach at most"):
        ScenarioPlan(question={}, steps=[{"rule": "a", "attachment": "leading"},
                                         {"rule": "b", "attachment": "leading"}])


def test_distribution_binds_the_goods_separately_from_the_group(project):
    result = solve("6 children collected 3 boxes of apples. 3 boxes had 4 bags, with each bag having 6 apples. "
                   "How many apples would each child get if they divide them equally amongst themselves?",
                   project.registry)
    assert result.value == 12
    clause, = result.question_frame.clauses
    assert clause.role == "policy"
    assert dict(clause.bindings)["again"]["references"] == ["apples"]
    assert dict(clause.borrowed)["person"]["surface"] == "child"


def test_schedule_projects_a_window_without_asserting_calendar_facts(project):
    result = solve("Nora collects 20 books every day. On Thursday she collects 50% more books than the daily average. "
                   "How many books does she collect in a week if the library is open from Monday to Friday?",
                   project.registry)
    assert result.value == 110
    frame = result.question_frame
    assert frame.core == "How many books does she collect in a week?"
    clause, = frame.clauses
    assert clause.role == "state"
    assert set(dict(clause.fields)) == {"site", "first", "last"}
    assert all(f.provenance.sentence != frame.sentence for f in result.facts())


def test_proposition_being_tested_is_never_its_own_evidence(project):
    result = solve("Does Nora own a book?", project.registry)
    assert not result.answer.committed
    assert not result.question_frame and not result.facts()


@pytest.mark.parametrize("phrase, expected, assumed", [
    ("3 boxes each had 4 bags", 24, False),
    ("3 boxes had 4 bags each", 24, False),
    ("3 boxes had 4 bags in total", 8, False),
    ("3 boxes had 4 bags", 24, True),
    ("3 boxes each had 4 bags in total", None, False),
])
def test_outer_count_and_recipient_scope_are_independent(project, phrase, expected, assumed):
    story = (f"6 workers collected 3 boxes of apples. {phrase} with each bag having 12 apples. "
             "How many apples would each worker get if they divide them equally among themselves?")
    result = solve(story, project.registry)
    assert result.value == expected
    assert [a.id for a in result.answer.assumptions] == (["uniform-outer-contents"] if assumed else [])
    if expected is None:
        return
    clause, = result.question_frame.clauses
    links = dict(clause.bindings)
    assert links["group"]["references"] == links["self"]["references"] == ["6 workers"]
    assert links["again"]["references"] == ["apples"]
    assert not any(f.provenance.assumption for f in result.facts())
    if assumed:
        ordinary = solve(story, project.registry, interpretation="review-assumptions")
        assert not ordinary.answer.committed and ordinary.answer.clarification.options


def test_competing_recipients_never_form_a_joint_population(project):
    result = solve("4 workers collected 2 boxes of books. 6 workers collected 3 boxes of books. "
                   "3 boxes each had 4 bags with each bag having 12 books. "
                   "How many books would each worker get if they divide them equally among themselves?",
                   project.registry)
    assert not result.answer.committed
    assert "they" in result.question_status()["unresolved_references"]


@pytest.mark.parametrize("demand", ["must Lena do", "would Lena have to do", "does Lena need to do"])
def test_goal_control_uses_the_grammatical_subject(project, demand):
    question = (f"How many laps {demand} on Wednesday to meet her minimum goal "
                "and make up for the ones she did not do?")
    result = solve("Mira has 4 books. " + question, project.registry)
    assert not result.answer.committed
    bindings = dict(result.question_frame.clauses[0].bindings)
    assert bindings["owner"]["references"] == bindings["subject"]["references"] == ["Lena"]
    assert bindings["ones"]["references"] == ["laps"]
    story = "Lena's daily goal is 16 laps. On Tuesday, Lena did 7 laps. "
    assert solve(story + question, project.registry).value == 25
    for edit in [question.replace("she did", "he did"), question.replace("Wednesday", "Friday")]:
        assert not solve(story + edit, project.registry).answer.committed


@pytest.mark.parametrize("balance, quote, purchase, value", [
    ("Lena has $150.", "A desk costs $40.", "a desk", 110),
    ("Lena has $80.", "A book costs $12.", "a book", 68),
    ("Mira has $150.", "A desk costs $40.", "a desk", None),
    ("Lena has $150.", "A desk costs £40.", "a desk", None),
    ("Lena earns $150.", "A desk costs $40.", "a desk", None),
    ("Lena has $150.", "A desk costs $40.", "desks", None),
    ("Lena has $150.", "A desk costs $40.", "a chair", None),
    ("Lena has $30.", "A desk costs $40.", "a desk", None),
    ("Lena has $150.", "A desk costs $40. A desk costs $50.", "a desk", None),
    ("Lena has $150.", "A desk costs $40 per day.", "a desk", None),
    ("Lena has $150. Lena spent $5.", "A desk costs $40.", "a desk", None),
])
def test_hypothetical_purchase_from_a_stated_balance(project, balance, quote, purchase, value):
    text = f"{balance} {quote} How much money will Lena have left after she purchases {purchase}?"
    result = solve(text, project.registry)
    assert result.value == value and result.answer.committed == (value is not None)
    if value is not None:
        assert [a.id for a in result.answer.assumptions] == ["closed-purchase-balance"]
        assert result.question_frame.clauses[0].status == "hypothetical"
        assert len(result.facts()) == 2 and all(not f.provenance.assumption for f in result.facts())


def test_balance_owner_does_not_supply_a_payment_agreement(project):
    question = "What will Nora's balance be after 3 months of payments?"
    quote = "Nora planned to buy a laptop for $500. "
    policy = "A store accepts payment of $20 per month if a 10% down payment is made. "
    assert solve(quote + policy + question, project.registry).value == 390
    for story in ("", quote, policy, quote.replace("Nora", "Mira") + policy,
                  quote + quote.replace("$500", "$600") + policy, quote + policy.replace("$20", "£20")):
        assert not solve(story + question, project.registry).answer.committed
