"""`average` — The mean over the combined holders.

Moved out of `answer.py` UNCHANGED. The only edits are `query`/`reg`/`store`/
`question`/`log`/`_match`/`ask` becoming `ctx.` lookups.

⚠ TIME-SCOPED: this consumer lived BELOW the temporal origo, so it has
always received the time-FILTERED store. It registers `time_scoped=True`
and is dispatched after the origo; without the flag it would silently
answer from unfiltered facts.
"""

from __future__ import annotations

from . import ConsumerContext, consumer
from ..totals import _combined_holder_totals


@consumer("average", time_scoped=True, batch_kinds=(), fact_kinds=(), selectors=(_combined_holder_totals,))
def average(ctx: ConsumerContext):
    from ..answer import Answer
    from ..evaluate import evaluate
    from ..totals import _combined_holder_totals

    # "what is/was the average number/amount of ITEM (that) they VERB?"
    # (mining candidate average-asks): the SAME holder enumeration the
    # 'combined' consumer uses (Σ over every holder of the resolved
    # measure, >=2-holders-or-decline, same state/event-verb fallback),
    # divided by the number of holders in the chosen group.
    from .group_evidence import resolve_holders
    ctx, selection = resolve_holders(ctx)
    if isinstance(ctx, Answer):
        return ctx
    holders = _combined_holder_totals(ctx.store, ctx.reg, ctx.query, ctx.log)
    if isinstance(holders, Answer):
        return holders
    entities, totals = holders
    combined = evaluate(" + ".join(str(t) for t in totals), {}, ctx.log, source="combined")
    average = evaluate(
        f"({combined}) / {len(entities)}", {}, ctx.log, source="average"
    )
    return Answer("number", average, f"({combined}) ÷ {len(entities)} over {entities}", clarification=selection)
