"""Exercise declared questions through the real curated reader and selector."""
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation.ask_coverage import AskCoverage
from rulekit.kernel.engine import solve
from rulekit.kernel.patterns import match_ask

ROOT = Path(__file__).resolve().parents[1] / "projects" / "curated"
COVERAGE = AskCoverage.read(ROOT)


@pytest.fixture(scope="module")
def project():
    return load_project(ROOT)


def test_coverage_inventory_is_closed(project):
    COVERAGE.validate_inventory(project)
    assert set(COVERAGE.targets) == {"direct", "relation", "frame", "dependent"}
    for rule in (project.registry.rules[0].id, "missing/rule"):
        duplicate = COVERAGE.model_copy(deep=True)
        duplicate.unverified["direct"].append(rule)
        with pytest.raises(ValueError, match="duplicated|stale"):
            duplicate.validate_inventory(project)
    missing = COVERAGE.model_copy(deep=True)
    missing.unverified["direct"].pop()
    with pytest.raises(ValueError, match="missing premises"):
        missing.validate_inventory(project)
    invalid = COVERAGE.model_copy(deep=True)
    target = next(iter(invalid.targets["direct"].values()))[0]
    target.verification = "recall"
    target.evidence = "match"
    with pytest.raises(ValueError, match="require a source fact"):
        invalid.validate_inventory(project)
    target.evidence = "fact"
    target.assumptions = ["implicit"]
    with pytest.raises(ValueError, match="only projections"):
        invalid.validate_inventory(project)
    target.assumptions = []
    target.shared_source = "fold"
    with pytest.raises(ValueError, match="shared evidence"):
        invalid.validate_inventory(project)


def _examples():
    for role, rules in COVERAGE.targets.items():
        for rule, targets in rules.items():
            for target in targets:
                for index, (text, expected) in enumerate(target.examples()):
                    yield pytest.param(rule, target, text, expected,
                                       id=f"{role}-{rule}-{target.ask}-{index}")


def _same_value(actual, expected):
    # Unit conversions and percentages can leave a floating-point residue.
    if isinstance(actual, (float, int)) and isinstance(expected, float):
        return actual == pytest.approx(expected, rel=1e-12, abs=1e-12)
    return actual == expected


@pytest.fixture(scope="module")
def full_reading(project):
    # A read-only solve may support several independent assertions. Never
    # share this cache with a control that removes one of the readers.
    @lru_cache(maxsize=64)
    def read(text):
        from rulekit.kernel.evidence_contract import trace_evidence

        with trace_evidence() as events:
            result = solve(text, project.registry)
        assert not [(e.consumer, e.role, e.handler, e.missing()) for e in events if e.missing()], text
        return result
    return read


@pytest.fixture(scope="module")
def check_interpretation(project):
    registry = replace(project.registry, assumption_reading="ordinary", purchase_reading="ordinary")

    @lru_cache(maxsize=64)
    def confirm(text):
        pending = solve(text, registry).answer
        assert not pending.committed and pending.clarification and pending.clarification.options, text
        option = pending.clarification.options[0]
        return solve(text, registry, interpretation=option.id).answer
    return confirm


@pytest.mark.parametrize("rule,target,text,expected", sorted(_examples(), key=lambda p: p.values[2]))
def test_declared_answer(project, full_reading, check_interpretation, rule, target, text, expected):
    result = full_reading(text)
    note = (text, result.answer.reason)
    if target.shared_source:
        reduced = project.registry.without_rule(rule)
        alternate = solve(text, reduced, retain_ask=True)
        if expected is None:
            assert not alternate.answer.committed, text
        else:
            assert alternate.answer.committed and _same_value(alternate.value, expected), text
            assert alternate.matched_ask(reduced)[0].id == target.ask
            assert not alternate.answer.assumptions and not result.answer.assumptions
            assert any(f.provenance.source == target.shared_source and not f.provenance.assumption
                       for f in alternate.store.facts), text
            assert all(f.provenance.source != rule for f in alternate.store.facts)
    if expected is None:
        assert not result.answer.committed, note
        return
    assert result.answer.committed, note
    if target.verification == "example":
        assert result.value == expected, note
    else:
        assert _same_value(result.value, expected), note
    chosen = match_ask(result.question, project.registry, store=result.store)
    assert chosen and chosen[0].id == target.ask, note
    assert any(hit.match.rule.id == rule
               for matches in result.document.rule_results.values()
               for hit in matches), note
    if target.evidence != "match":
        assert any(f.provenance.source == rule for f in result.store.facts), note
    if target.evidence == "proof":
        proof = result.answer.proof
        assert proof and any(f.provenance.source == rule
                             for step in proof.steps for f in step.evidence), note
    if target.verification != "example":
        assert sorted(a.id for a in result.answer.assumptions) == sorted(target.assumptions), note
        if target.assumptions:
            assert result.answer.proof
            for item in result.answer.assumptions:
                assert item.scope and item.sentences and item.origin == "assumed", note
                if hasattr(item.scope, "sources"):
                    assert {s.sentence for s in item.scope.sources} == set(item.sentences), note
            confirmed = check_interpretation(text)
            assert confirmed.proof and _same_value(confirmed.value, expected), note
            assert sorted(a.id for a in confirmed.assumptions) == sorted(target.assumptions), note
            assert all(a.origin == "confirmed" for a in confirmed.assumptions), note
        # A syntactic co-match, a condition introduced by the question, or
        # a second reader supplying the same answer cannot certify this rule.
        assert any(f.provenance.source == rule and not f.provenance.assumption
                   for f in result.store.facts), note
        registry = project.registry
        reduced = replace(registry, rules=tuple(r for r in registry.rules if r.id != rule))
        control = solve(text, reduced)
        assert not control.answer.committed or not _same_value(control.value, expected), (
            rule, text, "same answer without the claimed source", control.answer.reason
        )
