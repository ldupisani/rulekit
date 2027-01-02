"""Reconstruct dated holdings from ordered stock changes and recurring gifts."""

from __future__ import annotations

import math
from dataclasses import dataclass

from ....kernel.answer import Answer, AnswerAssumption
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import Selection, decline, singular_form
from ....kernel.model import BatchEvidence, Quantity, VerbalRelation
from ....kernel.rate_calculation import duration_with_cadence
from ....kernel.totals import accumulation_sign


@dataclass(frozen=True)
class StockHistory:
    item: str
    balances: tuple[tuple[str, float], ...]


def select_stock_history(ctx) -> Selection[StockHistory]:
    """Walk a chronological weekday stock ledger and return the requested day's balance."""
    entity = ctx.query["entity"]
    raw_item = ctx.query.get("measure") or ctx.query.get("item") or ""
    item = singular_form(ctx.reg, raw_item)

    batches = list(ctx.store.by_kind(BatchEvidence))
    fracs = [b for b in batches if b.kind == "weekday-stock-fraction" and b.entity == entity]
    refs = [b for b in batches if b.kind == "weekday-stock-ref-fraction" and b.entity == entity]
    # Collect weekday anchor per sentence from explicit VerbalRelation temporal points
    # (for comma-separated fronted adjuncts like "On Monday, Clara had 24 coins.").
    sent_weekday: dict[int, str] = {}
    for vr in ctx.store.by_kind(VerbalRelation):
        if (
            vr.entity == entity
            and vr.role == "temporal-point"
            and ctx.reg.word_in_category(vr.obj.casefold(), "named_weekday")
        ):
            sent_weekday[vr.provenance.sentence] = vr.obj.casefold()

    openings: list[tuple[Quantity, str]] = []
    deltas: list[tuple[Quantity, str]] = []
    for q in ctx.store.by_kind(Quantity):
        if q.entity != entity or q.provenance.modal or q.provenance.assumption:
            continue
        q_day = ""
        if q.time and ctx.reg.word_in_category(q.time.casefold(), "named_weekday"):
            q_day = q.time.casefold()
        elif q.provenance.sentence in sent_weekday:
            q_day = sent_weekday[q.provenance.sentence]
        if not q_day:
            continue
        if q.is_state:
            openings.append((q, q_day))
        else:
            deltas.append((q, q_day))

    if len(openings) != 1:
        return Selection.blocked(f"weekday stock account needs one opening balance for {entity!r}")
    opening, open_day = openings[0]
    if opening.measure != item:
        return Selection.blocked(
            f"weekday stock opening item {opening.measure!r} differs from asked {item!r}"
        )

    # Validate item consistency on absolute deltas and participant consistency on ref-fractions.
    for d, _ in deltas:
        if d.measure != item:
            return Selection.blocked(f"weekday stock change item {d.measure!r} differs from {item!r}")
    for rf in refs:
        if rf.measure and rf.measure != entity:
            return Selection.blocked("backward weekday reference names a different holder")

    events: list[tuple[int, int, str, object, str]] = [
        (b.provenance.sentence, b.position, b.kind, b, b.container.casefold()) for b in (*fracs, *refs)
    ] + [(q.provenance.sentence, 0, "weekday-stock-delta", q, d_day) for q, d_day in deltas]
    events.sort(key=lambda row: (row[0], row[1]))
    if any(row[0] <= opening.provenance.sentence for row in events):
        return Selection.blocked("weekday stock changes must follow the opening day statement")

    current = evaluate(str(opening.value), {}, ctx.log, source="weekday-stock-opening")
    balances: dict[str, float] = {open_day: current}

    for _, _, kind, ev, day in events:
        verb = ev.verb
        if day in balances:
            return Selection.blocked(f"duplicate weekday stock update for {day!r}")
        sign = accumulation_sign(verb, ctx.reg, strict=True, measure=item)
        if sign not in (1, -1):
            return Selection.blocked(f"untagged stock change polarity for verb {verb!r}")
        if kind == "weekday-stock-fraction":
            if not 0.0 < ev.value <= 1.0:
                return Selection.blocked("weekday fractional change must lie in (0, 1]")
            delta = evaluate(
                f"{current} * {ev.value}",
                {},
                ctx.log,
                source="weekday-stock-fraction-delta",
            )
            if not math.isclose(delta, round(delta), abs_tol=1e-6):
                return Selection.blocked("fractional stock change is non-integer for discrete items")
            delta = float(round(delta))
        elif kind == "weekday-stock-delta":
            delta = evaluate(str(ev.value), {}, ctx.log, source="weekday-stock-abs-delta")
        else:
            ref_day = ev.marker.casefold()
            if ref_day not in balances:
                return Selection.blocked(f"referenced weekday {ref_day!r} has no prior recorded balance")
            if not 0.0 < ev.value <= 1.0:
                return Selection.blocked("backward weekday fraction must lie in (0, 1]")
            delta = evaluate(
                f"{balances[ref_day]} * {ev.value}",
                {},
                ctx.log,
                source="weekday-stock-ref-fraction-delta",
            )
            if not math.isclose(delta, round(delta), abs_tol=1e-6):
                return Selection.blocked("backward weekday fraction is non-integer for discrete items")
            delta = float(round(delta))

        op = "+" if sign == 1 else "-"
        current = evaluate(f"{current} {op} {delta}", {}, ctx.log, source="weekday-stock-day-balance")
        if current < 0:
            return Selection.blocked(f"stock balance on {day!r} would become negative")
        balances[day] = current

    return Selection(StockHistory(item, tuple(balances.items())), (opening, *(row[3] for row in events)))


def resolve_weekday_stock_balance(ctx, day_refs=()) -> Answer:
    weekday_keys = [
        r.key.casefold()
        for r in (day_refs or ())
        if ctx.reg.word_in_category(r.key.casefold(), "named_weekday")
    ]
    if len(set(weekday_keys)) != 1:
        return decline("weekday stock ask requires an explicit target weekday")
    target_day = weekday_keys[0]
    selected = select_stock_history(ctx)
    if selected.failure:
        return selected.decline()
    value = dict(selected.value.balances).get(target_day)
    if value is None:
        return decline(f"no stock balance recorded for {target_day!r}")
    item = selected.value.item
    return selected.project(
        ctx, "weekday-stock", value, f"{ctx.query['entity']!r}'s {item} balance on {target_day}", unit=item
    )


def resolve_annual_gift_accumulation(ctx, entity: str, measure: str, ask_verb: str) -> Answer | None:
    """Solve recurring annual gift schedule + end-of-period multiplicative bonus gift."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    scheds = [b for b in batches if b.kind == "annual-gift-schedule"]
    horizons = [b for b in batches if b.kind == "annual-gift-horizon" and b.entity == entity]
    bonuses = [b for b in batches if b.kind == "end-of-period-multiple-gift"]
    if not scheds and not horizons and not bonuses:
        return None
    if ctx.query.get("start_state") == "true" or not ctx.reg.word_in_category(ask_verb, "state"):
        return decline("the holding does not establish that activity or opening balance")

    if len(scheds) != 1 or len(horizons) != 1 or len(bonuses) != 1:
        return decline("annual gift accumulation requires one schedule, one horizon, and one bonus gift")
    sched, horizon, bonus = scheds[0], horizons[0], bonuses[0]

    asked_item = singular_form(ctx.reg, measure)
    if bonus.measure != asked_item:
        return decline(f"bonus gift item {bonus.measure!r} differs from asked item {asked_item!r}")

    span_years = duration_with_cadence(
        horizon.value, horizon.measure, horizon.container, ctx.reg, ctx.log, source="gift-horizon-periods"
    )
    bonus_years = duration_with_cadence(
        bonus.value, bonus.container, horizon.container, ctx.reg, ctx.log, source="gift-bonus-period-check"
    )
    if span_years is None or bonus_years is None or abs(span_years - bonus_years) > 1e-6:
        return decline("bonus gift timing disagrees with annual gift horizon")

    per_year = evaluate(f"{sched.value} + {sched.per_member}", {}, ctx.log, source="gift-per-year")
    accumulated = evaluate(f"{per_year} * {span_years}", {}, ctx.log, source="gift-accumulated")
    bonus_amt = evaluate(f"{accumulated} * {bonus.per_member}", {}, ctx.log, source="gift-bonus-amount")
    total = evaluate(f"{accumulated} + {bonus_amt}", {}, ctx.log, source="gift-final-total")

    ctx.log.consumed_batch_keys.update(b.key() for b in (sched, horizon, bonus))
    sentences = tuple(sorted({b.provenance.sentence for b in (sched, horizon, bonus)}))
    return Answer(
        "number",
        total,
        f"total {asked_item}s for {entity} after {span_years:g} {horizon.container}s and bonus gift",
        assumptions=(
            AnswerAssumption(
                "zero-opening-balance",
                f"The starting balance for {entity} ({asked_item}) was zero before the stated gifts.",
                sentences,
            ),
        ),
    )
