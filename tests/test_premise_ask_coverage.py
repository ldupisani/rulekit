"""Exercise declared questions through the real curated reader and selector."""
from dataclasses import replace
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


@pytest.mark.parametrize("rule,target,text,expected", list(_examples()))
def test_declared_answer(project, rule, target, text, expected):
    result = solve(text, project.registry)
    note = (text, result.answer.reason)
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
