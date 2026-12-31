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
    ("how-many-data-units-does-device-hold", ("kilobytes", "megabytes", "gigabytes")),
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
        registries.extend((reg.without_ask("ask/how-many-data-units-does-device-hold"), origin)
                          for reg, origin in registries[:])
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
