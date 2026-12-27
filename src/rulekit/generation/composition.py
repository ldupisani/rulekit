"""On-demand evidence coverage. Never called by runtime inference or inbox loading."""
from __future__ import annotations

from itertools import islice

from .ask_generation import _SearchBudget, generate_ask_scenario
from .fillers import GenerationError
from .reviews import (
    PASSING_REPLAYS, _is_clean_valid_review, _is_resolved_review, _live_ask_reviews,
    replay_ask_review, validated_premise_candidates,
)
from .scenario import _joined_reviews, _review_values


def composition_coverage(project, ask_id=None, *, seeds=(17,)):
    """Keep source validation, field agreement, solving and exact verification separate."""
    forms = [a for a in project.registry.ask_forms
             if (ask_id is None or a.id == ask_id) and a.generation.scenario
             and any(s.review_fields for s in a.generation.scenario.steps)]
    if not forms:
        return []
    sources = frozenset(rule for a in forms for s in a.generation.scenario.steps for rule in s.review_sources)
    pool = validated_premise_candidates(project, preserve_bindings_for=sources, only_named_sources=True)
    reviewed = {(r["ask_scenario"]["target_ask"], r["ask_scenario"]["text"],
                 tuple(r["ask_scenario"].get("premise_review_ids") or ())): r
                for r in _live_ask_reviews(project)
                if not _is_resolved_review(r) and _is_clean_valid_review(r)
                and r["ask_scenario"].get("verification")}
    verified_ids = {}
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
        pairs = list(islice(_joined_reviews(plan, pool, project.registry, budget), 65))
        trials = []
        for seed in seeds:
            try:
                sample = generate_ask_scenario(project, ask_id=form.id, ask_form=form.question_form,
                                               scenario_mode="validated_premises", seed=seed)
            except GenerationError as exc:
                trials.append(dict(seed=seed, answered=False, reason=str(exc), diagnostics=exc.diagnostics))
                continue
            links = [r["validated_review_id"] for r in sample.premises]
            prior = reviewed.get((form.id, sample.text, tuple(links)))
            if prior and prior["id"] not in verified_ids:
                passed = replay_ask_review(project, prior)["status"] in PASSING_REPLAYS
                verified_ids[prior["id"]] = prior["id"] if passed else None
            trials.append(dict(seed=seed, answered=True, text=sample.text, checks=sample.search_attempts,
                               sources=links, assumptions=sample.answer["assumptions"],
                               verified_review=verified_ids[prior["id"]] if prior else None))
        report.append(dict(ask=form.id, form=form.question_form, steps=steps,
                           combinations=min(len(pairs), 64), truncated=len(pairs) > 64,
                           conflicts=budget.report(form)["failures"], trials=trials))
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
    from .reviews import _read_reviewed_ask, _reviewed_facts_match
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
            expected = [dict(_fact_json(f, project), sentence=0) for f in facts]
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
