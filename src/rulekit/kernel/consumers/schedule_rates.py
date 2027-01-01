"""Consumers for Phase 6 schedules, multi-stage rates, speed/frequency, and consumption."""

from __future__ import annotations

from ..model import BatchEvidence
from ..schedules_and_rates import (
    resolve_additional_fuel_needed,
    resolve_constant_speed_distance,
    resolve_containers_needed_for_duration,
    resolve_device_setting_event_total,
    resolve_periodic_activity_duration_rate,
    resolve_periodic_service_bill,
    resolve_remaining_stock_production_count,
    resolve_required_daily_hours_under_schedule,
    resolve_required_remaining_rate,
    resolve_weekly_venue_duration,
)
from . import consumer


def _has_kind(store, kind: str) -> bool:
    return any(b.kind == kind for b in store.by_kind(BatchEvidence))


@consumer(
    "periodic-activity-duration-rate",
    applicable=lambda store: _has_kind(store, "periodic-session-schedule"),
    batch_kinds=("periodic-session-schedule",),
)
def _periodic_activity_duration_rate(ctx):
    return resolve_periodic_activity_duration_rate(ctx)


@consumer(
    "required-daily-hours-under-schedule",
    batch_kinds=("participant-current-age", "mastery-duration-goal", "target-age-deadline"),
)
def _required_daily_hours_under_schedule(ctx):
    return resolve_required_daily_hours_under_schedule(ctx)


@consumer(
    "required-remaining-rate",
    batch_kinds=(
        "quota-target-in-duration",
        "partial-progress-count",
        "quota-target-obligation",
        "progress-with-remaining-duration",
    ),
)
def _required_remaining_rate(ctx):
    return resolve_required_remaining_rate(ctx)


@consumer(
    "additional-fuel-needed",
    batch_kinds=("vehicle-fuel-rate", "vehicle-fuel-stock"),
)
def _additional_fuel_needed(ctx):
    return resolve_additional_fuel_needed(ctx)


@consumer(
    "constant-speed-distance",
    batch_kinds=("speed-capability",),
)
def _constant_speed_distance(ctx):
    return resolve_constant_speed_distance(ctx)


@consumer(
    "weekly-venue-duration",
    applicable=lambda store: _has_kind(store, "venue-visit-frequency"),
    batch_kinds=("venue-visit-frequency", "session-day-duration", "session-day-fractional-addon"),
)
def _weekly_venue_duration(ctx):
    return resolve_weekly_venue_duration(ctx)


@consumer(
    "remaining-stock-production-count",
    batch_kinds=(
        "production-time-budget",
        "production-ingredient-stock",
        "unit-production-duration",
        "elapsed-budget-confirmation",
    ),
)
def _remaining_stock_production_count(ctx):
    return resolve_remaining_stock_production_count(ctx)


@consumer(
    "periodic-service-bill",
    batch_kinds=("unit-service-charge-rate", "unit-call-duration", "periodic-customer-count"),
)
def _periodic_service_bill(ctx):
    return resolve_periodic_service_bill(ctx)


@consumer(
    "device-setting-event-total",
    applicable=lambda store: _has_kind(store, "setting-event-rate"),
    batch_kinds=("setting-event-rate", "setting-rate-delta", "device-usage-at-setting"),
)
def _device_setting_event_total(ctx):
    return resolve_device_setting_event_total(ctx)


@consumer(
    "containers-needed-for-duration",
    batch_kinds=("multi-occasion-dose", "daily-whole-dose", "package-count-per-container"),
)
def _containers_needed_for_duration(ctx):
    return resolve_containers_needed_for_duration(ctx)
