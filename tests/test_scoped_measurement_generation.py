"""Generation preferences must survive replay without narrowing the reader."""

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario, generate_candidate
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


@pytest.mark.parametrize("rule,terms", [
    ("physics/stated-motion-interval", (" travels ", " traveled ")),
    ("arithmetic/finite-event-duration", (" minutes.",)),
    ("arithmetic/stated-data-storage-capacity", (" gigabytes.", " megabytes.")),
    ("arithmetic/stated-operating-frequency", (" megahertz.",)),
    ("arithmetic/intransitive-counted-item-loss", (" rotted.", " spoiled.", " decomposed.")),
    ("arithmetic/monetary-levy-on-payer", ("The government levi", "The city levi")),
    ("arithmetic/measured-content-removal-bare", ("from the tank.", "from the barrel.")),
    ("arithmetic/collective-partitive-acquisition-counted", (" trios of ", " quartets of ", " quintets of ")),
    ("arithmetic/collective-partitive-holding-counted", (" of violins.", " of guitars.")),
    ("arithmetic/collective-partitive-holding-singular", (" of violins.", " of guitars.")),
])
def test_compatible_generated_measurements(project, rule, terms):
    for seed in (0, 1, 7, 23):
        case = generate_candidate(project, rule_id=rule, seed=seed, generation_mode="strict")
        assert case.clean_reading and case.target_status == "matched"
        assert any(term in case.sentence for term in terms), case.sentence


def test_remaining_members_are_countable(project):
    for seed in (0, 7, 23):
        case = generate_candidate(project, rule_id="arithmetic/collection-remaining", seed=seed)
        assert case.clean_reading
        claim, = case.facts
        assert claim["fields"]["kind"] == "remainder"
        assert project.registry.word_in_category(claim["fields"]["measure"], "fruit")


@pytest.mark.parametrize("ask,subjects", [
    ("how-many-frequency-units-does-entity-run-at", ("chip", "radio", "computer")),
    ("how-many-measure-units-does-entity-verb", ("cable", "wire", "line")),
    ("how-many-units-is-entity", ("file", "song", "message", "article", "email")),
    ("how-many-duration-units-did-event-last", ("seconds", "minutes", "hours")),
])
def test_question_preferences_do_not_supply_evidence(project, ask, subjects):
    target = "ask/" + ask
    for seed in (0, 1, 7):
        for mode in ("ask_only", "answerable"):
            case = generate_ask_scenario(project, ask_id=target, seed=seed, scenario_mode=mode)
            result = solve(case.text, project.registry, retain_ask=True)
            assert result._reader == target
            assert result.answer.committed == (mode == "answerable")
            if mode == "ask_only":
                assert any(word in case.question.rstrip("?").split() for word in subjects)


@pytest.mark.parametrize("ask", [
    "how-many-container-content-state", "inventory-count-in-total", "relative-production-count",
])
def test_standalone_examples_keep_their_grammatical_roles(project, ask):
    for seed in (17, 29, 43):
        target = "ask/" + ask
        case = generate_ask_scenario(project, ask_id=target, seed=seed, scenario_mode="ask_only")
        result = solve(case.question, project.registry, retain_ask=True)
        assert result._reader == target and not result.answer.committed
        assert not result.deficiencies()
        assert "the the " not in case.question
        if ask == "how-many-container-content-state":
            assert " does the " in case.question and case.question.endswith(" contain?")
        else:
            query = result.matched_ask(project.registry)[1]
            assert project.registry.word_in_category(query["measure"], "vegetable")
            assert case.question.endswith(" grow in total?" if ask == "inventory-count-in-total" else " grow?")


@pytest.mark.parametrize("text,expected", [
    ("The concert lasted 2 hours. How many minutes did the concert last?", 120),
    ("The disk holds 4 kilobytes. How many bytes does the disk hold?", 4096),
    ("The clock runs at 2 gigahertz. How many megahertz does the clock run at?", 2000),
    ("A train travels 80 meters in 5 seconds. What is the speed of the train?", 16),
    ("Mira had 10 coupons. 3 coupons expired. How many coupons does Mira have?", 7),
])
def test_other_valid_scales_and_participants_remain_readable(project, text, expected):
    assert solve(text, project.registry).value == expected


@pytest.mark.parametrize("source,statement,question,other,other_time,amount,expected", [
    ("finite-event-duration", "The race lasted 3 seconds.",
     "How many milliseconds did the race last?", "journey", "does", 3, 3000),
    ("stated-operating-frequency", "The radio runs at 2 megahertz.",
     "How many kilohertz does the radio run at?", "clock", "did", 2, 2000),
    ("stated-data-storage-capacity", "The drive holds 8 gigabytes.",
     "How many megabytes does the drive hold?", "server", "did", 8, 8192),
])
def test_folded_measurements_retain_participant_action_and_time(
    project, source, statement, question, other, other_time, amount, expected,
):
    reader = "arithmetic/" + source
    full = project.registry
    registries = [(full, reader), (full.without_rule(reader), "fold")]
    if source == "stated-data-storage-capacity":
        for reg, _ in registries:
            reduced = reg.without_ask("ask/how-many-measure-units-does-entity-verb")
            assert not solve(statement + " " + question, reduced).answer.committed
    subject = statement.split()[1]
    reference = None
    for reg, origin in registries:
        answer = solve(statement + " " + question, reg)
        assert answer.value == expected and not answer.answer.assumptions
        fact, = answer.store.facts
        assert fact.entity == subject and fact.value == amount
        assert fact.provenance.source == origin
        # A clause-anchored occurrence and a sentence occurrence may have
        # different identifiers. Neither may silently become a state.
        scope = (fact.entity_ref, fact.measure, fact.verb, fact.time, fact.occurrence is None)
        if reference is None:
            reference = scope
        assert scope == reference
        for changed in (question.replace(subject, other),
                        question.replace("did" if other_time == "does" else "does", other_time)):
            assert not solve(statement + " " + changed, reg).answer.committed


@pytest.mark.parametrize("seed", [0, 1, 7])
@pytest.mark.parametrize("mode", ["ask_only", "answerable"])
def test_storage_is_a_typed_measurement_form(project, seed, mode):
    target = "ask/how-many-measure-units-does-entity-verb"
    case = generate_ask_scenario(project, ask_id=target, ask_form="storage", seed=seed, scenario_mode=mode)
    result = solve(case.text, project.registry, retain_ask=True)
    selected = result.matched_ask(project.registry)[0]
    assert (selected.id, selected.question_form) == (target, "storage")
    assert not result.deficiencies()
    assert result.answer.committed == (mode == "answerable")
    if mode == "ask_only":
        assert any(term in case.question for term in ("kilobytes", "megabytes", "gigabytes"))


@pytest.mark.parametrize("statement,question", [
    ("The jar holds 2 gigabytes.", "How many megabytes does the jar hold?"),
    ("The disk holds 2 gigabytes.", "How many megabytes does disk hold?"),
    ("The server holds 2 gigabytes.", "How many megabytes does the other server hold?"),
    ("The drive holds 2 gigabytes.", "How many megabytes did the drive hold?"),
    ("The laptop stores 2 gigabytes.", "How many megabytes does the desktop store?"),
    ("The center holds 2 exabytes.", "How many petabytes did the center hold?"),
    ("The drive holds 2 gigabytes. The drive holds 3 megabytes.", "How many megabytes does the drive hold?"),
])
def test_measurement_cannot_bypass_the_reference(project, statement, question):
    assert not solve(statement + " " + question, project.registry).answer.committed


@pytest.mark.parametrize("holder", ["center", "laptop", "drive"])
def test_storage_holder_is_typed_by_the_predicate_and_unit(project, holder):
    text = f"The {holder} stores 2 gigabytes. How many megabytes does the {holder} store?"
    result = solve(text, project.registry, retain_ask=True)
    assert result.value == 2048
    assert result.matched_ask(project.registry)[0].question_form == "storage"
    fact, = result.store.facts
    assert fact.provenance.source == "arithmetic/stated-data-storage-capacity"
    assert fact.entity == holder


@pytest.mark.parametrize("fold", [False, True])
def test_repeated_operating_setting_is_not_an_event_sum(project, fold):
    reg = project.registry
    if fold:
        reg = reg.without_rule("arithmetic/stated-operating-frequency")
    text = "The radio runs at 2 megahertz. The radio runs at {}. How many kilohertz does the radio run at?"
    result = solve(text.format("2 megahertz"), reg)
    assert result.value == 2000 and result.answer.proof
    if fold:
        assert {fact.provenance.sentence for step in result.answer.proof.steps
                for fact in step.evidence} == {0, 1}
    for other in ("3 megahertz", "4000 kilohertz"):
        assert not solve(text.format(other), reg).answer.committed
    assert solve(text.format("3 megahertz").replace("The radio runs at 3", "The clock runs at 3"), reg).value == 2000


@pytest.mark.parametrize("holder", ["jar", "box"])
def test_container_reference_time_is_not_persistence(project, holder):
    past = f"The {holder} contained 20 coins yesterday. "
    now = f"The {holder} contains 20 coins. "
    question = f"How many coins does the {holder} contain?"
    earlier = question.replace("does", "did")
    assert solve(now + question, project.registry).value == 20
    assert solve(past + earlier.replace("?", " yesterday?"), project.registry).value == 20
    for text in (past + question, now + earlier, now + question.replace("?", " yesterday?"),
                 past + question.replace("?", " today?")):
        assert not solve(text, project.registry).answer.committed


def test_generic_rate_fallback_cannot_supply_an_activity_schedule(project):
    text = "Nora practices 45 minutes a day. How many minutes does Nora practice in 1 week?"
    for reg in (project.registry, project.registry.without_ask("ask/scheduled-activity-duration-direct")):
        assert not solve(text, reg).answer.committed
        assert solve(text.replace("1 week", "3 days"), reg).value == 135


@pytest.mark.parametrize("cadence,expected", [
    ("Nora practices 5 days a week.", 225),
    ("Nora practices 8 days a week.", None),
    ("Nora practices 5 days a week. Nora practices 6 days a week.", None),
    ("Mira practices 5 days a week.", None),
    ("Nora runs 5 days a week.", None),
])
def test_rate_readers_require_the_same_complete_schedule(project, cadence, expected):
    text = f"Nora practices 45 minutes a day. {cadence} How many minutes does Nora practice in 1 week?"
    for reg in (project.registry, project.registry.without_ask("ask/scheduled-activity-duration-direct")):
        result = solve(text, reg)
        assert result.answer.committed == (expected is not None)
        assert result.value == expected
