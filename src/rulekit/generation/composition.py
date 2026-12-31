"""On-demand evidence coverage. Never called by runtime inference or inbox loading."""
from __future__ import annotations

from itertools import islice

from .ask_generation import _SearchBudget, generate_ask_scenario
from .ask_verification import reviewed_operation
from .candidate import canonical_ask_form
from .catalogue import Catalogue
from .diversity import Diversity, source_ids
from .fillers import GenerationError
from .proof_checks import covers_premises
from .reviews import (
    PASSING_REPLAYS, _is_clean_valid_review, _is_resolved_review, _live_ask_reviews,
    replay_ask_review, review_replay, validated_premise_candidates,
)
from .scenario import _joined_reviews, _review_values, reviewed_questions


def _readiness(steps, report):
    if report["combinations"]:
        return "ready"
    if report["truncated"]:
        return "search_limited"
    if any(not s["validated"] for s in steps):
        return "missing_source"
    if any(not s["reusable"] for s in steps):
        return "missing_variation"
    reasons = {c["stage"] for c in report["conflicts"]}
    if reasons == {"distinct"}:
        return "missing_distinct_occurrence"
    return "incompatible_context"


class CompositionIndex:
    """Snapshot of independent judgments. Sampling history never enters the key."""

    def __init__(self, project):
        self.project = project
        self.documents = {}
        for row in _live_ask_reviews(project):
            scenario = row["ask_scenario"]
            links = tuple(scenario.get("premise_review_ids") or ())
            check = scenario.get("verification") or {}
            if (row.get("replacement_review_id") or not links or not all(links)
                    or check.get("removals") is None):
                continue
            key = (scenario["target_ask"], canonical_ask_form(scenario.get("ask_form")), links,
                   scenario.get("reference_year"), scenario.get("interpretation"))
            # Newest first. A failing update must not reveal an older approval.
            self.documents.setdefault(key, {}).setdefault(scenario["text"], row)

    def _passes(self, row):
        scenario = row["ask_scenario"]
        check, answer = scenario["verification"], scenario["answer"]
        count = len(scenario["premise_review_ids"])
        if (not _is_clean_valid_review(row) or not scenario.get("minimal")
                or check.get("expected_assumptions") is None or check.get("alternatives") is None
                or check.get("expected_exact") != answer.get("exact_value")
                or check.get("expected_structured") != answer.get("structured")
                or len(check["removals"]) != count
                or any(r["status"] == "unchanged" for r in check["removals"])):
            return False
        if "proof" in answer and not covers_premises(answer["proof"], count):
            return False
        return review_replay(self.project, row)["status"] in PASSING_REPLAYS

    def inspect(self, ask, form, text, links, *, year=None, interpretation=None, operation=None):
        key = (ask, canonical_ask_form(form), tuple(links), year, interpretation)
        siblings = self.documents.get(key, {})
        row = siblings.get(text)
        if not row:
            has_verified_input = any(self._passes(other) for other in siblings.values())
            return ("unexplored_inputs" if has_verified_input else "awaiting_verification"), None
        if operation:
            from ..kernel.calculations.capabilities import SPECIALIZATIONS

            expected = reviewed_operation(row["ask_scenario"])
            if (expected or operation in SPECIALIZATIONS) and expected != operation:
                return "unresolved", row
        return ("verified" if self._passes(row) else "unresolved"), row

    def __call__(self, ask, form, text, links, **context):
        status, row = self.inspect(ask, form, text, links, **context)
        if status != "verified":
            return dict(verified_review=None, controls=None, alternatives=None)
        check = row["ask_scenario"]["verification"]
        return dict(verified_review=row["id"], controls=check["removals"],
                    alternatives=check.get("alternatives"))


def composition_verifier(project):
    return CompositionIndex(project)


def composition_coverage(project, ask_id=None, *, seeds=(17,), exhaustive=False):
    """Keep source validation, field agreement, solving and exact verification separate."""
    seeds = tuple(seeds)
    if not seeds:
        raise ValueError("Specify at least one seed")
    forms = [a for a in project.registry.ask_forms
             if (ask_id is None or a.id == ask_id) and a.generation.scenario
             and any(s.review_fields for s in a.generation.scenario.steps)]
    typed = [target for target in Catalogue(project.registry).calculations
             if ask_id is None or ask_id == target]
    if not forms and not typed:
        return []
    sources = frozenset(rule for a in forms for s in a.generation.scenario.steps for rule in s.review_sources)
    pool = validated_premise_candidates(project, preserve_bindings_for=sources, only_named_sources=True) if sources else []
    verify = composition_verifier(project)
    report = []
    for form in forms:
        plan = form.generation.scenario
        steps = []
        for step in plan.steps:
            rows = [r for r in pool if r["target_rule"] in step.review_sources]
            steps.append(dict(
                rule=step.rule, alternatives=step.review_alternatives, fields=step.review_fields, validated=len(rows),
                contextual=sum(bool(r.get("context_before") or r.get("context_after")) for r in rows),
                reusable=[r["validated_review_id"] for r in rows if _review_values(step, r)],
            ))
        budget = _SearchBudget(48)
        joins = _joined_reviews(plan, pool, project.registry, budget)
        pairs = list(joins if exhaustive else islice(joins, 65))
        limited = not exhaustive and len(pairs) > 64
        if limited:
            pairs.pop()
        report.append(dict(ask=form.id, form=form.question_form, steps=steps,
                           eligible_sources=[source_ids(parts) for _, parts in pairs],
                           combinations=len(pairs), truncated=limited,
                           conflicts=budget.report(form)["failures"]))
        if exhaustive:
            from .composition_audit import collect_questions

            for joined, parts in pairs:
                collect_questions(report[-1], parts, reviewed_questions(project, form, joined, parts))
    if typed:
        from .calculations import composition_rows
        for target in typed:
            report.extend(composition_rows(project, target, exhaustive=exhaustive))
    for row in report:
        # A missing source in every permissible context is a validation gap.
        # Having sources still does not establish compatibility or a solution.
        contexts = row.get("contexts", [row["steps"]])
        paths = row.get("paths", [row])
        for steps, path in zip(contexts, paths, strict=True):
            path["readiness"] = _readiness(steps, path)
        # Report the most advanced option, but retain every path's blockers.
        states = ("ready", "search_limited", "incompatible_context", "missing_distinct_occurrence",
                  "missing_variation", "missing_source")
        status = min((p["readiness"] for p in paths), key=states.index)
        row["awaiting_sources"] = status not in ("ready", "search_limited")
        diversity = Diversity()
        trials = row["trials"] = []
        for seed in seeds:
            try:
                sample = generate_ask_scenario(project, ask_id=row["ask"], ask_form=row["form"],
                                               generation_path=row.get("generation_path"),
                                               scenario_mode="validated_premises", seed=seed,
                                               _diversity=diversity)
            except GenerationError as exc:
                trials.append(dict(seed=seed, answered=False, reason=str(exc), diagnostics=exc.diagnostics))
                continue
            diversity.record(sample)
            links = [r["validated_review_id"] for r in sample.premises]
            trials.append(dict(seed=seed, answered=True, text=sample.text, checks=sample.search_attempts,
                               question_draw=diversity.question_draw,
                               sources=links, assumptions=sample.answer["assumptions"],
                               **verify(row["ask"], row["form"], sample.text, links,
                                        operation=row.get("operation"),
                                        year=sample.reference_year, interpretation=sample.interpretation)))
        for trial in trials:
            if trial["answered"]:
                trial["readiness"] = "verified" if trial["verified_review"] else "answerable"
            elif any(x.get("exhausted") for x in trial["diagnostics"] or []):
                trial["readiness"] = "search_limited"
            else:
                trial["readiness"] = "solver_declined" if status == "ready" else status
        diversity.report(row)
        outcomes = {t["readiness"] for t in trials}
        if outcomes <= {"answerable", "verified"} and outcomes:
            row["awaiting_sources"] = False
            row["readiness"] = "answerable" if "answerable" in outcomes else "verified"
        else:
            row["readiness"] = ("partial" if len(outcomes)>1 else next(iter(outcomes),status))
    if exhaustive:
        from .composition_audit import verify_combinations

        verify_combinations(verify, report, ask_id)
    return report


def _observed_forms(reading, question, registry):
    """Only propose spellings already linked to a simple participant of this occurrence."""
    from ..kernel.reference_bindings import personal_form
    from ..kernel.reference_identity import reference_from_unit

    participants = set()
    for unit in reading.units:
        ref = reference_from_unit(unit)
        if unit.sense() in {"name", "noun"}:
            participants.update((ref, ref.owner))
    forms = {}
    for unit in question.units:
        if unit.sense() == "pronoun" and personal_form(unit, registry):
            ref = reference_from_unit(unit)
            if ref.resolved and not ref.described and ref in participants:
                forms.setdefault(ref.head, []).append(unit.surface)
    return forms


def extract_premises(project, review_id):
    """Re-read the saved story. Offer drafts only for independently stable occurrences."""
    from .explain import _bindings
    from .review_workflow import saved_review
    from .reviews import _read_reviewed_ask, _reviewed_facts_match, occurrence_facts
    from .sample import _fact_json, _premise_match_results, promote_reading_candidate, review_occurrences

    review = saved_review(project, review_id)
    scenario = review.get("ask_scenario")
    if (not scenario or _is_resolved_review(review) or not _is_clean_valid_review(review)
            or replay_ask_review(project, review)["status"] not in PASSING_REPLAYS):
        raise ValueError("A current, positively reviewed scenario is required")
    result, hit = _read_reviewed_ask(project, review)
    if not result.answer.committed or not result.question or not hit or hit[0].id != scenario["target_ask"]:
        raise ValueError("The reviewed answer is no longer supported")
    drafts = []
    story = scenario["text"].removesuffix(scenario["question"])
    for reading in result.premises:
        i = reading.sentence_index
        facts = [f for f in result.facts() if f.provenance.sentence == i]
        matches = _premise_match_results(result.document.rule_results.get(i, ()))
        for source in sorted({f.provenance.source for f in facts}):
            row = dict(sentence=reading.text, rule=source, sentence_index=i)
            drafts.append(row)
            if (source not in project.source_index.rules or reading.text not in story
                    or any(f.provenance.assumption for f in facts)):
                row["reason"] = "Not an independent asserted rule occurrence"
                continue
            if declaration := getattr(reading, "declaration", None):
                # Isolate only asserted declarations. Offsets are document
                # coordinates, so compare typed roles instead of absolute spans.
                sentence = scenario["text"][declaration.start:declaration.end]
                if scenario["text"][declaration.end:declaration.end+1] == ".":
                    sentence += "."
                row["sentence"] = sentence
                try:
                    candidate = promote_reading_candidate(project,rule_id=source,sentence=sentence)
                except GenerationError as exc:
                    row["reason"] = str(exc)
                    continue
                if (not candidate.clean_reading or candidate.target_bindings != dict(declaration.fields)
                        or len(candidate.facts) != 1):
                    row["reason"] = "Needs context or changes typed roles in isolation"
                    continue
                row["candidate"] = dict(candidate.to_json(), extracted_from=dict(
                    review_id=review_id, sentence_index=i, forms={}))
                continue
            targets = [m for m in matches if m.match.rule.id == source]
            eligible, shadowed = review_occurrences(targets, matches, project.registry)
            if shadowed or len(eligible) != 1:
                row["reason"] = "Missing, masked or ambiguous source occurrence"
                continue
            occurrence = eligible[0]
            try:
                candidate = promote_reading_candidate(
                    project, rule_id=source, sentence=reading.text,
                    target_units=tuple(occurrence.match.consumed),
                )
            except GenerationError as exc:
                row["reason"] = str(exc)
                continue
            try:
                expected = occurrence_facts([_fact_json(f, project) for f in facts], reading,
                                            source=i, destination=0)
            except ValueError as exc:
                row["reason"] = str(exc)
                continue
            if (not candidate.clean_reading or candidate.target_status != "matched"
                    or candidate.target_bindings != _bindings(occurrence)
                    or not _reviewed_facts_match(list(candidate.facts), expected)):
                row["reason"] = "Needs context or changes bindings, scope or facts in isolation"
                continue
            row["candidate"] = dict(candidate.to_json(), extracted_from=dict(
                review_id=review_id, sentence_index=i, forms=_observed_forms(reading, result.question, project.registry)))
    return drafts


def check_extraction(project, review):
    """Recheck provenance on save, including a change between preview and judgment."""
    from .workbench import build_review_record_from_candidate

    evidence = review.premise_evidence
    source = evidence.extracted_from
    for row in extract_premises(project, source.review_id):
        if row["sentence_index"] != source.sentence_index or "candidate" not in row:
            continue
        draft = build_review_record_from_candidate(row["candidate"], verdict="unclear")
        if (review.origin == draft.origin and review.sentence == draft.sentence
                and review.target_rule == draft.target_rule and review.seed == draft.seed
                and review.candidate_id == draft.candidate_id and review.premise_evidence == draft.premise_evidence
                and review.registry_fingerprint == draft.registry_fingerprint
                and review.requested_bindings == draft.requested_bindings
                and not review.context_before and not review.context_after):
            return
    raise ValueError("Source changed or the extracted occurrence differs from its independent reading")
