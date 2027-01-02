"""The designer's API: project browse, doc edit with validation + lint,
trace (the decision stream the stepper replays), and the impact panel.

State model: one Project loaded per server. A doc save re-loads packs from
disk and re-compiles; a compile error is REPORTED and the previous good
registry stays live (a broken registry never serves traces).
"""

from __future__ import annotations

from ..generation.catalogue import Catalogue

from contextlib import contextmanager
from dataclasses import asdict
from datetime import date

import secrets
import traceback
from pathlib import Path
from threading import Lock
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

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
    preview_word_card_edits,
    probe_behavioral_overlap,
    suggest_word_placement,
    triage_passage,
)
from ..numeric import exact_value
from ..data.packs import PackError
from ..data.project import Project, load_project
from ..data.registry import CompileError, Registry
from ..data.sources import SourceIndex
from ..kernel.answer import assumption_records
from ..generation import (
    AskScenarioMode,
    GenerationError,
    GenerationMode,
    GenerationObjective,
    HypothesisRecord,
    LexicalRelaxation,
    ReviewRecord,
    ReviewDefect,
    append_exploration,
    append_exploration_failure,
    append_review,
    ask_review_evidence,
    choose_exploration_target,
    delete_review,
    derive_hypotheses,
    generate_candidate,
    generate_ask_scenario,
    generate_minimal_pair,
    exploration_status,
    list_ask_availability,
    list_rule_availability,
    promote_reading_candidate,
    promote_sentence_review_candidate,
    premise_review_evidence,
    read_review_history,
    resolve_review,
    retest_candidate,
    update_review,
)
from ..generation.rule_explorer import (
    ExploreIndex,
    ExploreMode,
    ExploreRoute,
    ExploreRuleKind,
    ExploreUseInput,
    ExploreWordView,
    StaleExploration,
    UnknownExplorationTarget,
)
from ..harness.bench import run_suite
from ..generation.reviews import (
    grouped_replay_issues, review_attention_reasons, review_needs_attention, review_replay,
    review_safety_outcome,
)
from ..generation.composition import composition_coverage, extract_premises
from ..generation.catalog_cache import catalogue_progress
from ..generation.review_coverage import review_evidence
from ..generation.sample import review_occurrences
from ..generation.explain import _bindings
from ..generation.review_workflow import (
    ReviewWorkflowConflict, UpdatedEvidenceBody, record_updated_evidence,
    retest_saved_review, saved_review,
)
from ..generation.analysis_diagnostics import (
    build_provenance_dag,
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
from ..harness.snapshot import diff as snapshot_diff
from ..kernel.engine import solve
from ..kernel.model import PATTERN, Unit, _jsonable
from ..kernel.patterns import match_ask, subsumes, trace_pattern_positions
from ..lint.checks import lint_checks
from ..lint.overlap import lint_overlaps
from ..lint.templates import lint_templates
from .editor_inspect import EditorInspector, InspectHint
from .read_worker import ReadWorker
from .review_refresh import ReviewRefresh
from .yaml_syntax import yaml_problems

ProgressId = Annotated[str | None, Query(min_length=1, max_length=64)]


# module-level (not nested in build_router): `from __future__ import
# annotations` stringifies hints and FastAPI resolves them against module
# globals — a locally-scoped model silently degrades to a query param
class DocBody(BaseModel):
    path: str
    content: str


class SyntaxBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str


class TraceBody(BaseModel):
    text: str
    reference_date: date | None = None
    premise_readings: dict[str, str] = Field(default_factory=dict)
    interpretation: str | None = None
    reference_year: int | None = Field(default=None, ge=1, le=9999)


class ImpactBody(BaseModel):
    target: str = "suite"  # suite | dev-train | dev-holdout | test
    spend_test_look: bool = False


class GenerationCandidateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str | None = Field(default=None, max_length=256)
    filler_identity: str | None = Field(default=None, max_length=256)
    seed: int | None = None
    generation_mode: GenerationMode = "strict"
    objective: GenerationObjective = "least_attempted_rule"
    filters: list[str] = Field(default_factory=list, max_length=64)


class AskGenerationBody(BaseModel):
    """One exact ask surface and its optional generated evidence scenario."""

    model_config = ConfigDict(extra="forbid")

    ask_id: str | None = Field(default=None, max_length=256)
    ask_form: str | None = Field(default=None, min_length=1, max_length=256)
    generation_path: str | None = Field(default=None, min_length=1, max_length=128)
    seed: int | None = None
    scenario_mode: AskScenarioMode = "ask_only"
    interpretation: str | None = Field(default=None, min_length=1, max_length=128)
    reference_year: int | None = Field(default=None, ge=1, le=9999)
    locked_bindings: dict[str, str] = Field(
        default_factory=dict,
        max_length=64,
    )


class GenerationRetestBody(BaseModel):
    """One pinned candidate re-evaluated after the project reloads."""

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


class GenerationReadingBody(BaseModel):
    """One Reading sentence, optionally with an explicit matched premise."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str | None = Field(default=None, min_length=1, max_length=256)
    target_units: list[int] = Field(default_factory=list, max_length=512)
    context_before: list[str] = Field(default_factory=list, max_length=8)
    context_after: list[str] = Field(default_factory=list, max_length=8)
    sentence: str = Field(min_length=1, max_length=2000)


class GenerationMinimalPairBody(BaseModel):
    """One controlled reroll with every other slot pinned."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(min_length=1, max_length=256)
    base_seed: int
    original_bindings: dict[str, str] = Field(max_length=64)
    reroll_slot: str = Field(min_length=1, max_length=128)


class GenerationHypothesisBody(GenerationRetestBody):
    """Human-selected defects evaluated against a fresh matcher replay."""

    verdict: Literal["valid", "invalid", "unclear"]
    defects: list[ReviewDefect] = Field(min_length=1, max_length=16)


class ReviewEditBody(BaseModel):
    """A correction. Only the human judgment is editable — the candidate,
    seed and fingerprint stay pinned to what was actually reviewed."""

    model_config = ConfigDict(extra="forbid")

    verdict: Literal["valid", "invalid", "unclear"]
    note: str = Field(default="", max_length=4000)
    hypotheses: list[HypothesisRecord] | None = Field(
        default=None, max_length=32
    )
    interpretation: str | None = Field(default=None, max_length=4000)
    suggested_rule: str | None = Field(default=None, max_length=4000)
    interpretation_judgment: Literal[
        "correct", "incorrect", "unclear", "not_reviewed"
    ] | None = None
    result_judgment: Literal[
        "correct_answer",
        "correct_decline",
        "correct_facts",
        "incorrect",
        "unclear",
        "not_applicable",
        "not_reviewed",
    ] | None = None
    naturalness: Literal["preferred", "acceptable", "marginal"] | None = None


class ReviewResolutionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str = Field(min_length=1, max_length=4000)
    replacement_review_id: str | None = Field(default=None, min_length=1, max_length=128)


class BlueprintMapBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(min_length=1, max_length=256)
    text: str = Field(min_length=1, max_length=4000)
    sentence_index: int = Field(default=0, ge=0, le=200)
    ask_form: str | None = Field(default=None, min_length=1, max_length=256)
    reference_year: int | None = Field(default=None, ge=1, le=9999)


class NearMissBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=4000)
    sentence_index: int = Field(default=0, ge=0, le=200)
    rule_id: str | None = Field(default=None, min_length=1, max_length=256)
    ask_form: str | None = Field(default=None, min_length=1, max_length=256)
    limit: int = Field(default=8, ge=1, le=25)
    reference_year: int | None = Field(default=None, ge=1, le=9999)


class PerturbBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=4000)
    sentence_index: int = Field(default=0, ge=0, le=200)
    unit_uid: int = Field(ge=0)
    custom_words: list[str] = Field(default_factory=list, max_length=4)
    reference_year: int | None = Field(default=None, ge=1, le=9999)


class AuthorWordSuggestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    word: str = Field(min_length=1, max_length=128)
    analogues: list[str] = Field(default_factory=list, max_length=16)
    senses: list[str] | None = Field(default=None, max_length=8)
    sentences: list[str] = Field(default_factory=list, max_length=8)
    include_internal: bool = False


class AuthorWordPreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    word: str = Field(min_length=1, max_length=128)
    senses: list[str] = Field(min_length=1, max_length=8)
    categories: list[str] = Field(default_factory=list, max_length=32)
    plural: str | None = Field(default=None, max_length=128)
    verb_forms: dict[str, str] | None = None
    canary_limit: int = Field(default=40, ge=0, le=200)
    specimen_count: int = Field(default=4, ge=0, le=10)
    run_canary: bool = True


class AuthorDryRunRippleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overrides: dict[str, str] = Field(min_length=1, max_length=24)
    canary_limit: int = Field(default=80, ge=0, le=200)
    specimen_count: int = Field(default=4, ge=0, le=10)
    run_canary: bool = True


class AuthorApplyPatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overrides: dict[str, str] = Field(min_length=1, max_length=24)


class AuthorTriageBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=4000)
    expected_value: str | int | float | None = None
    expect_decline: bool = False
    reference_year: int | None = Field(default=None, ge=1, le=9999)


class AuthorCheckDraftBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    yaml_text: str = Field(min_length=1, max_length=200_000)
    target_pack: str = Field(min_length=1, max_length=128)
    mode: Literal["auto", "rules", "templates"] = "auto"
    min_similarity: float = Field(default=0.65, ge=0.30, le=0.99)
    include_local_templates: bool = True
    limit: int = Field(default=8, ge=1, le=30)
    draft_filename: str = Field(default="templates/draft.yaml", max_length=256)


class AuthorWordCardPreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    word: str = Field(min_length=1, max_length=128)
    add_categories: list[str] = Field(default_factory=list, max_length=32)
    remove_categories: list[str] = Field(default_factory=list, max_length=32)
    add_senses: list[str] = Field(default_factory=list, max_length=8)
    plural: str | None = Field(default=None, max_length=128)
    canary_limit: int = Field(default=40, ge=0, le=200)
    run_canary: bool = True


class AuthorOverlayScaffoldBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=41)
    requires: list[str] | None = Field(default=None, max_length=16)
    description: str | None = Field(default=None, max_length=500)


class BehavioralOverlapBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(min_length=1, max_length=256)
    samples: int = Field(default=3, ge=1, le=5)


class DraftTemplateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_ids: list[str] = Field(min_length=2, max_length=8)


class DraftSharedTemplateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_ids: list[str] = Field(min_length=2, max_length=8)
    library_rel_path: str | None = Field(default=None, max_length=256)
    template_name: str | None = Field(default=None, max_length=128)


class ServerState:
    def __init__(self, project_root: Path):
        self.project_root = project_root
        self.project: Project = load_project(project_root)
        self.baselines: dict[str, dict] = {}  # target -> snapshot
        import threading

        # one bench run at a time — a second tab must not race the first
        # (and two concurrent TEST looks would double-spend the ledger)
        self.run_lock = threading.Lock()
        # Generation/review I/O is independent from benchmark execution, but
        # two tabs must not interleave JSONL writes.
        self.generation_lock = threading.Lock()
        self.doc_lock = threading.Lock()
        self._explore_lock = threading.Lock()
        self._explore_index: ExploreIndex | None = None
        self._editor_inspector: EditorInspector | None = None

    @property
    def registry(self) -> Registry:
        return self.project.registry

    def reload(self) -> str | None:
        """Re-load from disk; returns an error string (old registry kept)."""
        try:
            self.project = load_project(self.project_root)
            return None
        except (PackError, CompileError, Exception) as exc:  # noqa: BLE001
            return f"{type(exc).__name__}: {exc}"

    def explore_index(self) -> ExploreIndex:
        with self._explore_lock:
            project = self.project
            if self._explore_index is None or self._explore_index.project is not project:
                self._explore_index = ExploreIndex(project)
            return self._explore_index

    def editor_inspector(self) -> EditorInspector:
        with self._explore_lock:
            project = self.project
            if self._editor_inspector is None or self._editor_inspector.project is not project:
                self._editor_inspector = EditorInspector(project)
            return self._editor_inspector


def _unit_json(unit: Unit) -> dict[str, Any]:
    f = unit.features

    def obligation_target(target: Any) -> Any:
        if target is PATTERN:
            return "<pattern>"
        if isinstance(target, Unit):
            return target.surface
        if isinstance(target, (list, tuple)):
            return [obligation_target(item) for item in target]
        return None

    return {
        "uid": unit.uid,
        "surface": unit.surface,
        "written": unit.written.strip(),
        "words": list(dict.fromkeys(word.source or word.surface for word in unit.words)),
        "senses": f.get("senses", []),
        "lemma": f.get("lemma"),
        "number": f.get("number"),
        **({"number_options": list(f.get("number_options", ())),
            "number_sources": list(f["number_sources"]),
            "number_conflict": bool(f.get("number_conflict"))}
           if f.get("number_sources") else {}),
        "value": f.get("value"),
        "value_kind": f.get("value_kind"),
        "attributes": f.get("attributes", []),
        "unknown": bool(f.get("unknown")),
        "ambiguous": bool(f.get("ambiguous")),
        "pattern_consumed": bool(f.get("pattern_consumed")),
        "obligations": [
            {
                "role": ob.role,
                "need": ob.need,
                "met": ob.met,
                "optional": ob.optional,
                "target": obligation_target(ob.target),
            }
            for ob in unit.obligations()
        ],
    }


def _identifier_source_json(
    source_index: SourceIndex | None, identifier: str | None
) -> dict[str, Any] | None:
    """Resolve an identified YAML rule or ask through the authoring index."""

    if source_index is None or identifier is None:
        return None
    source = (
        source_index.rules.get(identifier)
        or source_index.asks.get(identifier)
    )
    return source.to_json() if source is not None else None


def _fact_json(
    fact, source_index: SourceIndex | None = None
) -> dict[str, Any]:
    fields = {
        k: _jsonable(v)
        for k, v in fact.__dict__.items()
        if k != "provenance" and v is not None
    }
    from ..kernel.models.logic import Generic, UnresolvedClassClaim, VerbalPredicate
    if isinstance(fact, (Generic, UnresolvedClassClaim)):
        fields["perspective"] = fact.provenance.temporal_perspective
        fields["scope"] = "class tendency" if isinstance(fact, Generic) else "unresolved class reading"
        fields = {key: value for key, value in fields.items() if value != ""}
    if isinstance(getattr(fact, "pred", None), VerbalPredicate):
        scoped = fields.pop("pred")
        fields.update(pred=scoped.pop("phrase"), **scoped,
                      perspective=fact.provenance.temporal_perspective)
    payload = {
        "type": type(fact).__name__,
        "fields": fields,
        "source": fact.provenance.source,
        "sentence": fact.provenance.sentence,
    }
    if link := fact.provenance.retention_scope:
        payload["retention_scope"] = _jsonable(vars(link))
    if group := fact.provenance.group_scope:
        payload["group_scope"] = _jsonable(vars(group))
    if reading := fact.provenance.class_reading:
        payload["premise_reading"] = _jsonable(vars(reading))
    ratios = {k: exact_value(v) for k, v in fields.items() if exact_value(v)}
    if ratios:
        payload["exact_fields"] = ratios
    if fact.provenance.assumption:
        payload["scope"] = "question-assumption"
    payload.update(fact.comparison_evidence())
    if fact.provenance.attribution is not None:
        payload["attribution"] = fact.provenance.attribution.to_dict()
    source_ref = _identifier_source_json(
        source_index, fact.provenance.source
    )
    if source_ref is not None:
        payload["source_ref"] = source_ref
    return payload


def _reading_review_targets(
    results: list[Any],
    registry: Registry,
    source_index: SourceIndex | None = None,
    *, reading=None,
) -> list[dict]:
    """Deduplicate the ordinary matcher results for explicit UI selection."""

    if getattr(reading, "operand_span", None) and reading.assumption:
        return []
    premise_results = [
        result
        for result in results
        if result.match.rule.generation != "safety"
    ]
    targets = []
    for rule_id in sorted(
        {result.match.rule.id for result in premise_results}
    ):
        selected = [
            result
            for result in premise_results
            if result.match.rule.id == rule_id
        ]
        choices, shadowed = review_occurrences(selected, premise_results, registry)
        rule = selected[0].match.rule
        target = {
            "rule_id": rule_id,
            "description": rule.description,
            "status": "shadowed" if shadowed else "matched",
        }
        source_ref = _identifier_source_json(source_index, rule_id)
        if source_ref is not None:
            target["source_ref"] = source_ref
        if len(selected) == 1:
            targets.append(target)
        else:
            for result in choices:
                targets.append({**target, "target_units": list(result.match.consumed),
                                "bindings": _bindings(result)})
    return targets


def _serialize_token_units(match: Any) -> dict[str, dict[str, Any]]:
    """Serialize trace-captured Match.token_units as path -> {uids, surface}."""
    raw = getattr(match, "token_units", None) or {}
    return {
        ".".join(str(part) for part in path): {
            "uids": [unit.uid for unit in units],
            "surface": " ".join(unit.surface for unit in units),
        }
        for path, units in sorted(raw.items())
    }


def _serialize_slot_bindings(slots: dict[str, Any]) -> dict[str, str]:
    return {
        name: (
            " ".join(unit.surface for unit in value)
            if isinstance(value, tuple)
            else value.surface
        )
        for name, value in sorted(slots.items())
    }


def _reading_machine_matches(
    results: list[Any],
    registry: Registry,
    *,
    reading: Any = None,
    semantic_facts: list[dict[str, Any]] | None = None,
    source_index: SourceIndex | None = None,
) -> list[dict[str, Any]]:
    """Exact ordinary premise matches for inspecting rule bindings and overlap."""

    ordinary = [
        result
        for result in results
        if result.match.rule.generation != "safety"
    ]
    uid_to_idx = (
        {unit.uid: index for index, unit in enumerate(reading.units)}
        if reading is not None
        else {}
    )
    sent_idx = reading.sentence_index if reading is not None else None
    fact_list = semantic_facts or []

    out: list[dict[str, Any]] = []
    for result in sorted(
        ordinary,
        key=lambda item: (
            item.match.rule.id,
            item.match.consumed,
            tuple(sorted(item.match.slots)),
        ),
    ):
        shadowed_by = sorted({
            other.match.rule.id
            for other in ordinary
            if other is not result and subsumes(other.match, result.match, registry)
        })
        rule_id = result.match.rule.id
        consumed = list(result.match.consumed)
        unit_indices = sorted(
            uid_to_idx[uid] for uid in consumed if uid in uid_to_idx
        )
        emitted_fact_ids = (
            [
                fact["id"]
                for fact in fact_list
                if fact.get("source") == rule_id
                and (sent_idx is None or fact.get("sentence") == sent_idx)
            ]
            if not shadowed_by
            else []
        )
        entry: dict[str, Any] = {
            "rule_id": rule_id,
            "description": result.match.rule.description,
            "bindings": _serialize_slot_bindings(result.match.slots),
            "consumed": consumed,
            "unit_indices": unit_indices,
            "token_units": _serialize_token_units(result.match),
            "shadowed": bool(shadowed_by),
            "shadowed_by": shadowed_by,
            "emitted_fact_ids": emitted_fact_ids,
        }
        if (operand := getattr(reading, "operand_span", None)) and result.match.rule.match["sentence"][0].syntax:
            entry["bindings"] = dict(operand.fields)
        narrowings = getattr(result.match, "sub_sense_narrowings", None)
        if narrowings:
            entry["sub_sense_narrowings"] = {
                str(uid): list(senses) for uid, senses in sorted(narrowings.items())
            }
        source_ref = _identifier_source_json(source_index, rule_id)
        if source_ref is not None:
            entry["source_ref"] = source_ref
        out.append(entry)
    return out


def _reading_safety_interceptions(
    results: list[Any],
    registry: Registry,
    source_index: SourceIndex | None = None,
) -> list[dict]:
    """Expose only fact-free guards not superseded by an ordinary premise."""

    ordinary = [
        result
        for result in results
        if result.match.rule.generation != "safety"
    ]
    surviving = [
        result
        for result in results
        if result.match.rule.generation == "safety"
        and not any(
            subsumes(other.match, result.match, registry)
            for other in ordinary
        )
    ]
    interceptions = []
    for rule_id in sorted(
        {result.match.rule.id for result in surviving}
    ):
        rule = next(
            result.match.rule
            for result in surviving
            if result.match.rule.id == rule_id
        )
        interception = {
            "rule_id": rule_id,
            "description": rule.description,
            "status": "intercepted",
        }
        source_ref = _identifier_source_json(source_index, rule_id)
        if source_ref is not None:
            interception["source_ref"] = source_ref
        interceptions.append(interception)
    return interceptions


def _decision_json(decision, source_index: SourceIndex) -> dict[str, Any]:
    payload = decision.to_json()
    source_ref = _identifier_source_json(
        source_index, payload.get("rule_id")
    )
    if source_ref is not None:
        payload["source_ref"] = source_ref
    return payload


def _semantic_role(fact) -> str:
    """Classify epistemic origin without changing the FactStore contract."""
    source = fact.provenance.source
    if source.startswith(("knowledge/", "provider/", "reference/")):
        return "knowledge"
    if source.startswith(("synth/", "inference/")):
        return "derived"
    return "observed"


def _semantic_fact_json(
    fact,
    fact_id: str,
    source_index: SourceIndex | None = None,
) -> dict[str, Any]:
    payload = _fact_json(fact, source_index)
    payload.update({
        "id": fact_id,
        "role": _semantic_role(fact),
        # Atom is the deliberately opaque, exact phrase-keyed proposition.
        # Every other fact kind exposes named semantic fields.
        "representation": "exact" if type(fact).__name__ == "Atom" else "structured",
    })
    return payload


def _semantic_node_json(node) -> dict[str, Any]:
    return {"kind": node.kind, "fields": dict(node.fields)}


def _clarification_json(clarification) -> dict[str, Any] | None:
    if clarification is None:
        return None
    return {
        "prompt": clarification.prompt,
        **({"premise_id": clarification.premise_id} if clarification.premise_id else {}),
        "selected": clarification.selected,
        "options": [
            {
                "id": option.id,
                "label": option.label,
                "description": option.description,
                "query": _semantic_node_json(option.query),
            }
            for option in clarification.options
        ],
    }


def _semantic_json(
    result,
    ask=None,
    source_index: SourceIndex | None = None,
) -> dict[str, Any]:
    """Designer projection of typed facts and structured answer proof.

    This is a view over the result, never a second inference engine. The
    consumer owns proof construction; the server only assigns stable ids to
    its evidence so the UI can cross-link it to the semantic field.
    """
    facts = list(result.store.facts)
    fact_ids = {id(fact): f"f{i}" for i, fact in enumerate(facts)}
    fact_payloads = [
        _semantic_fact_json(fact, fact_ids[id(fact)], source_index)
        for fact in facts
    ]

    answer_proof = result.answer.proof
    clarification = result.answer.clarification
    selected_option = None
    if clarification is not None:
        selected_option = next(
            (
                option
                for option in clarification.options
                if option.id == clarification.selected
            ),
            None,
        )

    # Interpretation is caller-supplied question scope. Keep it separate
    # from evidence and the journal of resolved discourse references.
    scope = {}
    if clarification is not None:
        scope["interpretation"] = {
            "status": "confirmed" if selected_option else "pending",
            "selected": clarification.selected,
            "label": selected_option.label if selected_option else None,
            "query": _semantic_node_json(selected_option.query) if selected_option else None,
        }
    if answer_proof is not None:
        query = _semantic_node_json(answer_proof.query)
    elif selected_option is not None:
        query = _semantic_node_json(selected_option.query)
    elif clarification is not None:
        query = {
            "kind": "Ambiguous",
            "fields": {"interpretations": len(clarification.options)},
        }
    elif ask is not None:
        query = {"kind": "Ask", "fields": dict(ask[1])}
    else:
        query = None
    proof = None
    if answer_proof is not None:
        steps = []
        for i, step in enumerate(answer_proof.inspection_steps()):
            evidence = []
            for fact in step.evidence:
                fact_id = fact_ids.get(id(fact))
                if fact_id is None:
                    # Defensive fallback for a future proof over a fact copied
                    # out of the store: equality is exact for frozen Facts.
                    fact_id = next(
                        (
                            fact_ids[id(candidate)]
                            for candidate in facts
                            if candidate == fact
                        ),
                        None,
                    )
                evidence.append({
                    "id": fact_id,
                    **_fact_json(fact, source_index),
                    "role": _semantic_role(fact),
                    "representation": (
                        "exact" if type(fact).__name__ == "Atom" else "structured"
                    ),
                })
            step_payload = {
                "id": f"p{i}",
                "rule": step.rule,
                "conclusion": _semantic_node_json(step.conclusion),
                "evidence": evidence,
                "detail": step.detail,
            }
            source_ref = _identifier_source_json(source_index, step.rule)
            if source_ref is not None:
                step_payload["source_ref"] = source_ref
            steps.append(step_payload)
        proof = {
            **scope,
            "query": _semantic_node_json(answer_proof.query),
            **({"assumptions": assumption_records(result.answer)} if result.answer.assumptions else {}),
            "steps": steps,
            "status": (
                "proved" if result.answer.committed else "undetermined"
            ),
        }

    return {
        **scope,
        "query": query,
        "interpretations": (
            [
                {
                    "id": option.id,
                    "label": option.label,
                    "description": option.description,
                    "query": _semantic_node_json(option.query),
                    "selected": option.id == clarification.selected,
                }
                for option in clarification.options
            ]
            if clarification is not None else []
        ),
        "facts": fact_payloads,
        "proof": proof,
        "roles": {
            "observed": "asserted by a reader from a source sentence",
            "knowledge": "supplied by an explicitly enabled knowledge source",
            "derived": "produced by a named inference from other facts",
        },
    }


def _observation_json(obs) -> dict[str, Any]:
    """One deictic resolution: who asked, from where, over what, and what happened.

    This is the channel that records what the engine THREW AWAY. A decline mutates
    nothing, so it is invisible to the Decision trace — but the declines are where all
    the information is.
    """
    return {
        "source": obs.source,  # shares vocabulary with fact.source AND decision.kind
        "dimension": obs.dimension,
        "metric": obs.metric,
        "round": obs.round,
        "attempts": obs.attempts,
        "origo": {
            "sentence": obs.origo.sentence,
            "span": list(obs.origo.span) if obs.origo.span else None,
            "moment": obs.origo.moment,
            "locus": obs.origo.locus,
        },
        "filters": list(obs.filters),
        "constraints": [asdict(link) for link in obs.constraints],
        "assignment": asdict(obs.assignment) if obs.assignment is not None else None,
        "candidates": [
            {
                "key": c.key,
                "dimension": c.dimension,
                # null whenever the candidate genuinely has no coordinate. Most sites
                # resolve over bare measure/entity strings; the viewer must draw those
                # unanchored rather than invent a position for them.
                "sentence": c.sentence,
                "span": list(c.span) if c.span else None,
                "ref": f"unit:{c.uid}" if c.uid is not None else None,
                "data_uid": (
                    f"{c.sentence}:{c.uid}"
                    if c.uid is not None and c.sentence is not None
                    else None
                ),
                "distance": c.distance,
                "eliminated_by": c.eliminated_by,
                **({"binding_block": c.binding_block} if c.binding_block else {}),
                **({"roles": [asdict(role) for role in c.roles]} if c.roles else {}),
            }
            for c in obs.candidates
        ],
        "outcome": obs.outcome,
        "winner": obs.winner,
        "arbitration": obs.arbitration,
        "reason": obs.reason,
    }


def _nominal_card(reading, unit, quantities):
    features = unit.features
    sentence = reading.sentence_index
    card = {
        "surface": unit.surface, "data_uid": f"{sentence}:{unit.uid}",
        "status": ("conflict" if features.get("number_conflict") else features.get("number") or "unresolved"),
        "sources": list(features.get("number_sources", ())),
    }
    if features.get("value_kind") == "count":
        card["count"] = features["value"]
    if features.get("existential_description"):
        card["existential"] = True
    verb = features.get("event_singleton")
    if verb is not None and any(q.provenance.sentence == sentence and q.provenance.predicate_uid == verb
                                and unit.uid in q.provenance.footprint and q.value == 1 for q in quantities):
        card["event_count"] = 1
        card["predicate_uid"] = f"{sentence}:{verb}"
    if features.get("reference_options"):
        card["candidates"] = list(features["reference_options"])
        card["choice"] = features["nominal_choice"]
    if features.get("owner"):
        card["owner"] = features["owner"]
    if reading.assumption:
        card["assumption"] = True
    return card


def _field_json(result, registry=None) -> dict[str, Any]:
    """Project retained reference evidence and its original source coordinates."""
    from .field import field_evidence
    from ..kernel.calendar_choices import weekdays
    evidence = field_evidence(result, registry)
    frame = result.document.calendar if result.document else None
    readings = result.premises + ([result.question] if result.question else [])
    quantities = [
        f for f in result.store.facts if type(f).__name__ == "Quantity"
    ]
    event_times = [
        f for f in result.store.facts if type(f).__name__ == "EventTime"
    ]
    before = [f for f in result.store.facts if type(f).__name__ == "Before"]

    from ..kernel.participant_scope import participant_roles
    from ..kernel.model import MeasuredContentChange
    roles = {u: items for r in readings for u, items in participant_roles(r, registry).items()} if registry else {}
    candidates = {(c.sentence, c.uid) for obs in (result.log.journal.observations if result.log.journal else ())
                  if obs.dimension == "person" for c in obs.candidates}
    effects = {(f.provenance.sentence, event.actor_span)
               for f in result.store.by_kind(MeasuredContentChange)
               if (event := f.provenance.attribution) and event.possible_actors}
    continuation = any(a.id == "same-giver-continuation" for a in result.answer.assumptions)

    def attribution(reading, unit):
        if not unit.features.get("actor_options"):
            return None
        if reading is result.question and (actor := unit.features.get("question_actor")):
            return f"Payer identified for this change question only ({actor})"
        if (reading.sentence_index, unit.span) in effects:
            return "Measurement established independently of the actor"
        if any(role in ("actor", "comparison-actor") for role, _ in unit.features.get("event_roles", ())):
            return ("Giver assumed for this question only" if continuation else
                    "Transfer requires a supported giver")
        return "Actor unresolved"

    person = [
        {
            "key": u.features.get("lemma", u.features.get("fold")),
            "surface": u.surface,
            "uid": u.uid,
            "sentence": r.sentence_index,
            "span": list(u.span),
            "data_uid": f"{r.sentence_index}:{u.uid}",
            "roles": [asdict(item) for item in roles.get(u, ())],
            "attribution": attribution(r, u),
        }
        for r in readings
        for u in r.units
        if (u.sense() == "name" or (r.sentence_index, u.uid) in candidates or u.features.get("actor_options"))
        and not u.features.get("class_location") and not u.features.get("local_binder")
    ]

    # DISCOURSE — measures and entities are bare strings. Their ONLY coordinate is the
    # sentence their facts came from, so they render as sentence BANDS, never spans.
    def _bands(attr: str) -> list[dict[str, Any]]:
        bands: dict[str, set[int]] = {}
        for q in quantities:
            key = getattr(q, attr, None)
            if key is None:
                continue
            bands.setdefault(str(key), set()).add(q.provenance.sentence)
        return [
            {"key": k, "sentences": sorted(v)} for k, v in sorted(bands.items())
        ]

    # TIME has two deliberately separate representations. Quantity.time remains an
    # opaque surface label used only for equality. EventTime carries a pack-declared
    # signed relative coordinate; Before records every strict pair supported by those
    # coordinates. Never infer an order for the opaque labels.
    time_labels = sorted({q.time for q in quantities if getattr(q, "time", None)})
    ordered_events = [
        {
            "event": fact.event,
            "entity": fact.entity,
            "verb": fact.verb,
            "object": fact.obj,
            "marker": fact.marker,
            "offset": fact.offset,
            "sentence": fact.provenance.sentence,
            "assumed": fact.provenance.assumption,
            "source": fact.provenance.source,
        }
        for fact in sorted(
            event_times,
            key=lambda item: (item.offset, item.provenance.sentence, item.event),
        )
    ]

    return {
        "narrative": [
            {
                "sentence": r.sentence_index,
                "is_question": result.question is r,
                "text": r.text,
            }
            for r in readings
        ],
        "person": {"candidates": person},
        "selection": {"counts": evidence["counts"], "failure": evidence["failure"]},
        "discourse": {
            "collections": [
                {**vars(row), "identity": _jsonable(vars(row.identity)),
                 "count": {**vars(row.count), "kind": row.count.kind}, "evidence": list(row.evidence)}
                for row in (result.log.collections.rows if result.log.collections else ())
            ],
            "nominal_numbers": [
                _nominal_card(r, u, quantities)
                for r in readings for u in r.units
                if u.features.get("number_sources") or u.features.get("existential_description")
                or u.features.get("nominal_choice") or "event_singleton" in u.features
            ],
            "groups": evidence["groups"],
            "assumptions": [record for record in assumption_records(result.answer)
                            if "sources" in record.get("scope", {}) and result.answer.committed],
            "measures": _bands("measure"),
            "entities": _bands("entity"),
        },
        "time": {
            "labels": time_labels,
            **({"calendar": {
                "weekday_index": frame.weekday, "sentences": list(frame.sentences),
                "weekday_options": [frame.weekday] if frame.weekday is not None else list(frame.weekdays),
                "weekday_names": weekdays(registry) if registry else {},
                "date": frame.reference_date.isoformat() if frame.reference_date else None,
                "year": frame.year, "month": frame.month, "day": frame.day,
                "conflict": frame.conflict, "conflicts": list(frame.conflicts),
                "decisions": frame.context.evidence,
                "confirmations": list(frame.context.confirmations()),
            }} if frame and frame.context and (frame.sentences or frame.reference_date
                                                or frame.context.evidence or frame.context.readings) else {}),
            "periods": evidence["periods"],
            "selections": [
                {**record, "sentence": result.question.sentence_index}
                for record in assumption_records(result.answer)
                if "scope" in record and "sources" not in record["scope"] and result.question and result.answer.committed
            ],
            "events": ordered_events,
            "before": [
                {"earlier": fact.earlier, "later": fact.later}
                for fact in before
            ],
            "ordered": bool(ordered_events),
            "note": "Calendar selection requires a relationship supported under every remaining origin. "
                    "Indices apply within their own sequence. "
                    "A comparison duration applies only to the standard event.",
        },
        "place": {
            "loci": evidence["loci"],
            "note": "Relations refer to the named landmark or event. No coordinates are inferred."
                    if evidence["loci"] else "No spatial relation was preserved.",
        },
    }


def pack_documents(project) -> list[dict]:
    """THE editable document set — the one definition the UI listing and the
    read/write allowlist both use.

    Never cached: `ServerState.reload()` can change the pack set, and an
    allowlist that outlived a reload would be a stale authority.
    """
    docs = []
    for pack in project.packs:
        root = pack.root.resolve()
        for path in sorted(pack.root.rglob("*.yaml")):
            # A SYMLINK OUT OF THE PACK IS NOT A PACK DOCUMENT. `rglob` happily
            # lists one, and because the request side resolves too, both would
            # resolve to the same target and membership would pass — so
            # resolve-and-compare alone does NOT contain the tree. A link
            # planted in a pack (deliberately or as a convenience) pointing at
            # `../../data/test.parquet` would otherwise expose TEST golds
            # through an allowlisted name.
            #
            # Membership guards the REQUEST; containment guards the LIST. Both,
            # and each does a job the other cannot.
            if not path.resolve().is_relative_to(root):
                continue
            docs.append({
                "pack": pack.name,
                "path": str(path),
                "name": str(path.relative_to(pack.root)),
            })
    return docs


def resolve_editable_doc(raw: str, project) -> Path | None:
    """The editable path for `raw`, or None if it is out of bounds.

    ⚠ THIS IS A FIREWALL BOUNDARY, not a convenience check, and it is a pure
    function so it can be tested without an HTTP stack — an unrunnable check on
    a boundary is no check.

    The previous version admitted anything under a pack root OR under the
    PROJECT root, and that second disjunct is the whole project directory —
    including `data/` (the DEV/TEST parquet) and `snapshots/`. The designer
    could therefore READ TEST items and OVERWRITE datasets and baselines over
    HTTP, defeating the DEV/TEST firewall `docs/methodology.md` is built around
    and putting silent corruption of a baseline one request away.

    Now it is an ALLOWLIST of exactly the pack YAML documents the UI is offered,
    compared on RESOLVED paths so a symlink out of the tree resolves to
    something not on the list. MEMBERSHIP, not containment: `..` traversal, a
    dataset, a snapshot, `project.yaml`, a non-YAML file inside a pack, and any
    not-yet-existing path all fail it.

    This costs the UI nothing: `app.js` only ever opens a path handed to it by
    `/api/project`, which is this same set.
    """
    path = Path(raw).resolve()
    allowed = {Path(d["path"]).resolve() for d in pack_documents(project)}
    return path if path in allowed else None


def trace_project(project: Project, body: TraceBody) -> dict[str, Any]:
    """Run the ordinary Designer trace for reading and review inspection."""

    registry = project.registry
    source_index = project.source_index
    try:
        with trace_pattern_positions():
            result = solve(
                body.text,
                registry,
                interpretation=body.interpretation,
                premise_readings=body.premise_readings,
                reference_date=body.reference_date,
                reference_year=body.reference_year,
            )
            ask = (
                match_ask(result.question, registry, store=result.store)
                if result.question
                else None
            )
    except Exception as exc:  # noqa: BLE001 — surface, don't 500
        return {
            "error": f"{type(exc).__name__}: {exc}",
            "traceback": traceback.format_exc()[-2000:],
        }
    readings = result.premises + ([result.question] if result.question else [])
    semantic_payload = _semantic_json(result, ask, source_index)
    semantic_facts = semantic_payload.get("facts") or []
    q_uid_to_idx = (
        {unit.uid: index for index, unit in enumerate(result.question.units)}
        if result.question is not None
        else {}
    )
    from ..generation.ask_generation import _json_value
    payload: dict[str, Any] = {
        "error": None,
        **({"question_frame": _json_value(result.question_frame.record())} if result.question_frame else {}),
        "question_status": result.question_status(),
        "answer": {
            "kind": result.answer.kind,
            "value": result.answer.value,
            **({"operation": result.answer.calculation_operation} if result.answer.calculation_operation else {}),
            **({"exact_value": result.answer.exact_value} if result.answer.exact_value else {}),
            "reason": result.answer.reason,
            "committed": result.answer.committed,
            **({"symbolic": result.answer.symbolic.public()} if result.answer.symbolic else {}),
            **({"structured": result.answer.structured} if result.answer.structured else {}),
            "clarification": _clarification_json(result.answer.clarification),
            "assumptions": assumption_records(result.answer),
            # Retention is selected against a premise in the sentence view.
            **({"can_review_assumptions": any(a.origin == "assumed" and a.policy != "retention_reading"
                                               for a in result.answer.assumptions)}
               if result.answer.assumptions else {}),
        },
        "veto": (
            {"guard": result.veto.guard, "reason": result.veto.reason}
            if result.veto is not None
            else None
        ),
        "rounds": result.document.rounds if result.document else 1,
        "premise_readings": [
            _jsonable(vars(choice)) for choice in result.document.reading_choices.values()
        ] if result.document else [],
        "ask": (
            {
                "id": ask[0].id,
                **({"ask_form": ask[0].question_form}
                   if ask[0].alternate_forms or ask[0].question_form != "default" else {}),
                "query": (
                    {
                        key: value
                        for key, value in ask[1].items()
                        if not key.startswith("__")
                    }
                    or None
                ),
                "bindings": _serialize_slot_bindings(ask[2].slots),
                "consumed": list(ask[2].consumed),
                "unit_indices": sorted(
                    q_uid_to_idx[uid] for uid in ask[2].consumed if uid in q_uid_to_idx
                ),
                "token_units": _serialize_token_units(ask[2]),
                "source_ref": (
                    form_source.to_json()
                    if (form_source := source_index.ask_forms.get((ask[0].id, ask[0].question_form)))
                    else _identifier_source_json(source_index, ask[0].id)
                ),
            }
            if ask is not None
            else None
        ),
        "sentences": [
            {
                "index": reading.sentence_index,
                "text": reading.text,
                "is_question": result.question is reading,
                **(
                    {"scope": "question-assumption"}
                    if reading.assumption
                    else {}
                ),
                "units": [_unit_json(unit) for unit in reading.units],
                "decisions": [
                    _decision_json(decision, source_index)
                    for decision in reading.decisions
                ],
                "review_targets": (
                    []
                    if result.question is reading or result.document is None
                    else _reading_review_targets(
                        result.document.rule_results.get(
                            reading.sentence_index,
                            [],
                        ),
                        registry,
                        source_index, reading=reading,
                    )
                ),
                "machine_matches": (
                    []
                    if result.question is reading or result.document is None
                    else _reading_machine_matches(
                        result.document.rule_results.get(
                            reading.sentence_index,
                            [],
                        ),
                        registry,
                        reading=reading,
                        semantic_facts=semantic_facts,
                        source_index=source_index,
                    )
                ),
                "safety_interceptions": (
                    []
                    if result.question is reading or result.document is None
                    else _reading_safety_interceptions(
                        result.document.rule_results.get(
                            reading.sentence_index,
                            [],
                        ),
                        registry,
                        source_index,
                    )
                ),
            }
            for reading in readings
        ],
        "facts": [_fact_json(fact, source_index) for fact in result.store.facts],
        "semantic": semantic_payload,
        "collisions": [
            {
                "key": _jsonable(list(collision.key)),
                "a": collision.a_source,
                "b": collision.b_source,
                "a_value": _jsonable(collision.a_value),
                "b_value": _jsonable(collision.b_value),
            }
            for collision in result.store.collisions
        ],
        "agreement_ambiguities": [
            event.to_trace_event()
            for event in result.store.agreement_ambiguities
        ],
        "gaps": (
            [gap.describe() for gap in result.document.gaps]
            if result.document
            else []
        ),
        "deficiencies": result.deficiencies(),
        "deixis": {
            "observations": (
                [
                    _observation_json(observation)
                    for observation in result.log.journal.observations
                ]
                if result.log.journal is not None
                else []
            ),
            "field": _field_json(result, registry),
        },
    }
    payload["provenance_dag"] = build_provenance_dag(result, payload, source_index)
    return payload


def build_router(state: ServerState, *, background_reads: bool = False) -> APIRouter:
    router = APIRouter(prefix="/api")
    catalog_reads = ReadWorker()
    review_reads = ReadWorker()
    review_refresh = ReviewRefresh()
    explore_reads = ReadWorker()
    progress_lock = Lock()
    active_catalogues = {}

    @contextmanager
    def track_catalogue(progress_id, stage):
        if not progress_id:
            yield
            return

        def publish(snapshot):
            with progress_lock:
                active_catalogues[progress_id] = snapshot

        token = catalogue_progress.set(publish)
        try:
            publish(dict(stage=stage, completed=0, total=0))
            yield
        finally:
            catalogue_progress.reset(token)
            with progress_lock:
                active_catalogues.pop(progress_id, None)

    # Poll outside the serial catalogue worker, including while it holds a
    # long-running cold read. Only that read owns its transient snapshot.
    @router.get("/generation/exploration/progress")
    async def generation_progress(progress_id: ProgressId):
        with progress_lock:
            return active_catalogues.get(progress_id, {})

    def read_route(path, worker):
        def register(endpoint):
            router.get(path)(worker.wrap(endpoint) if background_reads else endpoint)
            return endpoint
        return register

    @router.get("/project")
    def project_info():
        project = state.project
        registry = project.registry
        docs = pack_documents(project)
        source_index = project.source_index
        sources = {}
        if source_index is not None:
            sources = {
                identifier: source.to_json()
                for identifier, source in {
                    **source_index.rules,
                    **source_index.asks,
                }.items()
            }
        return {
            "name": project.doc.name,
            "packs": [p.name for p in project.packs],
            "fingerprint": registry.fingerprint[:16],
            "registry_fingerprint": registry.fingerprint,
            "docs": docs,
            "has_suite": bool(project.doc.suite),
            "has_datasets": bool(project.doc.datasets),
            "impact_targets": (
                (["suite"] if project.doc.suite else [])
                + (["dev-train", "dev-holdout", "test"]
                   if project.doc.datasets else [])
            ),
            "rules": Catalogue(registry).premises,
            "safety_rules": [r.id for r in registry.rules if r.generation == "safety"],
            "asks": Catalogue(registry).asks,
            "sources": sources,
        }

    def _resolve_doc_path(raw: str) -> Path:
        path = resolve_editable_doc(raw, state.project)
        if path is None:
            raise HTTPException(403, "not an editable pack document")
        return path

    @router.get("/doc")
    def read_doc(path: str):
        p = _resolve_doc_path(path)
        if not p.exists():
            raise HTTPException(404, f"{path} not found")
        return {"path": path, "content": p.read_text()}

    @read_route("/editor/inspect", explore_reads)
    def editor_inspect(
        token: str = Query(min_length=1, max_length=256),
        hint: InspectHint = "auto",
    ):
        return state.editor_inspector().inspect(token, hint=hint)

    @router.post("/doc/syntax")
    def check_syntax(body: SyntaxBody):
        return {"problems": yaml_problems(body.content)}

    @router.put("/doc")
    def write_doc(body: DocBody):
        p = _resolve_doc_path(body.path)
        previous = p.read_text() if p.exists() else None
        p.write_text(body.content)
        error = state.reload()
        if error is not None:
            # roll back the file so the on-disk state matches the live registry
            if previous is not None:
                p.write_text(previous)
            else:
                p.unlink(missing_ok=True)
            state.reload()
            return {"ok": False, "error": error, "lint": []}
        findings = lint_overlaps(state.registry) + lint_checks(state.registry) + lint_templates(state.project.packs)
        return {
            "ok": True,
            "error": None,
            "fingerprint": state.registry.fingerprint[:16],
            "lint": [
                {"level": f.level, "code": f.code, "message": f.message}
                for f in findings
                if f.level != "info"
            ],
        }

    @router.post("/trace")
    def trace(body: TraceBody):
        return trace_project(state.project, body)

    @router.post("/analyze/near-miss")
    def analyze_near_miss(body: NearMissBody):
        try:
            reports = diagnose_near_misses(
                state.project,
                body.text,
                sentence_index=body.sentence_index,
                rule_id=body.rule_id,
                ask_form=body.ask_form,
                limit=body.limit,
                reference_year=body.reference_year,
                explore_index=state.explore_index(),
            )
        except UnknownExplorationTarget as exc:
            raise HTTPException(404, str(exc)) from exc
        return {
            "sentence_index": body.sentence_index,
            "rule_id": body.rule_id,
            "reports": reports,
        }

    @router.post("/analyze/perturb")
    def analyze_perturb(body: PerturbBody):
        try:
            return perturb_sentence(
                state.project,
                body.text,
                sentence_index=body.sentence_index,
                unit_uid=body.unit_uid,
                custom_words=body.custom_words,
                reference_year=body.reference_year,
                explore_index=state.explore_index(),
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @read_route("/explore/search", explore_reads)
    def explore_search(
        mode: ExploreMode, q: str = Query(default="", max_length=256),
    ):
        return {"suggestions": state.explore_index().suggestions(q, mode)}

    @read_route("/explore/category", explore_reads)
    def explore_category(
        name: str = Query(min_length=1, max_length=256),
        related: str | None = Query(default=None, max_length=256),
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=20, ge=1, le=50),
    ):
        try:
            return state.explore_index().category(name, related=related, offset=offset, limit=limit)
        except UnknownExplorationTarget as exc:
            raise HTTPException(404, str(exc)) from exc

    @read_route("/explore/rule", explore_reads)
    def explore_rule(
        id: str = Query(min_length=1, max_length=256),
    ):
        try:
            return state.explore_index().rule(id)
        except UnknownExplorationTarget as exc:
            raise HTTPException(404, str(exc)) from exc

    @read_route("/explore/blueprint", explore_reads)
    def explore_blueprint(
        id: str = Query(min_length=1, max_length=256),
        ask_form: str | None = Query(default=None, max_length=256),
        reference_year: int | None = Query(default=None, ge=1, le=9999),
    ):
        try:
            return build_rule_blueprint(
                state.project,
                state.explore_index(),
                id,
                ask_form=ask_form,
                reference_year=reference_year,
            )
        except UnknownExplorationTarget as exc:
            raise HTTPException(404, str(exc)) from exc

    @router.post("/explore/blueprint/map")
    def explore_blueprint_map(body: BlueprintMapBody):
        try:
            return map_sentence_to_blueprint(
                state.project,
                state.explore_index(),
                body.rule_id,
                body.text,
                sentence_index=body.sentence_index,
                ask_form=body.ask_form,
                reference_year=body.reference_year,
            )
        except UnknownExplorationTarget as exc:
            raise HTTPException(404, str(exc)) from exc

    @read_route("/explore/mathematics", explore_reads)
    def explore_mathematics():
        from ..kernel.calculations.capabilities import inventory

        return {"operations": inventory(state.project.registry.notation)}

    @read_route("/explore/matrix", explore_reads)
    def explore_matrix(
        table: MatrixTable = "selectional_roles",
        role: str | None = Query(default=None, max_length=64),
        q: str = Query(default="", max_length=256),
        scope: MatrixScope = "subtree",
        include_shared_cols: bool = False,
        pin_row: str | None = Query(default=None, min_length=1, max_length=256),
        pin_col: str | None = Query(default=None, min_length=1, max_length=256),
        limit: int = Query(default=24, ge=4, le=60),
    ):
        try:
            return build_compatibility_matrix(
                state.project,
                state.explore_index(),
                table=table,
                role=role,
                query=q,
                scope=scope,
                include_shared_cols=include_shared_cols,
                pin_row=pin_row,
                pin_col=pin_col,
                limit=limit,
            )
        except UnknownExplorationTarget as exc:
            raise HTTPException(404, str(exc)) from exc

    @read_route("/explore/prism", explore_reads)
    def explore_prism(
        word: str = Query(min_length=1, max_length=256),
        reference_year: int | None = Query(default=None, ge=1, le=9999),
    ):
        try:
            return build_sense_prism(
                state.project,
                state.explore_index(),
                word,
                reference_year=reference_year,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @read_route("/explore/rule/similar", explore_reads)
    def explore_rule_similar(
        id: str = Query(min_length=1, max_length=256),
        min_similarity: float = Query(default=0.65, ge=0.35, le=1.0),
        include_declared_templates: bool = False,
        limit: int = Query(default=25, ge=1, le=100),
    ):
        try:
            return find_similar_rules(
                state.project,
                id,
                min_similarity=min_similarity,
                include_declared_templates=include_declared_templates,
                limit=limit,
            )
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @read_route("/explore/rule/align", explore_reads)
    def explore_rule_align(
        a: str = Query(min_length=1, max_length=256),
        b: str = Query(min_length=1, max_length=256),
    ):
        try:
            return align_rules(state.project, a, b)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.post("/explore/rule/behavioral-overlap")
    def explore_rule_behavioral_overlap(body: BehavioralOverlapBody):
        try:
            return probe_behavioral_overlap(
                state.project,
                body.rule_id,
                samples=body.samples,
            )
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @read_route("/explore/patterns/clusters", explore_reads)
    def explore_pattern_clusters(
        kind: RuleKind = "premise",
        bucket: Literal["all", "merge_template", "cross_domain_twin", "subsumption"] = "all",
        hide_declared_templates: bool = True,
        cross_file_only: bool = False,
        min_similarity: float = Query(default=0.80, ge=0.58, le=1.0),
        q: str = Query(default="", max_length=256),
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=30, ge=1, le=100),
    ):
        return find_rule_clusters(
            state.project,
            kind=kind,
            bucket=bucket,
            hide_declared_templates=hide_declared_templates,
            cross_file_only=cross_file_only,
            min_similarity=min_similarity,
            query=q,
            offset=offset,
            limit=limit,
        )

    @read_route("/explore/patterns/motifs", explore_reads)
    def explore_pattern_motifs(
        kind: Literal["all", "premise", "ask"] = "all",
        min_rules: int = Query(default=5, ge=2, le=100),
        q: str = Query(default="", max_length=256),
        limit: int = Query(default=40, ge=1, le=100),
    ):
        return find_rule_motifs(
            state.project,
            kind=kind,
            min_rules=min_rules,
            query=q,
            limit=limit,
        )

    @read_route("/explore/patterns/symmetry", explore_reads)
    def explore_pattern_symmetry(
        axis: SymmetryAxis = "dimension",
        q: str = Query(default="", max_length=256),
        limit: int = Query(default=30, ge=1, le=100),
    ):
        return build_symmetry_matrix(
            state.project,
            axis=axis,
            query=q,
            limit=limit,
        )

    @read_route("/explore/patterns/consolidation", explore_reads)
    def explore_pattern_consolidation(
        min_similarity: float = Query(default=0.75, ge=0.58, le=1.0),
        q: str = Query(default="", max_length=256),
        limit: int = Query(default=40, ge=1, le=100),
        offset: Annotated[int, Query(ge=0)] = 0,
    ):
        return find_consolidation_targets(
            state.project,
            offset=offset,
            min_similarity=min_similarity,
            query=q,
            limit=limit,
        )

    @router.post("/explore/patterns/draft-template")
    def explore_pattern_draft_template(body: DraftTemplateBody):
        try:
            return draft_template_abstraction(state.project, body.rule_ids)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @read_route("/explore/templates", explore_reads)
    def explore_templates(
        pack: str | None = Query(default=None, max_length=128),
        kind: Literal["all", "premise", "ask"] = "all",
        include_local: bool = False,
        q: str = Query(default="", max_length=256),
        limit: int = Query(default=80, ge=1, le=200),
    ):
        return list_template_catalog(
            state.project,
            pack=pack,
            kind=kind,
            include_local=include_local,
            query=q,
            limit=limit,
        )

    @router.post("/explore/patterns/draft-shared-template")
    def explore_pattern_draft_shared_template(body: DraftSharedTemplateBody):
        try:
            return draft_shared_template_migration(
                state.project,
                body.rule_ids,
                library_rel_path=body.library_rel_path,
                template_name=body.template_name,
            )
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @read_route("/explore/graph", explore_reads)
    def explore_graph(
        root_kind: ExploreMode,
        root_id: str = Query(min_length=1, max_length=256),
        depth: int = Query(default=1, ge=1, le=2),
        include_forms: bool = False,
        rule_kind: ExploreRuleKind = "all",
        word_view: ExploreWordView = "focused",
        route: ExploreRoute = "all",
        edge_families: str | None = Query(default=None, max_length=512),
        reference_year: int | None = Query(default=None, ge=1, le=9999),
        max_nodes: int = Query(default=60, ge=10, le=200),
        max_edges: int = Query(default=140, ge=10, le=400),
        bucket_limit: int = Query(default=12, ge=3, le=50),
        expand_bucket: str | None = Query(default=None, max_length=128),
        offset: int = Query(default=0, ge=0),
    ):
        families = (
            [item.strip() for item in edge_families.split(",") if item.strip()]
            if edge_families is not None
            else None
        )
        try:
            return state.explore_index().graph(
                root_kind,
                root_id,
                depth=depth,
                include_forms=include_forms,
                rule_kind=rule_kind,
                word_view=word_view,
                route=route,
                edge_families=families,
                reference_year=reference_year,
                max_nodes=max_nodes,
                max_edges=max_edges,
                bucket_limit=bucket_limit,
                expand_bucket=expand_bucket,
                offset=offset,
            )
        except UnknownExplorationTarget as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @read_route("/explore/word", explore_reads)
    def explore_word(
        word: str = Query(min_length=1, max_length=256),
        include_forms: bool = False,
        kind: ExploreRuleKind = "all",
        route: ExploreRoute = "all",
        view: ExploreWordView = "all",
        reference_year: int | None = Query(default=None, ge=1, le=9999),
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=20, ge=1, le=50),
    ):
        try:
            return state.explore_index().word(
                word, include_forms=include_forms, kind=kind, route=route, view=view,
                offset=offset, limit=limit, reference_year=reference_year,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.post("/explore/verify")
    def explore_verify(body: ExploreUseInput):
        catalog = state.explore_index()
        try:
            result = catalog.check_use(body)
        except StaleExploration as exc:
            raise HTTPException(409, str(exc)) from exc
        except UnknownExplorationTarget as exc:
            raise HTTPException(404, str(exc)) from exc
        except (ArithmeticError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc
        if state.project is not catalog.project and state.registry.fingerprint != catalog.fingerprint:
            raise HTTPException(409, "The project changed during verification. Refresh the word results.")
        return result

    def _target_items(target: str, *, spend_test_look: bool = False) -> list[dict] | None:
        if target == "suite":
            return state.project.suite_items() or None
        if state.project.doc.datasets:
            return state.project.dataset_items(target, spend_test_look=spend_test_look)
        return None

    @router.post("/impact")
    def impact(body: ImpactBody):
        """The firewall, enforced in the tool itself:
        - suite / dev-train: fully inspectable (per-item outcomes returned)
        - dev-holdout: a DELTA GATE — bucket counts + opaque item ids only
        - test: aggregates only, requires spend_test_look, lands in the ledger
        """
        target = body.target
        if target == "test" and not body.spend_test_look:
            return {"error": "TEST is one-look and aggregate-only — tick "
                             "'spend the TEST look' to spend it (ledgered)"}
        try:
            items = _target_items(target, spend_test_look=body.spend_test_look)
        except ValueError as exc:
            return {"error": str(exc)}
        if not items:
            return {"error": f"no items for target {target!r}"}

        if not state.run_lock.acquire(blocking=False):
            return {"error": "a bench run is already in progress — wait for it to finish"}
        try:
            report = run_suite(items, state.registry)
        finally:
            state.run_lock.release()
        report = report.with_dev_review(state.project.doc, target)
        snapshot = report.to_snapshot()
        inspectable = target in ("suite", "dev-train")

        if target == "test":
            from ..harness.firewall import record_test_look

            record_test_look(
                state.project.snapshots_dir / "test-ledger.jsonl",
                state.registry.fingerprint, report.aggregates(),
            )
            return {
                "error": None, "target": target,
                "aggregates": report.aggregates(),
                "items": None, "diff": None,
                "note": "TEST look SPENT and recorded in snapshots/test-ledger.jsonl "
                        "— a precision drop vs your last look means REVERT",
            }

        d = None
        baseline = state.baselines.get(target)
        if baseline is not None:
            dd = snapshot_diff(baseline, snapshot)
            d = {
                "solved": dd.solved, "broke": dd.broke,
                "decl_to_wrong": dd.decl_to_wrong, "wrong_to_decl": dd.wrong_to_decl,
                "verdict": dd.verdict(),
            }
        return {
            "error": None,
            "target": target,
            "aggregates": report.aggregates(),
            "items": (
                {
                    r.id: {"outcome": r.outcome, "expected": _jsonable(r.expected),
                           "got": _jsonable(r.got), "reason": r.reason[:120],
                           **({"approval": report.approvals[r.id].model_dump(mode="json")}
                              if report.approvals and r.id in report.approvals else {})}
                    for r in report.results
                    if r.outcome in ("wrong", "errored") or target == "suite"
                }
                if inspectable else None
            ),
            "diff": d,
            "has_baseline": baseline is not None,
            "note": None if inspectable else
                    "dev-holdout is a delta gate: buckets only, ids are opaque "
                    "— diagnose classes on dev-train, never tune to these items",
        }

    @router.post("/baseline")
    def set_baseline(body: ImpactBody):
        if body.target == "test":
            return {"error": "TEST has no baseline — the ledger is its history"}
        try:
            items = _target_items(body.target)
        except ValueError as exc:
            return {"error": str(exc)}
        if not items:
            return {"error": f"no items for target {body.target!r}"}
        if not state.run_lock.acquire(blocking=False):
            return {"error": "a bench run is already in progress — wait for it to finish"}
        try:
            report = run_suite(items, state.registry)
        finally:
            state.run_lock.release()
        state.baselines[body.target] = report.to_snapshot()
        report = report.with_dev_review(state.project.doc, body.target)
        return {"error": None, "target": body.target, "aggregates": report.aggregates()}

    @router.get("/lint")
    def lint():
        findings = lint_overlaps(state.registry) + lint_checks(state.registry) + lint_templates(state.project.packs)
        return [
            {"level": f.level, "code": f.code, "message": f.message}
            for f in findings
        ]

    @read_route("/generation/rules", catalog_reads)
    def generation_rules(progress_id: ProgressId = None):
        try:
            with track_catalogue(progress_id, "premises"):
                rules = list_rule_availability(state.project)
        except GenerationError as exc:
            raise HTTPException(422, str(exc)) from exc
        premise_rules = [rule for rule in rules if rule.generation != "safety"]
        safety_rules = [rule for rule in rules if rule.generation == "safety"]
        return {
            "rules": [rule.to_json() for rule in premise_rules],
            "safety_rules": [rule.to_json() for rule in safety_rules],
            "supported": sum(rule.supported for rule in premise_rules),
            "total": len(premise_rules),
            "safety_total": len(safety_rules),
        }

    @read_route("/generation/asks", catalog_reads)
    def generation_asks(include_evidence: bool = True, progress_id: ProgressId = None):
        project = state.project
        try:
            with track_catalogue(progress_id, "asks"):
                asks = list_ask_availability(project)
            evidence = ask_review_evidence(project) if include_evidence else None
        except GenerationError as exc:
            raise HTTPException(422, str(exc)) from exc
        composable = {form.id for form in project.registry.ask_forms if form.generation.scenario
                      and any(step.review_fields for step in form.generation.scenario.steps)} if asks else set()
        composable.update(a.id for a in asks if a.forms and a.supports("validated_premises"))
        if evidence is None:
            return {
                "asks": [dict(ask.to_json(), composition=ask.id in composable) for ask in asks],
                "supported": sum(ask.supported for ask in asks),
                "total": len(asks),
            }
        target_counts = evidence["targets"]
        return {
            "asks": [
                {
                    **ask.to_json(),
                    "composition": ask.id in composable,
                    **target_counts.get(
                        ask.id,
                        {"groups": 0, "validated_groups": 0, "valid_reviews": 0},
                    ),
                }
                for ask in asks
            ],
            "supported": sum(ask.supported for ask in asks),
            "total": len(asks),
            "evidence": evidence["summary"],
        }

    @read_route("/generation/evidence-worklist", review_reads)
    def generation_evidence_worklist(ask_id: str | None = None):
        from ..generation.evidence_worklist import evidence_worklist

        try:
            return evidence_worklist(state.project, ask_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @read_route("/generation/mathematics", review_reads)
    def generation_mathematics(ask_id: str, seed: int = 17):
        from ..generation.mathematics_coverage import operation_coverage

        try:
            return operation_coverage(state.project, ask_id, seed=seed)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @read_route("/generation/composition", review_reads)
    def generation_composition(ask_id: str, exhaustive: bool = False):
        from ..generation.diversity import SEEDS, summary

        try:
            rows = composition_coverage(state.project, ask_id, seeds=SEEDS, exhaustive=exhaustive)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        totals = summary(rows)
        if exhaustive:
            from ..generation.composition_audit import audit_summary

            totals["verification"] = audit_summary(rows)
        return {"forms": rows, "summary": totals}

    @router.post("/generation/ask")
    def generation_ask(body: AskGenerationBody):
        seed = secrets.randbits(53) if body.seed is None else body.seed
        with state.generation_lock:
            try:
                candidate = generate_ask_scenario(
                    state.project,
                    ask_id=body.ask_id,
                    ask_form=body.ask_form,
                    generation_path=body.generation_path,
                    seed=seed,
                    scenario_mode=body.scenario_mode,
                    interpretation=body.interpretation,
                    reference_year=body.reference_year,
                    locked_bindings=body.locked_bindings,
                )
            except GenerationError as exc:
                if exc.diagnostics:
                    from fastapi.responses import JSONResponse
                    return JSONResponse({"detail": str(exc), "diagnostics": exc.diagnostics}, status_code=422)
                raise HTTPException(422, str(exc)) from exc
        return candidate.to_json()

    @read_route("/generation/exploration", catalog_reads)
    def generation_exploration(view: Literal["full", "workbench"] = "full", progress_id: ProgressId = None):
        try:
            with track_catalogue(progress_id, "history"):
                status = exploration_status(state.project, include_placements=False)
        except GenerationError as exc:
            raise HTTPException(422, str(exc)) from exc
        if view == "workbench":
            # The browser needs filter tags and coverage counts. Encode the
            # many probe-to-rule relationships as indices into this response.
            fields = (
                "id", "generation", "supported", "status", "generated_count",
                "failed_count", "reviewed_count", "validated_count",
                "structural_covered", "structural_total",
            )
            tags = ("phenomena", "categories", "fact_types", "slot_types")
            rules = status["rules"]
            rule_indices = {rule["id"]: index for index, rule in enumerate(rules)}
            status["rules"] = [
                {
                    **{field: rule[field] for field in fields},
                    "profile": {tag: rule["profile"][tag] for tag in tags},
                }
                for rule in rules
            ]
            for filler in status["fillers"]:
                filler["compatible_rule_indices"] = [
                    rule_indices[rule_id] for rule_id in filler.pop("compatible_rules")
                ]
        return status

    @router.post("/generation/candidate")
    def generation_candidate(body: GenerationCandidateBody):
        seed = secrets.randbits(53) if body.seed is None else body.seed
        with state.generation_lock:
            selection = None
            event = None
            try:
                if body.generation_mode == "strict":
                    selection = choose_exploration_target(
                        state.project,
                        rule_id=body.rule_id,
                        filler_identity=body.filler_identity,
                        seed=seed,
                        objective=body.objective,
                        filters=tuple(body.filters),
                    )
                    candidate = generate_candidate(
                        state.project,
                        rule_id=selection.rule_id,
                        seed=seed,
                        locked_bindings=selection.locked_bindings,
                        generation_mode="strict",
                        structural_target=selection.target_signature,
                    )
                    event = append_exploration(
                        state.project, candidate, selection
                    )
                elif body.generation_mode == "lexical_boundary":
                    if body.filler_identity is not None:
                        raise GenerationError(
                            "focused lexicon probes are strict-mode coverage; "
                            "clear the probe before using lexical boundary mode"
                        )
                    if body.filters or body.objective != "least_attempted_rule":
                        raise GenerationError(
                            "structural objectives and filters apply to strict "
                            "coverage; clear them before using lexical boundary "
                            "mode"
                        )
                    candidate = generate_candidate(
                        state.project,
                        rule_id=body.rule_id,
                        seed=seed,
                        generation_mode="lexical_boundary",
                    )
                else:
                    if body.filler_identity is not None or body.filters:
                        raise GenerationError(
                            "safety-boundary generation does not use premise "
                            "lexicon probes or structural filters"
                        )
                    candidate = generate_candidate(
                        state.project,
                        rule_id=body.rule_id,
                        seed=seed,
                        generation_mode="safety_boundary",
                    )
            except GenerationError as exc:
                if selection is not None and body.generation_mode == "strict":
                    append_exploration_failure(
                        state.project,
                        selection,
                        seed=seed,
                        error=str(exc),
                    )
                raise HTTPException(422, str(exc)) from exc
        return {
            **candidate.to_json(),
            "exploration_event_id": event["id"] if event is not None else None,
            "exploration_probe": (
                selection.probe if selection is not None else None
            ),
            "exploration_objective": (
                selection.objective if selection is not None else None
            ),
            "exploration_filters": (
                list(selection.filters) if selection is not None else []
            ),
            "exploration_target_signature": (
                selection.target_signature if selection is not None else None
            ),
            "structural_signatures": (
                event["structural_signatures"] if event is not None else []
            ),
        }

    @router.post("/generation/from-reading")
    def generation_from_reading(body: GenerationReadingBody):
        try:
            candidate = (
                promote_reading_candidate(
                    state.project,
                    rule_id=body.rule_id,
                    sentence=body.sentence, target_units=tuple(body.target_units),
                    context_before=tuple(body.context_before), context_after=tuple(body.context_after),
                )
                if body.rule_id is not None
                else promote_sentence_review_candidate(
                    state.project,
                    sentence=body.sentence,
                )
            )
        except GenerationError as exc:
            raise HTTPException(422, str(exc)) from exc
        return candidate.to_json()

    @router.post("/generation/retest")
    def generation_retest(body: GenerationRetestBody):
        try:
            candidate = retest_candidate(
                state.project,
                rule_id=body.rule_id,
                sentence=body.sentence,
                seed=body.seed,
                target_units=tuple(body.target_units),
                requested_bindings=body.requested_bindings,
                attempts=body.attempts,
                origin=body.origin,
                generation_mode=body.generation_mode,
                lexical_relaxations=tuple(body.lexical_relaxations),
                context_before=tuple(body.context_before),
                context_after=tuple(body.context_after),
            )
        except GenerationError as exc:
            raise HTTPException(422, str(exc)) from exc
        return candidate.to_json()

    @router.post("/generation/minimal-pair")
    def generation_minimal_pair(body: GenerationMinimalPairBody):
        with state.generation_lock:
            try:
                candidate = generate_minimal_pair(
                    state.project,
                    rule_id=body.rule_id,
                    base_seed=body.base_seed,
                    original_bindings=body.original_bindings,
                    reroll_slot=body.reroll_slot,
                )
                event = append_exploration(state.project, candidate)
            except GenerationError as exc:
                raise HTTPException(422, str(exc)) from exc
        return {
            "reroll_slot": body.reroll_slot,
            "locked_bindings": {
                slot: surface
                for slot, surface in body.original_bindings.items()
                if slot != body.reroll_slot
            },
            "candidate": candidate.to_json(),
            "exploration_event_id": event["id"],
        }

    @router.post("/generation/hypotheses")
    def generation_hypotheses(body: GenerationHypothesisBody):
        try:
            candidate = retest_candidate(
                state.project,
                rule_id=body.rule_id,
                sentence=body.sentence,
                seed=body.seed,
                target_units=tuple(body.target_units),
                requested_bindings=body.requested_bindings,
                attempts=body.attempts,
                origin=body.origin,
                generation_mode=body.generation_mode,
                lexical_relaxations=tuple(body.lexical_relaxations),
                context_before=tuple(body.context_before),
                context_after=tuple(body.context_after),
            )
        except GenerationError as exc:
            raise HTTPException(422, str(exc)) from exc
        hypotheses = derive_hypotheses(
            candidate,
            verdict=body.verdict,
            defects=body.defects,
        )
        return {
            "candidate": candidate.to_json(),
            "hypotheses": [
                hypothesis.model_dump() for hypothesis in hypotheses
            ],
            "detail": (
                None
                if hypotheses
                else (
                    "No mechanical hypothesis is available for the selected "
                    "defect and current matcher evidence."
                )
            ),
        }

    @router.post("/generation/review")
    def generation_review(body: ReviewRecord):
        record = _review_action(lambda: append_review(state.project, body))
        return {"ok": True, "review": record}

    def review_page(project, limit, offset, view, *, replay_current, recorded=None, issues=None):
        bounded = max(1, min(limit, 500))
        start = max(0, offset)
        history = (read_review_history(project, 100_000) if recorded is None
                   else [dict(row) for row in recorded])
        regressions = issues or {}
        if replay_current:
            regressions = grouped_replay_issues(
                ask_review_evidence(project), premise_review_evidence(project),
            )
            # Only ungrouped reviews still need an independent replay here.
            for review in history:
                if (
                    review["id"] not in regressions
                    and review.get("review_status") != "resolved"
                    and not review.get("resolves")
                    and review.get("verdict") == "valid"
                    and not review_needs_attention(review)
                ):
                    replay = review_replay(project, review)
                    if replay["status"] == "regressed":
                        regressions[review["id"]] = replay["detail"]
        for review in history:
            review["attention_reasons"] = review_attention_reasons(review)
            if outcome := review_safety_outcome(review):
                review["safety_outcome"] = outcome
            if regressions.get(review["id"]):
                review["attention_reasons"].append({
                    "code": "regressed", "source": "current_replay",
                    "detail": regressions[review["id"]],
                })
        if view == "attention":
            history = [
                review
                for review in history
                if review.get("review_status") != "resolved"
                and review["attention_reasons"]
            ]
        page = history[start : start + bounded]
        for review in page:
            target = review.get("target_rule")
            if target is None and isinstance(review.get("ask_scenario"), dict):
                target = review["ask_scenario"].get("target_ask")
            source_ref = _identifier_source_json(
                project.source_index,
                target,
            )
            if source_ref is not None:
                review["source_ref"] = source_ref
        return {
            "reviews": page,
            "total": len(history),
            "offset": start,
            "limit": bounded,
        }

    @router.get("/generation/review-panel")
    def generation_review_panel(
        view: Literal["attention", "archive", "validated"] = "attention",
        limit: int = 100, offset: int = 0, since: str = "",
    ):
        return review_refresh.panel(state.project, review_page, view=view, limit=limit,
                                    offset=offset, since=since)

    @read_route("/generation/history", review_reads)
    def generation_history(
        limit: int = 100, offset: int = 0,
        view: Literal["attention", "archive"] = "archive",
    ):
        return review_page(state.project, limit, offset, view, replay_current=True)

    @router.get("/generation/recorded-history")
    def generation_recorded_history(
        limit: int = 100, offset: int = 0,
        view: Literal["attention", "archive"] = "archive",
    ):
        return review_page(state.project, limit, offset, view, replay_current=False)

    @read_route("/generation/review-evidence", review_reads)
    def generation_review_evidence():
        return review_evidence(state.project)

    @router.patch("/generation/review/{review_id}")
    def generation_review_edit(review_id: str, body: ReviewEditBody):
        # a correction APPENDS; the superseded record stays on disk
        with state.generation_lock:
            try:
                record = update_review(
                    state.project,
                    review_id,
                    body.verdict,
                    body.note,
                    body.hypotheses,
                    body.interpretation,
                    body.suggested_rule,
                    body.interpretation_judgment,
                    body.result_judgment,
                    body.naturalness,
                    "naturalness" in body.model_fields_set,
                )
            except KeyError as exc:
                raise HTTPException(404, f"no live review {review_id}") from exc
        return {"ok": True, "review": record}

    def _review_action(call):
        with state.generation_lock:
            try:
                return call()
            except KeyError as exc:
                raise HTTPException(404, "Review changed or was excluded; reload the review history.") from exc
            except ReviewWorkflowConflict as exc:
                raise HTTPException(409, str(exc)) from exc
            except (GenerationError, ValueError) as exc:
                raise HTTPException(422, str(exc)) from exc

    @router.post("/generation/review/{review_id}/premises")
    def generation_review_premises(review_id: str):
        return {"drafts": _review_action(lambda: extract_premises(state.project, review_id))}

    @router.post("/generation/review/{review_id}/retest")
    def generation_review_retest(review_id: str):
        return _review_action(lambda: retest_saved_review(state.project, review_id))

    @router.post("/generation/review/{review_id}/evidence")
    def generation_review_updated_evidence(review_id: str, body: UpdatedEvidenceBody):
        record = _review_action(lambda: record_updated_evidence(state.project, review_id, body))
        return {"ok": True, "review": record}

    @router.post("/generation/review/{review_id}/resolve")
    def generation_review_resolve(review_id: str, body: ReviewResolutionBody):
        def close_review():
            review = saved_review(state.project, review_id)
            if review["review_status"] == "resolved":
                raise ReviewWorkflowConflict("This review is already resolved.")
            if not body.note.strip():
                raise ValueError("Describe why this issue can be closed.")
            return resolve_review(
                state.project, review_id, body.note.strip(), replacement_review_id=body.replacement_review_id,
            )
        return {"ok": True, "review": _review_action(close_review)}

    @router.post("/author/word-suggest")
    def author_word_suggest(body: AuthorWordSuggestBody):
        try:
            return suggest_word_placement(
                state.project,
                body.word,
                analogues=body.analogues,
                senses=body.senses,
                sentences=body.sentences,
                include_internal=body.include_internal,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.post("/author/word-preview")
    def author_word_preview(body: AuthorWordPreviewBody):
        try:
            return preview_word_addition(
                state.project,
                body.word,
                senses=body.senses,
                categories=body.categories,
                plural=body.plural,
                verb_forms=body.verb_forms,
                canary_limit=body.canary_limit,
                specimen_count=body.specimen_count,
                run_canary=body.run_canary,
            )
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.post("/author/dry-run-ripple")
    def author_dry_run_ripple(body: AuthorDryRunRippleBody):
        try:
            return preview_dry_run_ripple(
                state.project,
                body.overrides,
                canary_limit=body.canary_limit,
                specimen_count=body.specimen_count,
                run_canary=body.run_canary,
            )
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.post("/author/apply-patch")
    def author_apply_patch(body: AuthorApplyPatchBody):
        resolved: list[tuple[Path, str]] = []
        for raw, content in body.overrides.items():
            path = _resolve_doc_path(raw)
            resolved.append((path, content))
        with state.doc_lock:
            previous: dict[Path, str | None] = {
                path: (path.read_text(encoding="utf-8") if path.exists() else None)
                for path, _ in resolved
            }
            try:
                for path, content in resolved:
                    path.write_text(content, encoding="utf-8")
                error = state.reload()
            except Exception as exc:  # noqa: BLE001
                error = f"{type(exc).__name__}: {exc}"
            if error is not None:
                for path, old in previous.items():
                    if old is not None:
                        path.write_text(old, encoding="utf-8")
                    else:
                        path.unlink(missing_ok=True)
                state.reload()
                return {"ok": False, "error": error, "written": [], "lint": []}
            findings = lint_checks(state.registry) + lint_templates(state.project.packs)
            return {
                "ok": True,
                "error": None,
                "fingerprint": state.registry.fingerprint[:16],
                "written": [str(path) for path, _ in resolved],
                "lint": [
                    {"level": f.level, "code": f.code, "message": f.message}
                    for f in findings
                    if f.level != "info"
                ],
            }

    @router.post("/author/triage-passage")
    def author_triage_passage(body: AuthorTriageBody):
        try:
            return triage_passage(
                state.project,
                body.text,
                expected_value=body.expected_value,
                expect_decline=body.expect_decline,
                reference_year=body.reference_year,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @read_route("/author/packs", explore_reads)
    def author_packs():
        packs_out = []
        for p in state.project.packs:
            root_res = p.root.resolve()
            rule_files = [
                {
                    "path": str(rp),
                    "rel": rp.relative_to(root_res).as_posix() if rp.is_relative_to(root_res) else rp.name,
                }
                for rp in p.rule_doc_paths
            ]
            packs_out.append({
                "name": p.name,
                "requires": list(p.manifest.requires),
                "rule_files": rule_files,
            })
        return {"packs": packs_out}

    @router.post("/author/check-draft")
    def author_check_draft(body: AuthorCheckDraftBody):
        return check_draft_yaml(
            state.project,
            body.yaml_text,
            target_pack=body.target_pack,
            mode=body.mode,
            min_similarity=body.min_similarity,
            include_local_templates=body.include_local_templates,
            limit=body.limit,
            draft_filename=body.draft_filename,
        )

    @read_route("/author/palette", explore_reads)
    def author_palette(
        tier: Literal["entry", "internal", "all"] = "entry",
        root_sense: str | None = Query(default=None, max_length=64),
        q: str = Query(default="", max_length=128),
        limit: int = Query(default=150, ge=1, le=500),
    ):
        return list_authoring_palette(
            state.project,
            tier=tier,
            root_sense=root_sense,
            query=q,
            limit=limit,
        )

    @read_route("/author/word-card", explore_reads)
    def author_word_card(word: str = Query(min_length=1, max_length=128)):
        try:
            return build_word_card(
                state.project,
                word,
                explore_index=state.explore_index(),
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.post("/author/word-card/preview")
    def author_word_card_preview(body: AuthorWordCardPreviewBody):
        try:
            return preview_word_card_edits(
                state.project,
                body.word,
                add_categories=body.add_categories,
                remove_categories=body.remove_categories,
                add_senses=body.add_senses,
                plural=body.plural,
                canary_limit=body.canary_limit,
                run_canary=body.run_canary,
            )
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.post("/author/overlay-scaffold")
    def author_overlay_scaffold(body: AuthorOverlayScaffoldBody):
        try:
            return preview_overlay_pack(
                body.name,
                requires=body.requires,
                description=body.description,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.delete("/generation/review/{review_id}")
    def generation_review_delete(review_id: str):
        # a delete APPENDS a tombstone; nothing is removed from the ledger
        with state.generation_lock:
            try:
                record = delete_review(state.project, review_id)
            except KeyError as exc:
                raise HTTPException(404, f"no live review {review_id}") from exc
        return {"ok": True, "tombstone": record}

    return router
