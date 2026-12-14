"""Probe each refusal at the consumer boundary using real parsed evidence.

Changed questions exercise ordinary grammar. Query and row overrides exercise
inconsistent typed evidence that the curated grammar itself prevents emitting.
"""

from dataclasses import replace

import pytest

from rulekit.kernel.consumers import CONSUMERS
from rulekit.kernel.engine import solve

STAIRS = "In a day, Nora goes up two flights of stairs 4 times and down two flights of stairs 3 times. How many flights of stairs does Nora walk in a day?"
SESSIONS = "Anna spends half an hour twice a day walking her dog. How many minutes does Anna spend on her dog each day?"
EPISODES = "Anna watched 3 episodes of Vega. Vega is 10 minutes. How many minutes did she watch?"
TASKS = ("Nora can clean her room in 10 minutes. Leo takes 4 minutes more than Nora to clean his room. "
         "Mia can clean her room 2 minutes more quickly than Leo. They have to clean their rooms twice a week. "
         "How many minutes do all three spend cleaning their rooms each week?")
SCREENING = "Nora denied half of the 16 students from Ashton. How many students got in?"
CENSUS = "40% of fish are at the surface and the rest are below the surface. Nora counts 6 fish at the surface. How many fish are below the surface?"
VISIBILITY = "The coin is too small to be seen. Is the coin visible?"
EFFECTS = ("One filter removes 50% of particles. Another filter removes 30% of particles. "
           "10% of all particles are removed by both filters. What percentage of particles would be left after using both filters?")
MEMBERSHIPS = ("40% of students play baseball. 30% play tennis. 10% play both. "
               "What percentage play neither sport?")
BOXES = ("Nora ordered flour in two-pound packages from three suppliers. The first supplier delivered 3 packages. "
         "The second supplier delivered 4 packages. All the flour delivered by the three suppliers weighed 20 pounds. "
         "How many packages did the third supplier deliver?")
STOCK = "Anna has 7 red marbles and 4 blue marbles. She gives 2 red marbles to Beth. How many marbles does Anna have left?"
NET = "Anna won $80 in a contest. Anna paid 25% for the tax. Anna paid $4 for the fee. How much did Anna take home?"

# (consumer, reason prefix, base document, replacements in the document, optional typed query overrides)
PROBES = [
    ("inventory-remainder", "one enumerated inventory must identify the requested holder",
     "Calculate the total number of pencils that remain in the box.", []),
    ("total-traversed-segments", "the route and all counted traversals must be identified", STAIRS, [("In a day", "In June")]),
    ("total-traversed-segments", "the segments, route, walker and reporting period must agree", STAIRS, [("walk in a day", "walk in a week")]),
    ("time-on-target", "the activities must share the requested participant", SESSIONS, [("each day?", "each week?")]),
    ("time-on-target", "the session and requested unit must both measure duration", SESSIONS, [], {"unit": "kilogram"}),
    ("installment-duration-total", "every named series needs a count", EPISODES, [("Vega is 10 minutes.", "There are 4 cars.")]),
    ("installment-duration-total", "one participant and a matching length", EPISODES, [("Vega is", "Orion is")]),
    ("installment-duration-total", "the lengths need compatible duration units", EPISODES, [], {"unit": "pound"}),
    ("installment-duration-total", "the question must refer to the participant", EPISODES, [], {"form": "those"}),
    ("installment-duration-total", "the activity must agree with the requested viewing medium", EPISODES,
     [("watched", "read"), ("episodes", "chapters"), ("watch?", "read TV?")]),
    ("group-task-time", "a complete set of task times and a shared schedule", TASKS, [("Nora can clean her room in 10 minutes.", "Nora has 4 birds.")]),
    ("group-task-time", "each participant must perform the same task", TASKS, [("all three", "all four")]),
    ("group-task-time", "a task duration would be negative", TASKS, [("2 minutes more quickly", "20 minutes more quickly")]),
    ("group-task-time", "all comparisons must measure duration", TASKS, [], {"unit": "pound"}),
    ("screened-cohort-total", "each rejection share needs its own complete cohort count", SCREENING, [("Nora denied half of the 16 students from Ashton.", "Nora has 16 students.")]),
    ("screened-cohort-total", "the groups must be distinct and screened", SCREENING, [(" How many", " Nora denied half of the 10 students from Ashton. How many")]),
    ("screened-cohort-total", "the rejection shares must identify whole people", SCREENING, [("16 students", "15 students")]),
    ("visibility-verdict", "a complete visibility statement is required", VISIBILITY, [("too small to be seen", "small")]),
    ("visibility-verdict", "the subject and observation must identify one visibility state", VISIBILITY,
     [("Is the coin", "Is the ball")]),
    ("unseen-population", "a complete population share and its observed count", CENSUS, [("Nora counts 6 fish at the surface.", "Nora has 5 coins.")]),
    ("unseen-population", "the observation must identify one partition and one count", CENSUS, [("Nora counts 6 fish at the surface. ", "")]),
    ("unseen-population", "the count and the question must identify the same population", CENSUS, [("6 fish", "6 frogs")]),
    ("unseen-population", "the observed share implies a fractional population", CENSUS, [("6 fish", "3 fish")]),
    ("unseen-population", "an empty share cannot determine the population", CENSUS,
     [("40%", "100%"), ("6 fish at", "6 fish below")]),
    ("two-set-remainder", "each membership share must have an identified source", MEMBERSHIPS,
     [("30% play tennis.", "Nora has three tickets.")]),
    ("two-set-remainder", "the two distinct groups and their overlap", MEMBERSHIPS,
     [("30% play tennis.", "30% of adults play tennis.")]),
    ("two-set-remainder", "the overlap and question must identify", MEMBERSHIPS, [("neither sport", "neither instrument")]),
    ("two-set-remainder", "an included group must lie entirely",
     "60% of adults own books. 30% own novels. 10% own both. What percentage own neither?", []),
    ("two-set-remainder", "the two effects and their overlap must refer to one population", EFFECTS, [("10% of all particles are removed by both filters.", "There are 4 tickets.")]),
    ("two-set-remainder", "both removals must identify the same target", EFFECTS, [("Another filter removes 30% of particles. ", "")]),
    ("two-set-remainder", "the stated intersection is incompatible", EFFECTS, [("10%", "45%")]),
    ("remaining-supplier-packages", "all suppliers, container sizes and measured deliveries", BOXES, [("The second supplier delivered 4 packages.", "Nora has four coats.")]),
    ("remaining-supplier-packages", "one container specification and one measured whole", BOXES, [("All the flour delivered by the three suppliers weighed 20 pounds. ", "")]),
    ("remaining-supplier-packages", "the order must identify a single purchaser", BOXES, [("Nora ordered", "She ordered")]),
    ("remaining-supplier-packages", "the total and the requested supplier must identify", BOXES, [("the flour delivered", "the sugar delivered")]),
    ("remaining-supplier-packages", "the shipment must belong to a member", BOXES, [("The second supplier", "The fourth supplier")]),
    ("remaining-supplier-packages", "each other supplier needs one identified container count", BOXES, [("The second supplier", "The first supplier")]),
    ("remaining-supplier-packages", "the requested supplier must be the only missing contribution", BOXES, [("The second supplier delivered 4 packages. ", "")]),
    ("remaining-supplier-packages", "the measured shipment must consist of whole containers", BOXES, [("20 pounds", "21 pounds")]),
    ("remaining-supplier-packages", "the known container counts exceed the shipment", BOXES, [("20 pounds", "12 pounds")]),
    ("owned-inventory-remainder", "one opening inventory must identify the giver", STOCK,
     [("Anna has 7 red marbles and 4 blue marbles. She gives", "Anna gives")]),
    ("owned-inventory-remainder", "the opening must enumerate the holder's subtypes", STOCK, [("Anna has 7 red marbles and 4 blue marbles", "Anna bought 7 red marbles and 4 blue marbles")]),
    ("owned-inventory-remainder", "the question must concern the holder who gave away", STOCK, [("does Anna", "does Beth")]),
    ("owned-inventory-remainder", "the returning subject must identify the giver", STOCK, [("does Anna", "does he")]),
    ("net-proceeds", "net proceeds need one receipt and distinct deductions", NET, [("Anna paid $4", "Bob paid $4")]),
    ("net-proceeds", "a deduction uses an incompatible currency", NET, [("$4", "£4")]),
    ("net-proceeds", "specify whether the percentage applies before or after", NET,
     [("25% for the tax. Anna paid $4 for the fee", "$4 for the fee. Anna paid 25% for the tax")]),
]


@pytest.mark.parametrize("probe", PROBES, ids=lambda p: p[0] + "-" + p[1].split()[-1])
def test_consumer_refusal(registry, monkeypatch, probe):
    consumer, reason, text, changes, *override = probe
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    handler = CONSUMERS[consumer]
    reached = []

    def checked(ctx):
        reached.append(True)
        if override:
            ctx = replace(ctx, query={**ctx.query, **override[0]})
        result = handler(ctx)
        assert not result.committed
        assert result.reason.startswith(reason), result.reason
        return result

    monkeypatch.setitem(CONSUMERS, consumer, checked)
    solve(text, registry)
    assert reached, "question did not reach its consumer"
