"""Project an observed amount using a rate or a recurring work schedule."""

from dataclasses import replace

from ....kernel.answer import Answer, AnswerAssumption
from ....kernel.composition_evidence import closed_evidence, finish_batch_answer
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.evidence_contract import Evidence
from ....kernel.model import BatchEvidence, Price, Quantity
from ....kernel.monetary import price_in_currency
from ....kernel.projection_proof import projection, step
from ....kernel.rate_calculation import apply_ratio, convert_exact_duration, convert_units
from ....kernel.reference_identity import constrains, reference_from_unit
from ....kernel.resource_equations import resource_residual
from ....kernel.source_coverage import price_source_units, quantity_source_units


@consumer(
    "quantity-projection", batch_kinds=(), fact_kinds=(), branch="mode",
    cases=(
        ("dimension", Evidence(("projected-increase",), ("Quantity",))),
        ("savings", Evidence(("projected-pay", "projected-savings-outlay"), ("Price", "Quantity"),
                             supporting=("projected-tenure",))),
    ),
    applicable_query=lambda store, query, reg: any(
        row.kind in {"projected-pay", "projected-increase"}
        for row in store.by_kind(BatchEvidence)
    ) or (query.get("mode") == "savings" and bool(store.by_kind(Price))
          and bool(store.by_kind(Quantity))),
    applicable_kinds=("projected-increase", "projected-pay"),
)
def quantity_projection(ctx):
    rows = list(ctx.store.by_kind(BatchEvidence))
    actor = ctx.query_reference()
    if (actor is None or not actor.resolved
            or any(row.entity_ref != actor or row.value < 0 for row in rows)):
        return Answer("decline", None, "the projection needs one participant and compatible amounts")
    if ctx.query["mode"] == "savings":
        event = ctx.local_clause("planned-purchase", "event")
        owner = ctx.match.slots.get("owner")
        target = ctx.query_reference("target")
        if (not event or target is None or not target.resolved or target.owner not in (None, actor)
                or reference_from_unit(ctx.match.slots["actor"]) != actor
                or owner is not None and reference_from_unit(owner) != actor):
            return Answer("decline", None, "the buyer and intended purchase must match the balance")
        if not rows:
            return _holding_purchase(ctx, actor, target)
        return _savings(ctx, rows, actor, target, event)
    return _dimension(ctx, rows)


def _dimension(ctx, rows):
    amounts = list(ctx.store.by_kind(Quantity))
    rates = [row for row in rows if row.kind == "projected-increase"]
    if len(rows) != 1 or len(amounts) != 1 or len(rates) != 1:
        return Answer("decline", None, "the projection needs one current measurement and one rate")
    current, rate = amounts[0], rates[0]
    axis = ctx.reg.attribute_value(ctx.query["dimension"], "projection_axis")
    evidence = [current, rate]
    if (axis is None or current.measurement_axis is None
            or ctx.reg.attribute_value(current.measurement_axis, "projection_axis") != axis
            or current.entity_ref != rate.entity_ref or current.time or rate.provenance.assumption or not closed_evidence(
                ctx, evidence, [(row, [row.value]) for row in evidence]
            )):
        return Answer("decline", None, "the current measurement and requested dimension must agree")
    span = convert_exact_duration(float(ctx.query["span_value"]), ctx.query["span_unit"], rate.container,
                                  ctx.reg, ctx.log, source="extent-projection-window")
    increment = convert_units(rate.value, rate.measure, current.measure, ctx.reg, ctx.log,
                              source="extent-projection-unit")
    if span is None or increment is None or span < 0:
        return Answer("decline", None, "the extent and rate must have compatible units")
    value = evaluate("current + rate * span", dict(current=current.value, rate=increment, span=span),
                     ctx.log, source="linear-projection")
    return finish_batch_answer(ctx, evidence, value, "add the stated increase over the requested interval")


def _holding_purchase(ctx, actor, target):
    """Project one explicitly priced item against one observed monetary state."""
    amounts = list(ctx.store.by_kind(Quantity))
    prices = list(ctx.store.by_kind(Price))
    if len(amounts) != 1 or len(prices) != 1:
        return Answer("decline", None, "one holding and one whole-item price are required")
    balance, price = amounts[0], prices[0]
    if (balance.entity_ref != actor or not balance.is_state or balance.time
            or balance.measure_qualifier or balance.activity_modifier or balance.period_unit
            or not ctx.reg.word_in_category(balance.verb, "plain_have_state")
            or not ctx.reg.word_in_category(balance.measure, "currency_unit")
            or price.basis or price.per or price.qualifier or price.item != target.head
            or target.described or ctx.query_unit("target").features.get("number") != "singular"
            or any(r.provenance.assumption or r.provenance.modal for r in (balance, price))):
        return Answer("decline", None, "the holding and whole-item quote need compatible scope")
    covered = {}
    for reading in ctx.premises:
        if reading.sentence_index == price.provenance.sentence:
            units = price_source_units(reading, price, ctx.reg)
            if not units or not any(u.uid == units[0] and u.features.get("number") == "singular"
                                    for u in reading.units):
                return Answer("decline", None, "the quote must price a single item")
            covered[reading.sentence_index] = units
        elif reading.sentence_index == balance.provenance.sentence:
            covered[reading.sentence_index] = quantity_source_units(reading, balance, ctx.reg)
    evidence = (balance, price)
    if not closed_evidence(ctx, evidence, [(r, [r.value]) for r in evidence], covered=covered):
        return Answer("decline", None, "the balance projection has additional or unresolved evidence")
    cost = price_in_currency(price, balance.measure, ctx.reg, ctx.log)
    if cost is None or cost > balance.value:
        return Answer("decline", None, "the available currency must cover the quoted price")
    value = resource_residual([balance.value], [cost], ctx.log, source="projected-purchase-balance")
    return finish_batch_answer(ctx, evidence, value, "subtract the quoted item from the stated balance",
                               assumptions=(AnswerAssumption(
                                   "closed-purchase-balance",
                                   "The quoted purchase is the only change to the stated balance.",
                                   (balance.provenance.sentence, price.provenance.sentence)),))


def _savings(ctx, rows, actor, target, event):
    quantities = list(ctx.store.by_kind(Quantity))
    wages = [row for row in rows if row.kind == "projected-pay"]
    prices = [row for row in rows if row.kind == "projected-savings-outlay"]
    spans = [row for row in rows if row.kind == "projected-tenure"] + quantities
    evidence = rows + quantities
    if (len(evidence) != 3 or len(wages) != 1 or len(prices) != 1 or len(spans) != 1
            or any(row.provenance.assumption for row in evidence)):
        return Answer("decline", None, "the balance needs one work schedule, savings duration and price")
    wage, tenure, price = wages[0], spans[0], prices[0]
    if isinstance(tenure, Quantity) and (
        tenure.entity_ref != actor or tenure.time or tenure.measure_qualifier
        or not ctx.reg.word_in_category(tenure.verb, "crew_activity")
        or not ctx.reg.word_in_category(tenure.measure, "duration_measure")
    ):
        return Answer("decline", None, "the duration must belong to the same work schedule")
    explicit_duration = isinstance(tenure, Quantity) or tenure.marker == "explicit"
    if (price.container_ref is None
            or not constrains(replace(target, owner=None), price.container_ref)
            or price.verb != dict(event.fields).get("verb")
            or not closed_evidence(
                ctx, evidence, [(wage, [wage.value, wage.per_member]),
                                (tenure, [tenure.value] if explicit_duration else []), (price, [price.value])]
            )):
        return Answer("decline", None, "the quoted purchase, saving and question must refer to the same plan")
    span = convert_exact_duration(tenure.value, tenure.measure, wage.marker, ctx.reg, ctx.log,
                                  source="work-savings-duration")
    assumptions = ()
    if span is None and ctx.reg.word_in_category(wage.marker, "calendar_week_unit"):
        weeks = ctx.reg.attribute_value(tenure.measure, "undated_budget_weeks")
        if weeks:
            span = evaluate("duration * weeks", dict(duration=tenure.value, weeks=weeks),
                            ctx.log, source="undated-work-budget-weeks")
            assumptions = (
                AnswerAssumption(
                    "undated-work-budget-weeks",
                    f"Treat each undated {tenure.measure} as {weeks:g} scheduled weeks.",
                    (wage.provenance.sentence, tenure.provenance.sentence),
                ),
            )
    expenditure = convert_units(price.value, price.measure, wage.measure, ctx.reg, ctx.log,
                                source="work-savings-currency")
    from .scheduled_pay import scheduled_earnings
    earn_per_period = scheduled_earnings(ctx, wage)
    if span is None or expenditure is None or earn_per_period is None:
        return Answer("decline", None, "the schedule and price need compatible periods and currency")
    saved = apply_ratio(earn_per_period, 1, span, ctx.log, source="scheduled-savings")
    value = resource_residual([saved], [expenditure], ctx.log, source="projected-purchase-balance")
    if value is None or value < 0:
        return Answer("decline", None, "the projected savings do not cover the purchase")
    worker = actor.display()
    steps = (
        step("work-schedule", wage, worker=worker, pay=wage.value, currency=wage.measure,
             per=wage.container, duration=wage.per_member, period=wage.marker),
        step("elapsed-work-periods", tenure, wage, duration=tenure.value, unit=tenure.measure,
             period=wage.marker, value=span, assumption=assumptions[0].id if assumptions else ""),
        step("scheduled-earnings", wage, rate=wage.value, duration=wage.per_member,
             period=wage.marker, currency=wage.measure, value=earn_per_period),
        step("retained-earnings", wage, tenure, price, per_period=earn_per_period,
             periods=span, retained="all", currency=wage.measure, value=saved),
        step("planned-purchase", price, clause=event, buyer=worker, item=target.display(),
             quoted=price.value, quoted_unit=price.measure, currency=wage.measure, value=expenditure),
        step("projected-purchase-balance", wage, tenure, price, savings=saved,
             cost=expenditure, currency=wage.measure, value=value),
    )
    return finish_batch_answer(
        ctx, evidence, value, "subtract the purchase from retained earnings",
        assumptions=assumptions,
        proof=projection(ctx, steps, worker=worker, item=target.display(), mode=ctx.query["mode"]),
    )
