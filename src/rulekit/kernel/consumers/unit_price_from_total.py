"""`unit-price-from-total` — The unit price implied by a total.

Moved out of `answer.py` UNCHANGED. The only edits are `query`/`reg`/`store`/
`question`/`log`/`_match`/`ask` becoming `ctx.` lookups.

⚠ TIME-SCOPED: this consumer lived BELOW the temporal origo, so it has
always received the time-FILTERED store. It registers `time_scoped=True`
and is dispatched after the origo; without the flag it would silently
answer from unfiltered facts.
"""

from __future__ import annotations

from . import ConsumerContext, consumer


from ..totals import _unit_price_from_total


@consumer("unit-price-from-total", time_scoped=True,
    batch_kinds=(),
    fact_kinds=("PurchaseTotal", "QuantityEventContext"),
    selectors=(_unit_price_from_total,),
)
def unit_price_from_total(ctx: ConsumerContext):
    from ..answer import Answer
    from ..evaluate import evaluate
    from ..totals import _unit_price_from_total
    from ..model import PurchaseTotal

    if ctx.store.by_kind(PurchaseTotal):
        from ..purchase_totals import residual_purchase_unit_price
        return residual_purchase_unit_price(ctx)

    # "how much does/did each ITEM cost?" / "what is the cost of N
    # ITEM?" (mining candidate unit-price-from-total, re-cut of the
    # batch-47 review kill): the per-unit price is never stated —
    # `_unit_price_from_total` recovers it from a stated GRAND TOTAL
    # minus every other already-priced line item, divided by the
    # asked item's own purchased count (definitive-or-decline, the
    # increment-10 discipline traveling through `_purchase_total`
    # unchanged). The ask's own stated quantity (`qty_value`, when
    # present — "cost of N ITEM") multiplies the recovered unit price;
    # a bare "each ITEM" ask (no stated quantity) leaves it at 1.
    item = ctx.reg.plural_to_singular.get(ctx.query["item"], ctx.query["item"])
    from .purchase_evidence import quoted_cost, uniform_lot_price
    uniform = uniform_lot_price(ctx, item)
    if uniform is not None:
        return uniform
    direct = quoted_cost(ctx, item)
    if direct is not None:
        return direct
    resolved = _unit_price_from_total(ctx.store, ctx.reg, item, ctx.log)
    if resolved is None:
        return Answer(
            "decline", None,
            f"no resolvable grand-total residual for {item!r} — needs "
            "exactly one buyer, one owned grand total, and every "
            "other purchased item priced",
        )
    from ..answer import AnswerAssumption
    from ..model import Price, Quantity
    entity, unit_price, count = resolved
    lines = [q for q in ctx.store.by_kind(Quantity)
             if q.entity == entity and ctx.reg.word_in_category(q.verb, "purchase")]
    total = next(
        (q for q in ctx.store.by_kind(Quantity)
         if q.owner == entity and ctx.reg.word_in_category(q.measure, "currency")),
        None,
    )
    if total is None:
        total = next(
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == entity and q.owner is None
            and ctx.reg.word_in_category(q.measure, "currency")
            and ctx.reg.word_in_category(q.verb, "spend_verb")
        )
    if any(q.provenance.sentence > total.provenance.sentence or q.time != total.time
           or q.provenance.assumption for q in lines):
        return Answer("decline", None, "the grand total and purchases must share one account interval")
    prices = [p for p in ctx.store.by_kind(Price) if any(p.item == q.measure for q in lines)]
    sources = tuple(sorted({q.provenance.sentence for q in [*lines, *prices, total]}))
    assumptions = (AnswerAssumption("complete-purchase-list",
                                   "The listed purchases account for the whole stated cost.", sources),)
    if count > 1:
        assumptions += (AnswerAssumption("uniform-lot-price",
                                         f"All {count:g} units of {item} have the same price.", sources),)
    qty_raw = ctx.query.get("qty_value")
    if qty_raw is None:
        return Answer(
            "number", unit_price,
            f"{entity!r}'s grand total minus other priced purchases, "
            f"divided by {item!r}'s purchased count", assumptions=assumptions,
        )
    qty = evaluate(str(qty_raw), {}, ctx.log, source="unit-price-from-total-qty")
    total = evaluate(
        f"{qty} * {unit_price}", {}, ctx.log, source="unit-price-from-total"
    )
    return Answer(
        "number", total,
        f"{qty} * {unit_price} — question qty x recovered unit price "
        f"of {item!r}", assumptions=assumptions,
    )
