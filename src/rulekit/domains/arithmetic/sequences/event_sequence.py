"""Sum an explicitly bounded event-result progression from its initial term."""

from collections import Counter, defaultdict
from math import isfinite

from ....kernel.affine_sequence import affine_terms_from_first
from ....kernel.answer import Answer
from ....kernel.composition_evidence import closed_evidence, finish_batch_answer
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.model import BatchEvidence
from ....kernel.numeric_evidence import audit_numeric_mentions
from ....kernel.ordinals import ordinal_index
from ....kernel.predicate_compatibility import predicates_compatible
from ....kernel.rate_calculation import convert_exact_duration
from ....kernel.source_coverage import uncovered_document_units


@consumer(
    "event-sequence-total",
    applicable=lambda s: any(b.kind in {"event-seed", "periodic-skill-step"} for b in s.by_kind(BatchEvidence)),
    batch_kinds=(
        "event-percent-step", "event-reference", "event-seed", "event-step",
        "periodic-skill-start", "periodic-skill-step",
    ),
    fact_kinds=(),
    supporting_kinds=("periodic-skill-context",),
    applicable_kinds=("event-seed", "periodic-skill-step"),
)
def consume(ctx):
    if ctx.query.get("mode") == "capability":
        return _periodic_capability(ctx)
    def decline(reason):
        return Answer("decline", None, reason)

    rows = list(ctx.store.by_kind(BatchEvidence))
    by = {
        "event-seed": [r for r in rows if r.kind == "event-seed"],
        "event-step": [r for r in rows if r.kind in {"event-step", "event-percent-step"}],
    }
    references = [r for r in rows if r.kind == "event-reference"]
    if (
        len(rows) != 2 + len(references)
        or any(len(v) != 1 for v in by.values())
        or ctx.store.collisions
        or ctx.store.quarantined
    ):
        return decline("one initial event and one recurrence are required")
    first = by["event-seed"][0]
    step = by["event-step"][0]
    term = ctx.query.get("index")
    if term is not None:
        ordinal = ordinal_index(term, ctx.reg)
        if ordinal is None or ordinal < 1 or not step.marker.strip():
            return decline("one identified event in an explicit projection is required")
        count = ordinal - 1
    else:
        count = float(ctx.query["count"])
    if (
        any(b.provenance.assumption for b in rows)
        or first.provenance.sentence >= step.provenance.sentence
        or any(
            b.entity != ctx.query["event"] or b.measure != ctx.query["item"]
            for b in rows
        )
        or not predicates_compatible(first.verb, ctx.query["effect"], first.measure, ctx.reg)
        or not predicates_compatible(first.verb, step.verb or step.attribute, first.measure, ctx.reg)
        or not isfinite(count)
        or count < 0
        or not count.is_integer()
        or not isfinite(first.value)
        or first.value < 0
        or not float(first.value).is_integer()
    ):
        return decline(
            "the projected sequence must describe one result and an integral event count"
        )
    expected = defaultdict(Counter)
    expected[first.provenance.sentence][first.value] += 1
    expected[step.provenance.sentence][step.value] += 1
    if term is None:
        expected[ctx.question.sentence_index][count] += 1
    # Nominal references retain their source numeric representation for the
    # audit; they are not recurrence operands or additional events.
    for reference in references:
        if (
            reference.provenance.sentence != step.provenance.sentence
            or reference.value != 1
        ):
            return decline("an event reference must belong to its recurrence")
        expected[reference.provenance.sentence][reference.value] += 1
    if uncovered_document_units(
        ctx.premises, ctx.question, ctx.match.consumed
    ) or audit_numeric_mentions(
        (*ctx.premises, ctx.question),
        expected,
        missing="missing",
        duplicate="duplicate",
    ):
        return decline(
            "the sequence must account for every condition and source number"
        )
    factor = step.value
    if step.kind == "event-percent-step":
        if not isfinite(step.value) or step.value < 0:
            return decline("a proportional increase must be finite and nonnegative")
        factor = evaluate("1 + increase", {"increase": step.value}, ctx.log,
                          source="event-relative-increase-factor")
    terms = affine_terms_from_first(first.value, int(count) + 1, factor, 0, ctx.log)
    projected = bool(step.marker.strip())
    if terms is None or (not projected and any(not float(v).is_integer() for v in terms)):
        return decline("the recurrence must produce finite whole-number event results")
    value = terms[-1] if term is not None else evaluate(
        " + ".join(str(v) for v in terms), {}, ctx.log, source="event-sequence-total"
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in rows)
    return Answer(
        "number",
        value,
        ("Select the specified event from the explicitly projected progression."
         if term is not None else
         "Sum the initial event and every explicitly projected subsequent event without rounding."
         if projected else "Sum the initial event and every explicitly requested subsequent event."),
    )


def _periodic_capability(ctx):
    def decline(reason):
        return Answer("decline", None, reason)

    rows = list(ctx.store.by_kind(BatchEvidence))
    starts = [row for row in rows if row.kind == "periodic-skill-start"]
    increments = [row for row in rows if row.kind == "periodic-skill-step"]
    contexts = [row for row in rows if row.kind == "periodic-skill-context"]
    if len(starts) != 1 or len(increments) != 1 or len(contexts) > 1 or len(rows) != 2 + len(contexts):
        return decline("a capability projection needs one start and one recurrence")
    start, step = starts[0], increments[0]
    actor = ctx.query_reference()
    if (actor is None or not actor.resolved or any(row.entity_ref != actor for row in rows)
            or any((row.verb, row.measure) != (ctx.query["effect"], ctx.query["item"]) for row in (start, step))
            or step.provenance.assumption or any(row.provenance.assumption for row in contexts)
            or any(ctx.reg.verb_lemmas.get(row.attribute, row.attribute) != start.verb
                   or row.verb != start.acquisition for row in contexts)
            or not closed_evidence(ctx, rows, [(start, [start.value, start.subtotal]), (step, [step.value])])):
        return decline("the task, participant, starting count and training duration must agree")
    periods = convert_exact_duration(start.subtotal, start.marker, step.marker, ctx.reg, ctx.log,
                                     source="capability-completed-periods")
    if periods is None or periods < 0 or not float(periods).is_integer():
        return decline("the training span needs a whole number of recurrence periods")
    value = evaluate("start + periods * delta",
                     dict(start=start.value, periods=periods, delta=step.sign * step.value),
                     ctx.log, source="periodic-capability")
    if value < 0 or not isfinite(value) or not float(value).is_integer():
        return decline("the projected capability must be a nonnegative whole count")
    return finish_batch_answer(ctx, rows, value, "apply one stated change per completed period after the starting count")
