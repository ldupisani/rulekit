"""Invented on-disk corpora exercise the local integrity paths even in data-free CI."""
from dataclasses import replace
from pathlib import Path
from shutil import copyfile

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from rulekit.cli import main
from rulekit.data.project import load_project
from rulekit.harness.firewall import holdout_bucket, item_id
from rulekit.validation.corpora import available, check_disjoint, declared_inputs, raw_questions


@pytest.fixture
def sample(tmp_path):
    root = tmp_path / "projects" / "invented"
    (root / "data").mkdir(parents=True)
    (root / "project.yaml").write_text("""\
format: rulekit/project@1
name: invented
packs: []
datasets:
  invented:
    train: {parquet: data/left.parquet, question: prompt, answer: result, group: scene, gold: typed}
    test: {parquet: data/right.parquet, question: prompt, answer: result}
""")
    return load_project(root)


@pytest.fixture
def pair(tmp_path, sample):
    return declared_inputs(tmp_path, {"invented": ("train", "test")})


def _write(entry, *questions, answer="#### 5"):
    columns = {"prompt": questions, "result": [answer] * len(questions)}
    if entry.spec.group:
        columns["scene"] = ["exhibit"] * len(questions)
    pq.write_table(pa.table(columns), entry.path)


def test_absence_and_partial_materialization_are_distinct(pair):
    assert not available(pair)
    _write(pair[1], "A detached instrument.")
    with pytest.raises(ValueError, match="missing invented/train"):
        available(pair)
    _write(pair[0], "A spare bracket.")
    assert available(pair)
    check_disjoint(pair)


@pytest.mark.parametrize(("damage", "message"), [
    ("empty", "Empty"), ("missing", "Missing.*scene"), ("numeric", "Incompatible.*prompt"),
    ("answer", "Incompatible.*result"), ("directory", "regular file"), ("corrupt", "Parquet"),
])
def test_unusable_inputs_fail_instead_of_skipping(pair, damage, message):
    train, test = pair
    _write(test, "An invented control.")
    if damage == "directory":
        train.path.mkdir()
    elif damage == "corrupt":
        train.path.write_bytes(b"damaged")
    elif damage == "empty":
        _write(train)
    elif damage == "missing":
        pq.write_table(pa.table({"prompt": ["sample"], "result": ["value"]}), train.path)
    elif damage == "answer":
        _write(train, "Another sample.", answer=8)
    else:
        _write(train, 23)
    with pytest.raises(ValueError, match=message):
        available(pair)


@pytest.mark.parametrize("invalid", [None, "", "   "])
def test_invalid_questions_cannot_vanish_from_raw_checks(pair, invalid):
    _write(pair[0], "First entry.", invalid)
    with pytest.raises(ValueError, match="Invalid question"):
        list(raw_questions(pair[0]))


def test_leak_detection_precedes_gold_filtering(sample, pair):
    shared = "Five wind chimes sway on the upper terrace."
    _write(pair[0], shared)
    _write(pair[1], shared, answer="unscorable")
    assert available(pair)
    assert sample.dataset_items("test", spend_test_look=True) == []
    with pytest.raises(ValueError, match="1 shared") as error:
        check_disjoint(pair)
    assert shared not in str(error.value)


def test_dev_uses_only_training_and_keeps_group_and_gold_scope(sample, pair):
    questions = ["A violet trinket.", "A second instrument.", "A gold compass."]
    assert len({holdout_bucket(q) for q in questions}) == 2
    _write(pair[0], *questions, answer="#### 4 kg")
    dev = sample.dataset_items("dev")
    assert [row["id"] for row in dev] == [item_id(q) for q in questions]
    assert all(row["expect"].kind == "quantity" for row in dev)
    for split in ("dev-train", "dev-holdout"):
        assert sample.dataset_items(split) == (dev if holdout_bucket("exhibit") == split else [])


def test_protected_and_unknown_requests_are_checked_before_io(sample, pair, capsys):
    with pytest.raises(ValueError, match="aggregate look"):
        sample.dataset_items("test")
    with pytest.raises(ValueError, match="unknown slice"):
        sample.dataset_items("other")
    assert main(["--project", str(sample.root), "bench", "--slice", "test",
                 "--spend-test-look", "--limit", "1"]) == 2
    assert "refusing --limit" in capsys.readouterr().err
    _write(pair[1], "Independent right side.")
    assert sample.dataset_items("test", spend_test_look=True)[0]["expect"] == 5


def _projection(tmp_path, name, splits):
    source = Path("projects") / name
    project = tmp_path / source
    (project / "data").mkdir(parents=True)
    copyfile(source / "project.yaml", project / "project.yaml")
    return replace(load_project(source), root=project), declared_inputs(tmp_path, {name: splits})


def _write_projection(entry, identity, text, form):
    pq.write_table(pa.table({
        "id": [identity, "excluded"], "text": [text, "Unscored."],
        "logical_form": [form, "invalid"], "case": ["invented", "ignored"],
        "scored": [True, False],
    }), entry.path)


def test_cogs_inspectable_partition_and_graph_loading(tmp_path):
    splits = ("dev-train", "dev-holdout", "calibration")
    project, inputs = _projection(tmp_path, "cogs", splits)
    assert not available(inputs)
    form = ("* lantern ( x _ 1 ) ; polish . agent ( x _ 2 , Mira ) "
            "AND polish . theme ( x _ 2 , x _ 1 )")
    _write_projection(inputs[0], "a", "Mira polished the lantern.", form)
    with pytest.raises(ValueError, match="dev-holdout.*calibration"):
        available(inputs)
    _write_projection(inputs[1], "b", "Neri polished the lantern.", form.replace("Mira", "Neri"))
    _write_projection(inputs[2], "c", "Pia polished the lantern.", form.replace("Mira", "Pia"))
    assert available(inputs)
    items = [item for split in splits for item in project.projection_items(split)]
    assert [item.id for item in items] == ["a", "b", "c"]
    for item, agent in zip(items, ("mira", "neri", "pia"), strict=True):
        assert ("role", "x2", f"const:{agent}", "agent") in item.gold.edge_keys()
    assert all(item.legacy_bridge for item in items)


def test_pmb_materialized_training_disables_the_legacy_bridge(tmp_path):
    project, inputs = _projection(tmp_path, "pmb", ("train",))
    _write_projection(inputs[0], "fixture", "A navigator shimmered.", "navigator.n.01 shimmer.v.01 Agent -1")
    assert available(inputs)
    item, = project.projection_items("train")
    assert item.id == "fixture" and not item.legacy_bridge
    assert ("role", "p1", "p0", "agent") in item.gold.edge_keys()


@pytest.mark.parametrize(("name", "protected"), [
    ("pmb", "test"), ("cogs", "generalization"), ("cogs", "test"),
])
def test_projection_integrity_cannot_request_protected_inputs(tmp_path, name, protected):
    project, _ = _projection(tmp_path, name, ("train" if name == "pmb" else "calibration",))
    with pytest.raises(ValueError, match="Protected projection"):
        declared_inputs(tmp_path, {name: (protected,)})
    with pytest.raises(ValueError, match="aggregate look"):
        project.projection_items(protected)


def test_undeclared_split_and_broken_data_link_are_not_absence(tmp_path, sample):
    with pytest.raises(ValueError, match="Undeclared corpus input"):
        declared_inputs(tmp_path, {"invented": ("unknown",)})
    data = sample.root / "data"
    data.rename(sample.root / "relocated")
    data.symlink_to(tmp_path / "missing", target_is_directory=True)
    with pytest.raises(ValueError, match="Broken corpus directory"):
        declared_inputs(tmp_path, {"invented": ("train",)})


def test_authorized_invented_look_stays_aggregate_only(sample, pair, capsys):
    question = "Is the synthetic exhibit on the upper terrace?"
    _write(pair[1], question)
    assert main(["--project", str(sample.root), "bench", "--slice", "test",
                 "--spend-test-look"]) == 0
    ledger = (sample.snapshots_dir / "test-ledger.jsonl").read_text()
    assert len(ledger.splitlines()) == 1
    output = capsys.readouterr().out + ledger
    assert question not in output and item_id(question) not in output
