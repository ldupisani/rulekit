"""Phase 7 resolvers: container-capacity fill requirements and distributive
group + relative recipient transfer chains.
"""

from __future__ import annotations

import math

from .answer import Answer, AnswerAssumption
from .consumers.stated import decline
from .evaluate import evaluate
from .model import BatchEvidence, Quantity
from .totals import _sign


def resolve_container_fill_requirement(ctx) -> Answer:
    """Compute total items needed to fill initial + identical additional containers."""
    goal = ctx.local("fill-target", "goal")
    if goal is None:
        return decline("fill requirement ask needs an explicit target container goal")
    entity = ctx.query["entity"]
    asked_item = ctx.reg.plural_to_singular.get(ctx.query["item"], ctx.query["item"])
    asked_cont = ctx.reg.plural_to_singular.get(
        str(goal.get("container_noun", "")), str(goal.get("container_noun", ""))
    )

    batches = list(ctx.store.by_kind(BatchEvidence))
    bases = [b for b in batches if b.kind == "container-capacity-lot" and b.entity == entity]
    adds = [b for b in batches if b.kind == "container-additional-lot" and b.entity == entity]
    if len(bases) != 1:
        return decline(f"container fill requirement needs one capacity-rated container lot for {entity!r}")
    base = bases[0]
    if base.measure != asked_item:
        return decline(f"container capacity item {base.measure!r} differs from asked {asked_item!r}")
    if base.container != asked_cont:
        return decline(f"container {base.container!r} differs from asked {asked_cont!r}")
    if base.value <= 0 or base.per_member <= 0:
        return decline("container count and per-container capacity must be positive")

    total_containers = evaluate(str(base.value), {}, ctx.log, source="container-base-count")
    for add in adds:
        if add.container != base.container:
            return decline(f"additional container {add.container!r} differs from base {base.container!r}")
        if add.value <= 0:
            return decline("additional container count must be positive")
        # Strictly require an explicit pack-declared identity descriptor ('identical'/'equal')
        # before inheriting per-container capacity onto an unrated second lot.
        tokens = add.attribute.split() if add.attribute else []
        if not any(ctx.reg.word_in_category(tok, "equal_partition_descriptor") for tok in tokens):
            return decline("additional containers are not stated to be identical; capacity is unknown")
        total_containers = evaluate(
            f"{total_containers} + {add.value}", {}, ctx.log, source="container-total-count",
        )

    needed = evaluate(
        f"{total_containers} * {base.per_member}", {}, ctx.log, source="container-fill-total",
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in (base, *adds))
    return Answer(
        "number",
        needed,
        f"{needed:g} {asked_item}s to fill {total_containers:g} {asked_cont}s for {entity!r}",
    )


def resolve_distributive_transfer_remainder(
    ctx, entity: str, measure: str, ask_verb: str
) -> Answer | None:
    """Compute remaining stock after a distributive group transfer and relative recipient chain."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    rel_groups = [b for b in batches if b.kind == "recipient-relative-to-group" and b.entity == entity]
    rel_persons = [
        b for b in batches
        if b.kind == "recipient-relative-to-person"
        and (b.entity == entity or b.attribute == "open-giver-pronoun")
    ]
    if not rel_groups and not rel_persons:
        return None

    singular = ctx.reg.plural_to_singular.get(measure, measure)
    earliest_rel_sent = min(b.provenance.sentence for b in (*rel_groups, *rel_persons))
    group_qs = [
        q for q in ctx.store.by_kind(Quantity)
        if q.entity == entity
        and q.measure == singular
        and not q.is_state
        and not q.provenance.modal
        and not q.provenance.assumption
        and q.provenance.sentence < earliest_rel_sent
        and _sign(q.verb, ctx.reg, strict=True, measure=singular) == -1
    ]
    if len(group_qs) != 1 or group_qs[0].value <= 0:
        return decline(f"distributive transfer remainder needs one prior group transfer for {entity!r}")
    group_q = group_qs[0]

    openings = [
        q for q in ctx.store.by_kind(Quantity)
        if q.entity == entity
        and q.measure == singular
        and q.is_state
        and not q.provenance.modal
        and not q.provenance.assumption
    ]
    if len(openings) != 1 or openings[0].value < 0:
        return decline(f"distributive transfer remainder requires one opening {singular} stock for {entity!r}")
    opening = evaluate(str(openings[0].value), {}, ctx.log, source="transfer-opening-stock")

    # Account explicitly for the distributive factor pair (per-recipient count x recipients)
    # on sentence `group_q.provenance.sentence` so value-accounting verifies both operands.
    sent_idx = group_q.provenance.sentence
    group_reading = next((r for r in ctx.premises if r.sentence_index == sent_idx), None)
    group_total: float | None = None
    if group_reading is not None:
        counted = [
            u for u in group_reading.units
            if u.features.get("value_kind") == "count" and "value" in u.features
        ]
        per_unit = next(
            (u for u in counted if u.features.get("lemma") == singular), None
        )
        recip_units = [u for u in counted if u is not per_unit]
        if per_unit is not None and len(recip_units) == 1:
            per_val = float(per_unit.features["value"])
            rec_val = float(recip_units[0].features["value"])
            if abs(per_val * rec_val - group_q.value) < 1e-6:
                rec_lemma = recip_units[0].features.get("lemma", "")
                for rg in rel_groups:
                    if rg.container and rec_lemma and rg.container != rec_lemma:
                        return decline("group-total reference recipient differs from distributive transfer")
                    if rg.per_member and abs(rg.per_member - rec_val) > 1e-6:
                        return decline("group-total reference recipient count differs from distributive transfer")
                group_total = evaluate(
                    f"{per_val} * {rec_val}", {}, ctx.log, source="transfer-group-total",
                )
                ctx.log.period_operands[(sent_idx, per_unit.uid)] = per_val
                ctx.log.period_operands[(sent_idx, recip_units[0].uid)] = rec_val
    if group_total is None:
        group_total = evaluate(str(group_q.value), {}, ctx.log, source="transfer-group-total")
    recipient_amounts: dict[str, float] = {}
    assumptions: list[AnswerAssumption] = []
    consumed: list[BatchEvidence] = []

    for rg in rel_groups:
        if rg.attribute and rg.attribute != entity:
            return decline("group-total transfer comparison references a different giver")
        if ctx.reg.word_in_category(rg.marker, "higher"):
            op = "+"
        elif ctx.reg.word_in_category(rg.marker, "lower"):
            op = "-"
        else:
            return decline(f"unrecognized comparative direction {rg.marker!r}")
        amt = evaluate(
            f"{group_total} {op} {rg.value}", {}, ctx.log, source="transfer-relative-to-group",
        )
        if amt < 0:
            return decline(f"transfer to {rg.measure!r} would be negative")
        if rg.measure in recipient_amounts:
            return decline(f"duplicate transfer recorded for recipient {rg.measure!r}")
        recipient_amounts[rg.measure] = amt
        consumed.append(rg)

    pending = list(rel_persons)
    while pending:
        progressed = False
        remaining_pending: list[BatchEvidence] = []
        for rp in pending:
            if rp.container in recipient_amounts:
                if ctx.reg.word_in_category(rp.marker, "higher"):
                    op = "+"
                elif ctx.reg.word_in_category(rp.marker, "lower"):
                    op = "-"
                else:
                    return decline(f"unrecognized comparative direction {rp.marker!r}")
                amt = evaluate(
                    f"{recipient_amounts[rp.container]} {op} {rp.value}",
                    {},
                    ctx.log,
                    source="transfer-relative-to-person",
                )
                if amt < 0:
                    return decline(f"transfer to {rp.measure!r} would be negative")
                if rp.measure in recipient_amounts:
                    return decline(f"duplicate transfer recorded for recipient {rp.measure!r}")
                recipient_amounts[rp.measure] = amt
                consumed.append(rp)
                if rp.attribute == "open-giver-pronoun":
                    assumptions.append(
                        AnswerAssumption(
                            "same-giver-continuation",
                            f"Continues {entity!r}'s earlier transfer account for the open subject pronoun.",
                            (rp.provenance.sentence,),
                        )
                    )
                progressed = True
            else:
                remaining_pending.append(rp)
        if not progressed:
            return decline("relative recipient transfer references an unknown earlier recipient")
        pending = remaining_pending

    all_given = [group_total, *recipient_amounts.values()]
    total_given = (
        all_given[0]
        if len(all_given) == 1
        else evaluate(" + ".join(str(x) for x in all_given), {}, ctx.log, source="transfer-total-given")
    )
    left = evaluate(f"{opening} - {total_given}", {}, ctx.log, source="transfer-stock-left")
    if left < -1e-9:
        return decline("total transferred items exceed opening stock")
    if not math.isclose(left, round(left), abs_tol=1e-6):
        return decline("remaining stock after transfers is not a whole number")
    left = float(round(left))

    ctx.log.consumed_batch_keys.update(b.key() for b in consumed)
    return Answer(
        "number",
        left,
        f"{entity!r}'s remaining {singular}s after distributive and relative transfers",
        assumptions=tuple(assumptions),
    )
