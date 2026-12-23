"""End-to-end tests for the 7 visual representations (HTTP API, MCP parity, and UI contracts).

Uses invented, non-benchmark examples only.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from urllib.parse import urlencode

import pytest

pytest.importorskip("fastapi", reason="Designer representation tests require the server extra")

from rulekit.mcp.server import GenerationMCPServer
from rulekit.server.app import create_app

CURATED = Path(__file__).resolve().parents[1] / "projects" / "curated"
STATIC = Path(__file__).resolve().parents[1] / "src" / "rulekit" / "server" / "static"


class _Response:
    def __init__(self, status_code: int, raw: bytes):
        self.status_code = status_code
        self.raw = raw

    def json(self):
        return json.loads(self.raw.decode())


class _AsgiClient:
    def __init__(self, app):
        self.app = app

    async def _request(self, method: str, path: str, params=None, payload=None) -> _Response:
        qs = urlencode(params or {}).encode()
        body_bytes = json.dumps(payload).encode() if payload is not None else b""
        sent = False
        messages: list[dict] = []

        async def receive():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body_bytes, "more_body": False}
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(msg):
            messages.append(msg)

        headers = []
        if payload is not None:
            headers.append((b"content-type", b"application/json"))

        await self.app(
            {
                "type": "http",
                "asgi": {"version": "3.0", "spec_version": "2.4"},
                "http_version": "1.1",
                "method": method,
                "scheme": "http",
                "path": path,
                "raw_path": path.encode(),
                "query_string": qs,
                "root_path": "",
                "headers": headers,
                "client": ("127.0.0.1", 1),
                "server": ("localhost", 80),
            },
            receive,
            send,
        )
        start = next(m for m in messages if m["type"] == "http.response.start")
        raw = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
        return _Response(start["status"], raw)

    def get(self, path: str, params=None) -> _Response:
        return asyncio.run(self._request("GET", path, params=params))

    def post(self, path: str, json=None) -> _Response:  # noqa: A002
        return asyncio.run(self._request("POST", path, payload=json))


@pytest.fixture(scope="module")
def client() -> _AsgiClient:
    return _AsgiClient(create_app(CURATED))


@pytest.fixture(scope="module")
def mcp_server() -> GenerationMCPServer:
    return GenerationMCPServer(CURATED)


def _mcp_call(server: GenerationMCPServer, name: str, **arguments):
    resp = server.handle_message({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    })
    assert "error" not in resp, resp
    result = resp["result"]
    assert not result.get("isError"), result
    return json.loads(result["content"][0]["text"])


def test_trace_enrichment_powers_span_chart_and_provenance_dag(client: _AsgiClient) -> None:
    text = (
        "Clara has 42 apples. "
        "Devon has 29 more apples than Clara. "
        "How many apples does Devon have?"
    )
    res = client.post("/api/trace", json={"text": text})
    assert res.status_code == 200
    body = res.json()
    assert body["error"] is None
    assert body["answer"]["committed"] is True
    assert body["answer"]["value"] == 71

    # View 7: Span Chart fields on premise matches and ask match
    sent1 = body["sentences"][1]
    winners = [m for m in sent1["machine_matches"] if not m["shadowed"]]
    assert winners, "expected at least one surviving premise match on sentence 1"
    w0 = winners[0]
    assert w0["unit_indices"], "unit_indices required for span alignment"
    assert w0["token_units"], "token_units required for slot-level mapping"
    assert isinstance(w0["shadowed_by"], list)
    assert isinstance(w0["emitted_fact_ids"], list)
    assert body["ask"] is not None
    assert body["ask"]["unit_indices"]
    assert body["ask"]["token_units"]

    # View 9: Provenance DAG for COMMIT path with trace-only synth derivation links
    dag = body["provenance_dag"]
    assert dag["committed"] is True
    node_ids = {n["id"] for n in dag["nodes"]}
    assert {"s0", "s1", "s2", "verdict"}.issubset(node_ids)
    assert any(n["kind"] == "synth" for n in dag["nodes"])
    assert any(e["kind"] == "derive" for e in dag["edges"])


def test_provenance_dag_captures_safe_decline_honestly(client: _AsgiClient) -> None:
    text = (
        "Clara has 6 red apples and 4 green apples. "
        "Clara gave 2 apples to Devon. "
        "How many red apples does Clara have?"
    )
    res = client.post("/api/trace", json={"text": text})
    assert res.status_code == 200
    body = res.json()
    assert body["answer"]["committed"] is False
    dag = body["provenance_dag"]
    assert dag["committed"] is False
    verdict = next(n for n in dag["nodes"] if n["id"] == "verdict")
    assert verdict["kind"] == "warn"
    assert "SAFE DECLINE" in verdict["label"]


def test_rule_blueprint_and_live_sentence_mapping(client: _AsgiClient) -> None:
    # Pattern rule blueprint
    res = client.get("/api/explore/blueprint", params={"id": "arithmetic/anchored-relation"})
    assert res.status_code == 200
    bp = res.json()
    assert bp["id"] == "arithmetic/anchored-relation"
    assert bp["kind"] == "pattern"
    assert bp["nodes"]
    assert bp["arcs"]
    assert bp["conclusions"]
    assert any(part.get("slot") for part in bp["conclusions"][0]["parts"])

    # Live matched sentence mapping (Analyze -> Blueprint handoff)
    mapped = client.post("/api/explore/blueprint/map", json={
        "rule_id": "arithmetic/anchored-relation",
        "text": "Clara has 42 apples. Devon has 29 more apples than Clara.",
        "sentence_index": 1,
    })
    assert mapped.status_code == 200
    mbody = mapped.json()
    assert mbody["ok"] is True
    assert mbody["source"] == "analysis"
    assert "Relation(" in (mbody["emitted"] or "")
    assert any(entry.get("text") == "Devon" for entry in mbody["map"].values())

    # Live blocked sentence mapping (Near-Miss -> Blueprint ✗ / ⊬ handoff)
    blocked = client.post("/api/explore/blueprint/map", json={
        "rule_id": "arithmetic/goal-desire-quantity",
        "text": "Devon intends to arrive 19 gardens.",
        "sentence_index": 0,
    })
    assert blocked.status_code == 200
    bbody = blocked.json()
    assert bbody["ok"] is False
    assert bbody["fail_target"] is not None
    assert "category_requires_bound" in (bbody["fail_reason"] or "")

    # Ask rule blueprint
    proj = client.get("/api/project").json()
    ask_id = proj["asks"][0]
    ask_res = client.get("/api/explore/blueprint", params={"id": ask_id})
    assert ask_res.status_code == 200
    ask_bp = ask_res.json()
    assert ask_bp["kind"] == "ask"
    assert ask_bp["conclusions"]


def test_near_miss_inspector_phase_a_phase_b_and_autodiscovery(client: _AsgiClient) -> None:
    # Phase B: single where: guard failure
    res_b = client.post("/api/analyze/near-miss", json={
        "text": "Devon intends to arrive 19 gardens.",
        "sentence_index": 0,
        "rule_id": "arithmetic/goal-desire-quantity",
    })
    assert res_b.status_code == 200
    rep_b = res_b.json()["reports"][0]
    assert rep_b["status"] == "blocked_where"
    assert rep_b["blueprint_specimen"]["fail_target"].startswith("where_")
    failed = [c for c in rep_b["checks"] if not c["ok"]]
    assert any("category_requires_bound" in c["gate"] for c in failed)

    # Phase A: lexical category slot failure
    res_a = client.post("/api/analyze/near-miss", json={
        "text": "Clara has 6 older coins than Devon.",
        "sentence_index": 0,
        "rule_id": "arithmetic/anchored-relation",
    })
    assert res_a.status_code == 200
    rep_a = res_a.json()["reports"][0]
    assert rep_a["status"] == "blocked_slot"
    failed_a = [c for c in rep_a["checks"] if not c["ok"]]
    assert any("older" in c["detail"] and "quantity_delta" in c["detail"] for c in failed_a)

    # Auto-discovery mode (rule_id=None)
    res_auto = client.post("/api/analyze/near-miss", json={
        "text": "Devon intends to arrive 19 gardens.",
        "sentence_index": 0,
        "limit": 5,
    })
    assert res_auto.status_code == 200
    auto_ids = [r["rule_id"] for r in res_auto.json()["reports"]]
    assert "arithmetic/goal-desire-quantity" in auto_ids


def test_compatibility_matrices_and_sense_prism(client: _AsgiClient) -> None:
    for table in (
        "selectional_roles",
        "measure_holder_compatibility",
        "partitive_measure_compatibility",
        "attribute_compatibility",
        "adverb_verb_compatibility",
    ):
        res = client.get("/api/explore/matrix", params={"table": table, "limit": 10})
        assert res.status_code == 200
        body = res.json()
        assert body["table"] == table
        assert body["rows"] and body["cols"]
        assert any(
            cell["status"] in ("declared", "inherited")
            for row in body["rows"]
            for cell in row["cells"]
        )

    # Taxonomy-aware expansion on dimension_adjective: includes real descendant
    # size_attribute, excludes unrelated linear_axis_adjective (under measured_property_descriptor).
    dim_sub = client.get("/api/explore/matrix", params={
        "table": "attribute_compatibility",
        "q": "dimension_adjective",
        "scope": "subtree",
    }).json()
    assert dim_sub["match_mode"] == "taxonomy"
    dim_rows = {r["category"] for r in dim_sub["rows"]}
    assert "size_attribute" in dim_rows
    assert "linear_unit_dimension_adjective" in dim_rows
    assert "mass_unit_dimension_adjective" in dim_rows
    assert "linear_axis_adjective" not in dim_rows

    # 1-hop family includes direct child size_attribute without deeper grandchildren
    dim_fam = client.get("/api/explore/matrix", params={
        "table": "attribute_compatibility",
        "q": "dimension_adjective",
        "scope": "family",
    }).json()
    fam_rows = {r["category"] for r in dim_fam["rows"]}
    assert "size_attribute" in fam_rows
    assert "linear_unit_dimension_adjective" not in fam_rows

    # Column-axis inheritance: mass_unit ⊂ mass_measure inherits mass_unit_dimension_adjective!
    mass_mx = client.get("/api/explore/matrix", params={
        "table": "attribute_compatibility",
        "q": "mass_unit",
        "scope": "subtree",
    }).json()
    mass_row = next(r for r in mass_mx["rows"] if r["category"] == "mass_unit_dimension_adjective")
    mass_unit_cell = next(c for c in mass_row["cells"] if c["col"] == "mass_unit")
    assert mass_unit_cell["status"] == "inherited"
    assert "mass_measure" in (mass_unit_cell["inherited_from"] or "")

    # Optional rival-row comparison sharing columns
    shared_mx = client.get("/api/explore/matrix", params={
        "table": "attribute_compatibility",
        "q": "dimension_adjective",
        "scope": "subtree",
        "include_shared_cols": "true",
    }).json()
    assert len(shared_mx["rows"]) >= len(dim_sub["rows"])

    # Sense prism on multi-sub-sense word
    pr = client.get("/api/explore/prism", params={"word": "chicken"})
    assert pr.status_code == 200
    pbody = pr.json()
    assert pbody["known"] is True
    tags = {b["tag"] for b in pbody["branches"]}
    assert "chicken#animal" in tags
    assert "chicken#food" in tags
    animal = next(b for b in pbody["branches"] if b["tag"] == "chicken#animal")
    food = next(b for b in pbody["branches"] if b["tag"] == "chicken#food")
    assert animal["countability"] == "count"
    assert food["countability"] == "mass"


def test_word_swap_perturbation_probe(client: _AsgiClient) -> None:
    text = (
        "Clara has 42 apples. "
        "Devon has 29 more apples than Clara. "
        "How many apples does Devon have?"
    )
    trace = client.post("/api/trace", json={"text": text}).json()
    more_unit = next(u for u in trace["sentences"][1]["units"] if u["surface"] == "more")

    res = client.post("/api/analyze/perturb", json={
        "text": text,
        "sentence_index": 1,
        "unit_uid": more_unit["uid"],
        "custom_words": ["older"],
    })
    assert res.status_code == 200
    body = res.json()
    by_word = {c["word"]: c for c in body["cases"]}
    assert by_word["more"]["outcome"] == "same"
    assert by_word["more"]["answer_value"] == 71
    assert by_word["fewer"]["outcome"] == "shift"
    assert by_word["fewer"]["answer_value"] == 13
    assert by_word["older"]["outcome"] == "decline"


def test_mcp_parity_exposes_all_five_readonly_tools(mcp_server: GenerationMCPServer) -> None:
    listed = mcp_server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
    by_name = {t["name"]: t for t in listed}
    expected = (
        "explore_rule_blueprint",
        "explore_matrix",
        "explore_sense_prism",
        "diagnose_near_miss",
        "perturb_sentence",
    )
    for name in expected:
        assert name in by_name
        ann = by_name[name].get("annotations") or {}
        assert ann.get("readOnlyHint") is True
        assert ann.get("idempotentHint") is True

    bp = _mcp_call(
        mcp_server,
        "explore_rule_blueprint",
        rule_id="arithmetic/anchored-relation",
        text="Clara has 42 apples. Devon has 29 more apples than Clara.",
        sentence_index=1,
    )
    assert bp["mapped_sentence"]["ok"] is True

    mx = _mcp_call(mcp_server, "explore_matrix", table="partitive_measure_compatibility", limit=6)
    assert mx["rows"]

    pr = _mcp_call(mcp_server, "explore_sense_prism", word="chicken")
    assert any(b["tag"] == "chicken#animal" for b in pr["branches"])

    nm = _mcp_call(
        mcp_server,
        "diagnose_near_miss",
        text="Devon intends to arrive 19 gardens.",
        sentence_index=0,
        rule_id="arithmetic/goal-desire-quantity",
    )
    assert nm["reports"][0]["status"] == "blocked_where"

    # Find uid of "more" via quick trace on sentence 1? unit uids in solve start sequentially;
    # confirm perturb_sentence works end-to-end on sentence 0 token 0 ("Clara").
    pt = _mcp_call(
        mcp_server,
        "perturb_sentence",
        text="Clara has 42 apples. Devon has 29 more apples than Clara. How many apples does Devon have?",
        sentence_index=0,
        unit_uid=0,
        custom_words=["Hana"],
    )
    assert len(pt["cases"]) >= 2


def test_designer_static_html_includes_new_views_and_toggles() -> None:
    html = (STATIC / "index.html").read_text()
    for token in (
        "reading-mode-decisions",
        "reading-mode-spans",
        "proof-mode-steps",
        "proof-mode-dag",
        "view-nearmiss",
        "view-perturb",
        "explore-back-analyze",
        "explore-display-visual",
        "/static/fact-view.js",
        "/static/analyze-views.js",
        "/static/rule-blueprint.js",
        "/static/explore-views.js",
    ):
        assert token in html, f"missing expected Designer UI element/script {token!r}"


def test_structured_runtime_condition_cards_wired_across_explore_and_blueprint(
    client: _AsgiClient,
) -> None:
    fact_view = (STATIC / "fact-view.js").read_text()
    explore_js = (STATIC / "explore.js").read_text()
    blueprint_js = (STATIC / "rule-blueprint.js").read_text()

    assert "function renderConditionCard(" in fact_view
    assert "renderConditionCard," in fact_view
    assert "RulekitFactView?.renderConditionCard" in explore_js
    assert "RulekitFactView?.renderConditionCard" in blueprint_js

    # Blueprint guard arcs expose structured arguments & category refs for the shared renderer.
    res = client.get("/api/explore/blueprint", params={"id": "arithmetic/acquired-batch-counted-classify"})
    assert res.status_code == 200
    bp = res.json()
    assert bp["arcs"], "expected at least one where predicate arc on acquired-batch-counted-classify"
    for arc in bp["arcs"]:
        assert "arguments" in arc
        assert "categories" in arc
        assert isinstance(arc["categories"], list)


def test_matrix_pin_and_limit_parity(client, mcp_server):
    args = dict(role="actor", limit=4, pin_row="spend_verb", pin_col="animate")
    view = client.get("/api/explore/matrix", params={"q": "animate", **args}).json()
    assert view == _mcp_call(mcp_server, "explore_matrix", query="animate", **args)
    assert view["total_rows"] > len(view["rows"]) == 4
    assert view["rows"][0]["category"] == "spend_verb"
    assert view["rows"][0]["cells"][0]["status"] == "declared"
    assert view["cols"][0]["category"] == "animate"
    all_view = _mcp_call(mcp_server, "explore_matrix", role="theme", limit=4)
    assert all_view["total_cols"] == len(all_view["col_options"]) > len(all_view["cols"])
    other = _mcp_call(mcp_server, "explore_matrix", query="cultivation_quantity_verb",
                      scope="exact", pin_col="output_quantity_product")
    assert other["pin_col"] in other["outside_cols"]
    assert other["rows"][0]["cells"][0]["status"] == "outside"
    assert client.get("/api/explore/matrix", params={"pin_row": "not_a_row"}).status_code == 404
