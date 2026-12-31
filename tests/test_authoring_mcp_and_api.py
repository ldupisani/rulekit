"""Tests for Designer REST /api/author/* routes, atomic apply-patch rollback,
and full read-only MCP parity for all 7 author_* tools."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess

import pytest
from fastapi import HTTPException

from rulekit.mcp.server import GenerationMCPServer, TOOL_MAP
from rulekit.server.api import (
    AuthorApplyPatchBody,
    AuthorDryRunRippleBody,
    AuthorOverlayScaffoldBody,
    AuthorTriageBody,
    AuthorWordCardPreviewBody,
    AuthorWordPreviewBody,
    AuthorWordSuggestBody,
    ServerState,
    build_router,
)


def _build_api_fixture(tmp_path: Path) -> Path:
    pack = tmp_path / "packs" / "mini"
    pack.mkdir(parents=True)
    (pack / "pack.yaml").write_text("format: rulekit/pack@1\nname: mini\n", encoding="utf-8")
    (pack / "lexicon.yaml").write_text(
        """format: rulekit/lexicon@1
entries:
  how: {senses: [interrogative]}
  many: {senses: [quantifier]}
  does: {senses: [auxiliary]}
  have: {senses: [verb]}
  has: {senses: [verb]}
  apple: {senses: [noun], plural: apples}
  pear: {senses: [noun], plural: pears}
""",
        encoding="utf-8",
    )
    (pack / "categories.yaml").write_text(
        """format: rulekit/categories@1
categories:
  fruit: {parent: noun, authoring_tier: entry}
  state: {parent: verb, authoring_tier: entry}
members:
  fruit: [apple, pear]
  state: [have, has]
""",
        encoding="utf-8",
    )
    (pack / "numbers.yaml").write_text("format: rulekit/numbers@1\nnumbers:\n  four: 4\n", encoding="utf-8")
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
        f"format: rulekit/project@1\nname: api-proj\npacks:\n  - {pack}\n",
        encoding="utf-8",
    )
    return proj


def _routes(proj_root: Path) -> tuple[dict, ServerState]:
    state = ServerState(proj_root)
    router = build_router(state, background_reads=False)
    endpoints = {r.path: r.endpoint for r in router.routes}
    return endpoints, state


def test_designer_author_rest_endpoints_and_atomic_apply_rollback(tmp_path: Path):
    proj_root = _build_api_fixture(tmp_path)
    endpoints, state = _routes(proj_root)

    # 1. Palette
    pal = endpoints["/api/author/palette"](tier="entry", root_sense=None, q="", limit=150)
    assert any(item["category"] == "fruit" for item in pal["items"])

    # 2. Word Card & Preview
    card = endpoints["/api/author/word-card"](word="apple")
    assert card["exists"] is True
    wc_prev = endpoints["/api/author/word-card/preview"](
        AuthorWordCardPreviewBody(word="apple", add_categories=[], remove_categories=[], run_canary=False)
    )
    assert wc_prev["ripple"]["ok"] is True

    # 3. Passage Triage
    tri = endpoints["/api/author/triage-passage"](
        AuthorTriageBody(text="Maya has 4 guavas. How many guavas does Maya have?")
    )
    assert tri["diagnosis_stage"] == "lexicon"

    # 4. Suggest, Preview Add Word & Dry-Run Ripple
    sug = endpoints["/api/author/word-suggest"](
        AuthorWordSuggestBody(word="guava", analogues=["apple", "pear"])
    )
    assert sug["suggestions"][0]["category"] == "fruit"

    preview = endpoints["/api/author/word-preview"](
        AuthorWordPreviewBody(
            word="guava",
            senses=["noun"],
            plural="guavas",
            categories=["fruit"],
            run_canary=False,
        )
    )
    assert preview["ripple"]["ok"] is True
    assert "guava" not in state.registry.lexicon  # preview never mutates state

    rip = endpoints["/api/author/dry-run-ripple"](
        AuthorDryRunRippleBody(overrides=preview["overrides"], run_canary=False)
    )
    assert rip["ok"] is True
    assert "guava" in rip["diff"]["added_words"]

    # 5. Apply-patch enforces firewall (403 on project.yaml)
    with pytest.raises(HTTPException) as excinfo:
        endpoints["/api/author/apply-patch"](
            AuthorApplyPatchBody(overrides={str(proj_root / "project.yaml"): "hacked"})
        )
    assert excinfo.value.status_code == 403

    # 6. Apply-patch rolls back ALL files atomically if one file fails compilation
    lex_path = state.project.packs[0].root / "lexicon.yaml"
    cat_path = state.project.packs[0].root / "categories.yaml"
    orig_lex = lex_path.read_text(encoding="utf-8")
    orig_cat = cat_path.read_text(encoding="utf-8")

    broken_apply = endpoints["/api/author/apply-patch"](
        AuthorApplyPatchBody(
            overrides={
                str(lex_path): preview["overrides"][str(lex_path)],
                str(cat_path): "format: rulekit/categories@1\ncategories: {bad: {parent: nonexistent_parent}}\n",
            }
        )
    )
    assert broken_apply["ok"] is False
    # Both files rolled back verbatim!
    assert lex_path.read_text(encoding="utf-8") == orig_lex
    assert cat_path.read_text(encoding="utf-8") == orig_cat
    assert "guava" not in state.registry.lexicon

    # 7. Valid multi-file apply-patch updates disk and live registry
    good_apply = endpoints["/api/author/apply-patch"](
        AuthorApplyPatchBody(overrides=preview["overrides"])
    )
    assert good_apply["ok"] is True
    assert "guava" in state.registry.lexicon
    assert "fruit" in state.registry.word_categories["guava"]

    # 8. Overlay scaffold preview (read-only)
    ov = endpoints["/api/author/overlay-scaffold"](AuthorOverlayScaffoldBody(name="retail-ops"))
    assert "pack.yaml" in ov["files"]


def test_mcp_author_tools_have_full_readonly_parity(tmp_path: Path):
    proj_root = _build_api_fixture(tmp_path)
    srv = GenerationMCPServer(proj_root)

    expected_tools = {
        "author_suggest_word_placement",
        "author_preview_word_addition",
        "author_dry_run_ripple",
        "author_triage_passage",
        "author_get_word_card",
        "author_list_palette",
        "author_preview_overlay_pack",
    }
    assert expected_tools.issubset(set(TOOL_MAP))

    # Every authoring MCP tool MUST be advertised read-only
    listed = {t["name"]: t for t in srv.tool_definitions()}
    for name in expected_tools:
        assert listed[name]["annotations"]["readOnlyHint"] is True

    def call(name: str, arguments: dict):
        resp = srv.handle_message({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        })
        assert resp is not None
        assert resp["result"]["isError"] is False, resp["result"]["content"]
        return resp["result"]["structuredContent"]

    lex_path = srv.workbench.project.packs[0].root / "lexicon.yaml"
    orig_lex = lex_path.read_text(encoding="utf-8")

    pal = call("author_list_palette", {"tier": "entry"})
    assert any(r["category"] == "fruit" for r in pal["items"])

    card = call("author_get_word_card", {"word": "apple"})
    assert card["exists"] is True

    sug = call("author_suggest_word_placement", {"word": "quince", "analogues": ["apple", "pear"]})
    assert sug["suggestions"][0]["category"] == "fruit"

    prev = call(
        "author_preview_word_addition",
        {"word": "quince", "senses": ["noun"], "categories": ["fruit"], "run_canary": False},
    )
    assert prev["ripple"]["ok"] is True

    rip = call("author_dry_run_ripple", {"overrides": prev["overrides"], "run_canary": False})
    assert rip["ok"] is True
    assert "quince" in rip["diff"]["added_words"]

    tri = call("author_triage_passage", {"text": "Maya has 4 quinces. How many quinces does Maya have?"})
    assert tri["diagnosis_stage"] == "lexicon"

    ov = call("author_preview_overlay_pack", {"name": "orchard-ops"})
    assert "pack.yaml" in ov["files"]

    # Read-only guarantee: disk lexicon never changed
    assert lex_path.read_text(encoding="utf-8") == orig_lex
    assert "quince" not in srv.workbench.project.registry.lexicon


@pytest.mark.skipif(not shutil.which("node"), reason="JS interaction check needs Node")
def test_designer_author_workspace_js():
    subprocess.run(["node", Path(__file__).with_name("designer_author_workspace.cjs")], check=True)
