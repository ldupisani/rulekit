"""Unified Word Card: aggregate and edit one word across split pack YAML files."""

from __future__ import annotations

from io import StringIO
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from ..data.project import Project
from ..generation.rule_explorer import ExploreIndex
from .palette import classify_authoring_palette
from .ripple import preview_dry_run_ripple
from .word_assist import _category_source_file, _default_lexicon_file, _direct_word_categories


def build_word_card(
    project: Project,
    word: str,
    *,
    explore_index: ExploreIndex | None = None,
) -> dict[str, Any]:
    """Assemble a word's complete cross-file footprint in one structured view."""
    reg = project.registry
    clean = word.strip().lower()
    if not clean:
        raise ValueError("word must be non-empty")

    ent = reg.lexicon.get(clean)
    lex_ref = project.source_index.lexicon.get(clean)
    palette = classify_authoring_palette(project)

    # Inflections pointing to or from this word
    plural = reg.singular_to_plural.get(clean)
    singular = reg.plural_to_singular.get(clean)
    verb_lemma = reg.verb_lemmas.get(clean)
    verb_forms = sorted(
        surf for surf, lem in reg.verb_lemmas.items()
        if lem == (verb_lemma or clean) and surf != clean
    )

    direct_cats = sorted(_direct_word_categories(reg, clean))
    direct_set = set(direct_cats)
    inherited_set: set[str] = set()
    for cat in direct_cats:
        for anc in reg.cat_ancestors(cat):
            if anc != cat and anc not in direct_set:
                inherited_set.add(anc)
    inherited_cats = sorted(inherited_set)
    all_cats = sorted(direct_set | inherited_set)

    # Group direct categories by source YAML file
    by_file: dict[str, list[dict[str, Any]]] = {}
    for cat in direct_cats:
        src = _category_source_file(project, cat)
        fkey = str(src) if src else "(unknown)"
        by_file.setdefault(fkey, []).append({
            "category": cat,
            "tier": palette.get(cat, "internal"),
            "root_sense": reg.root_sense(cat),
            "ancestors": reg.cat_ancestors(cat),
            "polarity": reg.category_polarity.get(cat),
            "disjoint_with": list(reg.category_disjoint.get(cat, ())),
        })

    # Active selectional frames and compatibility tables
    frames: list[dict[str, Any]] = []
    for cat in all_cats:
        roles = reg.selectional_roles.get(cat)
        if roles:
            frames.append({
                "category": cat,
                "roles": dict(roles),
                "explicit_frame_only": cat in reg.explicit_frame_categories,
                "role_numbers": dict(reg.selectional_role_numbers.get(cat, {})),
            })

    compatibility: dict[str, list[dict[str, Any]]] = {
        "attribute": [],
        "adverb_verb": [],
        "measure_holder": [],
        "partitive_measure": [],
    }
    for cat in all_cats:
        if cat in reg.attribute_compatibility:
            compatibility["attribute"].append({"source": cat, "targets": list(reg.attribute_compatibility[cat])})
        if cat in reg.adverb_verb_compatibility:
            compatibility["adverb_verb"].append({"source": cat, "targets": list(reg.adverb_verb_compatibility[cat])})
        if cat in reg.measure_holder_compatibility:
            compatibility["measure_holder"].append({"source": cat, "targets": list(reg.measure_holder_compatibility[cat])})
        if cat in reg.partitive_measure_compatibility:
            compatibility["partitive_measure"].append({"source": cat, "targets": list(reg.partitive_measure_compatibility[cat])})

    # Rule exposure summary via ExploreIndex (if word exists in lexicon)
    focused_rules: list[str] = []
    focused_total = 0
    broad_count = 0
    condition_count = 0
    if ent is not None:
        try:
            idx = explore_index or ExploreIndex(project)
            payload = idx.word(clean, include_forms=False, kind="all", offset=0, limit=15, view="focused")
            focused_rules = [r["id"] for r in payload.get("rules", [])[:15]]
            counts = payload.get("counts") or {}
            focused_total = int(counts.get("focused", len(focused_rules)))
            broad_count = int(counts.get("broad", 0))
            condition_count = int(counts.get("conditions", 0))
        except Exception:  # noqa: BLE001
            pass

    return {
        "word": clean,
        "exists": ent is not None,
        "senses": list(ent.senses) if ent is not None else [],
        "sub_senses": list(reg.word_sub_senses.get(clean, ())),
        "lexicon_file": str(lex_ref.path) if lex_ref else str(_default_lexicon_file(project, clean)),
        "lexicon_line": lex_ref.line if lex_ref else None,
        "morphology": {
            "plural": plural,
            "singular": singular,
            "verb_lemma": verb_lemma,
            "verb_forms": verb_forms,
        },
        "quarantine": {
            "quarantined": clean in reg.quarantine,
            "reason": reg.quarantine.get(clean),
        },
        "direct_categories": direct_cats,
        "inherited_categories": inherited_cats,
        "categories_by_file": [
            {"file": f, "categories": items}
            for f, items in sorted(by_file.items())
        ],
        "selectional_frames": frames,
        "compatibility": compatibility,
        "rule_exposure": {
            "focused_sample": focused_rules,
            "focused_count": focused_total,
            "broad_count": broad_count,
            "condition_count": condition_count,
        },
    }


def _dump_rt(yaml: YAML, doc: Any) -> str:
    buf = StringIO()
    yaml.dump(doc, buf)
    return buf.getvalue()


def preview_word_card_edits(
    project: Project,
    word: str,
    *,
    add_categories: list[str] | None = None,
    remove_categories: list[str] | None = None,
    add_senses: list[str] | None = None,
    plural: str | None = None,
    canary_limit: int = 40,
    run_canary: bool = True,
) -> dict[str, Any]:
    """Build multi-file YAML overrides for Word Card edits and run Dry-Run Ripple."""
    reg = project.registry
    clean = word.strip().lower()
    if not clean:
        raise ValueError("word must be non-empty")

    yaml = YAML(typ="rt")
    yaml.width = 120
    yaml.preserve_quotes = True

    overrides: dict[str, str] = {}
    snippets: list[dict[str, str]] = []
    missing_categories: list[str] = []

    # 1. Lexicon edits if senses/plural requested or word missing
    req_senses = [s.strip().lower() for s in (add_senses or []) if s and s.strip()]
    if req_senses or plural or clean not in reg.lexicon:
        lex_path = _default_lexicon_file(project, clean)
        lex_doc = yaml.load(lex_path.read_text(encoding="utf-8"))
        entries = lex_doc["entries"]
        if clean not in entries:
            senses_new = req_senses or ["noun"]
            ent_obj: dict[str, Any] = {"senses": senses_new}
            if plural:
                ent_obj["plural"] = plural.strip().lower()
            entries[clean] = ent_obj
            snippets.append({
                "file": str(lex_path),
                "role": "lexicon",
                "snippet": f"entries:\n  {clean}: {ent_obj}",
            })
        else:
            existing = entries[clean]
            cur_senses = list(existing.get("senses") or [])
            merged = list(dict.fromkeys([*cur_senses, *req_senses]))
            existing["senses"] = merged
            if plural:
                existing["plural"] = plural.strip().lower()
            snippets.append({
                "file": str(lex_path),
                "role": "lexicon",
                "snippet": f"entries:\n  {clean}: senses={merged}" + (f", plural={plural}" if plural else ""),
            })
        overrides[str(lex_path)] = _dump_rt(yaml, lex_doc)

    # 2. Category additions & removals grouped by source file
    file_ops: dict[Path, list[tuple[str, str]]] = {}
    for cat in dict.fromkeys(c.strip() for c in (add_categories or []) if c and c.strip()):
        src = _category_source_file(project, cat)
        if src is None or cat not in reg.category_parents:
            missing_categories.append(cat)
            continue
        file_ops.setdefault(src, []).append(("add", cat))
    for cat in dict.fromkeys(c.strip() for c in (remove_categories or []) if c and c.strip()):
        src = _category_source_file(project, cat)
        if src is None or cat not in reg.category_parents:
            missing_categories.append(cat)
            continue
        file_ops.setdefault(src, []).append(("remove", cat))

    for cat_path, ops in file_ops.items():
        cat_doc = yaml.load(cat_path.read_text(encoding="utf-8"))
        members_map = cat_doc.get("members")
        if members_map is None:
            cat_doc["members"] = {}
            members_map = cat_doc["members"]
        lines: list[str] = []
        for action, cat in ops:
            if action == "add":
                if cat not in members_map or members_map[cat] is None:
                    members_map[cat] = [clean]
                elif clean not in members_map[cat]:
                    members_map[cat].append(clean)
                lines.append(f"  + {cat}: {clean}")
            else:
                if cat in members_map and members_map[cat] is not None:
                    members_map[cat] = [
                        m for m in members_map[cat]
                        if str(m).split("#", 1)[0].lower() != clean
                    ]
                lines.append(f"  - {cat}: {clean}")
        overrides[str(cat_path)] = _dump_rt(yaml, cat_doc)
        snippets.append({
            "file": str(cat_path),
            "role": "categories",
            "snippet": "members:\n" + "\n".join(lines),
        })

    ripple = (
        preview_dry_run_ripple(
            project,
            overrides,
            canary_limit=canary_limit,
            run_canary=run_canary,
        )
        if overrides
        else {"ok": True, "ready_to_save": True, "blocking_issues": 0, "diff": {}}
    )
    return {
        "word": clean,
        "snippets": snippets,
        "overrides": overrides,
        "missing_categories": missing_categories,
        "ripple": ripple,
    }
