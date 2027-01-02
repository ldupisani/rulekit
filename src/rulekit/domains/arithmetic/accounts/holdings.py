"""Select denominated holdings for valuation, comparison, change and spending rates."""

from __future__ import annotations

from dataclasses import dataclass, replace

from ....kernel.answer import Answer
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import Selection, decline, singular_form
from ....kernel.model import BatchEvidence, Quantity
from ....kernel.rate_calculation import convert_duration


@dataclass(frozen=True)
class MonetaryHolding:
    currency: str
    components: tuple[BatchEvidence, ...]

    def total(self, ctx):
        return evaluate(
            " + ".join(str(c.value) for c in self.components), {}, ctx.log, source="denominated-cash-total"
        )


def select_holding(ctx, entity: str) -> Selection[MonetaryHolding] | None:
    components = tuple(
        b
        for b in ctx.store.by_kind(BatchEvidence)
        if b.kind == "denominated-cash-component" and b.entity == entity
    )
    if not components:
        return None
    currencies = {c.measure for c in components}
    if len(currencies) != 1 or "" in currencies or any(c.value < 0 for c in components):
        return Selection.blocked(f"ambiguous denominated cash holdings for {entity!r}")
    return Selection(MonetaryHolding(components[0].measure, components), components)


def resolve_denominated_cash_total(ctx, entity: str, measure: str, ask_verb: str = "") -> Answer | None:
    """Total denominated cash holding for one participant ('How much money does X have?')."""
    if not (
        measure == "currency"
        or ctx.reg.word_in_category(measure, "currency")
        or ctx.reg.word_in_category(measure, "mass_currency_noun")
    ):
        return None
    if ask_verb and not ctx.reg.word_in_category(ask_verb, "state"):
        return None
    selected = select_holding(ctx, entity)
    if selected is None:
        return None
    if selected.failure:
        return selected.decline()
    if any(
        q.entity == entity and ctx.reg.word_in_category(q.measure, "currency")
        for q in ctx.store.by_kind(Quantity)
    ):
        return decline("denominated holdings coexist with other currency events")
    cur = selected.value.currency
    if (
        measure not in ("currency",)
        and not ctx.reg.word_in_category(measure, "mass_currency_noun")
        and measure != cur
    ):
        return decline(f"denominated cash currency {cur!r} disagrees with asked {measure!r}")
    return selected.project(
        ctx,
        "cash-holding",
        selected.value.total(ctx),
        f"denominated cash total for {entity!r} in {cur}",
        unit=cur,
    )


def resolve_denominated_cash_left(ctx, entity: str, currency: str | None = None) -> Answer | None:
    """Remaining cash after deducting flat currency spends from denominated cash holdings."""
    from ....kernel.model import Price

    selected = select_holding(ctx, entity)
    if selected is None:
        return None
    if selected.failure:
        return selected.decline()
    if ctx.store.by_kind(Price):
        return decline("a flat cash balance cannot account for priced purchases")
    cur = selected.value.currency
    total = selected.value.total(ctx)
    if currency and currency != "currency" and cur != currency:
        return decline(f"denominated cash currency {cur!r} disagrees with asked {currency!r}")
    spends = [
        q
        for q in ctx.store.by_kind(Quantity)
        if q.entity == entity
        and q.measure == cur
        and not q.is_state
        and (ctx.reg.word_in_category(q.verb, "spend_verb") or ctx.reg.word_in_category(q.verb, "lose"))
    ]
    if not spends:
        return selected.project(
            ctx, "cash-balance", total, f"denominated cash balance for {entity!r} in {cur}", unit=cur
        )
    spent_total = (
        evaluate(str(spends[0].value), {}, ctx.log, source="denominated-cash-spend")
        if len(spends) == 1
        else evaluate(" + ".join(str(q.value) for q in spends), {}, ctx.log, source="denominated-cash-spend")
    )
    if spent_total > total:
        return decline("spending exceeds denominated cash balance")
    rem = evaluate(f"{total} - {spent_total}", {}, ctx.log, source="denominated-cash-left")
    return replace(selected, supporting=tuple(spends)).project(
        ctx, "cash-balance", rem, f"denominated cash remaining for {entity!r} in {cur}", unit=cur
    )


def resolve_denominated_cash_difference(ctx, a: str, b: str, measure: str) -> Answer | None:
    """Difference between two entities' multi-denomination cash holdings."""
    if not (
        measure == "currency"
        or ctx.reg.word_in_category(measure, "currency")
        or ctx.reg.word_in_category(measure, "mass_currency_noun")
    ):
        return None
    left, right = select_holding(ctx, a), select_holding(ctx, b)
    if left is None and right is None:
        return None
    if not left or not right or left.failure or right.failure:
        return decline("both entities need unambiguous denominated cash holdings")
    cur_a = left.value.currency
    if cur_a != right.value.currency:
        return decline("denominated cash holdings must share one currency")
    tot_a, tot_b = left.value.total(ctx), right.value.total(ctx)
    diff = evaluate(f"{tot_a} - {tot_b}", {}, ctx.log, source="denominated-cash-difference")
    if diff < 0:
        return decline(f"{a!r} does not have more {cur_a} than {b!r}")
    return replace(left, supporting=right.sources).project(
        ctx, "cash-difference", diff, f"denominated cash difference ({a!r} - {b!r})", unit=cur_a
    )


@consumer(
    "cash-change-consumption-rate",
    batch_kinds=(
        "consume-over-duration",
        "denominated-cash-component",
        "measure-unit-price",
        "purchase-change-remaining",
    ),
    fact_kinds=("Quantity",),
)
def resolve_cash_change_consumption_rate(ctx) -> Answer:
    """Derive average periodic consumption from (cash - change) / unit_price / duration."""
    if ctx.local("reporting-period", "input") is None:
        return decline("average consumption rate requires a reporting period")
    entity = ctx.query["entity"]
    asked_unit = singular_form(ctx.reg, ctx.query["unit"])
    per_unit = singular_form(ctx.reg, ctx.query["per_unit"])
    batches = list(ctx.store.by_kind(BatchEvidence))

    # Opening cash: either multi-denomination bills or one currency Quantity holding.
    holding = select_holding(ctx, entity)
    if holding is not None:
        if holding.failure:
            return holding.decline()
        cash_total, currency = holding.value.total(ctx), holding.value.currency
        opening = holding.sources
    else:
        holdings = [
            q
            for q in ctx.store.by_kind(Quantity)
            if q.entity == entity
            and ctx.reg.word_in_category(q.measure, "currency")
            and ctx.reg.word_in_category(q.verb, "state")
        ]
        if len(holdings) != 1:
            return decline(f"consumption rate requires one unambiguous opening cash balance for {entity!r}")
        cash_total = evaluate(str(holdings[0].value), {}, ctx.log, source="opening-cash")
        currency = holdings[0].measure
        opening = tuple(holdings)

    changes = [b for b in batches if b.kind == "purchase-change-remaining" and b.entity == entity]
    prices = [b for b in batches if b.kind == "measure-unit-price"]
    spans = [b for b in batches if b.kind == "consume-over-duration" and b.entity == entity]
    if len(changes) != 1 or len(prices) != 1 or len(spans) != 1:
        return decline(
            "consumption rate requires one change amount, one per-measure price, and one consumption span"
        )
    chg, price, span = changes[0], prices[0], spans[0]
    if chg.measure != currency or price.attribute != currency:
        return decline("cash, change, and unit price currencies must match")
    if price.measure != span.measure:
        return decline("priced good and consumed good must match")
    if price.container != asked_unit:
        return decline(f"asked unit {asked_unit!r} does not match price unit {price.container!r}")
    if chg.value < 0 or chg.value >= cash_total or price.value <= 0:
        return decline("spent amount and unit price must be positive")

    spent = evaluate(f"{cash_total} - {chg.value}", {}, ctx.log, source="cash-minus-change-spend")
    qty = evaluate(f"{spent} / {price.value}", {}, ctx.log, source="implied-purchased-measure")
    periods = convert_duration(
        span.value,
        span.container,
        per_unit,
        ctx.reg,
        ctx.log,
        source="consumption-duration-convert",
        allow_cadence=True,
    )
    if periods is None or periods <= 0:
        return decline(f"cannot convert {span.container!r} to {per_unit!r}")
    avg_rate = evaluate(f"{qty} / {periods}", {}, ctx.log, source="average-consumption-per-period")
    selected = Selection(price, (price, chg, span), opening)
    return selected.project(
        ctx, "consumption-rate", avg_rate, f"average {asked_unit} per {per_unit} for {entity!r}"
    )
