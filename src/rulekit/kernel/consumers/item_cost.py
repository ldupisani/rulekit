"""`item-cost` — The cost of one item from a stated price.

⚠ TIME-SCOPED: this consumer lived BELOW the temporal origo, so it has
always received the time-FILTERED store. It registers `time_scoped=True`
and is dispatched after the origo; without the flag it would silently
answer from unfiltered facts.
"""

from __future__ import annotations

from . import ConsumerContext, consumer
from ..pricing import resolve_unit_quotes, consume_unit_quotes


@consumer("item-cost", time_scoped=True)
def item_cost(ctx: ConsumerContext):
    from ..answer import Answer
    from ..evaluate import evaluate
    from ..learn import _lemma
    from ..model import BatchEvidence, Price, Quantity

    item = ctx.reg.plural_to_singular.get(ctx.query["item"], ctx.query["item"])
    prices = [p for p in ctx.store.by_kind(Price) if p.item == item]
    price = resolve_unit_quotes(prices, ctx.reg, ctx.log)
    if price is None:
        return Answer(
            "decline", None,
            f"{len(prices)} price facts known for {item!r} — an "
            "item-cost ask needs exactly one",
        )
    # Optional entity scoping for possessed valuation asks ("How much are Tom's
    # coins worth?"). Require an actual held quantity for that entity rather
    # than falling back to a bare unit quote.
    owner_entity = ctx.query.get("entity")
    if owner_entity:
        owner_qs = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == owner_entity and q.measure == item
        ]
        if len(owner_qs) != 1:
            return Answer(
                "decline", None,
                f"possessed item valuation needs one holding of {item!r} for {owner_entity!r}",
            )
        consume_unit_quotes(prices, ctx.log)
        total = evaluate(
            f"{owner_qs[0].value} * {price.value}", {}, ctx.log, source="item-valuation"
        )
        return Answer(
            "number", total,
            f"{owner_qs[0].value} * {price.value} — valuation of {owner_entity!r}'s {item!r}",
        )
    # Optional percentage sales tax ("A coat costs 50 dollars. The tax is 10
    # percent. How much does the coat cost in total?").
    tax_rows = [b for b in ctx.store.by_kind(BatchEvidence) if b.kind == "stated-tax-rate"]
    if ctx.query.get("include_tax") == "true":
        if len(tax_rows) != 1 or not (0 <= tax_rows[0].value <= 1):
            return Answer(
                "decline", None,
                "taxed item total requires one valid percentage tax rate",
            )
        tax = tax_rows[0]
        base = evaluate(str(price.value), {}, ctx.log, source="item-cost")
        total = evaluate(f"{base} + {base} * {tax.value}", {}, ctx.log, source="item-cost-with-tax")
        consume_unit_quotes(prices, ctx.log)
        ctx.log.consumed_batch_keys.add(tax.key())
        return Answer(
            "number", total,
            f"price {price.value} plus {tax.value * 100:g}% tax on {item!r}",
        )
    # An indefinite singular requests the unit quote, even when a purchased
    # lot is present. The definite form can still refer to the stated lot.
    noun = ctx.match.slots.get("item") if ctx.match else None
    unit_request = noun is not None and noun.features.get("number") == "singular" and any(
        u.span[1] + 1 == noun.span[0] and ctx.reg.word_in_category(_lemma(u), "indefinite_article")
        for u in ctx.question.units
    )
    quantities = [] if unit_request else [q for q in ctx.store.by_kind(Quantity) if q.measure == item]
    if not quantities:
        bare = evaluate(str(price.value), {}, ctx.log, source="item-cost")
        consume_unit_quotes(prices, ctx.log)
        return Answer(
            "number", bare, f"bare unit price of {item!r}"
        )
    if len(quantities) > 1:
        return Answer(
            "decline", None,
            f"{len(quantities)} quantities of {item!r} known — an "
            "item-cost ask needs exactly one to total",
        )
    qty = quantities[0]
    consume_unit_quotes(prices, ctx.log)
    total = evaluate(
        f"{qty.value} * {price.value}", {}, ctx.log, source="item-cost"
    )
    return Answer(
        "number", total,
        f"{qty.value} * {price.value} — qty x unit price of {item!r}",
    )
