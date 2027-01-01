"""Consumers for Phase 1 denominated cash, subset residual pricing, equal-spend
balances, change-implied consumption rates, and conditional tender change.
"""

from __future__ import annotations

from . import ConsumerContext, consumer
from ..denominated_cash_accounts import (
    resolve_cash_change_consumption_rate,
    resolve_remaining_subset_unit_price,
    resolve_service_and_purchase_change,
)


@consumer("remaining-subset-unit-price")
def remaining_subset_unit_price(ctx: ConsumerContext):
    return resolve_remaining_subset_unit_price(ctx)


@consumer("cash-change-consumption-rate")
def cash_change_consumption_rate(ctx: ConsumerContext):
    return resolve_cash_change_consumption_rate(ctx)


@consumer("service-and-purchase-change")
def service_and_purchase_change(ctx: ConsumerContext):
    return resolve_service_and_purchase_change(ctx)
