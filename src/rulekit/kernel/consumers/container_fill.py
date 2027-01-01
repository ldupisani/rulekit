"""`container-fill-requirement` — Total items required to fill initial + identical containers."""

from __future__ import annotations

from . import ConsumerContext, consumer


@consumer("container-fill-requirement", time_scoped=False, batch_kinds=(
    "container-capacity-lot",
    "container-additional-lot",
))
def container_fill_requirement(ctx: ConsumerContext):
    from ..transfers_and_fills import resolve_container_fill_requirement

    return resolve_container_fill_requirement(ctx)
