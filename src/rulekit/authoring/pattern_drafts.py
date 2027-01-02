"""Lossless template previews for the Patterns workbench."""

from __future__ import annotations

from collections import defaultdict
from io import StringIO
from pathlib import Path
import re
from typing import Any

from pydantic import ValidationError
from ruamel.yaml import YAML

from ..data.project import Project
from ..data.rule_templates import _exact_eq, _is_param_ref, match_rule_against_template
from ..data.schemas import AskRule, PatternRule, RulesDoc, TemplatesDoc
from ..lint.templates import _suggest_alias, import_spec_for


def rule_body(rule: PatternRule | AskRule) -> dict:
    """Serialize the original tree, including optional groups and punctuation."""
    body = rule.model_dump(mode="json", by_alias=True, exclude_defaults=True, warnings=False)
    body.pop("id")
    # FactEmit collects inline fields into its payload on validation. Writing
    # both copies would let the inline entries silently override later edits.
    for emit in body.get("emits", []):
        if "fields" in emit:
            for key in list(emit["fields"]):
                if key in emit and emit[key] == emit["fields"][key]:
                    del emit["fields"][key]
            if not emit["fields"]:
                del emit["fields"]
    return body


def variant_fields(bodies: list[dict]) -> list[str]:
    """Top-level differences, including values omitted because they are defaults."""
    missing = object()
    return sorted(
        key for key in set().union(*bodies)
        if any(not _exact_eq(b.get(key, missing), bodies[0].get(key, missing)) for b in bodies[1:])
    )


def _fixed_leaves(node: Any) -> int:
    """Count scalar values retained in the template, never parameter metadata."""
    if _is_param_ref(node):
        return 0
    if isinstance(node, dict):
        return sum(map(_fixed_leaves, node.values()))
    if isinstance(node, list):
        return sum(map(_fixed_leaves, node))
    return 1


def _source_parameters(project, variants, params):
    """Find existing parameter names whose varying values survive extraction."""
    refs = project.source_index.rule_templates
    overrides = {v["id"]: {**params, **v["arguments"]} for v in variants}
    groups = defaultdict(dict)
    definitions = {}
    for pack in project.packs:
        for path, library in pack.templates.items():
            definitions[path.resolve()] = library.templates
        for path, doc in zip(pack.rule_doc_paths, pack.rules, strict=False):
            definitions[path.resolve()] = doc.templates
            for v in (*doc.variants, *doc.ask_variants):
                if v.id in overrides and (ref := refs.get(v.id)):
                    groups[ref.path.resolve(), ref.label][v.id] = v.arguments

    def paths(values, column, path=""):
        if _exact_eq(values, column):
            yield path
        elif all(isinstance(v, dict) for v in values):
            for k in values[0]:
                if all(k in v for v in values):
                    yield from paths([v[k] for v in values], column, f"{path}.{k}" if path else k)
        elif all(isinstance(v, list) for v in values):
            for i, items in enumerate(zip(*values, strict=False)):
                yield from paths(list(items), column, f"{path}[{i}]")

    result = []
    for (path, name), args in groups.items():
        if len(args) < 2:
            continue
        defaults = definitions[path][name].parameters
        values = [overrides[rid] for rid in args]
        for key, default in defaults.items():
            column = [a.get(key, default) for a in args.values()]
            if all(_exact_eq(column[0], v) for v in column[1:]):
                continue
            if matches := list(paths(values, column)):
                result.append(dict(template=name, file=str(path), parameter=key,
                                   draft_paths=matches, rule_ids=list(args)))
    return result


def template_preview(rules: list[PatternRule | AskRule], name: str, *, project: Project | None = None) -> dict:
    """Parameterize all differences. Verify the actual exported YAML after expansion."""
    ask = isinstance(rules[0], AskRule)
    seq_key = "question" if ask else "sentence"
    bodies = [rule_body(r) for r in rules]
    differing = variant_fields(bodies)
    params = {}
    variants = [{"id": r.id, "template": name, "arguments": {}} for r in rules]

    def parameter(key, values):
        # Output keys can be dotted or collide after flattening nested paths.
        root = re.sub(r"[^a-zA-Z0-9_-]", "_", key)
        key = root
        suffix = 2
        while key in params:
            key = f"{root}_{suffix}"
            suffix += 1
        params[key] = values[0]
        for variant, value in zip(variants, values, strict=True):
            if not _exact_eq(value, values[0]):
                variant["arguments"][key] = value
        return {"parameter": key}

    def output(key, values):
        """Keep shared fields visible, including fields inside attribution maps."""
        if all(_exact_eq(v, values[0]) for v in values[1:]):
            return values[0]
        if not all(isinstance(v, dict) for v in values):
            return parameter(key, values)
        keys = dict.fromkeys(k for v in values for k in v)
        # Omission and an explicit null are distinct. If both occur for one
        # field, keep its enclosing map intact instead of conflating them.
        optional = {k for k in keys if any(k not in v for v in values)}
        if any(k in v and v[k] is None for k in optional for v in values):
            return parameter(key, values)
        result = {}
        for k in keys:
            column = [v.get(k) for v in values]
            field = f"{key}_{k}"
            if k in optional:
                result[k] = {**parameter(field, column), "omit_if_null": True}
            else:
                result[k] = output(field, column)
        return result

    def emissions(lists):
        # Align facts by kind in authored order. Keep a varying run as a
        # single splice so insertions cannot shift the remaining payloads.
        limit = min(map(len, lists))
        head = tail = 0
        while head < limit and len({seq[head]["fact"] for seq in lists}) == 1:
            head += 1
        while tail < limit - head and len({seq[-1 - tail]["fact"] for seq in lists}) == 1:
            tail += 1
        if not head and not tail:
            return parameter("emits", lists)
        result = [output(f"emit_{i + 1}", [seq[i] for seq in lists]) for i in range(head)]
        if any(len(seq) > head + tail for seq in lists):
            result.append(parameter("extra_emits", [seq[head:len(seq) - tail] for seq in lists]))
        for i in range(tail, 0, -1):
            result.append(output(f"emit_last_{i}", [seq[-i] for seq in lists]))
        return result

    body = dict(bodies[0])
    for key in differing:
        if key == "match":
            continue
        values = [
            b[key] if key in b else r.model_dump(
                mode="json", by_alias=True, warnings=False
            )[key]
            for r, b in zip(rules, bodies, strict=True)
        ]
        if key == "emits":
            body[key] = emissions(values)
        elif key == "resolves" and len({v.get("consumer") for v in values}) == 1:
            body[key] = output(key, values)
        else:
            body[key] = parameter(key, values)

    if "match" in differing:
        matches = [b["match"] for b in bodies]
        if all(set(m) == {seq_key} for m in matches):
            sequences = [m[seq_key] for m in matches]
            if len({len(seq) for seq in sequences}) == 1:
                # Use the authored tokens, never the normalized alignment. An
                # "exact" cell can still differ in value bounds or bindings.
                seq = [
                    col[0] if all(t == col[0] for t in col)
                    else parameter(f"slot_{i}_token", col)
                    for i, col in enumerate(zip(*sequences, strict=True), 1)
                ]
            else:
                # Factor common authored prefix and suffix tokens, splicing only
                # the differing span via a list parameter.
                min_len = min(len(s) for s in sequences)
                prefix_len = 0
                while prefix_len < min_len and all(
                    s[prefix_len] == sequences[0][prefix_len] for s in sequences[1:]
                ):
                    prefix_len += 1
                rem_min = min_len - prefix_len
                suffix_len = 0
                while suffix_len < rem_min and all(
                    s[-1 - suffix_len] == sequences[0][-1 - suffix_len] for s in sequences[1:]
                ):
                    suffix_len += 1
                if prefix_len > 0 or suffix_len > 0:
                    middles = [
                        s[prefix_len : len(s) - suffix_len if suffix_len else None]
                        for s in sequences
                    ]
                    param_name = (
                        "match_tail" if suffix_len == 0
                        else ("match_head" if prefix_len == 0 else "match_middle")
                    )
                    seq = [
                        *sequences[0][:prefix_len],
                        parameter(param_name, middles),
                        *(sequences[0][len(sequences[0]) - suffix_len :] if suffix_len else []),
                    ]
                else:
                    seq = [parameter("match_tokens", sequences)]
            body["match"] = {seq_key: seq}
        else:
            body["match"] = parameter("match", matches)

    doc = {
        "format": "rulekit/rules@1",
        "templates": {name: {"parameters": params, "rule": body}},
        ("ask_variants" if ask else "variants"): variants,
    }
    output = StringIO()
    yaml = YAML(typ="safe")
    yaml.default_flow_style = None
    yaml.sort_base_mapping_type_on_output = False
    yaml.width = 110
    yaml.dump(doc, output)
    text = output.getvalue()
    # Compare normalized exports, not on-disk bytes (which can already use
    # anchors and templates). Weight list splices by their expanded contents.
    standalone = StringIO()
    yaml.dump({"format": "rulekit/rules@1", "asks" if ask else "rules": [
        {"id": r.id, **b} for r, b in zip(rules, bodies, strict=True)
    ]}, standalone)
    before = len(standalone.getvalue().encode())
    quality = {
        "parameter_count": len(params),
        "reusable_parameters": _source_parameters(project, variants, params) if project else [],
        "expanded_yaml_bytes": before,
        "draft_yaml_bytes": len(text.encode()),
        "estimated_yaml_bytes_saved": before - len(text.encode()),
    }
    for key in ("match", "resolves" if ask else "emits"):
        total = sum(_fixed_leaves(b.get(key, {})) for b in bodies)
        fixed = _fixed_leaves(body.get(key, {})) * len(bodies)
        quality[key] = {"fixed": fixed, "total": total, "fraction": round(fixed / total, 4) if total else None}
    error = None
    mismatches = {}
    try:
        parsed = RulesDoc.model_validate(yaml.load(text))
    except ValidationError as exc:
        error = str(exc)
    else:
        expanded = {r.id: rule_body(r) for r in (parsed.compiled_asks if ask else parsed.compiled_rules)}
        for r, original in zip(rules, bodies, strict=True):
            changed = variant_fields([original, expanded[r.id]])
            if changed:
                mismatches[r.id] = changed
    return {
        "schema_valid": error is None,
        "validation_error": error,
        "expansion_matches": error is None and not mismatches,
        "expansion_differences": mismatches,
        "variant_fields": differing,
        "quality": quality,
        "yaml": text,
    }



def _pick_target_pack(project: Project, owner_packs: list[Any]):
    """Choose the pack that should host a shared template library for ``owner_packs``."""
    unique = []
    seen = set()
    for p in owner_packs:
        if p is not None and p.name not in seen:
            seen.add(p.name)
            unique.append(p)
    if len(unique) == 1:
        return unique[0], None
    # Multi-pack: pick a pack among unique that every other pack directly requires
    for candidate in unique:
        if all(
            other is candidate or candidate.name in other.manifest.requires
            for other in unique
        ):
            return candidate, None
    # Otherwise pick a common directly-required base pack (e.g. core-english or arithmetic)
    shared_reqs = set.intersection(*(set(p.manifest.requires) for p in unique)) if unique else set()
    if shared_reqs:
        # Prefer the most specific (latest in topological order) shared requirement
        for p in reversed(project.packs):
            if p.name in shared_reqs:
                return p, None
    names = ", ".join(p.name for p in unique)
    return (
        unique[0] if unique else project.packs[0],
        f"Selected rules span packs ({names}) without a single shared direct `requires:` dependency; "
        "add `requires:` in pack.yaml before importing across packs.",
    )


def importing_packs(project, owner):
    """Only the library owner and direct dependents can import a draft."""
    return [owner, *(p for p in project.packs if owner.name in p.manifest.requires)]


def _additional_matches(project, target_pack, template, rules):
    """Report possible reuse separately from the explicitly selected migration."""
    selected = {r.id for r in rules}
    ask = template.kind == "ask"
    output = "resolves" if ask else "emits"
    originals = {r.id: rule_body(r).get(output, {}) for r in rules}
    matches = []
    for pack in importing_packs(project, target_pack):
        for doc in pack.rules:
            for rule in (doc.compiled_asks if ask else doc.compiled_rules):
                if rule.id in selected:
                    continue
                args = match_rule_against_template(rule, template)
                if args is None:
                    continue
                ref = project.source_index.rule_templates.get(rule.id)
                source = (project.source_index.asks if ask else project.source_index.rules).get(rule.id)
                candidate = rule_body(rule).get(output, {})
                differences = {}
                for rid, original in originals.items():
                    if ask:
                        fields = variant_fields([original, candidate])
                    else:
                        fields = sorted({k for a, b in zip(original, candidate, strict=False)
                                         for k in variant_fields([a, b])})
                        if len(original) != len(candidate):
                            fields.append("fact_count")
                    if fields:
                        differences[rid] = fields
                matches.append({
                    "id": rule.id, "pack": pack.name, "source": source.to_json() if source else None,
                    "template_name": ref.label if ref else None, "override_keys": sorted(args),
                    output: candidate, "semantic_differences": differences,
                })
    return sorted(matches, key=lambda row: row["id"])


def draft_shared_template_migration(
    project: Project,
    rule_ids: list[str],
    *,
    library_rel_path: str | None = None,
    template_name: str | None = None,
) -> dict[str, Any]:
    """Draft a verified ``rulekit/templates@1`` library + per-file ``template_imports`` migration preview."""
    if not 2 <= len(rule_ids) <= 8 or len(set(rule_ids)) != len(rule_ids):
        raise ValueError("Provide between 2 and 8 distinct rule IDs to draft a shared template library.")

    rules_by_id: dict[str, PatternRule | AskRule] = {
        **{r.id: r for r in project.registry.rules},
        **{a.id: a for a in project.registry.asks},
    }
    rules: list[PatternRule | AskRule] = []
    for rid in rule_ids:
        if rid not in rules_by_id:
            raise KeyError(f"Unknown rule or ask: {rid}")
        rules.append(rules_by_id[rid])

    is_ask = isinstance(rules[0], AskRule)
    if any(isinstance(r, AskRule) != is_ask for r in rules):
        raise ValueError("All selected rules must have the same kind (all premises or all asks).")
    kind = "ask" if is_ask else "premise"

    # Map each rule ID to its owning pack and source file path
    owner_by_rid: dict[str, tuple[Any, Path]] = {}
    for pack in project.packs:
        for doc_idx, doc in enumerate(pack.rules):
            doc_path = pack.rule_doc_paths[doc_idx] if doc_idx < len(pack.rule_doc_paths) else pack.root
            for r in (*doc.compiled_rules, *doc.compiled_asks):
                if r.id in rules_by_id and r.id not in owner_by_rid:
                    owner_by_rid[r.id] = (pack, doc_path)

    owner_packs = [owner_by_rid[r.id][0] for r in rules if r.id in owner_by_rid]
    target_pack, pack_warning = _pick_target_pack(project, owner_packs)

    tname = (template_name or "").strip() or (rule_ids[0].split("/", 1)[-1] + "-shared")
    rel_lib = (library_rel_path or "").strip() or f"templates/{tname}.yaml"
    if not rel_lib.endswith(".yaml"):
        rel_lib += ".yaml"
    lib_path = (target_pack.root.resolve() / rel_lib).resolve()

    # Reuse lossless template_preview to derive exact parameters + body + variant arguments
    base = template_preview(rules, tname, project=project)
    yml = YAML(typ="safe")
    yml.default_flow_style = None
    yml.sort_base_mapping_type_on_output = False
    yml.width = 110

    parsed_base = yml.load(base["yaml"])
    tmpl_entry = parsed_base["templates"][tname]
    tmpl_entry["kind"] = kind
    tmpl_entry["description"] = f"Shared {kind} template extracted from {len(rules)} rules."

    lib_doc_dict = {
        "format": "rulekit/templates@1",
        "templates": {tname: tmpl_entry},
    }
    lib_buf = StringIO()
    yml.dump(lib_doc_dict, lib_buf)
    lib_yaml = lib_buf.getvalue()

    # Validate library YAML via TemplatesDoc
    lib_error: str | None = None
    lib_doc: TemplatesDoc | None = None
    try:
        lib_doc = TemplatesDoc.model_validate(yml.load(lib_yaml))
    except ValidationError as exc:
        lib_error = str(exc)

    # Group variant declarations by source file and verify round-trip expansion with imported_templates
    var_key = "ask_variants" if is_ask else "variants"
    base_variants = {v["id"]: v for v in parsed_base[var_key]}
    grouped: dict[tuple[str, str], tuple[Any, list[dict[str, Any]]]] = defaultdict(lambda: (None, []))
    for r in rules:
        pack_obj, doc_path = owner_by_rid.get(r.id, (target_pack, target_pack.root / "rules.yaml"))
        doc_rel = doc_path.resolve().relative_to(pack_obj.root.resolve()).as_posix() if doc_path.resolve().is_relative_to(pack_obj.root.resolve()) else str(doc_path)
        key = (pack_obj.name, doc_rel)
        _, lst = grouped[key]
        grouped[key] = (pack_obj, lst)
        lst.append(base_variants[r.id])

    file_patches: list[dict[str, Any]] = []
    mismatches: dict[str, list[str]] = {}
    originals_by_id = {r.id: rule_body(r) for r in rules}
    verify_error: str | None = lib_error

    for (pack_name, doc_rel), (pack_obj, variants_list) in sorted(grouped.items()):
        spec = import_spec_for(pack_obj, target_pack, lib_path)
        alias = _suggest_alias(lib_path, target_pack, pack_obj)
        rewritten_variants = [
            {**v, "template": f"{alias}/{tname}"}
            for v in variants_list
        ]
        patch_doc = {
            "format": "rulekit/rules@1",
            "template_imports": {alias: spec},
            var_key: rewritten_variants,
        }
        pbuf = StringIO()
        yml.dump(patch_doc, pbuf)
        patch_yaml = pbuf.getvalue()

        if lib_doc is not None:
            try:
                imported = {f"{alias}/{tname}": lib_doc.templates[tname]}
                parsed_patch = RulesDoc.model_validate(
                    yml.load(patch_yaml),
                    context={"imported_templates": imported},
                )
                expanded = {
                    r.id: rule_body(r)
                    for r in (parsed_patch.compiled_asks if is_ask else parsed_patch.compiled_rules)
                }
                for v in rewritten_variants:
                    rid = v["id"]
                    diff = variant_fields([originals_by_id[rid], expanded[rid]])
                    if diff:
                        mismatches[rid] = diff
            except ValidationError as exc:
                verify_error = str(exc)

        file_patches.append({
            "pack": pack_name,
            "file": f"{pack_name}/{doc_rel}",
            "import_alias": alias,
            "import_spec": spec,
            "rule_ids": [v["id"] for v in rewritten_variants],
            "yaml": patch_yaml,
        })

    notes: list[str] = []
    if pack_warning:
        notes.append(pack_warning)
    if verify_error or mismatches:
        notes.append("Do not apply this preview. Expanded rule definitions could not be verified.")
    else:
        notes.append(
            f"Verified lossless cross-file expansion across {len(file_patches)} file(s) "
            f"using {target_pack.name}:{rel_lib}#{tname}."
        )

    combined_blocks = [
        f"# === 1. Shared library: {target_pack.name}/{rel_lib} ===",
        lib_yaml.rstrip(),
    ]
    for idx_f, fp in enumerate(file_patches, 2):
        combined_blocks.append("")
        combined_blocks.append(f"# === {idx_f}. Consumer file: {fp['file']} ===")
        combined_blocks.append(fp["yaml"].rstrip())

    quality = base["quality"]
    quality["draft_yaml_bytes"] = len(lib_yaml.encode()) + sum(len(fp["yaml"].encode()) for fp in file_patches)
    quality["estimated_yaml_bytes_saved"] = quality["expanded_yaml_bytes"] - quality["draft_yaml_bytes"]
    additional = []
    if lib_doc and not verify_error and not mismatches:
        additional = _additional_matches(project, target_pack, lib_doc.templates[tname], rules)
        if additional:
            notes.append(f"{len(additional)} additional compatible rules outside the selection. "
                         "Review their outputs before broadening the migration.")
    return {
        "kind": kind,
        "quality": quality,
        "additional_matches": additional,
        "template_name": tname,
        "target_pack": target_pack.name,
        "library_path": f"{target_pack.name}/{rel_lib}",
        "rule_ids": rule_ids,
        "schema_valid": verify_error is None,
        "validation_error": verify_error,
        "expansion_matches": verify_error is None and not mismatches,
        "expansion_differences": mismatches,
        "variant_fields": base["variant_fields"],
        "notes": notes,
        "library_yaml": lib_yaml,
        "file_patches": file_patches,
        "yaml": "\n".join(combined_blocks) + "\n",
    }
