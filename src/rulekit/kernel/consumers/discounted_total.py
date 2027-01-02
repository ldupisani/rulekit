"""Ordered discount and tax on a single price or per-item quote."""

from __future__ import annotations

from . import ConsumerContext, consumer
from ..totals import _purchase_total


@consumer("discounted-total", batch_kinds=(), fact_kinds=())
def discounted_total(ctx: ConsumerContext):
    from ..answer import Answer

    if ctx.reg.notation:
        from fractions import Fraction
        from ...numeric import ExactNumber
        from ..answer import AnswerProof, ProofStep, SemanticNode
        from ..calculations.accounts import adjustments

        try:
            base = Fraction(str(ctx.query["base"]))
            qty = Fraction(str(ctx.query.get("qty") or 1))
            if base < 0 or qty <= 0 or qty.denominator != 1:
                raise ValueError("a price requires a positive item count")
            rates = {
                key: Fraction(str(ctx.query[key]))
                for key in ("discount", "tax")
                if ctx.query.get(key) not in (None, "")
            }
            parts = adjustments(base * qty, rates)
        except (KeyError, ArithmeticError, ValueError) as exc:
            return Answer("decline", None, f"invalid adjustment ({exc})")
        proof = AnswerProof(
            SemanticNode("invoice", (("action", "total"),)),
            tuple(
                ProofStep("calculation/" + key, SemanticNode(key, (("value", str(value)),)))
                for key, value in parts.items()
            ),
        )
        return Answer(
            "number", ExactNumber(parts["total"]), "total after ordered adjustments", proof
        )

    def _opt(key):
        raw = ctx.query.get(key)
        if raw in (None, ""):
            return None
        return float(raw)

    try:
        total = float(ctx.query.get("base"))
        qty = _opt("qty")
        discount = _opt("discount")
        tax = _opt("tax")
    except (TypeError, ValueError):
        return Answer("decline", None, "discounted-total needs a numeric base")
    if qty is not None:
        total *= qty
    if discount is not None:
        if not 0.0 <= discount < 1.0:
            # a discount of 100% or more is not a price reduction, and a
            # negative one is a surcharge wearing the wrong word --
            # decline rather than return a zero or negative total
            return Answer("decline", None, f"{discount!r} is not a usable discount")
        total *= 1.0 - discount
    if tax is not None:
        if tax < 0.0:
            return Answer("decline", None, f"{tax!r} is not a usable tax rate")
        total *= 1.0 + tax
    return Answer(
        "number",
        total,
        f"discounted-total: base x qty={qty} discount={discount} tax={tax}",
    )


@consumer("discounted-item-cost", time_scoped=True, batch_kinds=(), fact_kinds=("Discount", "Price"))
def discounted_item_cost(ctx: ConsumerContext):
    """Apply a unique stated Discount to a unique quoted unit Price for an item."""
    from ..answer import Answer
    from ..evaluate import evaluate
    from ..model import Discount, Price
    from ..monetary import canonical_currency, price_in_currency, price_terms

    # Consume the presupposed discount-applied local clause on the ask.
    mod_clause = ctx.local("discount-applied", "policy")
    if mod_clause is None:
        return Answer("decline", None, "discounted-item-cost requires an explicit discount modifier")

    item = ctx.query["item"]
    qualifier = ctx.query.get("qualifier") or None
    if any(isinstance(f, Discount) for f in ctx.store.quarantined):
        return Answer("decline", None, "multiple conflicting discounts stated")
    discounts = list(ctx.store.by_kind(Discount))
    if len(discounts) != 1:
        return Answer("decline", None, f"expected 1 discount for {item!r}, found {len(discounts)}")
    discount = discounts[0]
    if discount.scope != "total":
        return Answer("decline", None, "discounted-item-cost applies only to whole-item discounts")

    quotes = [
        p for p in ctx.store.by_kind(Price)
        if not p.basis and p.item == item and (not qualifier or p.qualifier == qualifier)
    ]
    if not quotes:
        return Answer("decline", None, f"no price quote found for {item!r}")
    if len({price_terms(p, ctx.reg) for p in quotes}) != 1:
        return Answer("decline", None, f"conflicting price quotes for {item!r}")
    target_currency = canonical_currency(ctx.reg)
    base = price_in_currency(quotes[0], target_currency, ctx.reg, ctx.log)
    if base is None or base < 0:
        return Answer("decline", None, f"unresolvable base price for {item!r}")

    if discount.threshold is not None:
        margin = evaluate(
            f"{base} - {discount.threshold}", {}, ctx.log, source="discount-threshold",
        )
        qualifies = (margin > 0) if (discount.strict_threshold is not False) else (margin >= 0)
        if not qualifies:
            return Answer("decline", None, f"base price {base} does not meet discount threshold {discount.threshold}")

    if discount.percent:
        if not 0.0 <= discount.value < 1.0:
            return Answer("decline", None, f"unusable percent discount {discount.value!r}")
        total = evaluate(f"{base} * (1 - {discount.value})", {}, ctx.log, source="discounted-item-cost")
    else:
        total = evaluate(f"{base} - {discount.value}", {}, ctx.log, source="discounted-item-cost")
        if total < 0:
            return Answer("decline", None, "flat discount exceeds item price")

    ctx.log.consumed_quoted_price_keys.update(p.key() for p in quotes)
    ctx.log.consumed_currency_price_keys.update(p.key() for p in quotes)
    return Answer(
        "number", total,
        f"discounted price of {item!r}: base {base} with discount {discount.value}",
    )


@consumer("adjusted-purchase-total", time_scoped=True,
    batch_kinds=(),
    fact_kinds=(),
    selectors=(_purchase_total,),
)
def adjusted_purchase_total(ctx: ConsumerContext):
    """Total priced purchases for one buyer, applying a qualifying discount or rebate."""
    from ..answer import Answer
    from ..model import Quantity
    from ..totals import _purchase_total

    adj_clause = ctx.local("order-adjustment", "policy")
    require_discount = adj_clause is not None

    entity = ctx.query.get("entity") or None
    if not entity:
        buyers = {
            q.entity
            for q in ctx.store.by_kind(Quantity)
            if ctx.reg.word_in_category(q.verb, "purchase") and q.entity
        }
        if len(buyers) != 1:
            return Answer("decline", None, f"cannot uniquely identify buyer ({len(buyers)} candidates)")
        entity = next(iter(buyers))

    total = _purchase_total(
        ctx.store, ctx.reg, entity, ctx.log, require_discount=require_discount,
    )
    if total is None:
        return Answer(
            "decline", None,
            f"no qualifying priced-purchase total for {entity!r}",
        )
    return Answer(
        "number", total,
        f"adjusted purchase total for {entity!r}",
    )
