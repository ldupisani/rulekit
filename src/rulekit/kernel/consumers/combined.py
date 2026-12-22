"""`combined` — The combined total across holders.

Moved out of `answer.py` UNCHANGED. The only edits are `query`/`reg`/`store`/
`question`/`log`/`_match`/`ask` becoming `ctx.` lookups.

⚠ TIME-SCOPED: this consumer lived BELOW the temporal origo, so it has
always received the time-FILTERED store. It registers `time_scoped=True`
and is dispatched after the origo; without the flag it would silently
answer from unfiltered facts.
"""

from __future__ import annotations

from . import ConsumerContext, consumer


@consumer("combined", time_scoped=True)
def combined(ctx: ConsumerContext):
    from ..answer import Answer
    from ..evaluate import evaluate
    from ..totals import _combined_holder_totals

    from dataclasses import replace
    from .relative_stock import has_stock_links, relative_stock

    item = ctx.query_reference("measure")
    if item and item.qualifiers:
        if len(item.qualifiers) != 1 or (ctx.query.get("measure_qualifier")
                                        and ctx.query["measure_qualifier"] != item.qualifiers[0]):
            return Answer("decline", None, "the combined total needs matching item descriptions")
        ctx = replace(ctx, query={**ctx.query, "measure_qualifier": item.qualifiers[0]})
    if has_stock_links(ctx.store):
        return relative_stock(ctx)

    from .group_evidence import resolve_holders
    ctx, selection = resolve_holders(ctx)
    if isinstance(ctx, Answer):
        return ctx
    # Some collective-pronoun grammar can be realized without a surrounding
    # discourse so the authoring generator can inspect the question surface.
    # Runtime answering is stricter: if that surface explicitly requires a
    # discourse group, the context-bearing ask sibling must have projected its
    # exact members into `holders`. Never fall back to enumerating every
    # same-measure holder when the pronoun itself is unresolved.
    if ctx.query.get("require_discourse_group") and not ctx.query.get("holders"):
        return Answer(
            "decline",
            None,
            "the collective pronoun has no definitive antecedent group",
        )

    from .group_evidence import group_amount
    group = group_amount(ctx, combined=True)
    if group is not None:
        return group

    # Existential and passive aggregates both exclude scene totals from
    # sums across holders. Only a bare existential can read a scene state
    # directly. A count of objects cannot establish a passive event.
    slots = ctx.match.slots if ctx.match else {}
    verb = slots.get("verb")
    if (ctx.query.get("exclude_entity") and len(ctx.store.facts) == 1
            and verb and ctx.reg.word_in_category(verb.features["fold"], "copula")
            and "grp" not in slots and "substance" not in slots
            and not slots["item"].features.get("qualifier")):
        from ..model import Quantity
        from .stated import stated, unscoped
        row = ctx.store.facts[0]
        if (isinstance(row, Quantity) and row.is_state and not row.provenance.distributive
                and row.entity == ctx.query["exclude_entity"]
                and row.measure == ctx.query["measure"] and not row.measure_qualifier
                and not ctx.query.get("measure_qualifier") and not unscoped(ctx)):
            return stated(ctx, row, row.value, "scene-total", unit=row.measure)
    holders = _combined_holder_totals(
        ctx.store, ctx.reg, ctx.query, ctx.log,
        exclude_entity=ctx.query.get("exclude_entity"), allow_group_subtotals=True,
    )
    if isinstance(holders, Answer):
        return holders
    entities, totals = holders
    # `holder_count` is checked inside `_combined_holder_totals`
    # itself (see that function's own comment) — shared by this
    # branch and 'average' below.
    combined = evaluate(" + ".join(str(t) for t in totals), {}, ctx.log, source="combined")
    return Answer("number", combined, f"Σ over {entities}", clarification=selection)
