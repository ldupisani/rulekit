"""Consumers for Phase 8 coin comparative chains, cut-length remainders,
and multi-piece production profit.
"""

from __future__ import annotations

from ..coins_cuts_and_profit import (
    resolve_cut_length_remainder,
    resolve_piece_production_profit,
)
from ..model import BatchEvidence
from . import consumer


def _has_any(store, *kinds: str) -> bool:
    return any(b.kind in kinds for b in store.by_kind(BatchEvidence))


@consumer(
    "coin-chain-monetary-helper",
    internal=True,
    batch_kinds=("coin-count-offset",),
)
def _coin_chain_monetary_helper(ctx):  # pragma: no cover - delegated from single-entity
    return None


@consumer(
    "cut-length-remainder",
    applicable=lambda store: _has_any(store, "cut-length-into-sections"),
    batch_kinds=("cut-length-into-sections", "sequential-fraction-removal"),
)
def _cut_length_remainder(ctx):
    return resolve_cut_length_remainder(ctx)


@consumer(
    "piece-production-profit",
    batch_kinds=("piece-unit-price", "whole-has-pieces", "timed-production-output", "unit-creation-cost"),
)
def _piece_production_profit(ctx):
    return resolve_piece_production_profit(ctx)
