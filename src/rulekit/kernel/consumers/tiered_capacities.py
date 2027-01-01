"""Consumers for Phase 4 tiered capacities, guest supplies, workout sets, and fleets."""

from __future__ import annotations

from ..model import BatchEvidence
from ..tiered_capacities_fleets import (
    resolve_event_guest_supplies,
    resolve_ordinal_container_purchase_total,
    resolve_partitioned_container_total,
    resolve_sets_reps_total,
    resolve_superclass_container_fleet_total,
    resolve_tiered_cycle_resource,
)
from . import consumer
from .stated import decline


def _has_container_tier_evidence(store) -> bool:
    return any(
        b.kind in ("container-tier-fraction", "container-tier-count", "container-tier-rest")
        for b in store.by_kind(BatchEvidence)
    )


@consumer(
    "partitioned-container-total",
    applicable=_has_container_tier_evidence,
    batch_kinds=("container-tier-fraction", "container-tier-count", "container-tier-rest"),
)
def _partitioned_container_total(ctx):
    res = resolve_partitioned_container_total(ctx)
    return res if res is not None else decline("no partitioned container tiers found")


@consumer(
    "event-guest-supplies",
    batch_kinds=("event-guest-companion-fraction", "event-meal-courses", "event-supply-per-course"),
)
def _event_guest_supplies(ctx):
    return resolve_event_guest_supplies(ctx)


@consumer(
    "tiered-cycle-resource",
    batch_kinds=("tiered-cycle-rate", "tiered-cycle-demand", "conditional-extra-cycle", "conditional-cycle-trigger"),
)
def _tiered_cycle_resource(ctx):
    return resolve_tiered_cycle_resource(ctx)


@consumer(
    "sets-reps-total",
    batch_kinds=("planned-sets-reps", "set-rep-adjustment"),
)
def _sets_reps_total(ctx):
    return resolve_sets_reps_total(ctx)


@consumer(
    "superclass-container-fleet-total",
    batch_kinds=("container-fleet-contents",),
)
def _superclass_container_fleet_total(ctx):
    return resolve_superclass_container_fleet_total(ctx)


@consumer(
    "ordinal-container-purchase-total",
    batch_kinds=("ordinal-container-item-price", "uniform-buy-from-each-container"),
)
def _ordinal_container_purchase_total(ctx):
    return resolve_ordinal_container_purchase_total(ctx)
