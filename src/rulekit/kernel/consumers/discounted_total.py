"""Ordered discount and tax on a single price or per-item quote."""

from __future__ import annotations

from . import ConsumerContext, consumer


@consumer("discounted-total")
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
