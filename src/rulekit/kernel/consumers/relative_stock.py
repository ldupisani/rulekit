"""Resolve comparisons between stocks identified by holder, item and subtype."""

from math import isfinite

from ..affine_graph import AffineError, AffineGraph
from ..answer import Answer, AnswerAssumption
from ..composition_evidence import closed_evidence, finish_batch_answer
from ..document import _subject_group
from ..evaluate import evaluate
from ..model import BatchEvidence, Quantity
from ..quantity_account import IncompleteAccount, whole_count
from ..reference_identity import reference_from_unit
from ..source_coverage import quantity_ledger_source_units, uncovered_units


def _simple_class(ref, qualifier):
    return (ref is None or ref.resolved and not ref.owner and not ref.label
            and ref.qualifiers == ((qualifier,) if qualifier else ()))


def has_stock_links(store):
    return any(row.kind in {"qualified-relative", "stock-comparison"}
               for row in store.by_kind(BatchEvidence))


def relative_stock(ctx, *, sharing=False):
    def decline(reason):
        return Answer("decline", None, reason)

    rows = ctx.store.by_kind(BatchEvidence)
    links = [r for r in rows if r.kind in {"qualified-relative", "stock-comparison"}]
    pools = [r for r in rows if r.kind == "qualified-pool"]
    amounts = ctx.store.by_kind(Quantity)
    if (not links or not amounts or len(pools) != int(sharing)
            or len(rows) != len(links) + len(pools)):
        return decline("the holdings, comparisons and sharing event must describe one inventory")
    if any(q.time or q.content_ref or not _simple_class(q.measure_ref, q.measure_qualifier)
           or not ctx.reg.word_in_category(q.verb, "plain_have_state")
           or not isfinite(q.value) or not float(q.value).is_integer() or q.value < 0 for q in amounts):
        return decline("each opening holding needs a whole count for an identified item")
    facts = [*rows, *amounts]
    operands = [(r, [r.fraction]) for r in links]
    covered = {}
    for reading in ctx.premises:
        local = [q for q in amounts if q.provenance.sentence == reading.sentence_index]
        if not local:
            continue
        if uncovered_units(reading):
            footprint = quantity_ledger_source_units(reading, local, ctx.reg)
            if not footprint:
                return decline("every opening count must belong to its stated holder and item")
            covered[reading.sentence_index] = footprint
        # A grammatical absence is zero without a numeric mention.
        stated = [u.features["value"] for u in reading.units if u.features.get("value_kind") == "count"]
        for q in local:
            if q.value != 0 or 0 in stated:
                operands.append((q, [q.value]))
                if q.value == 0:
                    stated.remove(0)

    if not closed_evidence(ctx, facts, operands, covered=covered):
        return decline("each quantity and comparison must be accounted for in the inventory")
    base_holders = {q.entity_ref for q in amounts}
    recipients = {r.entity_ref for r in links}
    if len(base_holders) != 1 or len(recipients) != 1 or base_holders & recipients:
        return decline("the comparison needs two distinct identified holders")
    base_holder, = base_holders
    holders = base_holders | recipients
    anchors = {(q.entity_ref, q.measure.split("[", 1)[0], q.measure_qualifier or ""): q for q in amounts}
    if len(anchors) != len(amounts):
        return decline("there is more than one opening for the same stock")
    edges = []
    targets = set()
    inferred_bases = {}
    by_position = {(reading.sentence_index, unit.span[0]): unit for reading in ctx.premises for unit in reading.units}
    for r in links:
        target_unit = by_position.get(r.source_position)
        if (target_unit is None or not _simple_class(reference_from_unit(target_unit), r.attribute)
                or not _simple_class(r.acquisition_ref, r.marker)):
            return decline("a comparison must identify both item classes completely")
        if r.container and r.container_ref != base_holder:
            return decline("the named comparison standard must own the opening stock")
        key = (base_holder, r.acquisition or r.measure, r.marker if r.acquisition else r.attribute)
        source = anchors.get(key)
        target = (r.entity_ref, r.measure, r.attribute)
        if source is None and r.kind == "stock-comparison" and not r.acquisition and len(anchors) == 1:
            key, source = next(iter(anchors.items()))
            inferred_bases[target] = AnswerAssumption(
                "sole-preceding-stock",
                f"The multiplier uses the only preceding count ({source.value:g}) as its comparison base.",
                (source.provenance.sentence, r.provenance.sentence),
            )
        if source is None or source.provenance.sentence > r.provenance.sentence:
            return decline("the comparison needs an identified opening count for its base item")
        if target in targets:
            return decline("two comparisons describe the same target stock")
        edges.append((target, key, r.fraction, 0))
        targets.add(target)

    measure = ctx.query["measure"]
    qualifier = ctx.query.get("measure_qualifier")
    if (any(ctx.query.get(field) for field in ("other_entity", "measure_substance", "measure_owner",
                                               "time", "place", "req_unit", "grp_value"))
            or ctx.match.slots.get("grp")
            or not _simple_class(ctx.query_reference("measure"), qualifier)):
        return decline("the requested item and scope must be identified by the inventory")

    if sharing:
        pool, = pools
        if (pool.attribute or pool.marker or pool.measure != measure or pool.provenance.sentence <= max(r.provenance.sentence for r in links)
                or {(m, a) for _, m, a in anchors} != {(m, a) for _, m, a in targets}
                or any(m != measure for _, m, _ in targets)):
            return decline("equal sharing needs the complete stock of the specified item")
        group = _subject_group(list(ctx.premises), pool.provenance.sentence, ctx.reg,
                               frozenset(ref.head for ref in holders))
        if group is None or {reference_from_unit(u) for u in group[1]} != holders:
            return decline("the sharing pronoun must identify both inventory holders")
    elif ctx.query.get("verb") and not any(ctx.reg.word_in_category(ctx.query["verb"], cat)
                                          for cat in ("possession_state", "location_state_verb")):
        return decline("the question must ask about holdings")
    elif ctx.query.get("entity"):
        holders = {ctx.query_reference()}
    elif ctx.query.get("holders") or (ctx.query.get("a") and ctx.query.get("b")):
        named = ctx.query.get("holders") or [ctx.query["a"], ctx.query["b"]]
        if set(named) != {ref.head for ref in holders}:
            return decline("the question names a different group of holders")
    elif not ctx.query.get("exclude_entity"):
        return decline("the total needs an identified holder group")

    try:
        graph = AffineGraph([(key, q.value) for key, q in anchors.items()], edges, ctx.log)
        for key in targets:
            whole_count(graph.value(key), "each compared stock must contain a whole number of items")
        in_scope = [key for key in graph.forms if key[0] in holders and key[1] == measure]
        for holder in holders:
            attributes = {attribute for owner, _, attribute in in_scope if owner == holder}
            if attributes and qualifier:
                attributes.add(qualifier)
            if len(attributes) > 1 and ("" in attributes or not ctx.reg.share_attribute_family(attributes)):
                return decline("the stated subtypes do not determine this part of the inventory")
        selected = [key for key in in_scope if not qualifier or key[2] == qualifier]
        if not selected:
            return decline("the requested holding is absent from the inventory evidence")
        total = graph.linear([(key, 1) for key in selected])
        if sharing:
            total = evaluate("total / holders", dict(total=total, holders=len(holders)), ctx.log,
                             source="equal-qualified-pool")
        total = whole_count(total, "the requested share must be a whole number of items")
    except (AffineError, IncompleteAccount) as error:
        return decline(str(error))
    assumptions = [inferred_bases[key] for key in selected if key in inferred_bases]
    if not sharing and {key[0] for key in selected} != holders:
        assumptions.append(AnswerAssumption(
            "stated-inventory-only",
            "The total counts the stated holdings. A holder listed only with other items contributes zero to this total.",
            tuple(sorted({fact.provenance.sentence for fact in facts})),
        ))
    return finish_batch_answer(ctx, facts, total, "resolve the stated holdings by holder and item",
                               assumptions=assumptions)
