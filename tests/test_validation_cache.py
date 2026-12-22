from argparse import Namespace
import json

import pytest

from rulekit import cache, cli
from rulekit.data.packs import PackError, load_pack
from rulekit.data.project import ValidationSession
from rulekit.validation.dev import compare


def test_snapshot_diff_needs_only_a_manifest(tmp_path, monkeypatch, capsys):
    (tmp_path / "project.yaml").write_text("format: rulekit/project@1\nname: mini\npacks: [unused]\n")
    (tmp_path / "snapshots").mkdir()
    file = tmp_path / "snapshots" / "old.json"
    file.write_text(json.dumps({"items": {}}))
    monkeypatch.setattr(cli, "load_project", lambda *_: pytest.fail("loaded registry"))
    assert cli.cmd_diff(Namespace(project=tmp_path, before=file.name, after=file)) == 0
    assert "NEUTRAL" in capsys.readouterr().out
    with pytest.raises(FileNotFoundError):
        cli.cmd_diff(Namespace(project=tmp_path, before=file, after="missing.json"))
    other = file.with_name("other.json")
    other.write_text(json.dumps({"kind": "projection", "items": {}}))
    with pytest.raises(ValueError, match="projection"):
        cli.cmd_diff(Namespace(project=tmp_path, before=file, after=other))


def test_shared_session_keeps_project_metadata_separate():
    session = ValidationSession()
    a = session.project("projects/svamp")
    b = session.project("projects/asdiv")
    controlled = session.project("projects/gsm8k")
    assert a.registry is b.registry
    assert controlled.registry is not a.registry
    assert controlled.registry.fingerprint != a.registry.fingerprint
    assert (controlled.registry.retention_reading, a.registry.retention_reading) == ("word-problem", "ordinary")
    assert a.root != b.root and a.doc != b.doc and a.source_index is not b.source_index


def test_pack_cache_tracks_contents_and_sources(tmp_path, monkeypatch):
    monkeypatch.setenv("RULEKIT_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("RULEKIT_TEST_CACHE", "1")
    root = tmp_path / "mini"
    root.mkdir()
    (root / "pack.yaml").write_text("format: rulekit/pack@1\nname: mini\n")
    path = root / "rules.yaml"
    path.write_text("format: rulekit/rules@1\nrules: []\n")
    original = load_pack(root)
    assert original == load_pack(root)
    entry, = (tmp_path / "cache/yaml").glob("*/*")
    entry.write_bytes(b"corrupt")
    assert original == load_pack(root)
    path.write_text("format: rulekit/rules@1\nrules: [{}]\n")
    with pytest.raises(PackError):
        load_pack(root)
    monkeypatch.setenv("RULEKIT_TEST_CACHE", "0")
    assert not cache.enabled()


def test_dev_requires_complete_comparable_inputs():
    def data(items):
        return dict(contract={"count": 2}, snapshot=dict(items={
            i: {"outcome": state, "expected": 4} for i, state in items.items()
        }))
    original = data({"a": "declined", "b": "correct"})
    assert compare(original, original)["passed"]
    assert not compare(original, data({"a": "wrong", "b": "correct"}))["passed"]
    with pytest.raises(ValueError, match="complete"):
        compare(original, data({"a": "declined"}))


def test_categories_preserve_every_approved_membership():
    from rulekit.data.project import load_project
    from rulekit.validation import inventory

    reg = load_project("projects/curated").registry
    inventory.check("categories", inventory.categories(reg))


def test_inventory_detects_swaps_and_reports_lemmas():
    from types import SimpleNamespace
    from rulekit.validation.inventory import changes, witness_seed

    reg = SimpleNamespace(verb_lemmas={"ran": "run"}, plural_to_singular={})
    assert changes({"ran", "run", "x"}, {"y", "run"}, reg) == [
        "Canonicalised ran → run", "Removed x", "Added y",
    ]
    assert witness_seed("arithmetic/ability-account-rate") == 1000
    assert witness_seed("invented/new") == 1197269304
