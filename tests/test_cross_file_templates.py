"""Tests for cross-file & cross-pack rulekit/templates@1 imports, multi-file provenance,
cache invalidation, shadow-compile cascades, exact-unification CI lint gates,
template catalog, Triage scaffolding, migration drafting, API, and read-only MCP parity.
"""

from __future__ import annotations

from pathlib import Path
import shutil

import pytest
from pydantic import ValidationError

from rulekit.authoring import (
    align_rules,
    compile_shadow_project,
    draft_shared_template_migration,
    find_similar_rules,
    list_template_catalog,
    preview_dry_run_ripple,
    triage_passage,
)
from rulekit.authoring.overlay import check_overlay_promotion
from rulekit.data.packs import PackError, load_packs
from rulekit.data.project import Project, ValidationSession, load_project
from rulekit.data.registry import compile_registry
from rulekit.data.rule_templates import match_rule_against_template
from rulekit.data.schemas import TemplatesDoc
from rulekit.lint.templates import find_matching_shared_template, lint_templates
from rulekit.mcp.server import GenerationMCPServer, TOOL_MAP
from rulekit.server.api import DraftSharedTemplateBody, ServerState, build_router
from rulekit.server.editor_inspect import EditorInspector


def _build_two_pack_template_project(tmp_path: Path) -> Project:
    """Create base + ext packs sharing rulekit/templates@1 across files and packs."""
    base = tmp_path / "packs" / "base"
    (base / "templates").mkdir(parents=True)
    (base / "rules").mkdir(parents=True)
    (base / "pack.yaml").write_text("format: rulekit/pack@1\nname: base\n", encoding="utf-8")
    (base / "lexicon.yaml").write_text(
        """format: rulekit/lexicon@1
entries:
  how: {senses: [interrogative]}
  many: {senses: [quantifier]}
  does: {senses: [auxiliary]}
  have: {senses: [verb]}
  has: {senses: [verb], verb: {lemma: have, number: singular}}
  keep: {senses: [verb]}
  keeps: {senses: [verb], verb: {lemma: keep, number: singular}}
  hold: {senses: [verb]}
  holds: {senses: [verb], verb: {lemma: hold, number: singular}}
  also: {senses: [adverb]}
  apple: {senses: [noun], plural: apples}
  pear: {senses: [noun], plural: pears}
  plum: {senses: [noun], plural: plums}
  box: {senses: [noun], plural: boxes}
  crate: {senses: [noun], plural: crates}
  in: {senses: [preposition]}
""",
        encoding="utf-8",
    )
    (base / "categories.yaml").write_text(
        """format: rulekit/categories@1
categories:
  state_verb: {parent: verb}
  alt_state_verb: {parent: verb}
  item_noun: {parent: noun}
  fruit: {parent: item_noun}
  vessel: {parent: item_noun}
  additive_adv: {parent: adverb}
members:
  state_verb: [have, keep]
  alt_state_verb: [hold]
  fruit: [apple, pear, plum]
  vessel: [box, crate]
  additive_adv: [also]
""",
        encoding="utf-8",
    )
    (base / "numbers.yaml").write_text("format: rulekit/numbers@1\nnumbers:\n  four: 4\n", encoding="utf-8")

    # Shared library file in base pack
    (base / "templates" / "shared.yaml").write_text(
        """format: rulekit/templates@1
templates:
  holding-frame:
    kind: premise
    description: "Reusable actor + verb + counted item holding statement."
    parameters:
      opening: []
      verb_cat: state_verb
      item_cat: fruit
    rule:
      phase: read
      match:
        sentence:
          - {parameter: opening}
          - {slot: who, type: name}
          - {slot: v, cat: {parameter: verb_cat}}
          - {slot: amt, cat: {parameter: item_cat}, counted: true}
      consumes: [amt]
      emits:
        - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{v}"}
  holding-ask:
    kind: ask
    description: "Reusable how-many holding question."
    parameters:
      item_cat: fruit
    rule:
      match:
        question:
          - {lit: how}
          - {lit: many}
          - {slot: item, cat: {parameter: item_cat}, number: plural, uncounted: true}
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

    # Consumer file A in base (same-pack import)
    (base / "rules" / "a.yaml").write_text(
        """format: rulekit/rules@1
template_imports:
  sh: templates/shared.yaml
variants:
  - id: base/hold-fruit
    template: sh/holding-frame
    description: "Plain fruit holding."
    arguments:
      item_cat: fruit
ask_variants:
  - id: ask/base-hold-fruit
    template: sh/holding-ask
    arguments:
      item_cat: fruit
""",
        encoding="utf-8",
    )

    # Consumer file B in base (same-pack import with spliced opening)
    (base / "rules" / "b.yaml").write_text(
        """format: rulekit/rules@1
template_imports:
  sh: templates/shared.yaml
variants:
  - id: base/hold-fruit-also
    template: sh/holding-frame
    description: "Additive fruit holding."
    arguments:
      opening: [{slot: adv, cat: additive_adv}]
      item_cat: fruit
rules:
  - id: base/unrelated-in-vessel
    description: "Distinct construction that does not fit holding-frame."
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, cat: state_verb}
        - {slot: amt, cat: fruit, counted: true}
        - {lit: in}
        - {slot: box, cat: vessel, uncounted: true}
    consumes: [amt]
    emits:
      - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{v}"}
""",
        encoding="utf-8",
    )

    # Dependent pack ext (cross-pack import from base!)
    ext = tmp_path / "packs" / "ext"
    (ext / "rules").mkdir(parents=True)
    (ext / "pack.yaml").write_text(
        "format: rulekit/pack@1\nname: ext\nrequires: [base]\n", encoding="utf-8"
    )
    (ext / "rules" / "c.yaml").write_text(
        """format: rulekit/rules@1
template_imports:
  base_sh: base:templates/shared.yaml
variants:
  - id: ext/hold-vessel
    template: base_sh/holding-frame
    description: "Cross-pack vessel holding."
    arguments:
      item_cat: vessel
ask_variants:
  - id: ask/ext-hold-vessel
    template: base_sh/holding-ask
    arguments:
      item_cat: vessel
""",
        encoding="utf-8",
    )

    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "project.yaml").write_text(
        f"format: rulekit/project@1\nname: tmpl-proj\npacks:\n  - {ext}\n",
        encoding="utf-8",
    )
    (proj / "generation.yaml").write_text(
        "format: rulekit/generation@1\nnames: [Maya, Liam]\n", encoding="utf-8"
    )
    return load_project(proj)


def test_cross_file_and_cross_pack_template_imports_expand_and_group(tmp_path: Path):
    proj = _build_two_pack_template_project(tmp_path)
    rule_ids = {r.id for r in proj.registry.rules}
    ask_ids = {a.id for a in proj.registry.asks}
    assert {"base/hold-fruit", "base/hold-fruit-also", "ext/hold-vessel"} <= rule_ids
    assert {"ask/base-hold-fruit", "ask/ext-hold-vessel"} <= ask_ids

    # Cross-file & cross-pack variants share the exact same template provenance!
    rt = proj.source_index.rule_templates
    shared_path = (tmp_path / "packs" / "base" / "templates" / "shared.yaml").resolve()
    assert rt["base/hold-fruit"].path == shared_path
    assert rt["base/hold-fruit-also"].path == shared_path
    assert rt["ext/hold-vessel"].path == shared_path
    assert rt["base/hold-fruit"].label == "holding-frame"
    assert rt["ext/hold-vessel"].label == "holding-frame"

    # similarity.py automatically recognizes cross-file declared template siblings!
    aln = align_rules(proj, "base/hold-fruit", "ext/hold-vessel")
    assert aln["declared_template_sibling"] is True
    assert aln["template_name"] == "holding-frame"
    hidden = find_similar_rules(proj, "base/hold-fruit", include_declared_templates=False)
    assert "ext/hold-vessel" not in {n["id"] for n in hidden["neighbors"]}
    shown = find_similar_rules(proj, "base/hold-fruit", include_declared_templates=True)
    assert "ext/hold-vessel" in {n["id"] for n in shown["neighbors"]}

    # Clean project has zero template lint warnings
    warnings = [f for f in lint_templates(proj.packs) if f.level != "info"]
    assert warnings == []


@pytest.mark.parametrize("alternate_first", [False, True])
def test_session_expands_consumers_against_each_projects_dependencies(tmp_path: Path, alternate_first):
    original = _build_two_pack_template_project(tmp_path)
    base = tmp_path / "packs/base"
    alternate = shutil.copytree(base, tmp_path / "alternate/base")
    library = alternate / "templates/shared.yaml"
    library.write_text(library.read_text().replace("verb_cat: state_verb", "verb_cat: alt_state_verb"))
    second = tmp_path / "alternate"
    (second / "project.yaml").write_text(
        "format: rulekit/project@1\nname: alternate\npacks: [./base, ../packs/ext]\n"
    )
    projects = [(original.root, base, "state_verb"), (second, alternate, "alt_state_verb")]
    if alternate_first:
        projects.reverse()

    session = ValidationSession()
    for root, owner, category in projects:
        project = session.project(root)
        rule = next(r for r in project.registry.rules if r.id == "ext/hold-vessel")
        assert rule.match["sentence"][1].cat == category
        assert project.source_index.rule_templates[rule.id].path == owner / "templates/shared.yaml"
        assert session.project(root).packs[-1] is project.packs[-1]


def test_multi_file_source_provenance_and_yaml_cache_roundtrip(tmp_path: Path, monkeypatch):
    cache_dir = tmp_path / "cache"
    monkeypatch.setenv("RULEKIT_CACHE_DIR", str(cache_dir))
    monkeypatch.setenv("RULEKIT_TEST_CACHE", "1")

    proj1 = _build_two_pack_template_project(tmp_path)
    shared_path = (tmp_path / "packs" / "base" / "templates" / "shared.yaml").resolve()
    b_path = (tmp_path / "packs" / "base" / "rules" / "b.yaml").resolve()

    def check_sources(p: Project):
        sidx = p.source_index
        # Variant declaration lives in b.yaml
        assert sidx.rules["base/hold-fruit-also"].path == b_path
        # Template definition lives in shared.yaml
        assert (str(shared_path), "holding-frame") in sidx.template_defs
        assert sidx.template_defs[(str(shared_path), "holding-frame")].path == shared_path
        # Token 0 (opening argument) lives in b.yaml; Token 1 (who from template body) lives in shared.yaml!
        assert sidx.rule_tokens[("base/hold-fruit-also", 0)].path == b_path
        assert sidx.rule_tokens[("base/hold-fruit-also", 1)].path == shared_path

    check_sources(proj1)
    # Reload from warm YAML cache: multi-file SourceRef paths MUST survive cache round-trip!
    proj2 = load_project(tmp_path / "proj")
    check_sources(proj2)
    assert proj1.registry.fingerprint == proj2.registry.fingerprint

    # Editing base/templates/shared.yaml invalidates BOTH base and ext caches & fingerprints!
    shared_text = shared_path.read_text(encoding="utf-8")
    shared_path.write_text(
        shared_text.replace("verb_cat: state_verb", "verb_cat: alt_state_verb"),
        encoding="utf-8",
    )
    proj3 = load_project(tmp_path / "proj")
    assert proj3.registry.fingerprint != proj1.registry.fingerprint
    ext_rule = next(r for r in proj3.registry.rules if r.id == "ext/hold-vessel")
    assert ext_rule.match["sentence"][1].cat == "alt_state_verb"


def test_edited_consumers_keep_positions_from_cached_library(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("RULEKIT_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("RULEKIT_TEST_CACHE", "1")
    cold = _build_two_pack_template_project(tmp_path)
    warm = load_project(cold.root)
    files = [tmp_path / "packs/base/rules/b.yaml", tmp_path / "packs/ext/rules/c.yaml"]
    shadow = compile_shadow_project(warm, {str(p): "# edited\n" + p.read_text() for p in files})
    assert shadow.ok, shadow.error
    before = cold.source_index
    after = shadow.project.source_index
    for rid, token in [("base/hold-fruit-also", 1), ("ext/hold-vessel", 0), ("ask/ext-hold-vessel", 0)]:
        assert before.rule_templates[rid].line > 1
        assert before.rule_tokens[rid, token].line > 1
        assert after.rule_templates[rid] == before.rule_templates[rid]
        assert after.rule_tokens[rid, token] == before.rule_tokens[rid, token]
    # The spliced argument belongs to the edited file and does move.
    key = ("base/hold-fruit-also", 0)
    assert after.rule_tokens[key].line == before.rule_tokens[key].line + 1


def test_cross_pack_fingerprints_are_portable_and_track_library_edits(tmp_path: Path):
    first = _build_two_pack_template_project(tmp_path / "first")
    second = _build_two_pack_template_project(tmp_path / "second")
    assert first.packs[-1].fingerprint == second.packs[-1].fingerprint
    assert first.registry.fingerprint == second.registry.fingerprint
    rid = "ext/hold-vessel"
    assert first.source_index.rule_templates[rid].path != second.source_index.rule_templates[rid].path

    library = second.source_index.rule_templates[rid].path
    library.write_text(library.read_text().replace("verb_cat: state_verb", "verb_cat: alt_state_verb"))
    edited = load_project(second.root)
    assert edited.packs[-1].fingerprint != first.packs[-1].fingerprint
    assert edited.registry.fingerprint != first.registry.fingerprint


@pytest.mark.parametrize("key", ["format", "template_imports"])
def test_quoted_yaml_keys_resolve_imports_on_cold_and_warm_loads(tmp_path: Path, monkeypatch, key):
    monkeypatch.setenv("RULEKIT_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("RULEKIT_TEST_CACHE", "1")
    original = _build_two_pack_template_project(tmp_path)
    base = tmp_path / "packs/base"
    # An importer sorted before a self-contained rule file must keep its place.
    (base / "rules/z.yaml").write_text("format: rulekit/rules@1\nrules: []\n")
    path = base / ("templates/shared.yaml" if key == "format" else "rules/a.yaml")
    path.write_text(path.read_text().replace(f"{key}:", f'"{key}":'))

    for _ in range(2):
        loaded = load_project(original.root)
        assert [p.name for p in loaded.packs[0].rule_doc_paths] == ["a.yaml", "b.yaml", "z.yaml"]
        assert loaded.registry.rules == original.registry.rules
        assert loaded.registry.asks == original.registry.asks
        assert loaded.source_index.rule_templates == original.source_index.rule_templates


@pytest.mark.parametrize("kind", ["premise", "ask"])
@pytest.mark.parametrize("invalid_body", [True, False], ids=["unknown-field", "invalid-default"])
def test_unused_templates_validate_typed_default_expansion(kind, invalid_body):
    if invalid_body:
        template = {"kind": kind, "rule": {"garbage": 1}}
    else:
        sequence = "sentence" if kind == "premise" else "question"
        template = {
            "kind": kind,
            "parameters": {"token": {"invalid_token_field": True}},
            "rule": {"match": {sequence: [{"parameter": "token"}]}},
        }
    with pytest.raises(ValidationError, match=f"{kind} template 'orphan'") as exc:
        TemplatesDoc.model_validate({
            "format": "rulekit/templates@1",
            "templates": {"orphan": template},
        })
    assert ("garbage" if invalid_body else "invalid_token_field") in str(exc.value)


def test_cross_file_template_fail_closed_errors(tmp_path: Path):
    proj = _build_two_pack_template_project(tmp_path)
    base_root = tmp_path / "packs" / "base"
    ext_root = tmp_path / "packs" / "ext"

    # 1. Missing kind on rulekit/templates@1 fails schema validation
    with pytest.raises(ValidationError, match="must declare kind"):
        TemplatesDoc.model_validate({
            "format": "rulekit/templates@1",
            "templates": {"bad": {"parameters": {}, "rule": {"match": {"sentence": []}}}},
        })

    # 2. '/' in template name fails schema validation
    with pytest.raises(ValidationError, match="cannot contain '/'"):
        TemplatesDoc.model_validate({
            "format": "rulekit/templates@1",
            "templates": {"a/b": {"kind": "premise", "parameters": {}, "rule": {"match": {"sentence": []}}}},
        })

    # 3. Unused parameter in library template fails even with 0 variants
    with pytest.raises(ValidationError, match="unused parameters"):
        TemplatesDoc.model_validate({
            "format": "rulekit/templates@1",
            "templates": {"bad": {"kind": "premise", "parameters": {"dead": 1}, "rule": {"match": {"sentence": []}}}},
        })

    # 4. Undeclared cross-pack dependency fails at load
    other = tmp_path / "packs" / "rogue"
    (other / "rules").mkdir(parents=True)
    (other / "pack.yaml").write_text("format: rulekit/pack@1\nname: rogue\n", encoding="utf-8")
    (other / "rules" / "r.yaml").write_text(
        """format: rulekit/rules@1
template_imports:
  b: base:templates/shared.yaml
variants:
  - {id: rogue/x, template: b/holding-frame}
""",
        encoding="utf-8",
    )
    with pytest.raises(PackError, match="not listed in 'rogue' pack.yaml requires"):
        load_packs([base_root, other])

    # 5. Path traversal escape fails
    bad_rules = ext_root / "rules" / "c.yaml"
    orig_c = bad_rules.read_text(encoding="utf-8")
    try:
        bad_rules.write_text(
            """format: rulekit/rules@1
template_imports:
  esc: ../base/templates/shared.yaml
variants:
  - {id: ext/esc, template: esc/holding-frame}
""",
            encoding="utf-8",
        )
        with pytest.raises(PackError, match="escapes pack"):
            load_packs([ext_root])

        # 6. Wrong kind (ask template used in premise variants) fails
        bad_rules.write_text(
            """format: rulekit/rules@1
template_imports:
  base_sh: base:templates/shared.yaml
variants:
  - {id: ext/wrong-kind, template: base_sh/holding-ask}
""",
            encoding="utf-8",
        )
        with pytest.raises(PackError, match="has kind 'ask'"):
            load_packs([ext_root])

        # 7. Unused template_imports alias fails
        bad_rules.write_text(
            """format: rulekit/rules@1
template_imports:
  base_sh: base:templates/shared.yaml
rules: []
""",
            encoding="utf-8",
        )
        with pytest.raises(PackError, match="unused template_imports"):
            load_packs([ext_root])

        # 8. Importing a rules@1 file instead of templates@1 fails
        bad_rules.write_text(
            """format: rulekit/rules@1
template_imports:
  bad: base:rules/a.yaml
variants:
  - {id: ext/bad, template: bad/holding-frame}
""",
            encoding="utf-8",
        )
        with pytest.raises(PackError, match="not a rulekit/templates@1"):
            load_packs([ext_root])
    finally:
        bad_rules.write_text(orig_c, encoding="utf-8")
    assert proj.registry.fingerprint  # fixture intact


def test_shadow_compile_cascades_template_edits_to_dependent_packs(tmp_path: Path):
    proj = _build_two_pack_template_project(tmp_path)
    shared_path = (tmp_path / "packs" / "base" / "templates" / "shared.yaml").resolve()
    orig = shared_path.read_text(encoding="utf-8")
    edited = orig.replace("verb_cat: state_verb", "verb_cat: alt_state_verb")

    shadow = compile_shadow_project(proj, {str(shared_path): edited})
    assert shadow.ok is True, shadow.error
    assert shadow.project is not None
    # Dependent pack ext's variant was automatically recompiled in shadow memory!
    ext_rule = next(r for r in shadow.project.registry.rules if r.id == "ext/hold-vessel")
    assert ext_rule.match["sentence"][1].cat == "alt_state_verb"
    # Disk untouched
    assert shared_path.read_text(encoding="utf-8") == orig


@pytest.mark.parametrize("explicit_base", [False, True])
def test_shadow_resolves_edited_requires_before_imports(tmp_path: Path, explicit_base):
    original = _build_two_pack_template_project(tmp_path)
    ext = tmp_path / "packs/ext"
    manifest = ext / "pack.yaml"
    consumer = ext / "rules/c.yaml"
    edits = {str(path): path.read_text() for path in (manifest, consumer)}
    manifest.write_text("format: rulekit/pack@1\nname: ext\n")
    consumer.write_text("format: rulekit/rules@1\nrules: []\n")
    if explicit_base:
        # The dependency originally follows its consumer in project order.
        with (original.root / "project.yaml").open("a") as stream:
            stream.write("  - ../packs/base\n")
    before = load_project(original.root)
    assert before.packs[0].name == "ext"
    shadow = compile_shadow_project(before, edits)
    assert shadow.ok, shadow.error
    assert [p.name for p in shadow.project.packs] == ["base", "ext"]
    assert shadow.project.registry.fingerprint == original.registry.fingerprint
    assert shadow.project.source_index.rule_templates == original.source_index.rule_templates
    assert not before.packs[0].manifest.requires
    assert "requires" not in manifest.read_text()
    assert "template_imports" not in consumer.read_text()


def test_shadow_rejects_dependency_cycle_in_manifest_edit(tmp_path: Path):
    project = _build_two_pack_template_project(tmp_path)
    manifest = tmp_path / "packs/base/pack.yaml"
    shadow = compile_shadow_project(project, {str(manifest): manifest.read_text() + "requires: [ext]\n"})
    assert not shadow.ok
    assert "dependency cycle" in shadow.error


def test_overlay_promotion_loads_imports_from_base_project(tmp_path: Path):
    project = _build_two_pack_template_project(tmp_path)
    (project.root / "project.yaml").write_text(
        "format: rulekit/project@1\nname: base-only\npacks: [../packs/base]\n"
    )
    base_project = load_project(project.root)
    overlay = shutil.move(tmp_path / "packs/ext", tmp_path / "overlay")
    result = check_overlay_promotion(overlay, base_project)
    assert result["pack_name"] == "ext"
    assert result["summary"]["premises"] == result["summary"]["asks"] == 1
    assert result["generation"][0]["rule_id"] == "ext/hold-vessel"


def test_exact_unification_lint_gates_and_ripple_reuse_check(tmp_path: Path):
    proj = _build_two_pack_template_project(tmp_path)
    c_path = (tmp_path / "packs" / "ext" / "rules" / "c.yaml").resolve()
    orig_c = c_path.read_text(encoding="utf-8")

    # Add a standalone rule in ext/rules/c.yaml that duplicates base:templates/shared.yaml#holding-frame
    dup_c = orig_c + """
rules:
  - id: ext/standalone-dup
    description: "Copy-pasted holding rule."
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, cat: alt_state_verb}
        - {slot: amt, cat: fruit, counted: true}
    consumes: [amt]
    emits:
      - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{v}"}
"""
    ripple = preview_dry_run_ripple(proj, {str(c_path): dup_c}, run_canary=False)
    assert ripple["ok"] is True

    # 1. Delta lint catches standalone-matches-shared-template
    assert any(f["code"] == "standalone-matches-shared-template" for f in ripple["new_lint"])

    # 2. Readiness Check #6 catches exact match and provides ready-to-paste variant YAML!
    rep = next(r for r in ripple["readiness"] if r["id"] == "ext/standalone-dup")
    reuse_ck = next(c for c in rep["checks"] if c["id"] == "template_reuse")
    assert reuse_ck["status"] == "warn"
    assert "base:templates/shared.yaml#holding-frame" in reuse_ck["message"]
    assert "template_imports:" in reuse_ck["suggested_yaml"]
    assert "ext/standalone-dup" in reuse_ck["suggested_yaml"]

    # 3. Distinct standalone rule (base/unrelated-in-vessel) produces ZERO false positives
    unrelated = next(r for r in proj.registry.rules if r.id == "base/unrelated-in-vessel")
    assert find_matching_shared_template(proj, unrelated) is None

    # 4. Direct match_rule_against_template returns minimal overrides only
    tmpl = next(iter(proj.packs[0].templates.values())).templates["holding-frame"]
    dup_rule = next(r for r in compile_shadow_project(proj, {str(c_path): dup_c}).project.registry.rules if r.id == "ext/standalone-dup")
    args = match_rule_against_template(dup_rule, tmpl)
    assert args == {"verb_cat": "alt_state_verb"}

    # 5. Duplicate local template definition & unused shared template lint checks
    shared_path = (tmp_path / "packs" / "base" / "templates" / "shared.yaml").resolve()
    orig_shared = shared_path.read_text(encoding="utf-8")
    unused_shared = orig_shared + """
  orphan-frame:
    kind: premise
    parameters: {}
    rule:
      phase: read
      match:
        sentence:
          - {slot: who, type: name}
          - {lit: in}
          - {slot: box, cat: vessel, uncounted: true}
      emits: []
"""
    sh_unused = compile_shadow_project(proj, {str(shared_path): unused_shared})
    assert sh_unused.ok
    assert any(f.code == "template-unused-shared" and "orphan-frame" in f.message for f in lint_templates(sh_unused.project.packs))

    dup_local_c = orig_c + """
templates:
  copied-ask:
    kind: ask
    parameters:
      item_cat: fruit
    rule:
      match:
        question:
          - {lit: how}
          - {lit: many}
          - {slot: item, cat: {parameter: item_cat}, number: plural, uncounted: true}
          - {lit: does}
          - {slot: who, type: name}
          - {lit: have}
      resolves:
        consumer: single-entity
        entity: "{who}"
        measure: "{item}"
"""
    sh_dup = compile_shadow_project(proj, {str(c_path): dup_local_c})
    assert sh_dup.ok
    assert any(f.code == "template-duplicate-definition" for f in lint_templates(sh_dup.project.packs))


def test_catalog_triage_scaffold_migration_drafter_editor_api_and_mcp(tmp_path: Path):
    proj = _build_two_pack_template_project(tmp_path)

    # 1. Template catalog
    cat = list_template_catalog(proj)
    assert cat["shared_template_count"] == 2
    by_name = {t["name"]: t for t in cat["templates"]}
    assert by_name["holding-frame"]["usage_count"] == 3
    assert by_name["holding-frame"]["using_file_count"] == 3
    assert by_name["holding-frame"]["import_spec_cross_pack"] == "base:templates/shared.yaml"
    assert by_name["holding-ask"]["usage_count"] == 2

    # 2. Cross-file shared template migration drafter (bridges base/a.yaml & ext/c.yaml!)
    mig = draft_shared_template_migration(proj, ["base/hold-fruit", "ext/hold-vessel"])
    assert mig["schema_valid"] is True, mig["validation_error"]
    assert mig["expansion_matches"] is True, mig["expansion_differences"]
    assert mig["target_pack"] == "base"
    assert len(mig["file_patches"]) == 2
    assert "format: rulekit/templates@1" in mig["library_yaml"]
    assert any(fp["import_spec"].startswith("base:") for fp in mig["file_patches"])

    # 3. Triage recommends shared template & scaffolds template_imports + variants
    # "Maya holds 4 apples." uses alt_state_verb which no holding-frame variant matches yet -> premise_rule gap!
    tri = triage_passage(proj, "Maya holds 4 apples. How many apples does Maya have?")
    assert tri["diagnosis_stage"] in {"category", "premise_rule"}
    if tri["diagnosis_stage"] == "premise_rule":
        assert tri["closest_shared_templates"]
        assert tri["closest_shared_templates"][0]["name"] == "holding-frame"
        assert "template_imports:" in tri["scaffold"]

    # 4. EditorInspector resolves imported template reference 'sh/holding-frame'
    inspector = EditorInspector(proj)
    insp = inspector.inspect("sh/holding-frame", hint="template")
    assert insp["found"] is True
    assert insp["primary"]["kind"] == "template"
    assert insp["primary"]["name"] == "holding-frame"
    assert insp["primary"]["source"]["path"].endswith("templates/shared.yaml")

    # 5. REST API endpoints
    state = ServerState(proj.root)
    router = build_router(state, background_reads=False)
    endpoints = {r.path: r.endpoint for r in router.routes}
    api_cat = endpoints["/api/explore/templates"](pack=None, kind="all", include_local=False, q="", limit=50)
    assert api_cat["shared_template_count"] == 2
    api_mig = endpoints["/api/explore/patterns/draft-shared-template"](
        DraftSharedTemplateBody(rule_ids=["base/hold-fruit", "ext/hold-vessel"])
    )
    assert api_mig["expansion_matches"] is True

    # 6. Read-only MCP parity
    srv = GenerationMCPServer(proj.root)
    assert {"explore_template_catalog", "author_draft_shared_template"} <= set(TOOL_MAP)
    listed = {t["name"]: t for t in srv.tool_definitions()}
    assert listed["explore_template_catalog"]["annotations"]["readOnlyHint"] is True
    assert listed["author_draft_shared_template"]["annotations"]["readOnlyHint"] is True

    def call(name: str, arguments: dict):
        resp = srv.handle_message({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        })
        assert resp is not None and resp["result"]["isError"] is False, resp
        return resp["result"]["structuredContent"]

    mcp_cat = call("explore_template_catalog", {"kind": "premise"})
    assert mcp_cat["total"] == 1
    assert mcp_cat["templates"][0]["name"] == "holding-frame"
    mcp_mig = call("author_draft_shared_template", {"rule_ids": ["base/hold-fruit", "ext/hold-vessel"]})
    assert mcp_mig["expansion_matches"] is True

    # Verify standalone compile_registry works on load_packs([ext]) too
    reg = compile_registry(load_packs([tmp_path / "packs" / "ext"]))
    assert any(r.id == "ext/hold-vessel" for r in reg.rules)


def test_unifier_dotted_list_splice_and_ask_variant_generation():
    """match_rule_against_template handles dotted list-splice params, role-expanded tokens, and AskVariant.generation."""
    from rulekit.data.rule_templates import match_rule_against_template
    from rulekit.data.schemas import AskRule, PatternRule, TemplatesDoc

    # 1. Dotted list-splice parameter (offset.tokens) + whole dict replacement (standard)
    prem_doc = TemplatesDoc.model_validate({
        "format": "rulekit/templates@1",
        "templates": {
            "rel-frame": {
                "kind": "premise",
                "parameters": {
                    "offset": {"tokens": [], "value": 0.0, "consumes": []},
                    "target": {"slot": "item", "cat": "fruit", "counted": True},
                },
                "rule": {
                    "phase": "read",
                    "match": {
                        "sentence": [
                            {"slot": "who", "type": "name"},
                            {"parameter": "offset.tokens"},
                            {"parameter": "target"},
                        ]
                    },
                    "consumes": {"parameter": "offset.consumes"},
                    "emits": [
                        {
                            "fact": "quantity",
                            "entity": "{who}",
                            "measure": "{item}",
                            "value": "item",
                            "offset": {"parameter": "offset.value"},
                        }
                    ],
                },
            }
        },
    })
    prem_tmpl = prem_doc.templates["rel-frame"]

    # Standalone rule with 0 offset tokens AND different target dict keys (must NOT inherit cat: fruit!)
    r_plain = PatternRule.model_validate({
        "id": "demo/plain-rel",
        "phase": "read",
        "match": {"sentence": [{"slot": "who", "type": "name"}, {"slot": "item", "type": "plural"}]},
        "emits": [{"fact": "quantity", "entity": "{who}", "measure": "{item}", "value": "item", "offset": 0.0}],
    })
    args_plain = match_rule_against_template(r_plain, prem_tmpl)
    assert args_plain is not None
    assert args_plain == {"target": {"slot": "item", "type": "plural"}}

    # Standalone rule with 2 offset tokens spliced via dotted offset.tokens
    r_affine = PatternRule.model_validate({
        "id": "demo/affine-rel",
        "phase": "read",
        "match": {
            "sentence": [
                {"slot": "who", "type": "name"},
                {"slot": "n", "type": "number"},
                {"lit": "more"},
                {"slot": "item", "cat": "fruit", "counted": True},
            ]
        },
        "consumes": ["n"],
        "emits": [{"fact": "quantity", "entity": "{who}", "measure": "{item}", "value": "item", "offset": "n"}],
    })
    args_affine = match_rule_against_template(r_affine, prem_tmpl)
    assert args_affine is not None
    assert args_affine["offset"]["value"] == "n"
    assert len(args_affine["offset"]["tokens"]) == 2

    # 2. Ask template with role-expanded MatchToken and variant-level generation outside template.rule
    ask_doc = TemplatesDoc.model_validate({
        "format": "rulekit/templates@1",
        "templates": {
            "truth-ask": {
                "kind": "ask",
                "parameters": {
                    "verb": {"lit": "has"},
                    "pred_key": "have {pred}",
                },
                "rule": {
                    "match": {
                        "question": [
                            {"lit": "is", "at_start": True, "slot": "wrapper", "capture_role": "verb"},
                            {"role": "expletive_pronoun", "slot": "expletive", "capture_role": "pronoun"},
                            {"lit": "true"},
                            {"role": "clause_link"},
                            {"slot": "who", "type": "name"},
                            {"parameter": "verb"},
                            {"slot": "pred", "span": True},
                        ]
                    },
                    "satisfies": {"wrapper": ["subject"], "expletive": ["refers"]},
                    "resolves": {
                        "consumer": "logic-verdict",
                        "entity": "{who}",
                        "pred": {"parameter": "pred_key"},
                        "polarity": "true",
                    },
                },
            }
        },
    })
    ask_tmpl = ask_doc.templates["truth-ask"]
    standalone_ask = AskRule.model_validate({
        "id": "ask/demo-truth-verbal",
        "match": {
            "question": [
                {"lit": "is", "at_start": True, "slot": "wrapper", "capture_role": "verb"},
                {"role": "expletive_pronoun", "slot": "expletive", "capture_role": "pronoun"},
                {"lit": "true"},
                {"role": "clause_link"},
                {"slot": "who", "type": "name"},
                {"slot": "v", "type": "nonstate_verb"},
                {"slot": "pred", "span": True},
            ]
        },
        "satisfies": {"wrapper": ["subject"], "expletive": ["refers"]},
        "generation": {"recognition_only": True},
        "resolves": {
            "consumer": "logic-verdict",
            "entity": "{who}",
            "pred": "{v} {pred}",
            "polarity": "true",
        },
    })
    args_ask = match_rule_against_template(standalone_ask, ask_tmpl)
    assert args_ask is not None
    assert args_ask["verb"] == {"slot": "v", "type": "nonstate_verb"}
    assert args_ask["pred_key"] == "{v} {pred}"


def test_warm_cache_skips_reparsing_importing_rule_files(tmp_path: Path, monkeypatch):
    """Warm loads resolve template_imports from cached metadata without reparsing importing YAML files."""
    import rulekit.data.packs as packs_mod

    monkeypatch.setenv("RULEKIT_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("RULEKIT_TEST_CACHE", "1")
    cold = _build_two_pack_template_project(tmp_path)

    parsed_files: list[str] = []
    orig_parse = packs_mod._parse_document_bytes

    def spy(path: Path, content: bytes, *, build_sources: bool):
        parsed_files.append(path.name)
        return orig_parse(path, content, build_sources=build_sources)

    monkeypatch.setattr(packs_mod, "_parse_document_bytes", spy)
    warm = load_project(cold.root)
    assert parsed_files == [], f"warm load unexpectedly reparsed files: {parsed_files}"
    assert warm.registry.fingerprint == cold.registry.fingerprint
    assert warm.source_index.rule_templates == cold.source_index.rule_templates

    # Editing the imported library causes only the library + its importing consumers to lazily reparse
    shared = tmp_path / "packs" / "base" / "templates" / "shared.yaml"
    shared.write_text(shared.read_text().replace("verb_cat: state_verb", "verb_cat: alt_state_verb"))
    updated = load_project(cold.root)
    assert "shared.yaml" in parsed_files
    assert {"a.yaml", "b.yaml", "c.yaml"} <= set(parsed_files)
    ext_rule = next(r for r in updated.registry.rules if r.id == "ext/hold-vessel")
    assert ext_rule.match["sentence"][1].cat == "alt_state_verb"


def test_shadow_template_edit_does_not_write_to_disk_cache(tmp_path: Path, monkeypatch):
    """Shadow-compiling an unsaved template library edit never writes ephemeral entries to disk cache."""
    cache_dir = tmp_path / "cache"
    monkeypatch.setenv("RULEKIT_CACHE_DIR", str(cache_dir))
    monkeypatch.setenv("RULEKIT_TEST_CACHE", "1")
    cold = _build_two_pack_template_project(tmp_path)
    warm = load_project(cold.root)
    before_files = sorted(str(p) for p in cache_dir.rglob("*") if p.is_file())
    assert before_files

    shared = tmp_path / "packs" / "base" / "templates" / "shared.yaml"
    edited = shared.read_text().replace("verb_cat: state_verb", "verb_cat: alt_state_verb")
    shadow = compile_shadow_project(warm, {str(shared): edited})
    assert shadow.ok, shadow.error
    ext_rule = next(r for r in shadow.project.registry.rules if r.id == "ext/hold-vessel")
    assert ext_rule.match["sentence"][1].cat == "alt_state_verb"
    after_files = sorted(str(p) for p in cache_dir.rglob("*") if p.is_file())
    assert after_files == before_files


def test_overlay_promotion_flags_standalone_matching_base_template(tmp_path: Path):
    """check_overlay_promotion runs lint_templates and flags standalone rules duplicating a base shared template."""
    project = _build_two_pack_template_project(tmp_path)
    (project.root / "project.yaml").write_text(
        "format: rulekit/project@1\nname: base-only\npacks: [../packs/base]\n"
    )
    base_project = load_project(project.root)
    overlay = Path(shutil.move(tmp_path / "packs/ext", tmp_path / "overlay"))
    # Replace ext/rules/c.yaml with a standalone copy of base:templates/shared.yaml#holding-frame
    (overlay / "rules/c.yaml").write_text(
        """\
format: rulekit/rules@1
rules:
  - id: ext/standalone-copy
    phase: read
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, cat: state_verb}
        - {slot: amt, cat: vessel, counted: true}
    consumes: [amt]
    emits:
      - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{v}"}
"""
    )
    result = check_overlay_promotion(overlay, base_project)
    codes = {f["code"] for f in result["new_lint_findings"]}
    assert "standalone-matches-shared-template" in codes


def test_validate_template_definition_rejects_missing_kind():
    """validate_template_definition fails closed if called on a template without an explicit kind."""
    from rulekit.data.rule_templates import validate_template_definition
    from rulekit.data.schemas import RuleTemplate

    tmpl = RuleTemplate(parameters={}, rule={"phase": "read", "match": {"sentence": []}})
    with pytest.raises(ValueError, match="requires explicit kind"):
        validate_template_definition("untyped", tmpl)


def test_curated_ships_pilot_shared_template_libraries_cleanly():
    """projects/curated loads both pilot shared template libraries with live cross-file reuse and zero lint warnings."""
    curated = load_project(Path("projects/curated"))
    cat = list_template_catalog(curated)
    by_name = {t["name"]: t for t in cat["templates"] if t["scope"] == "shared"}
    assert "possessive-standard-relation" in by_name
    assert by_name["possessive-standard-relation"]["usage_count"] >= 4
    assert len(by_name["possessive-standard-relation"]["using_files"]) >= 2
    assert "impersonal-universal-no-ask" in by_name
    assert by_name["impersonal-universal-no-ask"]["usage_count"] >= 6
    assert len(by_name["impersonal-universal-no-ask"]["using_files"]) >= 2

    findings = lint_templates(curated.packs)
    assert not [f for f in findings if f.level in ("error", "warning")], findings
