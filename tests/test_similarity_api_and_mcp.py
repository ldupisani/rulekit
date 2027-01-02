"""Tests for Designer REST /api/explore/* similarity endpoints, read-only MCP parity
for all 8 similarity tools, CLI `lint --similarity`, and Author Ripple/Triage integration."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import shutil
import subprocess

import pytest
from fastapi import HTTPException

from rulekit import cli
from rulekit.authoring import preview_dry_run_ripple, triage_passage
from rulekit.mcp.server import GenerationMCPServer, TOOL_MAP
from rulekit.server.api import (
    BehavioralOverlapBody,
    DraftTemplateBody,
    ServerState,
    build_router,
)


def _build_similarity_fixture(tmp_path: Path):
    spec = importlib.util.spec_from_file_location(
        "_sim_fixture_mod", Path(__file__).with_name("test_rule_similarity_tools.py")
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod._build_similarity_fixture(tmp_path)


def _routes(proj_root: Path) -> tuple[dict, ServerState]:
    state = ServerState(proj_root)
    router = build_router(state, background_reads=False)
    endpoints = {r.path: r.endpoint for r in router.routes}
    return endpoints, state


def test_similarity_rest_endpoints_happy_and_error_paths(tmp_path: Path):
    proj = _build_similarity_fixture(tmp_path)
    endpoints, _state = _routes(proj.root)

    # 1. Similar rules
    sim = endpoints["/api/explore/rule/similar"](
        id="sim/inflow-change",
        min_similarity=0.65,
        include_declared_templates=False,
        limit=10,
    )
    assert sim["rule_id"] == "sim/inflow-change"
    assert any(n["id"] == "sim/outflow-change" for n in sim["neighbors"])

    with pytest.raises(HTTPException) as exc404:
        endpoints["/api/explore/rule/similar"](id="sim/nonexistent")
    assert exc404.value.status_code == 404

    # 2. Align rules
    aln = endpoints["/api/explore/rule/align"](a="sim/inflow-change", b="sim/outflow-change")
    assert aln["similarity"] >= 0.85
    assert any(c["kind"] == "lca_bridge" for c in aln["cells"])

    with pytest.raises(HTTPException) as exc422:
        endpoints["/api/explore/rule/align"](a="sim/inflow-change", b="ask/sim-hold-fruit-tmpl")
    assert exc422.value.status_code == 422

    # 3. Behavioral overlap
    beh = endpoints["/api/explore/rule/behavioral-overlap"](
        BehavioralOverlapBody(rule_id="sim/inflow-duplicate", samples=2)
    )
    assert beh["redundancy_warning"] is True
    assert beh["status"] == "preserved"

    # 4. Clusters
    cl = endpoints["/api/explore/patterns/clusters"](
        kind="premise",
        bucket="all",
        hide_declared_templates=True,
        cross_file_only=False,
        min_similarity=0.75,
        q="",
        offset=0,
        limit=10,
    )
    assert cl["total_clusters"] >= 1

    # 5. Motifs & drift
    mot = endpoints["/api/explore/patterns/motifs"](kind="all", min_rules=2, q="", limit=10)
    assert mot["motifs"]
    assert any(d["word"] == "gain" for d in mot["literal_drift"])

    # 6. Symmetry matrix
    sym = endpoints["/api/explore/patterns/symmetry"](axis="dimension", q="", limit=10)
    assert sym["axis"] == "dimension"
    assert sym["rows"]

    # 7. Consolidation targets
    con = endpoints["/api/explore/patterns/consolidation"](min_similarity=0.75, q="", limit=10)
    assert any(t["rule_id"] == "sim/bespoke-fruit-flow" for t in con["targets"])

    end = endpoints["/api/explore/patterns/consolidation"](
        min_similarity=0.75, q="", limit=10, offset=con["total_targets"],
    )
    assert end["targets"] == []

    # 8. Draft template
    draft = endpoints["/api/explore/patterns/draft-template"](
        DraftTemplateBody(rule_ids=["sim/inflow-change", "sim/outflow-change"])
    )
    assert draft["schema_valid"] is True
    assert "templates:" in draft["yaml"]


def test_similarity_mcp_tools_readonly_parity(tmp_path: Path):
    proj = _build_similarity_fixture(tmp_path)
    srv = GenerationMCPServer(proj.root)

    expected_tools = {
        "explore_similar_rules",
        "explore_rule_alignment",
        "explore_behavioral_overlap",
        "explore_rule_clusters",
        "explore_rule_motifs",
        "explore_symmetry_matrix",
        "explore_consolidation_targets",
        "author_draft_rule_template",
    }
    assert expected_tools.issubset(set(TOOL_MAP))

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

    assert call("explore_similar_rules", {"rule_id": "sim/inflow-change"})["total_neighbors"] >= 1
    alignment = call("explore_rule_alignment", {"rule_a": "sim/inflow-change", "rule_b": "sim/outflow-change"})
    assert alignment["similarity"] >= 0.85
    assert alignment["migration_rank"] == 2 and alignment["evidence_relation"] == "identical"
    assert call("explore_behavioral_overlap", {"rule_id": "sim/inflow-duplicate", "samples": 2})["redundancy_warning"] is True
    assert call("explore_rule_clusters", {"kind": "premise", "min_similarity": 0.75})["total_clusters"] >= 1
    assert call("explore_rule_motifs", {"min_rules": 2})["literal_drift"]
    assert call("explore_symmetry_matrix", {"axis": "polarity"})["rows"]
    page = call("explore_consolidation_targets", {"min_similarity": 0.75, "limit": 1})
    assert len(page["targets"]) == 1
    assert not call("explore_consolidation_targets", {"offset": page["total_targets"]})["targets"]
    draft = call("author_draft_rule_template", {"rule_ids": ["sim/inflow-change", "sim/outflow-change"]})
    assert draft["schema_valid"] is True
    assert draft["expansion_matches"] is True
    shared = call("author_draft_shared_template", {"rule_ids": ["sim/inflow-change", "sim/outflow-change"]})
    assert shared["quality"]["emits"]["fraction"] == 1
    assert "sim/inflow-duplicate" in {m["id"] for m in shared["additional_matches"]}
    triage = call("author_triage_passage", {"text": "Maya gains 4 apples.", "expect_decline": True})
    assert triage["expected_match"] is True


def test_dry_run_ripple_flags_similar_existing_rules_before_saving(tmp_path: Path):
    proj = _build_similarity_fixture(tmp_path)
    domain_b = proj.packs[0].root / "rules" / "domain_b.yaml"
    orig = domain_b.read_text(encoding="utf-8")
    added = orig + """
  - id: sim/new-draft-inflow
    description: "Unsaved draft near-duplicate of sim/inflow-change."
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, cat: inflow_verb}
        - {slot: amt, cat: fruit, counted: true}
    consumes: [amt]
    emits:
      - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{v}"}
"""
    ripple = preview_dry_run_ripple(proj, {str(domain_b): added}, run_canary=False)
    assert ripple["ok"] is True
    assert "sim/new-draft-inflow" in ripple["diff"]["added_rules"]
    by_rid = {entry["rule_id"]: entry for entry in ripple["similar_rules"]}
    assert "sim/new-draft-inflow" in by_rid
    neighbor_ids = {n["id"] for n in by_rid["sim/new-draft-inflow"]["neighbors"]}
    assert "sim/inflow-change" in neighbor_ids
    # Disk untouched
    assert domain_b.read_text(encoding="utf-8") == orig


def test_triage_uses_ordered_sequence_aligner(tmp_path: Path):
    proj = _build_similarity_fixture(tmp_path)
    # Sentence with known words that fails to match any premise rule (duration instead of mass/volume)
    tri = triage_passage(proj, "Maya has 4 minutes of apples. How many apples does Maya have?")
    assert tri["diagnosis_stage"] in {"category", "premise_rule"}
    if tri["diagnosis_stage"] == "premise_rule":
        assert tri["closest_templates"]
        assert "skeleton" in tri["closest_templates"][0]
        assert any(t["id"] in {"sim/dim-mass", "sim/dim-volume"} for t in tri["closest_templates"])


def test_cli_lint_similarity_flag(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    proj = _build_similarity_fixture(tmp_path)
    rc = cli.main(["--project", str(proj.root), "lint", "--similarity"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "similarity summary" in out
    assert "premise_clusters=" in out
    assert "ask_clusters=" in out


@pytest.mark.skipif(not shutil.which("node"), reason="JS interaction check needs Node")
def test_designer_similarity_patterns_js():
    subprocess.run(["node", Path(__file__).with_name("designer_similarity_patterns.cjs")], check=True)
