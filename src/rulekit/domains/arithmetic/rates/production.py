"""Combine output, work duration, rates and prices under shared production constraints."""

from __future__ import annotations

import math

from ....kernel.answer import Answer, AnswerAssumption
from ....kernel.assumptions import alternatives
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import decline, matching_participant, singular_form
from ....kernel.model import BatchEvidence, Quantity
from ....kernel.rate_calculation import convert_units, duration_with_cadence


@consumer(
    "piece-production-profit",
    batch_kinds=(
        "piece-unit-price",
        "sell-all-pieces-policy",
        "timed-production-output",
        "unit-creation-cost",
    ),
    fact_kinds=("Quantity",),
)
def resolve_piece_production_profit(ctx) -> Answer:
    """Net profit or gross revenue from multi-piece production output."""
    asked_metric = singular_form(ctx.reg, ctx.query["metric"])

    batches = list(ctx.store.by_kind(BatchEvidence))
    policies = [b for b in batches if b.kind == "sell-all-pieces-policy"]
    if len(policies) != 1:
        return decline("missing sell-all-pieces condition")
    policy = policies[0]
    maker = singular_form(ctx.reg, policy.entity)
    piece_noun = singular_form(ctx.reg, policy.measure)
    whole_qual = singular_form(ctx.reg, policy.container or "")

    prices = [b for b in batches if b.kind == "piece-unit-price" and b.attribute == piece_noun]
    outputs = [b for b in batches if b.kind == "timed-production-output" and b.entity == maker]
    costs = [b for b in batches if b.kind == "unit-creation-cost" and (not b.entity or b.entity == maker)]

    def _is_progressive_stative_have(q: Quantity) -> bool:
        idx = q.provenance.sentence
        if idx < 0 or idx >= len(ctx.premises):
            return False
        units = ctx.premises[idx].units
        return any(
            u.sense() == "verb"
            and ctx.reg.word_in_category(u.features.get("fold", ""), "copula")
            and pos + 1 < len(units)
            and units[pos + 1].sense() == "verb"
            and ctx.reg.word_in_category(units[pos + 1].features.get("lemma", ""), "plain_have_state")
            for pos, u in enumerate(units)
        )

    splits = [
        q
        for q in ctx.store.by_kind(Quantity)
        if q.measure == piece_noun
        and ctx.reg.word_in_category(q.entity, "baked_food_item")
        and ctx.reg.word_in_category(q.verb, "plain_have_state")
        and q.provenance.distributive
        and not _is_progressive_stative_have(q)
    ]
    if len(prices) != 1 or len(splits) != 1 or len(outputs) != 1 or len(costs) != 1:
        return decline(
            "piece production profit requires one piece price, one finite piece-per-whole fact, one output count, and one unit cost"
        )
    price, split, output, cost = prices[0], splits[0], outputs[0], costs[0]

    whole_item = output.measure
    if whole_qual and whole_qual != whole_item:
        return decline("question piece qualifier differs from produced whole item")
    if price.container != whole_item or split.entity != whole_item or cost.container != whole_item:
        return decline("whole item noun does not agree across price, split, output, and cost")
    if price.measure != cost.measure:
        return decline("piece sale price and creation cost use different currency units")

    total_pieces = evaluate(f"{output.value} * {split.value}", {}, ctx.log, source="piece-prod-total-pieces")
    gross_rev = evaluate(f"{total_pieces} * {price.value}", {}, ctx.log, source="piece-prod-gross-revenue")
    total_cost = evaluate(f"{output.value} * {cost.value}", {}, ctx.log, source="piece-prod-total-cost")
    net_profit = evaluate(f"{gross_rev} - {total_cost}", {}, ctx.log, source="piece-prod-net-profit")

    used = (price, output, cost, policy)
    ctx.log.consumed_batch_keys.update(b.key() for b in used)
    sentences = tuple(sorted({b.provenance.sentence for b in used} | {split.provenance.sentence}))

    if ctx.reg.word_in_category(asked_metric, "profit_measure"):
        return Answer("number", net_profit, f"net profit in {price.measure}s")

    if ctx.reg.word_in_category(asked_metric, "mass_currency_noun"):
        if ctx.reg.assumption_reading == "ordinary":
            req = alternatives(
                ctx,
                f"Does 'how much {asked_metric}' ask for net profit after costs ({net_profit:g}) or gross sales revenue ({gross_rev:g})?",
                [
                    (
                        "net-profit",
                        f"Net profit ({net_profit:g})",
                        f"Subtract stated creation costs ({total_cost:g}) from sales revenue ({gross_rev:g}).",
                    ),
                    (
                        "gross-revenue",
                        f"Gross revenue ({gross_rev:g})",
                        f"Total sales revenue ({gross_rev:g}) before creation costs.",
                    ),
                ],
            )
            if not req.selected:
                return Answer("decline", None, req.prompt, clarification=req)
            choice = req.selected.partition("/")[0]
            if choice == "gross-revenue":
                return Answer("number", gross_rev, f"gross revenue in {price.measure}s", clarification=req)
            return Answer(
                "number",
                net_profit,
                f"net profit in {price.measure}s",
                clarification=req,
                assumptions=(
                    AnswerAssumption(
                        "net-profit-over-stated-costs",
                        f"Treat 'how much {asked_metric}' as net profit (revenue minus stated creation costs).",
                        sentences,
                        origin="confirmed",
                    ),
                ),
            )
        return Answer(
            "number",
            net_profit,
            f"net profit in {price.measure}s",
            assumptions=(
                AnswerAssumption(
                    "net-profit-over-stated-costs",
                    f"Treat 'how much {asked_metric}' as net profit (sales revenue minus stated creation costs).",
                    sentences,
                ),
            ),
        )

    return decline(f"unsupported earnings metric {asked_metric!r}")


@consumer(
    "remaining-stock-production-count",
    batch_kinds=(
        "elapsed-budget-confirmation",
        "production-ingredient-stock",
        "production-time-budget",
        "unit-ingredient-requirement",
        "unit-production-duration",
    ),
    fact_kinds=(),
)
def resolve_remaining_stock_production_count(ctx) -> Answer:
    """Items makeable from leftover ingredient after time-bounded production."""
    entity = ctx.query["entity"]
    item = singular_form(ctx.reg, ctx.query["item"])
    ing_name = singular_form(ctx.reg, ctx.query["ing_name"])

    batches = list(ctx.store.by_kind(BatchEvidence))
    reqs = [
        b
        for b in batches
        if b.kind == "unit-ingredient-requirement" and b.container == item and b.attribute == ing_name
    ]
    if len(reqs) != 1:
        return decline("missing unit ingredient requirement")
    req = reqs[0]
    ing_amt = req.value
    ing_unit = singular_form(ctx.reg, req.measure)
    if ing_amt <= 0:
        return decline("per-item ingredient requirement must be positive")

    budgets = matching_participant(
        [b for b in batches if b.kind == "production-time-budget"], entity, ctx.reg
    )
    stocks = matching_participant(
        [b for b in batches if b.kind == "production-ingredient-stock" and b.attribute == ing_name],
        entity,
        ctx.reg,
    )
    unit_times = matching_participant(
        [b for b in batches if b.kind == "unit-production-duration" and b.attribute == item], entity, ctx.reg
    )
    confirms = matching_participant(
        [b for b in batches if b.kind == "elapsed-budget-confirmation" and b.attribute == ing_name],
        entity,
        ctx.reg,
    )
    if len(budgets) != 1 or len(stocks) != 1 or len(unit_times) != 1:
        return decline(
            "production remainder requires one time budget, one ingredient stock, and one unit production time"
        )
    budget, stock, unit_time = budgets[0], stocks[0], unit_times[0]

    for conf in confirms:
        conf_in_budget = duration_with_cadence(
            conf.value, conf.measure, budget.measure, ctx.reg, ctx.log, source="prod-confirm-budget"
        )
        if conf_in_budget is None or abs(conf_in_budget - budget.value) > 1e-6:
            return decline("elapsed duration disagrees with allotted production budget")

    budget_in_unit = duration_with_cadence(
        budget.value, budget.measure, unit_time.measure, ctx.reg, ctx.log, source="prod-budget-unit"
    )
    if budget_in_unit is None or unit_time.value <= 0:
        return decline("cannot convert production time budget into unit production time")
    raw_made = evaluate(f"{budget_in_unit} / {unit_time.value}", {}, ctx.log, source="prod-items-made")
    made_count = float(math.floor(raw_made + 1e-9))

    req_in_stock = convert_units(ing_amt, ing_unit, stock.measure, ctx.reg, ctx.log, source="prod-ing-unit")
    if req_in_stock is None or req_in_stock <= 0:
        return decline(f"cannot convert {ing_unit!r} into {stock.measure!r}")

    used_ing = evaluate(f"{made_count} * {req_in_stock}", {}, ctx.log, source="prod-ing-used")
    left_ing = evaluate(f"{stock.value} - {used_ing}", {}, ctx.log, source="prod-ing-left")
    if left_ing < -1e-9:
        return decline("insufficient ingredient stock to cover time-bounded production")
    left_ing = max(0.0, left_ing)
    raw_extra = evaluate(f"{left_ing} / {req_in_stock}", {}, ctx.log, source="prod-extra-items")
    extra_items = float(math.floor(raw_extra + 1e-9))

    ctx.log.consumed_batch_keys.update(b.key() for b in (budget, stock, unit_time, req, *confirms))
    return Answer("number", extra_items, f"additional {item}s makeable from remaining {ing_name}")


def _works_compatible(a: str, b: str, reg) -> bool:
    if a == b:
        return True
    # Two works in the same commercial_product_family (e.g., 'movie' and 'film' in 'audiovisual_product').
    for cat in ("audiovisual_product", "audio_product", "publication_product"):
        if reg.word_in_category(a, cat) and reg.word_in_category(b, cat):
            return True
    return False


@consumer(
    "scaled-work-total-cost",
    batch_kinds=("prior-work-unit-cost", "scaled-work-duration", "scaled-work-unit-cost"),
    fact_kinds=(),
)
def resolve_scaled_work_total_cost(ctx) -> Answer:
    """Compute (L_old * (1 ± p) converted to cost unit) * (C_old * k) for a new work."""
    goal = ctx.local("production-target", "goal")
    if goal is None:
        return decline("scaled work cost ask requires an explicit target work goal")
    owner = str(goal.get("owner", ""))
    asked_work = str(goal.get("work_noun", ""))

    batches = list(ctx.store.by_kind(BatchEvidence))
    durs = [b for b in batches if b.kind == "scaled-work-duration"]
    priors = [b for b in batches if b.kind == "prior-work-unit-cost"]
    scaleds = [b for b in batches if b.kind == "scaled-work-unit-cost"]
    if len(durs) != 1 or len(priors) != 1 or len(scaleds) != 1:
        return decline("scaled work total cost needs duration change, prior unit cost, and scaled unit cost")
    dur, prior, scaled = durs[0], priors[0], scaleds[0]

    if owner and dur.entity != owner:
        return decline(f"work owner {dur.entity!r} differs from asked owner {owner!r}")
    if not _works_compatible(dur.container, asked_work, ctx.reg) or not _works_compatible(
        scaled.entity, asked_work, ctx.reg
    ):
        return decline("target work type disagrees with the duration and cost statements")
    if prior.container != scaled.measure:
        return decline("prior and scaled unit costs use different per-unit duration measures")
    if dur.value <= 0 or prior.value <= 0 or scaled.value <= 0:
        return decline("duration, prior unit cost, and cost multiplier must all be positive")

    if ctx.reg.word_in_category(dur.marker, "dimension_more"):
        factor = evaluate(f"1 + {dur.fraction}", {}, ctx.log, source="scaled-work-duration-factor")
    elif ctx.reg.word_in_category(dur.marker, "dimension_less"):
        factor = evaluate(f"1 - {dur.fraction}", {}, ctx.log, source="scaled-work-duration-factor")
        if factor <= 0:
            return decline("duration reduction of 100% or more is invalid")
    else:
        return decline(f"unrecognized duration comparative {dur.marker!r}")

    unit_conv = ctx.reg.unit_conversion_factor(dur.measure, prior.container, allow_cadence=False)
    if unit_conv is None:
        return decline(f"cannot convert work duration unit {dur.measure!r} to cost unit {prior.container!r}")

    new_dur_in_orig = evaluate(f"{dur.value} * {factor}", {}, ctx.log, source="scaled-work-new-duration")
    new_dur_in_cost_unit = evaluate(
        f"{new_dur_in_orig} * {unit_conv}",
        {},
        ctx.log,
        source="scaled-work-duration-converted",
    )
    new_unit_cost = evaluate(
        f"{prior.value} * {scaled.value}",
        {},
        ctx.log,
        source="scaled-work-new-unit-cost",
    )
    total_cost = evaluate(
        f"{new_dur_in_cost_unit} * {new_unit_cost}",
        {},
        ctx.log,
        source="scaled-work-total-cost",
    )
    ctx.log.consumed_batch_keys.update((dur.key(), prior.key(), scaled.key()))
    return Answer(
        "number",
        total_cost,
        f"total cost for {owner or dur.entity!r}'s new {asked_work} ({new_dur_in_cost_unit:g} {prior.container}s at {new_unit_cost:g}/{prior.container})",
    )


@consumer(
    "work-duration-after-changes", batch_kinds=("work-duration-percent-change", "work-initial-duration"),
    fact_kinds=(),
)
def resolve_work_duration_after_changes(ctx) -> Answer:
    """Duration of a created work after a percentage shortening or lengthening."""
    work = singular_form(ctx.reg, ctx.query["work"])
    batches = list(ctx.store.by_kind(BatchEvidence))
    inits = [b for b in batches if b.kind == "work-initial-duration" and b.container == work]
    chgs = [b for b in batches if b.kind == "work-duration-percent-change" and b.container == work]
    if len(inits) != 1 or len(chgs) != 1:
        return decline(
            f"work duration adjustment requires one initial duration and one change directive for {work!r}"
        )
    init, chg = inits[0], chgs[0]

    sign = ctx.reg.attrs.get(chg.verb, {}).get("duration_delta_sign")
    if sign is None:
        return decline(f"unsupported duration adjustment verb {chg.verb!r}")
    delta = evaluate(f"{init.value} * {chg.fraction}", {}, ctx.log, source="work-duration-delta")
    expr = f"{init.value} + {delta}" if sign > 0 else f"{init.value} - {delta}"
    final_dur = evaluate(expr, {}, ctx.log, source="work-duration-final")
    if final_dur <= 0:
        return decline("adjusted duration would be non-positive")

    ctx.log.consumed_batch_keys.update((init.key(), chg.key()))
    return Answer("number", final_dur, f"duration of {work} in {init.measure}s after adjustment")
