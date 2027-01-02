"""Exact activity total over an explicitly enumerated set of periods."""

from __future__ import annotations

from . import ConsumerContext, consumer
from ..event_evidence import ONE_ITEM_PER_RECIPIENT, inferred_from_recipients


def event_total_answer(value, reason, quantities):
    """A count of people is explicit. Its conversion to goods is defeasible."""
    from ..answer import Answer, AnswerAssumption, AnswerProof, ProofStep, SemanticNode

    quantities = tuple(quantities)
    if any(q.provenance.outside_event_frames for q in quantities):
        reason += " (reported count only, outside the applicable event frame)"
    inferred = [q for q in quantities if inferred_from_recipients(q)]
    if not inferred:
        proof = None
        if quantities and all(q.provenance.sentence >= 0 for q in quantities):
            first = quantities[0]
            node = SemanticNode("event-total", (
                ("entity", first.entity), ("verb", first.verb),
                ("unit", first.measure.split("[", 1)[0]), ("value", value),
            ))
            proof = AnswerProof(node, (ProofStep("event-total", node, quantities),))
        return Answer("number", value, reason, proof=proof)
    if any(not float(q.value).is_integer() for q in inferred):
        return Answer("decline", None, "the assumed transfer does not yield whole item counts")
    assumption = AnswerAssumption(
        ONE_ITEM_PER_RECIPIENT,
        "Each counted recipient received one item in the initial transfer.",
        tuple(sorted({q.provenance.sentence for q in inferred})),
    )
    return Answer("number", value, reason, assumptions=(assumption,))


@consumer("event-period-total", time_scoped=True, batch_kinds=(), fact_kinds=("Quantity",))
def event_period_total(ctx: ConsumerContext):
    """Sum one entity's event quantities in every and only named period.

    The ask consumes the complete period enumeration, so the ordinary
    single-time origo deliberately has nothing left to arbitrate. This
    consumer therefore owns the list boundary: every requested period must
    have direct event evidence, untimed events do not qualify, and activity
    outside the requested periods is ignored.
    """

    from ..answer import Answer
    from ..evaluate import evaluate
    from ..measures import _resolve_measure
    from ..model import Quantity

    entity = ctx.query["entity"]
    measure = ctx.query["measure"]
    verb = ctx.query["verb"]
    raw_periods = ctx.query.get("periods")
    if (
        not isinstance(raw_periods, list)
        or len(raw_periods) < 2
        or not all(
            isinstance(period, str) and period for period in raw_periods
        )
        or len(set(raw_periods)) != len(raw_periods)
    ):
        return Answer(
            "decline",
            None,
            "an event-period total needs two or more distinct named periods",
        )

    singular = _resolve_measure(
        measure,
        ctx.store,
        ctx.reg,
        journal=ctx.log.journal,
        entity=entity,
        event_verb=verb,
    )
    if singular is None:
        return Answer(
            "decline",
            None,
            f"measure {measure!r} is ambiguous across the facts",
        )

    periods = set(raw_periods)
    matching = [
        quantity
        for quantity in ctx.store.by_kind(Quantity)
        if quantity.entity == entity
        and quantity.measure == singular
        and quantity.verb == verb
        and quantity.time in periods
    ]
    if any(quantity.is_state for quantity in matching):
        return Answer(
            "decline",
            None,
            "a period activity total requires event evidence, not snapshots",
        )

    evidenced = {quantity.time for quantity in matching}
    missing = [period for period in raw_periods if period not in evidenced]
    if missing:
        return Answer(
            "decline",
            None,
            "no direct event evidence for requested period(s): "
            + ", ".join(missing),
        )

    value = evaluate(
        " + ".join(str(quantity.value) for quantity in matching),
        {},
        ctx.log,
        source="event-period-total",
    )
    return event_total_answer(
        value,
        f"Σ {verb!r} events for {entity!r}/{singular!r} over {raw_periods}",
        matching,
    )
