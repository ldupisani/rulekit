"""`reverse-partition-removal` — Invert equal-partition removal + scaling pipeline."""

from __future__ import annotations

from . import ConsumerContext, consumer


@consumer("reverse-partition-removal", time_scoped=False, batch_kinds=(
    "partition-combined-pool",
    "partition-division",
    "partition-unknown-removal",
    "partition-scale-target",
))
def reverse_partition_removal(ctx: ConsumerContext):
    from ..linear_equations import resolve_reverse_partition_removal

    return resolve_reverse_partition_removal(ctx)
