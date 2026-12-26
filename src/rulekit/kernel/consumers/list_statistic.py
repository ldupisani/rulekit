"""Statistics over explicitly bound numeric sequences."""

from __future__ import annotations

from ..evaluate import evaluate
from . import ConsumerContext, consumer


@consumer("list-statistic")
def list_statistic(ctx: ConsumerContext):
    from ..answer import Answer

    stat = ctx.query.get("stat", "")
    if ctx.query.get("from_premises") == "true":
        from ..model import BatchEvidence
        rows = [r for r in ctx.store.by_kind(BatchEvidence) if r.kind == "value-list" and r.marker]
        if len(rows) != 1:
            return Answer("decline", None, f"no unique stated value list for {stat!r}")
        row = rows[0]
        ctx.log.consumed_batch_keys.add(row.key())
        nums = [float(v) for v in row.marker.split(",") if v]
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
    if ctx.reg.word_in_category(stat, "stat_mean"):
        result = sum(nums) / len(nums)
    elif ctx.reg.word_in_category(stat, "stat_median"):
        s = sorted(nums)
        n = len(s)
        result = s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2
    elif ctx.reg.word_in_category(stat, "stat_max"):
        result = max(nums)
    elif ctx.reg.word_in_category(stat, "stat_min"):
        result = min(nums)
    elif ctx.reg.word_in_category(stat, "stat_product"):
        result = 1.0
        for x in nums:
            result *= x
    elif ctx.reg.word_in_category(stat, "stat_sum"):
        result = sum(nums)
    elif ctx.reg.word_in_category(stat, "stat_mode"):
        from collections import Counter

        counts = Counter(nums)
        top = counts.most_common()
        if len(top) > 1 and top[0][1] == top[1][1]:
            return Answer("decline", None, f"{stat!r} is not unique")
        result = top[0][0]
    else:
        return Answer("decline", None, f"unsupported statistic {stat!r}")
    return Answer(
        "number", round(result, 4), f"list {stat} of {len(nums)} values"
    )
