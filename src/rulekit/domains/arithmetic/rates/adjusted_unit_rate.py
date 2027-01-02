"""Normalize an explicitly adjusted numerator and work duration to a unit rate."""

from ....kernel.answer import Answer
from ....kernel.composition_evidence import closed_evidence, finish_batch_answer
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.model import BatchEvidence
from ....kernel.predicate_compatibility import predicates_compatible
from ....kernel.projection_proof import projection, step
from ....kernel.rate_calculation import convert_duration, convert_units
from ....kernel.reference_identity import constrains


@consumer(
    "adjusted-unit-rate",
    applicable=lambda s: any(
        r.kind == "adjusted-rate-base" for r in s.by_kind(BatchEvidence)
    ),
    batch_kinds=("adjusted-rate-base", "adjusted-rate-increment"),
    fact_kinds=(),
    supporting_kinds=("adjusted-rate-context",),
    applicable_kinds=("adjusted-rate-base",),
)
def consume(ctx):
    rows = list(ctx.store.by_kind(BatchEvidence))
    base = [r for r in rows if r.kind == "adjusted-rate-base"]
    extra = [r for r in rows if r.kind == "adjusted-rate-increment"]
    context = [r for r in rows if r.kind == "adjusted-rate-context"]

    def fail(s):
        return Answer("decline", None, s)

    if (
        len(base) != 1
        or len(extra) != 1
        or len(context) > 1
        or len(rows) != 2 + len(context)
    ):
        return fail(
            "one base and one explicit numerator-and-duration adjustment are required"
        )
    base, extra = base[0], extra[0]
    election = ctx.local_clause("bonus-election", "goal") if ctx.query.get("other") else None
    if (
        (ctx.query.get("other") and election is None)
        or not constrains(ctx.query_reference(), base.entity_ref)
        or not constrains(
            ctx.query_reference("other") or ctx.query_reference(), base.entity_ref
        )
        or any(r.entity_ref != base.entity_ref or r.provenance.assumption for r in rows)
        or base.marker != extra.marker
        or not predicates_compatible(base.verb, extra.verb, base.measure, ctx.reg)
    ):
        return fail(
            "the elected adjustment must belong to the same participant and workday"
        )
    amount = convert_units(
        extra.value,
        extra.measure,
        base.measure,
        ctx.reg,
        ctx.log,
        source="adjusted-output-unit",
    )
    duration = convert_duration(
        extra.per_member,
        extra.container,
        base.container,
        ctx.reg,
        ctx.log,
        source="adjusted-duration-unit",
    )
    if amount is None or duration is None:
        return fail("both adjusted units must be compatible and duration positive")
    combined = evaluate("base + extra", dict(base=base.per_member, extra=duration),
                        ctx.log, source="adjusted-duration")
    total_duration = convert_duration(
        combined,
        base.container,
        ctx.query["unit"],
        ctx.reg,
        ctx.log,
        source="adjusted-rate-denominator",
    )
    if total_duration is None or total_duration <= 0:
        return fail("both adjusted units must be compatible and duration positive")
    if not closed_evidence(
        ctx,
        rows,
        [
            (base, [base.value, base.per_member]),
            (extra, [extra.value, extra.per_member]),
            *((r, []) for r in context),
        ],
        additional_kinds=("attributive_count",),
    ):
        return fail("all base amounts, adjustments and conditions must be explained")
    pay = evaluate("base + extra", dict(base=base.value, extra=amount),
                   ctx.log, source="adjusted-compensation")
    value = evaluate(
        "pay / duration",
        dict(pay=pay, duration=total_duration),
        ctx.log,
        source="adjusted-unit-rate",
    )
    worker = base.entity_ref.display()
    steps = [
        step("base-work-period", base, worker=worker, period=base.marker,
             pay=base.value, currency=base.measure, duration=base.per_member, unit=base.container),
        step("work-adjustment", extra, *context, clause=election, worker=worker,
             period=extra.marker, pay=extra.value, currency=extra.measure,
             duration=extra.per_member, unit=extra.container),
        step("adjusted-compensation", base, extra, base=base.value, extra=amount,
             currency=base.measure, value=pay),
        step("adjusted-duration", base, extra, base=base.per_member, extra=duration,
             combined=combined, source_unit=base.container, unit=ctx.query["unit"], value=total_duration),
        step("adjusted-unit-rate", base, extra, pay=pay, duration=total_duration,
             currency=base.measure, per=ctx.query["unit"], value=value),
    ]
    return finish_batch_answer(
        ctx,
        rows,
        value,
        f'{base.measure} per {ctx.query["unit"]}, including both the extra pay and the longer workday',
        proof=projection(ctx, steps, worker=worker, period=base.marker, per=ctx.query["unit"]),
    )
