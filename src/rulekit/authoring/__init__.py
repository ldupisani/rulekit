"""Guided pack authoring helpers shared by the Designer API and MCP server.

All preview, triage, palette, word-card, and ripple helpers are strictly
read-only against on-disk packs and the live Registry; draft edits are compiled
into isolated in-memory shadow projects before anything is written.
"""

from __future__ import annotations

from .overlay import check_overlay_promotion, preview_overlay_pack, scaffold_overlay_pack
from .palette import classify_authoring_palette, list_authoring_palette
from .ripple import preview_dry_run_ripple
from .shadow import ShadowCompileResult, compile_shadow_project, editable_pack_docs, resolve_editable_pack_path
from .similarity import (
    RuleKind,
    SimilarityBucket,
    SymmetryAxis,
    align_reading_to_rules,
    align_rules,
    build_symmetry_matrix,
    draft_template_abstraction,
    find_consolidation_targets,
    find_rule_clusters,
    find_rule_motifs,
    find_similar_rules,
    probe_behavioral_overlap,
)
from .triage import triage_passage
from .word_assist import build_word_patch, preview_word_addition, suggest_word_placement
from .word_card import build_word_card, preview_word_card_edits

__all__ = [
    "RuleKind",
    "ShadowCompileResult",
    "SimilarityBucket",
    "SymmetryAxis",
    "align_reading_to_rules",
    "align_rules",
    "build_symmetry_matrix",
    "build_word_card",
    "build_word_patch",
    "check_overlay_promotion",
    "classify_authoring_palette",
    "compile_shadow_project",
    "draft_template_abstraction",
    "editable_pack_docs",
    "find_consolidation_targets",
    "find_rule_clusters",
    "find_rule_motifs",
    "find_similar_rules",
    "list_authoring_palette",
    "preview_dry_run_ripple",
    "preview_overlay_pack",
    "preview_word_addition",
    "preview_word_card_edits",
    "probe_behavioral_overlap",
    "resolve_editable_pack_path",
    "scaffold_overlay_pack",
    "suggest_word_placement",
    "triage_passage",
]
