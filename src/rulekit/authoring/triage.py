"""Passage-First 4-stage triage ('Why Did This Decline?' -> Guided Fix)."""

from __future__ import annotations

import re
from typing import Any

from ..data.project import Project
from ..generation.analysis_diagnostics import diagnose_near_misses
from ..kernel.engine import solve
from ..kernel.model import BatchEvidence
from ..kernel.patterns import _FACT_CLASSES, is_batch_fact
from ..kernel.source_coverage import uncovered_units
from .evidence_usage import batch_routes, declared_asks, fact_reachability_index, same_expected
from .similarity import align_reading_to_rules
from .template_catalog import draft_variant_scaffold_from_template, suggest_shared_templates_for_reading
from .word_assist import build_word_patch, suggest_word_placement

_CAT_RE = re.compile(r"(?:∉|not in category|category)\s+[`'\"]([a-z][a-z0-9_]+)[`'\"]", re.I)


def _find_closest_templates(project: Project, reading, *, is_question: bool, limit: int = 5) -> list[dict[str, Any]]:
    """Rank existing rules and YAML templates closest to ``reading`` via ordered alignment."""
    return align_reading_to_rules(project, reading, is_question=is_question, limit=limit)


def _draft_rule_scaffold(reading, closest: list[dict[str, Any]], *, is_question: bool) -> str:
    tokens: list[str] = []
    for i, u in enumerate(reading.units):
        senses = u.features.get("senses") or []
        vk = u.features.get("value_kind")
        if u.surface in {".", "?", ",", ";"}:
            continue
        if vk == "counted":
            tokens.append(f"      - {{slot: qty{i}, type: counted}}")
        elif vk == "fraction":
            tokens.append(f"      - {{slot: frac{i}, type: fraction}}")
        elif u.features.get("value") is not None:
            tokens.append(f"      - {{slot: num{i}, type: number}}")
        elif "proper_name" in senses or "name" in senses:
            tokens.append(f"      - {{slot: who{i}, type: entity, common_noun_cat: living_agent}}")
        elif "verb" in senses:
            tokens.append(f"      - {{slot: v{i}, type: verb, cat: action_verb}}")
        elif "preposition" in senses or "conjunction" in senses or "interrogative" in senses:
            tokens.append(f"      - {{lit: {u.surface.lower()!r}}}")
        elif "pronoun" in senses:
            tokens.append(f"      - {{slot: pron{i}, type: pronoun}}")
        else:
            tokens.append(f"      - {{slot: item{i}, type: noun}}")

    match_key = "question" if is_question else "sentence"
    ref_comment = (
        f"# Closest existing {'ask' if is_question else 'premise'}: {closest[0]['id']} ({closest[0]['similarity']}% match)\n"
        if closest else ""
    )
    if is_question:
        return (
            f"{ref_comment}asks:\n"
            "  - id: ask/draft-question\n"
            "    match:\n"
            f"      {match_key}:\n"
            + "\n".join(tokens)
            + "\n    resolves:\n"
            "      consumer: single-entity\n"
        )
    return (
        f"{ref_comment}rules:\n"
        "  - id: arithmetic/draft-premise\n"
        "    match:\n"
        f"      {match_key}:\n"
        + "\n".join(tokens)
        + "\n    where: []\n"
        "    emits:\n"
        "      - fact: quantity\n"
        "        fields: {}\n"
    )


def _draft_ask_coverage_stub(premise_id: str, ask_id: str, text: str, expected: Any) -> str:
    parts = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]
    premise_txt = " ".join(parts[:-1]) if len(parts) > 1 else text.strip()
    question_txt = parts[-1] if parts else text.strip()
    exp_repr = expected if expected is not None else "<expected>"
    return (
        f"# projects/curated/ask-coverage.yaml\n"
        f"  direct:\n"
        f"    {premise_id}:\n"
        f"      - ask: {ask_id}\n"
        f"        premise: {premise_txt!r}\n"
        f"        question: {question_txt!r}\n"
        f"        expect: {exp_repr}\n"
        f"        evidence: proof\n"
        f"        verification: recall\n"
        f"        variations:\n"
        f"          - {{question: '<decline control>', expect: null}}\n"
    )


def triage_passage(
    project: Project,
    text: str,
    *,
    expected_value: Any = None,
    expect_decline: bool = False,
    reference_year: int | None = None,
) -> dict[str, Any]:
    """Diagnose a passage and, optionally, compare its outcome to a control."""
    if expect_decline and expected_value is not None:
        raise ValueError("Supply either expected_value or expect_decline.")
    reg = project.registry
    clean_text = text.strip()
    if not clean_text:
        raise ValueError("text must be non-empty")

    result = solve(clean_text, reg, reference_year=reference_year, retain_ask=True)
    readings = result.premises + ([result.question] if result.question else [])
    answer = result.answer

    # --- Stage 1: Lexicon inspection ---
    unknown_tokens: list[dict[str, Any]] = []
    quarantined_tokens: list[dict[str, Any]] = []
    for r in readings:
        for u in r.units:
            for w in u.words:
                surf = (w.source or w.surface).strip()
                low = surf.lower()
                if u.features.get("unknown") and low.isalpha():
                    if not any(t["word"] == low for t in unknown_tokens):
                        unknown_tokens.append({
                            "word": low,
                            "surface": surf,
                            "sentence_index": r.sentence_index,
                            "sentence": r.text,
                        })
                if low in reg.quarantine:
                    if not any(t["word"] == low for t in quarantined_tokens):
                        quarantined_tokens.append({
                            "word": low,
                            "reason": reg.quarantine[low],
                            "sentence_index": r.sentence_index,
                        })

    lex_ok = not unknown_tokens and not quarantined_tokens

    # --- Premise & Ask match inspection ---
    unmatched_premises = [
        r for r in result.premises
        if not result.document.rule_results.get(r.sentence_index)
    ]
    matched_premise_ids = sorted({
        m.match.rule.id
        for hits in result.document.rule_results.values()
        for m in hits
    })
    ask_hit = result.matched_ask(reg)
    unmatched_units = ([u.surface for u in uncovered_units(result.question, ask_hit[2].consumed)]
                       if ask_hit else [])
    expected_match = None
    if expect_decline:
        expected_match = not answer.committed
    elif expected_value is not None:
        expected_match = answer.committed and same_expected(answer.value, expected_value)
    matched_ask_id = ask_hit[0].id if ask_hit else None

    # Gather near-misses on first unmatched premise (or on the question if all premises matched)
    near_miss_target = (
        unmatched_premises[0]
        if unmatched_premises
        else (result.question if result.question and not matched_ask_id else None)
    )
    near_misses: list[dict[str, Any]] = []
    if near_miss_target is not None:
        try:
            near_misses = diagnose_near_misses(
                project,
                clean_text,
                sentence_index=near_miss_target.sentence_index,
                limit=6,
                reference_year=reference_year,
            )
        except Exception:  # noqa: BLE001
            near_misses = []

    # --- Stage 2: Category / compatibility gate detection ---
    category_fix_candidates: list[dict[str, Any]] = []
    for nm in near_misses:
        passed = nm.get("passed_count", 0)
        total = max(1, nm.get("total_count", 1))
        ratio = passed / total
        is_guard_only = nm.get("stage") == "guard"
        failed_checks = [c for c in nm.get("checks", []) if not c.get("ok")]
        extracted_cats: list[dict[str, Any]] = []
        for fc in failed_checks:
            detail = str(fc.get("detail") or "")
            bound = str(fc.get("bound") or "")
            for m in _CAT_RE.finditer(detail):
                cat = m.group(1)
                if cat in reg.category_parents:
                    extracted_cats.append({
                        "category": cat,
                        "bound_word": bound,
                        "gate": fc.get("gate"),
                        "detail": detail,
                    })
        if (is_guard_only or ratio >= 0.65) and (extracted_cats or is_guard_only):
            category_fix_candidates.append({
                "rule_id": nm["rule_id"],
                "kind": nm["kind"],
                "stage": nm["stage"],
                "match_pct": round(ratio * 100),
                "verdict": nm["verdict"],
                "failed_checks": failed_checks[:3],
                "suggested_categories": extracted_cats,
            })

    # --- Stage 4: Fact -> Ask -> Consumer reachability ---
    emitted_facts = [
        {
            "type": type(f).__name__,
            "source": f.provenance.source,
            "kind": getattr(f, "kind", None),
            "credited": isinstance(f, BatchEvidence) and f.key() in result.log.consumed_batch_keys,
        }
        for f in result.store.facts
    ]
    reach = fact_reachability_index(reg)
    routes = batch_routes(reg)
    declared, coverage_error = declared_asks(project)
    fact_query_summary: list[dict[str, Any]] = []
    dead_emitted: list[str] = []
    for ef in emitted_facts:
        # Map class name back to YAML fact name
        fname = next((k for k, cls in _FACT_CLASSES.items() if cls.__name__ == ef["type"]), ef["type"].lower())
        paths = routes.get(ef["kind"], []) if is_batch_fact(fname) else []
        if is_batch_fact(fname) and ef["kind"]:
            asks_for = reach.get(f"batch:{ef['kind']}", [])
            label = f"{fname}(kind={ef['kind']})"
        else:
            asks_for = reach.get(fname, [])
            label = fname
        examples = declared.get(ef["source"], [])
        if not asks_for and not paths and not examples and not coverage_error:
            dead_emitted.append(label)
        fact_query_summary.append({
            "fact": label,
            "source": ef["source"],
            "querying_ask_count": len(asks_for),
            "evidence_routes": paths,
            "observed_asks": [matched_ask_id] if matched_ask_id and ef["credited"] else [],
            "check_only": bool(paths) and not asks_for,
            "declared_asks": examples,
            "sample_asks": asks_for[:4],
        })

    # --- Determine primary diagnosis & build guided scaffold ---
    closest_shared_templates: list[dict[str, Any]] = []
    if expect_decline and expected_match:
        diagnosis_stage = "expected_decline"
        headline = "The reader declined as expected."
        recommendation = "Inspect the decline reason to verify the intended boundary."
        scaffold = ""
        closest_templates = []
    elif answer.committed:
        if expected_match is False:
            diagnosis_stage = "ask_or_consumer"
            expected = "a decline" if expect_decline else expected_value
            headline = f"Expected {expected}, but {matched_ask_id or 'the reader'} returned {answer.value}."
            recommendation = (
                "Compare the question bindings with the selected facts and check the expected value. "
                "Inspect the proof before extending the premise rules."
            )
        else:
            diagnosis_stage = "committed"
            headline = f"Passage already commits answer: {answer.value}"
            recommendation = "Inspect the proof and assumptions in Analyze."
        if unmatched_units:
            recommendation += " Check how the consumer handles words outside the ask match."
        scaffold = ""
        closest_templates: list[dict[str, Any]] = []
    elif not lex_ok:
        diagnosis_stage = "lexicon"
        missing_names = [t["word"] for t in unknown_tokens] + [t["word"] for t in quarantined_tokens]
        headline = f"Lexicon gap: {', '.join(missing_names)}"
        recommendation = (
            "Add the missing word(s) via Author → Add Word (‘Behaves Like…’) before considering "
            "any new rule — existing rules may match immediately once vocabulary is placed."
        )
        first_w = (unknown_tokens or quarantined_tokens)[0]["word"]
        sugg = suggest_word_placement(project, first_w, sentences=[clean_text])
        top_cats = [c["category"] for c in sugg["suggestions"][:2]]
        patch = build_word_patch(project, first_w, senses=sugg["senses"], categories=top_cats)
        scaffold = "\n\n".join(f"# {s['file']}\n{s['snippet']}" for s in patch["snippets"])
        closest_templates = []
    elif category_fix_candidates:
        diagnosis_stage = "category"
        top = category_fix_candidates[0]
        headline = f"Category / frame gap — do NOT write a new rule ({top['rule_id']} is a {top['match_pct']}% near-miss)"
        recommendation = (
            f"{top['rule_id']} already matches this sentence's grammar; only a category or "
            "compatibility check blocked it. Extending the missing category or frame is cleaner "
            "and safer than duplicating the rule."
        )
        if top["suggested_categories"]:
            sc = top["suggested_categories"][0]
            cat_ref = project.source_index.categories.get(sc["category"])
            cat_file = str(cat_ref.path) if cat_ref else "packs/core-english/categories/core.yaml"
            scaffold = (
                f"# {cat_file}\n"
                f"members:\n"
                f"  {sc['category']}: [..., {sc['bound_word'] or '<word>'}]\n"
            )
        else:
            fc = top["failed_checks"][0] if top["failed_checks"] else {}
            scaffold = (
                f"# Blocked guard on {top['rule_id']}:\n"
                f"# {fc.get('gate', 'where')}: {fc.get('detail', top['verdict'])}\n"
            )
        closest_templates = []
    elif unmatched_premises:
        diagnosis_stage = "premise_rule"
        target_r = unmatched_premises[0]
        closest_templates = _find_closest_templates(project, target_r, is_question=False)
        closest_shared_templates = suggest_shared_templates_for_reading(
            project, target_r, is_question=False, limit=3
        )
        headline = f"Premise rule gap on S{target_r.sentence_index + 1}: no rule matched"
        if closest_shared_templates and closest_shared_templates[0]["similarity"] >= 55:
            top_sh = closest_shared_templates[0]
            recommendation = (
                f"No existing premise rule matched. Prefer instantiating shared template "
                f"{top_sh['pack']}:{top_sh['rel_path']}#{top_sh['name']} ({top_sh['similarity']}% aligned) "
                "via template_imports + variants instead of writing a standalone rule."
            )
            scaffold = draft_variant_scaffold_from_template(top_sh, is_question=False)
        else:
            recommendation = (
                "No existing premise rule matched this sentence structure. Prefer adding a variant to "
                "one of the closest rules/templates below rather than authoring from scratch."
            )
            scaffold = _draft_rule_scaffold(target_r, closest_templates, is_question=False)
    else:
        diagnosis_stage = "ask_or_consumer"
        q_reading = result.question
        closest_templates = (
            _find_closest_templates(project, q_reading, is_question=True)
            if q_reading is not None and not matched_ask_id
            else []
        )
        closest_shared_templates = (
            suggest_shared_templates_for_reading(project, q_reading, is_question=True, limit=3)
            if q_reading is not None and not matched_ask_id
            else []
        )
        if not matched_ask_id and q_reading is not None:
            headline = (
                "The premises emitted facts. No ask rule matched the question."
                if emitted_facts else "No ask rule matched the question."
            )
            if closest_shared_templates and closest_shared_templates[0]["similarity"] >= 55:
                top_sh = closest_shared_templates[0]
                recommendation = (
                    f"Premises succeeded. Prefer instantiating shared ask template "
                    f"{top_sh['pack']}:{top_sh['rel_path']}#{top_sh['name']} ({top_sh['similarity']}% aligned) "
                    "via template_imports + ask_variants and pair it with ask-coverage.yaml."
                )
                scaffold = draft_variant_scaffold_from_template(top_sh, is_question=True)
            else:
                recommendation = (
                    "Premises succeeded. Add an ask variant or alternate_form matching the question "
                    "phrasing and pair it with a synthetic ask-coverage.yaml entry."
                )
                scaffold = _draft_rule_scaffold(q_reading, closest_templates, is_question=True)
            if matched_premise_ids:
                scaffold += "\n" + _draft_ask_coverage_stub(
                    matched_premise_ids[0], "ask/draft-question", clean_text, expected_value
                )
        else:
            headline = f"Consumer declined after matching {matched_ask_id}: {answer.reason}"
            recommendation = (
                "Both premise and ask rules matched, but a precision guard or missing evidence field "
                "declined the answer. Inspect emitted fact fields and consumer guards."
            )
            scaffold = (
                f"# Matched premises: {', '.join(matched_premise_ids) or '(none)'}\n"
                f"# Matched ask: {matched_ask_id}\n"
                f"# Decline reason: {answer.reason}\n"
            )

    stages = [
        {
            "stage": "lexicon",
            "label": "1. Lexicon",
            "status": "ok" if lex_ok else "fail",
            "summary": "All words known" if lex_ok else f"{len(unknown_tokens)} unknown, {len(quarantined_tokens)} quarantined",
        },
        {
            "stage": "category",
            "label": "2. Categories & Frames",
            "status": "fail" if diagnosis_stage == "category" else ("ok" if lex_ok else "warn"),
            "summary": (
                f"{len(category_fix_candidates)} near-miss gate failure(s)"
                if category_fix_candidates
                else ("No single-gate blocks" if lex_ok else "Blocked by lexicon")
            ),
        },
        {
            "stage": "premise_rule",
            "label": "3. Premise Rules",
            "status": (
                "ok" if not unmatched_premises
                else ("warn" if category_fix_candidates else "fail")
            ),
            "summary": (
                f"{len(matched_premise_ids)} rule(s) matched"
                if not unmatched_premises
                else f"{len(unmatched_premises)} premise(s) unmatched"
            ),
        },
        {
            "stage": "ask_or_consumer",
            "label": "4. Ask & Consumer",
            "status": (
                "ok" if expect_decline and expected_match else
                "fail" if answer.committed and expected_match is False else
                "warn" if answer.committed and unmatched_units else
                "ok" if answer.committed
                else ("fail" if diagnosis_stage == "ask_or_consumer" else ("ok" if matched_ask_id else "warn"))
            ),
            "summary": (
                f"Committed {answer.value} via {matched_ask_id}"
                if answer.committed
                else (f"Matched {matched_ask_id} (declined)" if matched_ask_id else "No ask rule matched")
            ),
        },
    ]

    return {
        "text": clean_text,
        "expected_value": expected_value,
        "expect_decline": expect_decline,
        "expected_match": expected_match,
        "unmatched_question_units": unmatched_units,
        "committed": answer.committed,
        "actual_value": answer.value if answer.committed else None,
        "decline_reason": None if answer.committed else answer.reason,
        "diagnosis_stage": diagnosis_stage,
        "headline": headline,
        "recommendation": recommendation,
        "stages": stages,
        "unknown_tokens": unknown_tokens,
        "quarantined_tokens": quarantined_tokens,
        "matched_premises": matched_premise_ids,
        "matched_ask": matched_ask_id,
        "emitted_facts": fact_query_summary,
        "dead_facts": dead_emitted,
        "coverage_error": coverage_error,
        "category_fix_candidates": category_fix_candidates[:5],
        "near_misses": near_misses[:5],
        "closest_templates": closest_templates,
        "closest_shared_templates": closest_shared_templates,
        "scaffold": scaffold,
    }
