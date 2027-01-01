"""`money-left` — How much money is left after purchases.

Reconcile purchased lots and settlements before computing a balance.

⚠ TIME-SCOPED: this consumer lived BELOW the temporal origo, so it has
always received the time-FILTERED store. It registers `time_scoped=True`
and is dispatched after the origo; without the flag it would silently
answer from unfiltered facts.
"""

from __future__ import annotations

from . import ConsumerContext, consumer


@consumer(
    "money-left",
    time_scoped=True,
    batch_kinds=(
        "sequential-spend-fraction",
        "sequential-remainder-fraction",
        "cash-gift-received",
        "itemized-cash-spend-line",
        "debt-payment-relative",
        "denominated-cash-component",
    ),
)
def money_left(ctx: ConsumerContext):
    from ..answer import Answer
    from ..evaluate import evaluate
    from ..model import Quantity
    from ..measures import _check_req_unit, _resolve_measure
    from ..totals import _entity_total, _purchase_total

    # A priced line and a payment can describe the same transaction.
    # Keep their evidence but count settlement only once.
    entity = ctx.query["entity"]
    from ..account_totals import AccountTotal, has_resource_account, resolve_account
    if has_resource_account(ctx.store):
        result = resolve_account(ctx)
        if not isinstance(result, AccountTotal):
            return result
        requested = ctx.query.get("req_unit")
        if requested and ctx.reg.plural_to_singular.get(requested, requested) != result.opening.measure:
            return Answer("decline", None, "the requested currency differs from the resource account")
        return Answer("number", result.value,
                      f"{result.value:g} {result.opening.measure} remains in the "
                      f"{result.opening.qualifier + ' ' if result.opening.qualifier else ''}"
                      f"{result.opening.account}; this is not a total cash holding")
    measure = ctx.query.get("measure", "currency")
    singular = _resolve_measure(measure, ctx.store, ctx.reg, journal=ctx.log.journal, entity=entity)
    if singular is None:
        return Answer("decline", None,
                      f"measure {measure!r} is ambiguous across the facts")
    req_unit = ctx.query.get("req_unit")
    if not _check_req_unit(req_unit, singular, ctx.store, ctx.reg, journal=ctx.log.journal):
        return Answer(
            "decline", None,
            f"asked unit {req_unit!r} does not match resolved measure {singular!r}",
        )
    from ..collection_and_day_accounts import resolve_sequential_spend_remainder
    seq_rem = resolve_sequential_spend_remainder(ctx, entity, singular)
    if seq_rem is not None:
        return seq_rem
    from ..sequential_cash_accounts import resolve_phase2_cash_left
    p2_left = resolve_phase2_cash_left(ctx, entity, singular)
    if p2_left is not None:
        return p2_left
    from ..denominated_cash_accounts import resolve_denominated_cash_left
    denom_left = resolve_denominated_cash_left(ctx, entity, singular)
    if denom_left is not None:
        return denom_left
    from ..settlement import funded_purchases, settlement_view, settlement_proof
    view = settlement_view(ctx)
    if isinstance(view, Answer):
        return view
    store, settled = view
    base = _entity_total(store, ctx.reg, entity, singular, ctx.log)
    if base is None:
        return Answer(
            "decline", None, f"no resolvable {singular!r} total for {entity!r}"
        )
    from ..purchase_totals import has_relative_purchase_prices, relative_purchase_total
    if has_relative_purchase_prices(ctx.store):
        return relative_purchase_total(ctx, opening=(base, singular))
    buys_exist = any(
        q.entity == entity and ctx.reg.word_in_category(q.verb, "purchase")
        for q in ctx.store.by_kind(Quantity)
    )
    spend = _purchase_total(ctx.store, ctx.reg, entity, ctx.log, currency=singular)
    if spend is None:
        if buys_exist:
            return Answer(
                "decline", None,
                f"{entity!r}'s purchases don't all resolve to a safe "
                "total (unpriced item or a cost-split predicate)",
            )
        spend = 0.0
    if buys_exist and not funded_purchases(ctx, store, singular):
        return Answer("decline", None, "available funds do not establish the balance at purchase time")
    remaining = evaluate(f"{base} - {spend}", {}, ctx.log, source="money-left")
    if remaining < 0:
        return Answer(
            "decline", None,
            f"{entity!r}'s purchases ({spend}) exceed the money total "
            f"({base}) — remaining money is negative",
        )
    reason = f"{base} (money fold) minus {spend} spent on priced purchases"
    proof = settlement_proof(ctx, remaining, settled, reason) if settled else None
    return Answer("number", remaining, reason, proof=proof)
