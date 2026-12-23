"""End-to-end tests for RuleKit's Generate & review MCP stdio server."""

from __future__ import annotations

import json
import subprocess
import sys
from io import StringIO
from pathlib import Path

import pytest

from rulekit.generation.reviews import read_review_history
from rulekit.mcp.server import GenerationMCPServer, TOOL_MAP


def _write_mini_project(tmp_path: Path) -> Path:
    """Create a minimal isolated RuleKit project with one premise rule and one ask."""
    pack = tmp_path / "pack"
    pack.mkdir()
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
  apple: {senses: [noun], plural: apples}
  pear: {senses: [noun], plural: pears}
""",
        encoding="utf-8",
    )
    (pack / "categories.yaml").write_text(
        """format: rulekit/categories@1
categories:
  fruit: {parent: noun}
  state: {parent: verb}
members:
  fruit: [apple, pear]
  state: [have, has]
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
    (tmp_path / "project.yaml").write_text(
        """format: rulekit/project@1
name: mini-project
packs:
  - ./pack
""",
        encoding="utf-8",
    )
    (tmp_path / "generation.yaml").write_text(
        """format: rulekit/generation@1
names: [Aven, Mara, Tova]
""",
        encoding="utf-8",
    )
    return tmp_path


def _call_tool(server: GenerationMCPServer, name: str, arguments: dict | None = None, *, req_id: int = 1):
    resp = server.handle_message({
        "jsonrpc": "2.0",
        "id": req_id,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments or {}},
    })
    assert isinstance(resp, dict)
    assert "result" in resp, resp
    result = resp["result"]
    return result


def test_mcp_protocol_handshake_and_error_handling(tmp_path):
    project_root = _write_mini_project(tmp_path)
    server = GenerationMCPServer(project_root)

    # Initialize
    init = server.handle_message({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test"}},
    })
    assert init["result"]["protocolVersion"] == "2025-03-26"
    assert init["result"]["serverInfo"]["name"] == "rulekit-generation"
    assert "tools" in init["result"]["capabilities"]

    # Notification produces no response
    assert server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

    # Ping
    assert server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "ping"}) == {
        "jsonrpc": "2.0",
        "id": 2,
        "result": {},
    }

    # Tool listing covers all registered tools with valid JSON schemas
    listed = server.handle_message({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    tools = listed["result"]["tools"]
    assert {t["name"] for t in tools} == set(TOOL_MAP)
    for tool in tools:
        assert tool["inputSchema"]["type"] == "object"
        assert "annotations" in tool

    # Unknown method -> -32601
    unknown = server.handle_message({"jsonrpc": "2.0", "id": 4, "method": "nonexistent/method"})
    assert unknown["error"]["code"] == -32601

    # Unknown tool -> -32602
    bad_tool = server.handle_message({
        "jsonrpc": "2.0",
        "id": 5,
        "method": "tools/call",
        "params": {"name": "no_such_tool", "arguments": {}},
    })
    assert bad_tool["error"]["code"] == -32602

    # Invalid arguments -> isError=True (not a protocol crash)
    bad_args = _call_tool(server, "generation_list_rules", {"bogus_key": 123})
    assert bad_args["isError"] is True
    assert "Invalid tool arguments" in bad_args["content"][0]["text"]

    # Parse error via stdio serve()
    out = StringIO()
    rc = server.serve(stdin=StringIO("{not json}\n\n"), stdout=out)
    assert rc == 0
    err_resp = json.loads(out.getvalue().strip())
    assert err_resp["error"]["code"] == -32700


def test_mcp_and_designer_report_the_same_coverage(tmp_path):
    pytest.importorskip("fastapi")
    pytest.importorskip("markdown_it")
    from rulekit.server.api import ServerState, build_router

    project_root = _write_mini_project(tmp_path)
    server = GenerationMCPServer(project_root)
    api = next(route.endpoint for route in build_router(ServerState(project_root)).routes
               if route.path == "/api/generation/review-evidence")
    assert api() == _call_tool(server, "generation_review_evidence")["structuredContent"]


def test_mcp_full_generation_and_initial_review_lifecycle(tmp_path):
    project_root = _write_mini_project(tmp_path)
    server = GenerationMCPServer(project_root)

    # 1. Project info & catalog inspection
    info = _call_tool(server, "generation_project_info")
    assert info["isError"] is False
    info_data = info["structuredContent"]
    assert info_data["project"] == "mini-project"
    assert info_data["rules_count"] == 1
    assert info_data["asks_count"] == 1

    rules = _call_tool(server, "generation_list_rules")
    assert rules["isError"] is False
    assert rules["structuredContent"]["total"] == 1
    assert rules["structuredContent"]["rules"][0]["id"] == "mini/holding"

    asks = _call_tool(server, "generation_list_asks")
    assert asks["isError"] is False
    assert asks["structuredContent"]["total"] == 1
    assert asks["structuredContent"]["asks"][0]["id"] == "ask/mini-holding"

    status = _call_tool(server, "generation_exploration_status", {"view": "summary"})
    assert status["isError"] is False
    assert "summary" in status["structuredContent"]

    # 2. Generate a premise candidate deterministically
    gen = _call_tool(
        server,
        "generation_generate_candidate",
        {"rule_id": "mini/holding", "seed": 42, "generation_mode": "strict"},
    )
    assert gen["isError"] is False
    candidate = gen["structuredContent"]
    assert candidate["target_rule"] == "mini/holding"
    assert candidate["target_status"] == "matched"
    assert candidate["exploration_event_id"] is not None

    # 3. Retest the pinned candidate and inspect a minimal pair
    retested = _call_tool(
        server,
        "generation_retest_candidate",
        {
            "rule_id": candidate["target_rule"],
            "sentence": candidate["sentence"],
            "seed": candidate["seed"],
            "requested_bindings": candidate["requested_bindings"],
            "origin": candidate["origin"],
            "generation_mode": candidate["generation_mode"],
        },
    )
    assert retested["isError"] is False
    assert retested["structuredContent"]["sentence"] == candidate["sentence"]

    pair = _call_tool(
        server,
        "generation_minimal_pair",
        {
            "rule_id": candidate["target_rule"],
            "base_seed": candidate["seed"],
            "original_bindings": candidate["requested_bindings"],
            "reroll_slot": "amt",
        },
    )
    assert pair["isError"] is False
    assert pair["structuredContent"]["reroll_slot"] == "amt"
    assert pair["structuredContent"]["candidate"]["sentence"] != candidate["sentence"]

    # 4. Promote an authored sentence from reading
    promoted = _call_tool(
        server,
        "generation_from_reading",
        {"sentence": "Aven has 4 apples.", "rule_id": "mini/holding"},
    )
    assert promoted["isError"] is False
    assert promoted["structuredContent"]["origin"] == "reading"

    # 5. Derive mechanical hypotheses for a defect
    hyps = _call_tool(
        server,
        "generation_derive_hypotheses",
        {
            "rule_id": candidate["target_rule"],
            "sentence": candidate["sentence"],
            "seed": candidate["seed"],
            "requested_bindings": candidate["requested_bindings"],
            "verdict": "invalid",
            "defects": [{"kind": "sentence_ungrammatical", "attachment": {"kind": "sentence"}}],
        },
    )
    assert hyps["isError"] is False
    assert "hypotheses" in hyps["structuredContent"]

    # 6. Record initial premise review directly from candidate payload
    recorded = _call_tool(
        server,
        "generation_record_review",
        {
            "candidate": candidate,
            "verdict": "valid",
            "interpretation_judgment": "correct",
            "result_judgment": "correct_facts",
            "naturalness": "preferred",
            "note": "Initial review via MCP.",
        },
    )
    assert recorded["isError"] is False
    review_id = recorded["structuredContent"]["review"]["id"]
    assert review_id.startswith("rev-")

    # Verify interoperability with ordinary reviews.py reader
    disk_reviews = read_review_history(server.workbench.project, 100)
    assert any(r["id"] == review_id and r["review_kind"] == "premise" for r in disk_reviews)

    # 7. Edit, retest saved review, record updated evidence, resolve, and delete (tombstone)
    edited = _call_tool(
        server,
        "generation_edit_review",
        {
            "review_id": review_id,
            "verdict": "unclear",
            "note": "Flagging for follow-up.",
            "interpretation_judgment": "unclear",
            "result_judgment": "unclear",
        },
    )
    assert edited["isError"] is False
    assert edited["structuredContent"]["review"]["verdict"] == "unclear"
    edited_id = edited["structuredContent"]["review"]["id"]
    assert edited_id != review_id

    hist = _call_tool(
        server,
        "generation_review_history",
        {"view": "attention", "replay_current": True},
    )
    assert hist["isError"] is False
    assert any(r["id"] == edited_id for r in hist["structuredContent"]["reviews"])

    ev = _call_tool(server, "generation_review_evidence")
    assert ev["isError"] is False
    assert "premise_summary" in ev["structuredContent"]
    assert "ask_summary" in ev["structuredContent"]
    assert ev["structuredContent"]["premise_coverage"]["rules"][0]["status"] == "unvalidated"
    assert ev["structuredContent"]["ask_coverage"]["summary"]["never_reviewed"] == 1

    retest_saved = _call_tool(server, "generation_retest_review", {"review_id": edited_id})
    assert retest_saved["isError"] is False
    token = retest_saved["structuredContent"]["retest_token"]

    updated = _call_tool(
        server,
        "generation_record_updated_evidence",
        {
            "review_id": edited_id,
            "retest_token": token,
            "verdict": "valid",
            "interpretation_judgment": "correct",
            "result_judgment": "correct_facts",
            "naturalness": "acceptable",
            "note": "Verified on retest.",
        },
    )
    assert updated["isError"] is False
    updated_id = updated["structuredContent"]["review"]["id"]
    assert updated_id != edited_id

    resolved = _call_tool(
        server,
        "generation_resolve_review",
        {"review_id": edited_id, "note": "Superseded by verified retest.",
         "replacement_review_id": updated_id},
    )
    assert resolved["isError"] is False, resolved
    assert resolved["structuredContent"]["review"]["resolves"] == edited_id
    assert resolved["structuredContent"]["review"]["replacement_review_id"] == updated_id

    deleted = _call_tool(server, "generation_delete_review", {"review_id": updated_id})
    assert deleted["isError"] is False, deleted
    assert deleted["structuredContent"]["tombstone"]["tombstones"] == updated_id

    # 8. Generate an ask scenario (answerable) and record linked premise + ask reviews
    ask_gen = _call_tool(
        server,
        "generation_generate_ask",
        {"ask_id": "ask/mini-holding", "seed": 7, "scenario_mode": "answerable"},
    )
    assert ask_gen["isError"] is False, ask_gen
    ask_candidate = ask_gen["structuredContent"]
    assert ask_candidate["target_ask"] == "ask/mini-holding"
    assert ask_candidate["answer"]["committed"] is True

    ask_rev = _call_tool(
        server,
        "generation_record_review",
        {
            "candidate": ask_candidate,
            "verdict": "valid",
            "interpretation_judgment": "correct",
            "result_judgment": "correct_answer",
            "note": "Answerable ask scenario verified via MCP.",
            "validate_premise_indices": [0],
        },
    )
    assert ask_rev["isError"] is False, ask_rev
    assert ask_rev["structuredContent"]["review"]["review_kind"] == "ask"
    assert len(ask_rev["structuredContent"]["premise_reviews"]) == 1
    assert ask_rev["structuredContent"]["review"]["ask_scenario"]["premise_review_ids"] == [
        ask_rev["structuredContent"]["premise_reviews"][0]["id"]
    ]

    # 9. Reload project from disk
    reloaded = _call_tool(server, "generation_reload_project")
    assert reloaded["isError"] is False
    assert reloaded["structuredContent"]["registry_fingerprint"] == info_data["registry_fingerprint"]


def test_mcp_rule_exploration_and_exact_use_verification(tmp_path):
    project_root = _write_mini_project(tmp_path)
    server = GenerationMCPServer(project_root)

    def explore(tool, **arguments):
        result = _call_tool(server, "explore_" + tool, arguments)
        assert result["isError"] is False, result
        return result["structuredContent"]

    tools = {tool["name"]: tool for tool in server.tool_definitions()}
    for name in ("search", "category", "word", "verify_use"):
        assert tools["explore_" + name]["annotations"]["readOnlyHint"] is True

    assert explore("search", mode="category", query="FRU")["suggestions"] == ["fruit"]
    assert explore("search", mode="word", query="apple")["suggestions"] == ["apple", "apples"]
    related = explore("category", name="Fruit")
    assert related["counts"] == {"relationships": 1, "members": 4, "co_uses": 1, "rules": 2}
    [parent] = related["relationships"]
    assert parent["kind"] == "parent"
    assert parent["source"]["path"].endswith("categories.yaml")
    members = explore("category", name="fruit", section="members", limit=1)
    assert (members["members"], members["direct_members"], members["next_offset"]) == (["apple"], ["apple"], 1)
    second = explore("category", name="fruit", section="members", limit=1, offset=members["next_offset"])
    assert second["members"] == ["apples"]
    assert second["direct_members"] == []
    assert explore("category", name="fruit", section="co_uses")["co_uses"] == [
        {"category": "state", "rule_count": 1},
    ]
    same_rule = explore("category", name="fruit", section="rules", related="state")
    [holding] = same_rule["rules"]
    assert holding["id"] == "mini/holding"
    assert [position["category"] for position in holding["related_positions"]] == ["state"]

    first = explore("word", word="apples", limit=1, route="category")
    assert first["total"] == 2
    assert first["next_offset"] == 1
    second = explore("word", word="apples", limit=1, route="category", offset=first["next_offset"])
    assert second["next_offset"] is None
    by_kind = {rule["kind"]: rule for page in (first, second) for rule in page["rules"]}
    assert set(by_kind) == {"ask", "pattern"}
    assert first["forms"][0]["membership_count"] >= 1
    forms = explore("word", word="apples", kind="ask", include_forms=True, include_memberships=True)
    assert set(form["word"] for form in forms["forms"]) == {"apple", "apples"}
    assert any(route["category"] == "fruit" for route in forms["forms"][0]["memberships"])

    [position] = by_kind["pattern"]["positions"]
    assert position["membership"]["path"] == ("apple", "fruit")
    assert position["source"]["path"].endswith("rules.yaml")
    selector = {
        "fingerprint": first["fingerprint"], "rule_id": by_kind["pattern"]["id"],
        "scope": position["scope"], "path": position["path"], "word": position["spelling"],
        "route": position["route"], "senses": position["lexical_senses"],
    }
    verified = explore("verify_use", **selector, text="Aven has three apples.")
    assert verified["status"] == "confirmed"
    assert verified["bindings"] == ["three apples"]
    focused = explore("word", word="apples")
    assert focused["view"] == "focused"
    assert focused["counts"]["focused"] == focused["total"]
    assert focused["rules"][0]["positions"][0]["evidence"] == "confirmed"
    assert focused["rules"][0]["positions"][0]["example"]["status"] == "can_try"
    assert explore("word", word="apples", view="broad")["total"] == focused["counts"]["broad"]
    wrong_form = explore("verify_use", **selector, text="Aven has 1 apple. Apples.")
    assert wrong_form["status"] == "no_match"
    [ask_position] = by_kind["ask"]["positions"]
    ask = explore(
        "verify_use", fingerprint=first["fingerprint"], rule_id=by_kind["ask"]["id"],
        scope="question", path=ask_position["path"], word=ask_position["spelling"], route="category",
        text="Aven has three apples. How many apples does Aven have?",
    )
    assert ask["status"] == "confirmed"
    generated = explore("verify_use", **selector, seed=17)
    assert generated["status"] == "confirmed"
    assert "apples" in generated["text"]
    assert explore("verify_use", **selector, seed=17) == generated
    assert not (project_root / "generation").exists()

    invalid = _call_tool(server, "explore_verify_use", {**selector, "path": [99], "text": "Aven has three apples."})
    assert invalid["isError"] is True
    assert "word use" in invalid["content"][0]["text"]
    lexicon = project_root / "pack" / "lexicon.yaml"
    lexicon.write_text(lexicon.read_text() + "  plum: {senses: [noun], plural: plums}\n")
    _call_tool(server, "generation_reload_project")
    lookup = explore("search", mode="word", query="plum")
    assert lookup["suggestions"] == ["plum", "plums"]
    assert lookup["fingerprint"] != selector["fingerprint"]
    stale = _call_tool(server, "explore_verify_use", {**selector, "text": "Aven has three apples."})
    assert stale["isError"] is True
    assert "Refresh the word results" in stale["content"][0]["text"]


def test_mcp_dimension_question_forms_keep_the_exact_unit_position():
    from rulekit.data.project import load_project
    from rulekit.server.api import TraceBody, trace_project

    root = Path(__file__).resolve().parents[1] / "projects" / "curated"
    server = GenerationMCPServer(root)
    project = load_project(root)
    rule_id = "ask/how-many-unit-dimension-is"

    def call(tool, **arguments):
        result = _call_tool(server, tool, arguments)
        assert result["isError"] is False, result
        return result["structuredContent"]

    def use(word, path):
        found = call("explore_word", word=word, kind="ask", route="category", limit=50)
        [rule] = [rule for rule in found["rules"] if rule["id"] == rule_id]
        [position] = [pos for pos in rule["positions"] if list(pos["path"]) == path]
        selector = {
            "fingerprint": found["fingerprint"], "rule_id": rule_id, "scope": position["scope"],
            "path": position["path"], "word": position["spelling"], "route": position["route"],
            "senses": position["lexical_senses"],
        }
        if "ask_form" in position:
            selector["ask_form"] = position["ask_form"]
        return selector

    grams = use("grams", [2])
    assert "ask_form" not in grams
    generated = call("explore_verify_use", **grams, seed=42)
    assert generated["status"] == "confirmed"
    assert generated["bindings"] == ["grams"]
    assert generated["ask_form"] == "weigh"
    assert generated["text"].startswith("How many grams does ")
    assert generated["text"].endswith(" weigh?")
    assert call("explore_verify_use", **grams, seed=42) == generated
    direct = call("generation_generate_ask", ask_id=rule_id, seed=42, locked_bindings={"item": "grams"})
    assert direct["ask_form"] == "weigh"
    assert direct["question"] == generated["text"]
    assert direct["target_source"]["label"] == f"{rule_id} · weigh"

    natural = "How many grams does Cato weigh?"
    legacy = "How many grams heavy is Cato?"
    assert call("explore_verify_use", **grams, text=natural)["ask_form"] == "weigh"
    assert call("explore_verify_use", **grams, text=legacy)["ask_form"] == "default"
    other_unit = "Cato weighs 230 grams. How many kilograms does Cato weigh?"
    assert call("explore_verify_use", **grams, text=other_unit)["status"] == "no_match"
    assert call("explore_verify_use", **grams, text=natural.replace("grams", "gram"))["status"] == "no_match"
    assert call("explore_verify_use", **grams, ask_form="weigh", text=legacy)["status"] == "no_match"
    weigh = use("weigh", [5])
    assert weigh["ask_form"] == "weigh"
    assert call("explore_verify_use", **weigh, text=natural)["bindings"] == ["weigh"]
    assert call("explore_verify_use", **weigh, text=legacy)["status"] == "no_match"

    centimeters = use("centimeters", [2])
    length = call("explore_verify_use", **centimeters, seed=42)
    assert length["status"] == "confirmed"
    assert length["bindings"] == ["centimeters"]
    assert length["ask_form"] == "default"

    for text, form, answer in (
        ("Cato weighs 230 grams. " + natural, "weigh", 230),
        ("Nora weighs 2 pounds. How many pounds does Nora weigh?", "weigh", 2),
        ("Cato is 23 centimeters tall. How many centimeters tall is Cato?", "default", 23),
    ):
        trace = trace_project(project, TraceBody(text=text))
        assert trace["ask"]["id"] == rule_id
        assert trace["ask"]["ask_form"] == form
        assert trace["ask"]["source_ref"]["path"].endswith("arithmetic/rules/core.yaml")
        assert trace["answer"]["value"] == answer
    possession = trace_project(project, TraceBody(text="Cato has 230 grams of flour. " + natural))
    assert possession["ask"]["ask_form"] == "weigh"
    assert possession["answer"]["committed"] is False
    for question in ("How many grams do Cato weigh?", "How many centimeters does Cato weigh?"):
        trace = trace_project(project, TraceBody(text="Cato weighs 230 grams. " + question))
        assert trace["ask"] is None or trace["ask"]["id"] != rule_id


def test_mcp_cli_subprocess_stdio_round_trip(tmp_path):
    """Launch ``rulekit --project <tmp> mcp`` as a real subprocess and verify clean stdio framing."""
    project_root = _write_mini_project(tmp_path)
    requests = "\n".join([
        json.dumps({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "cli-test"}},
        }),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json.dumps({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "generation_project_info", "arguments": {}},
        }),
        json.dumps({
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "explore_word", "arguments": {"word": "apples", "kind": "ask"}},
        }),
    ]) + "\n"

    proc = subprocess.run(
        [sys.executable, "-m", "rulekit.cli", "--project", str(project_root), "mcp"],
        input=requests,
        text=True,
        capture_output=True,
        timeout=30,
        check=True,
    )
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    assert len(lines) == 3, f"expected exactly 3 JSON-RPC responses on stdout, got: {proc.stdout!r}"
    first = json.loads(lines[0])
    second = json.loads(lines[1])
    assert first["id"] == 1
    assert first["result"]["serverInfo"]["name"] == "rulekit-generation"
    assert second["id"] == 2
    assert second["result"]["isError"] is False
    assert second["result"]["structuredContent"]["project"] == "mini-project"
    third = json.loads(lines[2])
    assert third["id"] == 3
    assert third["result"]["isError"] is False
    result = third["result"]["structuredContent"]
    assert json.loads(third["result"]["content"][0]["text"]) == result
    assert result["word"] == "apples"
    assert [rule["id"] for rule in result["rules"]] == ["ask/mini-holding"]


def test_mcp_explore_rule_and_graph_parity(tmp_path):
    project_root = _write_mini_project(tmp_path)
    server = GenerationMCPServer(project_root)

    def ok(tool, **arguments):
        res = _call_tool(server, tool, arguments)
        assert res["isError"] is False, res
        return res["structuredContent"]

    # Tool discovery exposes read-only explore_rule and explore_graph.
    listed = server.handle_message({"jsonrpc": "2.0", "id": 10, "method": "tools/list"})["result"]["tools"]
    by_name = {t["name"]: t for t in listed}
    for name in ("explore_rule", "explore_graph"):
        assert name in by_name
        assert by_name[name]["annotations"]["readOnlyHint"] is True

    # Rule mode search & rule detail.
    found_rules = ok("explore_search", mode="rule", query="mini")
    assert set(found_rules["suggestions"]) == {"ask/mini-holding", "mini/holding"}
    detail = ok("explore_rule", rule_id="mini/holding")
    assert detail["kind"] == "pattern"
    assert [c["category"] for c in detail["categories"]] == ["fruit", "state"]
    assert detail["literals"] == []

    # Graph rooted on word, category, and rule.
    word_g = ok("explore_graph", root_kind="word", root_id="apples")
    assert word_g["root"] == {"id": "word:apples", "kind": "word", "key": "apples"}
    assert {"word:apples", "cat:fruit", "rule:mini/holding", "rule:ask/mini-holding"} <= {
        n["id"] for n in word_g["nodes"]
    }
    cat_g = ok("explore_graph", root_kind="category", root_id="fruit")
    assert cat_g["root"]["id"] == "cat:fruit"
    assert "word:apple" in {n["id"] for n in cat_g["nodes"]}
    rule_g = ok("explore_graph", root_kind="rule", root_id="mini/holding", depth=2)
    assert rule_g["root"]["id"] == "rule:mini/holding"
    assert {"cat:fruit", "cat:state", "rule:ask/mini-holding"} <= {n["id"] for n in rule_g["nodes"]}

    # Read-only guarantee: no generation ledger directory is created.
    assert not (project_root / "generation").exists()

    # Unknown target and invalid edge family report structured MCP errors.
    missing = _call_tool(server, "explore_rule", {"rule_id": "missing/rule"})
    assert missing["isError"] is True
    bad_fam = _call_tool(
        server,
        "explore_graph",
        {"root_kind": "word", "root_id": "apples", "edge_families": ["not_a_family"]},
    )
    assert bad_fam["isError"] is True
