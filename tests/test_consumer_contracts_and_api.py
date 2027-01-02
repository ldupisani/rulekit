"""Tests for declarative ConsumerContract enforcement and the public rulekit API."""

from __future__ import annotations

from pathlib import Path

from rulekit import Answer, Project, Registry, Result, analyze, load_project, solve
from rulekit.kernel.consumers import (
    CONSUMERS,
    CONSUMER_CONTRACTS,
    DECLARED_BATCH_KINDS,
    INTERNAL_CONSUMERS,
    ConsumerContext,
    consumer,
    dispatch_consumer,
)
from rulekit.kernel.evaluate import ArithmeticLog
from rulekit.kernel.facts import FactStore
from rulekit.kernel.model import BatchEvidence, Provenance, Quantity, Reading


def test_facades_preserve_the_original_types_and_workbench():
    from rulekit import generation
    from rulekit.generation import workbench
    from rulekit.kernel import model
    from rulekit.kernel.models import logic

    for facade, owner, names in (
        (model, logic, ("Generic", "UnresolvedClassClaim", "GroupClaim")),
        (generation, workbench, ("GenerationWorkbench", "build_review_record_from_candidate")),
    ):
        assert set(names) <= set(facade.__all__)
        assert all(hasattr(facade, name) for name in facade.__all__)
        for name in names:
            assert getattr(facade, name) is getattr(owner, name)


def test_saturation_preserves_plugin_and_helper_identity():
    from rulekit.kernel import saturate, synthesizers
    from rulekit.kernel.synthesizers import containers, logic, partitions, relations

    assert saturate.PLUGINS is synthesizers.PLUGINS
    for owner, name in (
        (containers, "_distributive_rate_source"),
        (logic, "_class_scope_compatible"),
        (partitions, "_resolve_collection_holder"),
        (relations, "_ANAPHOR_PRICE_STANDARD"),
    ):
        assert getattr(saturate, name) is getattr(owner, name)
    assert saturate.PLUGINS["synth/relation-to-quantity"] is relations._relations_synth


def test_public_facade_solves_and_analyzes():
    project = load_project(Path("projects/curated"))
    assert isinstance(project, Project)
    assert isinstance(project.registry, Registry)

    reading = analyze("Aven has 4 apples.", project.registry)
    assert isinstance(reading, Reading)

    result = solve(
        "Aven has 4 apples. Mara gives Aven 3 apples. How many apples does Aven have?",
        project.registry,
    )
    assert isinstance(result, Result)
    assert isinstance(result.answer, Answer)
    assert result.value == 7


def test_internal_and_batch_kind_declarations_are_registered():
    assert "recipient-stock-reconstruction" in INTERNAL_CONSUMERS
    assert "ordinal-material-context" in DECLARED_BATCH_KINDS
    assert "unit-plan-dispatch-context" in DECLARED_BATCH_KINDS
    assert "cyclic-saving-average" in CONSUMER_CONTRACTS
    assert CONSUMER_CONTRACTS["cyclic-saving-average"].require_clean_store is True


def test_dispatch_consumer_enforces_declarative_contracts(monkeypatch):
    name = "test-declarative-contract-consumer"
    called = []

    monkeypatch.setitem(CONSUMERS, name, None)
    del CONSUMERS[name]
    monkeypatch.delitem(CONSUMER_CONTRACTS, name, raising=False)

    @consumer(
        name,
        batch_kinds=(), fact_kinds=(),
        allowed_fact_kinds=(BatchEvidence,),
        require_clean_store=True,
        require_no_assumptions=True,
        contract_decline_reason="custom contract failure",
    )
    def _handler(ctx):
        called.append(ctx)
        return Answer("number", 42.0, "ok")

    try:
        reg = load_project(Path("projects/curated")).registry
        q = Reading("How many?")

        # Disallowed fact kind triggers contract decline before handler runs
        bad_kind_store = FactStore(
            facts=[
                Quantity(
                    provenance=Provenance("r", 0),
                    entity="aven",
                    measure="apple",
                    value=3.0,
                    verb="have",
                )
            ]
        )
        ans = dispatch_consumer(
            name,
            ConsumerContext(
                query={}, question=q, store=bad_kind_store, reg=reg,
                log=ArithmeticLog(), match=None, ask=None,
            ),
        )
        assert ans.kind == "decline"
        assert ans.reason == "custom contract failure"
        assert not called

        # Assumption fact triggers require_no_assumptions
        assumption_store = FactStore(
            facts=[
                BatchEvidence(
                    provenance=Provenance("r", 0, assumption=True),
                    kind="demo",
                    entity="aven",
                    measure="apple",
                    value=3.0,
                    position=0,
                )
            ]
        )
        ans2 = dispatch_consumer(
            name,
            ConsumerContext(
                query={}, question=q, store=assumption_store, reg=reg,
                log=ArithmeticLog(), match=None, ask=None,
            ),
        )
        assert ans2.kind == "decline"
        assert ans2.reason == "custom contract failure"
        assert not called

        # Valid store passes contract and reaches handler
        good_store = FactStore(
            facts=[
                BatchEvidence(
                    provenance=Provenance("r", 0, assumption=False),
                    kind="demo",
                    entity="aven",
                    measure="apple",
                    value=3.0,
                    position=0,
                )
            ]
        )
        ans3 = dispatch_consumer(
            name,
            ConsumerContext(
                query={}, question=q, store=good_store, reg=reg,
                log=ArithmeticLog(), match=None, ask=None,
            ),
        )
        assert ans3.kind == "number"
        assert ans3.value == 42.0
        assert len(called) == 1
    finally:
        CONSUMERS.pop(name, None)
        CONSUMER_CONTRACTS.pop(name, None)
