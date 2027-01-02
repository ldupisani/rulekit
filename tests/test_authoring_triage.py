"""Tests for 4-stage Passage-First Triage ('Why Did This Decline?')."""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.authoring.triage import triage_passage
from rulekit.data.project import load_project


def _build_triage_fixture(tmp_path: Path) -> Path:
    pack = tmp_path / "packs" / "mini"
    pack.mkdir(parents=True)
    (pack / "pack.yaml").write_text("format: rulekit/pack@1\nname: mini\n", encoding="utf-8")
    (pack / "lexicon.yaml").write_text(
        """format: rulekit/lexicon@1
entries:
  how: {senses: [interrogative]}
  many: {senses: [quantifier]}
  what: {senses: [interrogative]}
  does: {senses: [auxiliary]}
  is: {senses: [verb]}
  have: {senses: [verb]}
  has: {senses: [verb]}
  own: {senses: [verb]}
  owns: {senses: [verb]}
  in: {senses: [preposition]}
  the: {senses: [article]}
  total: {senses: [noun]}
  apple: {senses: [noun], plural: apples}
  pear: {senses: [noun], plural: pears}
  crate: {senses: [noun], plural: crates}
  box: {senses: [noun], plural: boxes}
""",
        encoding="utf-8",
    )
    (pack / "categories.yaml").write_text(
        """format: rulekit/categories@1
categories:
  fruit: {parent: noun, authoring_tier: entry}
  container: {parent: noun, authoring_tier: entry}
  state: {parent: verb, authoring_tier: entry}
members:
  fruit: [apple, pear]
  container: [crate, box]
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
        f"format: rulekit/project@1\nname: triage-proj\npacks:\n  - {pack}\n",
        encoding="utf-8",
    )
    return proj


def test_triage_committed_passage(tmp_path: Path):
    project = load_project(_build_triage_fixture(tmp_path))
    report = triage_passage(project, "Maya has 4 apples. How many apples does Maya have?", expected_value=4)
    assert report["committed"] is True
    assert report["actual_value"] == 4
    assert report["expected_match"] is True
    assert report["diagnosis_stage"] == "committed"
    assert len(report["stages"]) == 4


def test_triage_compares_committed_answers_and_expected_declines(tmp_path: Path):
    project = load_project(_build_triage_fixture(tmp_path))
    text = "Maya has 4 apples. How many apples does Maya have?"
    assert triage_passage(project, text)["expected_match"] is None
    scoped = triage_passage(project, "Maya has 4 apples. How many apples does Maya have in the box?")
    assert scoped["unmatched_question_units"] == ["in", "box"]
    assert scoped["stages"][-1]["status"] == "warn"
    for expected in ({"expected_value": 0}, {"expect_decline": True}):
        result = triage_passage(project, text, **expected)
        assert result["committed"] and result["actual_value"] == 4
        assert result["expected_match"] is False
        assert result["diagnosis_stage"] == "ask_or_consumer"
        assert result["stages"][-1]["status"] == "fail"
        assert not result["scaffold"]
    with pytest.raises(ValueError, match="either"):
        triage_passage(project, text, expected_value=4, expect_decline=True)
    no_reader = "Maya has 4 apples. What is the total?"
    assert triage_passage(project, no_reader, expected_value=4)["expected_match"] is False
    control = triage_passage(project, no_reader, expect_decline=True)
    assert control["expected_match"] is True
    assert not control["scaffold"]


def test_triage_stage1_unknown_word_lexicon_gap(tmp_path: Path):
    project = load_project(_build_triage_fixture(tmp_path))
    report = triage_passage(project, "Maya has 4 feijoas. How many feijoas does Maya have?", expected_value=4)
    assert report["committed"] is False
    assert report["diagnosis_stage"] == "lexicon"
    assert any(t["word"] == "feijoas" for t in report["unknown_tokens"])
    assert "entries:" in report["scaffold"]


def test_triage_stage2_category_near_miss_recommends_category_extension(tmp_path: Path):
    project = load_project(_build_triage_fixture(tmp_path))
    # 'crates' is known in lexicon as a noun, just not in 'fruit'
    report = triage_passage(project, "Maya has 4 crates. How many crates does Maya have?", expected_value=4)
    assert report["committed"] is False
    assert report["diagnosis_stage"] == "category"
    assert report["category_fix_candidates"]
    assert report["category_fix_candidates"][0]["rule_id"] == "mini/holding"
    assert "do NOT write a new rule" in report["headline"]


def test_triage_stage3_unmatched_premise_recommends_closest_rule(tmp_path: Path):
    project = load_project(_build_triage_fixture(tmp_path))
    # Completely different word order/length so no single-gate near-miss fires
    report = triage_passage(project, "In the box Maya owns 4 apples. How many apples does Maya have?", expected_value=4)
    assert report["committed"] is False
    assert report["diagnosis_stage"] in {"premise_rule", "category"}
    assert report["scaffold"]


def test_triage_stage4_matched_premise_unmatched_ask_generates_ask_and_coverage_stub(tmp_path: Path):
    project = load_project(_build_triage_fixture(tmp_path))
    report = triage_passage(project, "Maya has 4 apples. What is the total?", expected_value=4)
    assert report["committed"] is False
    assert report["diagnosis_stage"] == "ask_or_consumer"
    assert "mini/holding" in report["matched_premises"]
    assert report["matched_ask"] is None
    assert "asks:" in report["scaffold"]
    assert "ask-coverage.yaml" in report["scaffold"]
