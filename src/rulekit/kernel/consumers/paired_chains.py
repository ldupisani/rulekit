"""Consumers for Phase 7 paired period totals, simultaneous ages, speed averages,
birth chains, gift accumulation, capacity fit ratios, duration adjustments,
and 3-variable affine linear systems.
"""

from __future__ import annotations

from ..model import BatchEvidence
from ..paired_chains_and_ratios import (
    resolve_capacity_fit_multiple,
    resolve_inverse_speed_pair_average,
    resolve_ordinal_birth_chain_age,
    resolve_paired_period_combined_total,
    resolve_simultaneous_future_age,
    resolve_three_var_affine_system,
    resolve_work_duration_after_changes,
)
from . import consumer


def _has_any(store, *kinds: str) -> bool:
    return any(b.kind in kinds for b in store.by_kind(BatchEvidence))


@consumer(
    "paired-period-combined-total",
    applicable=lambda store: _has_any(store, "period-paired-multiple", "period-paired-offset"),
    batch_kinds=("period-paired-multiple", "period-paired-offset"),
)
def _paired_period_combined_total(ctx):
    return resolve_paired_period_combined_total(ctx)


@consumer(
    "simultaneous-future-age",
    applicable=lambda store: _has_any(store, "simultaneous-age-chain"),
    batch_kinds=("simultaneous-age-chain", "future-age-anchor"),
)
def _simultaneous_future_age(ctx):
    return resolve_simultaneous_future_age(ctx)


@consumer(
    "inverse-speed-pair-average",
)
def _inverse_speed_pair_average(ctx):
    return resolve_inverse_speed_pair_average(ctx)


@consumer(
    "ordinal-birth-chain-age",
    batch_kinds=(
        "birth-chain-total",
        "birth-chain-anchor",
        "birth-chain-gap",
        "birth-chain-birthday-gap",
    ),
)
def _ordinal_birth_chain_age(ctx):
    return resolve_ordinal_birth_chain_age(ctx)


@consumer(
    "annual-gift-accumulation-helper",
    internal=True,
    batch_kinds=("annual-gift-schedule", "annual-gift-horizon", "end-of-period-multiple-gift"),
)
def _annual_gift_accumulation_helper(ctx):  # pragma: no cover - delegated from single-entity
    return None


@consumer(
    "capacity-fit-multiple",
    batch_kinds=("relative-full-capacity", "capacity-and-free-space"),
)
def _capacity_fit_multiple(ctx):
    return resolve_capacity_fit_multiple(ctx)


@consumer(
    "work-duration-after-changes",
    batch_kinds=("work-initial-duration", "work-duration-percent-change"),
)
def _work_duration_after_changes(ctx):
    return resolve_work_duration_after_changes(ctx)


@consumer(
    "three-var-affine-system",
    applicable=lambda store: _has_any(store, "three-var-affine-system"),
    batch_kinds=("three-var-affine-system",),
)
def _three_var_affine_system(ctx):
    return resolve_three_var_affine_system(ctx)
