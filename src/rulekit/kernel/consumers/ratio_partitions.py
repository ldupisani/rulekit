"""Consumers for Phase 3 ratio, percentage, complement, and labeled-group partitions."""

from __future__ import annotations

from ..model import BatchEvidence
from ..ratio_and_class_partitions import (
    resolve_cohort_class_count,
    resolve_complement_class_count,
    resolve_labeled_group_count,
    resolve_ratio_subgroup_share,
)
from . import consumer


def _has_labeled_group_evidence(store) -> bool:
    return any(
        b.kind in ("labeled-group-cohort", "labeled-group-percent", "labeled-group-offset", "labeled-group-rest")
        for b in store.by_kind(BatchEvidence)
    )


@consumer(
    "complement-class-count",
    batch_kinds=("fleet-count", "fleet-unit-capacity", "cohort-subset-count", "cohort-total-count"),
)
def _complement_class_count(ctx):
    return resolve_complement_class_count(ctx)


@consumer(
    "cohort-class-count",
    batch_kinds=("cohort-fraction-share", "cohort-total-count"),
)
def _cohort_class_count(ctx):
    return resolve_cohort_class_count(ctx)


@consumer(
    "ratio-subgroup-share",
    batch_kinds=("ratio-part", "cohort-total-count", "subgroup-shared-pool"),
)
def _ratio_subgroup_share(ctx):
    return resolve_ratio_subgroup_share(ctx)


@consumer(
    "labeled-group-count",
    applicable=_has_labeled_group_evidence,
    batch_kinds=("labeled-group-cohort", "labeled-group-percent", "labeled-group-offset", "labeled-group-rest"),
)
def _labeled_group_count(ctx):
    return resolve_labeled_group_count(ctx)
