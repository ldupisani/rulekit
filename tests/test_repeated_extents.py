"""Repeated activities preserve their participant, period, route and duration units."""

import pytest

from rulekit.kernel.engine import solve


def check(text, registry, expected):
    result = solve(text, registry)
    assert result.answer.value == expected, result.answer.reason
    if expected is not None:
        assert not result.deficiencies()
    return result.answer


def test_segment_extent_counts_only_traversals(registry):
    text = ("In a day, Nora goes up two flights of stairs 4 times and down the two flights of stairs 3 times. "
            "How many flights of stairs does Nora walk in a day?")
    check(text, registry, 14)
    repeated = check(text.replace("down the", "down the the"), registry, None)
    assert "Remove" in repeated.reason and "the" in repeated.reason
    check(text.replace("walk in a day", "walk in a week"), registry, None)


def test_joint_activity_is_one_session(registry):
    text = ("Alice spends half an hour twice a week walking and playing with her cat. "
            "Alice spends a quarter of an hour every week feeding her cat. "
            "How many minutes does Alice spend on her cat each week?")
    check(text, registry, 75)
    check(text.replace("feeding her cat", "feeding her dog"), registry, None)
    check(text.replace("every week", "every day"), registry, None)


def test_independent_installment_counts_and_lengths(registry):
    text = ("Anna watched 3 episodes of Orion. Anna watched 2 episodes of Vega. "
            "Orion is 12 minutes. Vega is twice as long as Orion. How many minutes did Anna watch?")
    check(text, registry, 84)
    check(text.replace("Anna watched 2", "Ben watched 2"), registry, None)
    check(text.replace("as Orion", "as Pluto"), registry, None)
    reading = text.replace("watched", "read").replace("episodes", "chapters").replace("watch?", "read?")
    check(reading, registry, 84)
    check(reading.replace("read?", "read TV?"), registry, None)
    check(text.replace("episodes", "chapters"), registry, None)


@pytest.mark.parametrize("activity,participle,target", [("clean", "cleaning", "room"), ("wash", "washing", "car")])
def test_times_relative_to_other_participants(registry, activity, participle, target):
    text = (f"Alice can {activity} her {target} in 10 minutes. "
            f"Beth takes 5 minutes more than Alice to {activity} her {target}. "
            f"Carl can {activity} his {target} 2 minutes more quickly than Beth. "
            f"They have to {activity} their {target}s twice a week. "
            f"How many minutes do all three spend {participle} their {target}s each week?")
    check(text, registry, 76)
    check(text.replace("all three", "all four"), registry, None)
    check(text.replace("2 minutes more quickly", "20 minutes more quickly"), registry, None)
    # A group can share one target. Its schedule gives no individual workload.
    check(text.replace(f"{target}s twice", f"{target} twice"), registry, None)
    check(text.replace(f"{target}s each", f"{target} each"), registry, None)
    check(text.replace(f"their {target}s", f"their {target}"), registry, None)


def test_group_recurrence_needs_matching_personal_tasks(registry):
    times = ("Alice can feed her jay in 10 seconds. Beth can feed her jay in 5 seconds. "
             "Carl can feed his jay in 3 seconds. ")
    schedule = "They have to feed their jays once a minute. "
    question = "How many seconds do all three spend feeding their jays each minute?"
    check(times + schedule + question, registry, 18)
    check(times + schedule.replace("once a minute", "three times an hour")
          + question.replace("each minute", "every hour"), registry, 54)
    for target in ("his jay", "his jays", "their jay", "their jays together", "their blue jays"):
        check(times + schedule.replace("their jays", target) + question, registry, None)
    check(times.replace("his jay", "his dog") + schedule + question, registry, None)
    check(schedule + question, registry, None)
    check(times + schedule.replace("once", "double") + question, registry, None)
    for word, invalid in (("seconds", "second"), ("spend", "spent"), ("spend", "pay"), ("minute", "minutes")):
        check(times + schedule + question.replace(word, invalid), registry, None)
