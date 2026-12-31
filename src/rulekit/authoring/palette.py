"""Authoring Palette: separate public semantic entry-point categories from internal plumbing."""

from __future__ import annotations

from collections import Counter
from typing import Any

from ..data.project import Project
from ..data.registry import ROOT_SENSES, Registry
from ..lint.blast_radius import category_references

_ROOT_SET = frozenset(ROOT_SENSES)
# Common structural suffixes of narrow rule-plumbing / surface-disambiguation categories
_INTERNAL_SUFFIXES = (
    "_marker", "_markers", "_cue", "_cues", "_bridge", "_guard", "_gate",
    "_particle", "_particles", "_prep", "_preposition", "_conjunction",
    "_pronoun", "_determiner", "_article", "_auxiliary", "_modal",
    "_copula", "_negator", "_connector", "_filler", "_placeholder",
    "_prefix", "_suffix", "_punctuation", "_clitic",
)


def _explicit_tiers(project: Project) -> dict[str, str]:
    tiers: dict[str, str] = {}
    for pack in project.packs:
        for doc in pack.categories:
            for cname, cdef in doc.categories.items():
                if getattr(cdef, "authoring_tier", None) is not None:
                    tiers[cname] = str(cdef.authoring_tier)
    return tiers


def _category_rule_counts(reg: Registry) -> Counter[str]:
    counts: Counter[str] = Counter()
    for rule in (*reg.rules, *reg.ask_forms):
        for cat in category_references(rule, reg.category_parents, reg.grammatical_roles):
            counts[cat] += 1
    return counts


def classify_authoring_palette(project: Project) -> dict[str, str]:
    """Classify every category in ``project`` as ``'entry'`` or ``'internal'``.

    Explicit ``authoring_tier`` declarations on ``CategoryDef`` always win.
    Otherwise, a category is treated as a public semantic ``entry`` point when
    it is a non-surface-only content family (noun/verb/adjective/adverb),
    not marked ``explicit_frame_only``, not a function-word plumbing gate, and
    either holds a substantial member set or is directly referenced across
    multiple rules or owns selectional frames.
    """
    reg = project.registry
    explicit = _explicit_tiers(project)
    rule_counts = _category_rule_counts(reg)
    content_roots = frozenset({"noun", "verb", "adjective", "adverb"})

    tiers: dict[str, str] = {}
    for cat in sorted(reg.category_parents):
        if cat in explicit:
            tiers[cat] = explicit[cat]
            continue
        root = reg.root_sense(cat)
        ancestors = reg.cat_ancestors(cat)
        depth = len(ancestors) - 1  # distance from root sense
        members_deep = len(reg.cat_members_deep(cat))
        direct_members = len(reg.explicit_category_members.get(cat, ()))
        rc = rule_counts.get(cat, 0)

        if root not in content_roots:
            tiers[cat] = "internal"
            continue
        if cat in reg.surface_only_categories or cat in reg.explicit_frame_categories:
            tiers[cat] = "internal"
            continue
        if cat.endswith(_INTERNAL_SUFFIXES):
            tiers[cat] = "internal"
            continue
        # High-signal entry families: broad semantic classes, superordinates,
        # dimensions, framed verb families, or well-populated multi-rule families.
        is_entry = (
            cat in reg.superordinate_categories
            or cat in reg.coordinated_superordinate_categories
            or cat in reg.dimension_categories
            or cat in reg.interchangeable_categories
            or (cat in reg.selectional_roles and members_deep >= 4)
            or (depth <= 2 and direct_members >= 4 and members_deep >= 8)
            or (members_deep >= 12 and rc >= 3)
            or (direct_members >= 10 and rc >= 2)
        )
        tiers[cat] = "entry" if is_entry else "internal"
    return tiers


def list_authoring_palette(
    project: Project,
    *,
    tier: str = "entry",
    root_sense: str | None = None,
    query: str | None = None,
    limit: int = 150,
) -> dict[str, Any]:
    """Return structured palette listing for Author & Explore views."""
    reg = project.registry
    tiers = classify_authoring_palette(project)
    rule_counts = _category_rule_counts(reg)
    q = (query or "").strip().lower()

    entry_total = sum(1 for v in tiers.values() if v == "entry")
    internal_total = sum(1 for v in tiers.values() if v == "internal")

    rows: list[dict[str, Any]] = []
    for cat, cat_tier in tiers.items():
        if tier != "all" and cat_tier != tier:
            continue
        rs = reg.root_sense(cat)
        if root_sense and rs != root_sense:
            continue
        if q and q not in cat.lower():
            continue
        members = reg.cat_members_deep(cat)
        src_ref = project.source_index.categories.get(cat)
        rows.append({
            "category": cat,
            "tier": cat_tier,
            "root_sense": rs,
            "parent": reg.category_parents.get(cat),
            "ancestors": reg.cat_ancestors(cat),
            "direct_member_count": len(reg.explicit_category_members.get(cat, ())),
            "deep_member_count": len(members),
            "sample_members": members[:8],
            "rule_count": rule_counts.get(cat, 0),
            "has_selectional_roles": cat in reg.selectional_roles,
            "selectional_roles": dict(reg.selectional_roles.get(cat, {})),
            "disjoint_with": list(reg.category_disjoint.get(cat, ())),
            "polarity": reg.category_polarity.get(cat),
            "source_file": str(src_ref.path) if src_ref else None,
        })

    rows.sort(key=lambda r: (-r["rule_count"], -r["deep_member_count"], r["category"]))
    return {
        "total_categories": len(tiers),
        "entry_count": entry_total,
        "internal_count": internal_total,
        "returned": min(len(rows), limit),
        "items": rows[:limit],
    }
