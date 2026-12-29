"""Headless Generate & review workbench service shared across interfaces.

Exposes the same deterministic generation, exploration, hypothesis, retest,
and append-only review operations used by the Designer web UI without requiring
FastAPI, a browser, or corpus access. Reviews remain authoring evidence only;
they never become runtime facts or mutate packs.
"""

from __future__ import annotations

import secrets
import threading
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..data.packs import PackError
from ..data.project import Project, load_project
from ..data.registry import CompileError
from ..data.sources import SourceIndex
from .catalogue import Catalogue
from .ask_generation import generate_ask_scenario, list_ask_availability
from .candidate import (
    AskScenarioMode,
    GenerationMode,
    GenerationObjective,
    LexicalRelaxation,
)
from .exploration import (
    append_exploration,
    append_exploration_failure,
    choose_exploration_target,
    exploration_status,
)
from .hypotheses import derive_hypotheses
from .review_coverage import review_evidence
from .review_workflow import (
    ReviewWorkflowConflict,
    UpdatedEvidenceBody,
    record_updated_evidence,
    retest_saved_review,
    saved_review,
)
from .reviews import (
    AskScenarioReviewEvidence,
    HypothesisRecord,
    InterpretationJudgment,
    NaturalnessJudgment,
    PremiseReviewEvidence,
    ResultJudgment,
    ReviewDefect,
    ReviewRecord,
    append_review,
    ask_review_evidence,
    delete_review,
    grouped_replay_issues,
    premise_review_evidence,
    read_review_history,
    resolve_review,
    review_attention_reasons,
    review_needs_attention,
    review_replay,
    update_review,
)
from .rule_explorer import ExploreIndex
from .sample import (
    GenerationError,
    generate_candidate,
    generate_minimal_pair,
    list_rule_availability,
    promote_reading_candidate,
    promote_sentence_review_candidate,
    retest_candidate,
)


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


class CandidateReviewInput(BaseModel):
    """Build a ReviewRecord mechanically from a generated candidate plus judgments."""

    model_config = ConfigDict(extra="forbid")

    candidate: dict[str, Any]
    verdict: Literal["valid", "invalid", "unclear"]
    interpretation_judgment: InterpretationJudgment = "not_reviewed"
    result_judgment: ResultJudgment = "not_reviewed"
    naturalness: NaturalnessJudgment | None = None
    defects: list[ReviewDefect] = Field(default_factory=list, max_length=16)
    hypotheses: list[HypothesisRecord] = Field(default_factory=list, max_length=32)
    interpretation: str = Field(default="", max_length=4000)
    suggested_rule: str = Field(default="", max_length=4000)
    note: str = Field(default="", max_length=4000)
    validate_premise_indices: list[int] = Field(default_factory=list, max_length=8)


def build_review_record_from_candidate(
    candidate: dict[str, Any],
    *,
    verdict: Literal["valid", "invalid", "unclear"],
    interpretation_judgment: InterpretationJudgment = "not_reviewed",
    result_judgment: ResultJudgment = "not_reviewed",
    naturalness: NaturalnessJudgment | None = None,
    defects: list[ReviewDefect] | None = None,
    hypotheses: list[HypothesisRecord] | None = None,
    interpretation: str = "",
    suggested_rule: str = "",
    note: str = "",
    premise_review_ids: list[str | None] | None = None,
) -> ReviewRecord:
    """Construct a schema-valid ReviewRecord mirroring the Designer workbench UI.

    Accepts the JSON payload returned by ``generate_candidate``,
    ``generate_ask``, ``from_reading``, ``retest_candidate``, or
    ``generate_minimal_pair`` (including the wrapper dict with ``"candidate"``).
    """
    if "candidate" in candidate and isinstance(candidate["candidate"], dict):
        candidate = candidate["candidate"]

    if "target_ask" in candidate:
        premises = list(candidate.get("premises") or [])
        premise_sentences = [p["sentence"] for p in premises]
        premise_rules = [p["target_rule"] for p in premises]
        ids = (
            list(premise_review_ids)
            if premise_review_ids is not None
            else [p.get("validated_review_id") for p in premises]
        )
        ask_scenario = AskScenarioReviewEvidence(
            reference_year=candidate.get("reference_year"),
            interpretation=candidate.get("interpretation"),
            target_ask=candidate["target_ask"],
            ask_form=candidate.get("ask_form"),
            scenario_mode=candidate["scenario_mode"],
            question=candidate["question"],
            text=candidate["text"],
            consumer=candidate.get("consumer"),
            question_frame=candidate.get("question_frame"),
            query=dict(candidate.get("query") or {}),
            premises=premise_sentences,
            premise_rules=premise_rules,
            premise_review_ids=ids if any(ids) else [],
            answer=dict(candidate.get("answer") or {}),
            answer_shape=candidate["answer_shape"],
            minimal=bool(candidate["minimal"]),
        )
        return ReviewRecord(
            candidate_id=candidate["id"],
            origin="generated",
            generation_mode="strict",
            lexical_relaxations=[],
            review_kind="ask",
            sentence=candidate["question"],
            context_before=premise_sentences,
            context_after=[],
            target_rule=None,
            premise_evidence=None,
            ask_scenario=ask_scenario,
            seed=candidate["seed"],
            registry_fingerprint=candidate["registry_fingerprint"],
            verdict=verdict,
            interpretation_judgment=interpretation_judgment,
            result_judgment=result_judgment,
            naturalness=naturalness,
            requested_bindings=dict(candidate.get("requested_bindings") or {}),
            defects=list(defects or []),
            hypotheses=list(hypotheses or []),
            interpretation="",
            suggested_rule="",
            note=note,
        )

    target_rule = candidate.get("target_rule")
    premise_evidence = (
        PremiseReviewEvidence(
            extracted_from=candidate.get("extracted_from"),
            target_status=candidate["target_status"],
            target_units=list(candidate.get("target_units") or ()),
            target_bindings=dict(candidate.get("target_bindings") or {}),
            actual_rule_ids=list(candidate.get("actual_rule_ids") or []),
            facts=list(candidate.get("facts") or []),
            collisions=list(candidate.get("collisions") or []),
            deficiencies=list(candidate.get("deficiencies") or []),
        )
        if target_rule
        else None
    )
    return ReviewRecord(
        candidate_id=candidate["id"],
        origin=candidate.get("origin") or "generated",
        generation_mode=candidate.get("generation_mode") or "strict",
        lexical_relaxations=list(candidate.get("lexical_relaxations") or []),
        review_kind="premise" if target_rule else "sentence",
        sentence=candidate["sentence"],
        context_before=list(candidate.get("context_before") or []),
        context_after=list(candidate.get("context_after") or []),
        target_rule=target_rule,
        premise_evidence=premise_evidence,
        ask_scenario=None,
        seed=candidate["seed"],
        registry_fingerprint=candidate["registry_fingerprint"],
        verdict=verdict,
        interpretation_judgment=interpretation_judgment,
        result_judgment=result_judgment,
        naturalness=naturalness,
        requested_bindings=dict(candidate.get("requested_bindings") or {}),
        defects=list(defects or []),
        hypotheses=list(hypotheses or []),
        interpretation="" if target_rule else interpretation,
        suggested_rule="" if target_rule else suggested_rule,
        note=note,
    )


class GenerationWorkbench:
    """Stateful, thread-safe facade over RuleKit's Generate & review pipeline."""

    def __init__(self, project_root: Path):
        self.project_root = Path(project_root).resolve()
        self.project: Project = load_project(self.project_root)
        self.lock = threading.Lock()
        self._explore_index: ExploreIndex | None = None

    def explore_index(self) -> ExploreIndex:
        with self.lock:
            if self._explore_index is None or self._explore_index.project is not self.project:
                self._explore_index = ExploreIndex(self.project)
            return self._explore_index

    def project_info(self) -> dict[str, Any]:
        project = self.project
        reg = project.registry
        return {
            "project": project.doc.name,
            "packs": list(reg.pack_names),
            "registry_fingerprint": reg.fingerprint,
            "rules_count": len(Catalogue(reg).premises),
            "asks_count": len(Catalogue(reg).asks),
            "lexicon_count": len(reg.lexicon),
        }

    def reload(self) -> dict[str, Any]:
        """Reload packs from disk. Keeps the previous registry on load/compile error."""
        with self.lock:
            try:
                loaded = load_project(self.project_root)
            except (PackError, CompileError) as exc:
                raise GenerationError(f"{type(exc).__name__}: {exc}") from exc
            self.project = loaded
        return {"ok": True, **self.project_info()}

    def list_rules(
        self,
        *,
        supported_only: bool = False,
        include_safety: bool = True,
        limit: int | None = None,
        offset: int = 0,
    ) -> dict[str, Any]:
        rules = list_rule_availability(self.project)
        premise_rules = [rule for rule in rules if rule.generation != "safety"]
        safety_rules = [rule for rule in rules if rule.generation == "safety"]
        if supported_only:
            premise_rules = [rule for rule in premise_rules if rule.supported]
            safety_rules = [rule for rule in safety_rules if rule.supported]
        start = max(0, offset)
        sliced = (
            premise_rules[start : start + max(1, limit)]
            if limit is not None
            else premise_rules[start:]
        )
        return {
            "rules": [rule.to_json() for rule in sliced],
            "safety_rules": [rule.to_json() for rule in safety_rules] if include_safety else [],
            "supported": sum(rule.supported for rule in premise_rules),
            "total": len(premise_rules),
            "safety_total": len(safety_rules),
            "offset": start,
        }

    def list_asks(
        self,
        *,
        include_evidence: bool = True,
        supported_only: bool = False,
        limit: int | None = None,
        offset: int = 0,
    ) -> dict[str, Any]:
        project = self.project
        asks = list_ask_availability(project)
        evidence = ask_review_evidence(project) if include_evidence else None
        filtered = [ask for ask in asks if (ask.supported or not supported_only)]
        start = max(0, offset)
        sliced = (
            filtered[start : start + max(1, limit)]
            if limit is not None
            else filtered[start:]
        )
        if evidence is None:
            return {
                "asks": [ask.to_json() for ask in sliced],
                "supported": sum(ask.supported for ask in filtered),
                "total": len(filtered),
                "offset": start,
            }
        target_counts = evidence["targets"]
        return {
            "asks": [
                {
                    **ask.to_json(),
                    **target_counts.get(
                        ask.id,
                        {"groups": 0, "validated_groups": 0, "valid_reviews": 0},
                    ),
                }
                for ask in sliced
            ],
            "supported": sum(ask.supported for ask in filtered),
            "total": len(filtered),
            "offset": start,
            "evidence": evidence["summary"],
        }

    def exploration_status(
        self, *, view: Literal["full", "workbench", "summary"] = "summary"
    ) -> dict[str, Any]:
        status = exploration_status(self.project, include_placements=False)
        if view == "summary":
            rules = status["rules"]
            unreviewed = [
                rule["id"]
                for rule in rules
                if rule["supported"] and rule["reviewed_count"] == 0
            ]
            return {
                "summary": status["summary"],
                "objectives": status.get("objectives", []),
                "filters": status.get("filters", []),
                "unreviewed_supported_rules_sample": unreviewed[:50],
                "unreviewed_supported_rules_total": len(unreviewed),
            }
        if view == "workbench":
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

    def generate_candidate(
        self,
        *,
        rule_id: str | None = None,
        filler_identity: str | None = None,
        seed: int | None = None,
        generation_mode: GenerationMode = "strict",
        objective: GenerationObjective = "least_attempted_rule",
        filters: list[str] | tuple[str, ...] = (),
    ) -> dict[str, Any]:
        chosen_seed = secrets.randbits(53) if seed is None else seed
        with self.lock:
            selection = None
            event = None
            try:
                if generation_mode == "strict":
                    selection = choose_exploration_target(
                        self.project,
                        rule_id=rule_id,
                        filler_identity=filler_identity,
                        seed=chosen_seed,
                        objective=objective,
                        filters=tuple(filters),
                    )
                    candidate = generate_candidate(
                        self.project,
                        rule_id=selection.rule_id,
                        seed=chosen_seed,
                        locked_bindings=selection.locked_bindings,
                        generation_mode="strict",
                        structural_target=selection.target_signature,
                    )
                    event = append_exploration(self.project, candidate, selection)
                elif generation_mode == "lexical_boundary":
                    if filler_identity is not None:
                        raise GenerationError(
                            "focused lexicon probes are strict-mode coverage; "
                            "clear the probe before using lexical boundary mode"
                        )
                    if filters or objective != "least_attempted_rule":
                        raise GenerationError(
                            "structural objectives and filters apply to strict "
                            "coverage; clear them before using lexical boundary "
                            "mode"
                        )
                    candidate = generate_candidate(
                        self.project,
                        rule_id=rule_id,
                        seed=chosen_seed,
                        generation_mode="lexical_boundary",
                    )
                else:
                    if filler_identity is not None or filters:
                        raise GenerationError(
                            "safety-boundary generation does not use premise "
                            "lexicon probes or structural filters"
                        )
                    candidate = generate_candidate(
                        self.project,
                        rule_id=rule_id,
                        seed=chosen_seed,
                        generation_mode="safety_boundary",
                    )
            except GenerationError as exc:
                if selection is not None and generation_mode == "strict":
                    append_exploration_failure(
                        self.project,
                        selection,
                        seed=chosen_seed,
                        error=str(exc),
                    )
                raise
        return {
            **candidate.to_json(),
            "exploration_event_id": event["id"] if event is not None else None,
            "exploration_probe": selection.probe if selection is not None else None,
            "exploration_objective": selection.objective if selection is not None else None,
            "exploration_filters": list(selection.filters) if selection is not None else [],
            "exploration_target_signature": (
                selection.target_signature if selection is not None else None
            ),
            "structural_signatures": (
                event["structural_signatures"] if event is not None else []
            ),
        }

    def generate_ask(
        self,
        *,
        ask_id: str | None = None,
        ask_form: str | None = None,
        seed: int | None = None,
        scenario_mode: AskScenarioMode = "ask_only",
        interpretation: str | None = None,
        reference_year: int | None = None,
        locked_bindings: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        chosen_seed = secrets.randbits(53) if seed is None else seed
        with self.lock:
            candidate = generate_ask_scenario(
                self.project,
                ask_id=ask_id,
                ask_form=ask_form,
                seed=chosen_seed,
                scenario_mode=scenario_mode,
                interpretation=interpretation,
                reference_year=reference_year,
                locked_bindings=locked_bindings or {},
            )
        return candidate.to_json()

    def composition_coverage(self, ask_id: str | None = None):
        from .composition import composition_coverage

        return composition_coverage(self.project, ask_id)

    def evidence_worklist(self, ask_id: str | None = None):
        from .evidence_worklist import evidence_worklist

        return evidence_worklist(self.project, ask_id)

    def extract_premises(self, review_id: str):
        """Inspect drafts without recording judgments."""
        from .composition import extract_premises

        return extract_premises(self.project, review_id)

    def from_reading(
        self, *, sentence: str, rule_id: str | None = None, target_units=(),
        context_before=(), context_after=()
    ) -> dict[str, Any]:
        candidate = (
            promote_reading_candidate(
                self.project,
                rule_id=rule_id,
                sentence=sentence, target_units=tuple(target_units),
                context_before=tuple(context_before), context_after=tuple(context_after),
            )
            if rule_id is not None
            else promote_sentence_review_candidate(
                self.project,
                sentence=sentence,
            )
        )
        return candidate.to_json()

    def retest_candidate(
        self,
        *,
        rule_id: str,
        sentence: str,
        seed: int,
        target_units: tuple[int, ...] = (),
        requested_bindings: dict[str, str] | None = None,
        attempts: int = 1,
        origin: Literal["generated", "reading"] = "generated",
        generation_mode: GenerationMode = "strict",
        lexical_relaxations: list[LexicalRelaxation] | tuple[LexicalRelaxation, ...] = (),
        context_before: list[str] | tuple[str, ...] = (),
        context_after: list[str] | tuple[str, ...] = (),
    ) -> dict[str, Any]:
        candidate = retest_candidate(
            self.project,
            rule_id=rule_id,
            sentence=sentence,
            seed=seed,
            target_units=tuple(target_units),
            requested_bindings=requested_bindings or {},
            attempts=attempts,
            origin=origin,
            generation_mode=generation_mode,
            lexical_relaxations=tuple(lexical_relaxations),
            context_before=tuple(context_before),
            context_after=tuple(context_after),
        )
        return candidate.to_json()

    def generate_minimal_pair(
        self,
        *,
        rule_id: str,
        base_seed: int,
        original_bindings: dict[str, str],
        reroll_slot: str,
    ) -> dict[str, Any]:
        with self.lock:
            candidate = generate_minimal_pair(
                self.project,
                rule_id=rule_id,
                base_seed=base_seed,
                original_bindings=original_bindings,
                reroll_slot=reroll_slot,
            )
            event = append_exploration(self.project, candidate)
        return {
            "reroll_slot": reroll_slot,
            "locked_bindings": {
                slot: surface
                for slot, surface in original_bindings.items()
                if slot != reroll_slot
            },
            "candidate": candidate.to_json(),
            "exploration_event_id": event["id"],
        }

    def derive_hypotheses(
        self,
        *,
        rule_id: str,
        sentence: str,
        seed: int,
        verdict: Literal["valid", "invalid", "unclear"],
        defects: list[ReviewDefect],
        target_units: tuple[int, ...] = (),
        requested_bindings: dict[str, str] | None = None,
        attempts: int = 1,
        origin: Literal["generated", "reading"] = "generated",
        generation_mode: GenerationMode = "strict",
        lexical_relaxations: list[LexicalRelaxation] | tuple[LexicalRelaxation, ...] = (),
        context_before: list[str] | tuple[str, ...] = (),
        context_after: list[str] | tuple[str, ...] = (),
    ) -> dict[str, Any]:
        candidate = retest_candidate(
            self.project,
            rule_id=rule_id,
            sentence=sentence,
            seed=seed,
            target_units=tuple(target_units),
            requested_bindings=requested_bindings or {},
            attempts=attempts,
            origin=origin,
            generation_mode=generation_mode,
            lexical_relaxations=tuple(lexical_relaxations),
            context_before=tuple(context_before),
            context_after=tuple(context_after),
        )
        hypotheses = derive_hypotheses(
            candidate,
            verdict=verdict,
            defects=defects,
        )
        return {
            "candidate": candidate.to_json(),
            "hypotheses": [hypothesis.model_dump() for hypothesis in hypotheses],
            "detail": (
                None
                if hypotheses
                else (
                    "No mechanical hypothesis is available for the selected "
                    "defect and current matcher evidence."
                )
            ),
        }

    def record_review(self, review: ReviewRecord) -> dict[str, Any]:
        with self.lock:
            record = append_review(self.project, review)
        return {"ok": True, "review": record}

    def record_candidate_review(
        self,
        *,
        candidate: dict[str, Any],
        verdict: Literal["valid", "invalid", "unclear"],
        interpretation_judgment: InterpretationJudgment = "not_reviewed",
        result_judgment: ResultJudgment = "not_reviewed",
        naturalness: NaturalnessJudgment | None = None,
        defects: list[ReviewDefect] | None = None,
        hypotheses: list[HypothesisRecord] | None = None,
        interpretation: str = "",
        suggested_rule: str = "",
        note: str = "",
        validate_premise_indices: list[int] | None = None,
    ) -> dict[str, Any]:
        """Record an initial review directly from a generated candidate payload.

        For ask scenarios, optionally validates selected premise indices first
        (mirroring the Designer workbench checkboxes) and links their review ids.
        """
        unwrapped = (
            candidate["candidate"]
            if "candidate" in candidate and isinstance(candidate["candidate"], dict)
            else candidate
        )
        recorded_premise_reviews: list[dict[str, Any]] = []
        premise_review_ids: list[str | None] | None = None
        with self.lock:
            if "target_ask" in unwrapped and validate_premise_indices:
                premises = list(unwrapped.get("premises") or [])
                selected = set(validate_premise_indices)
                premise_review_ids = [None] * len(premises)
                for idx, premise in enumerate(premises):
                    if premise.get("validated_review_id"):
                        premise_review_ids[idx] = premise["validated_review_id"]
                        continue
                    if idx not in selected:
                        continue
                    if premise.get("scenario_context"):
                        raise ValueError("Extract and check scenario premises separately after review")
                    premise_record = build_review_record_from_candidate(
                        premise,
                        verdict="valid",
                        interpretation_judgment="correct",
                        result_judgment="correct_facts",
                        note=f"Validated while reviewing ask {unwrapped['target_ask']}.",
                    )
                    saved = append_review(self.project, premise_record)
                    premise_review_ids[idx] = saved["id"]
                    recorded_premise_reviews.append(saved)

            record = build_review_record_from_candidate(
                unwrapped,
                verdict=verdict,
                interpretation_judgment=interpretation_judgment,
                result_judgment=result_judgment,
                naturalness=naturalness,
                defects=defects,
                hypotheses=hypotheses,
                interpretation=interpretation,
                suggested_rule=suggested_rule,
                note=note,
                premise_review_ids=premise_review_ids,
            )
            saved_main = append_review(self.project, record)
        result: dict[str, Any] = {"ok": True, "review": saved_main}
        if recorded_premise_reviews:
            result["premise_reviews"] = recorded_premise_reviews
        return result

    def review_history(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        view: Literal["attention", "archive"] = "archive",
        replay_current: bool = True,
    ) -> dict[str, Any]:
        project = self.project
        bounded = max(1, min(limit, 500))
        start = max(0, offset)
        history = read_review_history(project, 100_000)
        regressions = {}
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
            if regressions.get(review["id"]):
                review["attention_reasons"].append({
                    "code": "regressed",
                    "source": "current_replay",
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
            source_ref = _identifier_source_json(project.source_index, target)
            if source_ref is not None:
                review["source_ref"] = source_ref
        return {
            "reviews": page,
            "total": len(history),
            "offset": start,
            "limit": bounded,
        }

    def review_evidence(self) -> dict[str, Any]:
        return review_evidence(self.project)

    def edit_review(
        self,
        *,
        review_id: str,
        verdict: Literal["valid", "invalid", "unclear"],
        note: str = "",
        hypotheses: list[HypothesisRecord] | None = None,
        interpretation: str | None = None,
        suggested_rule: str | None = None,
        interpretation_judgment: InterpretationJudgment | None = None,
        result_judgment: ResultJudgment | None = None,
        naturalness: NaturalnessJudgment | None = None,
        update_naturalness: bool = False,
    ) -> dict[str, Any]:
        with self.lock:
            record = update_review(
                self.project,
                review_id,
                verdict,
                note,
                hypotheses,
                interpretation,
                suggested_rule,
                interpretation_judgment,
                result_judgment,
                naturalness,
                update_naturalness,
            )
        return {"ok": True, "review": record}

    def retest_review(self, *, review_id: str) -> dict[str, Any]:
        with self.lock:
            return retest_saved_review(self.project, review_id)

    def record_updated_evidence(
        self, *, review_id: str, body: UpdatedEvidenceBody
    ) -> dict[str, Any]:
        with self.lock:
            record = record_updated_evidence(self.project, review_id, body)
        return {"ok": True, "review": record}

    def resolve_review(
        self, *, review_id: str, note: str, replacement_review_id: str | None = None,
    ) -> dict[str, Any]:
        with self.lock:
            review = saved_review(self.project, review_id)
            if review["review_status"] == "resolved":
                raise ReviewWorkflowConflict("This review is already resolved.")
            if not note.strip():
                raise ValueError("Describe why this issue can be closed.")
            record = resolve_review(
                self.project, review_id, note.strip(), replacement_review_id=replacement_review_id,
            )
        return {"ok": True, "review": record}

    def delete_review(self, *, review_id: str) -> dict[str, Any]:
        with self.lock:
            record = delete_review(self.project, review_id)
        return {"ok": True, "tombstone": record}
