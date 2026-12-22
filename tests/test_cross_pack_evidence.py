"""A broad logical description cannot decide a quantitative scope by accident."""
from dataclasses import replace

import pytest

from rulekit.data.project import load_project
from rulekit.data.registry import compile_registry
from rulekit.kernel.engine import solve
from rulekit.kernel.facts import FactStore
from rulekit.kernel.model import Atom, BatchEvidence, QuantityEventContext, Relation
from rulekit.kernel.patterns import subsumes


@pytest.fixture(scope="module")
def mixed():
    return load_project("projects/scratch").registry


@pytest.fixture(scope="module")
def arithmetic():
    # Same vocabulary, physics, user and arithmetic packs, without logic.
    project = load_project("projects/scratch")
    return compile_registry([pack for pack in project.packs if pack.name != "logic"])


def test_incidental_determiner_does_not_erase_a_site_or_supply_an_amount(mixed, arithmetic):
    premise = "Mira read books in the park. "
    question = "How many books did Mira read in the park?"
    base = solve(premise + question, arithmetic)
    result = solve(premise + question, mixed)
    event, = result.store.by_kind(QuantityEventContext)
    assert (event.entity, event.measure, event.place) == ("mira", "book", "park")
    assert list(base.store.by_kind(QuantityEventContext)) == [event]
    assert not base.answer.committed and not result.answer.committed
    assert solve(premise + "Is it true that Mira read books in the park?", mixed).value == "yes"

    matches = {hit.match.rule.id: hit.match for hit in result.document.rule_results[0]}
    logical = matches["logic/ground-verbal"]
    activity = matches["arithmetic/located-quantity-event-context"]
    extra = set(logical.consumed) - set(activity.consumed)
    assert extra and extra <= logical.incidental_units()
    assert not subsumes(logical, activity, mixed)
    assert not subsumes(activity, logical, mixed)


@pytest.mark.parametrize("tracing", [False, True])
def test_comparison_and_ground_proposition_both_survive(mixed, arithmetic, tracing):
    text = "Nora bought 3 more books than Mira. "
    question = "How many more books did Nora buy than Mira?"
    result = solve(text + question, mixed, tracing=tracing)
    assert result.value == solve(text + question, arithmetic).value == 3
    relation, = result.store.by_kind(Relation)
    assert (relation.subject, relation.standard, relation.measure) == ("nora", "mira", "book")
    assert list(result.store.by_kind(Atom))
    echo = text + "Is it true that Nora bought 3 more books than Mira?"
    assert solve(echo, mixed, tracing=tracing).value == "yes"
    assert not solve(echo.replace("books than Mira?", "cards than Mira?"), mixed).answer.committed


@pytest.mark.parametrize("base,comparison,requested,rival", [
    ("in the library", "in the library than Nora", "in the library", "at the market"),
    ("on Monday", "on Tuesday than Nora on Monday", "on Tuesday", "on Friday"),
])
def test_logic_does_not_transfer_location_or_time(mixed, arithmetic, base, comparison, requested, rival):
    def read(reg, source, target):
        return solve(f"Nora sold 6 books {source}. Mira sold 4 more books {comparison}. "
                     f"How many books did Mira sell {target}?", reg)
    for reg in (arithmetic, mixed):
        assert read(reg, base, requested).value == 10
        assert not read(reg, rival, requested).answer.committed
        assert not read(reg, base, rival).answer.committed


OBSERVATION = (
    "Mira was counting ducks in the pond. She noticed that half of the ducks are above "
    "the waterline and the rest are too far below the waterline to be seen. "
    "Mira sees 11 ducks. How many ducks are hidden?"
)


def test_counting_context_and_report_keep_one_observer_and_two_logic_readings(mixed, arithmetic):
    def confirmed(reg):
        pending = solve(OBSERVATION, reg).answer
        assert not pending.committed
        option, = pending.clarification.options
        return solve(OBSERVATION, reg, interpretation=option.id)
    base = confirmed(arithmetic)
    result = confirmed(mixed)
    assert base.value == result.value == 11
    assert result.answer.assumptions == base.answer.assumptions
    rows = list(result.store.by_kind(BatchEvidence))
    assert rows == list(base.store.by_kind(BatchEvidence))
    assert [(r.entity, r.measure, r.container) for r in rows] == [
        ("mira", "duck", "pond"), ("mira", "duck", "waterline"), ("mira", "duck", ""),
    ]
    assert {a.provenance.sentence for a in result.store.by_kind(Atom)} == {0, 1}
    assert solve("Mira was counting ducks in the pond. "
                 "Is it true that Mira was counting ducks in the pond?", mixed).value == "yes"


@pytest.mark.parametrize("old,new", [
    ("Mira sees", "Nora sees"),
    ("11 ducks", "11 frogs"),
    ("counting ducks", "counting fish"),
    ("below the waterline", "below the surface"),
    ("Mira sees 11 ducks.", "Mira sees 11 ducks. Mira sees 7 ducks."),
    ("Mira was counting", "Mira reads books. Mira was counting"),
])
def test_competing_observations_and_extra_statements_still_decline(mixed, old, new):
    assert not solve(OBSERVATION.replace(old, new), mixed).answer.committed


def test_only_a_coextensive_positive_description_can_annotate_a_batch(mixed):
    result = solve(OBSERVATION, mixed)
    hits = result.document.rule_results[0]
    context = next(h for h in hits if isinstance(h.facts[0], BatchEvidence))
    description = next(h for h in hits if isinstance(h.facts[0], Atom))
    atom, = description.facts
    wider = replace(description.match, consumed=(*description.match.consumed, -1))
    for alternative in (
        replace(description, facts=[replace(atom, polarity=False)]),
        replace(description, facts=[replace(atom, entity="nora")]),
        replace(description, match=wider),
    ):
        store = FactStore()
        store.admit_sentence([context, alternative], [], mixed)
        assert not store.batch_descriptions
