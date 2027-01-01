"""Consumers for Phase 2 sequential cash balances, earnings target shortfalls,
multi-account fractional balances, and fee liability shortfalls.
"""

from __future__ import annotations

from . import ConsumerContext, consumer
from ..sequential_cash_accounts import (
    resolve_earnings_target_shortfall,
    resolve_multi_account_balance,
    resolve_sequential_cash_balance,
)


@consumer("sequential-cash-balance")
def sequential_cash_balance(ctx: ConsumerContext):
    return resolve_sequential_cash_balance(ctx)


@consumer("earnings-target-shortfall")
def earnings_target_shortfall(ctx: ConsumerContext):
    return resolve_earnings_target_shortfall(ctx)


@consumer("multi-account-balance")
def multi_account_balance(ctx: ConsumerContext):
    return resolve_multi_account_balance(ctx)
