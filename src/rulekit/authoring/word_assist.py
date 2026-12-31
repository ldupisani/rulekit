"""Add Word by Analogy & Sentence ('Behaves Like...') authoring helper."""

from __future__ import annotations

from collections import Counter
from io import StringIO
from pathlib import Path
import re
from typing import Any

from ruamel.yaml import YAML

from ..data.project import Project
from ..data.registry import Registry
from ..generation.analysis_diagnostics import diagnose_near_misses
from ..lint.blast_radius import blast_radius
from .palette import classify_authoring_palette
from .ripple import preview_dry_run_ripple

_CAT_IN_DETAIL_RE = re.compile(r"(?:∉|not in category|category)\s+[`'\"]([a-z][a-z0-9_]+)[`'\"]", re.I)


def _guess_plural(word: str) -> str:
    w = word.lower()
    if w.endswith(("s", "x", "z", "ch", "sh")):
        return w + "es"
    if len(w) > 2 and w.endswith("y") and w[-2] not in "aeiou":
        return w[:-1] + "ies"
    return w + "s"


def _guess_verb_forms(word: str) -> dict[str, str]:
    w = word.lower()
    third = _guess_plural(w)
    if w.endswith("e"):
        past = w + "d"
        gerund = w[:-1] + "ing"
    elif len(w) > 2 and w.endswith("y") and w[-2] not in "aeiou":
        past = w[:-1] + "ied"
        gerund = w + "ing"
    else:
        past = w + "ed"
        gerund = w + "ing"
    return {"third": third, "past": past, "participle": past, "gerund": gerund}


def _direct_word_categories(reg: Registry, word: str) -> set[str]:
    """Categories where ``word`` (or its lemma/sub-sense) is explicitly listed."""
    w = word.lower()
    out: set[str] = set()
    for cat, members in reg.explicit_category_members.items():
        for raw in members:
            base = raw.split("#", 1)[0].lower()
            if base == w:
                out.add(cat)
                break
    # Also include inherited categories when an analogue only enters via plural/inflection
    if not out and w in reg.word_categories:
        out.update(reg.word_categories[w])
    return out


def _sentence_category_hints(
    project: Project,
    word: str,
    sentences: list[str],
) -> dict[str, list[str]]:
    """Extract category gates from near-miss diagnostics on sentences using ``word``."""
    hints: dict[str, list[str]] = {}
    w_low = word.lower()
    for sent in sentences[:4]:
        if not sent or not sent.strip():
            continue
        try:
            reports = diagnose_near_misses(project, sent.strip(), sentence_index=0, limit=6)
        except Exception:  # noqa: BLE001
            continue
        for rep in reports:
            rid = rep.get("rule_id", "")
            for chk in rep.get("checks", []):
                if chk.get("ok"):
                    continue
                bound = str(chk.get("bound") or "").lower()
                detail = str(chk.get("detail") or "")
                if w_low in bound or w_low in detail.lower() or not bound:
                    for m in _CAT_IN_DETAIL_RE.finditer(detail):
                        cat = m.group(1)
                        if cat in project.registry.category_parents:
                            hints.setdefault(cat, [])
                            if rid and rid not in hints[cat]:
                                hints[cat].append(rid)
    return hints


def _collision_report(reg: Registry, word: str, requested_senses: list[str]) -> dict[str, Any]:
    w = word.lower().strip()
    existing = reg.lexicon.get(w)
    quarantine_reason = reg.quarantine.get(w)
    warnings: list[dict[str, str]] = []
    if quarantine_reason:
        warnings.append({
            "level": "error",
            "code": "quarantined",
            "message": f"‘{w}’ is in quarantine.yaml: {quarantine_reason}",
        })
    if existing is not None:
        existing_senses = list(existing.senses)
        overlap = sorted(set(existing_senses) & set(requested_senses))
        new_senses = sorted(set(requested_senses) - set(existing_senses))
        if new_senses:
            warnings.append({
                "level": "warn",
                "code": "homograph",
                "message": (
                    f"Homograph: ‘{w}’ already exists with senses {existing_senses}. "
                    f"Adding {new_senses} keeps parts of speech separate on the same entry."
                ),
            })
        elif overlap:
            warnings.append({
                "level": "info",
                "code": "existing_entry",
                "message": f"‘{w}’ already exists in the lexicon with senses {existing_senses}; only new category memberships will be staged.",
            })
    return {
        "exists_in_lexicon": existing is not None,
        "existing_senses": list(existing.senses) if existing is not None else [],
        "existing_categories": sorted(reg.word_categories.get(w, ())),
        "quarantined": quarantine_reason is not None,
        "quarantine_reason": quarantine_reason,
        "warnings": warnings,
    }


def _default_lexicon_file(project: Project, word: str) -> Path:
    ref = project.source_index.lexicon.get(word.lower())
    if ref is not None:
        return ref.path
    # Prefer core-english/lexicon/core.yaml
    for pack in project.packs:
        if pack.name == "core-english":
            cand = pack.root / "lexicon" / "core.yaml"
            if cand.exists():
                return cand
    # Otherwise reuse the first real lexicon file loaded in any pack
    for pack in project.packs:
        if pack.lexicon_sources:
            return sorted(set(pack.lexicon_sources.values()))[0]
    for pack in project.packs:
        for p in sorted(pack.root.rglob("*.yaml")):
            if "lexicon" in p.name or "lexicon" in p.parts:
                return p
    return project.packs[0].root / "lexicon.yaml"


def _category_source_file(project: Project, category: str) -> Path | None:
    ref = project.source_index.categories.get(category)
    return ref.path if ref is not None else None


def suggest_word_placement(
    project: Project,
    word: str,
    *,
    analogues: list[str] | None = None,
    senses: list[str] | None = None,
    sentences: list[str] | None = None,
    include_internal: bool = False,
) -> dict[str, Any]:
    """Recommend categories, inflections, and collision warnings for a new word."""
    reg = project.registry
    clean_word = word.strip().lower()
    if not clean_word:
        raise ValueError("word must be non-empty")

    raw_analogues = [a.strip().lower() for a in (analogues or []) if a and a.strip()]
    known_analogues = [a for a in raw_analogues if a in reg.lexicon]
    unknown_analogues = [a for a in raw_analogues if a not in reg.lexicon]

    # Infer default senses from analogues if caller omitted senses
    inferred_senses: list[str] = []
    if senses:
        inferred_senses = [s.strip().lower() for s in senses if s and s.strip()]
    elif known_analogues:
        sense_counts: Counter[str] = Counter()
        for a in known_analogues:
            for s in reg.lexicon[a].senses:
                sense_counts[s] += 1
        top_sense = sense_counts.most_common(1)[0][0] if sense_counts else "noun"
        inferred_senses = [top_sense]
    else:
        inferred_senses = ["noun"]

    collision = _collision_report(reg, clean_word, inferred_senses)
    palette = classify_authoring_palette(project)

    # Category votes across analogues
    analogue_votes: dict[str, list[str]] = {}
    for a in known_analogues:
        for cat in _direct_word_categories(reg, a):
            if reg.root_sense(cat) not in inferred_senses:
                continue
            analogue_votes.setdefault(cat, []).append(a)

    # Sentence near-miss category hints
    sent_hints = _sentence_category_hints(project, clean_word, sentences or [])

    candidate_cats = set(analogue_votes) | set(sent_hints)
    suggestions: list[dict[str, Any]] = []
    for cat in sorted(candidate_cats):
        tier = palette.get(cat, "internal")
        matched_analogues = analogue_votes.get(cat, [])
        sentence_rules = sent_hints.get(cat, [])
        n_known = max(1, len(known_analogues))
        shared_all = len(matched_analogues) == len(known_analogues) and len(known_analogues) > 0
        if not include_internal and tier == "internal" and not sentence_rules and not shared_all:
            continue
        br = blast_radius(reg, cat)
        src_file = _category_source_file(project, cat)
        if shared_all:
            reason = f"Shared core ({len(matched_analogues)}/{len(known_analogues)} analogues)"
        elif matched_analogues:
            reason = f"Partial analogue match ({', '.join(matched_analogues)})"
        else:
            reason = f"Unblocks near-miss rule(s): {', '.join(sentence_rules[:2])}"
        suggestions.append({
            "category": cat,
            "tier": tier,
            "root_sense": reg.root_sense(cat),
            "recommended": bool(shared_all or sentence_rules),
            "analogue_hits": matched_analogues,
            "analogue_ratio": round(len(matched_analogues) / n_known, 2) if known_analogues else 0.0,
            "sentence_rules": sentence_rules,
            "reason": reason,
            "rules_unlocked": len(br.gating_rules),
            "sample_rules": br.gating_rules[:5],
            "ancestors": br.ancestors,
            "disjoint_with": list(reg.category_disjoint.get(cat, ())),
            "polarity": br.polarity,
            "selectional_roles": dict(reg.selectional_roles.get(cat, {})),
            "source_file": str(src_file) if src_file else None,
        })

    suggestions.sort(
        key=lambda item: (
            0 if item["recommended"] else 1,
            -len(item["analogue_hits"]),
            -len(item["sentence_rules"]),
            0 if item["tier"] == "entry" else 1,
            -item["rules_unlocked"],
            item["category"],
        )
    )

    inflections: dict[str, Any] = {}
    if "noun" in inferred_senses:
        inflections["plural"] = _guess_plural(clean_word)
    if "verb" in inferred_senses:
        inflections["verb"] = _guess_verb_forms(clean_word)

    return {
        "word": clean_word,
        "senses": inferred_senses,
        "inflections": inflections,
        "known_analogues": known_analogues,
        "unknown_analogues": unknown_analogues,
        "collision": collision,
        "suggestions": suggestions[:40],
        "target_lexicon_file": str(_default_lexicon_file(project, clean_word)),
    }


def _dump_rt(yaml: YAML, doc: Any) -> str:
    buf = StringIO()
    yaml.dump(doc, buf)
    return buf.getvalue()


def _inline_yaml_entry(word: str, spec: dict[str, Any]) -> str:
    """Format one compact single-line lexicon entry matching core.yaml style."""
    parts: list[str] = []
    if "senses" in spec:
        parts.append("senses: [" + ", ".join(spec["senses"]) + "]")
    if "plural" in spec:
        parts.append(f"plural: {spec['plural']}")
    if "number" in spec:
        parts.append(f"number: {spec['number']}")
    if "verb" in spec and isinstance(spec["verb"], dict):
        vparts = [
            f"{k}: {'true' if v is True else ('false' if v is False else v)}"
            for k, v in spec["verb"].items()
        ]
        parts.append("verb: {" + ", ".join(vparts) + "}")
    return f"  {word}: {{{', '.join(parts)}}}"


def _build_lexicon_override(
    project: Project,
    lex_path: Path,
    clean_word: str,
    clean_senses: list[str],
    plural: str | None,
    verb_forms: dict[str, str] | None,
    yaml: YAML,
) -> tuple[str | None, list[str]]:
    """Return ``(override_text_or_None, snippet_lines)`` without rewriting huge files unnecessarily."""
    reg = project.registry
    existing_reg = reg.lexicon.get(clean_word)
    planned_new: list[tuple[str, dict[str, Any]]] = []
    needs_modify_existing = False

    if existing_reg is None:
        new_ent: dict[str, Any] = {"senses": clean_senses}
        if "noun" in clean_senses:
            new_ent["plural"] = (plural or _guess_plural(clean_word)).strip().lower()
        if "verb" in clean_senses:
            new_ent["number"] = "plural"
            new_ent["verb"] = {"lemma": clean_word, "number": "plural"}
        planned_new.append((clean_word, new_ent))
    else:
        old_senses = set(existing_reg.senses)
        missing_senses = [s for s in clean_senses if s not in old_senses]
        req_plural = plural.strip().lower() if plural else None
        cur_plural = reg.singular_to_plural.get(clean_word)
        if missing_senses or (req_plural and req_plural != cur_plural):
            needs_modify_existing = True

    if "verb" in clean_senses:
        vf = verb_forms or _guess_verb_forms(clean_word)
        inflection_specs = [
            (vf.get("third"), {"senses": ["verb"], "number": "singular", "verb": {"lemma": clean_word, "number": "singular"}}),
            (vf.get("past"), {"senses": ["verb"], "verb": {"lemma": clean_word, "past_participle": True}}),
            (vf.get("gerund"), {"senses": ["verb"], "verb": {"lemma": clean_word}}),
        ]
        for form, spec in inflection_specs:
            if not form:
                continue
            f_clean = form.strip().lower()
            if f_clean == clean_word:
                continue
            if f_clean not in reg.lexicon:
                planned_new.append((f_clean, spec))
            elif "verb" not in reg.lexicon[f_clean].senses:
                needs_modify_existing = True

    if not planned_new and not needs_modify_existing:
        return None, []

    raw_text = lex_path.read_text(encoding="utf-8")
    # Fast surgical append when only adding brand-new keys to a standard entries: lexicon file
    if not needs_modify_existing and "\nentries:\n" in f"\n{raw_text}" and len(raw_text) > 80_000:
        lines = [_inline_yaml_entry(w, spec) for w, spec in planned_new]
        sep = "" if raw_text.endswith("\n") else "\n"
        return raw_text + sep + "\n".join(lines) + "\n", lines

    lex_doc = yaml.load(raw_text)
    entries = lex_doc["entries"]
    existing_entry = entries.get(clean_word)
    snippet_lines: list[str] = []

    if existing_entry is None:
        new_ent = {"senses": clean_senses}
        if "noun" in clean_senses:
            new_ent["plural"] = (plural or _guess_plural(clean_word)).strip().lower()
        if "verb" in clean_senses:
            new_ent["number"] = "plural"
            new_ent["verb"] = {"lemma": clean_word, "number": "plural"}
        entries[clean_word] = new_ent
        snippet_lines.append(_inline_yaml_entry(clean_word, new_ent))
    else:
        old_senses = list(existing_entry.get("senses") or [])
        merged = list(dict.fromkeys([*old_senses, *clean_senses]))
        existing_entry["senses"] = merged
        if "noun" in clean_senses and ("plural" not in existing_entry or plural):
            existing_entry["plural"] = (plural or _guess_plural(clean_word)).strip().lower()
        if "verb" in clean_senses and "verb" not in existing_entry:
            existing_entry["verb"] = {"lemma": clean_word, "number": "plural"}
        snippet_lines.append(f"  {clean_word}: senses -> {merged}")

    if "verb" in clean_senses:
        vf = verb_forms or _guess_verb_forms(clean_word)
        inflection_specs = [
            (vf.get("third"), {"senses": ["verb"], "number": "singular", "verb": {"lemma": clean_word, "number": "singular"}}),
            (vf.get("past"), {"senses": ["verb"], "verb": {"lemma": clean_word, "past_participle": True}}),
            (vf.get("gerund"), {"senses": ["verb"], "verb": {"lemma": clean_word}}),
        ]
        for form, spec in inflection_specs:
            if not form:
                continue
            f_clean = form.strip().lower()
            if f_clean == clean_word:
                continue
            if f_clean not in entries:
                entries[f_clean] = spec
                snippet_lines.append(_inline_yaml_entry(f_clean, spec))
            else:
                cur_s = list(entries[f_clean].get("senses") or [])
                if "verb" not in cur_s:
                    entries[f_clean]["senses"] = [*cur_s, "verb"]
                    if "verb" not in entries[f_clean]:
                        entries[f_clean]["verb"] = spec["verb"]
                    snippet_lines.append(f"  {f_clean}: +verb sense")

    return _dump_rt(yaml, lex_doc), snippet_lines


def build_word_patch(
    project: Project,
    word: str,
    *,
    senses: list[str],
    categories: list[str],
    plural: str | None = None,
    verb_forms: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Generate in-memory round-trip YAML overrides for adding ``word`` + categories."""
    reg = project.registry
    clean_word = word.strip().lower()
    if not clean_word:
        raise ValueError("word must be non-empty")
    clean_senses = sorted({s.strip().lower() for s in senses if s and s.strip()})
    if not clean_senses:
        raise ValueError("at least one sense is required")

    overrides: dict[str, str] = {}
    snippets: list[dict[str, str]] = []
    yaml = YAML(typ="rt")
    yaml.width = 120
    yaml.preserve_quotes = True

    # 1. Lexicon document override (skipped cleanly if word + senses already exist unchanged)
    lex_path = _default_lexicon_file(project, clean_word)
    lex_override, snippet_lines = _build_lexicon_override(
        project, lex_path, clean_word, clean_senses, plural, verb_forms, yaml
    )
    if lex_override is not None:
        overrides[str(lex_path)] = lex_override
        snippets.append({
            "file": str(lex_path),
            "role": "lexicon",
            "snippet": "entries:\n" + "\n".join(snippet_lines),
        })

    # 2. Category membership overrides grouped by source YAML file
    by_cat_file: dict[Path, list[str]] = {}
    missing_cats: list[str] = []
    for cat in dict.fromkeys(c.strip() for c in categories if c and c.strip()):
        if cat not in reg.category_parents:
            missing_cats.append(cat)
            continue
        src_path = _category_source_file(project, cat)
        if src_path is None:
            missing_cats.append(cat)
            continue
        by_cat_file.setdefault(src_path, []).append(cat)

    for cat_path, cats in by_cat_file.items():
        cat_doc = yaml.load(cat_path.read_text(encoding="utf-8"))
        members_map = cat_doc.get("members")
        if members_map is None:
            cat_doc["members"] = {}
            members_map = cat_doc["members"]
        cat_snippet_lines: list[str] = []
        for cat in cats:
            if cat not in members_map or members_map[cat] is None:
                members_map[cat] = [clean_word]
            else:
                existing_list = list(members_map[cat])
                if clean_word not in existing_list:
                    members_map[cat].append(clean_word)
            cat_snippet_lines.append(f"  {cat}: [..., {clean_word}]")
        overrides[str(cat_path)] = _dump_rt(yaml, cat_doc)
        snippets.append({
            "file": str(cat_path),
            "role": "categories",
            "snippet": "members:\n" + "\n".join(cat_snippet_lines),
        })

    return {
        "word": clean_word,
        "overrides": overrides,
        "snippets": snippets,
        "missing_categories": missing_cats,
    }


def preview_word_addition(
    project: Project,
    word: str,
    *,
    senses: list[str],
    categories: list[str],
    plural: str | None = None,
    verb_forms: dict[str, str] | None = None,
    canary_limit: int = 40,
    specimen_count: int = 4,
    run_canary: bool = True,
) -> dict[str, Any]:
    """Build staged multi-file YAML patch and evaluate it with pre-save Dry-Run Ripple."""
    patch = build_word_patch(
        project,
        word,
        senses=senses,
        categories=categories,
        plural=plural,
        verb_forms=verb_forms,
    )
    ripple = preview_dry_run_ripple(
        project,
        patch["overrides"],
        canary_limit=canary_limit,
        specimen_count=specimen_count,
        run_canary=run_canary,
    )
    return {
        "word": patch["word"],
        "snippets": patch["snippets"],
        "overrides": patch["overrides"],
        "missing_categories": patch["missing_categories"],
        "ripple": ripple,
    }
