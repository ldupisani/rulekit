"""Statistics over explicitly bound numeric sequences."""

from __future__ import annotations

from ..evaluate import evaluate
from . import ConsumerContext, consumer


@consumer("list-statistic",
    batch_kinds=("value-list",),
    fact_kinds=("Declaration",),
)
def list_statistic(ctx: ConsumerContext):
    from ..answer import Answer

    stat = ctx.query.get("stat", "")
    if ctx.query.get("from_premises") == "true":
        from .. import deixis
        from ..model import BatchEvidence
        from ..operands import Declaration, numeric_list

        rows = []
        for row in ctx.store.facts:
            if row.provenance.assumption and not ctx.owns_local(row.provenance):
                continue
            if isinstance(row, BatchEvidence) and row.kind == "value-list" and row.marker:
                values = row.marker.split(",")
            elif isinstance(row, Declaration) and row.kind == "sequence":
                values = numeric_list(dict(row.fields)["sequence"], ctx.reg)
            else:
                continue
            rows.append(deixis.Referent(deixis.DISCOURSE, row.key(), (row, values),
                                         sentence=row.provenance.sentence))
        match = deixis.resolve(rows, deixis.Origo(ctx.question.sentence_index),
                                source=ctx.ask.id, journal=ctx.log.journal)
        if match is None:
            return Answer("decline", None, f"no unique stated value list for {stat!r}")
        row, values = match.payload
        if isinstance(row, BatchEvidence):
            ctx.log.consumed_batch_keys.add(row.key())
        nums = [float(v) for v in values if v]
        return statistic(ctx, stat, nums)
    nums = [float(value) for value in ctx.query.get("operands", ())]
    if not nums:
        return Answer("decline", None, f"no numbers to take the {stat!r} of")
    return statistic(ctx, stat, nums)


def statistic(ctx, stat, nums):
    """Apply the same operation to explicit numbers or validated holdings."""
    from ..answer import Answer

    # register every operand in the arithmetic log — they ARE all inputs to
    # the statistic, so value-accounting must see them consumed (else it
    # vetoes the commit for "stated count reached no fact"). The sum is just
    # the logging vehicle; the actual statistic is computed below.
    evaluate(" + ".join(f"{x:g}" for x in nums), {}, ctx.log, source="list-statistic")
    action = next((key for key in ("mean", "median", "max", "min", "product", "sum", "mode")
                   if ctx.reg.word_in_category(stat, "stat_" + key)), None)
    if not action:
        return Answer("decline", None, f"unsupported statistic {stat!r}")
    try:
        result = aggregate(action, nums)
    except ValueError:
        return Answer("decline", None, f"{stat!r} is not unique")
    return Answer(
        "number", round(result, 4), f"list {stat} of {len(nums)} values"
    )


def aggregate(action, nums):
    """Keep exact operands exact. Neither path may break ties by list order."""
    from math import prod
    from statistics import median, multimode

    if action == "mode":
        modes = multimode(nums)
        if len(modes) != 1:
            raise ValueError("mode is not unique")
        return modes[0]
    if action == "mean":
        return sum(nums) / len(nums)
    return {"min": min, "max": max, "median": median, "product": prod, "sum": sum}[action](nums)
