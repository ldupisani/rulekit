"""Append-only, project-local human review history.

Corrections never rewrite the file. Editing a review appends a new record
carrying `supersedes`, and deleting one appends a record carrying
`tombstones`; `read_reviews` folds those chains into the current state. The
designer therefore gets ordinary edit/delete behaviour while the ledger stays
append-only and every prior human verdict remains recoverable from disk.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..data.project import Project
from ..kernel.engine import analyze, solve
from ..kernel.model import _jsonable
from ..kernel.patterns import interpreted_query, match_ask
from .ask_verification import AskVerification, verification_changes
from .proof_checks import PROOF_MESSAGES
from .candidate import canonical_ask_form, AskScenarioMode, GenerationMode, LexicalRelaxation, safety_outcome


DefectKind = Literal[
    "premise_too_broad",
    "premise_too_narrow",
    "wrong_category_membership",
    "wrong_lexical_sense",
    "wrong_morphology_agreement",
    "inappropriate_optional_branch",
    "missing_cross_slot_constraint",
    "sentence_ungrammatical",
    "semantically_implausible",
    "intended_rule_did_not_fire",
    "another_rule_interfered",
    "generator_realization_defect",
    "intended_ask_did_not_fire",
    "incorrect_query_binding",
    "irrelevant_premise_evidence",
    "incorrect_answer",
    "incorrect_decline",
    "scenario_not_minimal",
    "unexpected_fact",
    "incorrect_fact_field",
    "missing_fact_context",
    "other",
]

InterpretationJudgment = Literal[
    "correct", "incorrect", "unclear", "not_reviewed"
]
ResultJudgment = Literal[
    "correct_answer",
    "correct_decline",
    "correct_facts",
    "incorrect",
    "unclear",
    "not_applicable",
    "not_reviewed",
]
NaturalnessJudgment = Literal["preferred", "acceptable", "marginal"]

_REVIEW_EVIDENCE_ROWS_CACHE: dict[
    tuple[str, int, int], tuple[tuple[dict, ...], tuple[dict, ...]]
] = {}
_ASK_EVIDENCE_CACHE: dict[tuple[str, int, int, str], dict[str, Any]] = {}
_PREMISE_EVIDENCE_CACHE: dict[tuple[str, int, int, str], dict[str, Any]] = {}
_VALIDATED_PREMISE_CACHE: dict[
    tuple[str, int, int, str, frozenset[str], bool], tuple[dict[str, Any], ...]
] = {}
_REVIEW_REPLAY_CACHE: dict[str, dict] = {}


class SourceLocation(BaseModel):
    """A bounded source pointer copied from the project source index."""

    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=2000)
    line: int = Field(ge=1)
    column: int = Field(ge=1)
    kind: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=512)


class FactDerivationEvidence(BaseModel):
    """The bounded declarative template and bindings shown beside a fact."""

    model_config = ConfigDict(extra="forbid")

    templates: dict[str, Any] = Field(default_factory=dict, max_length=64)
    bindings: dict[str, str] = Field(default_factory=dict, max_length=64)


class FactEvidence(BaseModel):
    """The exact emitted fact selected when a human records a defect."""

    model_config = ConfigDict(extra="forbid")

    type: str = Field(min_length=1, max_length=128)
    fields: dict[str, Any] = Field(default_factory=dict, max_length=64)
    source: str = Field(min_length=1, max_length=256)
    sentence: int = Field(ge=-1)
    source_ref: SourceLocation | None = None
    derivation: FactDerivationEvidence | None = None
    scope: dict[str, str | bool | None] | None = None


class PremiseAttachment(BaseModel):
    """The sentence, exact premise row, or emitted fact under review.

    The public name predates fact-level review and remains stable for ledger
    compatibility.
    """

    model_config = ConfigDict(extra="forbid")

    kind: Literal["sentence", "rule", "token", "where", "fact"]
    index: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _index_matches_kind(self) -> "PremiseAttachment":
        if self.kind == "sentence" and self.index is not None:
            raise ValueError("a sentence attachment has no premise index")
        if self.kind != "sentence" and self.index is None:
            raise ValueError("a non-sentence attachment requires an index")
        return self


class ReviewDefect(BaseModel):
    """One human-selected defect and the evidence surface it concerns."""

    model_config = ConfigDict(extra="forbid")

    kind: DefectKind
    attachment: PremiseAttachment
    fact: FactEvidence | None = None

    @model_validator(mode="after")
    def _fact_matches_attachment(self) -> "ReviewDefect":
        fact_kinds = {
            "unexpected_fact",
            "incorrect_fact_field",
            "missing_fact_context",
        }
        if self.kind in fact_kinds and self.attachment.kind != "fact":
            raise ValueError("a fact defect must be attached to an emitted fact")
        if self.attachment.kind == "fact" and self.fact is None:
            raise ValueError("a fact attachment requires the emitted fact snapshot")
        if self.attachment.kind != "fact" and self.fact is not None:
            raise ValueError("only a fact attachment may carry a fact snapshot")
        return self


class HypothesisRecord(BaseModel):
    """One advisory, source-linked debugging hypothesis."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=128)
    kind: str = Field(min_length=1, max_length=128)
    claim: str = Field(min_length=1, max_length=2000)
    observations: list[str] = Field(min_length=1, max_length=16)
    premise: PremiseAttachment
    sources: list[SourceLocation] = Field(default_factory=list, max_length=32)
    note: str = Field(default="", max_length=4000)
    status: Literal["open", "confirmed", "rejected", "inconclusive"] = "open"


class AskScenarioReviewEvidence(BaseModel):
    """The exact generated question, evidence, and solver result reviewed.

    Ask reviews pin the whole scenario rather than only its final question.
    The ordinary review lifecycle can therefore edit, resolve, or tombstone a
    verdict without ever reconstructing evidence from a later registry.
    """

    model_config = ConfigDict(extra="forbid")

    target_ask: str = Field(min_length=1, max_length=256)
    scenario_mode: AskScenarioMode
    ask_form: str | None = Field(default=None, min_length=1, max_length=256)
    verification: AskVerification | None = None
    question_frame: dict[str, Any] | None = None
    interpretation: str | None = Field(default=None, min_length=1, max_length=128)
    question: str = Field(min_length=1, max_length=2000)
    text: str = Field(min_length=1, max_length=8000)
    consumer: str | None = Field(default=None, min_length=1, max_length=128)
    query: dict[str, Any] = Field(default_factory=dict, max_length=64)
    premises: list[str] = Field(default_factory=list, max_length=8)
    premise_rules: list[str] = Field(default_factory=list, max_length=8)
    premise_review_ids: list[str | None] = Field(
        default_factory=list,
        max_length=8,
    )
    answer: dict[str, Any] = Field(default_factory=dict, max_length=64)
    answer_shape: str = Field(min_length=1, max_length=128)
    minimal: bool
    reference_year: int | None = Field(default=None, ge=1, le=9999)

    @model_validator(mode="after")
    def _scenario_is_self_consistent(self) -> "AskScenarioReviewEvidence":
        choice = (self.answer.get("clarification") or {}).get("selected")
        if choice != self.interpretation:
            raise ValueError("the reviewed interpretation must match the confirmed answer")
        if self.verification and (self.scenario_mode != "answerable" or not self.text.endswith(self.question)):
            raise ValueError("verification needs a complete answerable document ending in its question")
        if self.question not in self.text:
            raise ValueError("ask scenario text must contain its exact question")
        if len(self.premises) != len(self.premise_rules):
            raise ValueError(
                "ask scenario premise sentences and rule ids must align"
            )
        if self.premise_review_ids and len(self.premises) != len(
            self.premise_review_ids
        ):
            raise ValueError(
                "ask scenario premise sentences and review ids must align"
            )
        return self


class ScenarioOrigin(BaseModel):
    """A source occurrence is provenance, never a transferred judgment."""

    model_config = ConfigDict(extra="forbid")
    review_id: str = Field(min_length=1, max_length=128)
    sentence_index: int = Field(ge=0)
    # Surface preferences only. The new document must resolve every reference.
    forms: dict[str, list[str]] = Field(default_factory=dict, max_length=32)


class PremiseReviewEvidence(BaseModel):
    """The exact matcher and fact contract visible during premise review."""

    model_config = ConfigDict(extra="forbid")

    extracted_from: ScenarioOrigin | None = None
    target_units: list[int] = Field(default_factory=list, max_length=512)
    target_status: str = Field(min_length=1, max_length=64)
    target_bindings: dict[str, str] = Field(default_factory=dict, max_length=64)
    actual_rule_ids: list[str] = Field(default_factory=list, max_length=64)
    facts: list[dict[str, Any]] = Field(default_factory=list, max_length=64)
    collisions: list[dict[str, Any]] = Field(default_factory=list, max_length=32)
    deficiencies: list[str] = Field(default_factory=list, max_length=64)


class ReviewRecord(BaseModel):
    """The bounded request accepted from the designer."""

    model_config = ConfigDict(extra="forbid")

    candidate_id: str = Field(min_length=1, max_length=128)
    updates_review_id: str | None = Field(default=None, min_length=1, max_length=128)
    origin: Literal["generated", "reading", "verification"] = "generated"
    generation_mode: GenerationMode = "strict"
    lexical_relaxations: list[LexicalRelaxation] = Field(
        default_factory=list, max_length=16
    )
    review_kind: Literal["premise", "sentence", "ask"] = "premise"
    sentence: str = Field(min_length=1, max_length=2000)
    context_before: list[str] = Field(default_factory=list, max_length=8)
    context_after: list[str] = Field(default_factory=list, max_length=8)
    target_rule: str | None = Field(default=None, min_length=1, max_length=256)
    premise_evidence: PremiseReviewEvidence | None = None
    ask_scenario: AskScenarioReviewEvidence | None = None
    seed: int
    registry_fingerprint: str = Field(min_length=8, max_length=128)
    verdict: Literal["valid", "invalid", "unclear"]
    interpretation_judgment: InterpretationJudgment = "not_reviewed"
    result_judgment: ResultJudgment = "not_reviewed"
    naturalness: NaturalnessJudgment | None = None
    requested_bindings: dict[str, str] = Field(default_factory=dict, max_length=64)
    defects: list[ReviewDefect] = Field(default_factory=list, max_length=16)
    hypotheses: list[HypothesisRecord] = Field(default_factory=list, max_length=32)
    interpretation: str = Field(default="", max_length=4000)
    suggested_rule: str = Field(default="", max_length=4000)
    note: str = Field(default="", max_length=4000)

    @model_validator(mode="after")
    def _subject_matches_review_kind(self) -> "ReviewRecord":
        if (self.premise_evidence and self.premise_evidence.target_status == "ambiguous"
                and self.verdict == "valid"):
            raise ValueError("select a specific premise occurrence before validating")
        if self.review_kind == "premise" and self.target_rule is None:
            raise ValueError("a premise review requires a target rule")
        if self.review_kind != "premise" and self.premise_evidence is not None:
            raise ValueError("only a premise review may carry premise evidence")
        if self.review_kind != "premise" and self.target_rule is not None:
            raise ValueError("only a premise review can claim a target rule")
        if self.review_kind == "sentence" and self.origin != "reading":
            raise ValueError("a sentence review must originate in Reading")
        if self.origin == "verification" and not (
            self.review_kind == "ask" and self.ask_scenario and self.ask_scenario.verification
        ):
            raise ValueError("verification needs an independent ask contract")
        if self.review_kind == "ask":
            if self.origin not in {"generated", "verification"}:
                raise ValueError("an ask review must originate in Generate or verification")
            if self.ask_scenario is None:
                raise ValueError("an ask review requires pinned scenario evidence")
            if self.sentence != self.ask_scenario.question:
                raise ValueError("an ask review sentence must be its exact question")
        elif self.ask_scenario is not None:
            raise ValueError("only an ask review may carry ask scenario evidence")
        return self


def review_path(project: Project) -> Path:
    """The one durable review path; callers cannot supply another."""

    return project.root / "generation" / "reviews.jsonl"


def _legacy_id(record: dict) -> str:
    """A stable id for rows written before ids existed.

    Derived from the immutable pair, so the same historical row always folds
    to the same identity across reads — a random id would orphan any edit the
    moment the designer reloaded.
    """

    seed = f"{record.get('candidate_id', '')}|{record.get('timestamp', '')}"
    return "rev-" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]


def _append(project: Project, record: dict) -> dict:
    path = review_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, sort_keys=True) + "\n")
    return record


def _raw_reviews(project: Project) -> list[dict]:
    """Every record in write order, each guaranteed to carry an id."""

    path = review_path(project)
    if not path.exists():
        return []
    rows = []
    # A concurrent append may be visible before its final newline. Earlier
    # rows are complete and remain readable while a review is being written.
    for line in path.read_bytes().splitlines(keepends=True):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except (UnicodeDecodeError, json.JSONDecodeError):
            if line.endswith(b"\n"):
                raise
            break
        record.setdefault("id", _legacy_id(record))
        rows.append(record)
    return rows


def _fold(rows: list[dict]) -> list[dict]:
    """Collapse supersede/delete/resolve chains down to open records."""

    superseded = {r["supersedes"] for r in rows if r.get("supersedes")}
    tombstoned = {r["tombstones"] for r in rows if r.get("tombstones")}
    resolved = {r["resolves"] for r in rows if r.get("resolves")}
    return [
        r
        for r in rows
        # lifecycle markers are history, never open review work
        if not r.get("tombstones")
        and not r.get("resolves")
        and r["id"] not in superseded
        and r["id"] not in tombstoned
        and r["id"] not in resolved
    ]


def append_review(project: Project, review: ReviewRecord) -> dict:
    """Append a review and return the exact durable record."""

    if review.premise_evidence and review.premise_evidence.extracted_from:
        from .composition import check_extraction

        check_extraction(project, review)
    return _append(
        project,
        {
            **review.model_dump(),
            "id": "rev-" + uuid.uuid4().hex[:16],
            "project": project.doc.name,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    )


def update_review(
    project: Project,
    review_id: str,
    verdict: str,
    note: str,
    hypotheses: list[HypothesisRecord] | None = None,
    interpretation: str | None = None,
    suggested_rule: str | None = None,
    interpretation_judgment: InterpretationJudgment | None = None,
    result_judgment: ResultJudgment | None = None,
    naturalness: NaturalnessJudgment | None = None,
    update_naturalness: bool = False,
) -> dict:
    """Append a correction that supersedes `review_id`.

    Only a live record may be corrected: editing an already superseded or
    tombstoned row would silently resurrect it when the chain is folded.
    """

    current = {r["id"]: r for r in _fold(_raw_reviews(project))}
    previous = current.get(review_id)
    if previous is None:
        raise KeyError(review_id)
    corrected = {
        **{k: v for k, v in previous.items() if k not in {"id", "timestamp"}},
        "id": "rev-" + uuid.uuid4().hex[:16],
        "supersedes": review_id,
        "verdict": verdict,
        "note": note,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    if hypotheses is not None:
        corrected["hypotheses"] = [
            hypothesis.model_dump() for hypothesis in hypotheses
        ]
    if interpretation is not None:
        corrected["interpretation"] = interpretation
    if suggested_rule is not None:
        corrected["suggested_rule"] = suggested_rule
    if interpretation_judgment is not None:
        corrected["interpretation_judgment"] = interpretation_judgment
    if result_judgment is not None:
        corrected["result_judgment"] = result_judgment
    if naturalness is not None or update_naturalness:
        corrected["naturalness"] = naturalness
    return _append(
        project,
        corrected,
    )


def delete_review(project: Project, review_id: str) -> dict:
    """Append a tombstone hiding `review_id` from the folded history."""

    current = {
        r["id"]: r
        for r in (
            *_fold(_raw_reviews(project)),
            *read_review_history(project, 100_000),
        )
    }
    if review_id not in current:
        raise KeyError(review_id)
    return _append(
        project,
        {
            "id": "rev-" + uuid.uuid4().hex[:16],
            "tombstones": review_id,
            "project": project.doc.name,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    )


def review_target(row: dict) -> tuple[str, str | None]:
    scenario = row.get("ask_scenario")
    if scenario:
        return "ask", scenario.get("target_ask")
    return row.get("review_kind") or "premise", row.get("target_rule")


def resolve_review(
    project: Project, review_id: str, note: str = "", *, replacement_review_id: str | None = None,
) -> dict:
    """Append a visible resolution without changing the human judgment.

    Resolution is distinct from deletion: open-review gates stop replaying the
    row, but the Designer history keeps the exact sentence, verdict, defects,
    and note visible. A previously tombstoned row may be resolved so an agent
    can repair an accidental delete without rewriting the ledger.
    """

    rows = _raw_reviews(project)
    if any(row.get("resolves") == review_id for row in rows):
        raise KeyError(review_id)
    previous = next(
        (
            row
            for row in reversed(rows)
            if row.get("id") == review_id
            and not row.get("tombstones")
            and not row.get("resolves")
        ),
        None,
    )
    if previous is None:
        raise KeyError(review_id)
    if replacement_review_id is not None:
        replacement = next((r for r in read_review_history(project, 100_000)
                            if r["id"] == replacement_review_id), None)
        if (not replacement or replacement_review_id == review_id
                or not review_target(previous)[1]
                or review_target(replacement) != review_target(previous)
                or not _is_clean_valid_review(replacement)
                or review_replay(project, replacement)["status"] not in PASSING_REPLAYS):
            raise ValueError("Choose a different, passing review of this same rule as its replacement.")
    resolved_at = datetime.now(timezone.utc).isoformat()
    return _append(
        project,
        {
            **{key: value for key, value in previous.items() if key != "id"},
            "id": "rev-" + uuid.uuid4().hex[:16],
            "resolves": review_id,
            **({"replacement_review_id": replacement_review_id} if replacement_review_id else {}),
            "resolved_at": resolved_at,
            "resolution_note": note,
        },
    )


def read_reviews(project: Project, limit: int = 100) -> list[dict]:
    """Return the newest bounded slice of LIVE reviews, newest first.

    The bound applies after folding, so a heavily edited history still yields
    a full page of current records rather than a page of spent corrections.
    """

    return _fold(_raw_reviews(project))[-limit:][::-1]


def read_review_history(project: Project, limit: int = 100) -> list[dict]:
    """Return open and resolved reviews, while retaining true deletions.

    Resolution markers copy the immutable reviewed artefact so old Designer
    servers also render them. New callers receive an explicit status and never
    confuse the copied marker with open work.
    """

    rows = _raw_reviews(project)
    superseded = {row["supersedes"] for row in rows if row.get("supersedes")}
    tombstoned = {row["tombstones"] for row in rows if row.get("tombstones")}
    resolved_targets = {
        row["resolves"] for row in rows if row.get("resolves")
    }
    resolution_by_target = {
        row["resolves"]: row
        for row in rows
        if row.get("resolves") and row["id"] not in tombstoned
    }
    # Edited judgments get a new ID. Preserve the exact lineage so links made
    # before an edit or resolution still find their surviving endpoint.
    corrections = {row["id"]: row["supersedes"] for row in rows if row.get("supersedes")}
    history: list[dict] = []
    for row in rows:
        if row.get("tombstones") or row.get("resolves"):
            continue
        if row["id"] in superseded:
            continue
        resolved = resolution_by_target.get(row["id"])
        if resolved is not None:
            history.append({**resolved, "review_status": "resolved"})
        elif row["id"] in resolved_targets:
            # The resolution marker itself was tombstoned after verification;
            # do not resurrect the original review as open work.
            continue
        elif row["id"] not in tombstoned:
            history.append({**row, "review_status": "open"})
        else:
            continue
        cursor = row["id"]
        earlier = []
        while cursor in corrections and cursor not in earlier:
            cursor = corrections[cursor]
            earlier.append(cursor)
        if earlier:
            history[-1]["earlier_review_ids"] = earlier
    return history[-limit:][::-1]


def _ask_shape(review: dict) -> dict:
    scenario = review["ask_scenario"]
    payload = {
        "target_ask": scenario.get("target_ask"),
        "scenario_mode": scenario.get("scenario_mode"),
        "consumer": scenario.get("consumer"),
        "answer_shape": scenario.get("answer_shape"),
        "query_fields": sorted((scenario.get("query") or {}).keys()),
        "binding_fields": sorted((review.get("requested_bindings") or {}).keys()),
        "premise_rules": scenario.get("premise_rules") or [],
    }
    form = canonical_ask_form(scenario.get("ask_form"))
    if form != "default":
        payload["ask_form"] = form
    if scenario.get("interpretation"):
        payload["interpretation"] = scenario["interpretation"]
    return payload


def ask_review_signature(review: dict) -> str | None:
    """Return a vocabulary-independent structural key for one ask review.

    Exact words deliberately do not participate. Repeated judgments of the
    same declared ask branch therefore increase confidence in one coverage
    group instead of manufacturing thousands of apparent grammar shapes.
    """

    scenario = review.get("ask_scenario")
    if not isinstance(scenario, dict):
        return None
    payload = _ask_shape(review)
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return "askcov-" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16]


def split_review_history(history):
    """Select the same evidence for a live request or a pinned Designer snapshot."""
    ask_rows = tuple(
        review
        for review in history
        if isinstance(review.get("ask_scenario"), dict)
    )
    premise_rows = tuple(
        review
        for review in history
        if review.get("target_rule") is not None
        and review.get("generation_mode") != "safety_boundary"
        and (review.get("review_kind") or "premise") == "premise"
    )
    return ask_rows, premise_rows


def _review_evidence_rows(
    project: Project, *, key: tuple[str, int, int] | None = None,
) -> tuple[tuple[dict, ...], tuple[dict, ...]]:
    """Reuse non-deleted evidence until its append-only file changes.

    Resolution closes an inbox item but deliberately retains its reviewed
    artefact. Tombstones are the only lifecycle operation that removes a row
    from this evidence fold.
    """

    if key is None:
        key = _evidence_cache_key(project)[:3]
    if key[2] == 0:
        return (), ()
    cached = _REVIEW_EVIDENCE_ROWS_CACHE.get(key)
    if cached is not None:
        return cached
    history = read_review_history(project, limit=100_000)
    result = split_review_history(history)
    if len(_REVIEW_EVIDENCE_ROWS_CACHE) >= 8:
        _REVIEW_EVIDENCE_ROWS_CACHE.clear()
    _REVIEW_EVIDENCE_ROWS_CACHE[key] = result
    return result


def _evidence_cache_key(project: Project) -> tuple[str, int, int, str]:
    path = review_path(project)
    if not path.exists():
        return str(path.resolve()), 0, 0, project.registry.fingerprint
    stat = path.stat()
    return (
        str(path.resolve()),
        stat.st_mtime_ns,
        stat.st_size,
        project.registry.fingerprint,
    )


def _bounded_cache_store(cache: dict, key: tuple, value: Any) -> Any:
    if len(cache) >= 8:
        cache.clear()
    cache[key] = value
    return value


def _live_ask_reviews(project: Project) -> tuple[dict, ...]:
    # Compatibility name: these are live *evidence*, including resolved rows.
    return _review_evidence_rows(project)[0]


def _live_premise_reviews(project: Project) -> tuple[dict, ...]:
    return _review_evidence_rows(project)[1]


def review_safety_outcome(review: dict) -> str | None:
    if review.get("generation_mode") == "safety_boundary":
        return safety_outcome(review.get("premise_evidence") or {}, len(review.get("context_before") or ()))
    return None


def review_attention_reasons(review: dict) -> list[dict[str, str]]:
    """Explain the recorded problems used by both the inbox and evidence gate."""
    reasons = []

    def add(code: str, detail: str) -> None:
        reasons.append({"code": code, "detail": detail, "source": "recorded"})

    evidence = review.get("premise_evidence") or {}
    for deficiency in evidence.get("deficiencies") or []:
        add("reader_deficiency", str(deficiency))
    if evidence.get("collisions"):
        add("fact_collision", "The recorded reading contains conflicting facts.")
    outcome = review_safety_outcome(review)
    if outcome == "leaked":
        add("safety_leak", "The negative control admitted a premise or fact.")
    elif outcome == "missed":
        add("safety_missed", "The intended safety rule did not intercept the negative control.")
    elif not outcome and review.get("target_rule") and evidence:
        if evidence.get("target_status") not in {"matched", "shadowed"}:
            add("target_absent", f"The recorded target is {evidence.get('target_status')}.")
    for defect in review.get("defects") or []:
        add("reported_defect", str(defect["kind"]).replace("_", " "))
    for field, label in (
        ("verdict", "Verdict"),
        ("interpretation_judgment", "Interpretation"),
        ("result_judgment", "Answer or decline"),
    ):
        value = review.get(field)
        if value in {"invalid", "incorrect", "unclear"}:
            add(field, f"{label} was judged {value}.")
    return reasons


def review_needs_attention(review: dict) -> bool:
    """Verdict, interpretation, result, defects, and reader gaps are independent."""
    return bool(review_attention_reasons(review))


def _is_clean_valid_review(review: dict) -> bool:
    return review.get("verdict") == "valid" and not review_needs_attention(review)


def _is_resolved_review(review: dict) -> bool:
    return review.get("review_status") == "resolved" or bool(review.get("resolves"))


def _premise_shape(review: dict) -> dict:
    evidence = review.get("premise_evidence") or {}
    return {
        "target_rule": review["target_rule"],
        "generation_mode": review.get("generation_mode") or "strict",
        "binding_fields": sorted((review.get("requested_bindings") or {}).keys()),
        "context_before": len(review.get("context_before") or []),
        "context_after": len(review.get("context_after") or []),
        "fact_types": sorted(
            str(fact.get("type")) for fact in evidence.get("facts", [])
        ),
    }


def premise_review_signature(review: dict) -> str | None:
    target = review.get("target_rule")
    if not isinstance(target, str):
        return None
    payload = _premise_shape(review)
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return "premcov-" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16]


def premise_review_target_counts(project: Project) -> dict[str, int]:
    """Count durable positive premise evidence per declared target."""

    counts: dict[str, int] = {}
    for review in _live_premise_reviews(project):
        target = review.get("target_rule")
        if _is_clean_valid_review(review) and isinstance(target, str):
            counts[target] = counts.get(target, 0) + 1
    return counts


def _fact_contract(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    contracted = [
        {
            "type": fact.get("type"),
            "fields": fact.get("fields") or {},
            "source": fact.get("source"),
            "sentence": fact.get("sentence"),
            "attribution": fact.get("attribution"),
            **({"scope": fact["scope"]} if "scope" in fact else {}),
        }
        for fact in facts
    ]
    return sorted(
        contracted,
        key=lambda fact: json.dumps(fact, sort_keys=True, separators=(",", ":")),
    )


def occurrence_facts(facts, reading, *, source: int, destination: int):
    """Move an independent sentence, preserving its consumed predicate identities."""
    from ..kernel.event_evidence import event_id
    from ..kernel.model import EventTime, VerbalRelation

    events = {
        event_id(source, unit.uid): event_id(destination, unit.uid)
        for unit in reading.units if unit.features.get("pattern_consumed")
    }
    moved = []
    for fact in facts:
        if fact["sentence"] != source:
            raise ValueError("cannot relocate evidence belonging to another sentence")
        fields = fact["fields"]
        if fact["type"] in (EventTime.__name__, VerbalRelation.__name__) and fields.get("event"):
            event = fields["event"]
            if event not in events:
                raise ValueError("the event is not anchored to the same consumed predicate")
            fields = dict(fields, event=events[event])
        moved.append(dict(fact, sentence=destination, fields=fields))
    return moved


def _reviewed_facts_match(current: list[dict], expected: list[dict]) -> bool:
    added, lost = _fact_changes(current, expected)
    return not added and not lost


def _fact_changes(current: list[dict], expected: list[dict]) -> tuple[list[dict], list[dict]]:
    """Replay the captured contract, allowing typed references and empty defaults.

    This is not human approval of newly exposed identity data. Every recorded
    field, including any recorded identity, remains exact. A one-to-one match
    preserves duplicate facts and ignores serialization ordering only.
    """
    from dataclasses import MISSING, fields
    from typing import get_args, get_type_hints
    from ..kernel.patterns import _FACT_CLASSES
    from ..kernel.reference_identity import ReferenceIdentity
    from ..kernel.model import Provenance

    classes = {cls.__name__: cls for cls in _FACT_CLASSES.values()}
    nullable_required: dict[type, dict[str, None]] = {}

    def preserves_flat_constraints(old, new) -> bool:
        # Older rows have flat descriptor projections, not a complete identity.
        # Added nested ownership or local anchors may refine them but cannot
        # contradict a descriptor the reviewer already saw. Display equality
        # is checked directly, never parsed back into structural identity.
        return bool(
            old.head in (new.head, new.display())
            and (old.label is None or old.label == new.label)
            and set(old.qualifiers).issubset(new.qualifiers)
            and (old.owner is None or (new.owner is not None
                 and preserves_flat_constraints(old.owner, new.owner)))
        )

    def compatible(actual: dict, recorded: dict) -> bool:
        if any(actual[key] != recorded[key] for key in ("type", "source", "sentence", "attribution")):
            return False
        # Historical snapshots never recorded these distinctions. Once
        # captured, even a missing or undated perspective must replay exactly.
        if "scope" in recorded and recorded["scope"] != actual.get("scope"):
            return False
        now, before = actual["fields"], recorded["fields"]
        if any(key not in now or now[key] != value for key, value in before.items()):
            return False
        cls = classes.get(actual["type"])
        declared = {field.name: field.metadata["reference_for"] for field in fields(cls)
                    if "reference_for" in field.metadata} if cls else {}
        # Optional projections added to a fact schema are serialized even
        # when absent. Only an explicitly declared empty default means that
        # no evidence was added. A populated field still requires review.
        empty_defaults = {field.name for field in fields(cls) if field.default == ""} if cls else set()
        for key in now.keys() - before.keys():
            if key in empty_defaults and now[key] == "":
                continue
            role = declared.get(key)
            if role is None:
                return False
            try:
                ref = ReferenceIdentity.from_dict(now[key])
            except (TypeError, ValueError, KeyError):
                return False
            if (not ref.resolved or ref.to_dict() != now[key]
                    or now.get(role) not in (ref.head, ref.display())):
                return False
            try:
                # Reuse the fact type's own legacy adapter. In particular,
                # Relation's item qualifiers are not participant qualifiers.
                # FactEvidence omits null fields, including required nullable
                # ones such as an elided relation measure. Restore only those
                # explicitly nullable constructor fields, never missing data.
                if cls not in nullable_required:
                    hints = get_type_hints(cls)
                    nullable_required[cls] = {
                        item.name: None for item in fields(cls)
                        if item.default is MISSING and item.default_factory is MISSING
                        and type(None) in get_args(hints.get(item.name))
                    }
                flat_fact = cls(
                    provenance=Provenance(actual["source"], actual["sentence"]),
                    **(nullable_required[cls] | {
                        name: value for name, value in now.items() if name not in declared
                    }),
                )
                flat = getattr(flat_fact, key)
            except (TypeError, ValueError, KeyError):
                return False
            if flat is None or not preserves_flat_constraints(flat, ref):
                return False
        return True

    actual, recorded = _fact_contract(current), _fact_contract(expected)
    # Augmenting-path matching handles older rows with fewer identity fields
    # beside newer rows, without a greedy order-dependent assignment.
    edges = [[i for i, candidate in enumerate(actual) if compatible(candidate, row)]
             for row in recorded]
    assigned: dict[int, int] = {}

    def assign(row: int, seen: set[int]) -> bool:
        for candidate in edges[row]:
            if candidate in seen:
                continue
            seen.add(candidate)
            if candidate not in assigned or assign(assigned[candidate], seen):
                assigned[candidate] = row
                return True
        return False

    for row in range(len(recorded)):
        assign(row, set())
    matched = set(assigned.values())
    return ([fact for i, fact in enumerate(actual) if i not in assigned],
            [fact for i, fact in enumerate(recorded) if i not in matched])


def premise_changes(actual: dict, evidence: dict) -> list[str]:
    """Report independent differences, even when a reader and its facts change together."""
    changes = []
    if actual["target_status"] != evidence.get("target_status"):
        changes.append(f"Target changed from {evidence.get('target_status')} to {actual['target_status']}")
    if evidence.get("target_units") and list(actual.get("target_units") or ()) != evidence["target_units"]:
        changes.append("Target occurrence changed")
    if actual["target_bindings"] != evidence.get("target_bindings"):
        changes.append("Target bindings changed")
    now, before = actual["actual_rule_ids"], evidence.get("actual_rule_ids") or []
    if now != before:
        added = [r for r in now if r not in before]
        lost = [r for r in before if r not in now]
        if added:
            changes.append("Additional matches · " + ", ".join(added))
        if lost:
            changes.append("Lost matches · " + ", ".join(lost))
        if not added and not lost:
            changes.append("Match order or multiplicity changed")
    gained, missing = _fact_changes(actual["facts"], evidence.get("facts") or [])
    for label, facts in (("New evidence", gained), ("Missing evidence", missing)):
        for fact in facts:
            changes.append(f"{label} · {fact['type']} from {fact['source']} (sentence {fact['sentence'] + 1})"
                           if isinstance(fact.get("sentence"), int) and fact["sentence"] >= 0
                           else f"{label} · {fact['type']} from {fact['source']}")
    if now != before and not gained and not missing:
        changes.append("Recorded facts preserved")
    if list(actual["collisions"]) != (evidence.get("collisions") or []):
        changes.append("Collisions changed")
    if set(actual["deficiencies"]) - set(evidence.get("deficiencies") or []):
        changes.append("Additional reader deficiencies")
    return changes


def replay_premise_review(
    project: Project,
    review: dict,
    *,
    include_candidate: bool = False,
) -> dict[str, Any]:
    """Replay a pinned positive premise through the ordinary document path."""

    target = review.get("target_rule")
    if not isinstance(target, str):
        return {"status": "not_applicable", "detail": "not a premise review"}
    try:
        # Local import avoids making review schemas a dependency of the
        # premise generator while still using its one canonical retest path.
        from .sample import retest_candidate

        candidate = retest_candidate(
            project,
            rule_id=target,
            target_units=tuple((review.get("premise_evidence") or {}).get("target_units") or ()),
            sentence=str(review.get("sentence") or ""),
            seed=int(review.get("seed") or 0),
            requested_bindings=dict(review.get("requested_bindings") or {}),
            origin=str(review.get("origin") or "generated"),
            generation_mode=str(review.get("generation_mode") or "strict"),
            lexical_relaxations=tuple(
                LexicalRelaxation(**item)
                for item in review.get("lexical_relaxations") or []
            ),
            context_before=tuple(review.get("context_before") or []),
            context_after=tuple(review.get("context_after") or []),
        )
    except Exception as exc:
        return {
            "status": "regressed",
            "detail": f"replay failed: {type(exc).__name__}: {exc}",
        }
    evidence = review.get("premise_evidence")
    actual = candidate.to_json()
    changes = premise_changes(actual, evidence) if isinstance(evidence, dict) else []
    if actual.get("safety_outcome") == "leaked":
        changes.append("The negative control admitted a premise or fact")
    if candidate.target_status not in {"matched", "shadowed"}:
        changes.append(f"Reviewed target is now {candidate.target_status}")
    if candidate.collisions:
        changes.append("Current reading contains a collision")
    if changes:
        return {"status": "regressed", "detail": ". ".join(changes), "changes": changes}
    status = (
        "current"
        if review.get("registry_fingerprint") == project.registry.fingerprint
        else "machine_reconfirmed"
    )
    result: dict[str, Any] = {
        "status": status,
        "detail": ("Safety rule intercepted the negative control without admitting a fact."
                   if actual.get("safety_outcome") == "intercepted"
                   else "target premise and emitted facts replayed"),
    }
    if include_candidate:
        result["candidate"] = candidate.to_json()
    return result


def _linked_reviews(project, scenario):
    if (scenario.get("verification") or {}).get("removals") is None:
        return []
    ids = scenario.get("premise_review_ids") or ()
    wanted = set(ids)
    linked = {r["id"]: r for r in _live_premise_reviews(project) if r["id"] in wanted}
    return [linked.get(key) for key in ids]


def supplier_changes(project, scenario):
    """A reviewed combination cannot outlive a withdrawn or rebound supplier."""
    if (scenario.get("verification") or {}).get("removals") is None:
        return []
    sources = _linked_reviews(project, scenario)
    premises = scenario.get("premises", [])
    rules = scenario.get("premise_rules", [])
    ids = scenario.get("premise_review_ids", [])
    if (not sources or len(set(ids)) != len(sources) or len(sources) != len(premises)
            or len(rules) != len(premises)):
        return ["each premise requires its own reviewed occurrence"]
    for i, row in enumerate(sources):
        if (not row or row.get("replacement_review_id") or not _is_clean_valid_review(row)
                or row.get("generation_mode") != "strict" or row.get("context_after")
                or row.get("target_rule") != rules[i] or row["sentence"] != premises[i]):
            return [f"reviewed source {ids[i]} is unavailable or changed"]
        before = row.get("context_before") or []
        if (len(before) > i or before != premises[i-len(before):i]
                or review_replay(project, row)["status"] not in PASSING_REPLAYS):
            return [f"reviewed source {ids[i]} no longer replays in this context"]
    return []


def review_replay_key(project: Project, review: dict) -> str:
    """Identity includes the complete example, context and current grammar."""
    key = [str(project.root.resolve()), project.registry.fingerprint, review]
    if linked := _linked_reviews(project, review.get("ask_scenario") or {}):
        key.append(linked)
    return hashlib.sha256(json.dumps(
        key,
        sort_keys=True,
    ).encode()).hexdigest()


def compute_review_replay(project: Project, review: dict) -> dict:
    """Run the exact saved example without consulting a previous replay."""
    replay = replay_ask_review if review.get("ask_scenario") else replay_premise_review
    return replay(project, review)


def review_replay(project: Project, review: dict) -> dict:
    """Cache current replay per exact review, independently of coverage grouping."""
    key = review_replay_key(project, review)
    cached = _REVIEW_REPLAY_CACHE.get(key)
    if cached is not None:
        return cached
    result = compute_review_replay(project, review)
    # Keep a full curated replay warm across a single appended judgment.
    # Keys include the complete review, project and registry, never just a signature.
    if len(_REVIEW_REPLAY_CACHE) >= 4096:
        _REVIEW_REPLAY_CACHE.clear()
    _REVIEW_REPLAY_CACHE[key] = result
    return result


def _canonical_review(
    evaluate,
    rows: list[dict],
) -> tuple[dict | None, dict]:
    """Prefer natural exemplars that still replay; mark resolved failures retired."""
    preference = {"preferred": 0, "acceptable": 1, None: 2, "marginal": 3}
    ordered = sorted(rows, key=lambda row: str(row.get("timestamp") or ""), reverse=True)
    ordered.sort(key=lambda row: preference.get(row.get("naturalness"), 2))
    fallback = (None, {"status": "unvalidated", "detail": "no valid judgment"})
    unresolved_fallback: tuple[dict, dict] | None = None
    for index, row in enumerate(ordered):
        result = evaluate(row)
        if index == 0:
            fallback = row, result
        if result["status"] in {"current", "machine_reconfirmed"}:
            return row, result
        if unresolved_fallback is None and not _is_resolved_review(row):
            unresolved_fallback = row, result
    if unresolved_fallback is not None:
        return unresolved_fallback
    canonical, replay = fallback
    if canonical is not None and replay["status"] == "regressed":
        return canonical, {"status": "retired", "detail": replay["detail"]}
    return fallback


PASSING_REPLAYS = {"current", "machine_reconfirmed"}
HISTORICAL_REPLAYS = {"retired", "archived"}


def _group_evidence(evaluate, rows):
    """Keep the passing exemplar distinct from the health of individual reviews."""
    valid = [row for row in rows if _is_clean_valid_review(row)]
    canonical, replay = _canonical_review(evaluate, valid)
    if not valid and all(_is_resolved_review(row) for row in rows):
        replay = {"status": "archived", "detail": "Only resolved issues remain in this variation."}
    statuses, changes, alternatives = {}, {}, {}
    for row in rows:
        if not _is_clean_valid_review(row):
            status = "archived" if _is_resolved_review(row) else "unvalidated"
        else:
            result = replay if row is canonical else evaluate(row)
            status = result["status"]
            if result.get("alternatives"):
                alternatives[row["id"]] = result["alternatives"]
            if status == "regressed" and _is_resolved_review(row):
                status = "retired"
            if status in {"regressed", "retired"}:
                changes[row["id"]] = result["detail"]
        statuses[row["id"]] = status
    if replay["status"] == "retired" and "unvalidated" in statuses.values():
        canonical = None
        replay = {"status": "unvalidated", "detail": "An open review has no passing example."}
    return {
        "review_count": len(rows),
        "review_statuses": statuses,
        "review_changes": changes,
        **({"alternatives": alternatives} if alternatives else {}),
        "verdict_counts": {
            verdict: sum(row.get("verdict") == verdict for row in rows)
            for verdict in ("valid", "invalid", "unclear")
        },
        "naturalness_counts": {
            value: sum(row.get("naturalness") == value for row in valid)
            for value in ("preferred", "acceptable", "marginal")
        },
        "canonical_review_id": canonical.get("id") if canonical else None,
        "resolution_note": canonical.get("resolution_note") if canonical else None,
        "last_reviewed_at": max(str(row.get("timestamp") or "") for row in rows),
        "replay_status": replay["status"],
        "replay_detail": replay["detail"],
    }


def _summarize_evidence(reviews, groups, target_field):
    groups.sort(key=lambda group: (str(group[target_field]), group["signature"]))
    targets = {}
    active = [g for g in groups if g["replay_status"] not in HISTORICAL_REPLAYS]
    for group in active:
        counts = targets.setdefault(
            str(group[target_field]), {"groups": 0, "validated_groups": 0, "valid_reviews": 0},
        )
        counts["groups"] += 1
        counts["valid_reviews"] += group["verdict_counts"]["valid"]
        if group["replay_status"] in PASSING_REPLAYS:
            counts["validated_groups"] += 1
    return {
        "summary": {
            "review_count": len(reviews),
            "valid_count": sum(row.get("verdict") == "valid" for row in reviews),
            "clean_valid_count": sum(_is_clean_valid_review(row) for row in reviews),
            "action_count": sum(
                status in {"unvalidated", "regressed"}
                for group in active for status in group["review_statuses"].values()
            ),
            "group_count": len(active),
            "validated_group_count": sum(g["replay_status"] in PASSING_REPLAYS for g in active),
            "regressed_group_count": sum(
                "regressed" in g["review_statuses"].values() for g in active
            ),
            "retired_group_count": sum(g["replay_status"] == "retired" for g in groups),
            "target_count": len(targets),
        },
        "targets": targets,
        "groups": groups,
    }


def _evidence_for_rows(project, cache_key, reviews, *, ask):
    cache = _ASK_EVIDENCE_CACHE if ask else _PREMISE_EVIDENCE_CACHE
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    result = group_review_evidence(reviews, lambda row: review_replay(project, row), ask=ask)
    return _bounded_cache_store(cache, cache_key, result)


def group_review_evidence(reviews, evaluate, *, ask):
    """Group a fixed history using the exact replay of each positive review."""
    signature_for = ask_review_signature if ask else premise_review_signature
    grouped: dict[str, list[dict]] = {}
    for review in reviews:
        signature = signature_for(review)
        if signature is not None:
            grouped.setdefault(signature, []).append(review)

    groups = []
    for signature, rows in grouped.items():
        shape = {"interpretation": None, **_ask_shape(rows[0])} if ask else _premise_shape(rows[0])
        groups.append({"signature": signature, **shape, **_group_evidence(evaluate, rows)})
    return _summarize_evidence(reviews, groups, "target_ask" if ask else "target_rule")


def premise_review_evidence(project: Project) -> dict[str, Any]:
    key = _evidence_cache_key(project)
    return _evidence_for_rows(project, key, _review_evidence_rows(project, key=key[:3])[1], ask=False)


def review_evidence_snapshot(project: Project):
    """Pin both lists before replay so an edit cannot detach a group from its examples."""
    key = _evidence_cache_key(project)
    asks, premises = _review_evidence_rows(project, key=key[:3])
    return (
        _evidence_for_rows(project, key, asks, ask=True), asks,
        _evidence_for_rows(project, key, premises, ask=False), premises,
    )


def grouped_replay_issues(*reports) -> dict[str, str | None]:
    """Reuse every exact replay for the inbox, including non-representative examples."""
    return {
        rid: group["review_changes"][rid] if status == "regressed" else None
        for report in reports for group in report["groups"]
        for rid, status in group["review_statuses"].items()
    }


def validated_premise_candidates(
    project: Project, *, preserve_bindings_for: frozenset[str] = frozenset(),
    only_named_sources: bool = False,
) -> list[dict[str, Any]]:
    """Closed plans can skip unrelated canonical examples and their replays."""

    cache_key = (*_evidence_cache_key(project), preserve_bindings_for, only_named_sources)
    cached = _VALIDATED_PREMISE_CACHE.get(cache_key)
    if cached is not None:
        return list(cached)
    # A clean judgment survives closure. An explicit replacement preserves
    # that history but withdraws the old occurrence from generation.
    by_id = {review["id"]: review for review in _live_premise_reviews(project)
             if not review.get("replacement_review_id")}
    candidates: list[dict[str, Any]] = []
    selected: dict[str, None] = {}
    if not only_named_sources:
        for group in premise_review_evidence(project)["groups"]:
            rid = group["canonical_review_id"]
            if not rid or group["generation_mode"] != "strict" or group["replay_status"] not in PASSING_REPLAYS:
                continue
            if rid not in by_id:
                statuses = group["review_statuses"]
                remaining = [by_id[key] for key, status in statuses.items()
                             if key in by_id and status in PASSING_REPLAYS]
                exemplar, _ = _canonical_review(lambda r: {"status": statuses[r["id"]]}, remaining)
                if not exemplar:
                    continue
                rid = exemplar["id"]
            selected.setdefault(rid)
    # A structural group deliberately ignores slot values. Two premises
    # drawn from that group can still state different facts about one entity.
    if preserve_bindings_for:
        for rid, row in by_id.items():
            if (rid and row.get("target_rule") in preserve_bindings_for
                    and (row.get("generation_mode") or "strict") == "strict"
                    and _is_clean_valid_review(row)):
                selected.setdefault(rid)
    for rid in selected:
        review = by_id.get(rid)
        if review is None:
            continue
        replay = replay_premise_review(project, review, include_candidate=True)
        if replay["status"] not in {"current", "machine_reconfirmed"}:
            continue
        candidate = replay["candidate"]
        origin = (review.get("premise_evidence") or {}).get("extracted_from")
        candidates.append(
            {
                **candidate,
                **({"extracted_from": origin} if origin else {}),
                "sentence": candidate["text"],
                "validated_review_id": review.get("id"),
            }
        )
    _bounded_cache_store(
        _VALIDATED_PREMISE_CACHE, cache_key, tuple(candidates)
    )
    return candidates


def ask_review_surface_signature(
    *,
    target_ask: str,
    scenario_mode: str,
    consumer: str | None,
    query_fields: list[str] | tuple[str, ...],
    binding_fields: list[str] | tuple[str, ...],
    interpretation: str | None = None,
) -> str:
    """Key the independently selectable surface branch of an ask."""

    encoded = json.dumps(
        {
            "target_ask": target_ask,
            "scenario_mode": scenario_mode,
            "consumer": consumer,
            "query_fields": sorted(query_fields),
            "binding_fields": sorted(binding_fields),
            **({"interpretation": interpretation} if interpretation else {}),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return "asksurf-" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16]


def ask_review_target_counts(
    project: Project,
    *,
    scenario_mode: str | None = None,
) -> dict[str, int]:
    """Count live positive ask evidence without performing replay work.

    A target reviewed as a deliberately unanswered standalone question is not
    evidence that its validated-premise scenario has been explored.  Callers
    may therefore keep each generation frontier independent while the default
    remains the historical all-mode count used by ordinary ask generation.
    """

    counts: dict[str, int] = {}
    for review in _live_ask_reviews(project):
        scenario = review.get("ask_scenario")
        if not _is_clean_valid_review(review):
            continue
        if (
            scenario_mode is not None
            and scenario.get("scenario_mode") != scenario_mode
        ):
            continue
        target = scenario.get("target_ask")
        if isinstance(target, str):
            counts[target] = counts.get(target, 0) + 1
    return counts


def validated_premise_rule_usage_counts(project: Project) -> dict[str, int]:
    """Count which premise-rule families have supported validated asks.

    The count is authoring coverage only.  It never changes runtime matching
    or inference.  Older ask reviews already pin their premise rule ids, so
    the frontier can diversify immediately without rewriting the append-only
    ledger or depending on vocabulary-specific sentence text.
    """

    counts: dict[str, int] = {}
    for review in _live_ask_reviews(project):
        scenario = review.get("ask_scenario")
        if (
            not _is_clean_valid_review(review)
            or not isinstance(scenario, dict)
            or scenario.get("scenario_mode") != "validated_premises"
        ):
            continue
        for rule_id in set(scenario.get("premise_rules") or []):
            if isinstance(rule_id, str) and rule_id:
                counts[rule_id] = counts.get(rule_id, 0) + 1
    return counts


def ask_review_consumer_counts(
    project: Project,
    *,
    scenario_mode: str | None = None,
) -> dict[str, int]:
    """Count clean positive reviews by semantic answer consumer."""

    counts: dict[str, int] = {}
    for review in _live_ask_reviews(project):
        scenario = review.get("ask_scenario")
        if not _is_clean_valid_review(review) or not isinstance(scenario, dict):
            continue
        if (
            scenario_mode is not None
            and scenario.get("scenario_mode") != scenario_mode
        ):
            continue
        consumer = scenario.get("consumer")
        if isinstance(consumer, str) and consumer:
            counts[consumer] = counts.get(consumer, 0) + 1
    return counts


def ask_review_surface_counts(project: Project) -> dict[str, int]:
    """Count positive judgments per vocabulary-independent ask branch."""

    counts: dict[str, int] = {}
    for review in _live_ask_reviews(project):
        scenario = review.get("ask_scenario")
        if not _is_clean_valid_review(review):
            continue
        signature = ask_review_surface_signature(
            interpretation=scenario.get("interpretation"),
            target_ask=str(scenario.get("target_ask")),
            scenario_mode=str(scenario.get("scenario_mode")),
            consumer=(
                str(scenario["consumer"])
                if scenario.get("consumer") is not None
                else None
            ),
            query_fields=list((scenario.get("query") or {}).keys()),
            binding_fields=list((review.get("requested_bindings") or {}).keys()),
        )
        counts[signature] = counts.get(signature, 0) + 1
    return counts


def _answer_contract(answer: Any) -> dict[str, Any]:
    return {
        "kind": answer.kind,
        "value": _jsonable(answer.value),
        "committed": answer.committed,
        "clarification": answer.clarification is not None,
        "interpretation": answer.clarification.selected if answer.clarification else None,
    }


def _expected_answer_contract(scenario: dict) -> dict[str, Any]:
    answer = scenario.get("answer") or {}
    return {
        "kind": answer.get("kind"),
        "value": answer.get("value"),
        "committed": bool(answer.get("committed")),
        "clarification": scenario.get("answer_shape") == "clarification" or bool(scenario.get("interpretation")),
        "interpretation": scenario.get("interpretation"),
    }


def _reviewed_assumptions_match(answer: Any, scenario: dict) -> bool:
    """Missing historical metadata is unknown, not a reviewed empty list."""
    from ..kernel.answer import assumption_records

    recorded = scenario.get("answer") or {}
    return "assumptions" not in recorded or recorded["assumptions"] == assumption_records(answer)


def _reviewed_query_matches(actual: Any, expected: Any) -> bool:
    """Allow a reviewed query to gain evidence-policy metadata only.

    A clean valid review confirms the surface interpretation and result. A
    later safety increment may make that same interpretation stricter by
    adding an ``evidence_*`` constraint. Requiring human re-review merely
    because the machine now records that constraint would flood the action
    inbox, while removing or changing any previously reviewed field must
    still regress exactly as before.
    """

    if actual == expected:
        return True
    if not isinstance(actual, dict) or not isinstance(expected, dict):
        return False
    if any(actual.get(key) != value for key, value in expected.items()):
        return False
    return all(
        key in expected or key.startswith("evidence_")
        for key in actual
    )


def reviewed_ask_match(result, matched, interpretation):
    """Project a confirmed grammar choice or retain a calculation's input query."""
    if not matched or not interpretation:
        return matched
    request = result.answer.clarification
    if not request or request.selected != interpretation:
        return None
    ask, query, binding = matched
    # A calculation choice supplies a convention to the evaluator. It
    # does not select a different parse of the original operands.
    if getattr(result.question, "calculation", None) and "__interpretations__" not in query:
        return matched
    return ask, interpreted_query(query, interpretation), binding


def _read_reviewed_ask(project: Project, review: dict):
    """Use the ordinary document loop for the exact saved scenario and context."""
    scenario = review["ask_scenario"]
    question = scenario.get("question") or review["sentence"]
    result = solve(
        scenario.get("text") or question,
        project.registry,
        tracing=False,
        reference_year=scenario.get("reference_year"),
        interpretation=scenario.get("interpretation"),
        retain_ask=True,
    )
    matched = (result.matched_ask(project.registry) if result.question is not None else
               match_ask(analyze(question, project.registry), project.registry, store=result.store))
    return result, reviewed_ask_match(result, matched, scenario.get("interpretation"))


def ask_changes(query, answer, scenario: dict) -> list[str]:
    changes = []
    if not _reviewed_query_matches(query, scenario.get("query")):
        changes.append("the normalized query changed")
    if _answer_contract(answer) != _expected_answer_contract(scenario):
        changes.append("the answer or decline contract changed")
    recorded = scenario.get("answer") or {}
    if "operation" in recorded and recorded["operation"] != answer.calculation_operation:
        changes.append("the executed mathematical operation changed")
    if "structured" in recorded and recorded["structured"] != answer.structured:
        changes.append("the reviewed structured answer changed")
    if "symbolic" in recorded and recorded["symbolic"] != (
        answer.symbolic.public() if answer.symbolic else None
    ):
        changes.append("the reviewed symbolic derivation changed")
    if "exact_value" in recorded and recorded["exact_value"] != answer.exact_value:
        changes.append("the reviewed exact value changed")
    if not _reviewed_assumptions_match(answer, scenario):
        changes.append("the answer's default assumptions changed")
    return changes


def replay_ask_review(project: Project, review: dict) -> dict[str, Any]:
    """Replay one pinned positive ask without making reviews runtime inputs."""

    scenario = review.get("ask_scenario")
    if not isinstance(scenario, dict):
        return {"status": "not_applicable", "detail": "not an ask review"}
    try:
        # A verified calculation records a choice scoped to the pack revision.
        # Replay that exact choice against today's question, prompt, options,
        # proof and controls. Keep live solves and new review drafts independent.
        origin = review.get("registry_fingerprint")
        choice = scenario.get("interpretation")
        recorded = (scenario.get("answer") or {}).get("clarification") or {}
        if (choice and origin and origin != project.registry.fingerprint
                and scenario.get("verification") and scenario.get("consumer") == "calculation"
                and recorded.get("selected") == choice):
            project = replace(project, registry=project.registry.for_choice_replay(origin))
        # Context-dependent asks must be replayed after the ordinary document
        # loop has rebuilt their discourse features. Analyzing the isolated
        # question drops a pronoun's referent group and can make a generic ask
        # appear to supersede the reviewed discourse-specific rule.
        result, matched = _read_reviewed_ask(project, review)
        if matched is None:
            return {
                "status": "regressed",
                "detail": "the reviewed question no longer matches an ask",
            }
        ask, query, _match = matched
        expected_ask = scenario.get("target_ask")
        if ask.id != expected_ask:
            return {
                "status": "regressed",
                "detail": f"{ask.id} now wins instead of {expected_ask}",
            }
        actual_query = _jsonable(query)
        changes = ask_changes(actual_query, result.answer, scenario)
        changes.extend(supplier_changes(project, scenario))
        observed = []
        changes.extend(verification_changes(project.registry, result, scenario, alternatives=observed))
        comparisons = {"alternatives": [a.model_dump(mode="json") for a in observed]} if observed else {}
        if changes:
            for status, message in PROOF_MESSAGES.items():
                if message in changes:
                    comparisons["proof_status"] = status
            return {"status": "regressed", "detail": ". ".join(changes), "changes": changes, **comparisons}
    except Exception as exc:  # evidence reporting must not break the Designer
        return {
            "status": "regressed",
            "detail": f"replay failed: {type(exc).__name__}: {exc}",
        }
    status = (
        "current"
        if review.get("registry_fingerprint") == project.registry.fingerprint
        else "machine_reconfirmed"
    )
    return {"status": status, "detail": "exact ask, query, and result replayed", **comparisons}


def ask_review_evidence(project: Project) -> dict[str, Any]:
    """Fold live ask judgments into compact coverage and replay evidence."""
    key = _evidence_cache_key(project)
    return _evidence_for_rows(project, key, _review_evidence_rows(project, key=key[:3])[0], ask=True)
