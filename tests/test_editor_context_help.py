"""Tests for the YAML editor contextual help backend (/api/editor/inspect)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from urllib.parse import urlencode

import pytest

pytest.importorskip("fastapi", reason="Designer contextual help tests require the server extra")

from rulekit.data.project import load_project
from rulekit.server.app import create_app
from rulekit.server.editor_inspect import EditorInspector

ROOT = Path(__file__).resolve().parents[1]
CURATED = ROOT / "projects/curated"


@pytest.fixture(scope="module")
def curated_project():
    return load_project(CURATED)


@pytest.fixture(scope="module")
def inspector(curated_project):
    return EditorInspector(curated_project)


def test_inspect_category_returns_taxonomy_flags_and_source(inspector):
    res = inspector.inspect("currency", hint="category")
    assert res["found"] is True
    primary = res["primary"]
    assert primary["kind"] == "category"
    assert primary["name"] == "currency"
    assert primary["parent"] == "noun"
    assert primary["root_sense"] == "noun"
    assert "interchangeable" in primary["flags"]
    assert "mass_unit" in primary["disjoint_with"]
    assert primary["source"] is not None
    assert primary["source"]["path"].endswith("categories/core.yaml")
    assert primary["explore"] == {"mode": "category", "query": "currency"}


def test_inspect_word_and_sub_sense_scoping(inspector):
    res_curr = inspector.inspect("pound#currency", hint="word")
    assert res_curr["found"] is True
    p_curr = res_curr["primary"]
    assert p_curr["kind"] == "word"
    assert p_curr["word"] == "pound"
    assert p_curr["sub_sense"] == "currency"
    assert p_curr["sub_sense_valid"] is True
    assert "currency" in p_curr["direct_categories"]
    assert "mass_unit" not in p_curr["direct_categories"]
    assert p_curr["explore"] == {"mode": "word", "query": "pound"}
    assert p_curr["source"] is not None
    assert p_curr["source"]["path"].endswith("lexicon/core.yaml")

    res_mass = inspector.inspect("pound#mass", hint="word")
    p_mass = res_mass["primary"]
    assert p_mass["sub_sense"] == "mass"
    assert p_mass["sub_sense_valid"] is True
    assert "mass_unit" in p_mass["direct_categories"]
    assert "currency" not in p_mass["direct_categories"]

    res_bad = inspector.inspect("pound#missing", hint="word")
    assert res_bad["found"] is True
    assert res_bad["primary"]["sub_sense_valid"] is False


def test_inspect_dual_namespace_honors_hint_and_exposes_also(inspector):
    as_cat = inspector.inspect("fish", hint="category")
    assert as_cat["found"] is True
    assert as_cat["primary"]["kind"] == "category"
    assert any(a["kind"] == "word" for a in as_cat["also"])

    as_word = inspector.inspect("fish", hint="word")
    assert as_word["found"] is True
    assert as_word["primary"]["kind"] == "word"
    assert any(a["kind"] == "category" for a in as_word["also"])


def test_inspect_pattern_rule_and_ask_rule(inspector):
    pat = inspector.inspect("arithmetic/anchored-relation", hint="rule")
    assert pat["found"] is True
    p = pat["primary"]
    assert p["kind"] == "rule"
    assert p["rule_kind"] == "pattern"
    assert p["phase"] == "read"
    assert "relation" in p["emits"]
    assert p["generatable"] is True
    assert p["source"] is not None
    assert p["explore"] == {"mode": "rule", "query": "arithmetic/anchored-relation"}

    ask = inspector.inspect("ask/how-many-combined", hint="rule")
    assert ask["found"] is True
    a = ask["primary"]
    assert a["kind"] == "rule"
    assert a["rule_kind"] == "ask"
    assert a["consumer"] == "combined"
    assert a["source"] is not None
    assert a["explore"] == {"mode": "rule", "query": "ask/how-many-combined"}


def test_inspect_unknown_symbol_returns_suggestions(inspector):
    res = inspector.inspect("quantity_hold", hint="category")
    assert res["found"] is False
    names = [s["name"] for s in res["suggestions"]]
    assert "quantity_holder" in names


def test_inspect_edge_cases(inspector):
    # Empty / whitespace-only tokens
    empty = inspector.inspect("   ", hint="auto")
    assert empty["found"] is False

    # Whitespace padding stripped
    padded = inspector.inspect("  currency  ", hint="category")
    assert padded["found"] is True
    assert padded["primary"]["name"] == "currency"

    # Malformed multi-hash token doesn't crash
    malformed = inspector.inspect("pound#currency#extra", hint="word")
    assert malformed["found"] is False or malformed["primary"]["sub_sense_valid"] is False

    # Auto hint resolves category, word, or rule
    auto_rule = inspector.inspect("ask/how-many-combined", hint="auto")
    assert auto_rule["found"] is True
    assert auto_rule["primary"]["kind"] == "rule"


def test_api_editor_inspect_route_and_ui_assets_asgi():
    app = create_app(CURATED)

    async def get_raw(path: str, params: dict[str, str] | None = None):
        messages = []
        received = False
        qs = urlencode(params).encode() if params else b""

        async def receive():
            nonlocal received
            if not received:
                received = True
                return {"type": "http.request", "body": b"", "more_body": False}
            await asyncio.Event().wait()

        async def send(message):
            messages.append(message)

        await app(
            {
                "type": "http",
                "asgi": {"version": "3.0", "spec_version": "2.4"},
                "http_version": "1.1",
                "method": "GET",
                "scheme": "http",
                "path": path,
                "raw_path": path.encode(),
                "query_string": qs,
                "root_path": "",
                "headers": [],
                "client": ("127.0.0.1", 1),
                "server": ("localhost", 80),
            },
            receive,
            send,
        )
        start = next(m for m in messages if m["type"] == "http.response.start")
        body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
        return start["status"], body

    status, body = asyncio.run(
        get_raw("/api/editor/inspect", {"token": "spend_verb", "hint": "category"})
    )
    assert status == 200
    data = json.loads(body.decode())
    assert data["found"] is True
    assert data["primary"]["kind"] == "category"
    assert "explicit_frame_only" in data["primary"]["flags"]
    assert data["primary"]["selectional_roles"]["theme"] == "monetary_amount_measure"

    # Designer shell includes docked Context Strip, jump history buttons,
    # 4-workspace navigation, Paper/Dark theme toggle, Quick Jump, and Export modals
    idx_status, idx_body = asyncio.run(get_raw("/"))
    assert idx_status == 200
    html = idx_body.decode()
    for needle in (
        'id="editor-context"',
        'id="editor-back-btn"',
        'id="editor-fwd-btn"',
        'id="editor-help-toggle"',
        '/static/editor-help.js',
        'id="ws-analyze-btn"',
        'id="palette-btn"',
        'id="sidebar-toggle"',
        'id="theme-paper"',
        'id="theme-dark"',
        'id="density-select"',
        'id="file-tree-filter"',
        'id="pipeline-stepper"',
        'id="analyze-subtabs"',
        'id="gen-tab-premise"',
        'id="gen-tab-ask"',
        'id="cmd-palette"',
        'id="export-modal"',
        'id="export-latex-btn"',
        'id="export-md-btn"',
    ):
        assert needle in html

    css_status, css_body = asyncio.run(get_raw("/static/style.css"))
    assert css_status == 200
    css = css_body.decode()
    assert 'html[data-theme="paper"]' in css
    assert 'html[data-theme="dark"]' in css
    assert 'html[data-density="presentation"]' in css

    js_status, js_body = asyncio.run(get_raw("/static/editor-help.js"))
    assert js_status == 200
    assert b"RulekitEditorHelp" in js_body
