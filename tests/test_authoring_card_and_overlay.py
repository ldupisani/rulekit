"""Tests for Curated Authoring Palette, Unified Word Card, and Overlay Pack Scaffold + CLI."""

from __future__ import annotations

from pathlib import Path

from rulekit.authoring.overlay import (
    check_overlay_promotion,
    preview_overlay_pack,
    scaffold_overlay_pack,
)
from rulekit.authoring.palette import classify_authoring_palette, list_authoring_palette
from rulekit.authoring.word_card import build_word_card, preview_word_card_edits
from rulekit.cli import main as cli_main
from rulekit.data.project import load_project


def _build_card_fixture(tmp_path: Path) -> Path:
    pack = tmp_path / "packs" / "base"
    (pack / "lexicon").mkdir(parents=True)
    (pack / "categories").mkdir(parents=True)
    (pack / "pack.yaml").write_text("format: rulekit/pack@1\nname: base\n", encoding="utf-8")
    (pack / "lexicon" / "core.yaml").write_text(
        """format: rulekit/lexicon@1
entries:
  how: {senses: [interrogative]}
  many: {senses: [quantifier]}
  does: {senses: [auxiliary]}
  have: {senses: [verb]}
  has: {senses: [verb]}
  apple: {senses: [noun], plural: apples}
  pear: {senses: [noun], plural: pears}
  box: {senses: [noun], plural: boxes}
""",
        encoding="utf-8",
    )
    (pack / "categories" / "food.yaml").write_text(
        """format: rulekit/categories@1
categories:
  edible: {parent: noun, authoring_tier: entry}
  fruit: {parent: edible, authoring_tier: entry}
  surface_helper: {parent: noun, authoring_tier: internal}
members:
  fruit: [apple, pear]
  surface_helper: [apple]
""",
        encoding="utf-8",
    )
    (pack / "categories" / "extra.yaml").write_text(
        """format: rulekit/categories@1
categories:
  snack: {parent: noun, authoring_tier: entry}
  container: {parent: noun, authoring_tier: entry}
  state: {parent: verb, authoring_tier: entry}
members:
  snack: [apple]
  container: [box]
  state: [have, has]
""",
        encoding="utf-8",
    )
    (pack / "numbers.yaml").write_text("format: rulekit/numbers@1\nnumbers:\n  four: 4\n", encoding="utf-8")
    (pack / "rules.yaml").write_text(
        """format: rulekit/rules@1
rules:
  - id: base/holding
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, cat: state}
        - {slot: amt, cat: fruit, counted: true}
    consumes: [amt]
    emits:
      - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{v}"}
asks:
  - id: ask/base-holding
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
        f"format: rulekit/project@1\nname: base-proj\npacks:\n  - {pack}\n",
        encoding="utf-8",
    )
    return proj


def test_authoring_palette_respects_explicit_tier_and_filters(tmp_path: Path):
    project = load_project(_build_card_fixture(tmp_path))
    tiers = classify_authoring_palette(project)
    assert tiers["fruit"] == "entry"
    assert tiers["surface_helper"] == "internal"

    entry_list = list_authoring_palette(project, tier="entry", root_sense="noun")
    entry_names = {row["category"] for row in entry_list["items"]}
    assert "fruit" in entry_names
    assert "surface_helper" not in entry_names
    assert "state" not in entry_names  # filtered out by root_sense="noun"

    internal_list = list_authoring_palette(project, tier="internal", query="helper")
    assert [row["category"] for row in internal_list["items"]] == ["surface_helper"]


def test_word_card_aggregates_cross_file_footprint_and_previews_edits(tmp_path: Path):
    project = load_project(_build_card_fixture(tmp_path))
    card = build_word_card(project, "apple")

    assert card["exists"] is True
    assert card["morphology"]["plural"] == "apples"
    assert set(card["direct_categories"]) == {"fruit", "snack", "surface_helper"}
    assert "edible" in card["inherited_categories"]
    # Direct categories span TWO distinct YAML files (food.yaml and extra.yaml)
    assert len(card["categories_by_file"]) == 2
    assert card["rule_exposure"]["focused_count"] >= 1

    # Stage removing 'snack' and adding 'container' across files via shadow preview
    preview = preview_word_card_edits(
        project,
        "apple",
        add_categories=["container"],
        remove_categories=["snack"],
        run_canary=False,
    )
    assert preview["ripple"]["ok"] is True
    changes = {c["category"]: c for c in preview["ripple"]["diff"]["category_changes"]}
    assert "apple" in changes["container"]["added_members"]
    assert "apple" in changes["snack"]["removed_members"]
    # Disk untouched
    assert "snack" in project.registry.word_categories["apple"]


def test_overlay_pack_scaffold_and_promotion_check_via_cli(tmp_path: Path, capsys):
    proj_root = _build_card_fixture(tmp_path)
    project = load_project(proj_root)

    # Preview read-only
    spec = preview_overlay_pack("warehouse-ops", requires=["base"])
    assert set(spec["files"].keys()) == {"pack.yaml", "lexicon.yaml", "categories.yaml", "rules.yaml"}
    assert "warehouse-ops" in spec["project_yaml_snippet"]

    # Scaffold via CLI
    dest = tmp_path / "packs"
    rc = cli_main(["pack", "init", "warehouse-ops", "--requires", "base", "--dest", str(dest)])
    assert rc == 0
    overlay_dir = dest / "warehouse-ops"
    assert (overlay_dir / "pack.yaml").is_file()

    # Add one domain word + category membership to the overlay pack
    (overlay_dir / "lexicon.yaml").write_text(
        "format: rulekit/lexicon@1\nentries:\n  pallet: {senses: [noun], plural: pallets}\n",
        encoding="utf-8",
    )
    (overlay_dir / "categories.yaml").write_text(
        "format: rulekit/categories@1\ncategories: {}\nmembers:\n  fruit: [pallet]\n",
        encoding="utf-8",
    )

    # Direct promotion check
    report = check_overlay_promotion(overlay_dir, project)
    assert report["ready_for_promotion"] is True
    assert report["summary"]["words"] == 1

    # CLI check-promote returns 0
    rc2 = cli_main(["--project", str(proj_root), "pack", "check-promote", str(overlay_dir), "--json"])
    assert rc2 == 0
    out = capsys.readouterr().out
    assert "warehouse-ops" in out

    # Duplicate scaffold without --force fails cleanly
    rc3 = cli_main(["pack", "init", "warehouse-ops", "--requires", "base", "--dest", str(dest)])
    assert rc3 == 2

    # Direct helper with force=True succeeds
    sc = scaffold_overlay_pack("warehouse-ops", dest, requires=["base"], force=True)
    assert Path(sc["pack_dir"]).is_dir()
