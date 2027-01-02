"""Ordered entity activity projections on the filtered quantity store."""

from __future__ import annotations

from ....kernel.answer import Answer
from ....kernel.consumers import ConsumerContext, dispatch_consumer
from ....kernel.evaluate import evaluate
from ....kernel.facts import FactStore
from ....kernel.model import BatchEvidence, Quantity


def journey_legs(ctx: ConsumerContext, entity, measure, batches):
    if all(r.kind == "compass-leg" for r in batches):
        from dataclasses import replace

        from ....kernel.temporal import finite_source_agrees

        aux = ctx.match.slots.get("aux") if ctx.match else None
        action = ctx.query.get("verb")
        if (not aux or not action or any(
            r.entity_ref != ctx.query_reference()
            or not finite_source_agrees(ctx, r, aux.surface)
            or (action != r.verb and not ctx.reg.word_in_category(action, "motion_hypernym_verb"))
            for r in batches
        )):
            return Answer("decline", None, "the count does not establish the requested time or modality")
        remaining = [
            f for f in ctx.store.facts
            if not (isinstance(f, BatchEvidence) and f.kind == "compass-leg")
        ]
        converted = [
            Quantity(
                provenance=r.provenance,
                entity=r.entity,
                measure=r.measure,
                value=r.value,
                verb=r.verb,
                occurrence=-(idx + 1),
                entity_ref=r.entity_ref,
            )
            for idx, r in enumerate(batches)
        ]
        result = dispatch_consumer("single-entity", replace(ctx, store=FactStore(facts=[*remaining, *converted])))
        if result.committed:
            ctx.log.consumed_batch_keys.update(r.key() for r in batches)
        return result
    return None


def activity_removal(ctx: ConsumerContext, entity, measure, batches):
    from ....kernel.model import ActivityAccountEvidence, Rate
    if (
        all(
            isinstance(r, ActivityAccountEvidence)
            and r.kind == "activity-account-removal"
            for r in batches
        )
        and not ctx.store.by_kind(Rate)
    ):
        from dataclasses import replace
        ask_v = ctx.query.get("verb", "have")
        state_ask = ask_v in ("have", "be") or ctx.reg.word_in_category(ask_v, "state")
        remaining = [
            f for f in ctx.store.facts
            if not (isinstance(f, ActivityAccountEvidence) and f.kind == "activity-account-removal")
        ]
        if state_ask:
            singular_m = ctx.reg.plural_to_singular.get(measure, measure)
            matching = [
                r for r in batches
                if r.entity == entity and r.measure == singular_m
            ]
            if not matching or len(matching) != len(batches):
                return Answer("decline", None, "standalone removal does not match queried entity and measure")
            base = dispatch_consumer("single-entity", replace(ctx, store=FactStore(facts=remaining)))
            if not base.committed or base.value is None:
                return base
            removed_expr = " + ".join(str(r.value) for r in matching)
            removed_total = evaluate(removed_expr, {}, ctx.log, source="standalone-removal-sum")
            if base.value < removed_total:
                return Answer("decline", None, "standalone removal exceeds available holding")
            net = evaluate(f"{base.value} - {removed_total}", {}, ctx.log, source="standalone-removal")
            ctx.log.consumed_batch_keys.update(r.key() for r in batches)
            return Answer("number", net, f"holding {base.value} minus removed {removed_total} {singular_m!r}")
        converted = [
            Quantity(
                provenance=r.provenance,
                entity=r.entity,
                measure=r.measure,
                value=r.value,
                verb=r.verb,
                occurrence=r.provenance.sentence,
                entity_ref=r.entity_ref,
            )
            for r in batches
        ]
        result = dispatch_consumer("single-entity", replace(ctx, store=FactStore(facts=[*remaining, *converted])))
        if result.committed:
            ctx.log.consumed_batch_keys.update(r.key() for r in batches)
        return result
    # Multiplicative state mutation ("Tom had 5 stamps. He doubled his stamps.")
    return None


def task_or_period(ctx: ConsumerContext, entity, measure, batches):
    if all(r.kind == "task-target" for r in batches):
        singular_m = ctx.reg.plural_to_singular.get(measure, measure)
        is_remnant = any(ctx.reg.unit_in_category(u, "remnant_adj") for u in ctx.question.units)
        matching = [
            r for r in batches
            if r.entity == entity and r.measure == singular_m and not r.provenance.modal
        ]
        if not is_remnant or len(matching) != 1 or len(batches) != 1:
            return Answer("decline", None, "task target requires a unique matching remainder query")
        target = matching[0]
        done_events = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == entity and q.measure == singular_m
        ]
        if (not done_events
                or any(q.is_state or q.verb != target.verb or q.provenance.modal
                       or q.provenance.sentence <= target.provenance.sentence
                       for q in done_events)):
            return Answer("decline", None, "task target requires matching completed action events")
        done_sum = sum(q.value for q in done_events)
        if done_sum > target.value:
            return Answer("decline", None, "completed task count exceeds the stated target")
        rem = evaluate(f"{target.value} - {done_sum}", {}, ctx.log, source="task-target-remainder")
        ctx.log.consumed_batch_keys.add(target.key())
        return Answer("number", rem, f"remaining {singular_m!r} for {entity!r} to {target.verb}")
    # Periodic adverb scaled rate ("Tom earns 100 dollars biweekly for 8
    # weeks." / "Tom earns 100 dollars quarterly for 1 year.")
    if all(r.kind == "periodic-scaled-rate" for r in batches):
        singular_m = ctx.reg.plural_to_singular.get(measure, measure)
        ask_v = ctx.query.get("verb", "have")
        matching = [
            r for r in batches
            if r.entity == entity and r.measure == singular_m and r.verb == ask_v
        ]
        conflicting = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == entity and q.measure == singular_m
        ]
        if len(matching) != 1 or len(batches) != 1 or conflicting:
            return Answer("decline", None, "periodic scaled rate requires one matching rate without conflicting quantities")
        row = matching[0]
        from ....kernel.event_scope import scaled_period_answer
        return scaled_period_answer(ctx, row)
    return None
