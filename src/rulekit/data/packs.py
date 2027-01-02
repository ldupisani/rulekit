"""Pack discovery and loading.

A pack is a directory containing pack.yaml plus any number of rulekit YAML
documents (any nesting). Every document self-identifies via its `format:`
key; the loader validates each against its pydantic model and returns a
LoadedPack. Duplicate lexicon keys *within one pack* are a load error —
the difg duplicate-key-shadowing bug class is unrepresentable.

Shared template libraries load before any documents that import them, and
`load_packs` loads packs in topological `requires:` order so `template_imports:`
are acyclic, fail-closed, cache-safe, and retain true per-node file provenance.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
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
    template_raws: dict[Path, dict | bytes] = field(default_factory=dict, compare=False, repr=False)
    overridden_templates: set[Path] = field(default_factory=set, compare=False, repr=False)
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

    def template_nodes(self, path: Path) -> dict:
        """Restore YAML positions only when a consumer needs a fresh source index."""
        raw = self.template_raws[path]
        if isinstance(raw, bytes):
            raw = parse_pack_yaml(raw.decode("utf-8"))
            self.template_raws[path] = raw
        return raw["templates"]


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


def load_pack_manifest(root: Path) -> PackDoc:
    """Read a pack's identity without loading documents that need its dependencies."""
    return _read_manifest(root)[0]


def _parse_document_bytes(path: Path, content: bytes, *, build_sources: bool) -> dict:
    raw = parse_pack_yaml(content.decode()) if build_sources else YAML(typ="safe").load(content.decode())
    if not isinstance(raw, dict):
        raise PackError(f"{path}: not a mapping document")
    return raw


@dataclass
class _PackFile:
    path: Path
    content: bytes
    content_hash: str
    raw: dict | None
    use_cache: bool
    cached: Any
    imports_hint: dict[str, str] | None = None

    @property
    def template_imports(self):
        if self.imports_hint is not None:
            return self.imports_hint
        if isinstance(self.raw, dict) and self.raw.get("format") == "rulekit/rules@1":
            return self.raw.get("template_imports")
        return None


def _pack_files(
    root: Path, overrides: dict[Path, bytes], hasher, *, build_sources: bool,
) -> Iterator[_PackFile]:
    """Use parsed YAML (or cached import metadata) to defer only importers without reparsing warm hits."""
    consumers = []
    for path in sorted(root.rglob("*.yaml")):
        if path == root / "pack.yaml":
            continue
        resolved = path.resolve()
        use_cache = resolved not in overrides
        content = path.read_bytes() if use_cache else overrides[resolved]
        hasher.update(content)
        content_hash = hashlib.sha256(content).hexdigest()
        cached = cache.get("yaml", (str(path), content_hash)) if use_cache else None
        imports_hint: dict[str, str] | None = None
        if isinstance(cached, dict) and isinstance(cached.get("template_imports"), dict):
            imports_hint = cached["template_imports"]
            raw: dict | None = None
            cached = None
        elif cached is not None:
            raw = cached[0]
            if not isinstance(raw, dict):
                raise PackError(f"{path}: not a mapping document")
        else:
            raw = _parse_document_bytes(path, content, build_sources=build_sources)
        item = _PackFile(path, content, content_hash, raw, use_cache, cached, imports_hint)
        if item.template_imports:
            consumers.append(item)
        else:
            yield item
    yield from consumers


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
) -> tuple[
    dict[str, RuleTemplate],
    dict[str, tuple[LoadedPack, Path, str]],
    tuple[tuple[str, str, str], ...],
    list[tuple[str, str]],
    bool,
]:
    """Resolve `template_imports` on a RulesDoc against pass-1 same-pack & required-pack libraries."""
    if not isinstance(raw_imports, dict) or not raw_imports:
        return {}, {}, (), [], False

    imported_models: dict[str, RuleTemplate] = {}
    imported_sources: dict[str, tuple[LoadedPack, Path, str]] = {}
    import_fingerprints: list[tuple[str, str, str]] = []
    external_hashes: list[tuple[str, str]] = []
    has_overridden_import = False

    for alias, spec in raw_imports.items():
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
        if target in owner_pack.overridden_templates:
            has_overridden_import = True
        for tname, tmodel in tdoc.templates.items():
            full_key = f"{alias}/{tname}"
            imported_models[full_key] = tmodel
            imported_sources[full_key] = (owner_pack, target, tname)
        # Cached source rows contain absolute paths. Public fingerprints
        # identify the library by its portable, pack-qualified name instead.
        import_fingerprints.append((alias, str(target), thash))
        if is_external:
            library = f"{owner_pack.name}:{target.relative_to(base_root).as_posix()}"
            external_hashes.append((library, thash))

    return imported_models, imported_sources, tuple(import_fingerprints), external_hashes, has_overridden_import


def _document(
    item: _PackFile,
    *,
    build_sources: bool,
    pack: LoadedPack,
    dependency_packs: Mapping[str, LoadedPack],
) -> tuple[Any, SourceIndex, list[tuple[str, str]]]:
    path, raw, cached = item.path, item.raw, item.cached
    base_key: tuple = (str(path), item.content_hash)
    key: tuple = base_key
    resolved_models: dict[str, RuleTemplate] = {}
    resolved_sources: dict[str, tuple[LoadedPack, Path, str]] = {}
    external_hashes: list[tuple[str, str]] = []
    has_overridden_import = False
    if item.template_imports:
        (
            resolved_models,
            resolved_sources,
            import_fingerprints,
            external_hashes,
            has_overridden_import,
        ) = _resolve_template_imports(
            item.template_imports, doc_path=path, pack=pack, dependency_packs=dependency_packs,
        )
        # Expansions and source rows are specific to the resolved libraries.
        key = (*base_key, import_fingerprints)
        cached = cache.get("yaml", key) if (item.use_cache and not has_overridden_import) else None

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
        if raw is None:
            raw = _parse_document_bytes(path, item.content, build_sources=build_sources)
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
                imported_template_sources={
                    ref: (target, resolved_models[ref], owner.template_nodes(target), name)
                    for ref, (owner, target, name) in resolved_sources.items()
                },
            )
            can_cache = item.use_cache and not has_overridden_import
            if can_cache and cache.enabled() and _json_keys(raw) and _json_keys(expanded):
                cache.put("yaml", key, (raw, expanded, _source_rows(index, path)))
                if isinstance(doc, RulesDoc) and doc.template_imports:
                    cache.put("yaml", base_key, {"template_imports": dict(doc.template_imports)})
        else:
            index = SourceIndex()
    return doc, index, external_hashes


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
    manifest, manifest_bytes = _read_manifest(
        root, resolved_overrides, build_sources=build_sources
    )
    pack = LoadedPack(name=manifest.name, root=root, manifest=manifest)
    deps = dependency_packs or {}

    hasher = hashlib.sha256()
    hasher.update(manifest_bytes)

    rules_by_path: dict[Path, RulesDoc] = {}
    external_import_hashes: set[tuple[str, str]] = set()
    for item in _pack_files(root, resolved_overrides, hasher, build_sources=build_sources):
        path = item.path
        doc, index, ext_hashes = _document(
            item, build_sources=build_sources, pack=pack, dependency_packs=deps,
        )
        external_import_hashes.update(ext_hashes)
        pack.source_index.merge(index)

        if isinstance(doc, TemplatesDoc):
            resolved = path.resolve()
            pack.templates[resolved] = doc
            pack.template_hashes[resolved] = item.content_hash
            if not item.use_cache:
                pack.overridden_templates.add(resolved)
            # Cached JSON lacks YAML positions. Keep the original bytes for
            # lazy source indexing, including when the library is unsaved.
            pack.template_raws[resolved] = (
                item.raw if build_sources and item.cached is None and item.raw is not None else item.content
            )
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
            rules_by_path[path] = doc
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

    # Deferring imports must never change runtime rule order or file ownership.
    for path, doc in sorted(rules_by_path.items()):
        pack.rules.append(doc)
        pack.rule_doc_paths.append(path.resolve())

    for ext_path, ext_hash in sorted(external_import_hashes):
        hasher.update(f"ext-template:{ext_path}:{ext_hash}\n".encode("utf-8"))

    pack.fingerprint = hasher.hexdigest()
    return pack


def _call_pack_loader(load, root: Path, dep_map: dict[str, LoadedPack]) -> LoadedPack:
    try:
        sig = inspect.signature(load)
    except (TypeError, ValueError):
        return load(root)
    if "dependency_packs" in sig.parameters or any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
    ):
        return load(root, dependency_packs=dep_map)
    return load(root)


def load_packs(
    roots: list[Path], *, loader=None, overrides: dict[Path, bytes] | None = None,
) -> list[LoadedPack]:
    """Load explicit packs and their sibling-declared dependencies in topological order.

    A manifest names dependencies by pack name. Repository packs live as
    sibling directories, so callers should not have to reproduce the complete
    transitive order in every project and test fixture. Explicit roots still
    win when a dependency is supplied from another location (for example a
    project-local pack); unresolved names are looked up beside the requiring
    pack. Cycles, missing packs, and two roots claiming one name fail closed.
    Unsaved documents participate in both dependency resolution and loading.
    Only unedited packs are eligible for reuse via the supplied loader.
    """

    load = loader or load_pack
    edits = {p.resolve(): data for p, data in (overrides or {}).items()}
    explicit_manifests: list[tuple[Path, PackDoc]] = []
    available: dict[str, tuple[Path, PackDoc]] = {}
    for root in roots:
        resolved = root.resolve()
        manifest, _ = _read_manifest(resolved, edits)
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
                req_manifest, _ = _read_manifest(required_root, edits)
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
        pack_edits = {p: data for p, data in edits.items() if p.is_relative_to(pack_root)}
        if pack_edits:
            pack = load_pack(pack_root, overrides=pack_edits, dependency_packs=dep_map)
        else:
            pack = _call_pack_loader(load, pack_root, dep_map)
        loaded[pack.name] = pack
        ordered.append(pack)
    return ordered
