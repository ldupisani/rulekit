"""Ordered sole holder projections on the filtered quantity store."""

from __future__ import annotations

from ....kernel.answer import Answer
from ....kernel.consumers import ConsumerContext, dispatch_consumer
from ....kernel.evaluate import evaluate
from ....kernel.facts import FactStore
from ....kernel.model import BatchEvidence, Quantity


def sole_holder(ctx: ConsumerContext, singular):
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
        result = dispatch_consumer("unique-entity", replace(ctx, store=FactStore(facts=[*remaining, *converted])))
        if result.committed:
            ctx.log.consumed_batch_keys.update(r.key() for r in batches)
        return result
    return None
