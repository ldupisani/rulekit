"""Operation mutations and ownership boundaries for arithmetic accounts."""

from dataclasses import replace

import pytest

from rulekit import load_project, solve
from rulekit.data.registry import CompileError, compile_registry
from rulekit.data.schemas import RulesDoc


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


TRANSFER = (
    "Nora had 70 marbles. She gave 5 marbles each to 2 classmates. "
    "Nora gave Owen 3 fewer marbles than she gave her 2 classmates total. "
    "Nora gave Clara 4 more marbles than Owen. "
)
COINS = "Nora has 6 nickels. She has 2 more quarters than nickels and 5 more dimes than quarters. "
GIFTS = (
    "He asks for two for every birthday of his, and asks for three each Easter. "
    "Owen always gets the gifts he asks for, and asks for these same gifts every year for 3 years. "
    "At the end of the 3 years, his parents give him double the number of dolls he already has. "
)
CHARGES = "Nora's exam cost $100 and insurance covered 50%. Owen's exam cost $80 and insurance covered 25%. "


@pytest.mark.parametrize(
    "story, question, expected",
    [
        (TRANSFER, "How many marbles does Nora have left?", 42),
        (TRANSFER, "How many marbles did Nora have at first?", 70),
        (TRANSFER, "How many marbles did Nora give?", 28),
        (TRANSFER, "How many marbles did Nora buy?", None),
        (COINS, "How much money does Nora have?", 360),
        (COINS, "How much money did Nora spend?", None),
        (COINS, "How much money did Nora earn?", None),
        (GIFTS, "How many dolls does Owen have now?", 45),
        (GIFTS, "How many dolls did Owen have at first?", None),
        (GIFTS, "How many dolls did Owen sell?", None),
        (CHARGES, "How much did Nora pay?", 50),
        (CHARGES, "How much did Owen pay?", 60),
        (CHARGES, "How much did Clara pay?", None),
        ("Nora's exam cost $100. Owen's exam cost $80. ", "How much did Nora pay?", 100),
    ],
)
def test_operation_and_participant_projection(project, story, question, expected):
    result = solve(story + question, project.registry)
    assert result.value == expected, result.answer
    assert result.answer.committed == (expected is not None)


def test_reject_unrenderable_placeholder(project, tmp_path):
    doc = RulesDoc.model_validate(
        {
            "format": "rulekit/rules@1",
            "rules": [
                {
                    "id": "invented/owner",
                    "match": {"sentence": [{"slot": "a", "type": "name"}]},
                    "emits": [{"fact": "quantity", "entity": "{a.owner.optional}", "value": 1}],
                }
            ],
        }
    )
    first, *rest = project.packs
    with pytest.raises(CompileError, match="malformed slot placeholder"):
        compile_registry([replace(first, root=tmp_path, rules=[*first.rules, doc]), *rest])


def test_declared_routes_cover_observed_projections(project):
    from rulekit.authoring.evidence_usage import fact_reachability_index
    from rulekit.kernel.consumers import CONSUMER_CONTRACTS

    reachable = fact_reachability_index(project.registry)
    assert "ask/how-much-noun-entity" in reachable["batch:coin-count-offset"]
    assert {
        "ask/how-much-noun-entity",
        "ask/how-much-noun-more-than",
        "ask/how-much-money-entity-left",
    } <= set(reachable["batch:denominated-cash-component"])
    assert "batch:unit-call-duration" not in reachable
    for name in ("single-entity", "money-left", "label-difference"):
        contract = CONSUMER_CONTRACTS[name]
        assert contract.projections
        for projection in contract.projections:
            assert set(projection.batch_kinds) <= set(contract.batch_kinds)


def test_declined_projection_is_terminal(monkeypatch):
    from rulekit.kernel.consumers import CONSUMER_CONTRACTS, Projection, project_from
    from rulekit.kernel.evidence_contract import Evidence
    from rulekit.kernel.evidence_selection import Selection

    blocked = Selection.blocked("ambiguous")
    projections = (
        Projection("account", lambda ctx: None, Evidence((), ())),
        Projection("account", lambda ctx: blocked, Evidence((), ())),
        Projection("account", lambda ctx: pytest.fail("unexpected fallback"), Evidence((), ())),
    )
    contract = replace(CONSUMER_CONTRACTS["single-entity"], projections=projections)
    monkeypatch.setitem(CONSUMER_CONTRACTS, contract.name, contract)
    assert project_from(contract.name, None) is blocked


def test_delegated_guards_and_kind_reads_are_visible():
    from rulekit.kernel.consumers import CONSUMER_CONTRACTS
    from rulekit.lint.consumer_audit import consumer_guards, inspect_handler

    guards = consumer_guards("single-entity")
    assert any("total transferred items exceed opening stock" in key for key in guards)
    for contract in CONSUMER_CONTRACTS.values():
        for projection in contract.projections:
            actual = inspect_handler(projection.handler)
            assert actual.batch_kinds <= set(projection.evidence.kinds(include_checks=True)), projection.handler


def test_shared_conversion_policy_distinguishes_exact_and_cadence(project):
    from rulekit.kernel.evaluate import ArithmeticLog
    from rulekit.kernel.monetary import major_currency_for
    from rulekit.kernel.rate_calculation import convert_exact_duration, duration_with_cadence

    reg = project.registry
    log = ArithmeticLog()
    assert major_currency_for("cent", reg) == "dollar"
    assert major_currency_for("dollar", reg) is None
    assert duration_with_cadence(2, "hour", "minute", reg, log, source="test") == 120
    assert convert_exact_duration(1, "year", "week", reg, log, source="test") is None
    assert duration_with_cadence(1, "year", "week", reg, log, source="test") == 52


def test_shared_participant_filter_does_not_guess_between_holders(project):
    from types import SimpleNamespace

    from rulekit.kernel.evidence_selection import matching_participant

    nora, other, pronoun = [SimpleNamespace(entity=x) for x in ("nora", "clara", "she")]
    assert matching_participant([nora, pronoun], "nora", project.registry) == [nora, pronoun]
    assert matching_participant([nora, other, pronoun], "nora", project.registry) == [nora]


def test_arithmetic_handlers_are_directly_registered():
    from rulekit.kernel.consumers import CONSUMER_CONTRACTS, CONSUMERS

    domain = "rulekit.domains.arithmetic."
    moved = {name for name, handler in CONSUMERS.items() if handler.__module__.startswith(domain)}
    assert len(moved) >= 50
    assert {
        "periodic-depletion-remainder",
        "simple-interest-balance",
        "piece-production-profit",
        "extrapolated-sequence-total",
    } <= moved
    assert not {"annual-gift-accumulation-helper", "coin-chain-monetary-helper"} & CONSUMERS.keys()
    assert all(
        p.handler.__module__.startswith(domain) for c in CONSUMER_CONTRACTS.values() for p in c.projections
    )


def test_chronological_scope_only_for_its_own_evidence():
    from types import SimpleNamespace

    from rulekit.kernel.consumers import chronological_projection

    store = SimpleNamespace(by_kind=lambda cls: [SimpleNamespace(kind="weekday-stock-fraction")])
    assert chronological_projection("single-entity", store).__name__ == "resolve_weekday_stock_balance"
    assert chronological_projection("money-left", store) is None
    assert chronological_projection("single-entity", SimpleNamespace(by_kind=lambda cls: [])) is None


def test_service_proof_excludes_other_owners(project):
    result = solve(CHARGES + "How much did Nora pay?", project.registry)
    selected = result.answer.proof.steps[-1].evidence
    assert {row.provenance.sentence for row in selected} == {0}
    assert {row.key() for row in selected} == result.log.consumed_batch_keys
    assert result.log.excluded_measurement_keys == {
        row.key() for row in result.facts() if row.provenance.sentence == 1
    }
    assert not solve(
        "Nora's exam cost $100. Owen's policy covered 50%. How much did Nora pay?", project.registry
    ).answer.committed


def test_denominated_cash_proofs_retain_each_occurrence(project):
    holding = "Nora has 2 $20 and 3 $5 bills. "
    one = solve(holding + "How much money does Nora have?", project.registry)
    both = solve(
        holding + "Owen has 2 $10 and 4 $5 bills. How much more money does Nora have than Owen?",
        project.registry,
    )
    for result, expected, count in ((one, 55, 2), (both, 15, 4)):
        assert result.value == expected
        facts = result.answer.proof.steps[-1].evidence
        assert len(facts) == len(result.log.consumed_batch_keys) == count
        assert {f.key() for f in facts} == result.log.consumed_batch_keys


def test_open_gift_recipient_must_match_owner(project):
    story = (
        "Maren's father asked her to visit the bakery to pick up treats "
        "and gave her $60, so she spent $12 on muffins and $8 on bread. "
    )
    for name, expected in (("Maren", 40), ("Nora", None)):
        result = solve(story + f"How much money does {name} have left?", project.registry)
        assert result.value == expected


@pytest.mark.parametrize(
    "question, role",
    [
        ("How many marbles did Nora give?", "transfer-outgoing"),
        ("How many marbles does Nora have left?", "transfer-remaining"),
        ("How many marbles did Nora have at first?", "transfer-opening"),
    ],
)
def test_transfer_account_projects_the_requested_operation(project, question, role):
    result = solve(TRANSFER + question, project.registry)
    step = result.answer.proof.steps[-1]
    assert step.rule == "inference/" + role
    assert {f.provenance.sentence for f in step.evidence} == {0, 1, 2, 3}
    assert len(result.log.consumed_batch_keys) == 2


@pytest.mark.parametrize(
    "text, expected",
    [
        (
            "On Monday Owen has 30 baseball cards. On Tuesday Owen loses half of them. "
            "How many baseball cards does Owen have on Tuesday?",
            15,
        ),
        (
            "A library has 150 visitors. 40% are men. The rest are women. "
            "How many fewer men are there than women?",
            30,
        ),
        (
            "Maren's basket can hold twice as much as Bram's basket when both are full. "
            "Bram's basket is full when it has 12 pears, but currently space for 4 more. "
            "How many times could Bram's current number of pears fit into Maren's basket?",
            3,
        ),
    ],
)
def test_inventory_partition_and_capacity_projections(project, text, expected):
    result = solve(text, project.registry)
    assert result.value == expected, result.answer
    assert len(result.answer.proof.steps[-1].evidence) >= 2


def test_recurring_schedule_conversion_and_multiplicity(project):
    from types import SimpleNamespace

    from rulekit.domains.arithmetic.rates.recurrence import RecurringSchedule
    from rulekit.kernel.evaluate import ArithmeticLog

    ctx = SimpleNamespace(reg=project.registry, log=ArithmeticLog())
    schedule = RecurringSchedule(3, "week")
    labels = dict(periods_source="periods", source="total")
    assert schedule.total(ctx, 1, "year", allow_cadence=False, **labels) is None
    assert schedule.total(ctx, 1, "year", allow_cadence=True, **labels) == 156
    assert schedule.total(ctx, 2, "week", allow_cadence=False, agents=4, **labels) == 24
    assert ctx.log.entries[-1].env["agents"] == 4


@pytest.mark.parametrize("second, third, expected", [(8, 16, 60), (7, 10, 34), (4, 4, 16), (7, 14, None)])
def test_observed_sequence_requires_one_law(project, second, third, expected):
    result = solve(
        "He started to save $4 in January. "
        f"This is followed by ${second} in February and ${third} in March. "
        "If he continues this saving pattern, how much will be his total savings after 4 months?",
        project.registry,
    )
    assert result.value == expected, result.answer
    if expected is not None:
        assert len(result.answer.proof.steps[-1].evidence) == 4
        assert result.answer.assumptions[0].id == "extrapolated-sequence-pattern"
    else:
        assert not result.log.consumed_batch_keys


def test_reconstructed_deposit_projects_the_asked_ordinal(project):
    story = (
        "After 3 years, the jar contained $210. "
        "If the second and third year she doubled the amount of money she put in the jar "
        "from the amount she had put in the previous year, "
        "how much money, in dollars, did she put in the jar the "
    )
    for ordinal, expected in (("first", 30), ("second", 60), ("third", 120), ("fourth", None)):
        assert solve(story + ordinal + " year?", project.registry).value == expected


def test_patterns_distinguishes_dedicated_delegated_and_history_reads(project):
    from rulekit.authoring import triage_passage
    from rulekit.authoring.evidence_usage import batch_routes

    routes = batch_routes(project.registry)
    assert {r["consumer"] for r in routes["denominated-cash-component"]} == {
        "single-entity",
        "money-left",
        "difference",
        "cash-change-consumption-rate",
    }
    assert routes["weekday-stock-fraction"][0]["scope"] == "history"
    assert routes["periodic-session-schedule"][0]["role"] == "direct"
    assert "unit-call-duration" not in routes
    result = triage_passage(project, TRANSFER + "How many marbles did Nora give?", expected_value=28)
    evidence = [row for row in result["emitted_facts"] if row["evidence_routes"]]
    assert any(row["observed_asks"] == [result["matched_ask"]] for row in evidence)
    assert any(
        route["role"] == "account" and route["handler"].endswith(".transfer_amount")
        for row in evidence
        for route in row["evidence_routes"]
    )


def test_another_projection_cannot_mask_an_undeclared_read(project, monkeypatch):
    from rulekit.kernel.consumers import CONSUMER_CONTRACTS
    from rulekit.lint.checks import _consumer_and_batch_checks

    contract = CONSUMER_CONTRACTS["single-entity"]
    coin = next(p for p in contract.projections if "coin-count-offset" in p.batch_kinds)
    changed = replace(
        contract,
        evidence=replace(contract.evidence, primary=(*contract.direct_batch_kinds, "coin-count-offset")),
        projections=tuple(replace(p, evidence=replace(p.evidence, primary=())) if p == coin else p for p in contract.projections),
    )
    monkeypatch.setitem(CONSUMER_CONTRACTS, contract.name, changed)
    errors = [
        f for f in _consumer_and_batch_checks(project.registry) if f.code == "undeclared-domain-evidence"
    ]
    assert len(errors) == 1
    assert "coin-count-offset" in errors[0].message
