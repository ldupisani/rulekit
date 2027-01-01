"""`periodic-depletion-remainder` — Periodic multi-species and multi-agent stock depletion."""

from __future__ import annotations

from . import ConsumerContext, consumer


@consumer("periodic-depletion-remainder", time_scoped=False, batch_kinds=(
    "periodic-species-loss",
    "depletion-agent-cohort",
    "per-agent-species-loss",
))
def periodic_depletion_remainder(ctx: ConsumerContext):
    from ..periodic_depletion import resolve_periodic_depletion_remainder

    return resolve_periodic_depletion_remainder(ctx)
