"""Manifest-backed inputs for local integrity checks. No scoring or corpus downloads."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from stat import S_ISREG

from ..data.project import load_project_doc
from ..data.schemas import DatasetDef, ProjectionSplitDef

_PAIR = ("train", "test")
_INDIVIDUAL = ("asdiv", "svamp")
_PARAMETRIZED = ("mawps", "scibench", "difg")
# Exact pytest identities are also the skip policy. The manifests own paths and columns.
CHECKS = {
    **{f"tests/test_{name}_gate.py::test_dev_and_test_do_not_leak": {name: _PAIR}
       for name in _INDIVIDUAL},
    **{f"tests/test_new_corpus_gates.py::test_dev_and_test_do_not_leak[{name}]": {name: _PAIR}
       for name in _PARAMETRIZED},
    "tests/test_cogs_projection.py::test_materialized_cogs_firewall_and_gold_adapter":
        {"cogs": ("dev-train", "dev-holdout", "calibration")},
    "tests/test_pmb_projection.py::test_pmb_training_items_disable_the_legacy_bridge":
        {"pmb": ("train",)},
    "tests/test_no_corpus_strings_in_tests.py::test_no_new_corpus_sentence_appears_in_tests":
        {name: _PAIR for name in ("gsm8k", *_INDIVIDUAL, *_PARAMETRIZED, "folio")},
}


@dataclass(frozen=True)
class CorpusInput:
    project: str
    split: str
    path: Path
    spec: DatasetDef | ProjectionSplitDef

    @property
    def label(self):
        return f"{self.project}/{self.split}"


def declared_inputs(root: Path, requirements: dict[str, tuple[str, ...]]) -> tuple[CorpusInput, ...]:
    inputs = []
    for name, splits in requirements.items():
        project = root / "projects" / name
        doc = load_project_doc(project)
        data = project / "data"
        if data.is_symlink() and not data.is_dir():
            raise ValueError(f"Broken corpus directory link for {name}")
        if doc.name != name:
            raise ValueError(f"Unexpected project identity for {name}")
        if doc.projection:
            if doc.projection.adapter != name:
                raise ValueError(f"Unexpected projection adapter for {name}")
            declarations = doc.projection.splits
        else:
            declarations = doc.datasets[doc.primary_dataset]
        for split in splits:
            if split not in declarations:
                raise ValueError(f"Undeclared corpus input: {name}/{split}")
            spec = declarations[split]
            if isinstance(spec, ProjectionSplitDef) and spec.firewall != "inspectable":
                raise ValueError(f"Protected projection input: {name}/{split}")
            path = project / spec.parquet
            if not path.resolve().is_relative_to(data.resolve()):
                raise ValueError(f"Invalid corpus path for {name}/{split}")
            inputs.append(CorpusInput(name, split, path, spec))
    if not inputs or len({entry.path.resolve() for entry in inputs}) != len(inputs):
        raise ValueError("Expected distinct declared corpus inputs")
    return tuple(inputs)


def _validate_schema(entry: CorpusInput):
    import pyarrow as pa
    import pyarrow.parquet as pq

    with pq.ParquetFile(entry.path) as parquet:
        if not parquet.metadata.num_rows:
            raise ValueError(f"Empty corpus input: {entry.label}")
        schema = parquet.schema_arrow
    spec = entry.spec
    if isinstance(spec, DatasetDef):
        strings = [spec.question, spec.answer] + ([spec.group] if spec.group else [])
        flag = None
    else:
        strings = [spec.item_id, spec.text, spec.logical_form, spec.case]
        flag = spec.scored
    columns = strings + ([flag] if flag else [])
    if len(set(columns)) != len(columns):
        raise ValueError(f"Duplicate column roles for {entry.label}")
    for name in columns:
        index = schema.get_field_index(name)
        if index < 0:
            raise ValueError(f"Missing or ambiguous {name} column for {entry.label}")
        kind = schema.field(index).type
        if not (pa.types.is_boolean(kind) if name == flag
                else pa.types.is_string(kind) or pa.types.is_large_string(kind)):
            raise ValueError(f"Incompatible {name} column for {entry.label}")


def available(inputs: tuple[CorpusInput, ...]) -> bool:
    """Only a wholly absent set is skippable. Propagate permission and read failures."""
    if not inputs:
        raise ValueError("No declared inputs")
    missing = []
    for entry in inputs:
        try:
            mode = entry.path.lstat().st_mode
        except FileNotFoundError:
            missing.append(entry.label)
            continue
        if not S_ISREG(mode):
            raise ValueError(f"Expected regular file for {entry.label}")
    if missing and len(missing) == len(inputs):
        return False
    if missing:
        raise ValueError(f"Incomplete corpus inputs, missing {', '.join(missing)}")
    for entry in inputs:
        _validate_schema(entry)
    return True


def raw_questions(entry: CorpusInput):
    """Integrity checks only. Read every question, never the gold or scoring view."""
    import pyarrow.parquet as pq

    if not isinstance(entry.spec, DatasetDef):
        raise ValueError(f"Expected question dataset for {entry.label}")
    with pq.ParquetFile(entry.path) as parquet:
        for batch in parquet.iter_batches(columns=[entry.spec.question]):
            for question in batch.column(0).to_pylist():
                if not isinstance(question, str) or not question.strip():
                    raise ValueError(f"Invalid question in {entry.label}")
                yield question


def check_disjoint(inputs: tuple[CorpusInput, ...]):
    """Use the same question identity as the firewall, including unscorable rows."""
    from ..harness.firewall import item_id

    train, test = inputs
    if train.project != test.project or (train.split, test.split) != _PAIR:
        raise ValueError("Expected both splits of one project")
    train_ids, test_ids = ({item_id(q) for q in raw_questions(entry)} for entry in inputs)
    if not train_ids or not test_ids:
        raise ValueError(f"Empty split for {train.project}")
    overlap = len(train_ids & test_ids)
    if overlap:
        raise ValueError(f"DEV/TEST leak for {train.project}: {overlap} shared identities")


def absence_reason(labels):
    return "Declared corpus inputs absent: " + ", ".join(labels)
