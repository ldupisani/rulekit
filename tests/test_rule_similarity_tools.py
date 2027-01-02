"""Unit and integration tests for rule similarity, alignment, motif mining,
capability symmetry matrices, behavioral overlap probing, and YAML template drafting.

All synthetic fixtures use isolated mini-packs with zero benchmark prose.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from ruamel.yaml import YAML

from rulekit.authoring import (
    align_reading_to_rules,
    align_rules,
    build_symmetry_matrix,
    compile_shadow_project,
    draft_shared_template_migration,
    draft_template_abstraction,
    find_consolidation_targets,
    find_rule_clusters,
    find_rule_motifs,
    find_similar_rules,
    probe_behavioral_overlap,
)
from rulekit.authoring.pattern_drafts import template_preview
from rulekit.data.project import Project, load_project
from rulekit.data.rule_templates import match_rule_against_template
from rulekit.data.schemas import RulesDoc
from rulekit.kernel.engine import solve

_CURATED_ROOT = Path(__file__).resolve().parents[1] / "projects" / "curated"


def _build_similarity_fixture(tmp_path: Path) -> Project:
    """Create a self-contained synthetic mini-pack exercising every similarity mechanism."""
    pack = tmp_path / "packs" / "simtest"
    (pack / "rules").mkdir(parents=True)
    (pack / "pack.yaml").write_text("format: rulekit/pack@1\nname: simtest\n", encoding="utf-8")
    (pack / "lexicon.yaml").write_text(
        """format: rulekit/lexicon@1
entries:
  how: {senses: [interrogative]}
  many: {senses: [quantifier]}
  much: {senses: [quantifier]}
  what: {senses: [interrogative]}
  if: {senses: [conjunction]}
  and: {senses: [conjunction]}
  does: {senses: [auxiliary]}
  did: {senses: [auxiliary]}
  is: {senses: [auxiliary, verb]}
  are: {senses: [auxiliary, verb]}
  the: {senses: [article]}
  in: {senses: [preposition]}
  per: {senses: [preposition]}
  at: {senses: [preposition]}
  of: {senses: [preposition]}
  total: {senses: [adjective, noun]}
  she: {senses: [pronoun]}
  he: {senses: [pronoun]}
  gain: {senses: [verb]}
  gains: {senses: [verb], verb: {lemma: gain, number: singular}}
  gained: {senses: [verb], verb: {lemma: gain}}
  earn: {senses: [verb]}
  earns: {senses: [verb], verb: {lemma: earn, number: singular}}
  earned: {senses: [verb], verb: {lemma: earn}}
  lose: {senses: [verb]}
  loses: {senses: [verb], verb: {lemma: lose, number: singular}}
  lost: {senses: [verb], verb: {lemma: lose}}
  spend: {senses: [verb]}
  spends: {senses: [verb], verb: {lemma: spend, number: singular}}
  spent: {senses: [verb], verb: {lemma: spend}}
  have: {senses: [verb]}
  has: {senses: [verb], verb: {lemma: have, number: singular}}
  had: {senses: [verb], verb: {lemma: have}}
  keep: {senses: [verb]}
  keeps: {senses: [verb], verb: {lemma: keep, number: singular}}
  kept: {senses: [verb], verb: {lemma: keep}}
  hold: {senses: [verb]}
  holds: {senses: [verb], verb: {lemma: hold, number: singular}}
  held: {senses: [verb], verb: {lemma: hold}}
  apple: {senses: [noun], plural: apples}
  pear: {senses: [noun], plural: pears}
  gram: {senses: [noun], plural: grams}
  liter: {senses: [noun], plural: liters}
  minute: {senses: [noun], plural: minutes}
  hour: {senses: [noun], plural: hours}
  box: {senses: [noun], plural: boxes}
  crate: {senses: [noun], plural: crates}
  rate: {senses: [noun], plural: rates}
""",
        encoding="utf-8",
    )
    (pack / "categories.yaml").write_text(
        """format: rulekit/categories@1
categories:
  change_verb: {parent: verb}
  inflow_verb: {parent: change_verb, polarity: 1, antonym: outflow_verb}
  outflow_verb: {parent: change_verb, polarity: -1, antonym: inflow_verb}
  mixed_change: {parent: change_verb}
  mixed_with_state: {parent: verb}
  state_verb: {parent: verb}
  item_noun: {parent: noun}
  fruit: {parent: item_noun}
  vessel: {parent: item_noun}
  measure_unit: {parent: noun}
  mass_measure: {parent: measure_unit, dimension: true}
  volume_measure: {parent: measure_unit, dimension: true}
  duration_measure: {parent: measure_unit, dimension: true}
members:
  inflow_verb: [gain, earn]
  outflow_verb: [lose, spend]
  mixed_change: [gain, lose]
  mixed_with_state: [gain, lose, have]
  state_verb: [have, keep, hold]
  fruit: [apple, pear]
  vessel: [box, crate]
  mass_measure: [gram]
  volume_measure: [liter]
  duration_measure: [minute, hour]
grammatical_roles:
  definite_article:
    kind: article
    forms: [the]
""",
        encoding="utf-8",
    )
    (pack / "numbers.yaml").write_text(
        "format: rulekit/numbers@1\nnumbers:\n  three: 3\n  four: 4\n  five: 5\n",
        encoding="utf-8",
    )

    # Rules file A: canonical rules, antonym twin, lit-to-cat drift, declared template,
    # subsumption pair, redundant rule, paraphrase sibling, dimension symmetry, asks
    (pack / "rules" / "core.yaml").write_text(
        """format: rulekit/rules@1
templates:
  holding-tmpl:
    parameters:
      description: ""
      verb_cat: state_verb
      item_cat: fruit
    rule:
      description: {parameter: description}
      match:
        sentence:
          - {slot: who, type: name}
          - {slot: v, cat: {parameter: verb_cat}}
          - {slot: amt, cat: {parameter: item_cat}, counted: true}
      consumes: [amt]
      emits:
        - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{v}"}
  ask-tmpl:
    parameters:
      item_cat: fruit
    rule:
      match:
        question:
          - {lit: how}
          - {lit: many}
          - {slot: item, cat: {parameter: item_cat}, number: plural, uncounted: true}
          - {lit: does}
          - {slot: who, type: name}
          - {lit: have}
      resolves:
        consumer: single-entity
        entity: "{who}"
        measure: "{item}"

variants:
  - id: sim/hold-fruit-tmpl
    template: holding-tmpl
    arguments: {description: "Template holding fruit", verb_cat: state_verb, item_cat: fruit}
  - id: sim/hold-vessel-tmpl
    template: holding-tmpl
    arguments: {description: "Template holding vessel", verb_cat: state_verb, item_cat: vessel}

ask_variants:
  - id: ask/sim-hold-fruit-tmpl
    template: ask-tmpl
    arguments: {item_cat: fruit}
  - id: ask/sim-hold-vessel-tmpl
    template: ask-tmpl
    arguments: {item_cat: vessel}

rules:
  # Antonym pair + LCA bridge (inflow_verb <-> outflow_verb under change_verb)
  - id: sim/inflow-change
    description: "Entity gains counted fruit."
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, cat: inflow_verb}
        - {slot: amt, cat: fruit, counted: true}
    consumes: [amt]
    emits:
      - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{v}"}

  - id: sim/outflow-change
    description: "Entity loses counted fruit."
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, cat: outflow_verb}
        - {slot: amt, cat: fruit, counted: true}
    consumes: [amt]
    emits:
      - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{v}"}

  # Duplicate redundant rule (exact same trigger & emission as sim/inflow-change)
  - id: sim/inflow-duplicate
    description: "Redundant duplicate of inflow-change."
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, cat: inflow_verb}
        - {slot: amt, cat: fruit, counted: true}
    consumes: [amt]
    emits:
      - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{v}"}

  # Literal-vs-category drift: uses hardcoded lit: gain instead of cat: inflow_verb
  - id: sim/lit-gain-fruit
    description: "Literal gain rule."
    match:
      sentence:
        - {slot: who, type: name}
        - {lit: gain}
        - {slot: amt, cat: fruit, counted: true}
    consumes: [amt]
    emits:
      - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt}

  # Role-to-lit & optional-gap subsumption pair
  - id: sim/rate-base
    description: "Base rate phrase with role definite_article."
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, cat: inflow_verb}
        - {slot: amt, cat: fruit, counted: true}
        - {lit: at}
        - {role: definite_article, consume_skipped: true}
        - {lit: rate}
        - {lit: per}
        - {slot: per, cat: duration_measure, uncounted: true}
    consumes: [amt]
    emits:
      - {fact: batch_evidence, kind: rate-flow, entity: "{who}", measure: "{amt}", container: "{per}", value: amt, position: "{amt.span_start}"}

  - id: sim/rate-extended
    description: "Extended rate phrase with optional location and lit 'the'."
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, cat: inflow_verb}
        - {slot: amt, cat: fruit, counted: true}
        - opt: [{lit: in}, {slot: box, cat: vessel, uncounted: true}]
        - {lit: at}
        - {lit: the, consume_skipped: true}
        - {lit: rate}
        - {lit: per}
        - {slot: per, cat: duration_measure, uncounted: true}
        - {lit: of}
        - {slot: extra, cat: vessel, uncounted: true}
    consumes: [amt]
    emits:
      - {fact: batch_evidence, kind: rate-flow, entity: "{who}", measure: "{amt}", container: "{per}", value: amt, position: "{amt.span_start}"}

  # Paraphrase sibling (very different syntax, same bespoke fact target rate-flow)
  - id: sim/rate-paraphrase
    description: "Paraphrase emitting rate-flow."
    match:
      sentence:
        - {lit: per}
        - {slot: per, cat: duration_measure, uncounted: true}
        - {slot: who, type: name}
        - {lit: gain}
        - {slot: amt, cat: fruit, counted: true}
    consumes: [amt]
    emits:
      - {fact: batch_evidence, kind: rate-flow, entity: "{who}", measure: "{amt}", container: "{per}", value: amt, position: "{amt.span_start}"}

  # Dimension symmetry: mass & volume covered, duration missing -> gap cell!
  - id: sim/dim-mass
    description: "Mass measure holding."
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, cat: state_verb}
        - {slot: amt, cat: mass_measure, counted: true}
        - {lit: of}
        - {slot: item, cat: fruit, uncounted: true}
    consumes: [amt]
    emits:
      - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt}

  - id: sim/dim-volume
    description: "Volume measure holding."
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, cat: state_verb}
        - {slot: amt, cat: volume_measure, counted: true}
        - {lit: of}
        - {slot: item, cat: fruit, uncounted: true}
    consumes: [amt]
    emits:
      - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt}

  # One-sided polarity construction (inflow_verb only, no outflow_verb twin)
  - id: sim/one-sided-inflow
    description: "One-sided inflow in vessel."
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, cat: inflow_verb}
        - {slot: amt, cat: fruit, counted: true}
        - {lit: in}
        - {slot: box, cat: vessel, uncounted: true}
    consumes: [amt]
    emits:
      - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt}

asks:
  - id: ask/sim-pronoun-past
    match:
      question:
        - {lit: how}
        - {lit: many}
        - {slot: item, cat: fruit, number: plural, uncounted: true}
        - {lit: did}
        - {slot: who, type: pronoun}
        - {slot: v, cat: inflow_verb, past_participle: true}
    resolves:
      consumer: single-entity
      entity: "{who}"
      measure: "{item}"

  - id: ask/sim-long-conditional
    match:
      question:
        - {lit: if}
        - {slot: who, type: name}
        - {slot: v1, cat: inflow_verb}
        - {slot: amt, cat: fruit, counted: true}
        - {lit: in}
        - {slot: box, cat: vessel, uncounted: true}
        - {lit: and}
        - {lit: how}
        - {lit: much}
        - {slot: dur, cat: duration_measure, uncounted: true}
        - {lit: does}
        - {slot: who2, type: name}
        - {slot: v2, cat: state_verb}
        - {lit: in}
        - {slot: box2, cat: vessel, uncounted: true}
    resolves:
      consumer: single-entity
      entity: "{who}"
      measure: "{dur}"
""",
        encoding="utf-8",
    )

    # Rules file B (cross-file!): bespoke single-rule batch_evidence matching canonical sim/inflow-change
    (pack / "rules" / "domain_b.yaml").write_text(
        """format: rulekit/rules@1
rules:
  - id: sim/bespoke-fruit-flow
    description: "Single-rule bespoke batch_evidence with identical syntax to canonical quantity rule."
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, cat: inflow_verb}
        - {slot: amt, cat: fruit, counted: true}
        - opt: [{lit: in}, {slot: box, cat: vessel, uncounted: true}]
    consumes: [amt]
    emits:
      - {fact: batch_evidence, kind: bespoke-solo-fruit, entity: "{who}", measure: "{amt}", value: amt, position: "{amt.span_start}"}
""",
        encoding="utf-8",
    )

    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "project.yaml").write_text(
        f"format: rulekit/project@1\nname: sim-proj\npacks:\n  - {pack}\n",
        encoding="utf-8",
    )
    (proj / "generation.yaml").write_text(
        "format: rulekit/generation@1\nnames: [Maya, Liam, Nora]\n",
        encoding="utf-8",
    )
    return load_project(proj)


def test_source_index_tracks_premise_and_ask_template_provenance(tmp_path: Path):
    proj = _build_similarity_fixture(tmp_path)
    rt = proj.source_index.rule_templates
    assert "sim/hold-fruit-tmpl" in rt
    assert "sim/hold-vessel-tmpl" in rt
    assert rt["sim/hold-fruit-tmpl"] == rt["sim/hold-vessel-tmpl"]
    assert rt["sim/hold-fruit-tmpl"].label == "holding-tmpl"

    assert "ask/sim-hold-fruit-tmpl" in rt
    assert "ask/sim-hold-vessel-tmpl" in rt
    assert rt["ask/sim-hold-fruit-tmpl"] == rt["ask/sim-hold-vessel-tmpl"]
    assert rt["ask/sim-hold-fruit-tmpl"].label == "ask-tmpl"


def test_align_rules_cell_kinds_antonyms_lca_lit_role_and_gaps(tmp_path: Path):
    proj = _build_similarity_fixture(tmp_path)

    # 1. Antonym + LCA bridge
    aln_ant = align_rules(proj, "sim/inflow-change", "sim/outflow-change")
    assert aln_ant["similarity"] >= 0.85
    assert aln_ant["same_semantic"] is True
    lca_cells = [c for c in aln_ant["cells"] if c["kind"] == "lca_bridge"]
    assert len(lca_cells) == 1
    assert lca_cells[0]["lca_category"] == "change_verb"
    assert lca_cells[0]["is_antonym_pair"] is True
    assert "antonym" in aln_ant["abstraction_hint"].lower()

    # 2. Literal-to-category upgrade
    aln_lit = align_rules(proj, "sim/inflow-change", "sim/lit-gain-fruit")
    lit_cells = [c for c in aln_lit["cells"] if c["kind"] == "lit_to_cat"]
    assert len(lit_cells) == 1
    assert lit_cells[0]["literal"] == "gain"
    assert lit_cells[0]["category"] == "inflow_verb"

    # 3. Role-to-literal + opt_gap + required gap (subsumption)
    aln_sub = align_rules(proj, "sim/rate-base", "sim/rate-extended")
    cell_kinds = {c["kind"] for c in aln_sub["cells"]}
    assert "role_to_lit" in cell_kinds
    assert "opt_gap" in cell_kinds
    assert "gap" in cell_kinds
    assert aln_sub["containment_a_in_b"] >= 0.90

    # 4. Declared template sibling detection
    aln_tmpl = align_rules(proj, "sim/hold-fruit-tmpl", "sim/hold-vessel-tmpl")
    assert aln_tmpl["declared_template_sibling"] is True
    assert aln_tmpl["template_name"] == "holding-tmpl"

    # 5. Error paths
    with pytest.raises(KeyError):
        align_rules(proj, "sim/inflow-change", "sim/does-not-exist")
    with pytest.raises(ValueError):
        align_rules(proj, "sim/inflow-change", "ask/sim-hold-fruit-tmpl")


def test_find_similar_rules_buckets_cross_file_and_template_filter(tmp_path: Path):
    proj = _build_similarity_fixture(tmp_path)

    # Check merge_template & cross_domain_twin & cross_file
    res = find_similar_rules(proj, "sim/inflow-change", min_similarity=0.65, include_declared_templates=False)
    by_id = {n["id"]: n for n in res["neighbors"]}
    assert by_id["sim/outflow-change"]["bucket"] == "merge_template"
    assert by_id["sim/bespoke-fruit-flow"]["bucket"] == "cross_domain_twin"
    assert by_id["sim/bespoke-fruit-flow"]["cross_file"] is True

    # Declared template siblings hidden by default, shown when opted in
    tmpl_hidden = find_similar_rules(proj, "sim/hold-fruit-tmpl", include_declared_templates=False)
    assert "sim/hold-vessel-tmpl" not in {n["id"] for n in tmpl_hidden["neighbors"]}
    tmpl_shown = find_similar_rules(proj, "sim/hold-fruit-tmpl", include_declared_templates=True)
    assert "sim/hold-vessel-tmpl" in {n["id"] for n in tmpl_shown["neighbors"]}

    # Paraphrase sibling & subsumption on sim/rate-base
    rate_res = find_similar_rules(proj, "sim/rate-base", min_similarity=0.65)
    rate_by_id = {n["id"]: n for n in rate_res["neighbors"]}
    assert "sim/rate-extended" in rate_by_id
    assert "sim/rate-paraphrase" in rate_by_id
    assert rate_by_id["sim/rate-paraphrase"]["bucket"] == "paraphrase_sibling"


def test_evidence_ranking_preserves_structural_scores_and_distinguishes_routes(tmp_path):
    project = _build_similarity_fixture(tmp_path)
    result = find_similar_rules(project, "sim/inflow-change", min_similarity=0.65)
    rows = {r["id"]: r for r in result["neighbors"]}
    assert rows["sim/inflow-duplicate"]["migration_rank"] == 1
    assert rows["sim/outflow-change"]["migration_rank"] == 2
    assert rows["sim/bespoke-fruit-flow"]["evidence_relation"] == "incompatible"
    groups = find_rule_clusters(project, min_similarity=0.65)["clusters"]
    ranks = [r["migration_rank"] for r in groups]
    assert ranks == sorted(ranks)


def test_evidence_alignment_follows_selected_ask_branches_and_support():
    project = load_project(_CURATED_ROOT)
    pair = align_rules(project, "ask/conditional-attribute-percentage", "ask/stated-nested-share")
    assert pair["migration_rank"] == 2
    assert "batch:subset-nested-attribute-share" in pair["shared_inputs"]
    assert "batch:subset-parent-share" in pair["shared_inputs"]
    assert not pair["evidence_only_a"] and not pair["evidence_only_b"]
    different = align_rules(project, "arithmetic/allocation-retained-remainder",
                            "arithmetic/retained-and-shared-remainder")
    assert different["evidence_relation"] == "incompatible"
    assert different["similarity"] > .9
    assert different["evidence_only_a"] and different["evidence_only_b"]


def test_find_rule_clusters_filters_and_pagination(tmp_path: Path):
    proj = _build_similarity_fixture(tmp_path)

    cl_hide = find_rule_clusters(proj, kind="premise", hide_declared_templates=True, min_similarity=0.75)
    assert cl_hide["total_clusters"] >= 1
    all_members_hide = {m["id"] for c in cl_hide["clusters"] for m in c["members"]}
    assert "sim/inflow-change" in all_members_hide
    assert 0 < cl_hide["pairs_in_clusters"] <= cl_hide["total_pairs_matched"]
    empty = find_rule_clusters(proj, query="unrelated-rule-query")
    assert empty["pairs_in_clusters"] == 0

    cl_cross = find_rule_clusters(proj, kind="premise", cross_file_only=True, min_similarity=0.75)
    assert cl_cross["total_clusters"] >= 1
    assert all(c["cross_file"] for c in cl_cross["clusters"])

    cl_asks_hidden = find_rule_clusters(proj, kind="ask", hide_declared_templates=True, min_similarity=0.75)
    cl_asks_shown = find_rule_clusters(proj, kind="ask", hide_declared_templates=False, min_similarity=0.75)
    assert cl_asks_shown["total_clusters"] > cl_asks_hidden["total_clusters"]


def test_find_rule_motifs_drift_and_long_conditional_asks(tmp_path: Path):
    proj = _build_similarity_fixture(tmp_path)
    res = find_rule_motifs(proj, kind="all", min_rules=2)

    # Recurring motif with literal anchor should be discovered (e.g. 'at' ... 'rate' 'per')
    assert any("rate" in m["pattern"] for m in res["motifs"])

    # Literal-vs-category drift catches content word 'gain' (inflow_verb), ignores closed-class 'in'/'of'
    drift_words = {d["word"]: d for d in res["literal_drift"]}
    assert "gain" in drift_words
    assert "inflow_verb" in drift_words["gain"]["existing_categories"]
    assert "in" not in drift_words
    assert "of" not in drift_words

    # Long/conditional ask flagged
    decomp_ids = {a["id"]: a for a in res["decomposition_asks"]}
    assert "ask/sim-long-conditional" in decomp_ids
    assert decomp_ids["ask/sim-long-conditional"]["has_embedded_condition"] is True


def test_build_symmetry_matrix_all_three_axes(tmp_path: Path):
    proj = _build_similarity_fixture(tmp_path)

    # 1. Dimension symmetry: mass & volume covered, duration gap!
    dim_m = build_symmetry_matrix(proj, axis="dimension")
    assert "mass_measure" in dim_m["columns"]
    assert "volume_measure" in dim_m["columns"]
    assert "duration_measure" in dim_m["columns"]
    assert len(dim_m["rows"]) >= 1
    row0 = dim_m["rows"][0]
    assert row0["cells"]["mass_measure"]["status"] == "covered"
    assert row0["cells"]["volume_measure"]["status"] == "covered"
    assert row0["cells"]["duration_measure"]["status"] == "gap"

    # 2. Polarity / antonym symmetry: one-sided gap ranked first
    pol_m = build_symmetry_matrix(proj, axis="polarity")
    assert pol_m["columns"] == ["positive", "negative"]
    assert any(r["gap_count"] == 1 for r in pol_m["rows"])
    assert any(r["gap_count"] == 0 for r in pol_m["rows"])
    assert pol_m["rows"][0]["gap_count"] == 1

    # 3. Ask paraphrase axes
    ask_m = build_symmetry_matrix(proj, axis="ask_axes")
    by_cons = {r["row_label"]: r for r in ask_m["rows"]}
    assert "single-entity" in by_cons
    cells = by_cons["single-entity"]["cells"]
    assert cells["named_actor"]["status"] == "covered"
    assert cells["pronoun_actor"]["status"] == "covered"
    assert cells["past_tense"]["status"] == "covered"
    assert cells["conditional"]["status"] == "covered"
    assert cells["contracted"]["status"] == "gap"


def test_find_consolidation_targets_detects_canonical_match(tmp_path: Path):
    proj = _build_similarity_fixture(tmp_path)
    res = find_consolidation_targets(proj, min_similarity=0.75)
    by_id = {t["rule_id"]: t for t in res["targets"]}
    assert "sim/bespoke-fruit-flow" in by_id
    target = by_id["sim/bespoke-fruit-flow"]
    assert target["batch_evidence_kind"] == "bespoke-solo-fruit"
    assert target["kind_rule_count"] == 1
    assert target["matches_canonical"] is True


def test_probe_behavioral_overlap_detects_redundancy_and_non_redundancy(tmp_path: Path):
    proj = _build_similarity_fixture(tmp_path)

    # Redundant duplicate rule should trigger redundancy_warning & list sim/inflow-change as co-firing
    dup = probe_behavioral_overlap(proj, "sim/inflow-duplicate", samples=2)
    assert dup["samples_generated"] == 2
    assert dup["redundancy_warning"] is True
    assert any(c["rule_id"] == "sim/inflow-change" for c in dup["co_firing"])

    # Unique rule sim/dim-mass should NOT trigger redundancy_warning
    uniq = probe_behavioral_overlap(proj, "sim/dim-mass", samples=2)
    assert uniq["samples_generated"] == 2
    assert uniq["redundancy_warning"] is False


def test_draft_template_abstraction_schema_valid_and_shadow_compiles(tmp_path: Path):
    proj = _build_similarity_fixture(tmp_path)

    # 1. Single-rule LCA unification strategy + valid YAML template
    draft_p = draft_template_abstraction(proj, ["sim/inflow-change", "sim/outflow-change"])
    assert draft_p["schema_valid"] is True
    assert draft_p["validation_error"] is None
    assert draft_p["strategy"] == "single_rule_unification"
    with pytest.raises(ValueError, match="distinct"):
        draft_template_abstraction(proj, ["sim/inflow-change"] * 2)
    parsed_p = YAML(typ="safe").load(draft_p["yaml"])
    RulesDoc.model_validate(parsed_p)

    # 2. Ask template draft uses ask_variants and validates cleanly
    draft_a = draft_template_abstraction(proj, ["ask/sim-hold-fruit-tmpl", "ask/sim-hold-vessel-tmpl"])
    assert draft_a["schema_valid"] is True
    parsed_a = YAML(typ="safe").load(draft_a["yaml"])
    assert "ask_variants" in parsed_a
    RulesDoc.model_validate(parsed_a)

    # 3. Shadow-compile the drafted premise template into an existing pack document
    domain_b = proj.packs[0].root / "rules" / "domain_b.yaml"
    # Give the drafted variants fresh IDs so they don't collide with existing rules in core.yaml
    fresh_yaml = draft_p["yaml"].replace("sim/inflow-change", "sim/draft-in").replace("sim/outflow-change", "sim/draft-out")
    shadow = compile_shadow_project(proj, {str(domain_b): fresh_yaml})
    assert shadow.ok is True, shadow.error


def test_quality_measures_expanded_structure_and_reusable_parameters(tmp_path):
    project = _build_similarity_fixture(tmp_path)
    ids = ["ask/sim-hold-fruit-tmpl", "ask/sim-hold-vessel-tmpl"]
    for draft in (draft_template_abstraction(project, ids), draft_shared_template_migration(project, ids)):
        quality = draft["quality"]
        assert 0 < quality["match"]["fraction"] < 1
        assert quality["resolves"]["fraction"] == 1
        assert quality["parameter_count"] == 1
        reuse, = quality["reusable_parameters"]
        assert reuse["parameter"] == "item_cat" and reuse["draft_paths"] == ["slot_3_token.cat"]
        assert quality["estimated_yaml_bytes_saved"] == quality["expanded_yaml_bytes"] - quality["draft_yaml_bytes"]
    assert quality["draft_yaml_bytes"] == len(draft["library_yaml"].encode()) + sum(
        len(p["yaml"].encode()) for p in draft["file_patches"]
    )


def test_shared_draft_reports_extra_matches_without_editing_the_selection(tmp_path):
    project = _build_similarity_fixture(tmp_path)
    ids = ["sim/inflow-change", "sim/outflow-change"]
    result = draft_shared_template_migration(project, ids)
    extras = {m["id"]: m for m in result["additional_matches"]}
    assert not extras.keys() & set(ids)
    assert extras["sim/inflow-duplicate"]["semantic_differences"] == {}
    assert "sim/bespoke-fruit-flow" not in extras
    assert [rid for p in result["file_patches"] for rid in p["rule_ids"]] == ids


def test_shared_draft_keeps_consumer_and_optional_fields_separate():
    project = load_project(_CURATED_ROOT)
    ids = ["ask/how-many-venue-can-accommodate", "ask/how-many-containers-can-hold",
           "ask/how-many-each-container-can-hold"]
    draft = draft_shared_template_migration(project, ids)
    assert draft["schema_valid"] and draft["expansion_matches"]
    template = YAML(typ="safe").load(draft["library_yaml"])["templates"][draft["template_name"]]
    resolves = template["rule"]["resolves"]
    assert resolves["consumer"] == "container-capacity"
    assert resolves["entity"] == "{container}"
    assert resolves["verb"]["omit_if_null"] and resolves["per_container"]["omit_if_null"]
    assert "resolves" not in template["parameters"]


def test_draft_keeps_shared_emissions_and_preserves_missing_false_and_null():
    def rule(name, **options):
        return {"id": name, "match": {"sentence": [{"slot": "who", "type": "name"}]},
                "emits": [{"fact": "relation", "subject": "{who}", "measure": None, **options},
                          {"fact": "quantity", "entity": "{who}", "value": 1}]}

    first = rule("example/one", factor=2, enabled=False)
    second = rule("example/two", factor=3)
    second["emits"].insert(1, {"fact": "atom", "entity": "{who}", "pred": "ready"})
    rules = RulesDoc.model_validate({"format": "rulekit/rules@1", "rules": [first, second]}).rules
    draft = template_preview(rules, "example")
    assert draft["schema_valid"] and draft["expansion_matches"]
    doc = RulesDoc.model_validate(YAML(typ="safe").load(draft["yaml"]))
    template = doc.templates["example"]
    relation, extra, quantity = template.rule["emits"]
    assert relation["measure"] is None and relation["subject"] == "{who}"
    assert "parameter" in relation["factor"] and relation["enabled"]["omit_if_null"]
    assert "parameter" in extra and quantity["fact"] == "quantity"
    assert doc.compiled_rules[0].emits[0].fields["enabled"] is False
    assert "enabled" not in doc.compiled_rules[1].emits[0].fields
    assert match_rule_against_template(rules[1], template) == doc.variants[1].arguments


def test_align_reading_to_rules_prefers_ordered_structural_match(tmp_path: Path):
    proj = _build_similarity_fixture(tmp_path)
    res = solve("Maya earns 4 grams of apples.", proj.registry)
    reading = res.premises[0]
    ranked = align_reading_to_rules(proj, reading, is_question=False, limit=5)
    assert ranked
    top_ids = [r["id"] for r in ranked[:2]]
    assert "sim/dim-mass" in top_ids
    assert all("skeleton" in r for r in ranked)


def test_curated_project_similarity_smoke():
    """Fast smoke check against projects/curated ensuring real-pack compatibility."""
    proj = load_project(_CURATED_ROOT)
    assert len(proj.source_index.rule_templates) > 500

    cl = find_rule_clusters(proj, kind="premise", hide_declared_templates=True, min_similarity=0.85, limit=5)
    assert cl["total_clusters"] > 0
    assert len(cl["clusters"]) <= 5

    mot = find_rule_motifs(proj, kind="all", min_rules=10, limit=5)
    assert mot["motifs"]
    assert mot["literal_drift"]

    sym = build_symmetry_matrix(proj, axis="polarity", limit=5)
    assert sym["rows"]

    con = find_consolidation_targets(proj, min_similarity=0.80, limit=5)
    assert con["total_targets"] > 0


@pytest.mark.parametrize(("ids", "fields"), [
    (["arithmetic/dated-transfer-audience", "arithmetic/dated-transfer-counts"],
     {"consumes", "emits", "match"}),
    (["ask/total-payments", "ask/total-repayments"], {"generation", "match"}),
    (["ask/scheduled-activity-duration-measured-period",
      "ask/scheduled-activity-duration-measured-period-hyphenated"], {"generation", "match"}),
    (["arithmetic/acquired-batch-classification", "arithmetic/reported-continuing-classification"],
     {"where", "generation_where_examples"}),
    (["arithmetic/transfer-prepositional", "arithmetic/transfer-ditransitive"], {"match"}),
])
def test_draft_expands_to_full_original_contracts(ids, fields):
    project = load_project(_CURATED_ROOT)
    draft = draft_template_abstraction(project, ids)
    assert draft["schema_valid"], draft["validation_error"]
    assert draft["expansion_matches"], draft["expansion_differences"]
    assert fields <= set(draft["variant_fields"])
    doc = RulesDoc.model_validate(YAML(typ="safe").load(draft["yaml"]))
    expanded = [*doc.compiled_rules, *doc.compiled_asks]
    assert [rule.id for rule in expanded] == ids
    original = {r.id: r for r in (*project.registry.rules, *project.registry.asks) if r.id in ids}
    for rule in expanded:
        assert rule.model_dump(warnings=False) == original[rule.id].model_dump(warnings=False)


def test_parent_expansion_and_differing_guards_are_visible_even_at_high_similarity():
    project = load_project(_CURATED_ROOT)
    ids = ["ask/total-payments", "ask/total-repayments"]
    alignment = align_rules(project, *ids)
    assert alignment["same_semantic"]
    assert "generation" in alignment["contract_differences"]
    assert alignment["lca_bridges"][0]["additional_member_count"] > 0
    assert draft_template_abstraction(project, ids)["strategy"] == "yaml_template"
    assert "where" in align_rules(
        project, "arithmetic/acquired-batch-classification", "arithmetic/reported-continuing-classification",
    )["contract_differences"]


def test_probe_preserves_context_and_detects_loss_of_downstream_answers():
    project = load_project(_CURATED_ROOT)
    dated = probe_behavioral_overlap(project, "arithmetic/dated-transfer-counts", samples=1)
    assert dated["status"] == "changed"
    assert not dated["redundancy_warning"]
    assert {"Quantity.time", "provenance.attribution"} <= set(dated["specimens"][0]["changes"])
    assert "provenance.attribution.recipient_count" in dated["specimens"][0]["changes"]
    checks = dated["answer_checks"]
    assert any(c["before"] is not None and c["after"] is None and c["status"] == "changed" for c in checks)
    assert any(c["before"] is None and c["after"] is None and c["status"] == "preserved" for c in checks)

    for rid in ("ask/total-repayments", "arithmetic/acquired-batch-classification"):
        probe = probe_behavioral_overlap(project, rid, samples=1)
        assert probe["samples_compared"] == 1
        specimen = probe["specimens"][0]
        assert specimen["status"] == "changed"
        assert ". " in specimen["text"]
        if probe["kind"] == "ask":
            assert specimen["before"] is not None and specimen["after"] is None


def test_probe_inconclusive_when_generation_or_coverage_is_unavailable(tmp_path, monkeypatch):
    from rulekit.generation.sample import GenerationError

    project = _build_similarity_fixture(tmp_path)
    (project.root / "ask-coverage.yaml").write_text("bad: [", encoding="utf-8")
    error = probe_behavioral_overlap(project, "sim/inflow-duplicate", samples=1)
    assert error["coverage_error"]
    assert error["status"] == "inconclusive"
    assert not error["redundancy_warning"]

    (project.root / "ask-coverage.yaml").write_text(
        "format: rulekit/ask-coverage@1\ntargets: {}\nunverified: {}\n", encoding="utf-8",
    )

    def unavailable(*args, **kwargs):
        raise GenerationError("No clean specimens")

    monkeypatch.setattr("rulekit.authoring.similarity.generate_specimen", unavailable)
    failed = probe_behavioral_overlap(project, "sim/inflow-change", samples=2)
    assert not failed["coverage_error"]
    assert failed["samples_generated"] == failed["samples_compared"] == 0
    assert failed["status"] == "inconclusive" and not failed["redundancy_warning"]
    assert all(row["error"] == "No clean specimens" for row in failed["specimens"])


def test_evidence_changes_compare_whole_facts_and_multiplicity():
    from dataclasses import replace

    from rulekit.authoring.pattern_probes import evidence_changes
    from rulekit.kernel.model import Provenance, Quantity

    first = Quantity(Provenance("one", 0), "actor", "unit", 1, time="earlier")
    second = replace(first, time="later", value=2)
    other_source = replace(first, provenance=Provenance("two", 0, decision_seq=7))
    assert not evidence_changes([first, second], [second, other_source])
    assert evidence_changes([first, first], [first])
    assert evidence_changes([first], [first, second])
    swapped = [replace(first, value=2), replace(second, value=1)]
    assert evidence_changes([first, second], swapped) == ["fact associations"]


def test_polarity_requires_a_pair_covering_the_whole_gate(tmp_path):
    from rulekit.authoring.similarity import _SimilarityIndex, _bidirectional_gates

    index = _SimilarityIndex(_build_similarity_fixture(tmp_path))
    pair = ("inflow_verb", "outflow_verb")
    gates = _bidirectional_gates(index, [pair])
    assert gates["mixed_change"] == pair
    assert "mixed_with_state" not in gates
    assert "inflow_verb" not in gates


def test_symmetry_includes_auxiliary_gates_and_polarity_query_by_ask_id():
    project = load_project(_CURATED_ROOT)
    rows = build_symmetry_matrix(project, axis="ask_axes", query="liability-remainder")["rows"]
    cells = next(r["cells"] for r in rows if r["row_label"] == "liability-remainder")
    for key, rid in [("past_tense", "ask/credit-used"), ("present_tense", "ask/credit-limit")]:
        assert any(r["id"] == rid and r["signals"] for r in cells[key]["rules"])
    rows = build_symmetry_matrix(project, axis="polarity", query="partition-class-difference")["rows"]
    row, = rows
    assert row["covered_count"] == 2 and row["gap_count"] == 0
    assert row["cells"]["positive"]["category"] == "more_dir"
    assert row["cells"]["negative"]["category"] == "less_dir"
    for pole in ("positive", "negative"):
        assert any(r["id"] == "ask/partition-class-difference" for r in row["cells"][pole]["rules"])


def test_consolidation_pages_and_declared_reach():
    project = load_project(_CURATED_ROOT)
    first = find_consolidation_targets(project, limit=1)
    second = find_consolidation_targets(project, offset=first["next_offset"], limit=1)
    assert first["targets"] + second["targets"] == find_consolidation_targets(project, limit=2)["targets"]
    dated = find_consolidation_targets(project, query="dated-transfer-audience")
    target = next(t for t in dated["targets"] if t["rule_id"] == "arithmetic/dated-transfer-audience")
    assert "ask/stated-transfer-recipient-count" in target["declared_asks"]
    assert "potential_asks" in target
    assert "evidence_routes" in target


def test_triage_distinguishes_declared_examples_from_consumer_metadata():
    from rulekit.authoring import triage_passage

    result = triage_passage(
        load_project(_CURATED_ROOT),
        "Nora sold pens to 8 teachers in March. How many teachers did Nora sell pens to in March?",
        expected_value=8,
    )
    assert result["expected_match"]
    assert any(result["matched_ask"] in f["declared_asks"] for f in result["emitted_facts"])
    assert not result["dead_facts"]


def test_runtime_vs_generation_contract_differences_and_hint_preservation():
    project = load_project(_CURATED_ROOT)
    aln = align_rules(project, "ask/total-payments", "ask/total-repayments")
    assert aln["declared_template_sibling"] and "payment-observation" in aln["abstraction_hint"]
    assert aln["generation_differences"] == ["generation"]
    assert aln["runtime_contract_differences"] == []
    assert "generation" in aln["contract_differences"]
    # Match-level LCA bridge hint is preserved rather than overwritten by field differences
    assert "compare the two category gates" in aln["abstraction_hint"].lower()
    assert "generation metadata differs" in aln["abstraction_hint"].lower()


def test_payment_draft_flags_unselected_credit_role_and_distinguishes_scope():
    project = load_project(_CURATED_ROOT)
    ids = ["ask/stated-dated-payment", "ask/stated-dated-repayment",
           "ask/stated-dated-payment-unit", "ask/stated-dated-repayment-unit",
           "ask/total-payments", "ask/total-repayments"]
    draft = draft_shared_template_migration(project, ids)
    credit = next(m for m in draft["additional_matches"] if m["id"] == "ask/credit-used")
    assert credit["resolves"]["role"] == "draw"
    assert all("role" in credit["semantic_differences"][rid] for rid in ids)
    assert all(credit["id"] not in patch["rule_ids"] for patch in draft["file_patches"])
    assert align_rules(project, ids[0], ids[-2])["evidence_relation"] == "related"


def test_draft_factors_common_prefix_and_suffix_on_unequal_lengths(tmp_path: Path):
    proj = _build_similarity_fixture(tmp_path)
    # sim/inflow-change (3 tokens) vs sim/one-sided-inflow (5 tokens) share leading 3-token prefix
    draft = draft_template_abstraction(proj, ["sim/inflow-change", "sim/one-sided-inflow"])
    assert draft["schema_valid"] is True
    assert draft["expansion_matches"] is True
    parsed = YAML(typ="safe").load(draft["yaml"])
    tmpl = next(iter(parsed["templates"].values()))
    assert "match_tail" in tmpl["parameters"]
    assert "match_tokens" not in tmpl["parameters"]
    assert len(tmpl["rule"]["match"]["sentence"]) == 4  # 3 shared prefix tokens + {parameter: match_tail}

    # Verify middle splice on curated unequal-arity pair (shared prefix AND shared suffix)
    curated = load_project(_CURATED_ROOT)
    logic_draft = draft_template_abstraction(
        curated,
        ["logic/activity-all-weekday", "logic/activity-all-frequency-weekday"],
    )
    assert logic_draft["schema_valid"] is True
    assert logic_draft["expansion_matches"] is True
    logic_parsed = YAML(typ="safe").load(logic_draft["yaml"])
    logic_tmpl = next(iter(logic_parsed["templates"].values()))
    assert "match_middle" in logic_tmpl["parameters"]
    assert "match_tokens" not in logic_tmpl["parameters"]


def test_coverage_checks_surface_shared_source_from_ask_coverage(tmp_path: Path):
    proj = _build_similarity_fixture(tmp_path)
    (proj.root / "ask-coverage.yaml").write_text(
        """format: rulekit/ask-coverage@1
targets:
  direct:
    sim/inflow-duplicate:
      - ask: ask/sim-hold-fruit-tmpl
        premise: "Maya gains 4 apples."
        question: "How many apples does Maya have?"
        expect: 4
        evidence: fact
        verification: example
        shared_source: sim/inflow-change
unverified: {}
""",
        encoding="utf-8",
    )
    probe = probe_behavioral_overlap(proj, "sim/inflow-duplicate", samples=1)
    assert probe["answer_checks"]
    assert probe["answer_checks"][0]["shared_source"] == "sim/inflow-change"
