"""Keep completed tasks, scheduled pay and conditional travel distinct."""
from ..answer import AnswerAssumption
from ..composition_evidence import closed_evidence
from ..evaluate import evaluate
from ..evidence_selection import Selection
from ..model import JourneyPace, Rate
from ..rate_calculation import apply_rate, convert_exact_duration
from ..reference_identity import reference_from_unit
from ..temporal import PAST, PRESENT, factual_perspective, finite_source_agrees, logic_perspective
from .stated import decline, unscoped


def completed_interval(ctx) -> Selection[Rate] | None:
    """An elapsed task has a finite duration predicate and two stated operands."""
    if not ctx.match:
        return None
    q = ctx.query
    aux = ctx.match.slots.get("aux")
    if not aux or factual_perspective(aux.surface, ctx.reg) != PAST:
        return None
    rows = [r for r in ctx.store.by_kind(Rate)
            if r.numerator is not None and r.denominator is not None]
    if not rows:
        return None
    heads = [(r, u) for r in rows for p in ctx.premises
             if p.sentence_index == r.provenance.sentence for u in p.units
             if u.sense() == "verb" and ctx.reg.unit_in_category(u, "duration_verb")]
    if not heads:
        return None
    if len(heads) != 1 or unscoped(ctx):
        return Selection.blocked("the interval needs one completed task")
    (row, head), = heads
    actor = ctx.query_reference()
    outputs = [reference_from_unit(u) for p in ctx.premises
               if p.sentence_index == row.provenance.sentence for u in p.units
               if u.features.get("lemma") == row.measure and u.features.get("value") == row.numerator]
    if (logic_perspective(head.surface, ctx.reg) != PAST or row.provenance.modal
            or not actor or not actor.resolved or actor.described or actor.head != row.entity
            or len(outputs) != 1 or outputs[0].described or q.get("measure_qualifier")
            or row.verb != q.get("verb") or row.measure != q["measure"]
            or row.denominator <= 0
            or not closed_evidence(ctx, rows, [(row, [row.numerator, row.denominator])])):
        return Selection.blocked("a general rate does not establish the requested completed event")
    return Selection(row, (row,))


def observed_interval(ctx) -> Selection[Rate] | None:
    """Bind the two operands of a directly asserted output-in-duration clause."""
    aux = ctx.match.slots.get("aux") if ctx.match else None
    if not aux or factual_perspective(aux.surface, ctx.reg) != PRESENT:
        return None
    rows = [r for r in ctx.store.by_kind(Rate) if r.numerator is not None and r.denominator is not None]
    if len(rows) != 1 or len(ctx.store.facts) != 1:
        return None
    row, = rows
    if (row.verb != ctx.query.get("verb") or ctx.query.get("measure") not in (row.measure, row.per)
            or not ctx.reg.word_in_category(row.per, "duration_measure")):
        return None
    actor = ctx.query_reference()
    if (unscoped(ctx) or not actor or actor.described or row.entity != actor.head
            or not actor.resolved or row.denominator <= 0 or row.numerator < 0
            or ctx.query.get("measure_qualifier") or not finite_source_agrees(ctx, row, aux.surface)):
        return Selection.blocked("the interval needs an exact subject, predicate and amount")
    covered = {}
    if row.provenance.source == "fold":
        from ..source_coverage import interval_source_units
        index = row.provenance.sentence
        covered[index] = interval_source_units(ctx.premises[index], row, actor, ctx.reg)
        if not covered[index]:
            return Selection.blocked("the rate must describe a single observed interval")
    if not closed_evidence(ctx, rows, [(row, [row.numerator, row.denominator])], covered=covered):
        return Selection.blocked("the observed interval has an unread restriction")
    return Selection(row, (row,))


def interval_answer(ctx, *, average):
    interval = completed_interval(ctx)
    if interval is None:
        interval = observed_interval(ctx)
        if interval and not interval.failure and not average:
            row = interval.value
            if row.provenance.source != "fold":
                return None
            assumption = AnswerAssumption(
                "described-activity-interval", "Use the single stated batch and its duration.",
                (row.provenance.sentence,))
            # Verify both operands of the observed rate even when only one
            # is requested. Neither extrapolation nor a repeat is implied.
            if apply_rate(row, 1, ctx.log, source="observed-interval-rate") != row.value:
                return decline("the stated output and duration disagree with the rate")
            measure = ctx.query["measure"]
            value = row.numerator if measure == row.measure else row.denominator
            return interval.project(ctx, "observed-interval", value, assumption.description,
                                    unit=measure, assumptions=(assumption,))
    if interval is None:
        return None
    if interval.failure:
        return interval.decline()
    row = interval.value
    if average:
        if row.per != ctx.query["per"] or row.measure != ctx.query["measure"]:
            return decline("the requested average needs a matching duration basis")
        value = apply_rate(row, 1, ctx.log, source="elapsed-task-average")
        return interval.project(ctx, "interval-average", value, "Output divided by elapsed duration",
                                unit=f"{row.measure}/{row.per}")
    value = evaluate("count", {"count": row.numerator}, ctx.log, source="completed-output")
    return interval.project(ctx, "completed-output", value, "Output of the completed task", unit=row.measure)


def special_span(ctx):
    q = ctx.query
    if not q.get("span_unit") or not ctx.match:
        return None
    span = ctx.query_number("span_value")
    if q["measure"] == "currency" and ctx.reg.word_in_category(q.get("verb", ""), "wage_verb"):
        from . import project_from
        return project_from("rate-span", ctx, span, role="scheduled-pay")
    aux = ctx.match.slots.get("aux")
    if not aux or not ctx.reg.unit_in_category(aux, "ability_modal") or not ctx.store.by_kind(JourneyPace):
        return None
    from .stated_observations import select_pace
    pace = select_pace(ctx, aux.features.get("lemma"))
    if (not pace or unscoped(ctx) or span <= 0 or pace.measure != q["measure"]
            or not closed_evidence(ctx, [pace], [(pace, [pace.value])])):
        return decline("a capability needs one matching pace, traveller and mode")
    duration = convert_exact_duration(span, q["span_unit"], pace.per, ctx.reg, ctx.log, source="pace-time")
    if duration is None:
        return decline("the duration cannot be converted to the stated pace basis")
    value = apply_rate(pace, duration, ctx.log, source="conditional-distance")
    ctx.log.consumed_journey_keys.add(pace.key())
    assumption = AnswerAssumption("sustained-travel-pace", "Maintain the stated pace throughout the interval.",
                                  (pace.provenance.sentence,))
    return Selection(pace, (pace,)).project(ctx, "possible-distance", value, assumption.description,
                                            unit=pace.measure, assumptions=(assumption,))
