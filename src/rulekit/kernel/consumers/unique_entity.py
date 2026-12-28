"""`unique-entity` — A total for the sole holder of a measure.

Moved out of `answer.py` UNCHANGED. The only edits are `query`/`reg`/`store`/
`question`/`log`/`_match`/`ask` becoming `ctx.` lookups.

⚠ TIME-SCOPED: this consumer lived BELOW the temporal origo, so it has
always received the time-FILTERED store. It registers `time_scoped=True`
and is dispatched after the origo; without the flag it would silently
answer from unfiltered facts.
"""

from __future__ import annotations

from . import ConsumerContext, consumer


@consumer("unique-entity", time_scoped=True)
def unique_entity(ctx: ConsumerContext):
    from ..answer import Answer
    from .. import deixis
    from ..evaluate import evaluate
    from ..facts import FactStore
    from ..model import BatchEvidence, GroupTotal, Quantity
    from ..measures import _measure_substance_guard, _resolve_measure
    from ..totals import _entity_total

    if ctx.query.get("holder"):
        from .proportional_base import has_nested_subset, nested_subset

        if has_nested_subset(ctx.store):
            return nested_subset(ctx)

    # an ENTITY-LESS ask ("how many balloons are left?") resolves iff
    # exactly one entity holds the measure — definitive-or-decline
    measure = ctx.query["measure"]
    singular = _resolve_measure(measure, ctx.store, ctx.reg, journal=ctx.log.journal)
    if singular is None:
        return Answer("decline", None,
                      f"measure {measure!r} is ambiguous across the facts")
    measure_substance = ctx.query.get("measure_substance")
    if measure_substance:
        guard = _measure_substance_guard(ctx.store, singular, measure_substance)
        if guard is not None:
            return guard
    batches = ctx.store.by_kind(BatchEvidence)
    if batches and all(r.kind == "task-target" for r in batches):
        is_remnant = any(ctx.reg.unit_in_category(u, "remnant_adj") for u in ctx.question.units)
        matching = [r for r in batches if r.measure == singular and not r.provenance.modal]
        if not is_remnant or len(matching) != 1 or len(batches) != 1:
            return Answer("decline", None, "task target requires a unique matching remainder query")
        target = matching[0]
        done_events = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == target.entity and q.measure == singular
        ]
        other_qs = [
            q for q in ctx.store.by_kind(Quantity)
            if q.measure == singular and q.entity != target.entity
        ]
        if (other_qs or not done_events
                or any(q.is_state or q.verb != target.verb or q.provenance.modal
                       or q.provenance.sentence <= target.provenance.sentence
                       for q in done_events)):
            return Answer("decline", None, "task target requires matching completed action events")
        done_sum = sum(q.value for q in done_events)
        if done_sum > target.value:
            return Answer("decline", None, "completed task count exceeds the stated target")
        rem = evaluate(f"{target.value} - {done_sum}", {}, ctx.log, source="task-target-remainder")
        ctx.log.consumed_batch_keys.add(target.key())
        return Answer("number", rem, f"remaining {singular!r} for {target.entity!r} to {target.verb}")
    if batches and all(r.kind == "intransitive-item-loss" for r in batches):
        from dataclasses import replace

        holders = sorted({
            q.entity for q in ctx.store.by_kind(Quantity)
            if str(q.measure).split("[", 1)[0] == singular
        })
        opening_rows = [
            q for q in ctx.store.by_kind(Quantity)
            if len(holders) == 1 and q.entity == holders[0] and q.measure == singular and q.is_state
        ]
        if (len(holders) != 1 or not opening_rows
                or any(r.measure != singular or r.provenance.modal
                       or r.provenance.sentence <= opening_rows[0].provenance.sentence
                       for r in batches)):
            return Answer("decline", None, "intransitive item loss requires one unique holder with a prior opening")
        remaining = [
            f for f in ctx.store.facts
            if not (isinstance(f, BatchEvidence) and f.kind == "intransitive-item-loss")
        ]
        converted = [
            Quantity(
                provenance=r.provenance,
                entity=holders[0],
                measure=r.measure,
                value=r.value,
                verb=r.verb,
                occurrence=-(idx + 1),
                entity_ref=opening_rows[0].entity_ref,
            )
            for idx, r in enumerate(batches)
        ]
        result = unique_entity(replace(ctx, store=FactStore(facts=[*remaining, *converted])))
        if result.committed:
            ctx.log.consumed_batch_keys.update(r.key() for r in batches)
        return result
    entities = sorted(
        {q.entity for q in ctx.store.by_kind(Quantity) if q.measure == singular}
    )
    # An ENTITY-LESS ask ("how many balloons are left?") has, by construction, no
    # reference point: the origo it wants is the narrative present, and there is
    # none. Hence the empty Origo(). Constant metric => byte-identical to the
    # `len(entities) != 1` it replaces; the decline reason is preserved verbatim.
    if deixis.resolve(
        [deixis.Referent(dimension=deixis.PERSON, key=e) for e in entities],
        deixis.Origo(),
        deixis.constant,
        dimension=deixis.PERSON,
        journal=ctx.log.journal,
        source="answer/unique-entity",
    ) is None:
        return Answer(
            "decline", None,
            f"{len(entities)} entities hold {singular!r} — an entity-less "
            "ask needs exactly one",
        )
    collection = ctx.query.get("collection")
    if collection:
        collection_measure = _resolve_measure(
            collection,
            ctx.store,
            ctx.reg,
            journal=ctx.log.journal,
        )
        if collection_measure is None or _entity_total(
            ctx.store,
            ctx.reg,
            entities[0],
            collection_measure,
            ctx.log,
        ) is None:
            return Answer(
                "decline",
                None,
                f"the sole holder of {singular!r} has no matching "
                f"{collection!r} collection",
            )
    # An entity-less ask has no group identity with which to select a scoped
    # total. Only the legacy unscoped whole is compatible; choosing a named
    # group's total here would silently widen that group to the whole scene.
    entity_less_totals = [
        gt for gt in ctx.store.by_kind(GroupTotal)
        if gt.measure == singular and gt.scope is None and gt.members is None and not gt.restricted
    ]
    if entity_less_totals:
        # mining candidate distributive-each-totals: a GroupTotal for this
        # SAME measure means the lone entity's own Quantity is a PER-CONTAINER
        # rate ("20 chairs in each row"), not the group's whole. An entity-less
        # ask ("how many chairs are there IN ALL?") wants the whole — the
        # GroupTotal is exactly it, so COMMIT it. This shipped first as a
        # DECLINE (folding the lone rate as the total is the confident wrong
        # GroupTotal exists to prevent); the entity-less mirror of the
        # single-entity container consumer above, it can commit now for the
        # SAME reason that path can: saturate's synth was tightened
        # (Provenance.distributive) so a specific instance's count no longer
        # masquerades as a per-container rate, so the surviving total is
        # trustworthy. Two rival totals stay a decline.
        if len(entity_less_totals) == 1:
            total = evaluate(
                f"{entity_less_totals[0].value}", {}, ctx.log, source="group-total"
            )
            return Answer(
                "number", total,
                f"group total of {singular!r} over the counted containers",
            )
        return Answer(
            "decline", None,
            f"{singular!r} has several rival group totals — "
            "an entity-less ask cannot tell which whole is meant",
        )
    if any(q.measure == singular and q.provenance.distributive for q in ctx.store.by_kind(Quantity)):
        return Answer('decline', None,
                      'a per-member amount needs a compatible population total before answering a whole')
    total = _entity_total(ctx.store, ctx.reg, entities[0], singular, ctx.log)
    if total is None:
        return Answer("decline", None, f"{entities[0]!r} has no resolvable total")
    return Answer("number", total, f"unique-entity fold over {entities[0]!r}/{singular!r}")
