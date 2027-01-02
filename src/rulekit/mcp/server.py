"""Zero-dependency MCP (Model Context Protocol) stdio server for RuleKit Generate.

Exposes RuleKit's deterministic rule explorer, generation, hypotheses, retests,
and append-only reviews over JSON-RPC 2.0 stdio.

Architectural boundaries enforced here:
- Uses the exact same ``GenerationWorkbench`` service and ordinary runtime
  round-trip as the Designer UI.
- Scoped strictly to one configured project directory; never exposes corpus
  datasets, benchmark splits, or arbitrary filesystem paths.
- Reviews remain append-only authoring evidence; they never become runtime
  facts or silently modify YAML packs.
- Never writes non-protocol output to stdout.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Literal, TextIO

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..authoring import (
    RuleKind,
    SymmetryAxis,
    align_rules,
    build_symmetry_matrix,
    build_word_card,
    check_draft_yaml,
    draft_shared_template_migration,
    draft_template_abstraction,
    find_consolidation_targets,
    find_rule_clusters,
    find_rule_motifs,
    find_similar_rules,
    list_authoring_palette,
    list_template_catalog,
    preview_dry_run_ripple,
    preview_overlay_pack,
    preview_word_addition,
    probe_behavioral_overlap,
    suggest_word_placement,
    triage_passage,
)
from ..generation.candidate import (
    AskScenarioMode,
    GenerationMode,
    GenerationObjective,
    LexicalRelaxation,
)
from ..generation.review_workflow import ReviewWorkflowConflict, UpdatedEvidenceBody
from ..generation.reviews import (
    HypothesisRecord,
    InterpretationJudgment,
    NaturalnessJudgment,
    ResultJudgment,
    ReviewDefect,
    ReviewRecord,
)
from ..generation.analysis_diagnostics import (
    diagnose_near_misses,
    perturb_sentence,
)
from ..generation.representations import (
    MatrixScope,
    MatrixTable,
    build_compatibility_matrix,
    build_rule_blueprint,
    build_sense_prism,
    map_sentence_to_blueprint,
)
from ..generation.rule_explorer import (
    ExploreMode,
    ExploreRoute,
    ExploreRuleKind,
    ExploreUseInput,
    ExploreWordView,
    GraphEdgeFamily,
)
from ..generation.sample import GenerationError
from ..generation.workbench import GenerationWorkbench

SERVER_NAME = "rulekit-generation"
SERVER_VERSION = "0.1.0"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2025-03-26"

SERVER_INSTRUCTIONS = (
    "RuleKit authoring workbench. Use the explore tools to browse category "
    "relationships, inspect individual pattern/ask rules, traverse bounded "
    "word-category-rule graphs, find candidate uses of a word across loaded rules, and "
    "verify a selected position through the ordinary reader. Generate seeded premise "
    "candidates or ask scenarios, inspect ordinary-runtime matcher bindings, "
    "facts, collisions, deficiencies, and solver answers, and record "
    "append-only reviews. Reviews are authoring evidence only: they never "
    "modify YAML packs, never supply runtime premises, and corpus datasets "
    "are not accessible through this server."
)


# -- Pydantic tool input schemas ---------------------------------------------


class _EmptyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _ListRulesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    supported_only: bool = Field(
        default=False,
        description="Return only rules currently supported by the premise generator.",
    )
    include_safety: bool = Field(
        default=True,
        description="Include safety-boundary rules in the response.",
    )
    limit: int | None = Field(
        default=100,
        ge=1,
        le=2000,
        description="Maximum number of premise rules to return (null for all).",
    )
    offset: int = Field(default=0, ge=0, description="Pagination offset.")


class _ListAsksInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_evidence: bool = Field(
        default=True,
        description="Attach per-ask review group counts and aggregate summary.",
    )
    supported_only: bool = Field(
        default=False,
        description="Return only asks supported by the ask generator.",
    )
    limit: int | None = Field(
        default=100,
        ge=1,
        le=2000,
        description="Maximum number of asks to return (null for all).",
    )
    offset: int = Field(default=0, ge=0, description="Pagination offset.")


class _ExplorationStatusInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    view: Literal["summary", "workbench", "full"] = Field(
        default="summary",
        description=(
            "'summary' returns compact coverage counts, objectives, filters, "
            "and a sample of unreviewed supported rules; 'workbench' and 'full' "
            "return full per-rule and filler details."
        ),
    )


class _ExploreSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: ExploreMode = Field(
        description="Look up category names ('category'), word and literal spellings ('word'), or rule/ask ids ('rule').",
    )
    query: str = Field(default="", max_length=256, description="Search text for up to 16 suggestions.")


class _ExplorePageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=10, ge=1, le=50, description="Maximum number of results per page.")
    offset: int = Field(default=0, ge=0, description="Use next_offset from the preceding page.")


class _ExploreCategoryInput(_ExplorePageInput):
    name: str = Field(min_length=1, max_length=256, description="Category name, such as component_measure.")
    section: Literal["relationships", "members", "co_uses", "rules"] = Field(
        default="relationships",
        description=(
            "Page through declared relationships, member surfaces, categories referenced together, "
            "or rules and their specific references to the category."
        ),
    )
    related: str | None = Field(
        default=None, min_length=1, max_length=256,
        description="For the rules section, require a reference to this second category in each rule.",
    )


class _ExploreWordInput(_ExplorePageInput):
    word: str = Field(min_length=1, max_length=256, description="Written word or lexical phrase, such as grams.")
    include_forms: bool = Field(default=False, description="Include declared inflections within the same sense.")
    kind: ExploreRuleKind = Field(default="all", description="Limit results to pattern rules or asks.")
    route: ExploreRoute = Field(default="all", description="Limit results to a kind of lexical use or condition.")
    view: ExploreWordView | None = Field(
        default=None,
        description=(
            "focused returns confirmed positions and specific lexical matches; broad returns open slots "
            "and spans; conditions returns lookaheads, exclusions, and condition references. all returns "
            "every group. Defaults to focused when no route is selected."
        ),
    )
    reference_year: int | None = Field(
        default=None, ge=1, le=9999,
        description="Use the same reference year as explore_verify_use to retrieve saved trace evidence.",
    )
    include_memberships: bool = Field(
        default=False,
        description="Include every category path for each lexical form. Positions always include their relevant paths.",
    )


class _ExploreRuleInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(min_length=1, max_length=256, description="Pattern or ask rule id.")


class _ExploreGraphInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    root_kind: ExploreMode = Field(description="Root node kind: 'category', 'word', or 'rule'.")
    root_id: str = Field(min_length=1, max_length=256, description="Category name, word/literal, or rule id.")
    depth: int = Field(default=1, ge=1, le=2, description="Neighborhood hop depth (1 or 2).")
    include_forms: bool = Field(default=False, description="For word roots, include inflected forms.")
    rule_kind: ExploreRuleKind = Field(default="all", description="Limit rule nodes to 'all', 'pattern', or 'ask'.")
    word_view: ExploreWordView = Field(
        default="focused",
        description="Word evidence filter: 'focused' (default), 'broad', 'conditions', or 'all'.",
    )
    route: ExploreRoute = Field(default="all", description="Optional match route filter for word roots.")
    edge_families: list[GraphEdgeFamily] | None = Field(
        default=None,
        max_length=16,
        description=(
            "Optional subset of edge families (membership, taxonomy, semantic_roles, contrast, "
            "compatibility, rule_focused, rule_broad, rule_conditions, co_use). Defaults to "
            "membership, taxonomy, semantic_roles, contrast, rule_focused, and rule_conditions."
        ),
    )
    reference_year: int | None = Field(
        default=None, ge=1, le=9999,
        description="Use the same reference year as explore_verify_use to include confirmed edge overlays.",
    )
    max_nodes: int = Field(default=50, ge=10, le=200, description="Hard node cap for the returned subgraph.")
    max_edges: int = Field(default=120, ge=10, le=400, description="Hard edge cap for the returned subgraph.")
    bucket_limit: int = Field(
        default=10, ge=3, le=50,
        description="Maximum items per hub bucket before emitting an expandable overflow descriptor.",
    )
    expand_bucket: str | None = Field(
        default=None, max_length=128,
        description="Optional overflow bucket name from a prior explore_graph response to page through.",
    )
    offset: int = Field(default=0, ge=0, description="Pagination offset when expanding an overflow bucket.")


class _GenerateCandidateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str | None = Field(
        default=None,
        max_length=256,
        description="Target premise rule id; omit to select automatically via objective.",
    )
    filler_identity: str | None = Field(
        default=None,
        max_length=256,
        description="Optional lexicon filler identity to probe (strict mode only).",
    )
    seed: int | None = Field(
        default=None,
        description="Optional deterministic integer seed; random if omitted.",
    )
    generation_mode: GenerationMode = Field(
        default="strict",
        description="Generation mode: 'strict', 'lexical_boundary', or 'safety_boundary'.",
    )
    objective: GenerationObjective = Field(
        default="least_attempted_rule",
        description="Exploration target selection objective (strict mode).",
    )
    filters: list[str] = Field(
        default_factory=list,
        max_length=64,
        description="Optional structural/phenomenon filter tags (strict mode).",
    )


class _GenerateAskInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ask_id: str | None = Field(
        default=None,
        max_length=256,
        description="Target ask id; omit to select an available ask automatically.",
    )
    ask_form: str | None = Field(default=None, min_length=1, max_length=256,
                                 description="Exact form ID from the selected ask's forms.")
    seed: int | None = Field(
        default=None,
        description="Optional deterministic integer seed; random if omitted.",
    )
    interpretation: str | None = Field(
        default=None, min_length=1, max_length=128,
        description="Explicit interpretation ID for a selected ambiguous ask. Omit to request clarification.",
    )
    scenario_mode: AskScenarioMode = Field(
        default="ask_only",
        description=(
            "Scenario mode: 'ask_only', 'answerable', 'missing_evidence', "
            "or 'validated_premises'."
        ),
    )
    reference_year: int | None = Field(
        default=None,
        ge=1,
        le=9999,
        description="Optional explicit calendar year for deictic temporal asks.",
    )
    locked_bindings: dict[str, str] = Field(
        default_factory=dict,
        max_length=64,
        description="Optional map of slot name -> surface text to lock.",
    )


class _FromReadingInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_units: list[int] = Field(default_factory=list, max_length=512)
    context_before: list[str] = Field(default_factory=list, max_length=8)
    context_after: list[str] = Field(default_factory=list, max_length=8)
    sentence: str = Field(
        min_length=1,
        max_length=2000,
        description="Authored or observed sentence to inspect as a reviewable candidate.",
    )
    rule_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=256,
        description="Optional matched premise rule id; omit for targetless sentence review.",
    )


class _RetestCandidateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(min_length=1, max_length=256)
    target_units: list[int] = Field(default_factory=list, max_length=512)
    sentence: str = Field(min_length=1, max_length=2000)
    seed: int
    requested_bindings: dict[str, str] = Field(default_factory=dict)
    attempts: int = Field(default=1, ge=1, le=64)
    origin: Literal["generated", "reading"] = "generated"
    generation_mode: GenerationMode = "strict"
    lexical_relaxations: list[LexicalRelaxation] = Field(
        default_factory=list, max_length=16
    )
    context_before: list[str] = Field(default_factory=list, max_length=8)
    context_after: list[str] = Field(default_factory=list, max_length=8)


class _MinimalPairInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(min_length=1, max_length=256)
    base_seed: int
    original_bindings: dict[str, str] = Field(max_length=64)
    reroll_slot: str = Field(
        min_length=1,
        max_length=128,
        description="Single slot name to reroll while locking all other bindings.",
    )


class _DeriveHypothesesInput(_RetestCandidateInput):
    verdict: Literal["valid", "invalid", "unclear"]
    defects: list[ReviewDefect] = Field(min_length=1, max_length=16)


class _RecordReviewInput(BaseModel):
    """Record a review either from a generated candidate payload or a raw ReviewRecord."""

    model_config = ConfigDict(extra="forbid")

    candidate: dict[str, Any] | None = Field(
        default=None,
        description=(
            "Candidate JSON returned by generation_generate_candidate, "
            "generation_generate_ask, generation_from_reading, "
            "generation_retest_candidate, or generation_minimal_pair. "
            "Mutually exclusive with 'review'."
        ),
    )
    review: ReviewRecord | None = Field(
        default=None,
        description="Full ReviewRecord payload. Mutually exclusive with 'candidate'.",
    )
    verdict: Literal["valid", "invalid", "unclear"] | None = Field(
        default=None,
        description="Required when 'candidate' is supplied.",
    )
    interpretation_judgment: InterpretationJudgment = "not_reviewed"
    result_judgment: ResultJudgment = "not_reviewed"
    naturalness: NaturalnessJudgment | None = None
    defects: list[ReviewDefect] = Field(default_factory=list, max_length=16)
    hypotheses: list[HypothesisRecord] = Field(default_factory=list, max_length=32)
    interpretation: str = Field(default="", max_length=4000)
    suggested_rule: str = Field(default="", max_length=4000)
    note: str = Field(default="", max_length=4000)
    validate_premise_indices: list[int] = Field(
        default_factory=list,
        max_length=8,
        description=(
            "For ask scenario candidates: optional 0-based indices of generated "
            "premises to also record as valid premise reviews and link."
        ),
    )


class _ReviewHistoryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=50, ge=1, le=500)
    offset: int = Field(default=0, ge=0)
    view: Literal["attention", "archive"] = Field(
        default="attention",
        description="'attention' filters to unresolved reviews needing attention; 'archive' lists all.",
    )
    replay_current: bool = Field(
        default=True,
        description="When true, replays current registry to detect regressions.",
    )


class _ReviewIdInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_id: str = Field(min_length=1, max_length=128)


class _EditReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_id: str = Field(min_length=1, max_length=128)
    verdict: Literal["valid", "invalid", "unclear"]
    note: str = Field(default="", max_length=4000)
    hypotheses: list[HypothesisRecord] | None = Field(default=None, max_length=32)
    interpretation: str | None = Field(default=None, max_length=4000)
    suggested_rule: str | None = Field(default=None, max_length=4000)
    interpretation_judgment: InterpretationJudgment | None = None
    result_judgment: ResultJudgment | None = None
    naturalness: NaturalnessJudgment | None = None


class _RecordUpdatedEvidenceInput(UpdatedEvidenceBody):
    review_id: str = Field(min_length=1, max_length=128)


class _ResolveReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_id: str = Field(min_length=1, max_length=128)
    note: str = Field(min_length=1, max_length=4000)
    replacement_review_id: str | None = Field(default=None, min_length=1, max_length=128)


@dataclass(frozen=True)
class _ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    handler: Callable[[GenerationWorkbench, BaseModel], dict[str, Any]]
    read_only: bool = False
    idempotent: bool = False


def _explore_search_handler(wb: GenerationWorkbench, body: _ExploreSearchInput) -> dict[str, Any]:
    index = wb.explore_index()
    return {"suggestions": index.suggestions(body.query, body.mode), "fingerprint": index.fingerprint}


def _explore_category_handler(wb: GenerationWorkbench, body: _ExploreCategoryInput) -> dict[str, Any]:
    if body.related is not None and body.section != "rules":
        raise ValueError("Use section 'rules' to filter by a second category.")
    page_rules = body.section == "rules"
    data = wb.explore_index().category(
        body.name, related=body.related, offset=body.offset if page_rules else 0,
        limit=body.limit if page_rules else 0,
    )
    counts = {key: len(data[key]) for key in ("relationships", "members", "co_uses")}
    counts["rules"] = data["total"]
    total = counts[body.section]
    rows = data[body.section]
    if not page_rules:
        rows = rows[body.offset:body.offset + body.limit]
    result = {
        key: data[key] for key in ("category", "source", "ancestry", "fingerprint")
    }
    result.update(counts=counts, section=body.section, total=total, offset=body.offset)
    end = body.offset + len(rows)
    result["next_offset"] = end if end < total else None
    if body.section == "relationships":
        result["inherited_roles"] = data["inherited_roles"]
    elif body.section == "members":
        result["direct_members"] = sorted(set(rows).intersection(data["direct_members"]))
    elif body.section == "co_uses":
        rows = [{"category": category, "rule_count": count} for category, count in rows]
    result[body.section] = rows
    return result


def _explore_word_handler(wb: GenerationWorkbench, body: _ExploreWordInput) -> dict[str, Any]:
    result = wb.explore_index().word(
        body.word, include_forms=body.include_forms, kind=body.kind, route=body.route,
        view=body.view or ("focused" if body.route == "all" else "all"),
        offset=body.offset, limit=body.limit, reference_year=body.reference_year,
    )
    if not body.include_memberships:
        for form in result["forms"]:
            form["membership_count"] = len(form.pop("memberships"))
    end = body.offset + len(result["rules"])
    result.update(offset=body.offset, next_offset=end if end < result["total"] else None)
    return result


def _explore_rule_handler(wb: GenerationWorkbench, body: _ExploreRuleInput) -> dict[str, Any]:
    return wb.explore_index().rule(body.rule_id)


def _explore_graph_handler(wb: GenerationWorkbench, body: _ExploreGraphInput) -> dict[str, Any]:
    return wb.explore_index().graph(
        body.root_kind,
        body.root_id,
        depth=body.depth,
        include_forms=body.include_forms,
        rule_kind=body.rule_kind,
        word_view=body.word_view,
        route=body.route,
        edge_families=body.edge_families,
        reference_year=body.reference_year,
        max_nodes=body.max_nodes,
        max_edges=body.max_edges,
        bucket_limit=body.bucket_limit,
        expand_bucket=body.expand_bucket,
        offset=body.offset,
    )


class _ExploreBlueprintInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(min_length=1, max_length=256)
    ask_form: str | None = Field(default=None, min_length=1, max_length=256)
    text: str | None = Field(
        default=None,
        min_length=1,
        max_length=4000,
        description="Optional sentence or multi-sentence text to map onto the rule blueprint.",
    )
    sentence_index: int = Field(default=0, ge=0, le=200)
    max_specimens: int = Field(default=3, ge=0, le=10)
    reference_year: int | None = Field(default=None, ge=1, le=9999)


class _ExploreMatrixInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    table: MatrixTable = "selectional_roles"
    role: str | None = Field(default=None, max_length=64)
    query: str = Field(default="", max_length=256)
    scope: MatrixScope = Field(
        default="subtree",
        description="Taxonomy expansion when query names an exact category: exact (0 hops), family (1 hop), or subtree (all ancestors/descendants/unions).",
    )
    include_shared_cols: bool = Field(
        default=False,
        description="Also include rival row categories sharing any of the matrix's selected target columns.",
    )
    pin_row: str | None = Field(default=None, min_length=1, max_length=256)
    pin_col: str | None = Field(default=None, min_length=1, max_length=256)
    limit: int = Field(default=24, ge=4, le=60)


class _ExplorePrismInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    word: str = Field(min_length=1, max_length=256)
    reference_year: int | None = Field(default=None, ge=1, le=9999)


class _ExploreSimilarRulesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(min_length=1, max_length=256)
    min_similarity: float = Field(default=0.65, ge=0.35, le=1.0)
    include_declared_templates: bool = False
    limit: int = Field(default=25, ge=1, le=100)


class _ExploreRuleAlignmentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_a: str = Field(min_length=1, max_length=256)
    rule_b: str = Field(min_length=1, max_length=256)


class _ExploreBehavioralOverlapInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(min_length=1, max_length=256)
    samples: int = Field(default=3, ge=1, le=5)


class _ExploreRuleClustersInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: RuleKind = "premise"
    bucket: Literal["all", "merge_template", "cross_domain_twin", "subsumption"] = "all"
    hide_declared_templates: bool = True
    cross_file_only: bool = False
    min_similarity: float = Field(default=0.80, ge=0.58, le=1.0)
    query: str = Field(default="", max_length=256)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=30, ge=1, le=100)


class _ExploreRuleMotifsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["all", "premise", "ask"] = "all"
    min_rules: int = Field(default=5, ge=2, le=100)
    query: str = Field(default="", max_length=256)
    limit: int = Field(default=40, ge=1, le=100)


class _ExploreSymmetryMatrixInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    axis: SymmetryAxis = "dimension"
    query: str = Field(default="", max_length=256)
    limit: int = Field(default=30, ge=1, le=100)


class _ExploreConsolidationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_similarity: float = Field(default=0.75, ge=0.58, le=1.0)
    query: str = Field(default="", max_length=256)
    limit: int = Field(default=40, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class _AuthorDraftTemplateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_ids: list[str] = Field(min_length=2, max_length=8)


class _DiagnoseNearMissInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=4000)
    sentence_index: int = Field(default=0, ge=0, le=200)
    rule_id: str | None = Field(default=None, min_length=1, max_length=256)
    ask_form: str | None = Field(default=None, min_length=1, max_length=256)
    limit: int = Field(default=8, ge=1, le=25)
    reference_year: int | None = Field(default=None, ge=1, le=9999)


class _PerturbSentenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=4000)
    sentence_index: int = Field(default=0, ge=0, le=200)
    unit_uid: int = Field(ge=0)
    custom_words: list[str] = Field(default_factory=list, max_length=4)
    reference_year: int | None = Field(default=None, ge=1, le=9999)


class _AuthorSuggestWordInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    word: str = Field(min_length=1, max_length=128)
    analogues: list[str] = Field(default_factory=list, max_length=16)
    senses: list[str] | None = Field(default=None, max_length=8)
    sentences: list[str] = Field(default_factory=list, max_length=8)
    include_internal: bool = False


class _AuthorPreviewWordInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    word: str = Field(min_length=1, max_length=128)
    senses: list[str] = Field(min_length=1, max_length=8)
    categories: list[str] = Field(default_factory=list, max_length=32)
    plural: str | None = Field(default=None, max_length=128)
    verb_forms: dict[str, str] | None = None
    canary_limit: int = Field(default=40, ge=0, le=200)
    specimen_count: int = Field(default=4, ge=0, le=10)
    run_canary: bool = True


class _AuthorDryRunRippleInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overrides: dict[str, str] = Field(
        min_length=1,
        max_length=24,
        description="Map of allowlisted pack YAML file path -> draft YAML content.",
    )
    canary_limit: int = Field(default=80, ge=0, le=200)
    specimen_count: int = Field(default=4, ge=0, le=10)
    run_canary: bool = True


class _AuthorTriagePassageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=4000)
    expected_value: str | int | float | None = None
    expect_decline: bool = False
    reference_year: int | None = Field(default=None, ge=1, le=9999)


class _AuthorWordCardInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    word: str = Field(min_length=1, max_length=128)


class _AuthorListPaletteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tier: Literal["entry", "internal", "all"] = "entry"
    root_sense: str | None = Field(default=None, max_length=64)
    query: str = Field(default="", max_length=128)
    limit: int = Field(default=150, ge=1, le=500)


class _AuthorPreviewOverlayInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=41)
    requires: list[str] | None = Field(default=None, max_length=16)
    description: str | None = Field(default=None, max_length=500)


class _ExploreTemplateCatalogInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pack: str | None = Field(default=None, max_length=128)
    kind: Literal["all", "premise", "ask"] = "all"
    include_local: bool = False
    query: str = Field(default="", max_length=256)
    limit: int = Field(default=80, ge=1, le=200)


class _AuthorDraftSharedTemplateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_ids: list[str] = Field(min_length=2, max_length=8)
    library_rel_path: str | None = Field(default=None, max_length=256)
    template_name: str | None = Field(default=None, max_length=128)


class _AuthorCheckDraftInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    yaml_text: str = Field(
        min_length=1,
        max_length=200_000,
        description="Draft rulekit/rules@1, rulekit/templates@1, or bare rule/ask/template YAML snippet.",
    )
    target_pack: str = Field(
        min_length=1,
        max_length=128,
        description="Name of the pack where the draft would live (e.g. 'arithmetic', 'logic').",
    )
    mode: Literal["auto", "rules", "templates"] = "auto"
    min_similarity: float = Field(default=0.65, ge=0.30, le=0.99)
    include_local_templates: bool = True
    limit: int = Field(default=8, ge=1, le=30)
    draft_filename: str = Field(default="templates/draft.yaml", max_length=256)


def _explore_blueprint_handler(wb: GenerationWorkbench, body: _ExploreBlueprintInput) -> dict[str, Any]:
    idx = wb.explore_index()
    bp = build_rule_blueprint(
        wb.project,
        idx,
        body.rule_id,
        ask_form=body.ask_form,
        max_specimens=body.max_specimens,
        reference_year=body.reference_year,
    )
    if body.text is not None:
        bp["mapped_sentence"] = map_sentence_to_blueprint(
            wb.project,
            idx,
            body.rule_id,
            body.text,
            sentence_index=body.sentence_index,
            ask_form=body.ask_form,
            reference_year=body.reference_year,
        )
    return bp


def _explore_matrix_handler(wb: GenerationWorkbench, body: _ExploreMatrixInput) -> dict[str, Any]:
    return build_compatibility_matrix(
        wb.project,
        wb.explore_index(),
        table=body.table,
        role=body.role,
        query=body.query,
        scope=body.scope,
        include_shared_cols=body.include_shared_cols,
        pin_row=body.pin_row,
        pin_col=body.pin_col,
        limit=body.limit,
    )


def _explore_prism_handler(wb: GenerationWorkbench, body: _ExplorePrismInput) -> dict[str, Any]:
    return build_sense_prism(
        wb.project,
        wb.explore_index(),
        body.word,
        reference_year=body.reference_year,
    )


def _diagnose_near_miss_handler(wb: GenerationWorkbench, body: _DiagnoseNearMissInput) -> dict[str, Any]:
    reports = diagnose_near_misses(
        wb.project,
        body.text,
        sentence_index=body.sentence_index,
        rule_id=body.rule_id,
        ask_form=body.ask_form,
        limit=body.limit,
        reference_year=body.reference_year,
        explore_index=wb.explore_index(),
    )
    return {
        "sentence_index": body.sentence_index,
        "rule_id": body.rule_id,
        "reports": reports,
    }


def _perturb_sentence_handler(wb: GenerationWorkbench, body: _PerturbSentenceInput) -> dict[str, Any]:
    return perturb_sentence(
        wb.project,
        body.text,
        sentence_index=body.sentence_index,
        unit_uid=body.unit_uid,
        custom_words=body.custom_words,
        reference_year=body.reference_year,
        explore_index=wb.explore_index(),
    )


def _record_review_handler(wb: GenerationWorkbench, body: _RecordReviewInput) -> dict[str, Any]:
    if (body.candidate is None) == (body.review is None):
        raise ValueError("Provide exactly one of 'candidate' or 'review'.")
    if body.review is not None:
        return wb.record_review(body.review)
    if body.verdict is None:
        raise ValueError("'verdict' is required when recording a review from 'candidate'.")
    return wb.record_candidate_review(
        candidate=body.candidate,
        verdict=body.verdict,
        interpretation_judgment=body.interpretation_judgment,
        result_judgment=body.result_judgment,
        naturalness=body.naturalness,
        defects=body.defects,
        hypotheses=body.hypotheses,
        interpretation=body.interpretation,
        suggested_rule=body.suggested_rule,
        note=body.note,
        validate_premise_indices=body.validate_premise_indices,
    )


def _edit_review_handler(wb: GenerationWorkbench, body: _EditReviewInput) -> dict[str, Any]:
    return wb.edit_review(
        review_id=body.review_id,
        verdict=body.verdict,
        note=body.note,
        hypotheses=body.hypotheses,
        interpretation=body.interpretation,
        suggested_rule=body.suggested_rule,
        interpretation_judgment=body.interpretation_judgment,
        result_judgment=body.result_judgment,
        naturalness=body.naturalness,
        update_naturalness="naturalness" in body.model_fields_set,
    )


def _record_updated_evidence_handler(
    wb: GenerationWorkbench, body: _RecordUpdatedEvidenceInput
) -> dict[str, Any]:
    evidence = UpdatedEvidenceBody(
        retest_token=body.retest_token,
        verdict=body.verdict,
        interpretation_judgment=body.interpretation_judgment,
        result_judgment=body.result_judgment,
        naturalness=body.naturalness,
        note=body.note,
    )
    return wb.record_updated_evidence(review_id=body.review_id, body=evidence)


TOOLS: tuple[_ToolSpec, ...] = (
    _ToolSpec(
        name="generation_project_info",
        description="Return loaded project name, packs, rule/ask/lexicon counts, and registry fingerprint.",
        input_model=_EmptyInput,
        handler=lambda wb, _: wb.project_info(),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="generation_reload_project",
        description="Reload YAML packs from disk after edits and return the updated registry fingerprint.",
        input_model=_EmptyInput,
        handler=lambda wb, _: wb.reload(),
        read_only=False,
        idempotent=True,
    ),
    _ToolSpec(
        name="generation_list_rules",
        description="List premise and safety rule generation availability and blockers.",
        input_model=_ListRulesInput,
        handler=lambda wb, b: wb.list_rules(
            supported_only=b.supported_only,
            include_safety=b.include_safety,
            limit=b.limit,
            offset=b.offset,
        ),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="generation_list_asks",
        description="List ask generation availability, supported scenario modes, and optional review evidence counts.",
        input_model=_ListAsksInput,
        handler=lambda wb, b: wb.list_asks(
            include_evidence=b.include_evidence,
            supported_only=b.supported_only,
            limit=b.limit,
            offset=b.offset,
        ),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="generation_exploration_status",
        description="Inspect rule exploration coverage, objectives, filters, and unreviewed supported rules.",
        input_model=_ExplorationStatusInput,
        handler=lambda wb, b: wb.exploration_status(view=b.view),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="explore_search",
        description="Find category names, word/literal forms, or rule/ask ids in the loaded RuleKit project.",
        input_model=_ExploreSearchInput,
        handler=_explore_search_handler,
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="explore_category",
        description=(
            "Explore a category's taxonomy, membership unions, compatibility, roles, and rules. "
            "Choose a section to page through related categories, members, or source-linked rule positions."
        ),
        input_model=_ExploreCategoryInput,
        handler=_explore_category_handler,
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="explore_word",
        description=(
            "Find evidence-ranked uses of a written word or phrase across patterns and asks. "
            "Returns rule counts for focused matches, broad slots and spans, and rule conditions. "
            "Positions include YAML links, reader constraints, and example generation availability. "
            "Use explore_verify_use to check a position in context."
        ),
        input_model=_ExploreWordInput,
        handler=_explore_word_handler,
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="explore_rule",
        description=(
            "Inspect one pattern or ask rule's match positions, authored literals, referenced "
            "categories, and where conditions with YAML source links."
        ),
        input_model=_ExploreRuleInput,
        handler=_explore_rule_handler,
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="explore_graph",
        description=(
            "Return a bounded, deterministic node-link subgraph (nodes, typed edges, ternary frame "
            "junctions, and expandable overflow descriptors) rooted on a word, category, or rule "
            "without running example generation or mutating review/exploration ledgers."
        ),
        input_model=_ExploreGraphInput,
        handler=_explore_graph_handler,
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="explore_verify_use",
        description=(
            "Check a position from explore_word against the ordinary reader. Supply text or generate "
            "an example where supported. Reports exact-form confirmation, the matched question form "
            "for asks with multiple forms, shadowing, or missing context "
            "without writing review or exploration events."
        ),
        input_model=ExploreUseInput,
        handler=lambda wb, b: wb.explore_index().check_use(b),
        read_only=True,
    ),
    _ToolSpec(
        name="explore_rule_blueprint",
        description=(
            "Return a fused Rule Blueprint (formal Premise ⊢ Conclusion signature, ordered "
            "railroad nodes/optional groups, cross-slot where: guard arcs, and replayed ✓/✗ "
            "specimens). Optionally supply text + sentence_index to map a live sentence onto the slots."
        ),
        input_model=_ExploreBlueprintInput,
        handler=_explore_blueprint_handler,
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="explore_matrix",
        description=(
            "Inspect a compiled selectional-role or compatibility matrix (selectional_roles, "
            "measure_holder_compatibility, partitive_measure_compatibility, attribute_compatibility, "
            "or adverb_verb_compatibility) with role boundaries and YAML source links. "
            "Use pin_row and pin_col from row_options and col_options to inspect a pair beyond the display limit."
        ),
        input_model=_ExploreMatrixInput,
        handler=_explore_matrix_handler,
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="explore_sense_prism",
        description=(
            "Inspect a word's Lexical Sense Prism: surface morphology forms, base senses and "
            "#sub_sense branches with disjoint_with walls, and disambiguating/matching rules."
        ),
        input_model=_ExplorePrismInput,
        handler=_explore_prism_handler,
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="diagnose_near_miss",
        description=(
            "Counterfactual near-miss audit explaining why a specific rule (or the closest "
            "auto-discovered rules) failed to match a sentence, checking slots and individual "
            "where: predicates via the ordinary matcher without modifying state."
        ),
        input_model=_DiagnoseNearMissInput,
        handler=_diagnose_near_miss_handler,
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="perturb_sentence",
        description=(
            "Run pack-driven word-swap perturbations (category sibling, number/inflection flip, "
            "antonym polarity flip, disjoint contrast, plus optional custom words) on one token "
            "and compare matched rules and solver verdicts against the baseline."
        ),
        input_model=_PerturbSentenceInput,
        handler=_perturb_sentence_handler,
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="author_suggest_word_placement",
        description=(
            "Recommend categories, inflections, and collision/quarantine warnings for a word "
            "using analogue words ('behaves like...') and optional example sentences. Read-only."
        ),
        input_model=_AuthorSuggestWordInput,
        handler=lambda wb, b: suggest_word_placement(
            wb.project,
            b.word,
            analogues=b.analogues,
            senses=b.senses,
            sentences=b.sentences,
            include_internal=b.include_internal,
        ),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="author_preview_word_addition",
        description=(
            "Build a staged multi-file YAML patch for a word and evaluate it in an isolated "
            "in-memory shadow registry (conflicts, delta lint, sanity specimens, and scoped canary). "
            "Read-only: never writes files to disk."
        ),
        input_model=_AuthorPreviewWordInput,
        handler=lambda wb, b: preview_word_addition(
            wb.project,
            b.word,
            senses=b.senses,
            categories=b.categories,
            plural=b.plural,
            verb_forms=b.verb_forms,
            canary_limit=b.canary_limit,
            specimen_count=b.specimen_count,
            run_canary=b.run_canary,
        ),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="author_dry_run_ripple",
        description=(
            "Compile arbitrary unsaved pack YAML overrides into an isolated in-memory shadow "
            "registry and report structural diff, blast radius, conflicts, delta lint, 5-point "
            "rule readiness checklist (including dead-fact detection), specimens, and scoped canary. "
            "Read-only."
        ),
        input_model=_AuthorDryRunRippleInput,
        handler=lambda wb, b: preview_dry_run_ripple(
            wb.project,
            b.overrides,
            canary_limit=b.canary_limit,
            specimen_count=b.specimen_count,
            run_canary=b.run_canary,
        ),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="author_triage_passage",
        description=(
            "Check expected_value or expect_decline and words outside the ask match. Triage Lexicon, Categories & "
            "Frames, Premise Rule/Template Recommender, and Ask & Consumer reachability, returning "
            "actionable starter YAML scaffolds. Read-only."
        ),
        input_model=_AuthorTriagePassageInput,
        handler=lambda wb, b: triage_passage(
            wb.project,
            b.text,
            expected_value=b.expected_value,
            expect_decline=b.expect_decline,
            reference_year=b.reference_year,
        ),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="author_get_word_card",
        description=(
            "Return a Unified Word Card aggregating one word's lexicon entry, inflections, "
            "quarantine status, direct/inherited categories grouped by source YAML file, "
            "selectional frames, compatibility tables, and rule exposure counts. Read-only."
        ),
        input_model=_AuthorWordCardInput,
        handler=lambda wb, b: build_word_card(
            wb.project,
            b.word,
            explore_index=wb.explore_index(),
        ),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="author_list_palette",
        description=(
            "Browse the curated Authoring Palette separating high-signal entry-point categories "
            "from internal disambiguation/plumbing categories. Read-only."
        ),
        input_model=_AuthorListPaletteInput,
        handler=lambda wb, b: list_authoring_palette(
            wb.project,
            tier=b.tier,
            root_sense=b.root_sense,
            query=b.query,
            limit=b.limit,
        ),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="author_preview_overlay_pack",
        description=(
            "Preview the exact pack.yaml, lexicon.yaml, categories.yaml, rules.yaml, and "
            "project.yaml snippet for a new project-local overlay pack without writing to disk. "
            "Read-only."
        ),
        input_model=_AuthorPreviewOverlayInput,
        handler=lambda wb, b: preview_overlay_pack(
            b.name,
            requires=b.requires,
            description=b.description,
        ),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="explore_similar_rules",
        description=(
            "Find structurally similar neighbors for one premise rule or ask using weighted "
            "sequence alignment (handling opt: branches, unequal arity, category-tree LCA hops, "
            "and lit->cat upgrades), classified into merge_template, cross_domain_twin, "
            "subsumption, and paraphrase_sibling buckets."
        ),
        input_model=_ExploreSimilarRulesInput,
        handler=lambda wb, b: find_similar_rules(
            wb.project,
            b.rule_id,
            min_similarity=b.min_similarity,
            include_declared_templates=b.include_declared_templates,
            limit=b.limit,
        ),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="explore_rule_alignment",
        description=(
            "Compute a token-by-token alignment diff between two premise rules or two asks, "
            "showing normalized matches, optional gaps, antonym pairs, additional forms admitted "
            "by a common ancestor and differences outside the match in contract_differences."
        ),
        input_model=_ExploreRuleAlignmentInput,
        handler=lambda wb, b: align_rules(wb.project, b.rule_a, b.rule_b),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="explore_behavioral_overlap",
        description=(
            "Compare 1..5 generated documents and up to eight authored examples with and without "
            "a premise rule or ask. Review changed evidence, answers, co-firing and near misses. "
            "Preserved applies only to tested samples. Inconclusive means some checks could not run."
        ),
        input_model=_ExploreBehavioralOverlapInput,
        handler=lambda wb, b: probe_behavioral_overlap(
            wb.project,
            b.rule_id,
            samples=b.samples,
        ),
        read_only=True,
    ),
    _ToolSpec(
        name="explore_rule_clusters",
        description=(
            "Cluster near-matching premise rules or asks across the project into tight groups, "
            "filtering out declared YAML template siblings by default to surface undeclared clones, "
            "cross-domain twins, and subsumption pairs."
        ),
        input_model=_ExploreRuleClustersInput,
        handler=lambda wb, b: find_rule_clusters(
            wb.project,
            kind=b.kind,
            bucket=b.bucket,
            hide_declared_templates=b.hide_declared_templates,
            cross_file_only=b.cross_file_only,
            min_similarity=b.min_similarity,
            query=b.query,
            offset=b.offset,
            limit=b.limit,
        ),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="explore_rule_motifs",
        description=(
            "Mine recurring 3..6-token grammatical motifs across rules, content words hardcoded as "
            "raw lit: despite belonging to declared categories, and long/conditional asks flagged "
            "for core-ask + question_assumption decomposition."
        ),
        input_model=_ExploreRuleMotifsInput,
        handler=lambda wb, b: find_rule_motifs(
            wb.project,
            kind=b.kind,
            min_rules=b.min_rules,
            query=b.query,
            limit=b.limit,
        ),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="explore_symmetry_matrix",
        description=(
            "Build a Construction x Capability/Symmetry matrix (axis='dimension', 'polarity', or "
            "'ask_axes'). Cells show structural cues. Verify possible gaps with passage triage."
        ),
        input_model=_ExploreSymmetryMatrixInput,
        handler=lambda wb, b: build_symmetry_matrix(
            wb.project,
            axis=b.axis,
            query=b.query,
            limit=b.limit,
        ),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="explore_consolidation_targets",
        description=(
            "Page through similar premise rules with few emitters for a batch evidence kind. "
            "Distinguish declared ask examples from possible consumer reach. Follow next_offset."
        ),
        input_model=_ExploreConsolidationInput,
        handler=lambda wb, b: find_consolidation_targets(
            wb.project,
            offset=b.offset,
            min_similarity=b.min_similarity,
            query=b.query,
            limit=b.limit,
        ),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="author_draft_rule_template",
        description=(
            "Draft a read-only YAML template for 2..8 distinct premise rules or asks. Check schema_valid "
            "and expansion_matches, review variant fields, then test generation and answers separately."
        ),
        input_model=_AuthorDraftTemplateInput,
        handler=lambda wb, b: draft_template_abstraction(wb.project, b.rule_ids),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="explore_template_catalog",
        description=(
            "Browse reusable rulekit/templates@1 library templates (and optionally local templates), "
            "including parameters, import paths, skeletons, and live cross-file variant counts. "
            "Consult before authoring a new standalone rule. Read-only."
        ),
        input_model=_ExploreTemplateCatalogInput,
        handler=lambda wb, b: list_template_catalog(
            wb.project,
            pack=b.pack,
            kind=b.kind,
            include_local=b.include_local,
            query=b.query,
            limit=b.limit,
        ),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="author_draft_shared_template",
        description=(
            "Draft a verified cross-file rulekit/templates@1 library and per-file template_imports "
            "+ variants migration preview for 2..8 distinct rules or asks across files or packs. "
            "Verifies expansion_matches against every original. Reports fixed grammar and output fractions, "
            "parameter reuse, estimated YAML savings, and additional_matches with semantic differences. Read-only."
        ),
        input_model=_AuthorDraftSharedTemplateInput,
        handler=lambda wb, b: draft_shared_template_migration(
            wb.project,
            b.rule_ids,
            library_rel_path=b.library_rel_path,
            template_name=b.template_name,
        ),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="author_check_draft_yaml",
        description=(
            "Validate and check a standalone or brand-new rulekit/rules@1 or rulekit/templates@1 "
            "YAML draft (or bare rule/ask/template fragment) purely in memory before editing any pack. "
            "Reports pre-flight hygiene, exact shared-template reuse snippets, fuzzy near-miss rules "
            "and templates (including unused templates), and—for templates@1 drafts—existing standalone "
            "rules absorbed by the new library. Strictly read-only."
        ),
        input_model=_AuthorCheckDraftInput,
        handler=lambda wb, b: check_draft_yaml(
            wb.project,
            b.yaml_text,
            target_pack=b.target_pack,
            mode=b.mode,
            min_similarity=b.min_similarity,
            include_local_templates=b.include_local_templates,
            limit=b.limit,
            draft_filename=b.draft_filename,
        ),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="generation_generate_candidate",
        description=(
            "Generate one seeded premise candidate (strict, lexical_boundary, or safety_boundary), "
            "round-tripped through the ordinary reader, and record strict exploration events."
        ),
        input_model=_GenerateCandidateInput,
        handler=lambda wb, b: wb.generate_candidate(
            rule_id=b.rule_id,
            filler_identity=b.filler_identity,
            seed=b.seed,
            generation_mode=b.generation_mode,
            objective=b.objective,
            filters=b.filters,
        ),
    ),
    _ToolSpec(
        name="generation_generate_ask",
        description=(
            "Generate one ask or complete scenario ('ask_only', 'answerable', 'missing_evidence', "
            "or 'from_reviewed_premises'), round-tripped through the ordinary solver."
        ),
        input_model=_GenerateAskInput,
        handler=lambda wb, b: wb.generate_ask(
            ask_id=b.ask_id,
            ask_form=b.ask_form,
            seed=b.seed,
            scenario_mode=b.scenario_mode,
            interpretation=b.interpretation,
            reference_year=b.reference_year,
            locked_bindings=b.locked_bindings,
        ),
    ),
    _ToolSpec(
        name="generation_from_reading",
        description="Inspect an authored sentence (optionally targeting a rule_id) as a reviewable candidate.",
        input_model=_FromReadingInput,
        handler=lambda wb, b: wb.from_reading(**b.model_dump()),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="generation_retest_candidate",
        description="Re-evaluate an exact pinned candidate sentence and context against the current registry.",
        input_model=_RetestCandidateInput,
        handler=lambda wb, b: wb.retest_candidate(
            rule_id=b.rule_id,
            sentence=b.sentence,
            seed=b.seed,
            target_units=tuple(b.target_units),
            requested_bindings=b.requested_bindings,
            attempts=b.attempts,
            origin=b.origin,
            generation_mode=b.generation_mode,
            lexical_relaxations=b.lexical_relaxations,
            context_before=b.context_before,
            context_after=b.context_after,
        ),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="generation_minimal_pair",
        description="Generate a controlled minimal pair by rerolling one slot while locking all other bindings.",
        input_model=_MinimalPairInput,
        handler=lambda wb, b: wb.generate_minimal_pair(
            rule_id=b.rule_id,
            base_seed=b.base_seed,
            original_bindings=b.original_bindings,
            reroll_slot=b.reroll_slot,
        ),
    ),
    _ToolSpec(
        name="generation_derive_hypotheses",
        description="Derive mechanical, source-linked debugging hypotheses for a candidate and defect list.",
        input_model=_DeriveHypothesesInput,
        handler=lambda wb, b: wb.derive_hypotheses(
            rule_id=b.rule_id,
            sentence=b.sentence,
            seed=b.seed,
            verdict=b.verdict,
            defects=b.defects,
            target_units=tuple(b.target_units),
            requested_bindings=b.requested_bindings,
            attempts=b.attempts,
            origin=b.origin,
            generation_mode=b.generation_mode,
            lexical_relaxations=b.lexical_relaxations,
            context_before=b.context_before,
            context_after=b.context_after,
        ),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="generation_record_review",
        description=(
            "Append an initial review to the project's append-only review ledger. "
            "Pass either a generated 'candidate' + judgment fields, or a full 'review' record."
        ),
        input_model=_RecordReviewInput,
        handler=_record_review_handler,
    ),
    _ToolSpec(
        name="generation_review_history",
        description="List saved reviews ('attention' inbox or full 'archive') with optional live regression replay.",
        input_model=_ReviewHistoryInput,
        handler=lambda wb, b: wb.review_history(
            limit=b.limit,
            offset=b.offset,
            view=b.view,
            replay_current=b.replay_current,
        ),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="generation_review_evidence",
        description="Return compiled premise and ask coverage by rule, with variations, exact review examples, history and current replay summaries.",
        input_model=_EmptyInput,
        handler=lambda wb, _: wb.review_evidence(),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="generation_edit_review",
        description="Append a judgment correction for an existing saved review (preserves original record).",
        input_model=_EditReviewInput,
        handler=_edit_review_handler,
    ),
    _ToolSpec(
        name="generation_retest_review",
        description=(
            "Replay a saved review's exact text and context against the current registry, "
            "returning a retest_token, blockers, current evidence, and fresh draft."
        ),
        input_model=_ReviewIdInput,
        handler=lambda wb, b: wb.retest_review(review_id=b.review_id),
        read_only=True,
        idempotent=True,
    ),
    _ToolSpec(
        name="generation_record_updated_evidence",
        description="Append a fresh linked review judgment using a retest_token from generation_retest_review.",
        input_model=_RecordUpdatedEvidenceInput,
        handler=_record_updated_evidence_handler,
    ),
    _ToolSpec(
        name="generation_resolve_review",
        description="Append a resolution with a note and optional passing replacement review ID for the same rule.",
        input_model=_ResolveReviewInput,
        handler=lambda wb, b: wb.resolve_review(**b.model_dump()),
    ),
    _ToolSpec(
        name="generation_delete_review",
        description="Append a tombstone excluding a saved review from active evidence without erasing history.",
        input_model=_ReviewIdInput,
        handler=lambda wb, b: wb.delete_review(review_id=b.review_id),
    ),
)

TOOL_MAP: dict[str, _ToolSpec] = {spec.name: spec for spec in TOOLS}


def _jsonrpc_result(msg_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _jsonrpc_error(
    msg_id: Any, code: int, message: str, data: Any = None
) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": msg_id, "error": error}


class GenerationMCPServer:
    """In-process JSON-RPC 2.0 MCP server backed by ``GenerationWorkbench``."""

    def __init__(self, project_root: Path):
        self.workbench = GenerationWorkbench(project_root)
        self.protocol_version = DEFAULT_PROTOCOL_VERSION

    def tool_definitions(self) -> list[dict[str, Any]]:
        defs: list[dict[str, Any]] = []
        for spec in TOOLS:
            defs.append({
                "name": spec.name,
                "description": spec.description,
                "inputSchema": spec.input_model.model_json_schema(),
                "annotations": {
                    "readOnlyHint": spec.read_only,
                    "destructiveHint": False,
                    "idempotentHint": spec.idempotent,
                    "openWorldHint": False,
                },
            })
        return defs

    def handle_message(self, message: Any) -> dict[str, Any] | list[dict[str, Any]] | None:
        if isinstance(message, list):
            if not message:
                return _jsonrpc_error(None, -32600, "Invalid Request: empty batch")
            responses = [
                resp for item in message if (resp := self._handle_one(item)) is not None
            ]
            return responses or None
        return self._handle_one(message)

    def _handle_one(self, message: Any) -> dict[str, Any] | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _jsonrpc_error(None, -32600, "Invalid Request")
        method = message.get("method")
        has_id = "id" in message
        msg_id = message.get("id")
        if not isinstance(method, str):
            return _jsonrpc_error(msg_id, -32600, "Invalid Request: missing method")

        # Notifications have no id and must not receive a response.
        if not has_id:
            return None

        params = message.get("params")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return _jsonrpc_error(msg_id, -32602, "Invalid params: expected object")

        if method == "initialize":
            requested = params.get("protocolVersion")
            if isinstance(requested, str) and requested in SUPPORTED_PROTOCOL_VERSIONS:
                self.protocol_version = requested
            else:
                self.protocol_version = DEFAULT_PROTOCOL_VERSION
            return _jsonrpc_result(
                msg_id,
                {
                    "protocolVersion": self.protocol_version,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                    "instructions": SERVER_INSTRUCTIONS,
                },
            )

        if method == "ping":
            return _jsonrpc_result(msg_id, {})

        if method == "tools/list":
            return _jsonrpc_result(msg_id, {"tools": self.tool_definitions()})

        if method == "tools/call":
            return self._handle_tool_call(msg_id, params)

        return _jsonrpc_error(msg_id, -32601, f"Method not found: {method}")

    def _handle_tool_call(self, msg_id: Any, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        arguments = params.get("arguments")
        if not isinstance(name, str) or name not in TOOL_MAP:
            return _jsonrpc_error(msg_id, -32602, f"Unknown tool: {name!r}")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return _jsonrpc_error(msg_id, -32602, "Tool arguments must be a JSON object")

        spec = TOOL_MAP[name]
        try:
            validated = spec.input_model.model_validate(arguments)
            payload = spec.handler(self.workbench, validated)
        except ValidationError as exc:
            return self._tool_error(msg_id, f"Invalid tool arguments: {exc}")
        except KeyError as exc:
            return self._tool_error(msg_id, f"Not found: {exc.args[0] if exc.args else exc}")
        except ReviewWorkflowConflict as exc:
            return self._tool_error(msg_id, f"Conflict: {exc}")
        except (GenerationError, ValueError) as exc:
            return self._tool_error(msg_id, str(exc))
        except Exception as exc:  # noqa: BLE001
            return self._tool_error(msg_id, f"{type(exc).__name__}: {exc}")

        result: dict[str, Any] = {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(payload, indent=2, sort_keys=True),
                }
            ],
            "isError": False,
        }
        if self.protocol_version >= "2025-03-26":
            result["structuredContent"] = payload
        return _jsonrpc_result(msg_id, result)

    def _tool_error(self, msg_id: Any, message: str) -> dict[str, Any]:
        return _jsonrpc_result(
            msg_id,
            {
                "content": [{"type": "text", "text": message}],
                "isError": True,
            },
        )

    def serve(self, stdin: TextIO | None = None, stdout: TextIO | None = None) -> int:
        reader = stdin if stdin is not None else sys.stdin
        writer = stdout if stdout is not None else sys.stdout
        for raw_line in reader:
            line = raw_line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError as exc:
                response: Any = _jsonrpc_error(None, -32700, f"Parse error: {exc}")
            else:
                response = self.handle_message(message)
            if response is not None:
                writer.write(json.dumps(response, separators=(",", ":")) + "\n")
                writer.flush()
        return 0


def serve_stdio(project_root: Path) -> int:
    """Start the RuleKit Generate MCP server over stdin/stdout."""
    server = GenerationMCPServer(project_root)
    return server.serve()
