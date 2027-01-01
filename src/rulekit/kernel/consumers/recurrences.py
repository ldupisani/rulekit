"""Consumers for Phase 5 recurrences, sequences, averages, and backward reconstructions."""

from __future__ import annotations

from ..recurrences_and_reconstructions import (
    resolve_backward_surface_initial_stock,
    resolve_extrapolated_sequence_total,
    resolve_geometric_deposit_first_term,
    resolve_initial_population_from_rates,
    resolve_ordinal_container_average,
    resolve_ordinal_object_age_recurrence,
    resolve_two_period_percent_total,
)
from . import consumer


@consumer(
    "initial-population-from-rates",
    batch_kinds=("population-rate-delta", "population-after-duration"),
)
def _initial_population_from_rates(ctx):
    return resolve_initial_population_from_rates(ctx)


@consumer(
    "geometric-deposit-first-term",
    batch_kinds=("accumulated-container-total", "geometric-deposit-schedule"),
)
def _geometric_deposit_first_term(ctx):
    return resolve_geometric_deposit_first_term(ctx)


@consumer(
    "ordinal-object-age-recurrence",
    batch_kinds=("ordinal-object-age", "ordinal-age-growth-fraction"),
)
def _ordinal_object_age_recurrence(ctx):
    return resolve_ordinal_object_age_recurrence(ctx)


@consumer(
    "ordinal-container-average",
    batch_kinds=("ordinal-container-count",),
)
def _ordinal_container_average(ctx):
    return resolve_ordinal_container_average(ctx)


@consumer(
    "extrapolated-sequence-total",
    batch_kinds=("sequence-saving-context", "monthly-sequence-term", "sequence-continuation-clause"),
)
def _extrapolated_sequence_total(ctx):
    return resolve_extrapolated_sequence_total(ctx)


@consumer(
    "two-period-percent-total",
    batch_kinds=("relative-period-percent-change",),
)
def _two_period_percent_total(ctx):
    return resolve_two_period_percent_total(ctx)


@consumer(
    "backward-surface-initial-stock",
    batch_kinds=("backward-fraction-plus-offset-take", "backward-remaining-take"),
)
def _backward_surface_initial_stock(ctx):
    return resolve_backward_surface_initial_stock(ctx)
