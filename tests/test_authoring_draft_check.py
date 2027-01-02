"""Tests for read-only pre-authoring Draft YAML Check (core engine, API, MCP, and CLI)."""

from __future__ import annotations

import json
from pathlib import Path

from rulekit import cli
from rulekit.authoring import check_draft_yaml
from rulekit.data.project import Project, load_project
from rulekit.mcp.server import TOOL_MAP, GenerationMCPServer
from rulekit.server.api import AuthorCheckDraftBody, ServerState, build_router


def _build_draft_test_project(tmp_path: Path) -> Project:
    """Create a minimal two-pack project (base + ext) with shared, unused, and local templates."""
    packs = tmp_path / "packs"
    base = packs / "base"
    ext = packs / "ext"
    for d in (base / "lexicon", base / "categories", base / "templates", base / "rules",
              ext / "categories", ext / "rules"):
        d.mkdir(parents=True, exist_ok=True)

    (base / "pack.yaml").write_text(
        "format: rulekit/pack@1\nname: base\nversion: 0.1.0\n",
        encoding="utf-8",
    )
    (base / "lexicon" / "core.yaml").write_text(
        """\
format: rulekit/lexicon@1
entries:
  maya: {senses: [proper_name]}
  liam: {senses: [proper_name]}
  have: {senses: [verb]}
  hold: {senses: [verb]}
  keep: {senses: [verb]}
  apple: {senses: [noun], plural: apples}
  pear: {senses: [noun], plural: pears}
  jar: {senses: [noun], plural: jars}
  box: {senses: [noun], plural: boxes}
  crate: {senses: [noun], plural: crates}
  the: {senses: [article]}
  in: {senses: [preposition]}
  how: {senses: [interrogative]}
  many: {senses: [quantifier]}
  does: {senses: [auxiliary]}
  also: {senses: [adverb]}
  ".": {senses: [punctuation]}
""",
        encoding="utf-8",
    )
    (base / "categories" / "core.yaml").write_text(
        """\
format: rulekit/categories@1
categories:
  possession_verb: {parent: verb}
  state_verb: {parent: possession_verb}
  storage_verb: {parent: possession_verb}
  thing: {parent: noun}
  fruit: {parent: thing}
  vessel: {parent: thing}
  additive_adv: {parent: adverb}
members:
  state_verb: [have]
  storage_verb: [hold, keep]
  fruit: [apple, pear]
  vessel: [jar, box, crate]
  additive_adv: [also]
""",
        encoding="utf-8",
    )
    # Shared template library with ONE used template and ONE 0-usage template!
    (base / "templates" / "shared.yaml").write_text(
        """\
format: rulekit/templates@1
templates:
  holding-frame:
    kind: premise
    description: "Reusable subject + state verb + counted item."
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
  unused-storage-frame:
    kind: premise
    description: "Unused shared template for stored counts inside a vessel."
    parameters:
      item_cat: fruit
    rule:
      phase: read
      match:
        sentence:
          - {slot: who, type: name}
          - {slot: v, cat: storage_verb}
          - {slot: amt, cat: {parameter: item_cat}, counted: true}
          - {lit: in}
          - {slot: box, cat: vessel, referential: true}
      consumes: [amt]
      emits:
        - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{v}"}
""",
        encoding="utf-8",
    )
    (base / "rules" / "a.yaml").write_text(
        """\
format: rulekit/rules@1
template_imports:
  sh: templates/shared.yaml
templates:
  local-how-many:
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
variants:
  - id: base/hold-fruit
    template: sh/holding-frame
    description: "Fruit holding."
    arguments:
      item_cat: fruit
ask_variants:
  - id: ask/base-hold-fruit
    template: local-how-many
    arguments:
      item_cat: fruit
rules:
  - id: base/standalone-keep-fruit
    phase: read
    description: "Standalone rule for keeping fruit."
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, cat: storage_verb}
        - {slot: amt, cat: fruit, counted: true}
        - {lit: ".", consume_skipped: true}
    consumes: [amt]
    emits:
      - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{v}"}
""",
        encoding="utf-8",
    )

    (ext / "pack.yaml").write_text(
        "format: rulekit/pack@1\nname: ext\nversion: 0.1.0\nrequires: [base]\n",
        encoding="utf-8",
    )
    (ext / "rules" / "c.yaml").write_text(
        """\
format: rulekit/rules@1
rules:
  - id: ext/standalone-keep-vessel
    phase: read
    description: "Standalone cross-pack rule for keeping vessels."
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, cat: storage_verb}
        - {slot: amt, cat: vessel, counted: true}
        - {lit: ".", consume_skipped: true}
    consumes: [amt]
    emits:
      - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{v}"}
""",
        encoding="utf-8",
    )

    proj_dir = tmp_path / "proj"
    proj_dir.mkdir()
    (proj_dir / "project.yaml").write_text(
        "format: rulekit/project@1\nname: draft-test\npacks:\n  - ../packs/base\n  - ../packs/ext\n",
        encoding="utf-8",
    )
    return load_project(proj_dir)


def test_draft_rules_exact_template_match_and_bare_fragment(tmp_path: Path):
    proj = _build_draft_test_project(tmp_path)

    # Bare single-rule fragment without `format:` or `id:` — matches shared `base:templates/shared.yaml#holding-frame`
    draft = """\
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
    res = check_draft_yaml(proj, draft, target_pack="ext")
    assert res["ok"] is True
    assert res["detected_format"] == "rulekit/rules@1"
    assert res["wrapped_fragment"] is True
    assert res["summary"]["exact_template_matches"] == 1
    item = res["items"][0]
    assert item["verdict"] == "exact_template_match"
    m = item["exact_template_match"]
    assert m is not None
    assert m["template_name"] == "holding-frame"
    assert m["import_spec"] == "base:templates/shared.yaml"
    assert "template_imports:" in m["snippet"]
    assert "holding-frame" in m["snippet"]
    assert any(r["id"] == "base/hold-fruit" for r in item["similar_rules"])
    assert item["similar_rules"][0]["cells"]


def test_draft_rules_fuzzy_matches_zero_usage_shared_template_and_local_template(tmp_path: Path):
    proj = _build_draft_test_project(tmp_path)

    # Near-miss of 0-usage `unused-storage-frame` (uses `vessel` instead of `fruit`, plus a guard)
    draft_premise = """\
format: rulekit/rules@1
rules:
  - id: ext/stored-vessel-in-vessel
    phase: read
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, cat: state_verb}
        - {slot: amt, cat: vessel, counted: true}
        - {lit: in}
        - {slot: box, cat: vessel, referential: true}
    where:
      - number_compatible: [who, v]
    consumes: [amt]
    emits:
      - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{v}"}
"""
    res = check_draft_yaml(proj, draft_premise, target_pack="ext", min_similarity=0.65)
    assert res["ok"] is True
    item = res["items"][0]
    assert item["verdict"] == "close_match"
    assert item["exact_template_match"] is None
    tmpls = {t["name"]: t for t in item["similar_templates"]}
    assert "unused-storage-frame" in tmpls
    assert tmpls["unused-storage-frame"]["usage_count"] == 0
    assert tmpls["unused-storage-frame"]["similarity"] >= 0.75
    assert tmpls["unused-storage-frame"]["cells"]

    # Ask near-miss against local template `local-how-many` (visible when include_local_templates=True)
    draft_ask = """\
match:
  question:
    - {lit: how}
    - {lit: many}
    - {slot: item, cat: vessel, number: plural, uncounted: true}
    - {lit: does}
    - {slot: who, type: name}
    - {lit: have}
resolves:
  consumer: single-entity
  entity: "{who}"
  measure: "{item}"
"""
    res_with_local = check_draft_yaml(proj, draft_ask, target_pack="base", include_local_templates=True)
    assert res_with_local["ok"] is True
    assert res_with_local["wrapped_fragment"] is True
    assert any(t["name"] == "local-how-many" and t["scope"] == "local" for t in res_with_local["items"][0]["similar_templates"])

    res_no_local = check_draft_yaml(proj, draft_ask, target_pack="base", include_local_templates=False)
    assert not any(t["scope"] == "local" for t in res_no_local["items"][0]["similar_templates"])


def test_draft_templates_library_reports_absorbed_rules_duplicates_and_near_misses(tmp_path: Path):
    proj = _build_draft_test_project(tmp_path)

    # New shared template absorbing BOTH `base/standalone-keep-fruit` AND cross-pack `ext/standalone-keep-vessel`!
    draft_lib = """\
format: rulekit/templates@1
templates:
  keep-counted-item:
    kind: premise
    description: "Reusable storage-verb counted holding."
    parameters:
      item_cat: fruit
    rule:
      phase: read
      match:
        sentence:
          - {slot: who, type: name}
          - {slot: v, cat: storage_verb}
          - {slot: amt, cat: {parameter: item_cat}, counted: true}
          - {lit: ".", consume_skipped: true}
      consumes: [amt]
      emits:
        - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{v}"}
"""
    res = check_draft_yaml(
        proj,
        draft_lib,
        target_pack="base",
        draft_filename="templates/storage.yaml",
    )
    assert res["ok"] is True
    assert res["detected_format"] == "rulekit/templates@1"
    assert res["scanned_packs"] == ["base", "ext"]
    assert res["summary"]["absorbed_standalone_rules"] == 2
    assert res["summary"]["exact_duplicate_templates"] == 0
    item = res["items"][0]
    assert item["verdict"] == "exact_template_match"
    absorbed_ids = {r["id"] for r in item["absorbed_standalone_rules"]}
    assert absorbed_ids == {"base/standalone-keep-fruit", "ext/standalone-keep-vessel"}
    assert "templates/storage.yaml" in item["migration_yaml"]
    assert "base:templates/storage.yaml" in item["migration_yaml"]
    # Also surfaces fuzzy similar existing template `holding-frame`!
    assert any(t["name"] == "holding-frame" for t in item["similar_templates"])

    # Exact duplicate of existing shared template `holding-frame`
    dup_lib = (tmp_path / "packs" / "base" / "templates" / "shared.yaml").read_text(encoding="utf-8")
    res_dup = check_draft_yaml(proj, dup_lib, target_pack="base")
    assert res_dup["ok"] is True
    assert res_dup["summary"]["exact_duplicate_templates"] >= 2
    holding_item = next(it for it in res_dup["items"] if it["id"] == "holding-frame")
    assert holding_item["exact_duplicate_templates"]
    assert any(i["code"] == "template-duplicate-definition" for i in holding_item["issues"])


def test_draft_span_blocks_accept_compiler_senses_but_reject_typos(tmp_path):
    project = _build_draft_test_project(tmp_path)
    draft = """
rules:
  - id: base/subject-span
    match:
      sentence:
        - {slot: subject, span: true, span_blocks: [verb, quantifier, conjunction, proper_name, typo]}
    emits: []
"""
    result = check_draft_yaml(project, draft, target_pack="base")
    unknown = [i for i in result["items"][0]["issues"] if i["code"] == "unknown-category"]
    assert len(unknown) == 1 and "'typo'" in unknown[0]["message"]


def test_draft_check_preflight_errors_and_read_only_cache_invariant(tmp_path: Path, monkeypatch):
    cache_dir = tmp_path / "cache"
    monkeypatch.setenv("RULEKIT_CACHE_DIR", str(cache_dir))
    monkeypatch.setenv("RULEKIT_TEST_CACHE", "1")
    proj = _build_draft_test_project(tmp_path)
    yaml_cache_dir = cache_dir / "yaml"
    before_cache = sorted(str(p) for p in yaml_cache_dir.rglob("*") if p.is_file())

    # 1. Unknown pack
    bad_pack = check_draft_yaml(proj, "rules: []", target_pack="nonexistent")
    assert bad_pack["ok"] is False and "Unknown target pack" in bad_pack["error"]

    # 2. YAML syntax error
    bad_syn = check_draft_yaml(proj, "format: rulekit/rules@1\nrules: [\n", target_pack="base")
    assert bad_syn["ok"] is False and bad_syn.get("syntax_problems")

    # 3. Blocking pre-flight issues: duplicate ID, unknown category, dead skippable literal (`the`), unknown consumer
    bad_hygiene = """\
format: rulekit/rules@1
rules:
  - id: base/hold-fruit
    phase: read
    match:
      sentence:
        - {lit: the}
        - {slot: who, type: name}
        - {slot: x, cat: typo_missing_cat}
    emits: []
asks:
  - id: ask/bad-consumer
    match:
      question:
        - {lit: how}
        - {lit: many}
        - {slot: x, cat: fruit}
    resolves:
      consumer: nonexistent-consumer
"""
    res = check_draft_yaml(proj, bad_hygiene, target_pack="base")
    assert res["ok"] is True
    assert res["summary"]["errors"] >= 4
    rule_codes = {i["code"] for i in res["items"][0]["issues"]}
    assert {"duplicate-rule-id", "unknown-category", "dead-skippable-literal"} <= rule_codes
    assert res["items"][0]["verdict"] == "error"
    ask_codes = {i["code"] for i in res["items"][1]["issues"]}
    assert "unknown-consumer" in ask_codes

    # Verify zero YAML document cache entries were added during any draft check
    after_cache = sorted(str(p) for p in yaml_cache_dir.rglob("*") if p.is_file())
    assert after_cache == before_cache


def test_draft_check_api_mcp_and_cli_parity(tmp_path: Path, capsys):
    proj = _build_draft_test_project(tmp_path)
    draft_yaml = """\
format: rulekit/rules@1
rules:
  - id: ext/new-copy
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
    # 1. REST API
    state = ServerState(proj.root)
    router = build_router(state, background_reads=False)
    endpoints = {r.path: r.endpoint for r in router.routes}
    packs_res = endpoints["/api/author/packs"]()
    assert [p["name"] for p in packs_res["packs"]] == ["base", "ext"]
    api_res = endpoints["/api/author/check-draft"](
        AuthorCheckDraftBody(yaml_text=draft_yaml, target_pack="ext")
    )
    assert api_res["ok"] is True
    assert api_res["summary"]["exact_template_matches"] == 1

    # 2. Read-only MCP tool
    srv = GenerationMCPServer(proj.root)
    assert "author_check_draft_yaml" in TOOL_MAP
    tool_defs = {t["name"]: t for t in srv.tool_definitions()}
    assert tool_defs["author_check_draft_yaml"]["annotations"]["readOnlyHint"] is True
    resp = srv.handle_message({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "author_check_draft_yaml",
            "arguments": {"yaml_text": draft_yaml, "target_pack": "ext"},
        },
    })
    assert resp is not None and resp["result"]["isError"] is False
    mcp_res = resp["result"]["structuredContent"]
    assert mcp_res["summary"]["exact_template_matches"] == 1

    # 3. CLI `rulekit --project ... check-draft <file> --pack ext`
    draft_file = tmp_path / "draft_candidate.yaml"
    draft_file.write_text(draft_yaml, encoding="utf-8")
    rc = cli.main(["--project", str(proj.root), "check-draft", str(draft_file), "--pack", "ext", "--json"])
    assert rc == 0
    cli_json = json.loads(capsys.readouterr().out)
    assert cli_json["summary"]["exact_template_matches"] == 1

    rc_text = cli.main(["--project", str(proj.root), "check-draft", str(draft_file), "--pack", "ext"])
    assert rc_text == 0
    out_text = capsys.readouterr().out
    assert "EXACT TEMPLATE REUSE" in out_text and "holding-frame" in out_text


def test_draft_check_smoke_on_curated():
    """Checking a standalone copy of a curated shared template runs cleanly in-memory against projects/curated."""
    curated = load_project(Path("projects/curated"))
    draft = """\
phase: read
match:
  sentence:
    - {slot: who, type: name}
    - {slot: verb, cat: possession_state}
    - {slot: k, type: nonunit_multiplier}
    - {slot: std, cat: length_measure, possessed: true, number: plural}
where:
  - number_compatible: [who, verb]
  - distinct_from_owner: {entity: who, possessed: std}
emits:
  - fact: relation
    subject: "{who}"
    standard: "{std.owner}"
    measure: "{std}"
    factor: k
    offset: 0.0
    verb: "{verb}"
"""
    res = check_draft_yaml(curated, draft, target_pack="arithmetic")
    assert res["ok"] is True
    assert res["wrapped_fragment"] is True
    assert res["summary"]["exact_template_matches"] == 1
    assert res["items"][0]["exact_template_match"]["template_name"] == "possessive-standard-relation"
