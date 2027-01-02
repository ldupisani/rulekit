"""Project earnings on one stated work schedule."""
from ....kernel.answer import AnswerAssumption
from ....kernel.composition_evidence import closed_evidence
from ....kernel.consumers import consumer
from ....kernel.evidence_contract import Evidence, evidence_selector
from ....kernel.evidence_selection import Selection, decline, unscoped
from ....kernel.model import BatchEvidence
from ....kernel.rate_calculation import apply_ratio, convert_exact_duration
from ....kernel.temporal import (
    PRESENT,
    factual_perspective,
    finite_source_agrees,
)


def _valid_schedule(ctx, wage):
    available = convert_exact_duration(1, wage.marker, wage.container, ctx.reg, ctx.log,
                                       source="work-period-length")
    return available is not None and 0 <= wage.per_member <= available and wage.value >= 0


def scheduled_earnings(ctx, wage):
    if not _valid_schedule(ctx, wage):
        return None
    return apply_ratio(wage.value, 1, wage.per_member, ctx.log, source="scheduled-earnings")


@evidence_selector(Evidence(("projected-pay",), (), supporting=("projected-tenure", "projected-savings-outlay")))
def schedule(ctx) -> Selection[BatchEvidence] | None:
    rows = [r for r in ctx.store.by_kind(BatchEvidence) if r.kind == "projected-pay"]
    if not rows:
        return None
    if len(rows) != 1 or unscoped(ctx):
        return Selection.blocked("one work schedule must match")
    row, = rows
    aux = ctx.match.slots.get("aux")
    evidence = list(ctx.store.by_kind(BatchEvidence))
    support = tuple(r for r in evidence if r is not row)
    operands = [(row, [row.value, row.per_member])]
    if support:
        if (len(support) != 2 or {r.kind for r in support} != {"projected-tenure", "projected-savings-outlay"}
                or any(r.entity_ref != row.entity_ref or r.provenance.sentence <= row.provenance.sentence
                       or r.kind == "projected-savings-outlay" and r.measure != row.measure for r in support)):
            return Selection.blocked("the additional evidence must describe the same worker and schedule")
        operands.extend((r, [] if r.kind == "projected-tenure" and r.marker != "explicit" else [r.value])
                        for r in support)
    if (row.entity_ref != ctx.query_reference() or not aux
            or factual_perspective(aux.surface, ctx.reg) != PRESENT
            or not finite_source_agrees(ctx, row, aux.surface)
            or not closed_evidence(ctx, evidence, operands)):
        return Selection.blocked("the current worker, schedule and period must agree")
    return Selection(row, (row,), support)


@consumer("schedule-basis", time_scoped=True, batch_kinds=(), fact_kinds=(),
          selectors=(schedule,), applicable=lambda s: any(
    b.kind == "projected-pay" for b in s.by_kind(BatchEvidence)),
    applicable_kinds=("projected-pay",),
)
def schedule_basis(ctx):
    selected = schedule(ctx)
    if not selected or selected.failure:
        return selected.decline() if selected else decline("no schedule")
    row = selected.value
    q = ctx.query
    if not _valid_schedule(ctx, row):
        return decline("work duration must fit its period")
    if q["role"] == "hours":
        verbs = [u.features.get("lemma") for r in ctx.premises
                 if r.sentence_index == row.provenance.sentence for u in r.units if u.sense() == "verb"]
        if q["period"] != row.marker or q["unit"] != row.container or verbs != [q["verb"]]:
            return decline("the scheduled work and duration basis must match")
        return selected.project(ctx, "scheduled-duration", row.per_member,
                                "Stated work duration in each period", unit=row.container)
    if q["unit"] != row.container:
        return decline("the wage basis must match")
    return selected.project(ctx, "scheduled-wage", row.value, "Stated pay per work unit", unit=row.measure)


def earnings_for_span(ctx, span):
    q = ctx.query
    selected = schedule(ctx)
    if not selected:
        return None
    if selected.failure:
        return selected.decline()
    row = selected.value
    amount = scheduled_earnings(ctx, row)
    if (amount is not None and q["span_unit"] == row.container
            and 0 < span <= row.per_member):
        assumption = AnswerAssumption(
            "paid-working-time", "Treat the requested interval as paid working time.",
            (row.provenance.sentence,))
        value = apply_ratio(row.value, 1, span, ctx.log, source="paid-working-time")
        return selected.project(ctx, "paid-working-time", value, assumption.description,
                                unit=row.measure, assumptions=(assumption,))
    if amount is None or row.marker != q["span_unit"] or span <= 0 or not float(span).is_integer():
        return decline("earnings require whole scheduled periods")
    value = apply_ratio(amount, 1, span, ctx.log, source="scheduled-periods")
    return selected.project(ctx, "scheduled-earnings", value,
                            "Scheduled pay per period times the requested periods", unit=row.measure)
