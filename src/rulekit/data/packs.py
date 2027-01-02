"""Pack discovery and loading.

A pack is a directory containing pack.yaml plus any number of rulekit YAML
documents (any nesting). Every document self-identifies via its `format:`
key; the loader validates each against its pydantic model and returns a
LoadedPack. Duplicate lexicon keys *within one pack* are a load error —
the difg duplicate-key-shadowing bug class is unrepresentable.

Shared rule templates (`format: rulekit/templates@1`) load in pass 1 before
`rulekit/rules@1` documents in pass 2, and `load_packs` loads packs in
topological `requires:` order so cross-file and cross-pack `template_imports:`
are acyclic, fail-closed, cache-safe, and retain true per-node file provenance.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, fields
import hashlib
import inspect
from pathlib import Path
from typing import Any, TextIO

from ruamel.yaml import YAML
from ruamel.yaml.constructor import ConstructorError
from ruamel.yaml.nodes import ScalarNode

from .. import cache
from .sources import SourceIndex, SourceRef, index_document
from .schemas import (
    AffineConversionsDoc,
    CalendarDoc,
    ContractionsDoc,
    ElementsDoc,
    KIND_MODELS,
    CategoriesDoc,
    ConversionsDoc,
    FormulasDoc,
    GeometryDoc,
    NotationDoc,
    GuardsDoc,
    LexiconDoc,
    NumbersDoc,
    ObligationsDoc,
    PackDoc,
    QuarantineDoc,
    ReferenceDoc,
    RequirementsDoc,
    RuleTemplate,
    RulesDoc,
    SynthDoc,
    TemplatesDoc,
)


def parse_pack_yaml(source: str | TextIO) -> Any:
    """Use the same round-trip parser for disk and unsaved Designer text.

    A parser holds mutable document state and cannot be reused after an
    exception. Keep concurrent checks and incomplete drafts isolated.
    """
    parser = YAML(typ="rt")
    try:
        return parser.load(source)
    except (ValueError, OverflowError, LookupError, AttributeError) as exc:
        # Some scalar constructors (dates, incomplete explicit tags) raise
        # native exceptions without a mark. The last unfinished node still
        # holds the source position. Never relabel unrelated parser failures.
        node = next(reversed(getattr(parser.constructor, "recursive_objects", {})), None)
        if not isinstance(node, ScalarNode):
            raise
        kind = node.tag.rsplit(":", 1)[-1]
        raise ConstructorError(None, None, f"invalid value for {kind}", node.start_mark) from exc


class PackError(Exception):
    """A pack failed to load or validate. Message names file and cause."""


@dataclass
class LoadedPack:
    name: str
    root: Path
    manifest: PackDoc
    lexicon: dict[str, object] = field(default_factory=dict)  # word -> LexiconEntry
    lexicon_sources: dict[str, Path] = field(default_factory=dict)
    categories: list[CategoriesDoc] = field(default_factory=list)
    numbers: list[NumbersDoc] = field(default_factory=list)
    obligations: list[ObligationsDoc] = field(default_factory=list)
    rules: list[RulesDoc] = field(default_factory=list)
    rule_doc_paths: list[Path] = field(default_factory=list)
    templates: dict[Path, TemplatesDoc] = field(default_factory=dict)
    template_hashes: dict[Path, str] = field(default_factory=dict)
    template_raws: dict[Path, Any] = field(default_factory=dict, compare=False, repr=False)
    synth: list[SynthDoc] = field(default_factory=list)
    requirements: list[RequirementsDoc] = field(default_factory=list)
    guards: list[GuardsDoc] = field(default_factory=list)
    conversions: list[ConversionsDoc] = field(default_factory=list)
    notation: list[NotationDoc] = field(default_factory=list)
    geometry: list[GeometryDoc] = field(default_factory=list)
    formulas: list[FormulasDoc] = field(default_factory=list)
    calendar: list[CalendarDoc] = field(default_factory=list)
    elements: list[ElementsDoc] = field(default_factory=list)
    contractions: list[ContractionsDoc] = field(default_factory=list)
    affine: list[AffineConversionsDoc] = field(default_factory=list)
    quarantine: list[QuarantineDoc] = field(default_factory=list)
    reference: list[ReferenceDoc] = field(default_factory=list)
    source_index: SourceIndex = field(default_factory=SourceIndex)
    fingerprint: str = ""


def _read_yaml(path: Path) -> dict:
    with path.open() as fh:
        data = parse_pack_yaml(fh)
    if not isinstance(data, dict):
        raise PackError(f"{path}: not a mapping document")
    return data


def _read_manifest(root: Path, overrides: dict[Path, bytes] | None = None, *, build_sources: bool = True) -> tuple[PackDoc, bytes]:
    manifest_path = root / "pack.yaml"
    if not manifest_path.exists():
        raise PackError(f"{root}: no pack.yaml")
    resolved = manifest_path.resolve()
    manifest_bytes = overrides.get(resolved) if overrides else None
    raw_bytes = manifest_bytes if manifest_bytes is not None else manifest_path.read_bytes()
    if manifest_bytes is not None:
        raw_manifest = (
            parse_pack_yaml(manifest_bytes.decode("utf-8"))
            if build_sources
            else YAML(typ="safe").load(manifest_bytes.decode("utf-8"))
        )
        if not isinstance(raw_manifest, dict):
            raise PackError(f"{manifest_path}: not a mapping document")
        return PackDoc.model_validate(raw_manifest), raw_bytes
    return PackDoc.model_validate(_read_yaml(manifest_path)), raw_bytes


def _peek_format(content: bytes) -> str | None:
    """Quick top-level format scan used only to schedule rulekit/templates@1 in pass 1."""
    for raw_line in content.splitlines():
        if not raw_line or raw_line[0] in (32, 9):  # indented
            continue
        line = raw_line.strip()
        if not line or line.startswith(b"#"):
            continue
        if line.startswith(b"format:"):
            val = line.split(b":", 1)[1].split(b"#", 1)[0].strip().strip(b"'\"")
            return val.decode("utf-8", "ignore")
    return None


def _source_rows(index: SourceIndex, base_path: Path):
    base_resolved = base_path.resolve()
    return [
        (
            table.name,
            key,
            None if ref.path.resolve() == base_resolved else str(ref.path),
            ref.line,
            ref.column,
            ref.kind,
            ref.label,
        )
        for table in fields(index)
        for key, ref in getattr(index, table.name).items()
    ]


def _tuple_key(value):
    return tuple(map(_tuple_key, value)) if isinstance(value, list) else value


def _json_keys(value):
    if isinstance(value, dict):
        return all(isinstance(k, str) and _json_keys(v) for k, v in value.items())
    if isinstance(value, list):
        return all(map(_json_keys, value))
    return True


def _resolve_template_imports(
    raw_imports: Any,
    *,
    doc_path: Path,
    pack: LoadedPack,
    dependency_packs: Mapping[str, LoadedPack],
    need_raws: bool,
) -> tuple[
    dict[str, RuleTemplate],
    dict[str, tuple[Path, RuleTemplate, Any, str]],
    tuple[tuple[str, str, str], ...],
    list[tuple[str, str]],
]:
    """Resolve `template_imports` on a RulesDoc against pass-1 same-pack & required-pack libraries."""
    if not isinstance(raw_imports, dict) or not raw_imports:
        return {}, {}, (), []

    imported_models: dict[str, RuleTemplate] = {}
    imported_sources: dict[str, tuple[Path, RuleTemplate, Any, str]] = {}
    import_fingerprints: list[tuple[str, str, str]] = []
    external_hashes: list[tuple[str, str]] = []

    for alias, spec in sorted(raw_imports.items()):
        if not isinstance(alias, str) or not isinstance(spec, str) or not spec.strip():
            # Let RulesDoc schema validation report exact field errors
            continue
        if ":" in spec:
            dep_name, _, rel = spec.partition(":")
            if dep_name not in pack.manifest.requires:
                raise PackError(
                    f"{doc_path}: template_imports {alias!r} references pack {dep_name!r}, "
                    f"which is not listed in {pack.name!r} pack.yaml requires"
                )
            dep_pack = dependency_packs.get(dep_name)
            if dep_pack is None:
                raise PackError(
                    f"{doc_path}: template_imports {alias!r} requires pack {dep_name!r} "
                    f"({spec!r}), which was not loaded before {pack.name!r}"
                )
            owner_pack = dep_pack
            rel_path = rel
            is_external = True
        else:
            owner_pack = pack
            rel_path = spec
            is_external = False

        base_root = owner_pack.root.resolve()
        target = (base_root / rel_path).resolve()
        if not target.is_relative_to(base_root):
            raise PackError(
                f"{doc_path}: template_imports {alias!r} escapes pack {owner_pack.name!r}: {spec!r}"
            )
        if target not in owner_pack.templates:
            raise PackError(
                f"{doc_path}: template_imports {alias!r} target {spec!r} is not a "
                f"rulekit/templates@1 document in pack {owner_pack.name!r}"
            )
        tdoc = owner_pack.templates[target]
        thash = owner_pack.template_hashes[target]
        raw_templates_map: Any = {}
        if need_raws:
            raw_doc = owner_pack.template_raws.get(target)
            if raw_doc is None and target.exists():
                raw_doc = parse_pack_yaml(target.read_bytes().decode("utf-8"))
                owner_pack.template_raws[target] = raw_doc
            if isinstance(raw_doc, dict):
                raw_templates_map = raw_doc.get("templates", {})

        for tname, tmodel in tdoc.templates.items():
            full_key = f"{alias}/{tname}"
            imported_models[full_key] = tmodel
            imported_sources[full_key] = (target, tmodel, raw_templates_map, tname)
        import_fingerprints.append((alias, str(target), thash))
        if is_external:
            external_hashes.append((str(target), thash))

    return imported_models, imported_sources, tuple(import_fingerprints), external_hashes


def _document(
    path: Path,
    content: bytes,
    *,
    build_sources: bool = True,
    use_cache: bool = True,
    pack: LoadedPack | None = None,
    dependency_packs: Mapping[str, LoadedPack] | None = None,
) -> tuple[Any, SourceIndex, Any, list[tuple[str, str]]]:
    content_hash = hashlib.sha256(content).hexdigest()
    has_imports_hint = b"template_imports:" in content
    resolved_models: dict[str, RuleTemplate] = {}
    resolved_sources: dict[str, tuple[Path, RuleTemplate, Any, str]] = {}
    import_fingerprints: tuple[tuple[str, str, str], ...] = ()
    external_hashes: list[tuple[str, str]] = []

    pre_raw: Any = None
    if has_imports_hint and pack is not None:
        pre_raw = (
            parse_pack_yaml(content.decode())
            if build_sources
            else YAML(typ="safe").load(content.decode())
        )
        if not isinstance(pre_raw, dict):
            raise PackError(f"{path}: not a mapping document")
        if pre_raw.get("template_imports"):
            (
                resolved_models,
                resolved_sources,
                import_fingerprints,
                external_hashes,
            ) = _resolve_template_imports(
                pre_raw.get("template_imports"),
                doc_path=path,
                pack=pack,
                dependency_packs=dependency_packs or {},
                need_raws=build_sources,
            )

    key: Any = (
        (str(path), content_hash, import_fingerprints)
        if import_fingerprints
        else (str(path), content_hash)
    )
    cached = cache.get("yaml", key) if use_cache else None
    if cached is not None:
        raw, expanded, rows = cached
        index = SourceIndex()
        if build_sources:
            for row in rows:
                if len(row) == 7:
                    table, name, ref_path, line, column, kind, label = row
                    actual_path = Path(ref_path) if ref_path else path
                else:
                    table, name, line, column, kind, label = row
                    actual_path = path
                getattr(index, table)[_tuple_key(name)] = SourceRef(
                    actual_path, line, column, kind, label
                )
    else:
        if pre_raw is not None:
            raw = pre_raw
        elif build_sources:
            raw = parse_pack_yaml(content.decode())
        else:
            raw = YAML(typ="safe").load(content.decode())
        if not isinstance(raw, dict):
            raise PackError(f"{path}: not a mapping document")
        expanded = {}

    fmt = raw.get("format")
    if fmt not in KIND_MODELS:
        raise PackError(f"{path}: unknown or missing format {fmt!r}")
    ctx: dict[str, Any] = {"expanded_rules": expanded}
    if resolved_models:
        ctx["imported_templates"] = resolved_models
    try:
        doc = KIND_MODELS[fmt].model_validate(raw, context=ctx)
    except Exception as exc:
        raise PackError(f"{path}: {exc}") from exc
    if cached is None:
        if build_sources:
            index = index_document(
                path,
                raw,
                doc,
                imported_template_sources=resolved_sources or None,
            )
            if use_cache and cache.enabled() and _json_keys(raw) and _json_keys(expanded):
                cache.put("yaml", key, (raw, expanded, _source_rows(index, path)))
        else:
            index = SourceIndex()
    return doc, index, raw, external_hashes


def load_pack(
    root: Path,
    *,
    overrides: dict[Path, bytes] | None = None,
    build_sources: bool = True,
    dependency_packs: Mapping[str, LoadedPack] | None = None,
) -> LoadedPack:
    root = root.resolve()
    resolved_overrides = (
        {Path(p).resolve(): data for p, data in overrides.items()}
        if overrides
        else {}
    )
    manifest_path = root / "pack.yaml"
    manifest, manifest_bytes = _read_manifest(
        root, resolved_overrides, build_sources=build_sources
    )
    pack = LoadedPack(name=manifest.name, root=root, manifest=manifest)
    deps = dependency_packs or {}

    hasher = hashlib.sha256()
    hasher.update(manifest_bytes)

    pass1_files: list[tuple[Path, bool, bytes]] = []
    pass2_files: list[tuple[Path, bool, bytes]] = []
    for path in sorted(root.rglob("*.yaml")):
        if path == manifest_path:
            continue
        resolved = path.resolve()
        is_overridden = resolved in resolved_overrides
        content = resolved_overrides[resolved] if is_overridden else path.read_bytes()
        hasher.update(content)
        if _peek_format(content) == "rulekit/templates@1":
            pass1_files.append((path, is_overridden, content))
        else:
            pass2_files.append((path, is_overridden, content))

    # Pass 1: shared template libraries (acyclic, self-contained)
    for path, is_overridden, content in pass1_files:
        resolved = path.resolve()
        doc, index, raw, _ = _document(
            path,
            content,
            build_sources=build_sources,
            use_cache=not is_overridden,
        )
        if not isinstance(doc, TemplatesDoc):
            raise PackError(f"{path}: expected rulekit/templates@1 document")
        pack.templates[resolved] = doc
        pack.template_hashes[resolved] = hashlib.sha256(content).hexdigest()
        if build_sources:
            pack.template_raws[resolved] = raw
        pack.source_index.merge(index)

    # Pass 2: rules, lexicon, categories, and all remaining documents
    external_import_hashes: set[tuple[str, str]] = set()
    for path, is_overridden, content in pass2_files:
        resolved = path.resolve()
        doc, index, _raw, ext_hashes = _document(
            path,
            content,
            build_sources=build_sources,
            use_cache=not is_overridden,
            pack=pack,
            dependency_packs=deps,
        )
        external_import_hashes.update(ext_hashes)
        pack.source_index.merge(index)

        if isinstance(doc, TemplatesDoc):
            # Fallback if format: was not matched by _peek_format
            pack.templates[resolved] = doc
            pack.template_hashes[resolved] = hashlib.sha256(content).hexdigest()
        elif isinstance(doc, LexiconDoc):
            for word, entry in doc.entries.items():
                if word in pack.lexicon:
                    raise PackError(
                        f"{path}: duplicate lexicon entry {word!r} "
                        f"(also in {pack.lexicon_sources[word]})"
                    )
                pack.lexicon[word] = entry
                pack.lexicon_sources[word] = path
        elif isinstance(doc, CategoriesDoc):
            pack.categories.append(doc)
        elif isinstance(doc, NumbersDoc):
            pack.numbers.append(doc)
        elif isinstance(doc, ObligationsDoc):
            pack.obligations.append(doc)
        elif isinstance(doc, RulesDoc):
            pack.rules.append(doc)
            pack.rule_doc_paths.append(resolved)
        elif isinstance(doc, SynthDoc):
            pack.synth.append(doc)
        elif isinstance(doc, RequirementsDoc):
            pack.requirements.append(doc)
        elif isinstance(doc, GuardsDoc):
            pack.guards.append(doc)
        elif isinstance(doc, ConversionsDoc):
            pack.conversions.append(doc)
        elif isinstance(doc, NotationDoc):
            pack.notation.append(doc)
        elif isinstance(doc, GeometryDoc):
            pack.geometry.append(doc)
        elif isinstance(doc, FormulasDoc):
            pack.formulas.append(doc)
        elif isinstance(doc, CalendarDoc):
            pack.calendar.append(doc)
        elif isinstance(doc, ElementsDoc):
            pack.elements.append(doc)
        elif isinstance(doc, ContractionsDoc):
            pack.contractions.append(doc)
        elif isinstance(doc, AffineConversionsDoc):
            pack.affine.append(doc)
        elif isinstance(doc, QuarantineDoc):
            pack.quarantine.append(doc)
        elif isinstance(doc, ReferenceDoc):
            pack.reference.append(doc)

    for ext_path, ext_hash in sorted(external_import_hashes):
        hasher.update(f"ext-template:{ext_path}:{ext_hash}\n".encode("utf-8"))

    pack.fingerprint = hasher.hexdigest()
    return pack


def _call_pack_loader(load, root: Path, dep_map: dict[str, LoadedPack]) -> LoadedPack:
    try:
        sig = inspect.signature(load)
        if "dependency_packs" in sig.parameters or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        ):
            return load(root, dependency_packs=dep_map)
    except (TypeError, ValueError):
        pass
    return load(root)


def load_packs(roots: list[Path], *, loader=None) -> list[LoadedPack]:
    """Load explicit packs and their sibling-declared dependencies in topological order.

    A manifest names dependencies by pack name. Repository packs live as
    sibling directories, so callers should not have to reproduce the complete
    transitive order in every project and test fixture. Explicit roots still
    win when a dependency is supplied from another location (for example a
    project-local pack); unresolved names are looked up beside the requiring
    pack. Cycles, missing packs, and two roots claiming one name fail closed.
    """

    load = loader or load_pack
    explicit_manifests: list[tuple[Path, PackDoc]] = []
    available: dict[str, tuple[Path, PackDoc]] = {}
    for root in roots:
        resolved = root.resolve()
        manifest, _ = _read_manifest(resolved)
        prior = available.get(manifest.name)
        if prior is not None and prior[0] != resolved:
            raise PackError(
                f"pack name {manifest.name!r} resolves to both {prior[0]} "
                f"and {resolved}"
            )
        available[manifest.name] = (resolved, manifest)
        explicit_manifests.append((resolved, manifest))

    ordered_specs: list[tuple[Path, PackDoc]] = []
    visited: dict[str, Path] = {}
    visiting: list[str] = []

    def visit(pack_root: Path, manifest: PackDoc) -> None:
        prior = visited.get(manifest.name)
        if prior is not None:
            if prior != pack_root:
                raise PackError(
                    f"pack name {manifest.name!r} resolves to both {prior} "
                    f"and {pack_root}"
                )
            return
        if manifest.name in visiting:
            cycle = " -> ".join((*visiting, manifest.name))
            raise PackError(f"pack dependency cycle: {cycle}")

        visiting.append(manifest.name)
        for required_name in manifest.requires:
            req_entry = available.get(required_name)
            if req_entry is None:
                required_root = (pack_root.parent / required_name).resolve()
                if not (required_root / "pack.yaml").exists():
                    raise PackError(
                        f"pack {manifest.name!r} requires {required_name!r}, "
                        f"but {required_root} is not a pack"
                    )
                req_manifest, _ = _read_manifest(required_root)
                if req_manifest.name != required_name:
                    raise PackError(
                        f"pack {manifest.name!r} requires {required_name!r}, but "
                        f"{required_root} declares name {req_manifest.name!r}"
                    )
                req_entry = (required_root, req_manifest)
                available[required_name] = req_entry
            visit(req_entry[0], req_entry[1])
        visiting.pop()
        visited[manifest.name] = pack_root
        ordered_specs.append((pack_root, manifest))

    for pack_root, manifest in explicit_manifests:
        visit(pack_root, manifest)

    loaded: dict[str, LoadedPack] = {}
    ordered: list[LoadedPack] = []
    for pack_root, manifest in ordered_specs:
        dep_map = {req: loaded[req] for req in manifest.requires}
        pack = _call_pack_loader(load, pack_root, dep_map)
        loaded[pack.name] = pack
        ordered.append(pack)
    return ordered
