"""Associate service charges and coverage with the person responsible for payment."""

from __future__ import annotations

from dataclasses import dataclass

from ....kernel.answer import Answer
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import Selection, decline
from ....kernel.model import BatchEvidence, Expenditure, Quantity


@dataclass(frozen=True)
class ServiceAccount:
    currency: str
    charges: tuple[tuple[BatchEvidence, BatchEvidence | None], ...]
    excluded: tuple[BatchEvidence, ...]


def select_service_account(ctx, entity: str) -> Selection[ServiceAccount] | None:
    """Pair adjustments before separating owners, so exclusions cannot reattach coverage."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    charges = [b for b in batches if b.kind == "service-charge"]
    pct_covs = [b for b in batches if b.kind == "service-coverage-percent"]
    flat_covs = [b for b in batches if b.kind == "service-coverage-flat"]
    if charges or pct_covs or flat_covs:
        charges.extend(
            b
            for b in batches
            if b.kind == "definite-item-cost" and ctx.reg.word_in_category(b.entity, "service_charge_noun")
        )
    if not charges and not pct_covs and not flat_covs:
        return None
    if not charges:
        return Selection.blocked("coverage stated without any billed service charge")

    # A possessive determiner outside a nested possessor can only
    # continue a uniquely established participant (e.g. a dependent).
    nested = {row.provenance.sentence for row in charges if row.marker}
    actors = {
        name
        for reading in ctx.premises
        for unit in reading.units
        for name in (
            unit.features.get("fold") if unit.sense() == "name" else None,
            unit.features.get("owner") if reading.sentence_index not in nested else None,
        )
        if name and not ctx.reg.word_in_category(name, "possessive_determiner")
    }

    currencies = {c.measure for c in charges if c.measure}
    if len(currencies) != 1:
        return Selection.blocked("service charges must share one currency")
    currency = next(iter(currencies))
    if any(f.measure and f.measure != currency for f in flat_covs):
        return Selection.blocked("flat coverage currency disagrees with billed service charge")

    # Order all charge and coverage rows in document order; each coverage
    # applies to the immediately preceding charge (at most one coverage per charge).
    events = sorted(
        [*charges, *pct_covs, *flat_covs],
        key=lambda b: (b.provenance.sentence, b.position),
    )
    paired: list[tuple[BatchEvidence, BatchEvidence | None]] = []
    for ev in events:
        if ev.kind in ("service-charge", "definite-item-cost"):
            if ev.value < 0:
                return Selection.blocked("service charge must be nonnegative")
            paired.append((ev, None))
        else:
            if not paired or paired[-1][1] is not None:
                return Selection.blocked("coverage must pair with one preceding service charge")
            paired[-1] = (paired[-1][0], ev)

    # Guard: any unparsed sentence carrying a currency amount (e.g., verbless
    # "His doctor's visits $300") must NOT be silently dropped!
    accounted_sents = {ev.provenance.sentence for ev in events}
    for prem in ctx.premises:
        if prem.sentence_index in accounted_sents:
            continue
        if any(
            u.sense() == "noun"
            and u.features.get("value_kind") == "count"
            and ctx.reg.unit_in_category(u, "currency")
            for u in prem.units
        ):
            return Selection.blocked("an unparsed monetary charge prevents computing net service cost")

    selected, excluded, lines = [], [], []
    for charge, cov in paired:
        owner = charge.entity
        if charge.marker or ctx.reg.word_in_category(owner, "possessive_determiner"):
            if len(actors) != 1:
                return Selection.blocked("service charge has no unique possessor")
            (owner,) = actors
        if not owner or charge.kind != "service-charge":
            return Selection.blocked("a service charge needs an explicit owner")
        if cov and cov.entity:
            if ctx.reg.word_in_category(cov.entity, "possessive_determiner"):
                if actors != {owner}:
                    return Selection.blocked("coverage has no unique owner")
            elif cov.entity != owner:
                return Selection.blocked("coverage and charge have different owners")
        rows = [charge, cov] if cov else [charge]
        if owner != entity:
            excluded.extend(rows)
            continue
        selected.extend(rows)
        lines.append((charge, cov))
    if not selected:
        return Selection.blocked("no service charge belongs to the requested participant")
    return Selection(ServiceAccount(currency, tuple(lines), tuple(excluded)), tuple(selected))


def resolve_service_coverage_net(ctx, entity: str, measure: str, ask_verb: str) -> Answer | None:
    selection = select_service_account(ctx, entity)
    if selection is None:
        return None
    if selection.failure:
        return selection.decline()
    if not ctx.reg.word_in_category(ask_verb, "payment_verb") and not ctx.reg.word_in_category(
        ask_verb, "spend_verb"
    ):
        return decline("service coverage net cost requires a payment or spending ask")
    if measure != "currency" and not ctx.reg.word_in_category(measure, "currency"):
        return decline("service coverage net cost requires a currency ask")
    account = selection.value
    parts: list[float] = []
    for charge, cov in account.charges:
        if cov is None:
            parts.append(evaluate(str(charge.value), {}, ctx.log, source="service-charge-uncovered"))
        elif cov.kind == "service-coverage-percent":
            if not 0.0 <= cov.value <= 1.0:
                return decline("coverage percentage must lie between 0% and 100%")
            net = evaluate(
                f"{charge.value} * (1 - {cov.value})",
                {},
                ctx.log,
                source="service-charge-after-percent-coverage",
            )
            parts.append(net)
        else:
            if cov.value < 0 or cov.value > charge.value:
                return decline("flat coverage cannot exceed billed service charge")
            net = evaluate(
                f"{charge.value} - {cov.value}",
                {},
                ctx.log,
                source="service-charge-after-flat-coverage",
            )
            parts.append(net)

    total = (
        parts[0]
        if len(parts) == 1
        else evaluate(" + ".join(str(p) for p in parts), {}, ctx.log, source="service-coverage-total")
    )
    result = selection.project(
        ctx,
        "service-net",
        total,
        f"total out-of-pocket charges after coverage for {entity!r}",
        unit=account.currency,
    )
    if result.committed:
        ctx.log.excluded_measurement_keys.update(row.key() for row in account.excluded)
    return result


def resolve_shared_and_sole_spend(ctx, entity: str, measure: str, ask_verb: str) -> Answer | None:
    """Resolve one participant's equal share of shared group purchases plus sole purchases."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    splits = [b for b in batches if b.kind == "shared-split-group"]
    if not splits:
        return None
    if not ctx.reg.word_in_category(ask_verb, "spend_verb") and not ctx.reg.word_in_category(
        ask_verb, "payment_verb"
    ):
        return decline("shared cost split requires a spending or payment ask")
    if measure != "currency" and not ctx.reg.word_in_category(measure, "currency"):
        return decline("shared cost split requires a currency ask")
    if len(splits) != 1 or splits[0].entity != entity:
        return decline(f"no unique shared cost split for {entity!r}")
    split = splits[0]
    if split.value <= 0 or not float(split.value).is_integer():
        return decline("shared split participant count must be a positive whole number")
    if split.attribute == "other":
        payers = evaluate(f"{split.value} + 1", {}, ctx.log, source="shared-split-payers")
    else:
        payers = evaluate(str(split.value), {}, ctx.log, source="shared-split-payers")
    if payers < 2:
        return decline("shared cost split requires at least two payers")

    measured_quotes = [b for b in batches if b.kind == "measured-item-amount"]
    sole_costs = [b for b in batches if b.kind == "sole-purchase-cost"]
    if any(s.entity != entity for s in sole_costs):
        return decline("sole purchase belongs to a different participant")

    shared_parts: list[float] = []
    for mq in measured_quotes:
        if mq.value <= 0 or mq.per_member <= 0:
            return decline("measured shared purchase must have positive quantity and unit price")
        shared_parts.append(
            evaluate(f"{mq.value} * {mq.per_member}", {}, ctx.log, source="shared-measured-purchase")
        )

    # Also include currency purchase quantities attributed to the plural group
    # (e.g. "They also buy $80 of condiments and propane...").
    for q in ctx.store.by_kind(Quantity):
        if (
            not q.is_state
            and q.entity != entity
            and ctx.reg.word_in_category(q.verb, "purchase")
            and ctx.reg.word_in_category(q.measure, "currency")
        ):
            shared_parts.append(evaluate(str(q.value), {}, ctx.log, source="shared-lump-purchase"))

    if not shared_parts:
        return decline("no shared purchases found to split")

    shared_total = (
        shared_parts[0]
        if len(shared_parts) == 1
        else evaluate(" + ".join(str(p) for p in shared_parts), {}, ctx.log, source="shared-group-total")
    )
    my_share = evaluate(f"{shared_total} / {payers}", {}, ctx.log, source="shared-equal-share")

    sole_parts: list[float] = []
    for sc in sole_costs:
        if sc.value < 0:
            return decline("sole purchase cost must be nonnegative")
        sole_parts.append(evaluate(str(sc.value), {}, ctx.log, source="sole-purchase-cost"))
    for exp in ctx.store.by_kind(Expenditure):
        if exp.entity == entity and exp.basis == "purchase" and not exp.provenance.modal:
            if exp.value < 0:
                return decline("sole purchase expenditure must be nonnegative")
            sole_parts.append(evaluate(str(exp.value), {}, ctx.log, source="sole-purchase-expenditure"))
    for q in ctx.store.by_kind(Quantity):
        if (
            not q.is_state
            and q.entity == entity
            and ctx.reg.word_in_category(q.verb, "purchase")
            and ctx.reg.word_in_category(q.measure, "currency")
        ):
            sole_parts.append(evaluate(str(q.value), {}, ctx.log, source="sole-lump-purchase"))

    if sole_parts:
        sole_sum = (
            sole_parts[0]
            if len(sole_parts) == 1
            else evaluate(" + ".join(str(p) for p in sole_parts), {}, ctx.log, source="sole-total")
        )
        total = evaluate(f"{my_share} + {sole_sum}", {}, ctx.log, source="shared-plus-sole-total")
    else:
        total = my_share

    ctx.log.consumed_batch_keys.update(b.key() for b in (*splits, *measured_quotes, *sole_costs))
    return Answer(
        "number",
        total,
        f"{entity!r}'s 1/{payers:g} share of {shared_total:g} plus sole expenses",
    )
