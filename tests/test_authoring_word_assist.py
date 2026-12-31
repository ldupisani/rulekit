"""Tests for Add Word ('Behaves Like...') placement suggestions and staged YAML patching."""

from __future__ import annotations

from pathlib import Path

from rulekit.authoring.shadow import compile_shadow_project
from rulekit.authoring.word_assist import (
    build_word_patch,
    preview_word_addition,
    suggest_word_placement,
)
from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


def _build_word_fixture(tmp_path: Path) -> Path:
    pack = tmp_path / "packs" / "mini"
    (pack / "lexicon").mkdir(parents=True)
    (pack / "categories").mkdir(parents=True)
    (pack / "pack.yaml").write_text("format: rulekit/pack@1\nname: mini\n", encoding="utf-8")
    (pack / "lexicon" / "core.yaml").write_text(
        """format: rulekit/lexicon@1
entries:
  how: {senses: [interrogative]}
  many: {senses: [quantifier]}
  does: {senses: [auxiliary]}
  have: {senses: [verb]}
  has: {senses: [verb]}
  apple: {senses: [noun], plural: apples}
  orange: {senses: [noun], plural: oranges}
  buy: {senses: [verb], number: plural, verb: {lemma: buy, number: plural}}
  buys: {senses: [verb], number: singular, verb: {lemma: buy, number: singular}}
  bought: {senses: [verb], verb: {lemma: buy, past_participle: true}}
""",
        encoding="utf-8",
    )
    (pack / "quarantine.yaml").write_text(
        """format: rulekit/quarantine@1
words:
  zarg: {tags: [synthetic], reason: "withheld synthetic test surface"}
""",
        encoding="utf-8",
    )
    (pack / "categories" / "food.yaml").write_text(
        """format: rulekit/categories@1
categories:
  edible: {parent: noun, authoring_tier: entry}
  fruit: {parent: edible, authoring_tier: entry}
  citrus: {parent: fruit, authoring_tier: entry}
  state: {parent: verb, authoring_tier: entry}
  acquire_verb: {parent: verb, authoring_tier: entry}
members:
  fruit: [apple, orange]
  citrus: [orange]
  state: [have, has]
  acquire_verb: [buy]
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
        f"format: rulekit/project@1\nname: word-proj\npacks:\n  - {pack}\n",
        encoding="utf-8",
    )
    return proj


def test_suggest_word_placement_computes_analogue_intersection_and_partial(tmp_path: Path):
    project = load_project(_build_word_fixture(tmp_path))
    sug = suggest_word_placement(project, "pomelo", analogues=["apple", "orange"])

    assert sug["word"] == "pomelo"
    assert sug["senses"] == ["noun"]
    assert sug["inflections"]["plural"] == "pomelos"
    assert not sug["collision"]["exists_in_lexicon"]
    assert not sug["collision"]["quarantined"]

    by_cat = {item["category"]: item for item in sug["suggestions"]}
    assert "fruit" in by_cat and by_cat["fruit"]["recommended"] is True
    assert by_cat["fruit"]["analogue_ratio"] == 1.0
    assert "citrus" in by_cat and by_cat["citrus"]["recommended"] is False
    assert by_cat["citrus"]["analogue_hits"] == ["orange"]


def test_suggest_word_placement_warns_on_quarantine_and_homograph(tmp_path: Path):
    project = load_project(_build_word_fixture(tmp_path))

    q_sug = suggest_word_placement(project, "zarg", analogues=["apple"])
    assert q_sug["collision"]["quarantined"] is True
    assert any(w["code"] == "quarantined" for w in q_sug["collision"]["warnings"])

    h_sug = suggest_word_placement(project, "apple", senses=["verb"], analogues=["buy"])
    assert h_sug["collision"]["exists_in_lexicon"] is True
    assert any(w["code"] == "homograph" for w in h_sug["collision"]["warnings"])


def test_preview_word_addition_enables_solving_and_leaves_disk_untouched(tmp_path: Path):
    project = load_project(_build_word_fixture(tmp_path))
    question = "Maya has 4 pomelos. How many pomelos does Maya have?"

    # Declines before adding the word
    before = solve(question, project.registry)
    assert not before.answer.committed

    prev = preview_word_addition(
        project,
        "pomelo",
        senses=["noun"],
        plural="pomelos",
        categories=["fruit"],
        run_canary=False,
        specimen_count=2,
    )
    assert prev["ripple"]["ok"] is True
    assert prev["ripple"]["ready_to_save"] is True
    assert "pomelo" in prev["ripple"]["diff"]["added_words"]
    assert len(prev["overrides"]) == 2

    # Compile overrides into shadow project and verify the passage now solves cleanly
    sh = compile_shadow_project(project, prev["overrides"])
    assert sh.ok and sh.project is not None
    after = solve(question, sh.project.registry)
    assert after.answer.committed and after.answer.value == 4

    # Base registry still has no 'pomelo'
    assert "pomelo" not in project.registry.lexicon


def test_build_word_patch_generates_verb_inflections(tmp_path: Path):
    project = load_project(_build_word_fixture(tmp_path))
    patch = build_word_patch(
        project,
        "procure",
        senses=["verb"],
        categories=["acquire_verb"],
        verb_forms={"third": "procures", "past": "procured", "gerund": "procuring"},
    )
    sh = compile_shadow_project(project, patch["overrides"])
    assert sh.ok and sh.project is not None
    for form in ("procure", "procures", "procured", "procuring"):
        assert form in sh.project.registry.lexicon
    assert "acquire_verb" in sh.project.registry.word_categories["procure"]
