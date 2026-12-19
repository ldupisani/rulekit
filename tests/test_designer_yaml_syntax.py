"""The live syntax check must accept every document offered by the Designer."""

import shutil
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from rulekit.server.api import ServerState, SyntaxBody, build_router, pack_documents
from rulekit.server.yaml_syntax import yaml_problems


def test_all_curated_documents_pass_live_syntax_validation():
    state = ServerState(Path("projects/curated"))
    check = next(
        route.endpoint for route in build_router(state).routes
        if route.path == "/api/doc/syntax" and "POST" in route.methods
    )
    documents = pack_documents(state.project)
    assert documents
    before = state.registry
    errors = {}
    for doc in documents:
        path = Path(doc["path"])
        result = check(SyntaxBody(content=path.read_text()))
        if result["problems"]:
            errors[path] = result["problems"]
    assert not errors
    assert state.registry is before


@pytest.mark.parametrize(
    "valid,broken,location",
    [
        (
            "before:\n  - sentence:\n      - token\n    where: []",
            "before:\n  - sentence:\n      - token\n  where: []",
            (4, 3),
        ),
        (
            "uses:\n- parameter: selection\nroles:\n  parameter: subject",
            "uses:\n- parameter: selection\nroles:\n  parameter: subject\n  parameter: object",
            (5, 3),
        ),
        ("items: [term#one, term#two] # note", "items: [term#one, term#two\n", (1, 8)),
        ("items: [1, 2]", "items: [1, 2}", (1, 13)),
        ("notes: 'first\n  second'", "notes: 'first\n  second", (1, 8)),
        (
            'items: [term#one]\nnotes: "first\n  second"\n',
            'items: [term#one]\nnotes: "first\n  second\n',
            (2, 8),
        ),
        ("rules:\n  - item", "rules:\n\t- item", (2, 1)),
        ("key: text\nx: abc", "key: text\nx: a\x00b", (2, 5)),
        ("one: &ref x\ntwo: *ref", "one: &ref x\ntwo: *other", (2, 6)),
        ("a: 1\nb: !!int 2", "a: 1\nb: !!int", (2, 4)),
        ("a: 1\nb: !!bool true", "a: 1\nb: !!bool", (2, 4)),
        ("a: 1\nb: !!set {}", "a: 1\nb: !!set", (2, 4)),
        ("a: 1\nb: 2024-02-29\nc: 3", "a: 1\nb: 2024-02-30\nc: 3", (2, 4)),
    ],
)
def test_draft_error_locations_and_recovery(valid, broken, location):
    assert not yaml_problems(valid)
    problem, = yaml_problems(broken)
    assert problem["level"] == "error"
    assert problem["message"]
    assert (problem["line"], problem["column"]) == location
    assert not yaml_problems(valid)


def test_syntax_check_is_text_only_and_leaves_schema_to_save():
    with pytest.raises(ValidationError):
        SyntaxBody(path="outside.yaml", content="key: value")
    assert not yaml_problems("format: unknown\nwhere: [unrecognized]")
    assert not yaml_problems("")
    assert yaml_problems("key: one\nkey: two")[0]["code"] == "duplicate-key"


@pytest.mark.skipif(not shutil.which("node"), reason="JS interaction check needs Node")
def test_editor_highlights_and_discards_stale_diagnostics():
    subprocess.run(["node", Path(__file__).with_name("designer_yaml_editor.cjs")], check=True)
