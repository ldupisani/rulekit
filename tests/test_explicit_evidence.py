"""Evidence ownership and routing across built-in consumers."""

import inspect

import pytest

from rulekit.kernel.consumers import CONSUMER_CONTRACTS, CONSUMERS
from rulekit.kernel.evidence_contract import Evidence, evidence_selector


def test_selector_dependencies_separate_inputs_from_checks():
    @evidence_selector(
        Evidence(("size",), ("Quantity",), supporting=("holder",), guards=("conflict",))
    )
    def size(ctx):
        pass

    reads = Evidence((), (), triggers=("distinctive",), selectors=(size,))
    assert reads.kinds() == ("size", "holder")
    assert reads.fact_names() == ("Quantity",)
    assert set(reads.kinds(include_checks=True)) == {"size", "holder", "distinctive", "conflict"}
    with pytest.raises(ValueError, match="Unregistered"):
        Evidence((), (), selectors=(lambda ctx: None,))


def test_account_registration_retains_function_and_trigger():
    handler = CONSUMERS["consumption-loads"]
    assert inspect.unwrap(handler).__name__ == "consumption_loads"
    assert inspect.unwrap(handler) is not handler
    assert CONSUMER_CONTRACTS["consumption-loads"].evidence.triggers == ("processing-capacity",)


def test_runtime_audit_separates_projection_and_parent_and_excludes_guards():
    from types import SimpleNamespace

    from rulekit.kernel.evaluate import ArithmeticLog
    from rulekit.kernel.evidence_contract import invoke, record_batch_read, trace_evidence

    ctx = SimpleNamespace(log=ArithmeticLog(), query={})

    def child(ctx):
        record_batch_read("gate")
        ctx.log.consumed_batch_keys.add(("batch-evidence", 1, 3, "child"))

    def parent(ctx):
        invoke("sample", "projection", child, Evidence((), (), guards=("gate",)), ctx)

    with trace_evidence() as events:
        invoke("sample", "direct", parent, Evidence(("child",), ()), ctx)
    outer, inner = events
    assert not outer.credited
    assert inner.missing() == {"child"}


def test_role_selection_has_no_cross_product():
    reads = Evidence(
        (),
        (),
        branch="role",
        cases=(
            ("annual", Evidence(("duration",), ())),
            ("daily", Evidence(("rate",), ())),
        ),
    )
    assert reads.kinds({"role": "daily"}) == ("rate",)
    assert reads.kinds({"role": "other"}) == ()
    assert set(reads.kinds()) == {"duration", "rate"}


def test_audit_sees_variable_reads_and_wrapped_accounts():
    from rulekit.lint.consumer_audit import inspect_handler

    assert "circle-measure" in inspect_handler(CONSUMERS["geometry"]).batch_kinds
    assert "group-size" in inspect_handler(CONSUMERS["consumption-loads"]).batch_kinds
    assert "duration-relative" in inspect_handler(CONSUMERS["stated-duration"]).batch_kinds
    assert "population" not in inspect_handler(CONSUMERS["indexed-path"]).batch_kinds


def test_quantity_account_inputs_and_selector_ownership():
    reads = CONSUMER_CONTRACTS["consumption-loads"].evidence
    assert {"group-size", "group-period", "per-person-consumption", "processing-capacity"} <= set(
        reads.kinds()
    )
    headcount = CONSUMER_CONTRACTS["group-headcount"].evidence
    purchase = CONSUMER_CONTRACTS["cohort-purchase"].evidence
    assert headcount.selectors == purchase.selectors
    assert "group-member-measurement" in purchase.kinds()
    assert "group-tender" not in headcount.kinds()
    assert "Price" in purchase.facts
    assert all(
        CONSUMERS[k].__module__.startswith("rulekit.domains.")
        for k in ("purchase-savings", "owned-area", "consumption-loads", "group-headcount")
    )


def test_distribution_operations_have_disjoint_evidence_and_delegates():
    distribution = CONSUMER_CONTRACTS["uniform-content-distribution"].evidence
    assert "allocation-recipients" in distribution.kinds({"mode": "forward"})
    assert "allocation-recipients" not in distribution.kinds({"mode": "relocation"})
    assert "population-relocation-remainder" in distribution.kinds({"mode": "relocation"})
    assert "recipient-share" in distribution.kinds({})
    parent = CONSUMER_CONTRACTS["stated-measure"]
    delegation = next(p for p in parent.projections if p.role == "contents")
    assert delegation.evidence is CONSUMER_CONTRACTS["container-content-state"].evidence
    assert "resource-production-goal" in CONSUMER_CONTRACTS["material-region-remainder"].batch_kinds


def test_price_and_payment_use_independent_evidence():
    quote = CONSUMER_CONTRACTS["measured-quote-total"].evidence
    assert "order-purpose" in quote.kinds()
    assert "measured-payment-rate" not in quote.kinds()
    for name in ("item-cost", "stated-measure"):
        line = next(p for p in CONSUMER_CONTRACTS[name].projections if p.role == "order-line")
        assert line.evidence.selectors == quote.selectors
    assert "measured-payment-rate" in CONSUMER_CONTRACTS["budget-item-cost"].batch_kinds
    assert "group-tender" not in CONSUMER_CONTRACTS["shared-account-cost"].batch_kinds


def test_calendar_modes_and_typed_activity_observations():
    reads = CONSUMER_CONTRACTS["calendar-resource-total"].evidence
    assert "calendar-quantity-relative" in reads.kinds({"operation": "days"})
    assert set(reads.kinds({"operation": "savings"})) == {"saving-group", "saving-share"}
    assert "schedule-site" in reads.kinds({"operation": "week"})
    balance = CONSUMER_CONTRACTS["periodic-resource-balance"]
    assert "periodic-resource-unscoped-block" in balance.evidence.guards
    assert "periodic-resource-unscoped-block" not in balance.batch_kinds
    assert "activity-account-context" in CONSUMER_CONTRACTS["activity-account-opening"].batch_kinds


def test_general_asks_keep_ordered_domain_projections_and_decline_boundaries():
    contract = CONSUMER_CONTRACTS["single-entity"]
    events = [p for p in contract.projections if p.role == "stock-event"]
    assert all(p.handler.__module__.startswith("rulekit.domains.arithmetic.") for p in events)
    assert [p.handler.__name__ for p in events] == [
        "journey_legs",
        "pay_adjustment",
        "empty_container",
        "activity_removal",
        "scale_holdings",
        "item_loss",
        "price_adjustment",
        "task_or_period",
        "remainder",
    ]
    assert "flat-pay-adjustment" not in contract.direct_batch_kinds
    assert "flat-pay-adjustment" in CONSUMER_CONTRACTS["rate-span"].batch_kinds
    assert "flat-pay-adjustment" in contract.batch_kinds
    recipient = next(p for p in contract.projections if p.role == "recipient")
    assert CONSUMER_CONTRACTS[recipient.dispatch_target].account_descriptions
    assert "task-target" in CONSUMER_CONTRACTS["unique-entity"].batch_kinds


def test_observation_and_comparison_paths_do_not_leak_across_roles():
    obs = CONSUMER_CONTRACTS["stated-observation"].evidence
    assert obs.kinds({"role": "periodic-promotion"}) == ("periodic-promotion", "promotion-seller")
    assert obs.kinds({"role": "route-extent"}) == ("route-extent",)
    assert obs.kinds({"role": "promotion-seller"}) == ()
    activity = CONSUMER_CONTRACTS["stated-activity"].evidence
    assert activity.kinds({"role": "continuation"}) == ("activity-account-duration",)
    reads = CONSUMER_CONTRACTS["scoped-comparison"].evidence
    assert "comparison-report" not in reads.kinds({"operation": "duration-sum"})
    assert CONSUMER_CONTRACTS["list-statistic"].batch_kinds == ("value-list",)


def test_registration_requires_explicit_empty_declarations():
    from rulekit.kernel.consumers import consumer, register_projection
    from rulekit.kernel.quantity_account import quantity_account

    with pytest.raises(TypeError, match="batch_kinds"):
        consumer("missing")
    with pytest.raises(TypeError, match="fact_kinds"):
        consumer("missing", batch_kinds=())
    with pytest.raises(TypeError, match="fact_kinds"):
        register_projection("missing", lambda ctx: None, batch_kinds=())
    with pytest.raises(TypeError, match="batch_kinds"):
        quantity_account("missing", "trigger")
    with pytest.raises(TypeError, match="tuples"):
        Evidence(None, ())


def test_undeclared_kernel_read_and_eligibility_fail_even_if_another_path_uses_kind(monkeypatch):
    from dataclasses import replace

    from rulekit.lint.consumer_audit import contract_errors

    for name, field in (("geometry", "primary"), ("stated-cohort", "triggers")):
        contract = CONSUMER_CONTRACTS[name]
        modified = replace(contract.evidence, **{field: ()})
        monkeypatch.setitem(CONSUMER_CONTRACTS, name, replace(contract, evidence=modified))
    missing = {n: gaps for n, role, _, gaps in contract_errors() if role == "direct"}
    assert "rectangle-area" in missing["geometry"]
    assert missing["stated-cohort"] == {"cohort-pair"}


def test_lint_uses_live_contracts_for_all_batch_subtypes(monkeypatch):
    from dataclasses import replace
    from types import SimpleNamespace

    from rulekit.lint.checks import _consumer_and_batch_checks, _known_kernel_batch_kinds

    names = ("batch_evidence", "activity_account_evidence", "cohort_discount")
    emits = [SimpleNamespace(fact=name, fields={"kind": "unknown-input"}) for name in names]
    reg = SimpleNamespace(asks=(), rules=[SimpleNamespace(id="example", emits=emits)])
    assert (
        len([f for f in _consumer_and_batch_checks(reg) if f.code == "batch-evidence-unknown-kind"])
        == 3
    )
    contract = CONSUMER_CONTRACTS["temperature-convert"]
    assert "stated-temperature" in _known_kernel_batch_kinds()
    monkeypatch.setitem(
        CONSUMER_CONTRACTS,
        contract.name,
        replace(contract, evidence=replace(contract.evidence, primary=())),
    )
    # The remaining guard is a real declared read. A random source label is not.
    assert "stated-temperature" in _known_kernel_batch_kinds()
    assert "paid-plus-charge" not in _known_kernel_batch_kinds()
    monkeypatch.setitem(
        CONSUMER_CONTRACTS, contract.name, replace(contract, evidence=Evidence(("new-kind",), ()))
    )
    assert "new-kind" in _known_kernel_batch_kinds()


def test_patterns_separate_answer_support_checks_and_interpretations():
    from types import SimpleNamespace

    from rulekit.authoring.evidence_usage import batch_routes, fact_reachability_index

    def ask(name, consumer, interpretations=(), **query):
        return SimpleNamespace(
            id=name, resolves=dict(consumer=consumer, **query), interpretations=interpretations
        )

    choice = ask("alternate", "stated-observation", role="periodic-promotion")
    reg = SimpleNamespace(
        asks=[
            ask("one", "stated-observation", role="route-extent"),
            ask("two", "stated-share", (choice,), role="event"),
            ask("three", "periodic-resource-balance"),
        ]
    )
    reach = fact_reachability_index(reg)
    assert reach["batch:route-extent"] == ["one"]
    assert reach["batch:promotion-seller"] == ["two"]
    assert reach["fraction_quantity"] == ["two"]
    assert "batch:visibility-partition" not in reach
    assert "batch:periodic-resource-unscoped-block" not in reach
    routes = batch_routes(reg)
    assert routes["promotion-seller"][0]["usage"] == "supporting"
    assert routes["periodic-resource-unscoped-block"][0]["usage"] == "guard"
    assert routes["route-extent"][0]["asks"] == ["one"]


def test_audit_resolves_lazy_helpers_before_any_solve():
    import subprocess
    import sys

    # Running lint after a solve used to discover additional reads in
    # modules with local imports. Exercise the cold path in a fresh process.
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
from rulekit.kernel.consumers import CONSUMERS
from rulekit.lint.consumer_audit import inspect_handler

assert "Price" in inspect_handler(CONSUMERS["cost-of-quantity"]).facts
groups = inspect_handler(CONSUMERS["collection-event"])
assert {"Atom", "Predication"} <= groups.facts
assert "collection-result" not in groups.batch_kinds
assert "collection-result" not in inspect_handler(CONSUMERS["single-entity"]).batch_kinds
""",
        ],
        check=True,
    )


def test_curated_suite_has_zero_runtime_evidence_misses():
    from pathlib import Path

    from rulekit.data.project import load_project
    from rulekit.harness.bench import run_suite
    from rulekit.kernel.evidence_contract import trace_evidence

    project = load_project(Path("projects/curated"))
    items = project.suite_items()
    with trace_evidence() as events:
        report = run_suite(items, project.registry)
    agg = report.aggregates()
    assert agg["correct"] == len(items) and agg["wrong"] == 0
    assert events
    misses = [
        (e.consumer, e.role, e.handler, sorted(e.missing()))
        for e in events
        if e.missing()
    ]
    assert not misses, misses


def test_project_from_dispatch_delegate_falls_through_on_none(monkeypatch):
    from types import SimpleNamespace

    from rulekit.kernel.consumers import (
        CONSUMER_CONTRACTS,
        CONSUMERS,
        ConsumerContract,
        Projection,
        project_from,
    )
    from rulekit.kernel.evaluate import ArithmeticLog

    ctx = SimpleNamespace(
        store=SimpleNamespace(collisions=(), quarantined=(), facts=()),
        question=None,
        log=ArithmeticLog(),
        query={},
    )
    monkeypatch.setitem(CONSUMERS, "_test_delegate", lambda _ctx: None)
    monkeypatch.setitem(
        CONSUMER_CONTRACTS,
        "_test_delegate",
        ConsumerContract("_test_delegate", Evidence((), ())),
    )
    monkeypatch.setitem(
        CONSUMER_CONTRACTS,
        "_test_parent",
        ConsumerContract(
            "_test_parent",
            Evidence((), ()),
            projections=(
                Projection(
                    "demo",
                    CONSUMERS["_test_delegate"],
                    Evidence((), ()),
                    dispatch_target="_test_delegate",
                ),
                Projection("demo", lambda _ctx: "fallback-hit", Evidence((), ())),
            ),
        ),
    )
    assert project_from("_test_parent", ctx, role="demo") == "fallback-hit"


def test_consumer_audit_tracks_chained_and_annotated_local_bindings():
    from rulekit.lint.consumer_audit import inspect_handler

    def sample(store):
        from rulekit.kernel.model import BatchEvidence

        if True:
            first = "alpha-kind"
        kinds: tuple[str, ...] = (first, "beta-kind")
        return [r for r in store.by_kind(BatchEvidence) if r.kind in kinds]

    audit = inspect_handler(sample)
    assert {"alpha-kind", "beta-kind"} <= set(audit.batch_kinds)
