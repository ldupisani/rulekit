"""Passage-First 4-stage triage ('Why Did This Decline?' -> Guided Fix)."""

from __future__ import annotations

import re
from typing import Any

from ..data.project import Project
from ..data.registry import Registry
from ..data.schemas import AskRule, PatternRule
from ..generation.analysis_diagnostics import diagnose_near_misses
from ..kernel.engine import solve
from ..kernel.patterns import match_ask
from .ripple import fact_reachability_index
from .word_assist import build_word_patch, suggest_word_placement

_CAT_RE = re.compile(r"(?:∉|not in category|category)\s+[`'\"]([a-z][a-z0-9_]+)[`'\"]", re.I)


def _rule_signature_tokens(rule: PatternRule | AskRule) -> list[str]:
    out: list[str] = []
    for seq in rule.match.values():
        items = seq if seq and not isinstance(seq[0], list) else [t for s in seq for t in s]
        for tok in items:
            if tok.lit:
                out.append(f"lit:{tok.lit_options[0].lower()}")
            elif tok.type:
                out.append(f"type:{tok.type}")
            elif tok.cat:
                out.append(f"cat:{tok.cat}")
    return out


def _reading_signature_tokens(reading, reg: Registry) -> list[str]:
    out: list[str] = []
    for u in reading.units:
        senses = u.features.get("senses") or []
        val_kind = u.features.get("value_kind")
        if val_kind == "counted":
            out.append("type:counted")
        elif val_kind == "fraction":
            out.append("type:fraction")
        elif val_kind == "percent":
            out.append("type:percent")
        elif u.features.get("value") is not None:
            out.append("type:number")
        elif u.features.get("owner"):
            out.append("type:possessed")
        elif "proper_name" in senses or "name" in senses:
            out.append("type:name")
        elif "verb" in senses:
            out.append("type:verb")
        elif "pronoun" in senses:
            out.append("type:pronoun")
        elif "preposition" in senses or "conjunction" in senses or "article" in senses:
            out.append(f"lit:{u.surface.lower()}")
        elif "noun" in senses:
            out.append("type:noun")
    return out


def _jaccard(a: list[str], b: list[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def _find_closest_templates(project: Project, reading, *, is_question: bool, limit: int = 3) -> list[dict[str, Any]]:
    """Rank existing rules and YAML templates closest to ``reading``."""
    reg = project.registry
    r_sig = _reading_signature_tokens(reading, reg)
    pool = reg.asks if is_question else [r for r in reg.rules if r.generation != "safety"]

    scored: list[tuple[float, PatternRule | AskRule]] = []
    for rule in pool:
        sig = _rule_signature_tokens(rule)
        sim = _jaccard(r_sig, sig)
        if sim > 0.15:
            scored.append((sim, rule))
    scored.sort(key=lambda x: (-x[0], x[1].id))

    out: list[dict[str, Any]] = []
    for sim, rule in scored[:limit]:
        src = (
            project.source_index.asks.get(rule.id)
            if is_question
            else project.source_index.rules.get(rule.id)
        )
        emits = (
            [e.fact for e in rule.emits]
            if isinstance(rule, PatternRule)
            else [str(rule.resolves.get("consumer") or "clarification")]
        )
        out.append({
            "id": rule.id,
            "kind": "ask" if is_question else "premise",
            "similarity": round(sim * 100),
            "emits_or_consumer": emits,
            "source_file": str(src.path) if src else None,
            "source_line": src.line if src else None,
            "description": getattr(rule, "description", None),
        })
    return out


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
    reference_year: int | None = None,
) -> dict[str, Any]:
    """Diagnose why a passage declined across the 4-stage RuleKit pipeline."""
    reg = project.registry
    clean_text = text.strip()
    if not clean_text:
        raise ValueError("text must be non-empty")

    result = solve(clean_text, reg, reference_year=reference_year)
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
    ask_hit = match_ask(result.question, reg, store=result.store) if result.question else None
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
        }
        for f in result.store.facts
    ]
    reach = fact_reachability_index(reg)
    fact_query_summary: list[dict[str, Any]] = []
    dead_emitted: list[str] = []
    for ef in emitted_facts:
        # Map class name back to YAML fact name
        fname = next((k for k, cls in _FACT_CLASSES_MAP().items() if cls.__name__ == ef["type"]), ef["type"].lower())
        if fname == "batch_evidence" and ef["kind"]:
            asks_for = reach.get(f"batch:{ef['kind']}", [])
            label = f"batch_evidence(kind={ef['kind']})"
        else:
            asks_for = reach.get(fname, [])
            label = fname
        if not asks_for:
            dead_emitted.append(label)
        fact_query_summary.append({
            "fact": label,
            "source": ef["source"],
            "querying_ask_count": len(asks_for),
            "sample_asks": asks_for[:4],
        })

    # --- Determine primary diagnosis & build guided scaffold ---
    if answer.committed:
        diagnosis_stage = "committed"
        headline = f"Passage already commits answer: {answer.value}"
        recommendation = (
            "No pack edit needed for recognition. Compare the committed value against your "
            "expected answer or inspect proof/assumptions in Analyze."
        )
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
        headline = f"Premise rule gap on S{target_r.sentence_index + 1}: no rule matched"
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
        if not matched_ask_id and q_reading is not None:
            headline = (
                "Dead-fact / Ask rule gap: premises emitted facts, but no ask rule matched the question"
                if emitted_facts
                else "Ask rule gap: no ask rule matched the question"
            )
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
        "category_fix_candidates": category_fix_candidates[:5],
        "near_misses": near_misses[:5],
        "closest_templates": closest_templates,
        "scaffold": scaffold,
    }


def _FACT_CLASSES_MAP():
    from ..kernel.patterns import _FACT_CLASSES
    return _FACT_CLASSES
