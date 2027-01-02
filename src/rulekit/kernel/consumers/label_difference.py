"""Compare two labelled measures on the same time-filtered holder."""

from __future__ import annotations

from . import ConsumerContext, consumer


def directed_difference(ctx: ConsumerContext, a: tuple[str, float], b: tuple[str, float], *, source: str):
    """Order two resolved (label, amount) pairs by the question's polarity."""
    from ..answer import Answer
    from ..evaluate import evaluate
    from ..totals import _sign

    # The result is still the distance between these two labels. Direction
    # constrains which observed ordering can support that distance.
    sign = _sign(ctx.query.get("evidence_direction", ""), ctx.reg, strict=True)
    if not sign or a[0] == b[0]:
        return Answer("decline", None, "a directed comparison needs two distinct labels and a direction")
    (left, high), (right, low) = (a, b) if sign > 0 else (b, a)
    if high < low:
        return Answer("decline", None, "the measured totals contradict the comparative direction")
    diff = evaluate(f"{high} - {low}", {}, ctx.log, source=source)
    return Answer("number", diff, f"{left!r} ({high:g}) minus {right!r} ({low:g})")


@consumer("label-difference", time_scoped=True, batch_kinds=(
    "qualified-pack-lot", "cohort-fraction-share", "cohort-total-count",
))
def label_difference(ctx: ConsumerContext):
    from ..answer import Answer
    from ..model import Quantity
    from ..ratio_and_class_partitions import resolve_partition_class_difference
    from ..tiered_capacities_fleets import resolve_qualified_pack_difference
    from ..totals import _entity_total, _verb_total

    pack_diff = resolve_qualified_pack_difference(ctx)
    if pack_diff is not None:
        return pack_diff
    part_diff = resolve_partition_class_difference(ctx)
    if part_diff is not None:
        return part_diff

    measure_a = ctx.reg.plural_to_singular.get(ctx.query["a"], ctx.query["a"])
    measure_b = ctx.reg.plural_to_singular.get(ctx.query["b"], ctx.query["b"])
    slot_a = ctx.match.slots.get("a") if ctx.match else None
    slot_b = ctx.match.slots.get("b") if ctx.match else None
    qual_a = slot_a.features.get("qualifier") if slot_a is not None else None
    qual_b = slot_b.features.get("qualifier") if slot_b is not None else None
    if measure_a == measure_b and qual_a != qual_b:
        return Answer(
            "decline", None,
            f"cannot compare differently qualified variants ({qual_a!r} vs {qual_b!r}) of {measure_a!r} as unqualified totals",
        )
    entities_a = sorted(
        {q.entity for q in ctx.store.by_kind(Quantity) if q.measure == measure_a}
    )
    entities_b = sorted(
        {q.entity for q in ctx.store.by_kind(Quantity) if q.measure == measure_b}
    )
    # A named holder constrains both operands. The reference-scoped
    # store has already filtered owners, labels and qualified rivals.
    holder = ctx.query.get("holder")
    if holder is not None:
        if holder not in entities_a or holder not in entities_b:
            return Answer("decline", None, "the requested holder needs both measures")
    elif len(entities_a) != 1 or len(entities_b) != 1 or entities_a != entities_b:
        return Answer(
            "decline", None,
            f"{measure_a!r}/{measure_b!r} need exactly one SHARED holder "
            f"— found {entities_a} / {entities_b}",
        )
    else:
        (holder,) = entities_a
    # A retained list governs its question even when the reference filter
    # removed every member. Ordinary conditionals can still supply one term.
    for premise in ctx.premises:
        if premise.assumption and ctx.reg.has_retained_introduction(premise.text):
            local = {q.measure for q in ctx.store.by_kind(Quantity)
                     if q.entity == holder and q.provenance.assumption
                     and q.provenance.sentence == premise.sentence_index}
            if not {measure_a, measure_b} <= local:
                return Answer("decline", None, "the question-local inventory needs both measures on this holder")
    # STATE vs ACTIVITY, mirroring the `difference` consumer's own split: a
    # stative ask totals HOLDINGS, an event ask totals that VERB's
    # occurrences ("selling is not owning"). SVAMP asks the SAME baker
    # premises both ways — "did baker SELL?" (11) vs "did baker MAKE?" (78)
    # — so the ask verb is the ONLY thing separating those golds, and this
    # consumer was ignoring it. Default 'have' keeps every pre-existing
    # call site on the stative branch unchanged.
    ask_verb = ctx.query.get("verb", "have")
    if ask_verb in ("have", "be") or ctx.reg.word_in_category(ask_verb, "state"):
        ta = _entity_total(ctx.store, ctx.reg, holder, measure_a, ctx.log)
        tb = _entity_total(ctx.store, ctx.reg, holder, measure_b, ctx.log)
    else:
        ta = _verb_total(ctx.store, holder, measure_a, ask_verb, ctx.log)
        tb = _verb_total(ctx.store, holder, measure_b, ask_verb, ctx.log)
    if ta is None or tb is None:
        return Answer(
            "decline", None, f"missing a total for {measure_a!r} or {measure_b!r}"
        )
    return directed_difference(ctx, (measure_a, ta), (measure_b, tb), source="label-difference")
