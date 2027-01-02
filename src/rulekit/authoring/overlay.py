"""Project-local overlay pack scaffolding and upstream promotion checks."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from ..data.packs import load_pack_manifest, load_packs
from ..data.project import Project, compile_project_registry
from ..data.sources import merge_pack_sources
from ..generation.sample import GenerationError, generate_candidate
from ..lint.checks import _literal_checks, lint_checks
from ..lint.overlap import lint_overlaps
from ..lint.templates import lint_templates

_PACK_NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,40}$")


def validate_pack_name(name: str) -> str:
    clean = name.strip().lower()
    if not _PACK_NAME_RE.match(clean):
        raise ValueError(
            "Pack name must be 2–41 lowercase letters, digits, or hyphens starting with a letter."
        )
    return clean


def preview_overlay_pack(
    name: str,
    *,
    requires: list[str] | None = None,
    description: str | None = None,
) -> dict[str, Any]:
    """Return the exact files and YAML contents for a project-local overlay pack."""
    clean = validate_pack_name(name)
    reqs = list(dict.fromkeys(r.strip() for r in (requires or ["core-english", "arithmetic"]) if r and r.strip()))
    desc = (description or f"Project-local domain overlay pack extending {', '.join(reqs)}.").strip()

    files = {
        "pack.yaml": (
            f"format: rulekit/pack@1\n"
            f"name: {clean}\n"
            f"version: 0.1.0\n"
            f"description: {desc!r}\n"
            f"requires: [{', '.join(reqs)}]\n"
        ),
        "lexicon.yaml": (
            "format: rulekit/lexicon@1\n"
            "# Add domain-specific words here without editing core-english.\n"
            "entries: {}\n"
        ),
        "categories.yaml": (
            "format: rulekit/categories@1\n"
            "# Extend existing base categories or declare domain subcategories here.\n"
            "categories: {}\n"
            "members: {}\n"
        ),
        "rules.yaml": (
            "format: rulekit/rules@1\n"
            "# Author domain premise rules, ask rules, or template variants here.\n"
            "rules: []\n"
            "asks: []\n"
        ),
    }
    project_snippet = (
        "# Add this pack name to your project.yaml:\n"
        "packs:\n"
        + "".join(f"  - {r}\n" for r in reqs)
        + f"  - {clean}\n"
    )
    return {
        "name": clean,
        "requires": reqs,
        "files": files,
        "project_yaml_snippet": project_snippet,
        "cli_command": f"uv run rulekit pack init {clean}",
    }


def scaffold_overlay_pack(
    name: str,
    dest_dir: Path,
    *,
    requires: list[str] | None = None,
    description: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Write a minimal compilable overlay pack directory to ``dest_dir / name``."""
    spec = preview_overlay_pack(name, requires=requires, description=description)
    pack_dir = (Path(dest_dir) / spec["name"]).resolve()
    if pack_dir.exists() and not force:
        raise FileExistsError(f"Pack directory already exists: {pack_dir}")
    pack_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for rel, content in spec["files"].items():
        target = pack_dir / rel
        target.write_text(content, encoding="utf-8")
        written.append(str(target))
    return {
        **spec,
        "pack_dir": str(pack_dir),
        "written_files": written,
    }


def check_overlay_promotion(
    overlay_dir: Path,
    base_project: Project,
) -> dict[str, Any]:
    """Validate an overlay pack against ``base_project`` before upstreaming.

    Checks compilation alongside base packs, new lint overlaps/literal hygiene,
    and clean generation round-trips for every overlay premise rule.
    """
    overlay_root = Path(overlay_dir).resolve()
    overlay_name = load_pack_manifest(overlay_root).name

    # Combine base packs + overlay pack in dependency order
    existing_roots = [p.root for p in base_project.packs if p.name != overlay_name]
    combined_packs = load_packs([*existing_roots, overlay_root])
    overlay_pack = next(p for p in combined_packs if p.root == overlay_root)
    combined_reg = compile_project_registry(base_project.doc, combined_packs)
    combined_project = Project(
        root=base_project.root,
        doc=base_project.doc,
        packs=combined_packs,
        registry=combined_reg,
        source_index=merge_pack_sources(combined_packs),
    )

    overlay_words = sorted(overlay_pack.lexicon)
    overlay_cats = sorted(c for doc in overlay_pack.categories for c in doc.categories)
    overlay_rules = sorted(
        {r.id for doc in overlay_pack.rules for r in (*doc.rules, *doc.variants)}
    )
    overlay_asks = sorted(
        {a.id for doc in overlay_pack.rules for a in (*doc.asks, *doc.ask_variants)}
    )

    base_keys = {
        (f.level, f.code, f.message)
        for f in (
            *lint_overlaps(base_project.registry),
            *lint_checks(base_project.registry),
            *lint_templates(base_project.packs),
        )
        if f.level != "info"
    }
    new_findings = [
        {"level": f.level, "code": f.code, "message": f.message}
        for f in (
            *lint_overlaps(combined_reg),
            *lint_checks(combined_reg),
            *lint_templates(combined_packs),
        )
        if f.level != "info" and (f.level, f.code, f.message) not in base_keys
    ]
    lit_issues = [
        f.message for f in _literal_checks(combined_reg)
        if any(rid in f.message for rid in (*overlay_rules, *overlay_asks))
    ]

    generation_results: list[dict[str, Any]] = []
    for rid in overlay_rules:
        try:
            cand = generate_candidate(combined_project, rule_id=rid, seed=17, max_attempts=24)
            generation_results.append({"rule_id": rid, "ok": True, "specimen": cand.sentence})
        except (GenerationError, Exception) as exc:  # noqa: BLE001
            generation_results.append({"rule_id": rid, "ok": False, "error": str(exc)})

    ready = (
        not any(f["level"] == "error" for f in new_findings)
        and not lit_issues
        and all(g["ok"] for g in generation_results)
    )
    return {
        "pack_name": overlay_pack.name,
        "pack_dir": str(overlay_root),
        "ready_for_promotion": ready,
        "summary": {
            "words": len(overlay_words),
            "categories": len(overlay_cats),
            "premises": len(overlay_rules),
            "asks": len(overlay_asks),
        },
        "new_lint_findings": new_findings,
        "literal_issues": lit_issues,
        "generation": generation_results,
    }
