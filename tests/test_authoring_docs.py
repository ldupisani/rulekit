"""The authored help and running schemas must stay useful and safely scoped."""

from __future__ import annotations

import asyncio
import json
import re
import tomllib
from pathlib import Path

import pytest

pytest.importorskip("fastapi", reason="Designer help requires the server extra")
pytest.importorskip("markdown_it", reason="Designer help requires the server extra")

from fastapi import APIRouter, HTTPException
from markdown_it import MarkdownIt
from ruamel.yaml import YAML

from rulekit.data.packs import LoadedPack, load_pack, load_packs
from rulekit.data.registry import compile_registry
from rulekit.data.schemas import KIND_MODELS, SLOT_TYPES, PackDoc
from rulekit.kernel.engine import solve
from rulekit.server import help as help_module
from rulekit.server.help import (
    DOCUMENTS, document_path, render_document, render_schemas, schema_catalog,
)


ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs/yaml-reference.md"
GETTING_STARTED = ROOT / "docs/getting-started.md"
SELECTIONAL_FRAMES = ROOT / "docs/selectional-frames.md"


def guide_documents(path: Path = GUIDE):
    for token in MarkdownIt().parse(path.read_text()):
        if token.type == "fence" and token.info == "yaml":
            data = YAML(typ="safe").load(token.content)
            if isinstance(data, dict) and "format" in data:
                yield KIND_MODELS[data["format"]].model_validate(data)


def test_guide_format_inventory_tracks_all_document_models():
    formats = set(re.findall(r"`(rulekit/[a-z-]+@\d+)`", GUIDE.read_text()))
    assert formats == set(KIND_MODELS)


def test_complete_yaml_examples_validate_and_rules_round_trip(tmp_path):
    documents = list(guide_documents())
    assert len(documents) >= 8
    # Compile just language packs plus the illustrative rules, avoiding the
    # production arithmetic rules that intentionally already cover this shape.
    pack = LoadedPack(
        "example", tmp_path,
        PackDoc(format="rulekit/pack@1", name="example"),
    )
    pack.rules = [doc for doc in documents if doc.format == "rulekit/rules@1"]
    registry = compile_registry([
        *load_packs([ROOT / "packs/core-english"]),
        pack,
    ])
    result = solve("Aven has 4 apples. How many apples does Aven have?", registry)
    assert result.answer.value == 4


def test_getting_started_walkthrough_validates_and_round_trips(tmp_path):
    raw_blocks = []
    for token in MarkdownIt().parse(GETTING_STARTED.read_text()):
        if token.type == "fence" and token.info == "yaml":
            data = YAML(typ="safe").load(token.content)
            if isinstance(data, dict) and "format" in data:
                KIND_MODELS[data["format"]].model_validate(data)
                raw_blocks.append((data["format"], token.content))
    formats = [fmt for fmt, _ in raw_blocks]
    assert formats == [
        "rulekit/lexicon@1",
        "rulekit/categories@1",
        "rulekit/rules@1",
        "rulekit/rules@1",
    ]
    pack_dir = tmp_path / "tutorial"
    pack_dir.mkdir()
    (pack_dir / "pack.yaml").write_text(
        "format: rulekit/pack@1\nname: tutorial\nversion: 0.1.0\nrequires: [core-english]\n"
    )
    for index, (_, content) in enumerate(raw_blocks):
        (pack_dir / f"doc_{index}.yaml").write_text(content)
    registry = compile_registry([
        *load_packs([ROOT / "packs/core-english"]),
        load_pack(pack_dir),
    ])
    for passage, expected in [
        ("Sienna stashed 6 medallions. How many medallions did Sienna stash?", 6),
        ("Sienna stashes away 6 medallions. How many medallions does Sienna stash away?", 6),
        ("Rowan stowed 4 lanterns. How many lanterns did Rowan stow?", 4),
        ("The baker stows away 3 lanterns. How many lanterns does the baker stow away?", 3),
    ]:
        result = solve(passage, registry)
        assert result.answer.kind == "number", (passage, result.answer)
        assert result.answer.value == expected, (passage, result.answer)
    for declined in [
        "Sienna stash 6 medallions. How many medallions does Sienna stash?",
        "The giraffe stashed 6 medallions. How many medallions did the giraffe stash?",
        "Sienna stashed 6 apples. How many apples did Sienna stash?",
    ]:
        result = solve(declined, registry)
        assert result.answer.kind == "decline", (declined, result.answer)


def test_selectional_frames_guide_validates_and_round_trips(tmp_path):
    raw_blocks = []
    for token in MarkdownIt().parse(SELECTIONAL_FRAMES.read_text()):
        if token.type == "fence" and token.info == "yaml":
            data = YAML(typ="safe").load(token.content)
            if isinstance(data, dict) and "format" in data:
                KIND_MODELS[data["format"]].model_validate(data)
                raw_blocks.append((data["format"], token.content))
    formats = [fmt for fmt, _ in raw_blocks]
    assert formats == [
        "rulekit/lexicon@1",
        "rulekit/categories@1",
        "rulekit/rules@1",
    ]
    pack_dir = tmp_path / "workshop"
    pack_dir.mkdir()
    (pack_dir / "pack.yaml").write_text(
        "format: rulekit/pack@1\nname: workshop\nversion: 0.1.0\nrequires: [core-english]\n"
    )
    for index, (_, content) in enumerate(raw_blocks):
        (pack_dir / f"doc_{index}.yaml").write_text(content)
    registry = compile_registry([
        *load_packs([ROOT / "packs/core-english"]),
        load_pack(pack_dir),
    ])
    for passage, expected_rule, expected_value in [
        # Part 3: normal frame + inheritance + proper names
        ("The artisan engraved 3 lanterns. How many lanterns did the artisan engrave?", "workshop/general-record", 3),
        ("The artisan engraved 3 opals. How many opals did the artisan engrave?", "workshop/general-record", 3),
        ("Sienna engraved 3 lanterns. How many lanterns did Sienna engrave?", "workshop/general-record", 3),
        ("The artisan faceted 3 opals. How many opals did the artisan facet?", "workshop/general-record", 3),
        # Part 4: dual-sense verb 'earmark' — normal time frame vs opt-in budget frame
        ("The artisan earmarked 3 stints. How many stints did the artisan earmark?", "workshop/general-record", 3),
        ("Budget: The artisan earmarked 3 stipends. How many stipends did the artisan earmark?", "workshop/budget-allotment", 3),
        # Part 5: unframed verb 'catalog' passes when require_declared_frame is false
        ("The artisan cataloged 3 lanterns. How many lanterns did the artisan catalog?", "workshop/general-record", 3),
        ("The workbench cataloged 3 stints. How many stints did the workbench catalog?", "workshop/general-record", 3),
        # Part 5: framed verb 'engrave' still passes under require_declared_frame: true
        ("Verified: The artisan engraved 3 lanterns. How many lanterns did the artisan engrave?", "workshop/strict-record", 3),
    ]:
        result = solve(passage, registry)
        matched_rules = [m.match.rule.id for m in result.document.rule_results.get(0, ())]
        assert matched_rules == [expected_rule], (passage, matched_rules)
        assert result.answer.kind == "number", (passage, result.answer)
        assert result.answer.value == expected_value, (passage, result.answer)
    for rejected in [
        # Part 3: rejected by actor/theme frame or most-specific child frame
        "The workbench engraved 3 lanterns.",
        "The artisan engraved 3 stints.",
        "The artisan faceted 3 lanterns.",
        # Part 4: explicit_frame_only frame asleep in general rule; budget rule filters out time frame
        "The artisan earmarked 3 stipends.",
        "Budget: The artisan earmarked 3 stints.",
        # Part 5: unframed verb 'catalog' blocked by require_declared_frame: true
        "Verified: The artisan cataloged 3 lanterns.",
        "Verified: The workbench cataloged 3 stints.",
    ]:
        result = solve(rejected, registry)
        matched_rules = [m.match.rule.id for m in result.document.rule_results.get(0, ())]
        assert matched_rules == [], (rejected, matched_rules)


def test_live_schemas_come_from_runtime_and_use_yaml_aliases():
    catalog = schema_catalog()
    assert catalog["slot_types"] == list(SLOT_TYPES)
    for kind, model in KIND_MODELS.items():
        assert catalog["documents"][kind] == model.model_json_schema(by_alias=True)
    conversion = catalog["documents"]["rulekit/conversions@1"]["$defs"]["ConversionDef"]
    assert "from" in conversion["properties"]
    assert "from_" not in conversion["properties"]
    category = catalog["documents"]["rulekit/categories@1"]["$defs"]["CategoryDef"]
    assert "includes" in category["properties"]
    rendered = render_schemas()
    assert 'id="MatchToken"' in rendered
    assert 'id="WherePredicate"' in rendered
    assert 'href="/help/schemas.json"' in rendered


@pytest.mark.parametrize("name", DOCUMENTS)
def test_authored_documents_render_with_valid_internal_links(name):
    path = document_path(name)
    assert path == ROOT / "docs" / DOCUMENTS[name][0]
    source = path.read_text()
    rendered = render_document(name, source)
    anchors = re.findall(r' id="([^"]+)"', rendered)
    assert len(anchors) == len(set(anchors))
    for anchor in re.findall(r'href="#([^"]+)"', rendered):
        assert anchor in anchors, anchor
    assert "<table>" in rendered
    for destination in re.findall(r"\]\(([^)]+)\)", source):
        if destination.startswith("#"):
            continue
        target, _, fragment = destination.partition("#")
        assert (path.parent / target).is_file(), destination
        if fragment:
            key = next(k for k, (f, _) in DOCUMENTS.items() if f == target)
            other = render_document(key, (path.parent / target).read_text())
            assert f'id="{fragment}"' in other


def test_help_is_not_a_filesystem_browser_and_html_is_not_executable():
    for name in ("../../project.yaml", "HANDOFF", "data", "test.parquet", ""):
        with pytest.raises(HTTPException) as caught:
            document_path(name)
        assert caught.value.status_code == 404
    source = (
        '# Example\n\n<script>alert(1)</script>\n\n'
        '[unsafe](javascript:alert(1))\n\n'
        '[dataset](../../projects/gsm8k/data/train.parquet)\n\n'
        '[reference](yaml-reference.md#lexicon)'
    )
    rendered = render_document("architecture", source)
    assert "<script>" not in rendered
    assert 'href="javascript:' not in rendered
    assert 'href="../../projects' not in rendered
    assert 'href="/help/yaml-reference#lexicon"' in rendered


def test_wheel_bundles_single_authored_copies():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    files = config["tool"]["hatch"]["build"]["targets"]["wheel"]["force-include"]
    for filename, _ in DOCUMENTS.values():
        assert files[f"docs/{filename}"] == f"rulekit/server/docs/{filename}"


def test_installed_document_resolution_and_missing_resource(tmp_path, monkeypatch):
    installed = tmp_path / "site-packages/rulekit/server"
    installed.mkdir(parents=True)
    module_path = installed / "help.py"
    monkeypatch.setattr(help_module, "__file__", str(module_path))
    with pytest.raises(HTTPException) as caught:
        document_path("yaml-reference")
    assert caught.value.status_code == 503
    docs = installed / "docs"
    docs.mkdir()
    bundled = docs / "yaml-reference.md"
    bundled.write_text("# Bundled guide")
    assert document_path("yaml-reference") == bundled


async def _get(app, path):
    """Tiny ASGI request: no optional httpx dependency, sockets, or server."""
    messages = []
    received = False

    async def receive():
        nonlocal received
        if not received:
            received = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await asyncio.Event().wait()

    async def send(message):
        messages.append(message)

    await app({
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1", "method": "GET", "scheme": "http",
        "path": path, "raw_path": path.encode(), "query_string": b"",
        "root_path": "", "headers": [], "client": ("127.0.0.1", 1),
        "server": ("localhost", 80),
    }, receive, send)
    start = next(m for m in messages if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return start["status"], dict(start["headers"]), body.decode()


def test_designer_help_routes_and_editor_link(monkeypatch):
    from rulekit.server import app as app_module

    # Exercise the real app integration without loading corpus state;
    # help is independent of the selected project.
    monkeypatch.setattr(app_module, "ServerState", lambda _: object())
    monkeypatch.setattr(app_module, "build_router", lambda _, **kwargs: APIRouter())
    app = app_module.create_app(ROOT / "projects/curated")
    status, _, page = asyncio.run(_get(app, "/"))
    assert status == 200
    assert 'href="/help/getting-started" target="_blank" rel="noopener"' in page
    assert 'href="/help/glossary" target="_blank" rel="noopener"' in page
    assert 'href="/help/yaml-reference" target="_blank" rel="noopener"' in page
    for path in (
        "/help/getting-started",
        "/help/glossary",
        "/help/selectional-frames",
        "/help/yaml-reference",
        "/help/architecture",
        "/help/schemas",
    ):
        status, headers, body = asyncio.run(_get(app, path))
        assert status == 200
        assert b"text/html" in headers[b"content-type"]
        assert headers[b"cache-control"] == b"no-cache"
        assert "RuleKit" in body
    status, _, body = asyncio.run(_get(app, "/help/schemas.json"))
    assert status == 200
    assert set(json.loads(body)["documents"]) == set(KIND_MODELS)
    status, _, body = asyncio.run(_get(app, "/help/editor-catalog.json"))
    assert status == 200
    editor_cat = json.loads(body)
    assert set(editor_cat["formats"]) == set(KIND_MODELS)
    assert editor_cat["models"]["MatchToken"]["fields"]["cat"]["value_hint"] == "category"
    assert editor_cat["models"]["MatchToken"]["fields"]["cat"]["description"]
    assert editor_cat["models"]["CategoryDef"]["fields"]["disjoint_with"]["value_hint"] == "category"
    assert editor_cat["models"]["LexiconEntry"]["fields"]["sub_senses"]["description"]
    assert set(editor_cat["slot_types"]) == set(SLOT_TYPES)
    assert "quantity" in editor_cat["fact_kinds"]
    assert "combined" in editor_cat["consumers"]
    status, _, _ = asyncio.run(_get(app, "/help/project.yaml"))
    assert status == 404
    status, _, css = asyncio.run(_get(app, "/static/help.css"))
    assert status == 200
    assert "@media" in css


def test_editor_catalog_doc_anchors_exist_in_yaml_reference():
    from rulekit.server.help import editor_catalog

    rendered = render_document("yaml-reference", document_path("yaml-reference").read_text())
    anchors = set(re.findall(r' id="([^"]+)"', rendered))
    cat = editor_catalog()
    for model_name, model in cat["models"].items():
        assert model["doc_anchor"] in anchors, (model_name, model["doc_anchor"])
        for field_name, field in model["fields"].items():
            assert field["doc_anchor"] in anchors, (f"{model_name}.{field_name}", field["doc_anchor"])
    for slot_type, info in cat["slot_types"].items():
        assert info["doc_anchor"] in anchors, slot_type
    for fact_kind, info in cat["fact_kinds"].items():
        assert info["doc_anchor"] in anchors, fact_kind
    for consumer, info in cat["consumers"].items():
        assert info["doc_anchor"] in anchors, consumer


def test_all_reference_docs_have_valid_internal_and_glossary_links():
    docs_dir = ROOT / "docs"
    md = MarkdownIt("commonmark", {"html": False}).enable("table")

    def heading_anchors(source: str) -> tuple[list[str], list[str]]:
        tokens = md.parse(source)
        used: dict[str, int] = {}
        all_ids: list[str] = []
        h3_ids: list[str] = []
        for index, token in enumerate(tokens):
            if token.type == "heading_open":
                label = tokens[index + 1].content
                base = re.sub(r"[^\w\- ]", "", label.lower()).replace(" ", "-")
                count = used.get(base, 0)
                used[base] = count + 1
                anchor = f"{base}-{count}" if count else base
                all_ids.append(anchor)
                if token.tag == "h3":
                    h3_ids.append(anchor)
        return all_ids, h3_ids

    anchors_by_doc: dict[str, set[str]] = {}
    glossary_h3: list[str] = []
    for doc_path in sorted(docs_dir.glob("*.md")):
        all_ids, h3_ids = heading_anchors(doc_path.read_text(encoding="utf-8"))
        assert len(all_ids) == len(set(all_ids)), doc_path.name
        anchors_by_doc[doc_path.name] = set(all_ids)
        if doc_path.name == "glossary.md":
            glossary_h3 = h3_ids

    # Every glossary entry heading must be linked from the Quick index table.
    glossary_text = (docs_dir / "glossary.md").read_text(encoding="utf-8")
    index_block = glossary_text.split("\n---\n", 1)[0]
    indexed_anchors = set(re.findall(r"\(#([^)]+)\)", index_block))
    assert set(glossary_h3).issubset(indexed_anchors), (
        sorted(set(glossary_h3) - indexed_anchors)
    )

    for doc_path in sorted(docs_dir.glob("*.md")):
        tokens = md.parse(doc_path.read_text(encoding="utf-8"))
        in_heading = False
        link_depth = 0
        for token in tokens:
            if token.type == "heading_open":
                in_heading = True
            elif token.type == "heading_close":
                in_heading = False
            for child in token.children or []:
                if child.type == "code_inline":
                    assert "](glossary.md#" not in child.content, (doc_path.name, child.content)
                elif child.type == "link_open":
                    link_depth += 1
                    href = child.attrGet("href") or ""
                    assert not in_heading, (doc_path.name, href)
                    assert link_depth == 1, (doc_path.name, href)
                    if href.startswith("#"):
                        assert href[1:] in anchors_by_doc[doc_path.name], (doc_path.name, href)
                    elif not re.match(r"^[a-z]+:", href):
                        target, _, fragment = href.partition("#")
                        resolved = (doc_path.parent / target).resolve()
                        assert resolved.exists(), (doc_path.name, href)
                        if fragment and resolved.parent == docs_dir.resolve() and resolved.suffix == ".md":
                            assert fragment in anchors_by_doc[resolved.name], (doc_path.name, href)
                elif child.type == "link_close":
                    link_depth -= 1
