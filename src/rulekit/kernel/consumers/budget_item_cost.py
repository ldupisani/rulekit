"""A scoped purchase cost, or one unstated cost in a closed account."""

from . import ConsumerContext, consumer


def _measured_payment(ctx, item, *, rate=False):
    """Require an actual monetary transfer. Orders never establish payment."""
    from .stated import decline, unscoped
    from ..composition_evidence import closed_evidence
    from ..evidence_selection import Selection
    from ..evaluate import evaluate
    from ..model import BatchEvidence, Expenditure, Quantity
    from ..purchase_expenses import explicit_payment_event
    from ..temporal import PAST, logic_perspective, supported_by_auxiliary

    q = ctx.query
    expenses = tuple(ctx.store.by_kind(Expenditure))
    batches = list(ctx.store.by_kind(BatchEvidence))
    quotes = [r for r in batches if r.kind == "measured-item-amount"]
    paid = [r for r in batches if r.kind == "measured-payment-rate"]
    if not rate and not (len(expenses) == 1 and expenses[0].basis == "payment"
                         and (quotes or (expenses[0].lot_measure and ctx.reg.word_in_category(
                             expenses[0].lot_measure, "resource_measure_unit")))):
        return None
    if unscoped(ctx) or len(quotes) > 1 or len(paid) + len(expenses) != 1 or q.get("qualifier"):
        return decline("one unadjusted payment must identify this material")
    aux = ctx.match.slots.get("aux")
    if not aux or not ctx.reg.unit_in_category(aux, "past_factual_auxiliary"):
        return decline("the payment must be a completed event")
    covered = {}
    if paid:
        row, = paid
        if (not rate or row.verb != q["verb"] or not supported_by_auxiliary(row, aux.surface, ctx.reg)
                or row.container != item or row.entity_ref != ctx.query_reference()):
            return decline("the paid rate must name the requested material and payer")
        unit = row.marker
        sources = (row,)
        operands = [(row, [row.value])]
    else:
        row, = expenses
        amounts = list(ctx.store.by_kind(Quantity))
        if (len(amounts) != 1 or row.item != item or row.qualifier or row.basis != "payment"
                or amounts[0].entity_ref != ctx.query_reference() or row.value is None or row.value < 0
                or rate and (not row.lot_measure or row.verb != q["verb"])
                or not ctx.reg.word_in_category(item, "material_resource")
                or row.lot_measure and (not ctx.reg.word_in_category(row.lot_measure, "resource_measure_unit")
                                        or not row.lot_quantity or row.lot_quantity <= 0)):
            return decline("a payment total needs its own measured quantity and payer")
        index = row.provenance.sentence
        reading = ctx.premises[index]
        event = explicit_payment_event(reading, row, amounts[0], ctx.reg, for_classification=True)
        if (not event or logic_perspective(event[1], ctx.reg) != PAST
                or amounts[0].provenance.sentence != index or row.provenance.modal):
            return decline("the amount and material must belong to one completed payment")
        # explicit_payment_event verified the entire uncovered payment clause.
        from ..source_coverage import uncovered_units
        covered[index] = tuple(u.uid for u in uncovered_units(reading))
        unit = row.lot_measure
        sources = (row, amounts[0])
        operands = [(row, [row.value, row.lot_quantity] if unit else [row.value])]
    for quote in quotes:
        if (quote.container != item or quote.entity_ref != ctx.query_reference()
                or quote.attribute != row.measure or quote.provenance.sentence >= row.provenance.sentence
                or unit and quote.measure != unit):
            return decline("an order cannot establish a different payment")
        operands.append((quote, [quote.value, quote.per_member]))
    if (rate and unit != q["unit"] or not closed_evidence(ctx, [*sources, *quotes], operands, covered=covered)):
        return decline("the paid material, units and component amounts must agree")
    value = row.value
    if expenses:
        ctx.log.consumed_expenditure_keys.add(row.key())
        if rate:
            value = evaluate("amount / quantity", dict(amount=row.value, quantity=row.lot_quantity),
                             ctx.log, source="measured-payment-rate")
    return Selection(row, sources, tuple(quotes)).project(
        ctx, "measured-payment-rate" if rate else "item-payment", value,
        "Payment per measured unit" if rate else "Amount actually paid for the material",
        unit=f"{row.measure}/{unit}" if rate else row.measure)


@consumer("paid-material-rate")
def paid_material_rate(ctx):
    return _measured_payment(ctx, ctx.query["item"], rate=True)


def _explicit_payment(ctx, item):
    """An observed whole-item cost is independent of unrelated purchases."""
    from .stated import decline, select, stated, unscoped
    from ..account_totals import AccountTotal, has_resource_account, resolve_account
    from ..model import Discount, Expenditure, Quantity, ResourceAccountingIssue
    from ..reference_identity import constrains

    measured = _measured_payment(ctx, item)
    if measured is not None:
        return measured
    rows = [e for e in ctx.store.by_kind(Expenditure)
            if e.entity == ctx.query["entity"] and e.item == item
            and e.qualifier == ctx.query.get("qualifier", "")]
    payments = [e for e in rows if e.basis == "payment"]
    if payments and not has_resource_account(ctx.store):
        from ..answer import Answer
        from ..purchase_expenses import explicit_payment_event
        from ..settlement import settlement_view
        row = select(ctx, payments, "item-payment")
        if not row or unscoped(ctx) or ctx.store.by_kind(Discount) or ctx.store.by_kind(ResourceAccountingIssue):
            return decline("the payment needs one actual unadjusted occurrence")
        reading = ctx.premises[row.provenance.sentence]
        observations = [q for q in ctx.store.by_kind(Quantity)
                        if q.provenance.sentence == row.provenance.sentence
                        and constrains(ctx.query_reference(), q.entity_ref)
                        and explicit_payment_event(reading, row, q, ctx.reg)]
        if len(observations) != 1:
            return decline("the amount and item need the same stated payment")
        view = settlement_view(ctx)
        if isinstance(view, Answer):
            return view
        _, settled = view
        charges = [cost for _, payment, cost in settled if payment == row]
        if len(rows) != 1 + len(charges):
            return decline("a competing charge has not been reconciled with the payment")
        ctx.log.consumed_expenditure_keys.add(row.key())
        return stated(ctx, row, row.value, "item-payment", unit=row.measure,
                      supporting=(*observations, *charges))
    if not rows or any(e.value is None and e.unit_price is None for e in rows):
        return None
    row = select(ctx, rows, "item-payment")
    if (not row or unscoped(ctx) or not row.complete or not row.measure
            or row.basis != "purchase" or (row.value is not None and row.value < 0)
            or ctx.store.by_kind(Discount) or ctx.store.by_kind(ResourceAccountingIssue)):
        return decline("the payment needs a unique, unadjusted purchase in scope")
    # A listing or another buyer's price cannot establish this payment.
    purchases = [q for q in ctx.store.by_kind(Quantity)
                 if q.entity == row.entity and q.measure == item
                 and (q.measure_qualifier or "") == row.qualifier
                 and ctx.reg.word_in_category(q.verb, "purchase")]
    if (len(purchases) != 1 or purchases[0].provenance.sentence != row.provenance.sentence
            or not constrains(ctx.query_reference(), purchases[0].entity_ref)):
        return decline("the item must identify one purchase by the buyer")
    from ..model import Predication
    if any(p.subject == row.entity and ctx.reg.word_in_category(p.verb, "divide")
           for p in ctx.store.by_kind(Predication)):
        return decline("the purchaser may have shared this cost")
    if has_resource_account(ctx.store):
        account = resolve_account(ctx)
        if not isinstance(account, AccountTotal):
            return account
        if not any(e.key() == row.key() for e in account.expenses):
            return decline("the selected purchase is outside the budget interval")
    if row.unit_price is not None:
        from ..answer import Answer, AnswerProof, ProofStep, SemanticNode
        from ..pricing import resolve_expenditure_prices
        if row.quantity != purchases[0].value or row.lot_measure:
            return decline("the purchased quantity must count the priced units")
        resolved, error = resolve_expenditure_prices([row], ctx.log)
        if error:
            return decline(error)
        value = resolved[0].value
        node = SemanticNode("item-payment", (("entity", row.entity), ("item", item),
                                             ("value", value), ("unit", row.measure)))
        detail = "Multiply the selected purchase count by its stated unit price."
        ctx.log.consumed_expenditure_keys.add(row.key())
        return Answer("number", value, detail, AnswerProof(node, (
            ProofStep("inference/priced-purchase", node, (row, purchases[0]), detail),
        )))
    ctx.log.consumed_expenditure_keys.add(row.key())
    return stated(ctx, row, row.value, "item-payment", unit=row.measure)


def _selected_payments(ctx, items):
    """Every requested member must have its own evidenced cost in one currency."""
    from ..answer import Answer, AnswerProof, ProofStep, SemanticNode
    from ..resource_equations import resource_residual
    from .stated import decline

    parts = [_explicit_payment(ctx, item) for item in items]
    if not all(part and part.committed and part.proof for part in parts):
        return decline("each target needs a unique recorded payment")
    steps = tuple(step for part in parts for step in part.proof.steps)
    units = {dict(step.conclusion.fields)["unit"] for step in steps}
    if len(units) != 1:
        return decline("the selected payments use different currencies")
    total = resource_residual([part.value for part in parts], [], ctx.log, source="selected-payments")
    result = SemanticNode("payment-total", (("value", total), ("unit", units.pop())))
    detail = "Sum the explicit payments for the requested items"
    target = SemanticNode("selected-payments", (("entity", ctx.query["entity"]),)
                          + tuple((f"item_{i}", item) for i, item in enumerate(items, 1)))
    return Answer("number", total, detail, AnswerProof(target, (
        *steps, ProofStep("inference/sum-selected-payments", result, (), detail),
    )))


def _account_for_other_items(ctx, items, answer):
    """Keep the disjoint priced lines visible without adding them to the sum."""
    from dataclasses import replace
    from ..answer import ProofStep
    from ..model import Expenditure
    from ..resource_accounting import purchase_collection_contains

    if not answer.committed or not answer.proof:
        return answer
    excluded = tuple(e for e in ctx.store.by_kind(Expenditure)
                     if e.entity == ctx.query["entity"] and e.item and e.item not in items
                     and e.basis == "purchase" and e.complete and e.measure
                     and e.key() not in ctx.log.consumed_expenditure_keys
                     and ((e.value is not None and e.value >= 0 and not e.cost_reference
                           and e.unit_price is None and not e.lot_measure)
                          or (e.unit_price is not None and e.quantity is not None
                              and e.unit_price >= 0 and e.quantity >= 0))
                     and not e.provenance.assumption and not e.provenance.modal
                     and all(not purchase_collection_contains(item, e.item, ctx.reg)
                             and not ctx.reg.category_term_contains(item, e.item)
                             for item in items))
    if not excluded:
        return answer
    ctx.log.excluded_expenditure_keys.update(e.key() for e in excluded)
    step = ProofStep("scope/other-purchased-items", answer.proof.query, excluded,
                     "These separately priced items fall outside the requested selection.")
    return replace(answer, proof=replace(answer.proof, steps=(*answer.proof.steps, step)))


@consumer("budget-item-cost", batch_kinds=(
    "basket-item-price", "basket-item-ratio", "basket-item-sum-fraction",
))
def budget_item_cost(ctx: ConsumerContext):
    from ..account_totals import AccountTotal, resolve_account
    from ..answer import Answer

    item = ctx.query["item"]
    if isinstance(item, list):
        return _account_for_other_items(ctx, item, _selected_payments(ctx, item))
    target = ctx.query_reference("item")
    if target and (not target.resolved or target.label
                   or target.owner and target.owner != ctx.query_reference()):
        return Answer("decline", None, "the payment target has an unverified owner or label")
    # Unrestricted expense headings require the whole relevant ledger.
    # An exact payment for one such label cannot bypass classification.
    if (ctx.reg.word_in_category(item, "spending_purpose") and not ctx.query.get("qualifier")
            and not (target and target.owner) and not ctx.match.slots.get("focus")):
        return Answer("decline", None, "a spending heading requires purpose-scoped accounting")
    direct = _explicit_payment(ctx, item)
    if direct is not None:
        return _account_for_other_items(ctx, [item], direct)
    from ..account_totals import has_resource_account
    from ..purchase_totals import has_relative_purchase_prices, relative_purchase_total
    if (not has_resource_account(ctx.store) and has_relative_purchase_prices(ctx.store)
            and ctx.reg.word_in_category(item, "purchase_collection_noun")):
        return relative_purchase_total(ctx, collection=item)
    # Standalone item price with a single percentage discount ("A jacket costs
    # 50 dollars. Tom got a 20 percent discount. How much did Tom pay for the
    # jacket?"). Fires only when no resource account, quantities, or rival
    # prices/discounts exist.
    if not has_resource_account(ctx.store):
        from ..evaluate import evaluate
        from ..model import BatchEvidence, Discount, Expenditure, Price, Quantity
        from ..pricing import consume_unit_quotes, resolve_unit_quotes

        # A supplier's reduced quote is not evidence of a buyer or a payment.
        # Application must name both the holder and the single priced item.
        from ..monetary import canonical_currency
        from ..temporal import PAST, PRESENT, factual_perspective, finite_source_agrees

        item_s = ctx.reg.plural_to_singular.get(item, item)
        coupons = [
            b for b in ctx.store.by_kind(BatchEvidence)
            if b.kind == "flat-coupon"
            and b.entity_ref == ctx.query_reference()
            and (
                (b.container == item_s and ctx.reg.word_in_category(b.verb, "coupon_redemption"))
                or (
                    b.container == ""
                    and (
                        ctx.reg.word_in_category(b.verb, "coupon_redemption")
                        or ctx.reg.word_in_category(b.verb, "coupon_receipt_verb")
                    )
                )
            )
        ]
        if len(coupons) == 1 and not ctx.store.by_kind(Discount):
            coupon = coupons[0]
            all_prices = list(ctx.store.by_kind(Price))
            prices = [p for p in all_prices if p.item == item_s and not p.qualifier]
            aux = ctx.match.slots.get("aux")
            is_receipt = ctx.reg.word_in_category(coupon.verb, "coupon_receipt_verb")
            scope_ok = (
                aux is not None
                and not coupon.provenance.modal
                and (
                    factual_perspective(aux.surface, ctx.reg) in (PRESENT, PAST)
                    if is_receipt
                    else finite_source_agrees(ctx, coupon, aux.surface)
                )
            )
            target_unique = coupon.container == item_s or len(all_prices) == 1
            if (len(prices) == 1 and target_unique and scope_ok
                    and not ctx.query.get("qualifier")
                    and not any(b.kind == "verbal-item-discount" and b.container == item_s
                                for b in ctx.store.by_kind(BatchEvidence))
                    and not any(q.measure == item_s for q in ctx.store.by_kind(Quantity))
                    and not ctx.store.by_kind(Expenditure)):
                price = resolve_unit_quotes(prices, ctx.reg, ctx.log)
                if (price and (price.measure or canonical_currency(ctx.reg)) == coupon.measure
                        and 0 < coupon.value <= price.value):
                    net = evaluate(f"{price.value} - {coupon.value}", {}, ctx.log, source="coupon-item-price")
                    consume_unit_quotes(prices, ctx.log)
                    ctx.log.consumed_batch_keys.add(coupon.key())
                    return Answer("number", net,
                                  f"price {price.value} minus {coupon.value} coupon applied to {item_s!r}")

        discounts = list(ctx.store.by_kind(Discount))
        if (
            len(discounts) == 1
            and discounts[0].percent
            and 0 <= discounts[0].value <= 1
            and not any(isinstance(f, Discount) for f in ctx.store.quarantined)
            and not ctx.store.by_kind(Quantity)
            and not ctx.store.by_kind(Expenditure)
        ):
            item_s = ctx.reg.plural_to_singular.get(item, item)
            prices = [p for p in ctx.store.by_kind(Price) if p.item == item_s]
            price = resolve_unit_quotes(prices, ctx.reg, ctx.log)
            if price is not None and len(prices) == len(ctx.store.by_kind(Price)):
                discounted = evaluate(
                    f"{price.value} * (1 - {discounts[0].value})",
                    {},
                    ctx.log,
                    source="discounted-item-price",
                )
                consume_unit_quotes(prices, ctx.log)
                ctx.log.applied_discounts.append((discounts[0], ctx.query["entity"], True))
                return Answer(
                    "number",
                    discounted,
                    f"discounted price of {item_s!r}: {price.value} * (1 - {discounts[0].value})",
                )
    from ..pricing_accounts import resolve_relative_basket_total

    basket_total = resolve_relative_basket_total(ctx, ctx.query["entity"], item)
    if basket_total is not None:
        return basket_total

    result = resolve_account(ctx, residual_item=(item, ctx.query.get("qualifier", "")))
    if not isinstance(result, AccountTotal):
        return result
    from ..answer import AnswerAssumption
    from ..model import Expenditure
    start, end = result.opening.provenance.sentence, result.closing.provenance.sentence
    indices = {start, end}
    indices.update(e.provenance.sentence for e in ctx.store.by_kind(Expenditure)
                   if e.entity == ctx.query["entity"] and start <= e.provenance.sentence <= end)
    assumed = AnswerAssumption("complete-budget-expenses",
                               f"The unexplained decrease in this budget is entirely the cost of {item}.",
                               tuple(sorted(indices)))
    return Answer("number", result.value,
                  f"{result.opening.value:g} {result.opening.measure} budget − "
                  f"{result.closing.value:g} remaining − "
                  f"{sum(e.value for e in result.expenses):g} known costs = {result.value:g} for {item}",
                  assumptions=(assumed,))
