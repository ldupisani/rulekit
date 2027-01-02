"""Conserve stock across distributive transfers and relative recipient amounts."""

from __future__ import annotations

import math
from dataclasses import dataclass

from ....kernel.answer import Answer, AnswerAssumption
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import Selection, decline, singular_form
from ....kernel.model import BatchEvidence, Quantity
from ....kernel.resource_equations import resource_residual
from ....kernel.totals import accumulation_sign


@dataclass(frozen=True)
class TransferAccount:
    opening: Quantity
    distributed: Quantity
    recipients: tuple[tuple[str, float], ...]
    total: float
    remaining: float
    assumptions: tuple[AnswerAssumption, ...]


def select_transfer_account(ctx, entity, measure) -> Selection[TransferAccount] | None:
    """Resolve all participants and check conservation before choosing a projection."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    rel_groups = [b for b in batches if b.kind == "recipient-relative-to-group" and b.entity == entity]
    rel_persons = [
        b
        for b in batches
        if b.kind == "recipient-relative-to-person"
        and (b.entity == entity or b.attribute == "open-giver-pronoun")
    ]
    if not rel_groups and not rel_persons:
        return None

    singular = singular_form(ctx.reg, measure)
    earliest_rel_sent = min(b.provenance.sentence for b in (*rel_groups, *rel_persons))
    group_qs = [
        q
        for q in ctx.store.by_kind(Quantity)
        if q.entity == entity
        and q.measure == singular
        and not q.is_state
        and not q.provenance.modal
        and not q.provenance.assumption
        and q.provenance.sentence < earliest_rel_sent
        and accumulation_sign(q.verb, ctx.reg, strict=True, measure=singular) == -1
    ]
    if len(group_qs) != 1 or group_qs[0].value <= 0:
        return Selection.blocked(
            f"distributive transfer remainder needs one prior group transfer for {entity!r}"
        )
    group_q = group_qs[0]
    openings = [
        q
        for q in ctx.store.by_kind(Quantity)
        if q.entity == entity
        and q.measure == singular
        and q.is_state
        and not q.provenance.modal
        and not q.provenance.assumption
    ]
    if len(openings) != 1 or openings[0].value < 0:
        return Selection.blocked(
            f"distributive transfer remainder requires one opening {singular} stock for {entity!r}"
        )
    if openings[0].provenance.sentence >= group_q.provenance.sentence:
        return Selection.blocked("the group transfer must follow the opening holding")
    opening = evaluate(str(openings[0].value), {}, ctx.log, source="transfer-opening-stock")

    # Account explicitly for the distributive factor pair (per-recipient count x recipients)
    # on sentence `group_q.provenance.sentence` so value-accounting verifies both operands.
    sent_idx = group_q.provenance.sentence
    group_reading = next((r for r in ctx.premises if r.sentence_index == sent_idx), None)
    group_total: float | None = None
    if group_reading is not None:
        counted = [
            u
            for u in group_reading.units
            if u.features.get("value_kind") == "count" and "value" in u.features
        ]
        per_unit = next((u for u in counted if u.features.get("lemma") == singular), None)
        recip_units = [u for u in counted if u is not per_unit]
        if per_unit is not None and len(recip_units) == 1:
            per_val = float(per_unit.features["value"])
            rec_val = float(recip_units[0].features["value"])
            if abs(per_val * rec_val - group_q.value) < 1e-6:
                rec_lemma = recip_units[0].features.get("lemma", "")
                for rg in rel_groups:
                    if rg.container and rec_lemma and rg.container != rec_lemma:
                        return Selection.blocked(
                            "group-total reference recipient differs from distributive transfer"
                        )
                    if rg.per_member and abs(rg.per_member - rec_val) > 1e-6:
                        return Selection.blocked(
                            "group-total reference recipient count differs from distributive transfer"
                        )
                group_total = evaluate(
                    f"{per_val} * {rec_val}",
                    {},
                    ctx.log,
                    source="transfer-group-total",
                )
                ctx.log.source_operands[(sent_idx, per_unit.uid)] = per_val
                ctx.log.source_operands[(sent_idx, recip_units[0].uid)] = rec_val
    if group_total is None:
        group_total = evaluate(str(group_q.value), {}, ctx.log, source="transfer-group-total")
    recipient_amounts: dict[str, float] = {}
    assumptions: list[AnswerAssumption] = []
    consumed: list[BatchEvidence] = []

    for rg in rel_groups:
        if rg.attribute and rg.attribute != entity:
            return Selection.blocked("group-total transfer comparison references a different giver")
        if ctx.reg.word_in_category(rg.marker, "higher"):
            op = "+"
        elif ctx.reg.word_in_category(rg.marker, "lower"):
            op = "-"
        else:
            return Selection.blocked(f"unrecognized comparative direction {rg.marker!r}")
        amt = evaluate(
            f"{group_total} {op} {rg.value}",
            {},
            ctx.log,
            source="transfer-relative-to-group",
        )
        if amt < 0:
            return Selection.blocked(f"transfer to {rg.measure!r} would be negative")
        if rg.measure in recipient_amounts:
            return Selection.blocked(f"duplicate transfer recorded for recipient {rg.measure!r}")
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
                    return Selection.blocked(f"unrecognized comparative direction {rp.marker!r}")
                amt = evaluate(
                    f"{recipient_amounts[rp.container]} {op} {rp.value}",
                    {},
                    ctx.log,
                    source="transfer-relative-to-person",
                )
                if amt < 0:
                    return Selection.blocked(f"transfer to {rp.measure!r} would be negative")
                if rp.measure in recipient_amounts:
                    return Selection.blocked(f"duplicate transfer recorded for recipient {rp.measure!r}")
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
            return Selection.blocked("relative recipient transfer references an unknown earlier recipient")
        pending = remaining_pending

    all_given = [group_total, *recipient_amounts.values()]
    total_given = (
        all_given[0]
        if len(all_given) == 1
        else evaluate(" + ".join(str(x) for x in all_given), {}, ctx.log, source="transfer-total-given")
    )
    left = resource_residual([opening], [total_given], ctx.log, source="transfer-stock-left")
    if left < -1e-9:
        return Selection.blocked("total transferred items exceed opening stock")
    if not math.isclose(left, round(left), abs_tol=1e-6):
        return Selection.blocked("remaining stock after transfers is not a whole number")
    left = float(round(left))

    account = TransferAccount(
        openings[0], group_q, tuple(recipient_amounts.items()), total_given, left, tuple(assumptions)
    )
    return Selection(account, (group_q, *consumed), (openings[0],))


def transfer_amount(ctx, entity: str, measure: str, ask_verb: str) -> Answer | None:
    selected = select_transfer_account(ctx, entity, measure)
    if selected is None:
        return None
    if selected.failure:
        return selected.decline()
    account = selected.value
    unit = account.opening.measure
    if ctx.reg.word_in_category(ask_verb, "state"):
        if ctx.query.get("start_state") == "true":
            value, role, detail = account.opening.value, "opening", "opening holding before transfers"
        else:
            value, role = account.remaining, "remaining"
            detail = f"{entity!r}'s remaining {unit}s after distributive and relative transfers"
    elif (
        not ctx.query.get("start_state")
        and ctx.reg.word_in_category(ask_verb, "recipient_giving_action")
        and all(row.verb == ask_verb for row in selected.sources)
    ):
        value, role, detail = account.total, "outgoing", "total outgoing transfers"
    else:
        return decline("a transfer account cannot establish the requested activity")
    return selected.project(
        ctx, "transfer-" + role, value, detail, unit=unit, assumptions=account.assumptions
    )
