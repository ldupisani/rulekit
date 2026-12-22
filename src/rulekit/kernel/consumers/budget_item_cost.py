"""A scoped purchase cost, or one unstated cost in a closed account."""

from . import ConsumerContext, consumer


def _explicit_payment(ctx, item):
    """An observed whole-item cost is independent of unrelated purchases."""
    from .stated import decline, select, stated, unscoped
    from ..account_totals import AccountTotal, has_resource_account, resolve_account
    from ..model import Discount, Expenditure, Quantity, ResourceAccountingIssue
    from ..reference_identity import constrains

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
    if not rows or any(e.value is None for e in rows):
        return None
    row = select(ctx, rows, "item-payment")
    if (not row or unscoped(ctx) or not row.complete or not row.measure
            or row.basis != "purchase" or row.value < 0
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
    if has_resource_account(ctx.store):
        account = resolve_account(ctx)
        if not isinstance(account, AccountTotal):
            return account
        if row not in account.expenses:
            return decline("the selected purchase is outside the budget interval")
    ctx.log.consumed_expenditure_keys.add(row.key())
    return stated(ctx, row, row.value, "item-payment", unit=row.measure)


@consumer("budget-item-cost")
def budget_item_cost(ctx: ConsumerContext):
    from ..account_totals import AccountTotal, resolve_account
    from ..answer import Answer

    item = ctx.query["item"]
    direct = _explicit_payment(ctx, item)
    if direct is not None:
        return direct
    from ..account_totals import has_resource_account
    from ..purchase_totals import has_relative_purchase_prices, relative_purchase_total
    if (not has_resource_account(ctx.store) and has_relative_purchase_prices(ctx.store)
            and ctx.reg.word_in_category(item, "purchase_collection_noun")):
        return relative_purchase_total(ctx, collection=item)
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
