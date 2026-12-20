"""A site can frame an activity without stating its amount or destination."""
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_candidate
from rulekit.kernel.engine import solve
from rulekit.kernel.model import Quantity, QuantityEventContext
from rulekit.lint.checks import _excluded_preferences


RULE = "arithmetic/located-quantity-event-context"


@pytest.fixture(scope="module")
def project():
    return load_project(Path(__file__).resolve().parents[1] / "projects" / "curated")


@pytest.mark.parametrize("text", [
    "The butterfly buys kj at the restaurant.",
    "The coworker repainted workdays in the pharmacy.",
    # Change one role at a time so a second defect cannot hide a missing guard.
    "The butterfly buys books at the store.",
    "The client buys kj at the store.",
    "The dog sold books at the store.",
    "The butterfly reads books at the store.",
    "Mira collected workdays at the park.",
    "Mira received workdays at the park.",
    "Mira added workdays at the park.",
    "The technician brought sports at the camp.",
    "The athlete caught chairs in the park.",
    "Mira drank plates at the restaurant.",
    "The dog caught buses at the station.",
    "The coworker repainted minutes in the school.",
    "The coworker repainted chairs to the school.",
    "The coworker repainted chairs on the pharmacy.",
    "The coworker repainted some chairs in the school.",
    "The coworker repainted 3 chairs in the school.",
])
def test_unsupported_roles_do_not_assert_a_located_context(project, text):
    result = solve(text, project.registry)
    assert not result.store.by_kind(QuantityEventContext), result.store.facts
    assert all(h.match.rule.id != RULE for h in result.document.rule_results.get(0, ()))


@pytest.mark.parametrize("text,actor,verb,item,place", [
    ("The coworker repainted shelves in the pharmacy.", "coworker", "repaint", "shelf", "pharmacy"),
    ("Mira repainted walls in the school.", "mira", "repaint", "wall", "school"),
    ("Mira purchased cards at the post office.", "mira", "purchase", "card", "post office"),
    ("The client buys books at the store.", "client", "buy", "book", "store"),
    ("The dog caught balls in the park.", "dog", "catch", "ball", "park"),
    ("The cat caught mice at the farm.", "cat", "catch", "mouse", "farm"),
    ("Mira caught buses at the station.", "mira", "catch", "bus", "station"),
    ("Mira read books in the library.", "mira", "read", "book", "library"),
    ("Mira paid bills at the office.", "mira", "pay", "bill", "office"),
    ("Mira collected cards at the park.", "mira", "collect", "card", "park"),
    ("Mira received books at the park.", "mira", "receive", "book", "park"),
    ("Mira added chairs at the school.", "mira", "add", "chair", "school"),
    ("Mira sold cars at the factory.", "mira", "sell", "car", "factory"),
    ("Mira ordered apples at the store.", "mira", "order", "apple", "store"),
    ("Mira traded books at the store.", "mira", "trade", "book", "store"),
    ("The dog brought balls at the park.", "dog", "bring", "ball", "park"),
    ("Mira arranged chairs at the school.", "mira", "arrange", "chair", "school"),
    ("Mira drank juices at the restaurant.", "mira", "drink", "juice", "restaurant"),
    ("Mira got books at the store.", "mira", "get", "book", "store"),
    ("Mira picked apples at the farm.", "mira", "pick", "apple", "farm"),
    ("The students leave books at the store.", "student", "leave", "book", "store"),
    ("Mira lost books at the store.", "mira", "lose", "book", "store"),
    ("The athlete broke chairs at the school.", "athlete", "broke", "chair", "school"),
    ("Mira spent dollars at the mall.", "mira", "spend", "dollar", "mall"),
    ("The rabbit ate carrots at the farm.", "rabbit", "eat", "carrot", "farm"),
])
def test_role_and_site_stay_on_the_uncounted_event(project, text, actor, verb, item, place):
    result = solve(text, project.registry)
    fact, = result.store.by_kind(QuantityEventContext)
    assert fact.provenance.source == RULE and fact.provenance.sentence == 0
    assert (fact.entity, fact.verb, fact.measure, fact.place) == (actor, verb, item, place)
    assert not result.store.by_kind(Quantity)
    assert not result.deficiencies()


def test_activity_preferences_have_valid_alternatives(project):
    reg = project.registry
    rule = next(r for r in reg.rules if r.id == RULE)
    excluded = set()
    for text in rule.generation_where_examples:
        outside = _excluded_preferences(rule, reg, text)
        assert outside, text
        excluded.update(outside)
        assert solve(text, reg).store.by_kind(QuantityEventContext), text
    assert excluded == set(range(1, len(rule.generation_where) + 1))


def test_strict_generation_varies_activity_and_venue(project):
    activities, sites = set(), set()
    for seed in range(16):
        sample = generate_candidate(project, rule_id=RULE, seed=seed, generation_mode="strict")
        assert sample.target_status == "matched" and sample.clean_reading, sample.sentence
        fact, = solve(sample.sentence, project.registry).store.by_kind(QuantityEventContext)
        verb = fact.verb
        if project.registry.word_in_category(verb, "count_lookup_action"):
            assert project.registry.word_in_category(fact.place, "sales_venue")
            verb = "transaction"
        activities.add(verb)
        sites.add(fact.place)
    assert {"transaction", "repaint", "catch", "read"} <= activities
    assert len(sites) >= 4
