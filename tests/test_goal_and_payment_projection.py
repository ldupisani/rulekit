"""A reporting period, a make-up policy and a payment horizon have separate owners."""

from dataclasses import replace

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def reg():
    return load_project("projects/curated").registry


WORK = "On Sunday, Lena did 4 laps. "
NEXT = "How many laps would Lena have to do on Monday to meet her minimum goal"
CARRY = " and make up for the ones she did not do?"


@pytest.mark.parametrize("target", ["daily goal is 12 laps", "goal is 12 laps per day"])
def test_cadence_never_supplies_a_make_up_instruction(reg, target):
    story = f"Lena's {target}. " + WORK + NEXT
    direct = solve(story + CARRY, reg)
    assert direct.value == 20 and not direct.answer.assumptions
    proof = direct.answer.proof
    assert dict(proof.query.fields)["day"] == "monday"
    assert dict(proof.steps[-1].conclusion.fields)["policy"] == "question"
    assert [r.provenance.sentence for r in proof.steps[-1].evidence] == [0, 1]
    assert dict(proof.steps[0].conclusion.fields)["day"] == "sunday"
    assert [c.kind for c in direct.question_frame.clauses] == ["carry-shortfall"]

    implicit = story + "?"
    convention = solve(implicit, reg).answer
    assert convention.value == 20
    assert [a.id for a in convention.assumptions] == ["shortfall-carryover"]
    ordinary = replace(reg, assumption_reading="ordinary")
    for registry, mode in ((ordinary, None), (reg, "review-assumptions")):
        pending = solve(implicit, registry, interpretation=mode).answer
        assert not pending.committed
        carry, fresh = pending.clarification.options
        for option, expected in ((carry, 20), (fresh, 12)):
            confirmed = solve(implicit, registry, interpretation=option.id).answer
            assert confirmed.value == expected
            assert confirmed.assumptions[0].origin == "confirmed"
            assert dict(confirmed.proof.steps[0].conclusion.fields)["origin"] == "confirmed"
            stale = solve(story + CARRY, registry, interpretation=option.id, retain_ask=True)
            assert stale.matched_ask(registry)[1]["consumer"] == "recurring-goal-shortfall"
            assert stale.answer.kind == "decline" and stale.answer.value is None
            assert stale.answer.reason == "the selected daily policy no longer applies"
            for changed in (implicit.replace("4 laps", "5 laps"), implicit.replace("Lena", "Nora")):
                assert not solve(changed, registry, interpretation=option.id).answer.committed


def test_unqualified_cadence_and_deadline_are_independent(reg):
    story = "Lena's workout goal is 12 laps. " + WORK + NEXT
    assert [a.id for a in solve(story + CARRY, reg).answer.assumptions] == ["daily-goal-recurrence"]
    assert [a.id for a in solve(story + "?", reg).answer.assumptions] == [
        "daily-goal-recurrence", "shortfall-carryover"
    ]
    intention = ("Lena's daily goal is 12 laps. On Sunday, Lena was only able to do 4 laps, "
                 "so she decided that she would make up for the rest on Monday. ")
    explicit = solve(intention + NEXT + "?", reg).answer
    assert explicit.value == 20 and not explicit.assumptions
    assert dict(explicit.proof.steps[-1].conclusion.fields)["policy"] == "intention"
    assert solve(intention + NEXT + CARRY, reg).value == 20
    other = solve(intention.replace("on Monday", "on Tuesday") + NEXT + "?", reg).answer
    assert [a.id for a in other.assumptions] == ["shortfall-carryover"]
    for amount in (12, 15):
        met = solve((story + "?").replace("4 laps", f"{amount} laps"), reg).answer
        assert met.value == 12
        assert [a.id for a in met.assumptions] == ["daily-goal-recurrence"]


QUOTE = "Lena planned to buy a desk for $300. "
POLICY = "A store accepts payment of $30 per month if a 10% down payment is made. "
ASK = "How much will Lena's balance be after 4 months of payments?"


def test_horizon_deposit_and_assumption_belong_to_one_projection(reg):
    opening = QUOTE + POLICY
    text = opening + ASK
    ordinary = solve(text, reg).answer
    assert ordinary.value == 300 - 30 - 4 * 30
    assert [a.id for a in ordinary.assumptions] == ["closed-finance-charges"]
    assert dict(ordinary.proof.query.fields)["elapsed"] == 4
    assert dict(ordinary.proof.steps[-2].conclusion.fields)["periods"] == 4
    assert [f.provenance.sentence for f in ordinary.proof.steps[-1].evidence] == [0, 1, 1]
    choice, = solve(text, reg, interpretation="review-assumptions").answer.clarification.options
    assert solve(text, reg, interpretation=choice.id).value == 150
    later = text.replace("4 months", "5 months")
    assert not solve(later, reg, interpretation=choice.id).answer.committed
    assert solve(later, reg).value == 120
    extra = opening + "If Lena wants to pay an extra $10 for the deposit, " + ASK.lower().replace("lena", "Lena")
    local = solve(extra, reg)
    assert local.value == 140
    assert local.question_frame.owns(local.answer.proof.steps[-1].evidence[-1].provenance)
    assert not solve(extra.replace("If Lena", "If Mira"), reg).answer.committed
    assert solve(text, reg).value == 150
    assert solve(text.replace("4 months", "9 months"), reg).value == 0
    for bad in (text.replace("4 months", "10 months"), text.replace("4 months", "1.5 months"),
                text.replace("4 months", "3 weeks"), text.replace("Lena's", "Mira's"),
                text.replace("$30 per", "£30 per"), QUOTE + text, POLICY + text):
        assert not solve(bad, reg).answer.committed, bad
