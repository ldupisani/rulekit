"""Sum explicit return-journey schedules, preserving modes and routes."""

from math import isfinite

from . import consumer
from ..composition_evidence import audit_document_evidence, expected_fact_values
from ..model import JourneyLeg, JourneySchedule
from ..rate_calculation import apply_rate, convert_duration
from ..resource_equations import resource_residual


@consumer("journey-duration", batch_kinds=(), fact_kinds=("JourneyLeg", "JourneySchedule"))
def consume(ctx):
    from ..answer import Answer, AnswerAssumption, AnswerProof, ProofStep, SemanticNode

    def decline(reason):
        return Answer("decline", None, reason)

    legs = list(ctx.store.by_kind(JourneyLeg))
    schedules = list(ctx.store.by_kind(JourneySchedule))
    named = [ctx.query[key] for key in ("first_mode", "second_mode") if ctx.query.get(key)]
    modes = set(named) if named else {leg.mode for leg in legs}
    selected = ctx.query.get("mode")
    if selected and selected not in modes:
        return decline("the requested travel mode needs a stated schedule")
    if (not modes or len(set(named)) != len(named)
            or len(legs) != len(modes) or len(schedules) != len(modes)):
        return decline("each requested mode needs one one-way duration and one return schedule")
    destination = ctx.query.get("destination", legs[0].destination)
    unit = ctx.query.get("unit") or next(f.unit for f in legs if f.mode == selected)
    if ({f.mode for f in legs} != modes or {f.mode for f in schedules} != modes
            or any(f.entity != ctx.query["entity"] or f.destination != destination
                   or f.provenance.assumption for f in (*legs, *schedules))):
        return decline("journeys must identify the same participant, destination and requested modes")
    if any(not isfinite(f.value) or f.value <= 0 for f in (*legs, *schedules)):
        return decline("journey durations and frequencies must be positive")
    if any(s.legs != 2 or not float(s.value).is_integer()
           or s.period != ctx.query["period"] for s in schedules):
        return decline("the return counts must be whole and explicitly cover the requested period")
    expected = expected_fact_values((*legs, *schedules))
    audit_decline = audit_document_evidence(
        ctx,
        expected,
        uncovered_reason="a journey has an unread route, event, or condition",
        missing="a stated amount lies outside the journey schedules",
        duplicate="journey evidence repeats a source amount",
    )
    if audit_decline is not None:
        return audit_decline
    totals = []
    details = []
    for schedule in schedules:
        if selected and schedule.mode != selected:
            continue
        leg = next(f for f in legs if f.mode == schedule.mode)
        if not ctx.reg.word_in_category(leg.unit, "duration_measure"):
            return decline("a one-way journey needs a duration unit")
        occurrences = apply_rate(schedule, schedule.legs, ctx.log, source="journey-directions")
        elapsed = apply_rate(leg, occurrences, ctx.log, source="repeated-journey-duration")
        converted = convert_duration(elapsed, leg.unit, unit, ctx.reg, ctx.log,
                                     source="journey-duration-unit")
        if converted is None:
            return decline("the journey duration cannot be converted to the asked unit")
        totals.append(converted)
        details.append(f"{schedule.mode}: {occurrences:g} one-way legs, {converted:g} {unit}")
    total = resource_residual(totals, [], ctx.log, source="combined-journey-duration")
    ctx.log.consumed_journey_keys.update(f.key() for f in (*legs, *schedules))
    detail = "; ".join(details) + ". Uses each stated one-way duration for both legs of its explicit return trip."
    node = SemanticNode("journey-duration", (("entity", ctx.query["entity"]),
                         ("destination", destination), ("period", ctx.query["period"]),
                         ("unit", unit)))
    return Answer("number", total, detail, proof=AnswerProof(node, (
        ProofStep("mode-scoped-return-schedules", node, tuple(legs + schedules), detail),)),
        assumptions=(AnswerAssumption("equal-return-leg-duration",
            "Each stated one-way duration applies to both legs of its return trip.",
            tuple(sorted({r.provenance.sentence for r in legs}))),))
