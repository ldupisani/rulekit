"""Ordered entity payments projections on the filtered quantity store."""

from __future__ import annotations

from ....kernel.answer import Answer
from ....kernel.consumers import ConsumerContext, dispatch_consumer
from ....kernel.evaluate import evaluate
from ....kernel.facts import FactStore
from ....kernel.model import BatchEvidence, Quantity


def purchase_profit(ctx: ConsumerContext, entity):
    from ....kernel.temporal import logic_perspective, perspectives_match

    profit_rows = [
        r for r in ctx.store.by_kind(BatchEvidence)
        if r.kind == "buy-sell-profit" and r.entity == entity
        and perspectives_match(ctx.query.get("evidence_temporal_perspective"),
                               logic_perspective(r.provenance.temporal_perspective, ctx.reg), ctx.reg)
    ]
    if len(profit_rows) != 1 or len(ctx.store.by_kind(BatchEvidence)) != 1:
        return Answer("decline", None, "profit ask requires one buy-sell transaction for the entity")
    row = profit_rows[0]
    val = evaluate(f"{row.value}", {}, ctx.log, source="buy-sell-profit")
    ctx.log.consumed_batch_keys.add(row.key())
    return Answer("number", val, f"net profit on {row.container!r} for {entity!r}")


def flat_pay_adjustment(ctx: ConsumerContext, entity: str, measure: str, ask_verb: str):
    """Apply a single signed fixed-amount pay adjustment to a unique base wage."""
    from ....kernel.answer import Answer
    from ....kernel.evaluate import evaluate
    from ....kernel.model import BatchEvidence, Quantity, Rate

    batches = list(ctx.store.by_kind(BatchEvidence))
    if not batches or not all(b.kind == "flat-pay-adjustment" for b in batches):
        return None
    if ctx.store.by_kind(Rate):
        return None
    if not ctx.reg.word_in_category(ask_verb, "wage_verb"):
        return Answer("decline", None, "pay adjustment requires a wage inquiry")
    if measure != "currency" and not ctx.reg.word_in_category(measure, "currency"):
        return Answer("decline", None, "pay adjustment requires a currency measure")
    matching = [b for b in batches if b.entity == entity]
    if len(matching) != 1 or len(matching) != len(batches):
        return Answer("decline", None, f"pay adjustment does not uniquely match {entity!r}")
    adj = matching[0]
    if adj.sign not in (1, -1) or adj.value <= 0:
        return Answer("decline", None, "pay adjustment requires a signed positive amount")
    if measure != "currency" and adj.measure and adj.measure != measure:
        return Answer("decline", None, "pay adjustment currency does not match asked currency")
    entity_qs = [q for q in ctx.store.by_kind(Quantity) if q.entity == entity]
    bases = [
        q for q in entity_qs
        if ctx.reg.word_in_category(q.verb, "wage_verb")
        and ctx.reg.word_in_category(q.measure, "currency")
        and ctx.log.narrative_position(q) < ctx.log.narrative_position(adj)
    ]
    if len(bases) != 1 or len(entity_qs) != 1:
        return Answer("decline", None, f"pay adjustment needs one base earning for {entity!r}")
    base = bases[0]
    if adj.measure and base.measure != adj.measure:
        return Answer("decline", None, "base earning and pay adjustment use different currencies")
    from ....kernel.temporal import PAST, PRESENT, factual_perspective, finite_source_agrees

    aux = ctx.match.slots.get("aux")
    if (base.period_unit or not aux or factual_perspective(aux.surface, ctx.reg) != PRESENT
            or not finite_source_agrees(ctx, base, PRESENT)
            or not finite_source_agrees(ctx, adj, PAST)):
        return Answer("decline", None, f"pay adjustment needs one base earning for {entity!r}")
    op = "+" if adj.sign > 0 else "-"
    net = evaluate(f"{base.value} {op} {adj.value}", {}, ctx.log, source="flat-pay-adjustment")
    if net < 0:
        return Answer("decline", None, "pay adjustment would make earnings negative")
    ctx.log.consumed_batch_keys.add(adj.key())
    return Answer(
        "number", net,
        f"base {base.value} {op} {adj.value} ({adj.marker}) for {entity!r}",
    )


def pay_adjustment(ctx: ConsumerContext, entity, measure, batches):
    if all(r.kind == "flat-pay-adjustment" for r in batches):
        adjusted = flat_pay_adjustment(
            ctx, entity, measure, ctx.query.get("verb", ""),
        )
        if adjusted is not None:
            return adjusted
    return None


def price_adjustment(ctx: ConsumerContext, entity, measure, batches):
    if (all(r.kind == "flat-surcharge" for r in batches)
            and ctx.reg.word_in_category(ctx.query.get("verb", ""), "possession_state")
            and (measure == "currency" or ctx.reg.word_in_category(measure, "currency"))):
        from dataclasses import replace

        singular_m = ctx.reg.plural_to_singular.get(measure, measure)
        opening_rows = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == entity and q.is_state
            and (singular_m == "currency" or q.measure == singular_m)
            and ctx.reg.word_in_category(q.measure, "currency")
        ]
        if (opening_rows
                and all(
                    r.entity_ref == ctx.query_reference()
                    and not r.provenance.modal
                    and not r.provenance.assumption
                    and r.measure == opening_rows[0].measure
                    and ctx.reg.word_in_category(r.verb, "payment_verb")
                    and r.provenance.sentence > opening_rows[0].provenance.sentence
                    for r in batches
                )):
            remaining = [
                f for f in ctx.store.facts
                if not (isinstance(f, BatchEvidence) and f.kind == "flat-surcharge")
            ]
            converted = [
                Quantity(
                    provenance=r.provenance,
                    entity=entity,
                    measure=r.measure,
                    value=r.value,
                    verb=r.verb,
                    occurrence=-(idx + 1),
                    entity_ref=r.entity_ref,
                )
                for idx, r in enumerate(batches)
            ]
            result = dispatch_consumer("single-entity", replace(ctx, store=FactStore(facts=[*remaining, *converted])))
            if result.committed:
                ctx.log.consumed_batch_keys.update(r.key() for r in batches)
            return result
    # Received flat rebates/vouchers against an opening currency balance when
    # no priced item is present ("Tom had 100 dollars. Tom received a 20 dollar rebate.")
    if (all(r.kind == "flat-coupon" for r in batches)
            and ctx.reg.word_in_category(ctx.query.get("verb", ""), "possession_state")
            and (measure == "currency" or ctx.reg.word_in_category(measure, "currency"))):
        from dataclasses import replace

        from ....kernel.model import Price

        singular_m = ctx.reg.plural_to_singular.get(measure, measure)
        opening_rows = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == entity and q.is_state
            and (singular_m == "currency" or q.measure == singular_m)
            and ctx.reg.word_in_category(q.measure, "currency")
        ]
        if (not ctx.store.by_kind(Price)
                and opening_rows
                and all(
                    r.entity_ref == ctx.query_reference()
                    and not r.container
                    and not r.provenance.modal
                    and not r.provenance.assumption
                    and r.measure == opening_rows[0].measure
                    and ctx.reg.word_in_category(r.verb, "pay_adjustment_receipt_verb")
                    and r.provenance.sentence > opening_rows[0].provenance.sentence
                    for r in batches
                )):
            remaining = [
                f for f in ctx.store.facts
                if not (isinstance(f, BatchEvidence) and f.kind == "flat-coupon")
            ]
            converted = [
                Quantity(
                    provenance=r.provenance,
                    entity=entity,
                    measure=r.measure,
                    value=r.value,
                    verb=r.verb,
                    occurrence=-(idx + 1),
                    entity_ref=r.entity_ref,
                )
                for idx, r in enumerate(batches)
            ]
            result = dispatch_consumer("single-entity", replace(ctx, store=FactStore(facts=[*remaining, *converted])))
            if result.committed:
                ctx.log.consumed_batch_keys.update(r.key() for r in batches)
            return result
    return None


def payment_with_charge(ctx: ConsumerContext, entity, measure):
    charges = [b for b in ctx.store.by_kind(BatchEvidence)
               if b.kind in ("flat-tip", "flat-surcharge") and b.entity_ref == ctx.query_reference()]
    if (charges and ctx.reg.word_in_category(ctx.query.get("verb", ""), "spend_verb")
            and (measure == "currency" or ctx.reg.word_in_category(measure, "currency"))):
        from ....kernel.model import Expenditure
        from ....kernel.temporal import finite_source_agrees

        # Only sum independently stated payments by this payer. An offer
        # cannot supply a missing expenditure, even at a unique price.
        paid = [e for e in ctx.store.by_kind(Expenditure) if e.entity == entity]
        aux = ctx.match.slots.get("aux")
        if (len(charges) == len(paid) == 1 and aux
                and any(ctx.reg.unit_in_category(u, "group_total_marker") for u in ctx.question.units)
                and paid[0].complete and paid[0].value is not None and paid[0].basis in ("payment", "purchase")
                and paid[0].measure == charges[0].measure and measure in ("currency", paid[0].measure)
                and all(finite_source_agrees(ctx, row, aux.surface) for row in (*paid, *charges))
                and not any(q.entity == entity and q.provenance.sentence != paid[0].provenance.sentence
                            and ctx.reg.word_in_category(q.verb, "spend_verb")
                            for q in ctx.store.by_kind(Quantity))):
            ctx.log.consumed_expenditure_keys.add(paid[0].key())
            ctx.log.consumed_batch_keys.add(charges[0].key())
            total = evaluate(f"{paid[0].value} + {charges[0].value}", {}, ctx.log, source="paid-plus-charge")
            return Answer("number", total, f"payment plus stated charge for {entity!r}")
    return None
