"""Synthetic evidence for independent behavior of overlapping ask families."""
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.validation import reader_overlaps
from rulekit.validation.reader_overlaps import Overlaps, contrast_error

ROOT = Path("projects/curated")
CONTRACT = Overlaps.read(ROOT)


@pytest.fixture(scope="module")
def registry():
    return load_project(ROOT).registry


def test_each_overlap_has_a_scope_control(registry):
    assert CONTRACT.asks.keys() == CONTRACT.contrasts.keys()
    premises = {rule.id for rule in registry.rules}
    assert CONTRACT.premises.keys() <= premises
    assert CONTRACT.protected_declines.keys() <= premises
    for readers in CONTRACT.premise_risks.values():
        assert set(readers) <= premises
    ids = {ask.id for ask in registry.asks}
    for reader, alternatives in CONTRACT.asks.items():
        assert alternatives and reader not in alternatives
        assert alternatives.keys() <= ids


def test_removal_audit_flags_new_and_stale_readers(monkeypatch):
    project = load_project(ROOT)
    reader = "ask/calculation-conversion"
    alternate = "ask/unit-convert-how-many-in"
    task = "arithmetic/stated-task-target"
    cases = [
        ("review", reader, None, "How many kilobytes are in 6 megabytes?", 6144, {}),
        ("direct", "ask/how-many-left-entityless", task, CONTRACT.protected_declines[task][0], None, {}),
    ]
    monkeypatch.setattr(reader_overlaps, "_cases", lambda project: cases)
    contract = Overlaps(asks={reader: {alternate: ["scope_changed"]}},
                        contrasts={reader: CONTRACT.contrasts[reader]}, premises={},
                        premise_risks={}, protected_declines=CONTRACT.protected_declines)
    report = reader_overlaps.audit(project, contract)
    assert report["issues"] == []
    assert report["counts"]["premise_lost_decline"] == 1
    assert "assumptions" in report["observations"][0]["differences"]
    contract.asks[reader][alternate] = ["same_contract"]
    contract.protected_declines = {}
    issues = reader_overlaps.audit(project, contract)["issues"]
    assert any("ask new" in issue for issue in issues)
    assert any("ask stale" in issue for issue in issues)
    assert any("protected decline new" in issue for issue in issues)


@pytest.mark.parametrize("reader", sorted(CONTRACT.contrasts))
def test_distinguishing_example(registry, reader):
    assert contrast_error(registry, reader, CONTRACT.contrasts[reader]) is None


def test_removal_must_actually_distinguish_the_reader(registry):
    from rulekit.validation.reader_overlaps import Contrast

    reader = "ask/how-many-entity-start-state"
    control = Contrast(text="Tomas has 30 red grapes. Tomas has 6 green grapes. "
                           "How many red grapes did Tomas have in the beginning?", expected=30)
    assert "no longer demonstrates" in contrast_error(registry, reader, control)


def test_equal_conversion_preserves_distinguishing_contract(registry):
    from rulekit.generation.ask_verification import compare_readings
    from rulekit.kernel.engine import solve

    text = "How many kilobytes are in 6 megabytes?"
    reduced = registry.without_ask("ask/calculation-conversion")
    primary, fallback = (solve(text, reg, retain_ask=True) for reg in (registry, reduced))
    assert primary.value == fallback.value == 6144
    assert primary.answer.exact_value == "6144"
    assert [a.id for a in primary.answer.assumptions] == ["storage-binary"]
    change = compare_readings(primary, primary.matched_ask(registry), fallback, fallback.matched_ask(reduced))
    assert change.status == "scope_changed"
    assert {"proof", "assumptions", "exact_value"} <= set(change.differences)


def test_dated_container_count_selects_one_observation(registry):
    from rulekit.kernel.engine import solve

    earlier = "The jar contained 20 coins yesterday. "
    later = "The jar contains 3 coins today. "
    for text in (earlier + later, later + earlier):
        assert solve(text + "How many coins did the jar contain yesterday?", registry).value == 20
        assert solve(text + "How many coins does the jar contain today?", registry).value == 3
        assert not solve(text + "How many coins does the jar contain yesterday?", registry).answer.committed
        assert not solve(text + "How many coins does the box contain today?", registry).answer.committed
    conflict = earlier + earlier.replace("20", "12")
    assert not solve(conflict + "How many coins did the jar contain yesterday?", registry).answer.committed


@pytest.mark.parametrize("quantity,source", [
    ("8 dollars", "arithmetic/stated-currency-holding"),
    ("8 apples", "arithmetic/stated-count-holding"),
])
def test_holding_variants_preserve_their_independent_contracts(registry, quantity, source):
    from rulekit.kernel.engine import solve

    unit = quantity.split()[-1]
    result = solve(f"Mira has {quantity}. How many {unit} does Mira have?", registry)
    assert result.value == 8
    fact, = result.store.facts
    assert fact.provenance.source == source and fact.is_state
    rule = next(r for r in registry.rules if r.id == source)
    assert rule.question_assumption == (unit == "apples")
