"""Independent expectations and counterfactuals for reviewed questions.

Only authoring code uses these checks. Replaying the exact document preserves
the normal competition between readers, including contextual interpretations.
"""
from __future__ import annotations

from collections import Counter
from contextvars import ContextVar
import hashlib
from math import isclose
from typing import Any, Literal

from pydantic import Field, model_validator

from ..data.schemas import StrictModel
from ..kernel.engine import solve
from .candidate import canonical_ask_form
from .ask_coverage import Expected
from .proof_checks import PROOF_MESSAGES, proof_issue, proof_record


# Local to one review, including in spawned workers. Count actual solves,
# since a failed verification can stop before the remaining controls.
control_counts: ContextVar[Counter | None] = ContextVar("control_counts", default=None)


def _control(kind, text, registry, **context):
    counts = control_counts.get()
    if counts is not None:
        counts[kind] += 1
    return solve(text, registry, **context)


class AlternativeReading(StrictModel):
    """Observed agreement on one replay. Never authorizes another rule."""

    reader: str
    status: Literal["same_contract", "same_value", "scope_changed", "incomplete", "conflict"]
    differences: list[str]
    deficiencies: list[str]
    value: Expected
    exact_value: str | None = None


class LocalSource(StrictModel):
    reader: str
    kind: str
    role: str
    status: str
    text: str
    # A different answer and a decline are different removal experiments.
    without: Expected | None = None
    shortened: str | None = Field(default=None, max_length=8000)


class RemovalReading(StrictModel):
    """Effect of deleting one asserted occurrence, in source order."""

    status: Literal["declined", "lost_reader", "changed_reader", "changed_query",
                    "changed_answer", "changed_assumptions", "clarification", "unchanged"]
    reader: str | None
    form: str | None
    value: Expected | None
    exact_value: str | None
    structured: Any = None
    assumptions: list[dict] = Field(default_factory=list)
    clarification: dict | None = None


class AskVerification(StrictModel):
    source: str = Field(min_length=1, max_length=512)
    kind: Literal["example", "recall", "projection", "synthetic"]
    expected: Expected
    expected_exact: str | None = None
    expected_structured: dict | list | None = None
    expected_operation: str | None = None
    expected_assumptions: list[str] | None = None
    removals: list[RemovalReading] | None = Field(default=None, max_length=8)
    local_sources: list[LocalSource] = Field(default_factory=list, max_length=8)
    premise_rule: str | None = None
    evidence: Literal["match", "fact", "proof"] | None = None
    declines: list[str] = Field(default_factory=list, max_length=16)
    shared_with: str | None = None
    alternatives: list[AlternativeReading] | None = None

    @model_validator(mode="after")
    def _attribution(self):
        if self.kind in {"recall", "projection"} and (
            not self.premise_rule or self.evidence not in {"fact", "proof"}
        ):
            raise ValueError("classified recall and projection require an attributed premise")
        if bool(self.premise_rule) != bool(self.evidence):
            raise ValueError("the source rule and evidence type must be supplied together")
        if any(not text.strip() or len(text) > 8000 for text in self.declines):
            raise ValueError("a scope control needs a complete bounded document")
        return self


def _same(actual, expected):
    if isinstance(actual, (float, int)) and isinstance(expected, (float, int)):
        return isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-12)
    return actual == expected


def _check_source(registry, result, check, text, context):
    rule = check.premise_rule
    if not rule:
        return
    if not (any(hit.match.rule.id == rule for hits in result.document.rule_results.values()
                for hit in hits) or any(
                    (d := getattr(reading, "declaration", None)) and d.provenance.source == rule
                    and not d.provenance.assumption for reading in result.premises
                )):
        raise ValueError("the declared premise no longer matches")
    if check.evidence == "match":
        return

    def asserted(row):
        return row.provenance.source == rule and (
            check.kind == "example" or not row.provenance.assumption
        )

    if not any(map(asserted, result.store.facts)):
        raise ValueError("the source no longer provides the required fact")
    proof = result.answer.proof
    if check.evidence == "proof" and not (
        proof and any(asserted(f) for step in proof.steps for f in step.evidence)
    ):
        raise ValueError("the proof lost its declared premise")
    if check.kind in {"projection", "recall"}:
        reduced = registry.without_rule(rule)
        other = _control("without_premise", text, reduced, **context)
        if other.answer.committed and _same(other.value, check.expected):
            raise ValueError("the answer survives removal of its claimed premise")


def _normalized(query):
    # Two older scalar roles and a list can denote the very same ordered
    # participants. Never erase qualifiers, participant anchors or time.
    fields = {k: v for k, v in query.items() if v is not None and v != ""}
    if fields.get("consumer") == "combined" and "a" in fields and "b" in fields and "holders" not in fields:
        fields["holders"] = [fields.pop("a"), fields.pop("b")]
    return fields


def compare_readings(primary, primary_match, alternate, alternate_match):
    """Report query and proof differences even when the two values agree."""
    before, after = _normalized(primary_match[1]), _normalized(alternate_match[1])
    changes = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
    scope = any(k != "consumer" for k in changes)
    a, b = primary.answer, alternate.answer
    for field in ("kind", "exact_value", "structured", "calculation_operation", "assumptions", "clarification", "proof"):
        if getattr(a, field) != getattr(b, field):
            changes.append(field)
    gaps = list(alternate.deficiencies())
    if (
        not _same(a.value, b.value) or a.kind != b.kind
        or a.calculation_operation != b.calculation_operation
        or (a.exact_value and b.exact_value and a.exact_value != b.exact_value)
    ):
        status = "conflict"
    elif gaps:
        status = "incomplete"
    elif scope:
        status = "scope_changed"
    elif changes:
        status = "same_value"
    else:
        status = "same_contract"
    return AlternativeReading(reader=alternate_match[0].id, status=status,
                              differences=changes, deficiencies=gaps,
                              value=b.value, exact_value=b.exact_value)


def removal_readings(registry, result, scenario):
    from .ask_generation import _answer_json

    premises = scenario["premises"]
    question = scenario["question"]
    if not premises or " ".join([*premises, question]) != scenario["text"]:
        raise ValueError("removal controls need exact ordered occurrences")
    original = result.matched_ask(registry)
    if not original:
        raise ValueError("no selected reader for removal controls")
    observed = []
    for index in range(len(premises)):
        shortened = " ".join(premises[:index] + premises[index+1:] + [question])
        other = _control("without_occurrence", shortened, registry, tracing=False, retain_ask=True,
                         reference_year=scenario.get("reference_year"))
        hit = other.matched_ask(registry)
        answer = other.answer
        if not hit:
            status = "lost_reader"
        elif hit[0].id != original[0].id:
            status = "changed_reader"
        elif answer.clarification:
            status = "clarification"
        elif hit[0].question_form != original[0].question_form or hit[1] != original[1]:
            status = "changed_query"
        elif not answer.committed:
            status = "declined"
        elif answer.calculation_operation != result.answer.calculation_operation:
            status = "changed_query"
        elif (answer.value, answer.exact_value, answer.structured) != (
                result.value, result.answer.exact_value, result.answer.structured):
            status = "changed_answer"
        elif [a.id for a in answer.assumptions] != [a.id for a in result.answer.assumptions]:
            status = "changed_assumptions"
        else:
            status = "unchanged"
        record = _answer_json(answer)[0]
        observed.append(RemovalReading(
            status=status, reader=hit[0].id if hit else None,
            form=hit[0].question_form if hit else None,
            value=record["value"], exact_value=answer.exact_value,
            structured=record.get("structured"), assumptions=record["assumptions"],
            clarification=record["clarification"]))
    return observed


def reviewed_operation(scenario):
    """Only an independent expectation can establish the reviewed projection."""
    check = scenario.get("verification") or {}
    structured = check.get("expected_structured")
    return check.get("expected_operation") or (
        structured.get("operation") if isinstance(structured, dict) else None
    )


def verify_ask(registry, result, scenario, check: AskVerification, *, alternatives=None):
    """Return the alternate reader only when it independently gives the same answer."""
    target, text = scenario["target_ask"], scenario["text"]
    context = dict(tracing=False, interpretation=scenario.get("interpretation"),
                   reference_year=scenario.get("reference_year"))
    if not result.answer.committed or not _same(result.value, check.expected):
        raise ValueError("the result does not match the independent expectation")
    if result.deficiencies():
        raise ValueError("the verified reading has unresolved obligations")
    if check.removals is not None and result.answer.exact_value is not None and check.expected_exact is None:
        raise ValueError("the reviewed composition needs an independent exact value")
    if check.expected_exact is not None and result.answer.exact_value != check.expected_exact:
        raise ValueError("the exact value differs from the independent expectation")
    if check.expected_operation and result.answer.calculation_operation != check.expected_operation:
        raise ValueError("the executed mathematical operation differs from the independent expectation")
    if check.expected_structured is not None and result.answer.structured != check.expected_structured:
        raise ValueError("the structured value differs from the independent expectation")
    if check.expected_assumptions is not None and [a.id for a in result.answer.assumptions] != check.expected_assumptions:
        raise ValueError("the answer uses different assumptions")
    if check.removals is not None and check.removals != removal_readings(registry, result, scenario):
        raise ValueError("the effect of removing a reviewed premise changed")
    if check.kind == "recall" and result.answer.assumptions:
        raise ValueError("direct recall cannot require an assumed interpretation")
    if context["interpretation"]:
        pending = _control(
            "unconfirmed", text, registry, reference_year=context["reference_year"], tracing=False
        ).answer
        if (pending.committed or not pending.clarification
                or context["interpretation"] not in {o.id for o in pending.clarification.options}):
            raise ValueError("the unconfirmed question must still request the reviewed choice")
    _check_source(registry, result, check, text, context)
    if check.local_sources:
        frame = result.question_frame
        if not frame or len(frame.clauses) != len(check.local_sources):
            raise ValueError("local source count changed")
        for clause, expected in zip(frame.clauses, check.local_sources):
            record = clause.record(frame.source)
            if any(record[k] != getattr(expected, k) for k in ("reader", "kind", "role", "status", "text")):
                raise ValueError("question evidence changed scope or role")
            if clause.sentence != frame.sentence:
                reduced = registry.without_rule(clause.reader)
                if _control("without_local_reader", text, reduced, **context).answer.committed:
                    raise ValueError("an answer bypassed the required local reader")
            if expected.shortened:
                trial = _control("without_clause", expected.shortened, registry, **context)
                if (trial.answer.committed if expected.without is None else
                        not trial.answer.committed or not _same(trial.value, expected.without)):
                    raise ValueError("removing a local clause changed the reviewed contrast")
    selected = result.matched_ask(registry)
    if not selected or selected[0].id != target:
        raise ValueError("the declared ask must win on the original question")
    for control in check.declines:
        if _control("scope", control, registry, **context).answer.committed:
            raise ValueError("scope control now commits with all asks")
    # Each view omits the entire chain seen so far. Never skip over a
    # decline, which is itself the outcome of ordinary competition.
    reduced = registry
    reader = target
    first = None
    seen = set()
    while reader not in seen:
        seen.add(reader)
        reduced = reduced.without_ask(reader)
        for control in check.declines:
            if _control("scope_without_ask", control, reduced, **context).answer.committed:
                raise ValueError("scope control now commits with the fallback")
        alternate = _control("without_ask", text, reduced, retain_ask=True, **context)
        if not alternate.answer.committed:
            return first
        matched = alternate.matched_ask(reduced)
        if not matched:
            raise ValueError("an alternate answer has no matched reader")
        comparison = compare_readings(result, selected, alternate, matched)
        if alternatives is not None:
            alternatives.append(comparison)
        if comparison.status == "conflict" or not _same(alternate.value, check.expected):
            raise ValueError(f"removing the ask produces a conflicting answer from {comparison.reader}")
        reader = comparison.reader
        first = first or reader
    raise ValueError("the alternate reader did not change after removal")


def verification_changes(registry, result, scenario, *, alternatives=None):
    """The same invariant blocks stale approvals in reporting and pinned retests."""
    hit = result.matched_ask(registry)
    if not hit or hit[0].question_form != canonical_ask_form(scenario.get("ask_form")):
        return ["the reviewed question form changed"]
    if result.question and getattr(result.question, "calculation", None):
        expected = scenario.get("premise_rules") or []
        actual = [d.provenance.source for r in result.premises
                  if (d := getattr(r, "declaration", None)) and not d.provenance.assumption]
        if expected and actual != expected:
            return ["the reviewed declaration sources changed"]
    if issue := proof_issue(result, scenario):
        return [PROOF_MESSAGES[issue]]
    if scenario.get("question_frame") is not None:
        from .ask_generation import _json_value
        if (not result.question_frame
                or _json_value(result.question_frame.record()) != scenario["question_frame"]):
            return ["the reviewed question evidence changed"]
    if not scenario.get("verification"):
        return []
    try:
        check = AskVerification.model_validate(scenario["verification"])
        observed = alternatives if alternatives is not None else []
        fallback = verify_ask(registry, result, scenario, check, alternatives=observed)
    except ValueError as exc:
        return [str(exc)]
    if fallback != check.shared_with:
        return ["the alternate reader changed"]
    if check.alternatives is not None and check.alternatives != observed:
        return ["the alternate reader's scope or evidence changed"]
    return []


def verified_composition_review(project, candidate, check: AskVerification):
    """Create an unjudged verification draft with exact supplier and removal links."""
    from .reviews import ReviewRecord, supplier_changes, ask_changes
    from .workbench import build_review_record_from_candidate

    if not candidate.premises or candidate.scenario_mode not in {"answerable", "validated_premises"} or not all(
        row.get("validated_review_id") for row in candidate.premises
    ):
        raise ValueError("reviewed premise occurrences are required")
    raw = candidate.to_json()
    raw["scenario_mode"] = "answerable"
    draft = build_review_record_from_candidate(raw, verdict="unclear")
    scenario = draft.ask_scenario.model_dump()
    registry = project.registry
    result = solve(candidate.text, registry, retain_ask=True, reference_year=candidate.reference_year)
    hit = result.matched_ask(registry)
    if (not hit or hit[0].id != candidate.target_ask or hit[0].question_form != canonical_ask_form(candidate.ask_form)
            or ask_changes(hit[1], result.answer, scenario)):
        raise ValueError("the proposed composition no longer replays")
    if issues := verification_changes(registry, result, scenario):
        raise ValueError(issues[0])
    if result.answer.exact_value is not None and check.expected_exact is None:
        raise ValueError("provide an independent exact value")
    if result.answer.structured is not None and check.expected_structured is None:
        raise ValueError("provide an independent structured result")
    if check.expected_assumptions is None:
        raise ValueError("state the expected assumptions, including an empty set")
    observed = []
    fallback = verify_ask(registry, result, scenario, check, alternatives=observed)
    if result.answer.proof:
        scenario["answer"]["proof"] = proof_record(result.answer)
    controls = removal_readings(registry, result, scenario)
    if any(r.status == "unchanged" for r in controls):
        raise ValueError("a reviewed premise is unnecessary")
    scenario["verification"] = check.model_copy(update=dict(
        shared_with=fallback, alternatives=observed, removals=controls)).model_dump()
    if issues := supplier_changes(project, scenario):
        raise ValueError(issues[0])
    return ReviewRecord.model_validate(dict(draft.model_dump(), origin="verification", ask_scenario=scenario))


def verified_ask_review(project, target, text, question, check: AskVerification, *,
                        interpretation: str | None = None):
    """Build a draft from a synthetic contract, never a generated or human verdict."""
    from .ask_generation import _answer_json, _json_value
    from .reviews import AskScenarioReviewEvidence, ReviewRecord, reviewed_ask_match

    result = solve(text, project.registry, tracing=False, retain_ask=True, interpretation=interpretation)
    selected = reviewed_ask_match(result, result.matched_ask(project.registry), interpretation)
    if not selected or selected[0].id != target or not text.endswith(question):
        raise ValueError("the declared ask must win on the original question")
    answer, shape = _answer_json(result.answer)
    if result.answer.proof and getattr(result.question, "calculation", None):
        answer["proof"] = proof_record(result.answer)
    scenario = AskScenarioReviewEvidence(
        interpretation=interpretation,
        ask_form=selected[0].question_form,
        target_ask=target, scenario_mode="answerable", question=question, text=text,
        consumer=selected[1].get("consumer"), query=_json_value(selected[1]),
        question_frame=_json_value(result.question_frame.record()) if result.question_frame else None,
        answer=answer, answer_shape=shape, minimal=False,
    )
    if issue := proof_issue(result, scenario.model_dump()):
        raise ValueError(PROOF_MESSAGES[issue])
    observed = []
    fallback = verify_ask(project.registry, result, scenario.model_dump(), check, alternatives=observed)
    scenario.verification = check.model_copy(update={"shared_with": fallback, "alternatives": observed})
    identity = target + "\0" + text
    if interpretation:
        identity += "\0" + interpretation
    digest = hashlib.sha256(identity.encode()).hexdigest()[:20]
    return ReviewRecord(
        origin="verification", review_kind="ask", candidate_id="verified-" + digest,
        registry_fingerprint=project.registry.fingerprint, seed=0, sentence=question,
        context_before=[text[:-len(question)].strip()] if text != question else [],
        ask_scenario=scenario, verdict="unclear",
    )
