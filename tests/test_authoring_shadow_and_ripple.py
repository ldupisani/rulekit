"""Tests for in-memory shadow compilation, edit firewall, dry-run ripple,
5-point rule readiness (including dead facts), and scoped canary retesting."""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.authoring.ripple import preview_dry_run_ripple
from rulekit.authoring.shadow import compile_shadow_project
from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


def _build_fixture_project(tmp_path: Path) -> Path:
    pack = tmp_path / "packs" / "mini"
    pack.mkdir(parents=True)
    (pack / "pack.yaml").write_text(
        "format: rulekit/pack@1\nname: mini\n",
        encoding="utf-8",
    )
    (pack / "lexicon.yaml").write_text(
        """format: rulekit/lexicon@1
entries:
  how: {senses: [interrogative]}
  many: {senses: [quantifier]}
  does: {senses: [auxiliary]}
  have: {senses: [verb]}
  has: {senses: [verb]}
  keep: {senses: [verb]}
  keeps: {senses: [verb]}
  apple: {senses: [noun], plural: apples}
  pear: {senses: [noun], plural: pears}
  stone: {senses: [noun], plural: stones}
""",
        encoding="utf-8",
    )
    (pack / "categories.yaml").write_text(
        """format: rulekit/categories@1
categories:
  edible: {parent: noun, authoring_tier: entry}
  fruit: {parent: edible, authoring_tier: entry}
  mineral: {parent: noun, disjoint_with: [fruit]}
  gain_state: {parent: verb, polarity: 1}
  loss_state: {parent: verb, polarity: -1}
  state: {parent: verb}
members:
  fruit: [apple, pear]
  mineral: [stone]
  state: [have, has]
  gain_state: [keep, keeps]
""",
        encoding="utf-8",
    )
    (pack / "numbers.yaml").write_text(
        """format: rulekit/numbers@1
numbers:
  three: 3
  four: 4
  five: 5
""",
        encoding="utf-8",
    )
    (pack / "rules.yaml").write_text(
        """format: rulekit/rules@1
rules:
  - id: mini/holding
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, cat: state}
        - {slot: amt, cat: fruit, counted: true}
    consumes: [amt]
    emits:
      - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{v}"}
asks:
  - id: ask/mini-holding
    match:
      question:
        - {lit: how}
        - {lit: many}
        - {slot: item, cat: fruit, number: plural, uncounted: true}
        - {lit: does}
        - {slot: who, type: name}
        - {lit: have}
    resolves:
      consumer: single-entity
      entity: "{who}"
      measure: "{item}"
""",
        encoding="utf-8",
    )
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "project.yaml").write_text(
        f"""format: rulekit/project@1
name: mini-proj
packs:
  - {pack}
""",
        encoding="utf-8",
    )
    (proj / "ask-coverage.yaml").write_text(
        """format: rulekit/ask-coverage@1
targets:
  direct:
    mini/holding:
      - ask: ask/mini-holding
        premise: "Maya has 4 apples."
        question: "How many apples does Maya have?"
        expect: 4
        evidence: proof
        verification: recall
unverified: {}
""",
        encoding="utf-8",
    )
    (proj / "data").mkdir()
    (proj / "data" / "test.parquet").write_text("SECRET TEST DATA", encoding="utf-8")
    return proj


def test_shadow_compile_is_isolated_from_disk_and_base_registry(tmp_path: Path):
    proj_root = _build_fixture_project(tmp_path)
    project = load_project(proj_root)
    lex_path = project.packs[0].root / "lexicon.yaml"
    cat_path = project.packs[0].root / "categories.yaml"
    orig_lex = lex_path.read_text(encoding="utf-8")
    orig_cat = cat_path.read_text(encoding="utf-8")

    new_lex = orig_lex + "  mango: {senses: [noun], plural: mangoes}\n"
    new_cat = orig_cat.replace("fruit: [apple, pear]", "fruit: [apple, pear, mango]")

    res = compile_shadow_project(project, {str(lex_path): new_lex, str(cat_path): new_cat})
    assert res.ok and res.project is not None

    # Base registry and disk remain completely untouched
    assert "mango" not in project.registry.lexicon
    assert lex_path.read_text(encoding="utf-8") == orig_lex
    assert cat_path.read_text(encoding="utf-8") == orig_cat

    # Shadow registry recognizes mango and solves the sentence
    assert "mango" in res.project.registry.lexicon
    ans = solve("Maya has 4 mangoes. How many mangoes does Maya have?", res.project.registry)
    assert ans.answer.committed and ans.answer.value == 4


@pytest.mark.parametrize(
    "bad_rel",
    ["project.yaml", "data/test.parquet", "../outside.yaml"],
)
def test_shadow_compile_enforces_edit_firewall(tmp_path: Path, bad_rel: str):
    proj_root = _build_fixture_project(tmp_path)
    (tmp_path / "outside.yaml").write_text("format: rulekit/lexicon@1\nentries: {}\n", encoding="utf-8")
    project = load_project(proj_root)

    res = compile_shadow_project(project, {str((proj_root / bad_rel).resolve()): "entries: {}"})
    assert not res.ok
    assert "not an editable pack document" in (res.error or "")


def test_shadow_compile_reports_syntax_problems(tmp_path: Path):
    proj_root = _build_fixture_project(tmp_path)
    project = load_project(proj_root)
    lex_path = project.packs[0].root / "lexicon.yaml"

    res = compile_shadow_project(project, {str(lex_path): "format: rulekit/lexicon@1\nentries: [\n"})
    assert not res.ok
    assert res.syntax_problems


def test_ripple_detects_disjoint_and_polarity_conflicts(tmp_path: Path):
    proj_root = _build_fixture_project(tmp_path)
    project = load_project(proj_root)
    cat_path = project.packs[0].root / "categories.yaml"
    orig = cat_path.read_text(encoding="utf-8")

    # 1. Placing 'stone' (mineral) into disjoint 'fruit' is blocked at shadow compile
    disjoint_edit = orig.replace("fruit: [apple, pear]", "fruit: [apple, pear, stone]")
    r_disjoint = preview_dry_run_ripple(project, {str(cat_path): disjoint_edit}, run_canary=False, specimen_count=0)
    assert not r_disjoint["ok"]
    assert "disjoint" in (r_disjoint["error"] or "").lower()

    # 2. Placing 'keep' (gain_state +1) into loss_state (-1) compiles and triggers a polarity conflict
    polarity_edit = orig + "  loss_state: [keep]\n"
    r_pol = preview_dry_run_ripple(project, {str(cat_path): polarity_edit}, run_canary=False, specimen_count=0)
    assert r_pol["ok"]
    assert not r_pol["ready_to_save"]
    assert any(c["kind"] == "polarity" for c in r_pol["conflicts"])


def test_ripple_readiness_flags_dead_fact_and_overlap_tie(tmp_path: Path):
    proj_root = _build_fixture_project(tmp_path)
    project = load_project(proj_root)
    rules_path = project.packs[0].root / "rules.yaml"
    orig = rules_path.read_text(encoding="utf-8")

    # Add a rule that (1) ties with mini/holding on identical pattern + emits quantity,
    # and (2) also emits a batch_evidence with an unknown/unqueried kind (dead fact)
    extra = """  - id: mini/holding-clone
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, cat: state}
        - {slot: amt, cat: fruit, counted: true}
    consumes: [amt]
    emits:
      - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{v}"}
      - {fact: batch_evidence, kind: nonexistent_dead_kind, entity: "{who}", measure: "{amt}", value: amt}
"""
    edited = orig.replace("asks:\n", extra + "asks:\n")
    ripple = preview_dry_run_ripple(project, {str(rules_path): edited}, run_canary=False, specimen_count=0)
    assert ripple["ok"]
    assert not ripple["ready_to_save"]
    assert "mini/holding-clone" in ripple["diff"]["added_rules"]

    # Delta overlap-tie caught
    assert any(f["code"] == "overlap-tie" for f in ripple["new_lint"])

    # Readiness checklist flags dead fact reachability
    clone_report = next(r for r in ripple["readiness"] if r["id"] == "mini/holding-clone")
    reach = next(c for c in clone_report["checks"] if c["id"] == "reachability")
    assert reach["status"] == "fail"
    assert "nonexistent_dead_kind" in reach["message"]


def test_ripple_scoped_canary_catches_regression_and_passes_clean_edit(tmp_path: Path):
    proj_root = _build_fixture_project(tmp_path)
    project = load_project(proj_root)
    cat_path = project.packs[0].root / "categories.yaml"
    orig_cat = cat_path.read_text(encoding="utf-8")

    # 1. Clean edit: adding pear/apple intact + extra member passes canary
    lex_path = project.packs[0].root / "lexicon.yaml"
    orig_lex = lex_path.read_text(encoding="utf-8")
    clean = preview_dry_run_ripple(
        project,
        {
            str(lex_path): orig_lex + "  fig: {senses: [noun], plural: figs}\n",
            str(cat_path): orig_cat.replace("fruit: [apple, pear]", "fruit: [apple, pear, fig]"),
        },
        canary_limit=20,
        specimen_count=2,
        run_canary=True,
    )
    assert clean["ok"] and clean["ready_to_save"]
    assert clean["canary"]["probes_checked"] == 1
    assert clean["canary"]["probes_passed"] == 1
    assert clean["canary"]["regressions"] == []

    # 2. Breaking edit: removing 'apple' from 'fruit' regresses the ask-coverage canary
    broken = preview_dry_run_ripple(
        project,
        {str(cat_path): orig_cat.replace("fruit: [apple, pear]", "fruit: [pear]")},
        canary_limit=20,
        specimen_count=0,
        run_canary=True,
    )
    assert broken["ok"]
    assert not broken["ready_to_save"]
    assert len(broken["canary"]["regressions"]) == 1
    assert broken["canary"]["regressions"][0]["expected"] == 4
