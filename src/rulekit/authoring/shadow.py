"""In-memory shadow project compilation with strict edit-firewall enforcement."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import time
from typing import Any

from ..data.packs import PackError, load_pack
from ..data.project import Project, compile_project_registry
from ..data.registry import CompileError
from ..data.sources import merge_pack_sources
from ..server.yaml_syntax import yaml_problems


def editable_pack_docs(project: Project) -> list[dict[str, str]]:
    """Return the symlink-contained allowlist of editable YAML pack documents."""
    docs: list[dict[str, str]] = []
    for pack in project.packs:
        root = pack.root.resolve()
        for path in sorted(pack.root.rglob("*.yaml")):
            resolved = path.resolve()
            if not resolved.is_relative_to(root):
                continue
            docs.append({
                "pack": pack.name,
                "path": str(path),
                "resolved": str(resolved),
                "rel": str(path.relative_to(pack.root)),
            })
    return docs


def resolve_editable_pack_path(raw: str, project: Project) -> Path | None:
    """Resolve a path only if it belongs to the active project's pack YAML allowlist.

    Accepts either an absolute path or a path relative to the repository/project
    parent (e.g., ``packs/core-english/categories/journeys.yaml``). Never admits
    datasets, snapshots, ``project.yaml``, symlinks escaping a pack, or nonexistent
    files.
    """
    docs = editable_pack_docs(project)
    allowed_resolved = {Path(d["resolved"]) for d in docs}
    candidate = Path(raw)
    if candidate.is_absolute():
        resolved = candidate.resolve()
        return resolved if resolved in allowed_resolved else None

    # Match repo/project-relative forms such as "packs/core-english/..."
    for base in (project.root, *project.root.parents):
        resolved = (base / candidate).resolve()
        if resolved in allowed_resolved:
            return resolved
    # Match pack-prefixed relative paths "<pack_name>/<rel>"
    norm = raw.replace("\\", "/").lstrip("./")
    for d in docs:
        if f"{d['pack']}/{d['rel']}" == norm:
            return Path(d["resolved"])
    return None


@dataclass
class ShadowCompileResult:
    ok: bool
    elapsed_ms: float
    project: Project | None = None
    error: str | None = None
    syntax_problems: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    overridden_paths: list[str] = field(default_factory=list)


def compile_shadow_project(
    project: Project,
    overrides: dict[str, str],
) -> ShadowCompileResult:
    """Compile an isolated in-memory Project with unsaved YAML file overrides.

    Untouched packs are reused verbatim so single-file edits compile quickly
    without mutating disk or ``project``.
    """
    t0 = time.perf_counter()
    resolved_bytes: dict[Path, bytes] = {}
    syntax_issues: dict[str, list[dict[str, Any]]] = {}
    overridden_labels: list[str] = []

    for raw_path, content in overrides.items():
        target = resolve_editable_pack_path(raw_path, project)
        if target is None:
            return ShadowCompileResult(
                ok=False,
                elapsed_ms=round((time.perf_counter() - t0) * 1000, 1),
                error=f"Path is not an editable pack document: {raw_path!r}",
            )
        if len(content) <= 200_000:
            probs = yaml_problems(content)
            if probs:
                syntax_issues[raw_path] = probs
        resolved_bytes[target] = content.encode("utf-8")
        overridden_labels.append(str(target))

    if syntax_issues:
        first_path, first_probs = next(iter(syntax_issues.items()))
        first_msg = first_probs[0].get("message", "YAML syntax error")
        return ShadowCompileResult(
            ok=False,
            elapsed_ms=round((time.perf_counter() - t0) * 1000, 1),
            error=f"{first_path}: {first_msg}",
            syntax_problems=syntax_issues,
            overridden_paths=overridden_labels,
        )

    shadow_packs = []
    shadow_by_name: dict[str, Any] = {}
    mutated_template_packs: set[str] = set()
    try:
        for pack in project.packs:
            pack_root = pack.root.resolve()
            pack_overrides = {
                p: data
                for p, data in resolved_bytes.items()
                if p.is_relative_to(pack_root)
            }
            upstream_templates_changed = any(
                req in mutated_template_packs for req in pack.manifest.requires
            )
            if pack_overrides or upstream_templates_changed:
                dep_map = {
                    req: shadow_by_name[req]
                    for req in pack.manifest.requires
                    if req in shadow_by_name
                }
                loaded = load_pack(
                    pack.root,
                    overrides=pack_overrides or None,
                    build_sources=True,
                    dependency_packs=dep_map,
                )
                shadow_packs.append(loaded)
                shadow_by_name[loaded.name] = loaded
                if any(
                    p in loaded.templates or p in pack.templates
                    for p in pack_overrides
                ):
                    mutated_template_packs.add(loaded.name)
            else:
                shadow_packs.append(pack)
                shadow_by_name[pack.name] = pack
        shadow_reg = compile_project_registry(project.doc, shadow_packs)
        shadow_project = Project(
            root=project.root,
            doc=project.doc,
            packs=shadow_packs,
            registry=shadow_reg,
            source_index=merge_pack_sources(shadow_packs),
        )
    except (PackError, CompileError, Exception) as exc:  # noqa: BLE001
        for raw_path, content in overrides.items():
            if len(content) > 200_000:
                probs = yaml_problems(content)
                if probs:
                    syntax_issues[raw_path] = probs
        return ShadowCompileResult(
            ok=False,
            elapsed_ms=round((time.perf_counter() - t0) * 1000, 1),
            error=f"{type(exc).__name__}: {exc}",
            syntax_problems=syntax_issues,
            overridden_paths=overridden_labels,
        )

    return ShadowCompileResult(
        ok=True,
        elapsed_ms=round((time.perf_counter() - t0) * 1000, 1),
        project=shadow_project,
        overridden_paths=overridden_labels,
    )
