"""Project loading: a project = packs + datasets/suite + config."""

from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
from pathlib import Path

from ruamel.yaml import YAML

from .. import cache
from .packs import LoadedPack, load_pack, load_packs
from .registry import Registry, compile_registry
from .schemas import ProjectDoc
from .sources import SourceIndex, merge_pack_sources

_yaml = YAML(typ="rt")


@dataclass
class Project:
    root: Path
    doc: ProjectDoc
    packs: list[LoadedPack]
    registry: Registry
    source_index: SourceIndex

    def suite_items(self) -> list[dict]:
        if not self.doc.suite:
            return []
        suite = self.doc.suite
        items = []
        for filename in [suite] if isinstance(suite, str) else suite:
            with (self.root / filename).open() as fh:
                items.extend(_yaml.load(fh)["items"])
        seen: set[str] = set()
        for i, item in enumerate(items):
            item.setdefault("id", f"item-{i:03d}")
            if item["id"] in seen:
                raise ValueError(f"duplicate suite item id {item['id']!r}")
            seen.add(item["id"])
        return list(items)

    @property
    def snapshots_dir(self) -> Path:
        return self.root / "snapshots"

    def dataset_items(self, slice_name: str, *, spend_test_look: bool = False) -> list[dict]:
        """Bench items for a dataset slice (dev|dev-train|dev-holdout|test).
        The md5 split and slice semantics live in harness.firewall."""
        from ..harness.firewall import ALL_SLICES, INSPECTABLE_SLICES, load_dataset, slice_items

        if not self.doc.datasets:
            raise ValueError("project has no datasets")
        if slice_name not in ALL_SLICES:
            raise ValueError(f"unknown slice {slice_name!r} (one of {ALL_SLICES})")
        inspectable = slice_name in INSPECTABLE_SLICES
        if not inspectable and not spend_test_look:
            raise ValueError("TEST requires an authorized aggregate look")
        splits = self.doc.datasets[self.doc.primary_dataset]
        split = splits["train" if inspectable else "test"]
        rows = load_dataset(
            self.root / split.parquet, split.question, split.answer,
            gold=split.gold, group_col=split.group,
        )
        train, test = (rows, []) if inspectable else ([], rows)
        return [
            {"id": i.id, "text": i.text, "expect": i.expect}
            for i in slice_items(train, test, slice_name)
        ]

    def projection_items(self, slice_name: str, *, spend_test_look: bool = False):
        """Load one declared sentence→logical-form projection slice."""
        from ..harness.projection import load_projection_items

        projection = self.doc.projection
        if projection is None:
            raise ValueError("project has no projection corpus")
        split = projection.splits.get(slice_name)
        if split is None:
            choices = ", ".join(sorted(projection.splits))
            raise ValueError(
                f"unknown projection slice {slice_name!r} (one of {choices})"
            )
        if not self.projection_slice_inspectable(slice_name) and not spend_test_look:
            raise ValueError(f"{slice_name} requires an authorized aggregate look")
        return load_projection_items(
            self.root,
            split,
            projection.adapter,
            legacy_bridge=projection.legacy_bridge,
        )

    def projection_slice_inspectable(self, slice_name: str) -> bool:
        projection = self.doc.projection
        if projection is None or slice_name not in projection.splits:
            return False
        return projection.splits[slice_name].firewall == "inspectable"


def _resolve_pack_path(name: str, project_root: Path) -> Path:
    if name.startswith("./") or name.startswith("../"):
        return (project_root / name).resolve()
    # search upward from the project for a repo-level packs/ directory
    for base in (project_root, *project_root.parents):
        candidate = base / "packs" / name
        if (candidate / "pack.yaml").exists():
            return candidate
    raise FileNotFoundError(f"pack {name!r} not found from {project_root}")


def project_pack_paths(root: Path, doc: ProjectDoc) -> list[Path]:
    """Resolve only explicit roots so manifest edits can add or remove dependencies."""
    return [_resolve_pack_path(name, root) for name in doc.packs]


def load_project_doc(root: Path) -> ProjectDoc:
    """Validate the manifest without compiling its rule packs."""
    with (root / "project.yaml").open() as fh:
        return ProjectDoc.model_validate(_yaml.load(fh))


class ValidationSession:
    """Share only read-only packs within one fixed validation run."""

    def __init__(self):
        self.packs = {}
        self.registries = {}

    def _load(self, path, *, dependency_packs=None):
        # Explicit project roots can bind the same import to different libraries.
        # Their locations matter for source links even when their bytes match.
        dependencies = tuple(
            (name, pack.root, pack.fingerprint)
            for name, pack in sorted((dependency_packs or {}).items())
        )
        key = (path, dependencies)
        if key not in self.packs:
            self.packs[key] = load_pack(path, dependency_packs=dependency_packs)
        return self.packs[key]

    def project(self, root):
        return load_project(root, session=self)


_READING_POLICIES = ("bare_plural_reading", "retention_reading", "collection_reading", "purchase_reading", "assumption_reading")


def compile_project_registry(doc: ProjectDoc, packs: list[LoadedPack]) -> Registry:
    """Keep the pack compilation immutable and include project policy in review identity."""
    registry = compile_registry(packs)
    for field in _READING_POLICIES:
        policy = getattr(doc, field)
        if policy != getattr(registry, field):
            key_text = f"{registry.fingerprint}|{field}={policy}"
            registry = replace(registry, **{field: policy},
                               fingerprint=hashlib.sha256(key_text.encode()).hexdigest())
    return registry


def load_project(root: Path | str, *, session: ValidationSession | None = None) -> Project:
    root = Path(root).resolve()
    doc = load_project_doc(root)
    pack_paths = project_pack_paths(root, doc)
    packs = load_packs(pack_paths, loader=session._load if session else None)
    key = (tuple(pack.root for pack in packs), *(getattr(doc, field) for field in _READING_POLICIES))
    if session and key in session.registries:
        registry = session.registries[key]
    else:
        registry = compile_project_registry(doc, packs)
        if session:
            session.registries[key] = registry
        if cache.enabled():
            # Only disk-loaded registries have this attribute. In-memory
            # counterfactuals made with dataclasses.replace never inherit it.
            registry.__dict__["_disk_revision"] = registry.fingerprint
    return Project(
        root=root,
        doc=doc,
        packs=packs,
        registry=registry,
        source_index=merge_pack_sources(packs),
    )
