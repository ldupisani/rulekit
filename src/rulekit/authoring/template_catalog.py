"""Read-only shared rule-template catalog and reading-to-template recommender."""

from __future__ import annotations

from collections import defaultdict
from io import StringIO
from pathlib import Path
from typing import Any, Literal

from ruamel.yaml import YAML

from ..data.packs import LoadedPack
from ..data.project import Project
from ..data.schemas import AskRule, PatternRule, RuleTemplate
from ..lint.templates import _resolve_import_target, _suggest_alias, import_spec_for


def _relative_posix(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path)


def _infer_template_kind(tmpl: RuleTemplate) -> Literal["premise", "ask", "unknown"]:
    if tmpl.kind in ("premise", "ask"):
        return tmpl.kind
    rule = tmpl.rule if isinstance(tmpl.rule, dict) else {}
    if "resolves" in rule or "interpretations" in rule:
        return "ask"
    if "emits" in rule or "phase" in rule:
        return "premise"
    match = rule.get("match")
    if isinstance(match, dict):
        if "question" in match:
            return "ask"
        if "sentence" in match:
            return "premise"
    return "unknown"


def _collect_usage(project: Project) -> tuple[dict[tuple[Path, str], list[dict[str, Any]]], dict[tuple[Path, str], list[str]]]:
    """Map (template_file_resolved, template_name) -> instantiated variant records & using file paths."""
    packs_by_name = {p.name: p for p in project.packs}
    variants_by_tmpl: dict[tuple[Path, str], list[dict[str, Any]]] = defaultdict(list)
    files_by_tmpl: dict[tuple[Path, str], set[str]] = defaultdict(set)

    rules_by_id: dict[str, PatternRule | AskRule] = {
        **{r.id: r for r in project.registry.rules},
        **{a.id: a for a in project.registry.asks},
    }

    for pack in project.packs:
        pack_root = pack.root.resolve()
        for doc_idx, doc in enumerate(pack.rules):
            doc_path = (
                pack.rule_doc_paths[doc_idx]
                if doc_idx < len(pack.rule_doc_paths)
                else pack.root
            )
            doc_rel = f"{pack.name}/{_relative_posix(doc_path, pack_root)}"
            import_targets = {
                alias: _resolve_import_target(spec, pack, packs_by_name)
                for alias, spec in doc.template_imports.items()
            }
            for variant in (*doc.variants, *doc.ask_variants):
                if "/" in variant.template:
                    alias, _, tname = variant.template.partition("/")
                    target = import_targets.get(alias)
                    if target is None:
                        continue
                    key = (target.resolve(), tname)
                else:
                    key = (doc_path.resolve(), variant.template)
                compiled = rules_by_id.get(variant.id)
                variants_by_tmpl[key].append({
                    "id": variant.id,
                    "kind": "ask" if isinstance(compiled, AskRule) else "premise",
                    "file": doc_rel,
                })
                files_by_tmpl[key].add(doc_rel)

    return variants_by_tmpl, {k: sorted(v) for k, v in files_by_tmpl.items()}


def list_template_catalog(
    project: Project,
    *,
    pack: str | None = None,
    kind: Literal["all", "premise", "ask"] = "all",
    include_local: bool = False,
    query: str = "",
    limit: int = 80,
) -> dict[str, Any]:
    """List reusable ``rulekit/templates@1`` library templates (and optionally local templates)."""
    from .similarity import _get_index

    q = query.strip().casefold()
    pack_filter = (pack or "").strip() or None
    variants_by_tmpl, files_by_tmpl = _collect_usage(project)
    sim_idx = _get_index(project)
    sidx = project.source_index

    items: list[dict[str, Any]] = []
    shared_count = 0
    local_count = 0

    def add_entry(
        *,
        scope: Literal["shared", "local"],
        owner_pack: LoadedPack,
        tpath: Path,
        tname: str,
        tmpl: RuleTemplate,
    ) -> None:
        nonlocal shared_count, local_count
        tkind = _infer_template_kind(tmpl)
        if scope == "shared":
            shared_count += 1
        else:
            local_count += 1
        if pack_filter and owner_pack.name != pack_filter:
            return
        if kind != "all" and tkind != kind:
            return

        key = (tpath.resolve(), tname)
        rel_path = _relative_posix(tpath, owner_pack.root)
        variants = variants_by_tmpl.get(key, [])
        using_files = files_by_tmpl.get(key, [])
        skeleton = ""
        semantic = ""
        if variants:
            ent = sim_idx.entries.get(variants[0]["id"])
            if ent is not None:
                skeleton = " ".join(ent.coarse_req)
                semantic = ent.semantic_label

        desc = (tmpl.description or "").strip()
        if not desc and isinstance(tmpl.rule.get("description"), str):
            desc = tmpl.rule["description"].strip()

        if q:
            hay = " ".join([
                owner_pack.name,
                rel_path,
                tname,
                desc,
                semantic,
                skeleton,
                *tmpl.parameters.keys(),
                *(v["id"] for v in variants[:8]),
            ]).casefold()
            if q not in hay:
                return

        src_ref = sidx.template_defs.get((str(tpath.resolve()), tname))
        if src_ref is None and variants:
            src_ref = sidx.rule_templates.get(variants[0]["id"])
        alias = _suggest_alias(tpath, owner_pack, owner_pack)
        items.append({
            "scope": scope,
            "pack": owner_pack.name,
            "rel_path": rel_path,
            "import_spec_same_pack": rel_path if scope == "shared" else None,
            "import_spec_cross_pack": f"{owner_pack.name}:{rel_path}" if scope == "shared" else None,
            "suggested_alias": alias,
            "name": tname,
            "kind": tkind,
            "description": desc,
            "parameter_names": sorted(tmpl.parameters),
            "parameters": tmpl.model_dump(mode="json")["parameters"],
            "parameter_choices": tmpl.model_dump(mode="json")["parameter_choices"],
            "usage_count": len(variants),
            "using_file_count": len(using_files),
            "using_files": using_files[:8],
            "sample_variants": variants[:8],
            "skeleton": skeleton,
            "semantic": semantic,
            "source": src_ref.to_json() if src_ref else {"path": str(tpath), "line": 1, "column": 1, "kind": "template", "label": tname},
        })

    for p in project.packs:
        for tpath in sorted(p.templates):
            tdoc = p.templates[tpath]
            for tname, tmpl in sorted(tdoc.templates.items()):
                add_entry(scope="shared", owner_pack=p, tpath=tpath, tname=tname, tmpl=tmpl)
        if include_local:
            for doc_idx, doc in enumerate(p.rules):
                doc_path = p.rule_doc_paths[doc_idx] if doc_idx < len(p.rule_doc_paths) else p.root
                for tname, tmpl in sorted(doc.templates.items()):
                    add_entry(scope="local", owner_pack=p, tpath=doc_path, tname=tname, tmpl=tmpl)

    items.sort(key=lambda it: (0 if it["scope"] == "shared" else 1, -it["usage_count"], it["pack"], it["rel_path"], it["name"]))
    return {
        "shared_template_count": shared_count,
        "local_template_count": local_count,
        "total": len(items),
        "templates": items[: max(1, limit)],
    }


def suggest_shared_templates_for_reading(
    project: Project,
    reading,
    *,
    is_question: bool,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Rank shared ``rulekit/templates@1`` libraries whose variants align closely to ``reading``."""
    from .similarity import align_reading_to_rules

    shared_paths: dict[Path, tuple[LoadedPack, Any]] = {}
    for p in project.packs:
        for tpath, tdoc in p.templates.items():
            shared_paths[tpath.resolve()] = (p, tdoc)
    if not shared_paths:
        return []

    aligned = align_reading_to_rules(project, reading, is_question=is_question, limit=25)
    sidx = project.source_index
    best_by_tmpl: dict[tuple[Path, str], dict[str, Any]] = {}

    for hit in aligned:
        tref = sidx.rule_templates.get(hit["id"])
        if tref is None:
            continue
        tpath = tref.path.resolve()
        owner_entry = shared_paths.get(tpath)
        if owner_entry is None:
            continue
        owner_pack, tdoc = owner_entry
        tname = tref.label
        tmpl = tdoc.templates.get(tname)
        if tmpl is None:
            continue
        key = (tpath, tname)
        if key in best_by_tmpl and best_by_tmpl[key]["similarity"] >= hit["similarity"]:
            continue
        rel_path = import_spec_for(owner_pack, owner_pack, tpath)
        alias = _suggest_alias(tpath, owner_pack, owner_pack)
        best_by_tmpl[key] = {
            "pack": owner_pack.name,
            "rel_path": rel_path,
            "import_spec_same_pack": rel_path,
            "import_spec_cross_pack": f"{owner_pack.name}:{rel_path}",
            "suggested_alias": alias,
            "name": tname,
            "kind": tmpl.kind or ("ask" if is_question else "premise"),
            "similarity": hit["similarity"],
            "sample_variant": hit["id"],
            "skeleton": hit.get("skeleton") or "",
            "parameters": tmpl.model_dump(mode="json")["parameters"],
            "description": tmpl.description or "",
            "source_file": str(tpath),
            "source_line": tref.line,
        }

    ranked = sorted(best_by_tmpl.values(), key=lambda r: (-r["similarity"], r["pack"], r["name"]))
    return ranked[:limit]


def draft_variant_scaffold_from_template(
    template_info: dict[str, Any],
    *,
    is_question: bool,
) -> str:
    """Build a starter YAML scaffold instantiating an existing shared library template."""
    alias = template_info.get("suggested_alias") or "shared"
    spec = template_info.get("import_spec_same_pack") or template_info.get("rel_path")
    cross = template_info.get("import_spec_cross_pack")
    tname = template_info["name"]
    params = template_info.get("parameters") or {}
    variant_id = "ask/draft-question" if is_question else "arithmetic/draft-premise"

    entry: dict[str, Any] = {
        "id": variant_id,
        "template": f"{alias}/{tname}",
    }
    if not is_question:
        entry["description"] = "Describe the general grammatical construction."
    if params:
        entry["arguments"] = dict(params)

    doc = {
        "template_imports": {alias: spec},
        ("ask_variants" if is_question else "variants"): [entry],
    }
    buf = StringIO()
    yml = YAML(typ="safe")
    yml.default_flow_style = None
    yml.sort_base_mapping_type_on_output = False
    yml.width = 110
    yml.dump(doc, buf)
    header = (
        f"# Reuses shared template {template_info['pack']}:{spec}#{tname} "
        f"({template_info['similarity']}% aligned to {template_info.get('sample_variant', '')})\n"
        f"# If adding in another pack requiring {template_info['pack']}, use import: {cross}\n"
    )
    return header + buf.getvalue()
