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


@consumer("combined", time_scoped=True,
    batch_kinds=(),
    fact_kinds=(
        "AllocationRatio", "Atom", "Existential", "GroupClaim", "GroupTotal", "PercentChange",
        "Predication", "Quantified", "Quantity", "QuantityEventContext", "Relation",
        "TotalityTransfer", "VerbalRelation",
    ),
    guard_kinds=("qualified-relative", "stock-comparison"),
)
def combined(ctx: ConsumerContext):
    from ..answer import Answer
    from ..evaluate import evaluate
    from ..totals import _combined_holder_totals

    from dataclasses import replace
    from ..collection_extent import has_stock_links

    item = ctx.query_reference("measure")
    if item and item.qualifiers:
        if len(item.qualifiers) != 1 or (ctx.query.get("measure_qualifier")
                                        and ctx.query["measure_qualifier"] != item.qualifiers[0]):
            return Answer("decline", None, "the combined total needs matching item descriptions")
        ctx = replace(ctx, query={**ctx.query, "measure_qualifier": item.qualifiers[0]})

    from .group_evidence import resolve_holders
    ctx, selection = resolve_holders(ctx)
    if isinstance(ctx, Answer):
        return ctx
    # A required group must be bound before any computation, including
    # the relative-stock projection. Never infer it by scanning holdings.
    if ctx.query.get("require_discourse_group") and not ctx.query.get("holders"):
        return Answer(
            "decline",
            None,
            "the collective pronoun has no definitive antecedent group",
        )

    from .group_evidence import group_amount
    from . import project_from
    group = (project_from("combined", ctx, role="relative-stock")
             if has_stock_links(ctx.store) else group_amount(ctx, combined=True))
    if group is not None:
        if selection and group.committed and not group.clarification:
            return replace(group, clarification=selection)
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


@consumer("combined-item-count", time_scoped=True, require_clean_store=True, require_no_assumptions=True,
    batch_kinds=(),
    fact_kinds=("Quantity", "Relation"),
)
def combined_items(ctx):
    """Sum distinct item categories from the same present holding."""
    from ..evidence_selection import Selection
    from ..evaluate import evaluate
    from ..model import Quantity, Relation
    from ..temporal import PRESENT, finite_source_agrees, logic_perspective
    from ..learn import _lemma
    from .stated import decline, unscoped

    q = ctx.query
    categories = {q["first"], q["second"]}
    rows = tuple(ctx.store.by_kind(Quantity))
    links = tuple(ctx.store.by_kind(Relation))
    if (unscoped(ctx) or len(categories) != 2 or len(rows) != 2 or len(links) > 1
            or any(ctx.reg.word_in_category(a, b) for a in categories for b in categories if a != b)
            or len(ctx.store.facts) != len(rows) + len(links) or {r.measure for r in rows} != categories
            or any(r.entity_ref != ctx.query_reference() or r.measure_qualifier
                   or r.verb != q["verb"] or r.value < 0 or not float(r.value).is_integer() for r in rows)):
        return decline("two distinct item counts must belong to the same holding")
    if links:
        link, = links
        heads = [u for u in ctx.premises[link.provenance.sentence].units
                 if u.sense() == "verb" and _lemma(u) == link.verb]
        if (not heads or any(logic_perspective(u.surface, ctx.reg) != PRESENT for u in heads)
                or {link.measure, link.standard} != categories or link.subject != q["entity"]
                or link.verb != q["verb"] or not any(r.provenance.source == "synth/relation" for r in rows)):
            return decline("the item comparison must establish both counts")
    else:
        from ..composition_evidence import closed_evidence
        from ..source_coverage import quantity_ledger_source_units
        covered = {}
        for reading in ctx.premises:
            index = reading.sentence_index
            local = [r for r in rows if r.provenance.sentence == index]
            if not local:
                return decline("every statement must identify one of the two holdings")
            covered[index] = quantity_ledger_source_units(reading, local, ctx.reg, allow_stated_holding=True)
        if (not all(covered.values()) or any(r.time or not finite_source_agrees(
                ctx, r, ctx.match.slots["aux"].surface) for r in rows)
                or not closed_evidence(ctx, rows, [(r, [r.value]) for r in rows], covered=covered)):
            return decline("both counts must describe the same present holding")
    value = evaluate("first + second", dict(first=rows[0].value, second=rows[1].value),
                     ctx.log, source="combined-items")
    return Selection(rows, rows, links).project(ctx, "combined-items", value, "Sum the two item counts")
