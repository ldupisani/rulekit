"""Read-only, sub-second pre-authoring check for standalone or brand-new YAML drafts.

Accepts raw YAML text (``rulekit/rules@1``, ``rulekit/templates@1``, or a bare
rule/ask/template fragment in ``auto`` mode) plus a ``target_pack`` and checks it
purely in memory against the already-loaded project — zero disk writes, zero
cache mutations, and zero full-pack reloads.
"""

from __future__ import annotations

from collections import defaultdict
from io import StringIO
from pathlib import Path
import time
from typing import Any, Literal

from ruamel.yaml import YAML

from ..data.packs import LoadedPack, PackError, _resolve_template_imports, parse_pack_yaml
from ..data.project import Project
from ..data.registry import valid_category_gates
from ..data.rule_templates import expand_rule_template, match_rule_against_template
from ..data.schemas import AskRule, PatternRule, RulesDoc, TemplateVariant, TemplatesDoc
from ..kernel.patterns import SKIPPABLE_SENSES, is_batch_fact
from ..lint.blast_radius import _rule_gates
from ..lint.checks import _all_tokens, _known_kernel_batch_kinds
from ..lint.templates import (
    _normalized_template_sig,
    _suggest_alias,
    find_matching_shared_template,
    format_variant_suggestion,
    import_spec_for,
)
from ..server.yaml_syntax import yaml_problems
from .pattern_drafts import importing_packs, variant_fields
from .similarity import (
    _CLOSED_FUNCTION_SENSES,
    RuleKind,
    _get_index,
    _migration_fields,
    _relative_or_str,
    _split_contract_differences,
)

DraftMode = Literal["auto", "rules", "templates"]


def _detect_and_wrap_draft(
    raw: Any,
    *,
    target_pack: str,
    mode: DraftMode,
) -> tuple[dict[str, Any], Literal["rulekit/rules@1", "rulekit/templates@1"], bool]:
    """Normalize a complete document or bare YAML fragment into a typed doc dict."""
    if isinstance(raw, list):
        if mode == "templates":
            raise ValueError("A rulekit/templates@1 document must be a mapping with `templates:`.")
        if not raw or not all(isinstance(item, dict) for item in raw):
            raise ValueError("YAML list draft must contain one or more rule or ask mappings.")
        asks = [it for it in raw if "resolves" in it or "interpretations" in it]
        rules = [it for it in raw if it not in asks]
        for idx_r, item in enumerate(rules, 1):
            item.setdefault("id", f"{target_pack}/draft-rule-{idx_r}")
        for idx_a, item in enumerate(asks, 1):
            item.setdefault("id", f"ask/{target_pack}-draft-{idx_a}")
        wrapped: dict[str, Any] = {"format": "rulekit/rules@1"}
        if rules:
            wrapped["rules"] = rules
        if asks:
            wrapped["asks"] = asks
        return wrapped, "rulekit/rules@1", True

    if not isinstance(raw, dict):
        raise ValueError("Draft YAML must be a mapping document or a list of rules/asks.")

    fmt = raw.get("format")
    if fmt == "rulekit/rules@1":
        if mode == "templates":
            raise ValueError("Document declares `format: rulekit/rules@1`, but mode is set to `templates`.")
        return raw, "rulekit/rules@1", False
    if fmt == "rulekit/templates@1":
        if mode == "rules":
            raise ValueError("Document declares `format: rulekit/templates@1`, but mode is set to `rules`.")
        return raw, "rulekit/templates@1", False
    if fmt is not None:
        raise ValueError(
            f"Unsupported draft format {fmt!r}. Draft check supports `rulekit/rules@1` and `rulekit/templates@1`."
        )

    # No `format:` key — auto-wrap bare fragments cleanly
    if "match" in raw and ("emits" in raw or "resolves" in raw or "interpretations" in raw):
        if mode == "templates":
            raise ValueError("Single rule/ask fragment cannot be checked in `templates` mode.")
        item = dict(raw)
        is_ask = "resolves" in item or "interpretations" in item
        item.setdefault("id", f"ask/{target_pack}-draft-1" if is_ask else f"{target_pack}/draft-rule-1")
        key = "asks" if is_ask else "rules"
        return {"format": "rulekit/rules@1", key: [item]}, "rulekit/rules@1", True

    rule_keys = {"rules", "asks", "variants", "ask_variants", "template_imports"}
    if any(k in raw for k in rule_keys):
        if mode == "templates":
            raise ValueError("Draft contains rule/variant keys, which belong to `rulekit/rules@1` rather than `templates`.")
        return {"format": "rulekit/rules@1", **raw}, "rulekit/rules@1", True

    if "templates" in raw:
        tmpls = raw.get("templates")
        if mode == "rules":
            return {"format": "rulekit/rules@1", **raw}, "rulekit/rules@1", True
        if mode == "templates" or (
            isinstance(tmpls, dict) and tmpls and all(isinstance(v, dict) and "kind" in v for v in tmpls.values())
        ):
            return {"format": "rulekit/templates@1", **raw}, "rulekit/templates@1", True
        return {"format": "rulekit/rules@1", **raw}, "rulekit/rules@1", True

    raise ValueError(
        "Could not identify draft structure. Provide a `rulekit/rules@1` or `rulekit/templates@1` "
        "document, or a bare `rules:` / `asks:` / `templates:` / single-rule YAML snippet."
    )


def _rule_hygiene_issues(
    project: Project,
    rule: PatternRule | AskRule,
    *,
    check_id_collision: bool = True,
) -> list[dict[str, Any]]:
    """Fast pre-flight checks: ID collisions, unknown categories, dead literals, consumers, content literals."""
    from ..kernel.consumers import CONSUMERS, INTERNAL_CONSUMERS

    reg = project.registry
    sidx = project.source_index
    issues: list[dict[str, Any]] = []

    # 1. ID collision against live registry
    if check_id_collision:
        existing_ids = {a.id for a in reg.asks} if isinstance(rule, AskRule) else {r.id for r in reg.rules}
        if rule.id in existing_ids:
            ref = sidx.asks.get(rule.id) if isinstance(rule, AskRule) else sidx.rules.get(rule.id)
            where = f" in {ref.path.name}:{ref.line}" if ref else ""
            issues.append({
                "level": "error",
                "code": "duplicate-rule-id",
                "message": f"Rule ID {rule.id!r} already exists{where}.",
            })

    # 2. Unknown categories referenced on tokens or guards
    known_cats = valid_category_gates(reg.category_parents, reg.lexicon)
    referenced_cats = set(_rule_gates(rule))
    for tok in _all_tokens(rule):
        for attr in (
            "cat", "common_noun_cat", "bare_reference_category",
            "determinerless_category", "multiplier_cat", "qualifier_cat",
            "enumeration_cat",
        ):
            val = getattr(tok, attr, None)
            if isinstance(val, str) and val:
                referenced_cats.add(val)
        for cat in getattr(tok, "span_blocks", None) or ():
            referenced_cats.add(cat)
    unknown_cats = sorted(c for c in referenced_cats if c not in known_cats)
    for cat in unknown_cats:
        issues.append({
            "level": "error",
            "code": "unknown-category",
            "message": f"Category {cat!r} is not declared in any loaded pack.",
        })

    # 3. Dead skippable literals & content-word literal hints (zero hardcoded words — lexicon-driven)
    for tok in _all_tokens(rule):
        opts = tok.lit_options
        if not opts or tok.consume_skipped:
            continue
        entries = {o: reg.lexicon.get(o) for o in opts}
        dead = {
            o for o, e in entries.items()
            if e is not None and set(e.senses) <= SKIPPABLE_SENSES
        }
        if dead == set(opts):
            issues.append({
                "level": "error",
                "code": "dead-skippable-literal",
                "message": (
                    f"Literal {list(opts)} only has skippable senses without `consume_skipped: true` "
                    "and would fail compile_registry."
                ),
            })
        elif dead:
            issues.append({
                "level": "warning",
                "code": "partially-dead-alternation",
                "message": f"Literal alternation {list(opts)} includes skippable-only option(s) {sorted(dead)}.",
            })
        # Flag pure content-word literals (only noun/verb/adjective/adverb senses, no closed function sense)
        for o, entry in entries.items():
            if entry is None:
                continue
            senses = set(entry.senses)
            if senses and not (senses & _CLOSED_FUNCTION_SENSES) and senses <= {"noun", "verb", "adjective", "adverb"}:
                member_cats = sorted(
                    cat for cat, members in reg.category_members.items() if o in members
                )[:5]
                cat_hint = f" (declared in categories: {', '.join(member_cats)})" if member_cats else ""
                issues.append({
                    "level": "warning",
                    "code": "content-literal-review",
                    "message": f"Content literal {o!r} (senses: {sorted(senses)}) — review whether a category slot fits{cat_hint}.",
                })

    # 4. Ask consumer & premise batch_evidence kind verification
    if isinstance(rule, AskRule):
        consumers_to_check = [rule.resolves.get("consumer")] + [
            ch.resolves.get("consumer") for ch in (rule.interpretations or ())
        ]
        for cname in consumers_to_check:
            if not cname:
                continue
            if cname not in CONSUMERS:
                issues.append({
                    "level": "error",
                    "code": "unknown-consumer",
                    "message": f"Consumer {cname!r} is not registered in the kernel.",
                })
            elif cname in INTERNAL_CONSUMERS:
                issues.append({
                    "level": "error",
                    "code": "internal-consumer-ask",
                    "message": f"Consumer {cname!r} is internal and cannot be targeted directly by an ask.",
                })
    else:
        known_batch = _known_kernel_batch_kinds()
        for emit in rule.emits:
            if not is_batch_fact(emit.fact):
                continue
            bkind = emit.fields.get("kind")
            if isinstance(bkind, str) and bkind and not bkind.startswith("{") and bkind not in known_batch:
                issues.append({
                    "level": "error",
                    "code": "batch-evidence-unknown-kind",
                    "message": f"{emit.fact} kind {bkind!r} is not recognized by any consumer.",
                })

    return issues


def _template_usage_map(project: Project) -> dict[tuple[Path, str], tuple[int, list[str]]]:
    """Return {(resolved_template_path, template_name): (usage_count, sorted_rel_files)}."""
    counts: dict[tuple[Path, str], int] = defaultdict(int)
    files: dict[tuple[Path, str], set[str]] = defaultdict(set)
    sidx = project.source_index
    root = project.root.parent.parent if project.root.parent.name == "projects" else project.root
    for rid, tref in sidx.rule_templates.items():
        key = (tref.path.resolve(), tref.label)
        counts[key] += 1
        rref = sidx.asks.get(rid) if rid.startswith("ask/") else sidx.rules.get(rid)
        if rref is not None:
            rel = _relative_or_str(rref.path, root)
            if rel:
                files[key].add(rel)
    return {k: (counts[k], sorted(files[k])) for k in counts}


def _find_similar_templates_for_entry(
    project: Project,
    idx,
    entry,
    *,
    consumer_pack: LoadedPack,
    min_similarity: float,
    include_local: bool,
    limit: int,
    include_cells: bool = True,
) -> list[dict[str, Any]]:
    """Score an ephemeral rule/template entry against shared & local templates (including 0-usage ones)."""
    allowed_shared_packs = {consumer_pack.name, *consumer_pack.manifest.requires}
    usage_map = _template_usage_map(project)
    best_by_key: dict[tuple[Path, str], dict[str, Any]] = {}

    # 1. Compare against default-expanded entries of every template (covers 0-usage templates!)
    for rec in idx.template_default_entries(include_local=include_local):
        if rec["kind"] != entry.kind:
            continue
        if rec["scope"] == "shared" and rec["pack"] not in allowed_shared_packs:
            continue
        if rec["scope"] == "local" and not include_local:
            continue
        aln = idx.align_entries(entry, rec["entry"], include_cells=include_cells)
        sim = aln["similarity"]
        if sim < min_similarity:
            continue
        tkey = (rec["path"], rec["name"])
        usage_count, using_files = usage_map.get(tkey, (0, []))
        contract_diffs = variant_fields([entry.contract, rec["entry"].contract])
        runtime_diffs, gen_diffs = _split_contract_differences(contract_diffs)
        spec = (
            import_spec_for(consumer_pack, rec["owner_pack"], rec["path"])
            if rec["scope"] == "shared"
            else None
        )
        alias = (
            _suggest_alias(rec["path"], rec["owner_pack"], consumer_pack)
            if rec["scope"] == "shared"
            else None
        )
        best_by_key[tkey] = {
            "scope": rec["scope"],
            "pack": rec["pack"],
            "name": rec["name"],
            "kind": rec["kind"],
            "file": rec["display_file"],
            "line": rec["source"]["line"],
            "source": rec["source"],
            "import_spec": spec,
            "suggested_alias": alias,
            "parameter_names": rec["parameter_names"],
            "usage_count": usage_count,
            "using_files": using_files[:6],
            "matched_via": "default_expansion",
            "similarity": sim,
            "same_semantic": aln["same_semantic"],
            **_migration_fields(aln["migration_rank"]),
            "semantic": rec["entry"].semantic_label,
            "runtime_contract_differences": runtime_diffs,
            "generation_differences": gen_diffs,
            "lca_bridges": aln["lca_bridges"],
            "lit_upgrades": aln["lit_upgrades"],
            "hint": aln["abstraction_hint"],
            "cells": aln.get("cells", []) if include_cells else [],
        }

    # 2. Also check instantiated variants in _SimilarityIndex in case a variant aligns closer than defaults
    tmpl_lookup = {(r["path"], r["name"]): r for r in idx.template_default_entries(include_local=include_local)}
    pool = idx.asks if entry.kind == "ask" else idx.premises
    for other in pool:
        if other.template_key is None or other.template_key not in tmpl_lookup:
            continue
        rec = tmpl_lookup[other.template_key]
        if rec["scope"] == "shared" and rec["pack"] not in allowed_shared_packs:
            continue
        aln = idx.align_entries(entry, other, include_cells=False)
        sim = aln["similarity"]
        if sim < min_similarity:
            continue
        prev = best_by_key.get(other.template_key)
        if prev is not None and (prev["migration_rank"], -prev["similarity"]) <= (aln["migration_rank"], -sim):
            continue
        full_aln = idx.align_entries(entry, other, include_cells=include_cells)
        usage_count, using_files = usage_map.get(other.template_key, (0, []))
        contract_diffs = variant_fields([entry.contract, other.contract])
        runtime_diffs, gen_diffs = _split_contract_differences(contract_diffs)
        spec = (
            import_spec_for(consumer_pack, rec["owner_pack"], rec["path"])
            if rec["scope"] == "shared"
            else None
        )
        alias = (
            _suggest_alias(rec["path"], rec["owner_pack"], consumer_pack)
            if rec["scope"] == "shared"
            else None
        )
        best_by_key[other.template_key] = {
            "scope": rec["scope"],
            "pack": rec["pack"],
            "name": rec["name"],
            "kind": rec["kind"],
            "file": rec["display_file"],
            "line": rec["source"]["line"],
            "source": rec["source"],
            "import_spec": spec,
            "suggested_alias": alias,
            "parameter_names": rec["parameter_names"],
            "usage_count": usage_count,
            "using_files": using_files[:6],
            "matched_via": f"variant:{other.id}",
            "similarity": full_aln["similarity"],
            "same_semantic": full_aln["same_semantic"],
            **_migration_fields(full_aln["migration_rank"]),
            "semantic": other.semantic_label,
            "runtime_contract_differences": runtime_diffs,
            "generation_differences": gen_diffs,
            "lca_bridges": full_aln["lca_bridges"],
            "lit_upgrades": full_aln["lit_upgrades"],
            "hint": full_aln["abstraction_hint"],
            "cells": full_aln.get("cells", []) if include_cells else [],
        }

    ranked = sorted(
        best_by_key.values(),
        key=lambda item: (item["migration_rank"], -item["similarity"], item["scope"] != "shared",
                          -item["usage_count"], item["name"]),
    )
    return ranked[: max(1, limit)]


def _format_migration_group_yaml(
    absorbed: list[dict[str, Any]],
    *,
    library_rel: str,
    target_pack: LoadedPack,
    template_name: str,
) -> str:
    """Format a copyable multi-file migration preview for all standalone rules absorbed by a drafted template."""
    by_file: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in absorbed:
        by_file[(row["pack"], row["file"])].append(row)

    blocks: list[str] = []
    yml = YAML(typ="safe")
    yml.default_flow_style = None
    yml.sort_base_mapping_type_on_output = False
    yml.width = 110
    for (pack_name, file_label), rows in sorted(by_file.items()):
        spec = library_rel if pack_name == target_pack.name else f"{target_pack.name}:{library_rel}"
        alias = template_name.split("-")[0] or "shared"
        if not alias[0].isalpha():
            alias = f"t-{alias}"
        is_ask = rows[0]["kind"] == "ask"
        entries = []
        for row in rows:
            entry: dict[str, Any] = {
                "id": row["id"],
                "template": f"{alias}/{template_name}",
            }
            if not is_ask and row.get("description"):
                entry["description"] = row["description"]
            if row.get("arguments"):
                entry["arguments"] = row["arguments"]
            if is_ask and row.get("generation"):
                entry["generation"] = row["generation"]
            entries.append(entry)
        doc_obj = {
            "template_imports": {alias: spec},
            ("ask_variants" if is_ask else "variants"): entries,
        }
        buf = StringIO()
        yml.dump(doc_obj, buf)
        blocks.append(f"# === {file_label} ({len(rows)} variant(s)) ===\n{buf.getvalue().rstrip()}")
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def check_draft_yaml(
    project: Project,
    yaml_text: str,
    *,
    target_pack: str,
    mode: DraftMode = "auto",
    min_similarity: float = 0.65,
    include_local_templates: bool = True,
    limit: int = 8,
    draft_filename: str = "templates/draft.yaml",
) -> dict[str, Any]:
    """Validate and check an unsaved or brand-new YAML draft purely in memory.

    Checks ``rulekit/rules@1`` drafts against all existing rules, asks, and shared/local
    templates (exact unification + fuzzy alignment), and checks ``rulekit/templates@1``
    drafts for duplicate/similar templates plus existing standalone rules that the new
    template would immediately absorb.
    """
    t0 = time.perf_counter()
    packs_by_name = {p.name: p for p in project.packs}
    pack = packs_by_name.get(target_pack)
    available_packs = [
        {"name": p.name, "requires": list(p.manifest.requires)}
        for p in project.packs
    ]
    if pack is None:
        return {
            "ok": False,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
            "error": f"Unknown target pack {target_pack!r}. Loaded packs: {[p.name for p in project.packs]}",
            "available_packs": available_packs,
        }

    if not yaml_text or not yaml_text.strip():
        return {
            "ok": False,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
            "error": "Draft YAML is empty.",
            "available_packs": available_packs,
        }

    # 1. Syntax check
    probs = yaml_problems(yaml_text)
    if probs:
        return {
            "ok": False,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
            "error": f"YAML syntax error: {probs[0].get('message', 'invalid YAML')}",
            "syntax_problems": probs,
            "available_packs": available_packs,
        }

    try:
        parsed = parse_pack_yaml(yaml_text)
        doc_raw, detected_format, wrapped_fragment = _detect_and_wrap_draft(
            parsed, target_pack=target_pack, mode=mode
        )
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
            "error": str(exc),
            "available_packs": available_packs,
        }

    idx = _get_index(project)
    usage_map = _template_usage_map(project)
    root = project.root.parent.parent if project.root.parent.name == "projects" else project.root
    min_sim = max(0.30, min(0.99, float(min_similarity)))
    lim = max(1, min(30, int(limit)))

    # =====================================================================
    # MODE A: rulekit/rules@1
    # =====================================================================
    if detected_format == "rulekit/rules@1":
        dep_packs = {
            req: packs_by_name[req]
            for req in pack.manifest.requires
            if req in packs_by_name
        }
        try:
            imported_models, _, _, _, _ = _resolve_template_imports(
                doc_raw.get("template_imports"),
                doc_path=pack.root / draft_filename,
                pack=pack,
                dependency_packs=dep_packs,
            )
            doc = RulesDoc.model_validate(
                doc_raw,
                context={"imported_templates": imported_models} if imported_models else None,
            )
        except (PackError, Exception) as exc:  # noqa: BLE001
            return {
                "ok": False,
                "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
                "detected_format": detected_format,
                "wrapped_fragment": wrapped_fragment,
                "error": str(exc),
                "available_packs": available_packs,
            }

        variant_ids = {v.id for v in (*doc.variants, *doc.ask_variants)}
        compiled_items: list[tuple[PatternRule | AskRule, RuleKind]] = [
            *((r, "premise") for r in doc.compiled_rules),
            *((a, "ask") for a in doc.compiled_asks),
        ]

        items_out: list[dict[str, Any]] = []
        exact_count = 0
        close_count = 0
        novel_count = 0
        error_count = 0
        warning_count = 0

        for rule_obj, rkind in compiled_items:
            is_variant = rule_obj.id in variant_ids
            issues = _rule_hygiene_issues(project, rule_obj, check_id_collision=True)
            item_errors = [i for i in issues if i["level"] == "error"]
            item_warnings = [i for i in issues if i["level"] == "warning"]
            error_count += len(item_errors)
            warning_count += len(item_warnings)

            # Exact shared template match (only flag standalone rules, not rules already using a variant)
            exact_match: dict[str, Any] | None = None
            if not is_variant:
                raw_match = find_matching_shared_template(project, rule_obj, owner_pack=pack)
                if raw_match is not None:
                    tkey = (Path(raw_match["path"]).resolve(), raw_match["template_name"])
                    ucount, ufiles = usage_map.get(tkey, (0, []))
                    sref = project.source_index.template_defs.get((str(tkey[0]), raw_match["template_name"]))
                    exact_match = {
                        **raw_match,
                        "template_ref": f"{raw_match['alias']}/{raw_match['template_name']}",
                        "display_file": _relative_or_str(tkey[0], root),
                        "line": sref.line if sref else 1,
                        "source": sref.to_json() if sref else {
                            "path": str(tkey[0]), "line": 1, "column": 1, "kind": "template", "label": raw_match["template_name"],
                        },
                        "usage_count": ucount,
                        "using_files": ufiles[:6],
                    }

            entry = idx.make_ephemeral_entry(rule_obj, kind=rkind, source_path="<draft>")
            similar_rules: list[dict[str, Any]] = []
            similar_templates: list[dict[str, Any]] = []
            closest_rule_sim = 0.0
            semantic_label = entry.semantic_label if entry else ""
            if entry is not None:
                similar_rules, closest_rule_sim = idx.find_similar_for_entry(
                    entry,
                    min_similarity=min_sim,
                    limit=lim,
                    include_cells=True,
                )
                similar_templates = _find_similar_templates_for_entry(
                    project,
                    idx,
                    entry,
                    consumer_pack=pack,
                    min_similarity=min_sim,
                    include_local=include_local_templates,
                    limit=min(lim, 6),
                    include_cells=True,
                )

            if item_errors:
                verdict = "error"
                verdict_label = f"{len(item_errors)} Pre-flight Error(s)"
            elif exact_match is not None:
                verdict = "exact_template_match"
                verdict_label = "Exact Shared Template Match"
                exact_count += 1
            elif similar_rules or similar_templates:
                best_pct = round(
                    100
                    * max(
                        [r["similarity"] for r in similar_rules]
                        + [t["similarity"] for t in similar_templates]
                    )
                )
                verdict = "close_match"
                verdict_label = f"{best_pct}% Similar Match Found"
                close_count += 1
            else:
                verdict = "novel"
                verdict_label = "Novel — No Close Duplicates"
                novel_count += 1

            items_out.append({
                "id": rule_obj.id,
                "kind": rkind,
                "is_variant": is_variant,
                "semantic": semantic_label,
                "verdict": verdict,
                "verdict_label": verdict_label,
                "issues": issues,
                "exact_template_match": exact_match,
                "similar_templates": similar_templates,
                "similar_rules": similar_rules,
                "closest_rule_similarity": closest_rule_sim,
            })

        # Also check any local templates defined inside the drafted rules@1 doc for exact duplicates
        local_template_issues: list[dict[str, Any]] = []
        existing_sigs = {
            r["signature"]: f"{r['pack']}:{r['rel_path']}#{r['name']}"
            for r in idx.template_default_entries(include_local=True)
        }
        for tname, tmpl in sorted(doc.templates.items()):
            sig = _normalized_template_sig(tmpl)
            if sig in existing_sigs:
                local_template_issues.append({
                    "level": "warning",
                    "code": "template-duplicate-definition",
                    "message": f"Local template {tname!r} duplicates existing template {existing_sigs[sig]}.",
                })
                warning_count += 1

        preflight = [
            {
                "ok": True,
                "label": (
                    "Auto-wrapped fragment as rulekit/rules@1"
                    if wrapped_fragment
                    else "YAML syntax & RulesDoc schema valid"
                ),
            },
            {
                "ok": error_count == 0,
                "label": (
                    "All categories, IDs, consumers & literals verified"
                    if error_count == 0
                    else f"{error_count} blocking pre-flight error(s)"
                ),
            },
            {
                "ok": warning_count == 0,
                "label": (
                    "Hygiene checks pass"
                    if warning_count == 0
                    else f"{warning_count} hygiene warning(s) to review"
                ),
            },
        ]
        return {
            "ok": True,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
            "target_pack": target_pack,
            "detected_format": detected_format,
            "wrapped_fragment": wrapped_fragment,
            "min_similarity": min_sim,
            "include_local_templates": include_local_templates,
            "summary": {
                "total_items": len(items_out),
                "exact_template_matches": exact_count,
                "close_matches": close_count,
                "novel": novel_count,
                "errors": error_count,
                "warnings": warning_count,
            },
            "preflight": preflight,
            "local_template_issues": local_template_issues,
            "items": items_out,
            "available_packs": available_packs,
        }

    # =====================================================================
    # MODE B: rulekit/templates@1
    # =====================================================================
    try:
        tdoc = TemplatesDoc.model_validate(doc_raw)
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
            "detected_format": detected_format,
            "wrapped_fragment": wrapped_fragment,
            "error": str(exc),
            "available_packs": available_packs,
        }

    # Packs that could import this library: target_pack + every pack directly requiring target_pack
    scanned_packs = importing_packs(project, pack)
    all_existing_templates = idx.template_default_entries(include_local=True)
    sigs_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in all_existing_templates:
        sigs_map[rec["signature"]].append(rec)

    lib_rel = draft_filename.lstrip("./")
    if lib_rel.startswith(f"packs/{pack.name}/"):
        lib_rel = lib_rel[len(f"packs/{pack.name}/") :]
    elif lib_rel.startswith(f"{pack.name}/"):
        lib_rel = lib_rel[len(f"{pack.name}/") :]

    items_out = []
    total_absorbed = 0
    total_near_miss = 0
    exact_dup_templates = 0
    total_errors = 0

    for tname, tmpl in sorted(tdoc.templates.items()):
        sig = _normalized_template_sig(tmpl)
        exact_dups = [
            {
                "scope": r["scope"],
                "pack": r["pack"],
                "name": r["name"],
                "file": r["display_file"],
                "line": r["source"]["line"],
                "source": r["source"],
            }
            for r in sigs_map.get(sig, [])
        ]
        exact_dup_templates += len(exact_dups)

        # Build default-expanded rule for hygiene & fuzzy alignment
        dummy = TemplateVariant(id=f"_draft_tmpl/{pack.name}/{tname}", template=tname)
        expanded, _ = expand_rule_template(tmpl, dummy)
        is_ask = tmpl.kind == "ask"
        default_rule: PatternRule | AskRule = (AskRule if is_ask else PatternRule).model_validate(expanded)
        issues = _rule_hygiene_issues(project, default_rule, check_id_collision=False)
        for dup in exact_dups:
            issues.append({
                "level": "warning",
                "code": "template-duplicate-definition",
                "message": f"Identical template already exists: {dup['pack']}:{dup['file']}#{dup['name']}.",
            })
        item_errors = [i for i in issues if i["level"] == "error"]
        total_errors += len(item_errors)

        # Exact unification across target_pack and direct dependents
        absorbed: list[dict[str, Any]] = []
        absorbed_ids: set[str] = set()
        for cpack in scanned_packs:
            for doc_idx, rdoc in enumerate(cpack.rules):
                doc_path = cpack.rule_doc_paths[doc_idx] if doc_idx < len(cpack.rule_doc_paths) else cpack.root
                candidates = rdoc.asks if is_ask else rdoc.rules
                for cand in candidates:
                    args = match_rule_against_template(cand, tmpl)
                    if args is None:
                        continue
                    absorbed_ids.add(cand.id)
                    rref = project.source_index.asks.get(cand.id) if is_ask else project.source_index.rules.get(cand.id)
                    spec = lib_rel if cpack.name == pack.name else f"{pack.name}:{lib_rel}"
                    alias = _suggest_alias(Path(lib_rel), pack, cpack)
                    gen_dump = (
                        cand.generation.model_dump(mode="json", by_alias=True, exclude_defaults=True, warnings=False)
                        if is_ask and "generation" not in args and getattr(cand, "generation", None) is not None
                        else None
                    )
                    absorbed.append({
                        "id": cand.id,
                        "kind": "ask" if is_ask else "premise",
                        "pack": cpack.name,
                        "file": _relative_or_str(doc_path, root),
                        "line": rref.line if rref else 1,
                        "source": rref.to_json() if rref else None,
                        "arguments": args,
                        "override_keys": sorted(args.keys()),
                        "description": getattr(cand, "description", None) if not is_ask else None,
                        "generation": gen_dump or None,
                        "snippet": format_variant_suggestion(
                            cand,
                            alias=alias,
                            import_spec=spec,
                            template_name=tname,
                            arguments=args,
                        ),
                    })

        total_absorbed += len(absorbed)
        migration_yaml = (
            _format_migration_group_yaml(
                absorbed,
                library_rel=lib_rel,
                target_pack=pack,
                template_name=tname,
            )
            if absorbed
            else ""
        )

        # Fuzzy similar templates & near-miss standalone rules
        entry = idx.make_ephemeral_entry(default_rule, kind="ask" if is_ask else "premise", source_path="<draft>")
        similar_templates: list[dict[str, Any]] = []
        near_miss_rules: list[dict[str, Any]] = []
        if entry is not None:
            similar_templates = _find_similar_templates_for_entry(
                project,
                idx,
                entry,
                consumer_pack=pack,
                min_similarity=min_sim,
                include_local=include_local_templates,
                limit=min(lim, 6),
                include_cells=True,
            )
            near_miss_rules, _ = idx.find_similar_for_entry(
                entry,
                min_similarity=min_sim,
                limit=lim,
                include_cells=True,
                exclude_ids=absorbed_ids,
                standalone_only=True,
            )
        total_near_miss += len(near_miss_rules)

        if item_errors:
            verdict = "error"
            verdict_label = f"{len(item_errors)} Pre-flight Error(s)"
        elif exact_dups:
            verdict = "exact_template_match"
            verdict_label = "Exact Duplicate Template"
        elif absorbed:
            verdict = "exact_template_match"
            verdict_label = f"Absorbs {len(absorbed)} Standalone {'Ask' if is_ask else 'Rule'}(s)"
        elif similar_templates or near_miss_rules:
            verdict = "close_match"
            verdict_label = "Similar Templates / Near-Miss Rules"
        else:
            verdict = "novel"
            verdict_label = "Novel Shared Template"

        items_out.append({
            "id": tname,
            "kind": f"template ({tmpl.kind})",
            "template_kind": tmpl.kind,
            "description": (tmpl.description or "").strip(),
            "parameter_names": sorted(tmpl.parameters),
            "semantic": entry.semantic_label if entry else "",
            "verdict": verdict,
            "verdict_label": verdict_label,
            "issues": issues,
            "exact_duplicate_templates": exact_dups,
            "absorbed_standalone_rules": absorbed,
            "migration_yaml": migration_yaml,
            "similar_templates": similar_templates,
            "near_miss_rules": near_miss_rules,
        })

    preflight = [
        {
            "ok": True,
            "label": (
                "Auto-wrapped fragment as rulekit/templates@1"
                if wrapped_fragment
                else "TemplatesDoc schema & typed defaults valid"
            ),
        },
        {
            "ok": exact_dup_templates == 0,
            "label": (
                "0 exact duplicate templates in project"
                if exact_dup_templates == 0
                else f"{exact_dup_templates} exact duplicate template(s) detected"
            ),
        },
        {
            "ok": total_errors == 0,
            "label": (
                f"Scanned packs: {', '.join(p.name for p in scanned_packs)}"
                if total_errors == 0
                else f"{total_errors} pre-flight error(s) in default rule"
            ),
        },
    ]
    return {
        "ok": True,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        "target_pack": target_pack,
        "detected_format": detected_format,
        "wrapped_fragment": wrapped_fragment,
        "min_similarity": min_sim,
        "include_local_templates": include_local_templates,
        "scanned_packs": [p.name for p in scanned_packs],
        "summary": {
            "total_items": len(items_out),
            "absorbed_standalone_rules": total_absorbed,
            "near_miss_rules": total_near_miss,
            "exact_duplicate_templates": exact_dup_templates,
            "errors": total_errors,
        },
        "preflight": preflight,
        "items": items_out,
        "available_packs": available_packs,
    }
