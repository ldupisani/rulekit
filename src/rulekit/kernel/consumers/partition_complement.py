"""`partition-complement` — The remainder of a partitioned collection.

⚠ TIME-SCOPED: this consumer lived BELOW the temporal origo, so it has
always received the time-FILTERED store. It registers `time_scoped=True`
and is dispatched after the origo; without the flag it would silently
answer from unfiltered facts.
"""

from __future__ import annotations

from dataclasses import replace

from . import ConsumerContext, consumer


@consumer("partition-complement", time_scoped=True,
    guard_kinds=("batch-classify",),
    batch_kinds=(),
    fact_kinds=(
        "Atom", "Existential", "PartitionQuantity", "PercentChange", "Predication",
        "Quantified", "Quantity", "Relation", "TotalityTransfer", "VerbalRelation",
    ),
)
def partition_complement(ctx: ConsumerContext):
    from ..answer import Answer, AnswerAssumption
    from .. import deixis
    from ..evaluate import evaluate
    from ..model import BatchEvidence, PartitionQuantity, Quantity
    from ..totals import _entity_total

    # "N of them are ADJ" premises name a subset of a collection; the
    # ask ("how many X are ADJ" / "how many X are not ADJ") either
    # reads the named subset directly or takes its EXACT complement
    # (total minus that one subset — always correct regardless of how
    # many OTHER subsets the collection has, since it is the
    # complement of THIS attribute specifically, never an
    # exhaustive-enumeration assumption).
    item = ctx.reg.plural_to_singular.get(ctx.query["item"], ctx.query["item"])
    attribute = ctx.query.get("attribute", "")
    complement_cat = ctx.query.get("complement_category")
    negated = ctx.query.get("negated") == "true"
    requested_entity = ctx.query.get("entity")
    quality_slot = ctx.match.slots.get("quality") if ctx.match else None
    quality_word = (
        ctx.query.get("quality")
        or (quality_slot.features.get("lemma") if quality_slot is not None else "")
    )
    is_produce_only_ask = bool(
        quality_word and ctx.reg.word_in_category(quality_word, "produce_freshness_adjective")
    )
    if complement_cat:
        lookup_cat = complement_cat
        if (not is_produce_only_ask
                and ctx.reg.category_parents.get(complement_cat) == "item_defect_or_spoilage_attribute"):
            lookup_cat = "item_defect_or_spoilage_attribute"
        parts = [
            p for p in ctx.store.by_kind(PartitionQuantity)
            if p.collection == item
            and ctx.reg.word_in_category(p.attribute, lookup_cat)
            and p.polarity
        ]
    else:
        parts = [
            p for p in ctx.store.by_kind(PartitionQuantity)
            if p.collection == item and p.attribute == attribute and p.polarity
        ]
    # A reported fractional predicate belongs to its acquired batch. Keep
    # its source checks, integral counts, polarity and evidence accounting
    # together with the other batch questions. A locative or sequential
    # partition cannot be established by this predicate alone.
    batches = ctx.store.by_kind(BatchEvidence)
    if (ctx.query.get("scene") and not parts and not negated
            and not batches and not ctx.store.by_kind(PartitionQuantity)):
        from .stated import select, stated, unscoped
        group = [q for q in ctx.store.by_kind(Quantity) if q.measure.split("[", 1)[0] == item]
        if group and all(q.entity == ctx.query["scene"] and q.is_state
                         and q.measure_qualifier and not q.provenance.distributive
                         for q in group) and not unscoped(ctx):
            row = select(ctx, (q for q in group if q.measure_qualifier == attribute),
                         "qualified-count")
            if row:
                return stated(ctx, row, row.value, "qualified-count", unit=item)
    if not parts and len(batches) == 1 and batches[0].kind == "batch-classify":
        from . import project_from

        report = batches[0]
        slots = ctx.match.slots
        copula = slots.get("verb")
        if (report.measure != item or not report.marker or "attr" not in slots
                or not copula or copula.surface.casefold() != report.marker.casefold()):
            return Answer("decline", None, "the reported predicate needs the same collection and tense")
        return project_from("partition-complement", replace(ctx, query={
            **ctx.query, "scope": "acquired", "mode": "retained", "item": item,
        }), role="outcomes")
    if len(parts) != 1:
        return Answer(
            "decline", None,
            f"{len(parts)} partition facts known for {item!r}/{attribute!r}",
        )
    part = parts[0]
    entities = sorted(
        {q.entity for q in ctx.store.by_kind(Quantity)
         if q.measure == item and not q.measure_qualifier}
    )
    # A named subset can be stated without a unique total. When one is
    # available it bounds both answers, including directly named parts
    # which bypass pronoun resolution.
    holder = deixis.resolve(
        [deixis.Referent(dimension=deixis.PERSON, key=e) for e in entities],
        deixis.Origo(),
        deixis.constant,
        dimension=deixis.PERSON,
        journal=ctx.log.journal,
        source="answer/partition-total-holder",
    )
    total = (
        _entity_total(ctx.store, ctx.reg, holder.key, item, ctx.log)
        if holder is not None else None
    )
    if part.value < 0 or (total is not None and part.value > total):
        return Answer("decline", None, "partition count is outside the population bounds")
    if not negated:
        return Answer(
            "number", part.value, f"{part.value} of {item!r} are {attribute!r}"
        )
    if holder is None:
        return Answer(
            "decline", None,
            f"{len(entities)} entities hold {item!r} — the partition "
            "total needs exactly one",
        )
    if requested_entity and holder.key != requested_entity:
        return Answer(
            "decline", None,
            f"partition holder {holder.key!r} does not match requested {requested_entity!r}",
        )
    if total is None:
        return Answer(
            "decline", None, f"{holder.key!r} has no resolvable total for {item!r}"
        )
    assumptions = ()
    if complement_cat:
        from ..temporal import finite_source_agrees

        attribute = part.attribute
        aux = ctx.match.slots.get("aux") if ctx.match else None
        sources = [q for q in ctx.store.by_kind(Quantity)
                   if q.measure == item and q.entity == holder.key]
        source_ok = (
            len(sources) == 1
            and aux is not None
            and (
                (sources[0].is_state and finite_source_agrees(ctx, sources[0], aux.surface))
                or (
                    not sources[0].is_state
                    and ctx.reg.word_in_category(sources[0].verb, "acquire")
                    and not sources[0].provenance.modal
                    and not sources[0].provenance.assumption
                )
            )
        )
        if (not ctx.reg.attribute_applies_to(attribute, item)
                or (
                    is_produce_only_ask
                    and not (
                        ctx.reg.word_in_category(attribute, "batch_produce_spoilage")
                        or ctx.reg.word_in_category(attribute, "food_spoilage_attribute")
                    )
                )
                or not source_ok
                or not finite_source_agrees(ctx, part, aux.surface)
                or any(p != part and p.collection == item for p in ctx.store.by_kind(PartitionQuantity))):
            return Answer("decline", None, "no unique compatible produce partition")
        assumptions = (AnswerAssumption(
            "binary-produce-quality",
            f"All {item} items outside the {attribute} subset have the requested quality.",
            (sources[0].provenance.sentence, part.provenance.sentence),
        ),)
    return Answer(
        "number",
        evaluate(f"{total} - {part.value}", {}, ctx.log, source="partition-complement"),
        f"{total} total {item!r} minus {part.value} {attribute!r}",
        assumptions=assumptions,
    )
