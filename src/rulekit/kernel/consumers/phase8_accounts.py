"""Phase 8 consumers: simple-interest balance, max media items over days,
scaled work total cost, and zero-interest loan horizon payment difference.
"""

from __future__ import annotations

from ..model import BatchEvidence
from . import ConsumerContext, consumer


def _has_simple_interest(store) -> bool:
    return any(b.kind == "simple-interest-rate" for b in store.by_kind(BatchEvidence))


@consumer("simple-interest-balance", time_scoped=False, applicable=_has_simple_interest, batch_kinds=("account-balance-diff", "simple-interest-rate"))
def simple_interest_balance(ctx: ConsumerContext):
    from ..interest_durations_loans import resolve_simple_interest_balance

    return resolve_simple_interest_balance(ctx)


@consumer("max-items-over-days", time_scoped=False, batch_kinds=("media-item-duration", "day-activity-duration", "day-relative-item-count"))
def max_items_over_days(ctx: ConsumerContext):
    from ..interest_durations_loans import resolve_max_items_over_days

    return resolve_max_items_over_days(ctx)


@consumer("scaled-work-total-cost", time_scoped=False, batch_kinds=("scaled-work-duration", "prior-work-unit-cost", "scaled-work-unit-cost"))
def scaled_work_total_cost(ctx: ConsumerContext):
    from ..interest_durations_loans import resolve_scaled_work_total_cost

    return resolve_scaled_work_total_cost(ctx)


@consumer("loan-horizon-payment-diff", time_scoped=False, batch_kinds=("loan-principal", "loan-repayment-horizon"))
def loan_horizon_payment_diff(ctx: ConsumerContext):
    from ..interest_durations_loans import resolve_loan_horizon_payment_diff

    return resolve_loan_horizon_payment_diff(ctx)
