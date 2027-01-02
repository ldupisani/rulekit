"""Sum per-occurrence extents over identified activities, participants or series."""
from ....kernel.affine_graph import AffineError, dependency_graph
from ....kernel.answer import Answer
from ....kernel.composition_evidence import closed_batch_rows, finish_batch_answer
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.model import BatchEvidence
from ....kernel.rate_calculation import convert_exact_duration
from ....kernel.reference_bindings import referenced_forms_agree
from ....kernel.resource_equations import resource_residual
from ....kernel.source_coverage import covered_temporal_annotation


def _duration(ctx, value, unit):
    return convert_exact_duration(value, unit, ctx.query["unit"], ctx.reg, ctx.log, source="activity-duration-unit")


@consumer("time-on-target",
    batch_kinds=("recurring-session",),
    fact_kinds=(),
)
def session_time(ctx):
    rows = closed_batch_rows(ctx, {"recurring-session": lambda r: ("value", "per_member") if r.attribute == "repeated" else ("value",)})
    if (not rows or ctx.query["owner"] != ctx.query["who"]
            or any(r.entity_ref != ctx.query_reference("who") or r.container != ctx.query["target"]
                   or r.marker != ctx.query["period"] or r.provenance.assumption
                   or r.per_member <= 0 or not float(r.per_member).is_integer() for r in rows)):
        return Answer("decline", None, "the activities must share the requested participant, target and period")
    durations = []
    for r in rows:
        value = _duration(ctx, r.value, r.measure)
        if value is None:
            return Answer("decline", None, "the session and requested unit must both measure duration")
        durations.append(evaluate("duration * repeats", dict(duration=value, repeats=r.per_member), ctx.log, source="repeated-session"))
    total = resource_residual(durations, [], ctx.log, source="session-total")
    return finish_batch_answer(ctx, rows, total, "sum the repeated session durations in the requested unit")


@consumer("installment-duration-total",
    batch_kinds=("installment-count", "installment-duration", "relative-named-extent"),
    fact_kinds=(),
)
def installment_time(ctx):
    rows = closed_batch_rows(ctx, {"installment-count": ("value",), "installment-duration": ("value",),
                                  "relative-named-extent": ("value",)})
    if not rows:
        return Answer("decline", None, "every named series needs a count and a per-installment duration")
    counts = [r for r in rows if r.kind == "installment-count"]
    lengths = [r for r in rows if r.kind == "installment-duration"]
    relatives = [r for r in rows if r.kind == "relative-named-extent"]
    titles = {r.container for r in counts}
    if (not counts or len({r.entity_ref for r in counts}) != 1 or len(titles) != len(counts)
            or len({r.measure for r in counts}) != 1 or len(lengths) + len(relatives) != len(titles)
            or {r.entity for r in lengths + relatives} != titles
            or any(r.verb != ctx.query["verb"] or not float(r.value).is_integer() for r in counts)
            or ctx.query.get("who", counts[0].entity) != counts[0].entity
            or any(r.provenance.assumption for r in rows)):
        return Answer("decline", None, "one participant and a matching length for every series are required")
    form = ctx.query.get("form")
    if form and not referenced_forms_agree(ctx.premises, counts[0].entity_ref, ctx.reg, additional=(form,)):
        return Answer("decline", None, "the question must refer to the participant consuming the installments")
    if ctx.query.get("medium") and not ctx.reg.word_in_category(ctx.query["verb"], "media_viewing_action"):
        return Answer("decline", None, "the activity must agree with the requested viewing medium")
    anchors = [(r.entity, _duration(ctx, r.value, r.measure)) for r in lengths]
    if any(v is None for _, v in anchors):
        return Answer("decline", None, "the lengths need compatible duration units")
    try:
        graph = dependency_graph(anchors, [(r.entity, r.container, r.value, 0) for r in relatives], ctx.log)
        value = graph.linear([(r.container, r.value) for r in counts])
    except AffineError as exc:
        return Answer("decline", None, str(exc))
    return finish_batch_answer(ctx, rows, value, "sum each installment count times its series duration")


@consumer("group-task-time",
    batch_kinds=("task-difference", "task-duration", "task-recurrence"),
    fact_kinds=(),
)
def group_time(ctx):
    size = float(ctx.query["size"])
    rows = closed_batch_rows(ctx, {"task-duration": ("value",), "task-difference": ("value",),
                                  "task-recurrence": ("value",)}, question_values=(size,))
    if not rows:
        return Answer("decline", None, "a complete set of task times and a shared schedule are required")
    periods = [r for r in rows if r.kind == "task-recurrence"]
    people = [r for r in rows if r.kind != "task-recurrence"]
    participants = {r.entity for r in people}
    if (len(periods) != 1 or size != len(participants) or len(people) != size
            or periods[0].measure != ctx.query["target"] or periods[0].marker != ctx.query["period"]
            or periods[0].value <= 0 or not float(periods[0].value).is_integer()
            or any(r.verb != ctx.query["verb"] for r in rows)
            or any(r.container != ctx.query["target"] or r.provenance.assumption for r in people)):
        return Answer("decline", None, "each participant must perform the same task on the stated schedule")
    anchors, relations = [], []
    for r in people:
        amount = _duration(ctx, r.value, r.measure)
        if amount is None:
            return Answer("decline", None, "all comparisons must measure duration")
        if r.kind == "task-duration":
            anchors.append((r.entity, amount))
        else:
            relations.append((r.entity, r.marker, 1, r.sign * amount))
    try:
        graph = dependency_graph(anchors, relations, ctx.log)
        if any(graph.value(name) < 0 for name in participants):
            return Answer("decline", None, "a task duration would be negative")
        total = graph.linear([(name, periods[0].value) for name in sorted(participants)])
    except AffineError as exc:
        return Answer("decline", None, str(exc))
    return finish_batch_answer(ctx, rows, total, "sum each participant's time for every scheduled occurrence")


@consumer("total-traversed-segments",
    batch_kinds=("route-extent", "traversal-count"),
    fact_kinds=(),
)
def traversals(ctx):
    periods = {(r.provenance.sentence, r.marker) for r in ctx.store.by_kind(BatchEvidence)
               if r.kind == "traversal-count"}
    annotations = [f for f in ctx.store.facts
                   if covered_temporal_annotation(f, ctx.premises, ctx.query["entity"], periods)]
    rows = closed_batch_rows(ctx, {"route-extent": ("value",), "traversal-count": ("value", "per_member")},
                             annotations=annotations)
    if not rows:
        return Answer("decline", None, "the route and all counted traversals must be identified")
    legs = [r for r in rows if r.kind == "traversal-count"]
    routes = [r for r in rows if r.kind == "route-extent"]
    period_modifiers = {r.verb for r in legs} | {ctx.query.get("period_description", "")}
    if (not legs or len(routes) > 1 or len({r.attribute for r in legs}) != len(legs)
            or any(r.entity != ctx.query["entity"] or r.measure != ctx.query["unit"]
                   or r.container != ctx.query["path"] or r.provenance.assumption for r in rows)
            or any(r.marker != ctx.query["period"] or not float(r.per_member).is_integer()
                   or not float(r.value).is_integer() for r in legs)
            or any(m and not ctx.reg.word_in_category(m, "individual_period_modifier") for m in period_modifiers)
            or any(r.verb != ctx.query["verb"] or any(leg.value != r.value for leg in legs) for r in routes)):
        return Answer("decline", None, "the segments, route, walker and reporting period must agree")
    extents = [evaluate("extent * count", dict(extent=r.value, count=r.per_member), ctx.log,
                        source="directed-traversal-extent") for r in legs]
    value = resource_residual(extents, [], ctx.log, source="total-path-traversed")
    return finish_batch_answer(ctx, rows, value, "sum the segments traversed in both directions")
