"""Tests of feedback scheduling and the independent acceptance boundary."""
import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_candidate
from rulekit.lint.blast_radius import blast_radius, category_references
from rulekit.validation.__main__ import execute, summarize, tier
from rulekit.validation.gates import combinations
from rulekit.validation.runner import Run, Superseded


@pytest.mark.parametrize("mode", ["check", "synthetic", "full"])
def test_python_lint_blocks_local_acceptance_before_test_selection(tmp_path, mode):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text(".rulekit-cache/\n")
    (tmp_path / "example.py").write_text("import math\n")
    run = Run(mode, "example", 1, root=tmp_path)
    with pytest.raises(RuntimeError, match="lint-python failed"):
        execute(run, SimpleNamespace(mode=mode))
    assert "F401" in (run.directory / "lint-python.log").read_text()


def test_superseded_inputs_can_never_pass(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text(".rulekit-cache/\n")
    data = tmp_path / "local.yaml"
    data.write_text("initial")
    run = Run("quick", "example", 1, root=tmp_path)
    with pytest.raises(Superseded):
        with run.exclusive():
            run.step("example", [sys.executable, "-c", "print(17)"])
            data.write_text("changed")
    assert (run.directory / "example.log").read_text().strip() == "17"
    assert json.loads((run.directory / "status.json").read_text())["status"] == "superseded"
    retry = Run("quick", "example", 1, root=tmp_path)
    assert retry.data["revision"] != run.data["revision"]
    with pytest.raises(RuntimeError, match="failed"):
        with retry.exclusive():
            retry.step("bad", [sys.executable, "-c", "raise SystemExit(3)"])
    assert retry.data["steps"][0]["exit"] == 3
    assert retry.data["status"] == "failed"


def test_impact_predictions_do_not_hide_misses(tmp_path):
    row = dict(id="example", started=10, finished=13, selected=False, failed=True, call=2)
    (tmp_path / "worker.jsonl").write_text(json.dumps(row) + "\n")
    summarize(tmp_path)
    result = json.loads((tmp_path / "summary.json").read_text())
    assert result["missed_failures"] == ["example"]
    assert result["workers"]["worker"] == {"tests": 1, "finished": 13}


def test_only_known_generation_preferences_avoid_dev():
    plan = dict(files=["packs/arithmetic/rules/demo.yaml"], changed=["demo"], generation_only=["demo"])
    assert tier(plan) == "generation"
    assert tier(dict(plan, generation_only=[])) == "broad"
    assert tier(dict(plan, unknown="compile")) == "broad"
    assert tier(dict(plan, files=["src/rulekit/kernel/guards.py"])) == "broad"
    assert tier(dict(plan, files=["tests/test_grammar.py"])) == "tests"


@pytest.mark.parametrize("category,minimum", [
    ("locative_complement_verb", 13),
    ("stock_class_attribute", 6),
])
def test_dependency_graph_includes_negatives_and_qualifiers(category, minimum):
    reg = load_project("projects/curated").registry
    refs = {r.id for r in (*reg.rules, *reg.ask_forms)
            if category in category_references(r, reg.category_parents)}
    assert len(refs) >= minimum
    assert refs <= set(blast_radius(reg, category).gating_rules)


def test_extended_sweep_uses_the_ordinary_reader_for_both_optional_branches():
    project = load_project("projects/curated")
    rule = next(r for r in project.registry.rules if r.id == "arithmetic/partition-rest-attribute")
    outcomes = set()
    for options in combinations(rule):
        candidate = generate_candidate(project, rule_id=rule.id, seed=0, _optional_choices=options)
        assert candidate.clean_reading
        outcomes.add(next(p.binding for p in candidate.premises if p.slot_type == "optional"))
    assert outcomes == {"included", "omitted"}
