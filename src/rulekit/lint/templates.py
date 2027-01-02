"""Static hygiene and mechanical reuse enforcement for shared and local rule templates."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping
from io import StringIO
import json
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from ..data.packs import LoadedPack
from ..data.project import Project
from ..data.rule_templates import match_rule_against_template
from ..data.schemas import AskRule, PatternRule, RuleTemplate
from .overlap import Finding


def import_spec_for(
    consumer_pack: LoadedPack,
    owner_pack: LoadedPack,
    template_path: Path,
) -> str:
    """Return the legal ``template_imports`` target string from ``consumer_pack`` to ``template_path``."""
    rel = template_path.resolve().relative_to(owner_pack.root.resolve()).as_posix()
    if owner_pack.root.resolve() == consumer_pack.root.resolve():
        return rel
    return f"{owner_pack.name}:{rel}"


def visible_shared_templates(
    pack: LoadedPack,
    packs_by_name: Mapping[str, LoadedPack],
) -> list[tuple[LoadedPack, Path, str, RuleTemplate]]:
    """Return all shared ``rulekit/templates@1`` templates visible to ``pack`` (same-pack + direct requires)."""
    out: list[tuple[LoadedPack, Path, str, RuleTemplate]] = []
    seen_packs: list[LoadedPack] = [pack]
    for req in pack.manifest.requires:
        dep = packs_by_name.get(req)
        if dep is not None and dep is not pack:
            seen_packs.append(dep)
    for owner in seen_packs:
        for tpath in sorted(owner.templates):
            tdoc = owner.templates[tpath]
            for tname, tmpl in sorted(tdoc.templates.items()):
                out.append((owner, tpath, tname, tmpl))
    return out


def _suggest_alias(template_path: Path, owner_pack: LoadedPack, consumer_pack: LoadedPack) -> str:
    stem = template_path.stem.lower().replace(".", "-").replace(" ", "-")
    alias = "".join(ch for ch in stem if ch.isalnum() or ch in "-_").lstrip("-_") or "shared"
    if not alias[0].isalpha():
        alias = f"t-{alias}"
    if owner_pack.name != consumer_pack.name and not alias.startswith(owner_pack.name):
        return f"{owner_pack.name}-{alias}"
    return alias


def format_variant_suggestion(
    rule: PatternRule | AskRule,
    *,
    alias: str,
    import_spec: str,
    template_name: str,
    arguments: dict[str, Any],
) -> str:
    """Format a ready-to-paste ``template_imports`` + ``variants`` / ``ask_variants`` YAML snippet."""
    is_ask = isinstance(rule, AskRule)
    entry: dict[str, Any] = {
        "id": rule.id,
        "template": f"{alias}/{template_name}",
    }
    if not is_ask and getattr(rule, "description", None):
        entry["description"] = rule.description
    if is_ask and "generation" not in arguments and getattr(rule, "generation", None) is not None:
        gen_dump = rule.generation.model_dump(mode="json", by_alias=True, exclude_defaults=True, warnings=False)
        if gen_dump:
            entry["generation"] = gen_dump
    if arguments:
        entry["arguments"] = arguments
    snippet_doc = {
        "template_imports": {alias: import_spec},
        ("ask_variants" if is_ask else "variants"): [entry],
    }
    buf = StringIO()
    yml = YAML(typ="safe")
    yml.default_flow_style = None
    yml.sort_base_mapping_type_on_output = False
    yml.width = 110
    yml.dump(snippet_doc, buf)
    return buf.getvalue()


def _normalized_template_sig(tmpl: RuleTemplate) -> str:
    payload = {
        "kind": tmpl.kind,
        "parameters": tmpl.parameters,
        "parameter_choices": tmpl.parameter_choices,
        "rule": tmpl.rule,
    }
    return json.dumps(payload, sort_keys=True, default=str)


def _resolve_import_target(
    spec: str,
    pack: LoadedPack,
    packs_by_name: Mapping[str, LoadedPack],
) -> Path | None:
    if ":" in spec:
        dep_name, _, rel = spec.partition(":")
        owner = packs_by_name.get(dep_name)
        if owner is None:
            return None
        return (owner.root.resolve() / rel).resolve()
    return (pack.root.resolve() / spec).resolve()


def _pack_for_rule(project: Project, rule_id: str) -> LoadedPack | None:
    for pack in project.packs:
        for doc in pack.rules:
            if any(r.id == rule_id for r in (*doc.compiled_rules, *doc.compiled_asks)):
                return pack
    return None


def find_matching_shared_template(
    project: Project,
    rule: PatternRule | AskRule,
    *,
    owner_pack: LoadedPack | None = None,
) -> dict[str, Any] | None:
    """Return exact-unification match metadata if ``rule`` can be instantiated from a visible shared template."""
    pack = owner_pack or _pack_for_rule(project, rule.id)
    if pack is None:
        return None
    packs_by_name = {p.name: p for p in project.packs}
    target_kind = "ask" if isinstance(rule, AskRule) else "premise"
    for lib_pack, tpath, tname, tmpl in visible_shared_templates(pack, packs_by_name):
        if tmpl.kind != target_kind:
            continue
        args = match_rule_against_template(rule, tmpl)
        if args is None:
            continue
        spec = import_spec_for(pack, lib_pack, tpath)
        alias = _suggest_alias(tpath, lib_pack, pack)
        return {
            "pack": lib_pack.name,
            "path": str(tpath),
            "import_spec": spec,
            "alias": alias,
            "template_name": tname,
            "kind": target_kind,
            "arguments": args,
            "snippet": format_variant_suggestion(
                rule,
                alias=alias,
                import_spec=spec,
                template_name=tname,
                arguments=args,
            ),
        }
    return None


def lint_templates(packs: list[LoadedPack]) -> list[Finding]:
    """Check template libraries and rule files for duplication, dead libraries, and missed shared reuse."""
    findings: list[Finding] = []
    packs_by_name = {p.name: p for p in packs}

    # 1. Track all shared & local template definitions for duplicate detection + usage counts
    by_sig: dict[str, list[tuple[str, str, str]]] = defaultdict(list)  # sig -> [(label, kind_tag, rel)]
    shared_usage: Counter[tuple[Path, str]] = Counter()
    all_shared_keys: list[tuple[LoadedPack, Path, str]] = []

    for pack in packs:
        root_res = pack.root.resolve()
        for tpath in sorted(pack.templates):
            rel = tpath.relative_to(root_res).as_posix()
            tdoc = pack.templates[tpath]
            for tname, tmpl in sorted(tdoc.templates.items()):
                all_shared_keys.append((pack, tpath, tname))
                by_sig[_normalized_template_sig(tmpl)].append(
                    (f"{pack.name}:{rel}#{tname}", "shared", rel)
                )

        for doc_idx, doc in enumerate(pack.rules):
            doc_path = (
                pack.rule_doc_paths[doc_idx]
                if doc_idx < len(pack.rule_doc_paths)
                else pack.root
            )
            rel = (
                doc_path.relative_to(root_res).as_posix()
                if doc_path != pack.root and doc_path.is_relative_to(root_res)
                else doc_path.name
            )
            local_usage: Counter[str] = Counter()
            import_targets = {
                alias: _resolve_import_target(spec, pack, packs_by_name)
                for alias, spec in doc.template_imports.items()
            }
            for variant in (*doc.variants, *doc.ask_variants):
                if "/" in variant.template:
                    alias, _, tname = variant.template.partition("/")
                    target = import_targets.get(alias)
                    if target is not None:
                        shared_usage[(target, tname)] += 1
                else:
                    local_usage[variant.template] += 1

            for tname, tmpl in sorted(doc.templates.items()):
                by_sig[_normalized_template_sig(tmpl)].append(
                    (f"{pack.name}:{rel}#{tname}", "local", rel)
                )
                if local_usage[tname] <= 1:
                    findings.append(
                        Finding(
                            "info",
                            "template-single-use-local",
                            f"local template {tname!r} in {pack.name}/{rel} has only {local_usage[tname]} variant",
                        )
                    )

    # Emit duplicate template findings (local-vs-local or local-vs-shared)
    for defs in by_sig.values():
        if len(defs) >= 2:
            names = ", ".join(label for label, _, _ in defs)
            findings.append(
                Finding(
                    "warning",
                    "template-duplicate-definition",
                    f"duplicate template body declared in {len(defs)} places: {names} — "
                    "extract/import a single rulekit/templates@1 definition instead",
                )
            )

    # 2. Unused shared library templates
    for pack, tpath, tname in all_shared_keys:
        if shared_usage[(tpath.resolve(), tname)] == 0:
            rel = tpath.resolve().relative_to(pack.root.resolve()).as_posix()
            findings.append(
                Finding(
                    "warning",
                    "template-unused-shared",
                    f"shared template {pack.name}:{rel}#{tname} has 0 instantiations in loaded packs",
                )
            )

    # 3. Standalone rules/asks matching an existing visible shared library template (exact unification)
    if all_shared_keys:
        for pack in packs:
            visible = visible_shared_templates(pack, packs_by_name)
            if not visible:
                continue
            by_kind: dict[str, list[tuple[LoadedPack, Path, str, RuleTemplate]]] = {
                "premise": [],
                "ask": [],
            }
            for item in visible:
                if item[3].kind in by_kind:
                    by_kind[item[3].kind].append(item)

            root_res = pack.root.resolve()
            for doc_idx, doc in enumerate(pack.rules):
                doc_path = (
                    pack.rule_doc_paths[doc_idx]
                    if doc_idx < len(pack.rule_doc_paths)
                    else pack.root
                )
                rel = (
                    doc_path.relative_to(root_res).as_posix()
                    if doc_path != pack.root and doc_path.is_relative_to(root_res)
                    else doc_path.name
                )
                for rule in doc.rules:
                    for lib_pack, tpath, tname, tmpl in by_kind["premise"]:
                        if match_rule_against_template(rule, tmpl) is not None:
                            spec = import_spec_for(pack, lib_pack, tpath)
                            findings.append(
                                Finding(
                                    "warning",
                                    "standalone-matches-shared-template",
                                    f"{rule.id} ({pack.name}/{rel}) matches shared template "
                                    f"{spec}#{tname} — instantiate via template_imports + variants "
                                    "instead of duplicating",
                                )
                            )
                            break
                for ask in doc.asks:
                    for lib_pack, tpath, tname, tmpl in by_kind["ask"]:
                        if match_rule_against_template(ask, tmpl) is not None:
                            spec = import_spec_for(pack, lib_pack, tpath)
                            findings.append(
                                Finding(
                                    "warning",
                                    "standalone-matches-shared-template",
                                    f"{ask.id} ({pack.name}/{rel}) matches shared template "
                                    f"{spec}#{tname} — instantiate via template_imports + ask_variants "
                                    "instead of duplicating",
                                )
                            )
                            break

    return findings
