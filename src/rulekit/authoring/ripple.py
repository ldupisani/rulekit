"""Pre-save dry-run ripple analysis, rule readiness checks, and scoped canary retest."""

from __future__ import annotations

from collections import defaultdict
from threading import Lock
import time
from typing import Any

from ..data.project import Project
from ..data.registry import Registry
from ..data.schemas import AskRule, MatchToken, PatternRule
from ..generation.ask_coverage import AskCoverage
from ..generation.reviews import read_review_history, review_replay
from ..generation.sample import GenerationError, generate_candidate
from ..kernel import answer as _answer_mod  # noqa: F401 - ensures consumers are registered
from ..kernel.consumers import CONSUMER_CONTRACTS
from ..kernel.engine import solve
from ..kernel.patterns import _FACT_CLASSES, is_batch_fact, match_ask
from ..lint.blast_radius import blast_radius
from ..lint.checks import _literal_checks, lint_checks
from ..lint.overlap import Finding, _sentence_seq, _specificity_key, rules_overlap
from ..lint.templates import find_matching_shared_template, lint_templates
from .evidence_usage import batch_routes, fact_reachability_index, same_expected
from .shadow import compile_shadow_project
from .similarity import find_similar_rules

_BASE_LINT_CACHE_LOCK = Lock()
_BASE_LINT_CACHE: dict[str, set[tuple[str, str, str]]] = {}

# Content-word senses that should never appear as bare `lit:` gates in rules
_CONTENT_SENSES = frozenset({"noun", "verb", "adjective"})
_SKELETON_SENSES = frozenset({
    "article", "preposition", "conjunction", "auxiliary", "modal",
    "pronoun", "particle", "negator", "interrogative", "quantifier",
    "possessive", "existential", "operator", "aggregate",
})


def _finding_key(finding) -> tuple[str, str, str]:
    return (str(finding.level), str(finding.code), str(finding.message))


def _base_lint_keys(reg: Registry) -> set[tuple[str, str, str]]:
    with _BASE_LINT_CACHE_LOCK:
        cached = _BASE_LINT_CACHE.get(reg.fingerprint)
        if cached is not None:
            return cached
    keys = {
        _finding_key(f)
        for f in lint_checks(reg)
        if f.level != "info"
    }
    with _BASE_LINT_CACHE_LOCK:
        if len(_BASE_LINT_CACHE) > 4:
            _BASE_LINT_CACHE.clear()
        _BASE_LINT_CACHE[reg.fingerprint] = keys
    return keys


def _delta_overlap_findings(
    base: Registry,
    shadow: Registry,
    focus_rule_ids: set[str],
) -> list[Finding]:
    """Compute newly introduced overlap/overlap-tie findings for ``focus_rule_ids`` in O(|focus| * N)."""
    if not focus_rule_ids:
        return []
    shadow_rules = [r for r in shadow.rules if _sentence_seq(r) is not None]
    base_by_id = {r.id: r for r in base.rules if _sentence_seq(r) is not None}
    focus_rules = [r for r in shadow_rules if r.id in focus_rule_ids]
    seen_pairs: set[tuple[str, str]] = set()
    findings: list[Finding] = []
    for a in focus_rules:
        emit_a = {e.fact for e in a.emits}
        if not emit_a:
            continue
        for b in shadow_rules:
            if a.id == b.id or a.phase != b.phase:
                continue
            pair = (min(a.id, b.id), max(a.id, b.id))
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            emit_b = {e.fact for e in b.emits}
            if not (emit_a & emit_b):
                continue
            witness = rules_overlap(a, b, shadow)
            if witness is None:
                continue
            # Skip if the exact same pair already overlapped identically in base
            ba = base_by_id.get(a.id)
            bb = base_by_id.get(b.id)
            if ba is not None and bb is not None and rules_overlap(ba, bb, base) is not None:
                continue
            ka, kb = _specificity_key(a, shadow), _specificity_key(b, shadow)
            overridden = (
                (a.overrides and a.overrides.get("rule") == b.id)
                or (b.overrides and b.overrides.get("rule") == a.id)
            )
            if ka == kb and not overridden:
                findings.append(
                    Finding(
                        "error", "overlap-tie",
                        f"{a.id} and {b.id} overlap with EQUAL specificity — "
                        f"neither can shadow; both would fire and may collide. "
                        f'Witness: "{witness}". Narrow a category gate or add overrides.',
                    )
                )
            else:
                narrow, broad = (a, b) if ka > kb else (b, a)
                findings.append(
                    Finding(
                        "warning", "overlap",
                        f"{narrow.id} (more specific) overlaps {broad.id}; the "
                        f"narrow rule shadows on shared matches. "
                        f'Witness: "{witness}".',
                    )
                )
    return findings


def _rule_dump(rule: PatternRule | AskRule) -> dict[str, Any]:
    return rule.model_dump(exclude_none=True, exclude_defaults=True, warnings=False)


def _flatten_tokens(rule: PatternRule | AskRule) -> list[MatchToken]:
    out: list[MatchToken] = []
    for seq in rule.match.values():
        items = seq if seq and not isinstance(seq[0], list) else [t for s in seq for t in s]
        for tok in items:
            out.append(tok)
            if tok.opt:
                out.extend(tok.opt)
    return out


def _diff_registries(base: Registry, shadow: Registry) -> dict[str, Any]:
    base_words = set(base.lexicon)
    shadow_words = set(shadow.lexicon)
    added_words = sorted(shadow_words - base_words)
    removed_words = sorted(base_words - shadow_words)
    modified_words = sorted(
        w for w in (base_words & shadow_words)
        if base.lexicon[w].model_dump() != shadow.lexicon[w].model_dump()
    )

    base_cats = set(base.category_parents)
    shadow_cats = set(shadow.category_parents)
    added_cats = sorted(shadow_cats - base_cats)
    removed_cats = sorted(base_cats - shadow_cats)

    cat_membership_changes: list[dict[str, Any]] = []
    touched_categories: set[str] = set(added_cats) | set(removed_cats)
    for cat in sorted(shadow_cats):
        old_m = set(base.explicit_category_members.get(cat, ()))
        new_m = set(shadow.explicit_category_members.get(cat, ()))
        old_p = base.category_parents.get(cat)
        new_p = shadow.category_parents.get(cat)
        old_inc = set(base.category_includes.get(cat, ()))
        new_inc = set(shadow.category_includes.get(cat, ()))
        old_sr = dict(base.selectional_roles.get(cat, {}))
        new_sr = dict(shadow.selectional_roles.get(cat, {}))
        if old_m != new_m or old_p != new_p or old_inc != new_inc or old_sr != new_sr:
            touched_categories.add(cat)
            added_m = sorted(new_m - old_m)
            removed_m = sorted(old_m - new_m)
            if added_m or removed_m or old_p != new_p or old_inc != new_inc or old_sr != new_sr:
                cat_membership_changes.append({
                    "category": cat,
                    "added_members": added_m,
                    "removed_members": removed_m,
                    "parent_changed": old_p != new_p,
                    "includes_changed": old_inc != new_inc,
                    "frames_changed": old_sr != new_sr,
                    "ancestors": shadow.cat_ancestors(cat),
                })

    base_rules = {r.id: r for r in base.rules}
    shadow_rules = {r.id: r for r in shadow.rules}
    added_rules = sorted(set(shadow_rules) - set(base_rules))
    removed_rules = sorted(set(base_rules) - set(shadow_rules))
    modified_rules = sorted(
        rid for rid in (set(base_rules) & set(shadow_rules))
        if _rule_dump(base_rules[rid]) != _rule_dump(shadow_rules[rid])
    )

    base_asks = {a.id: a for a in base.asks}
    shadow_asks = {a.id: a for a in shadow.asks}
    added_asks = sorted(set(shadow_asks) - set(base_asks))
    removed_asks = sorted(set(base_asks) - set(shadow_asks))
    modified_asks = sorted(
        aid for aid in (set(base_asks) & set(shadow_asks))
        if _rule_dump(base_asks[aid]) != _rule_dump(shadow_asks[aid])
    )

    return {
        "added_words": added_words,
        "removed_words": removed_words,
        "modified_words": modified_words,
        "added_categories": added_cats,
        "removed_categories": removed_cats,
        "category_changes": cat_membership_changes,
        "touched_categories": sorted(touched_categories),
        "added_rules": added_rules,
        "removed_rules": removed_rules,
        "modified_rules": modified_rules,
        "added_asks": added_asks,
        "removed_asks": removed_asks,
        "modified_asks": modified_asks,
    }


def _check_word_conflicts(shadow: Registry, words: list[str]) -> list[dict[str, Any]]:
    conflicts: list[dict[str, Any]] = []
    for word in words:
        cats = set(shadow.word_categories.get(word, ()))
        # Disjointness conflicts across effective categories
        seen_pairs: set[tuple[str, str]] = set()
        for cat in sorted(cats):
            for other in shadow.category_disjoint.get(cat, ()):
                if other in cats:
                    pair = (min(cat, other), max(cat, other))
                    if pair not in seen_pairs:
                        seen_pairs.add(pair)
                        conflicts.append({
                            "kind": "disjoint",
                            "word": word,
                            "categories": list(pair),
                            "message": f"‘{word}’ belongs to disjoint categories {pair[0]!r} and {pair[1]!r}.",
                        })
        # Opposing polarity conflicts
        pos_cats = sorted(c for c in cats if shadow.category_polarity.get(c) == 1)
        neg_cats = sorted(c for c in cats if shadow.category_polarity.get(c) == -1)
        if pos_cats and neg_cats:
            conflicts.append({
                "kind": "polarity",
                "word": word,
                "categories": [pos_cats[0], neg_cats[0]],
                "message": (
                    f"‘{word}’ has opposing polarities (+1 via {pos_cats[0]!r}, "
                    f"-1 via {neg_cats[0]!r})."
                ),
            })
    return conflicts


def _rule_readiness_checks(
    shadow_project: Project,
    rule_ids: list[str],
    ask_ids: list[str],
) -> list[dict[str, Any]]:
    shadow = shadow_project.registry
    reach = fact_reachability_index(shadow)
    routes = batch_routes(shadow)
    rules_by_id = {r.id: r for r in shadow.rules}
    asks_by_id = {a.id: a for a in shadow.asks}
    tmpl_index = shadow_project.source_index.rule_templates
    has_shared_libs = any(p.templates for p in shadow_project.packs)
    lit_findings = _literal_checks(shadow)
    lit_by_rule: dict[str, list[str]] = defaultdict(list)
    for f in lit_findings:
        for rid in (*rule_ids, *ask_ids):
            if rid in f.message:
                lit_by_rule[rid].append(f.message)

    reports: list[dict[str, Any]] = []
    for rid in rule_ids:
        rule = rules_by_id.get(rid)
        if rule is None:
            continue
        tokens = _flatten_tokens(rule)
        checks: list[dict[str, Any]] = []

        # 1. Closed-class literal check
        bad_lits: list[str] = []
        for tok in tokens:
            for lit in tok.lit_options:
                ent = shadow.lexicon.get(lit.lower())
                if ent and (set(ent.senses) & _CONTENT_SENSES) and not (set(ent.senses) & _SKELETON_SENSES):
                    bad_lits.append(lit)
        lit_issues = lit_by_rule.get(rid, [])
        if bad_lits or lit_issues:
            checks.append({
                "id": "literals",
                "status": "fail",
                "label": "Closed-class literal hygiene",
                "message": (
                    f"Content-word literal(s) {bad_lits!r} should use category gates."
                    if bad_lits else lit_issues[0]
                ),
            })
        else:
            checks.append({
                "id": "literals",
                "status": "pass",
                "label": "Closed-class literal hygiene",
                "message": "Only closed-class grammatical literals used.",
            })

        # 2. Obligations check
        def _cat_root_sense(cat_name: str) -> str | None:
            anc = shadow.cat_ancestors(cat_name)
            return anc[-1] if anc else None

        verb_slots = [
            tok.slot for tok in tokens
            if tok.slot and (tok.type == "verb" or (tok.cat and _cat_root_sense(tok.cat) == "verb"))
        ]
        satisfied_slots = set(rule.satisfies)
        unsat_verbs = [s for s in verb_slots if s not in satisfied_slots]
        if verb_slots and unsat_verbs:
            checks.append({
                "id": "obligations",
                "status": "warn",
                "label": "Grammatical obligations",
                "message": f"Verb slot(s) {unsat_verbs!r} have no explicit `satisfies:` entry.",
            })
        else:
            checks.append({
                "id": "obligations",
                "status": "pass",
                "label": "Grammatical obligations",
                "message": (
                    f"Satisfies declared on {len(satisfied_slots)} slot(s)."
                    if satisfied_slots else "No open verb obligations detected."
                ),
            })

        # 3. Selectional role / compatibility hygiene
        has_vrc = any(
            getattr(w, "verb_roles_compatible", None) is not None
            or getattr(w, "verb_role_compatible", None) is not None
            for w in rule.where
        )
        framed_verb_cats = [
            tok.cat for tok in tokens
            if tok.cat and tok.cat in shadow.selectional_roles
        ]
        if framed_verb_cats and not has_vrc:
            checks.append({
                "id": "selectional",
                "status": "warn",
                "label": "Selectional role guard",
                "message": (
                    f"Framed verb category {framed_verb_cats[0]!r} matched without "
                    "`verb_roles_compatible` in `where:`."
                ),
            })
        else:
            checks.append({
                "id": "selectional",
                "status": "pass",
                "label": "Selectional role guard",
                "message": (
                    "verb_roles_compatible enforces declared frame constraints."
                    if has_vrc else "No unguarded selectional frame detected."
                ),
            })

        # 4. Overlap & shadowing check against all other rules
        overlaps: list[dict[str, str]] = []
        for other in shadow.rules:
            if other.id == rule.id:
                continue
            witness = rules_overlap(rule, other, shadow)
            if witness is not None:
                overlaps.append({"other_rule": other.id, "witness": witness})
                if len(overlaps) >= 3:
                    break
        if overlaps:
            checks.append({
                "id": "overlap",
                "status": "warn",
                "label": "Overlap & shadowing check",
                "message": (
                    f"Overlaps with {overlaps[0]['other_rule']!r} "
                    f"(witness: {overlaps[0]['witness']!r})."
                ),
                "overlaps": overlaps,
            })
        else:
            checks.append({
                "id": "overlap",
                "status": "pass",
                "label": "Overlap & shadowing check",
                "message": f"0 static overlaps across {len(shadow.rules)} premise rules.",
            })

        # 5. Fact -> Ask -> Consumer reachability (dead-fact check)
        dead_facts: list[str] = []
        queried_asks: set[str] = set()
        check_only = []
        for emit in rule.emits:
            fname = emit.fact
            if fname not in _FACT_CLASSES:
                dead_facts.append(fname)
                continue
            bkind = emit.fields.get("kind") if isinstance(emit.fields, dict) else None
            if is_batch_fact(fname) and isinstance(bkind, str):
                asks_for = reach.get(f"batch:{bkind}", [])
                if not asks_for and routes.get(bkind):
                    check_only.append(bkind)
                elif not asks_for:
                    dead_facts.append(f"{fname}(kind={bkind})")
                else:
                    queried_asks.update(asks_for)
            else:
                asks_for = reach.get(fname, [])
                if not asks_for:
                    dead_facts.append(fname)
                else:
                    queried_asks.update(asks_for)
        if dead_facts:
            checks.append({
                "id": "reachability",
                "status": "fail",
                "label": "Fact → Ask → Consumer reachability",
                "message": f"No consumer contract lists a path for {', '.join(dead_facts)}.",
            })
        elif rule.emits:
            checks.append({
                "id": "reachability",
                "status": "pass",
                "label": "Fact → Ask → Consumer reachability",
                "message": f"Consumer contracts suggest {len(queried_asks)} possible ask rule(s).",
                "sample_asks": sorted(queried_asks)[:5],
                "check_only": check_only,
            })
        else:
            checks.append({
                "id": "reachability",
                "status": "pass",
                "label": "Fact → Ask → Consumer reachability",
                "message": "Guard/context rule emits no standalone facts.",
            })

        # 6. Shared template reuse check (standalone rule vs shared library templates)
        if rid in tmpl_index:
            tref = tmpl_index[rid]
            checks.append({
                "id": "template_reuse",
                "status": "pass",
                "label": "Shared template reuse",
                "message": f"Instantiated from template {tref.label!r} ({tref.path.name}).",
            })
        elif has_shared_libs:
            match = find_matching_shared_template(shadow_project, rule)
            if match is not None:
                checks.append({
                    "id": "template_reuse",
                    "status": "warn",
                    "label": "Shared template reuse",
                    "message": (
                        f"Matches shared template {match['import_spec']}#{match['template_name']} — "
                        "instantiate via template_imports + variants instead of duplicating."
                    ),
                    "suggested_yaml": match["snippet"],
                    "template": {
                        "import_spec": match["import_spec"],
                        "template_name": match["template_name"],
                        "pack": match["pack"],
                    },
                })
            else:
                checks.append({
                    "id": "template_reuse",
                    "status": "pass",
                    "label": "Shared template reuse",
                    "message": "No exact shared template duplicate detected.",
                })

        reports.append({"id": rid, "kind": "premise", "checks": checks})

    for aid in ask_ids:
        ask = asks_by_id.get(aid)
        if ask is None:
            continue
        checks = []
        consumers = []
        if ask.resolves and isinstance(ask.resolves.get("consumer"), str):
            consumers.append(str(ask.resolves["consumer"]))
        for interp in ask.interpretations:
            if interp.resolves and isinstance(interp.resolves.get("consumer"), str):
                consumers.append(str(interp.resolves["consumer"]))
        unknown = [c for c in consumers if c not in CONSUMER_CONTRACTS]
        if unknown or not consumers:
            checks.append({
                "id": "consumer",
                "status": "fail",
                "label": "Registered answer consumer",
                "message": (
                    f"Unknown consumer(s): {unknown!r}."
                    if unknown else "Ask declares no resolves.consumer."
                ),
            })
        else:
            checks.append({
                "id": "consumer",
                "status": "pass",
                "label": "Registered answer consumer",
                "message": f"Routes cleanly to registered consumer(s): {', '.join(consumers)}.",
            })
        if aid in tmpl_index:
            tref = tmpl_index[aid]
            checks.append({
                "id": "template_reuse",
                "status": "pass",
                "label": "Shared template reuse",
                "message": f"Instantiated from template {tref.label!r} ({tref.path.name}).",
            })
        elif has_shared_libs:
            match = find_matching_shared_template(shadow_project, ask)
            if match is not None:
                checks.append({
                    "id": "template_reuse",
                    "status": "warn",
                    "label": "Shared template reuse",
                    "message": (
                        f"Matches shared template {match['import_spec']}#{match['template_name']} — "
                        "instantiate via template_imports + ask_variants instead of duplicating."
                    ),
                    "suggested_yaml": match["snippet"],
                    "template": {
                        "import_spec": match["import_spec"],
                        "template_name": match["template_name"],
                        "pack": match["pack"],
                    },
                })
            else:
                checks.append({
                    "id": "template_reuse",
                    "status": "pass",
                    "label": "Shared template reuse",
                    "message": "No exact shared template duplicate detected.",
                })
        reports.append({"id": aid, "kind": "ask", "checks": checks})

    return reports


def _run_scoped_canary(
    base: Project,
    shadow: Project,
    affected_rules: set[str],
    affected_asks: set[str],
    *,
    limit: int = 80,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    cov_path = shadow.root / "ask-coverage.yaml"
    probes_checked = 0
    probes_passed = 0
    regressions: list[dict[str, Any]] = []
    total_matching_probes = 0

    if cov_path.exists() and (affected_rules or affected_asks):
        try:
            cov = AskCoverage.read(shadow.root)
            matching_targets = []
            for role, rules in cov.targets.items():
                for rid, targets in rules.items():
                    for target in targets:
                        if rid in affected_rules or target.ask in affected_asks:
                            matching_targets.append((role, rid, target))
            total_matching_probes = sum(1 + len(t.variations) for _, _, t in matching_targets)
            for role, rid, target in matching_targets:
                if probes_checked >= limit:
                    break
                for idx, (text, expected) in enumerate(target.examples()):
                    if probes_checked >= limit:
                        break
                    probes_checked += 1
                    res = solve(text, shadow.registry)
                    ok = (
                        (not res.answer.committed)
                        if expected is None
                        else (res.answer.committed and same_expected(res.value, expected))
                    )
                    if ok and expected is not None:
                        chosen = match_ask(res.question, shadow.registry, store=res.store)
                        if not chosen or chosen[0].id != target.ask:
                            ok = False
                    if ok:
                        probes_passed += 1
                    else:
                        regressions.append({
                            "source": "ask-coverage",
                            "id": f"{role}-{rid}-{target.ask}-{idx}",
                            "text": text,
                            "expected": expected,
                            "actual": res.value if res.answer.committed else None,
                            "reason": res.answer.reason,
                        })
        except Exception as exc:  # noqa: BLE001
            regressions.append({
                "source": "ask-coverage",
                "id": "ask-coverage-load",
                "text": "",
                "expected": "valid",
                "actual": None,
                "reason": str(exc),
            })

    # Also replay open/resolved reviews touching affected rules/asks (up to 25)
    reviews_checked = 0
    reviews_changed = 0
    review_changes: list[dict[str, Any]] = []
    try:
        history = read_review_history(base, limit=500)
        for row in history:
            if reviews_checked >= 25:
                break
            r_rule = row.get("rule_id") or ""
            r_ask = row.get("ask_id") or ""
            if r_rule not in affected_rules and r_ask not in affected_asks:
                continue
            reviews_checked += 1
            before = review_replay(base, row)
            after = review_replay(shadow, row)
            if (before.get("matched"), before.get("verdict")) != (after.get("matched"), after.get("verdict")):
                reviews_changed += 1
                review_changes.append({
                    "review_id": row.get("review_id"),
                    "rule_id": r_rule or r_ask,
                    "sentence": row.get("sentence") or row.get("text", ""),
                    "before": before.get("matched"),
                    "after": after.get("matched"),
                })
    except Exception:  # noqa: BLE001
        pass

    return {
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        "probes_checked": probes_checked,
        "probes_passed": probes_passed,
        "probes_total_affected": total_matching_probes,
        "regressions": regressions,
        "reviews_checked": reviews_checked,
        "reviews_changed": reviews_changed,
        "review_changes": review_changes,
    }


def _generate_sanity_specimens(
    shadow: Project,
    added_words: list[str],
    touched_categories: list[str],
    target_rules: list[str],
    *,
    limit: int = 4,
) -> list[dict[str, Any]]:
    specimens: list[dict[str, Any]] = []
    # 1. Directly edited/added premise rules
    for rid in target_rules[:limit]:
        for seed in (17, 29):
            try:
                cand = generate_candidate(shadow, rule_id=rid, seed=seed, max_attempts=20)
                specimens.append({
                    "rule_id": rid,
                    "text": cand.sentence,
                    "seed": seed,
                    "locked_word": None,
                    "matched": cand.target_status in {"matched", "shadowed"},
                })
                break
            except (GenerationError, Exception):  # noqa: BLE001
                continue

    # 2. Newly added words placed into existing unlocked rules via locked_bindings
    if added_words and touched_categories and len(specimens) < limit:
        reg = shadow.registry
        rules_by_id = {r.id: r for r in reg.rules}
        cat_set = set(touched_categories)
        for word in added_words[:2]:
            word_cats = set(reg.word_categories.get(word, ()))
            if not word_cats:
                continue
            # Find candidate rules that gate directly on any touched category or ancestor
            anc_union = set(cat_set)
            for c in cat_set:
                anc_union.update(reg.cat_ancestors(c))
            candidate_rids: list[tuple[str, str, MatchToken]] = []
            for r in reg.rules:
                if r.generation == "safety":
                    continue
                for tok in _flatten_tokens(r):
                    if tok.slot and tok.cat and tok.cat in anc_union and tok.cat in word_cats:
                        candidate_rids.append((r.id, tok.slot, tok))
                        break
            plural = reg.singular_to_plural.get(word, word)
            for rid, slot, tok in candidate_rids[:16]:
                if len(specimens) >= limit:
                    break
                if rid not in rules_by_id:
                    continue
                surface = (
                    f"4 {plural}"
                    if (tok.counted or tok.type == "counted")
                    else (plural if (tok.number == "plural" or tok.type in {"plural", "bare_plural", "generic_plural"}) else word)
                )
                try:
                    cand = generate_candidate(
                        shadow,
                        rule_id=rid,
                        seed=17,
                        max_attempts=12,
                        locked_bindings={slot: surface},
                    )
                    specimens.append({
                        "rule_id": rid,
                        "text": cand.sentence,
                        "seed": 17,
                        "locked_word": word,
                        "matched": cand.target_status in {"matched", "shadowed"},
                    })
                except (GenerationError, Exception):  # noqa: BLE001
                    continue
    return specimens[:limit]


def preview_dry_run_ripple(
    project: Project,
    overrides: dict[str, str],
    *,
    canary_limit: int = 80,
    specimen_count: int = 4,
    run_canary: bool = True,
) -> dict[str, Any]:
    """Compile unsaved YAML overrides in memory and compute full pre-save impact."""
    shadow_res = compile_shadow_project(project, overrides)
    if not shadow_res.ok or shadow_res.project is None:
        return {
            "ok": False,
            "compile_ms": shadow_res.elapsed_ms,
            "error": shadow_res.error,
            "syntax_problems": shadow_res.syntax_problems,
            "overridden_paths": shadow_res.overridden_paths,
        }

    shadow = shadow_res.project
    diff = _diff_registries(project.registry, shadow.registry)

    # Blast radius across all touched categories + directly edited rules/asks
    affected_rules: set[str] = set(diff["added_rules"]) | set(diff["modified_rules"]) | set(diff["removed_rules"])
    affected_asks: set[str] = set(diff["added_asks"]) | set(diff["modified_asks"]) | set(diff["removed_asks"])
    blast_details: list[dict[str, Any]] = []
    for cat in diff["touched_categories"]:
        if cat not in shadow.registry.category_parents:
            continue
        br = blast_radius(shadow.registry, cat)
        for rid in br.gating_rules:
            if rid.startswith("ask/"):
                affected_asks.add(rid)
            else:
                affected_rules.add(rid)
        blast_details.append({
            "category": cat,
            "ancestors": br.ancestors,
            "gating_rule_count": len(br.gating_rules),
            "sample_rules": br.gating_rules[:8],
            "polarity": br.polarity,
            "antonym": br.antonym,
        })

    # Word-level conflicts (disjoint / polarity)
    words_to_check = sorted(
        set(diff["added_words"])
        | set(diff["modified_words"])
        | {w for ch in diff["category_changes"] for w in ch["added_members"]}
    )
    conflicts = _check_word_conflicts(shadow.registry, words_to_check)

    # Delta lint findings (only NEW findings introduced vs base registry & packs)
    base_keys = _base_lint_keys(project.registry) | {
        _finding_key(f) for f in lint_templates(project.packs) if f.level != "info"
    }
    focus_overlap_ids = (
        set(diff["added_rules"])
        | set(diff["modified_rules"])
        | (affected_rules if len(affected_rules) <= 80 else set())
    )
    overlap_delta = _delta_overlap_findings(project.registry, shadow.registry, focus_overlap_ids)
    shadow_checks = [
        f for f in (*lint_checks(shadow.registry), *lint_templates(shadow.packs)) if f.level != "info"
    ]
    new_lint = [
        {"level": f.level, "code": f.code, "message": f.message}
        for f in overlap_delta
    ] + [
        {"level": f.level, "code": f.code, "message": f.message}
        for f in shadow_checks
        if _finding_key(f) not in base_keys
    ]

    # Rule readiness checks for added/modified rules & asks
    changed_rule_ids = diff["added_rules"] + diff["modified_rules"]
    changed_ask_ids = diff["added_asks"] + diff["modified_asks"]
    readiness = _rule_readiness_checks(
        shadow,
        changed_rule_ids,
        changed_ask_ids,
    )

    # Proactive similarity check on newly added or edited rules/asks BEFORE saving
    similar_rules: list[dict[str, Any]] = []
    for rid in (changed_rule_ids + changed_ask_ids)[:8]:
        try:
            sim_res = find_similar_rules(
                shadow,
                rid,
                min_similarity=0.70,
                include_declared_templates=False,
                limit=5,
            )
        except KeyError:
            continue
        if sim_res.get("neighbors"):
            similar_rules.append({
                "rule_id": sim_res["rule_id"],
                "kind": sim_res["kind"],
                "semantic": sim_res["semantic"],
                "neighbors": sim_res["neighbors"],
            })

    # Sanity specimens
    specimens = _generate_sanity_specimens(
        shadow,
        words_to_check,
        diff["touched_categories"],
        changed_rule_ids,
        limit=specimen_count,
    )

    # Scoped canary retest
    canary = (
        _run_scoped_canary(
            project,
            shadow,
            affected_rules,
            affected_asks,
            limit=canary_limit,
        )
        if run_canary
        else {
            "elapsed_ms": 0.0,
            "probes_checked": 0,
            "probes_passed": 0,
            "probes_total_affected": 0,
            "regressions": [],
            "reviews_checked": 0,
            "reviews_changed": 0,
            "review_changes": [],
        }
    )

    blocking_issues = (
        len(conflicts)
        + sum(1 for f in new_lint if f["level"] == "error")
        + sum(
            1
            for r in readiness
            for c in r["checks"]
            if c["status"] == "fail"
        )
        + len(canary["regressions"])
    )

    return {
        "ok": True,
        "ready_to_save": blocking_issues == 0,
        "blocking_issues": blocking_issues,
        "compile_ms": shadow_res.elapsed_ms,
        "base_fingerprint": project.registry.fingerprint[:16],
        "shadow_fingerprint": shadow.registry.fingerprint[:16],
        "overridden_paths": shadow_res.overridden_paths,
        "diff": diff,
        "blast_radius": {
            "affected_rule_count": len(affected_rules),
            "affected_ask_count": len(affected_asks),
            "affected_rules_sample": sorted(affected_rules)[:20],
            "affected_asks_sample": sorted(affected_asks)[:20],
            "by_category": blast_details,
        },
        "conflicts": conflicts,
        "new_lint": new_lint,
        "readiness": readiness,
        "similar_rules": similar_rules,
        "specimens": specimens,
        "canary": canary,
    }
