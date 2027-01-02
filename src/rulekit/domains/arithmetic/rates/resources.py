"""Apply periodic losses to inventories or invert net population changes."""

from __future__ import annotations

import math

from ....kernel.answer import Answer
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import decline, singular_form
from ....kernel.model import BatchEvidence, Quantity
from ....kernel.rate_calculation import apply_rate, convert_duration
from .recurrence import RecurringSchedule


@consumer(
    "periodic-depletion-remainder",
    batch_kinds=("depletion-agent-cohort", "per-agent-species-loss", "periodic-species-loss"),
    fact_kinds=("Quantity",),
)
def resolve_periodic_depletion_remainder(ctx) -> Answer:
    """Subtract periodic species losses (direct or multiplied by agent count) over a horizon."""
    horizon = ctx.local("depletion-horizon", "input")
    if horizon is None:
        return decline("periodic depletion ask requires an explicit time horizon")
    try:
        horizon_val = float(horizon["horizon_value"])
    except (KeyError, TypeError, ValueError):
        return decline("periodic depletion horizon needs a positive numeric duration")
    horizon_unit = singular_form(ctx.reg, str(horizon.get("horizon_unit", "")))
    if horizon_val <= 0 or not horizon_unit:
        return decline("periodic depletion horizon must be positive with a named duration unit")

    batches = list(ctx.store.by_kind(BatchEvidence))
    direct_losses = [b for b in batches if b.kind == "periodic-species-loss"]
    agent_losses = [b for b in batches if b.kind == "per-agent-species-loss"]
    agent_cohorts = [b for b in batches if b.kind == "depletion-agent-cohort"]
    if not direct_losses and not agent_losses:
        return decline("no periodic depletion rates were stated")

    # Opening stock counts (state quantities, grouped by species).
    opening_by_species: dict[str, list[Quantity]] = {}
    for q in ctx.store.by_kind(Quantity):
        if q.is_state and q.value >= 0 and not q.provenance.modal and not q.provenance.assumption:
            opening_by_species.setdefault(q.measure, []).append(q)

    # Resolve requested target species: explicit pair OR direct species OR pack-declared superordinate.
    targets: list[str] = []
    if "item_a" in ctx.query and "item_b" in ctx.query:
        a = singular_form(ctx.reg, ctx.query["item_a"])
        b = singular_form(ctx.reg, ctx.query["item_b"])
        if a == b:
            return decline("conjoined depletion ask names the same species twice")
        targets = [a, b]
    elif "group" in ctx.query:
        group = singular_form(ctx.reg, ctx.query["group"])
        if group in opening_by_species:
            targets = [group]
        elif group in ctx.reg.coordinated_superordinate_categories:
            targets = sorted(sp for sp in opening_by_species if ctx.reg.word_in_category(sp, group))
            if not targets:
                return decline(f"no opening counts belong to superordinate category {group!r}")
        else:
            return decline(f"no opening count or coordinated superordinate exists for {group!r}")
    else:
        return decline("periodic depletion ask does not specify target items")

    # Map agent cohorts by agent lemma.
    cohorts_by_agent: dict[str, list[BatchEvidence]] = {}
    for c in agent_cohorts:
        cohorts_by_agent.setdefault(c.entity, []).append(c)

    # Aggregate total loss per species over the requested horizon.
    losses_by_species: dict[str, list[float]] = {sp: [] for sp in targets}
    consumed_batches: list[BatchEvidence] = []

    for loss in (*direct_losses, *agent_losses):
        cohort = None
        if loss.kind == "per-agent-species-loss":
            matched_cohorts = cohorts_by_agent.get(loss.entity, [])
            if len(matched_cohorts) != 1:
                return decline(f"per-agent rate for {loss.entity!r} requires exactly one agent count")
            cohort = matched_cohorts[0]
            if cohort.value <= 0 or not float(cohort.value).is_integer():
                return decline("active agent cohort count must be a positive whole number")
        total_loss = RecurringSchedule(loss.value, loss.marker).total(
            ctx,
            horizon_val,
            horizon_unit,
            allow_cadence=False,
            periods_source="depletion-agent-periods" if cohort else "depletion-horizon-periods",
            source="depletion-agent-loss" if cohort else "depletion-direct-loss",
            agents=cohort.value if cohort else None,
        )
        if total_loss is None:
            return decline(f"cannot convert horizon {horizon_unit!r} to loss period {loss.marker!r}")
        if loss.measure in losses_by_species:
            losses_by_species[loss.measure].append(total_loss)
            consumed_batches.append(loss)
            if cohort:
                consumed_batches.append(cohort)

    remainders: list[float] = []
    for sp in targets:
        qs = opening_by_species.get(sp, [])
        if len(qs) != 1:
            return decline(f"species {sp!r} requires exactly one opening inventory count")
        opening = evaluate(str(qs[0].value), {}, ctx.log, source="depletion-opening")
        sp_losses = losses_by_species[sp]
        if not sp_losses:
            rem = opening
        else:
            combined_loss = (
                sp_losses[0]
                if len(sp_losses) == 1
                else evaluate(
                    " + ".join(str(x) for x in sp_losses),
                    {},
                    ctx.log,
                    source="depletion-species-loss",
                )
            )
            rem = evaluate(f"{opening} - {combined_loss}", {}, ctx.log, source="depletion-species-remainder")
        if rem < -1e-9:
            return decline(f"periodic depletion of {sp!r} exceeds opening stock")
        if not math.isclose(rem, round(rem), abs_tol=1e-6):
            return decline(f"remaining {sp!r} count is not a whole number")
        remainders.append(float(round(rem)))

    total_remaining = (
        remainders[0]
        if len(remainders) == 1
        else evaluate(" + ".join(str(r) for r in remainders), {}, ctx.log, source="depletion-total-remaining")
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in consumed_batches)
    return Answer(
        "number",
        total_remaining,
        f"remaining {', '.join(targets)} after {horizon_val:g} {horizon_unit}",
    )


@consumer("initial-population-from-rates",
    batch_kinds=(
        "population-after-duration", "population-rate-delta",
    ),
    fact_kinds=(),
)
def resolve_initial_population_from_rates(ctx) -> Answer:
    """Invert periodic birth/death net flow from a future count back to initial stock."""
    asked_item = singular_form(ctx.reg, ctx.query["measure"])
    asked_loc = ctx.query["location"]
    batches = list(ctx.store.by_kind(BatchEvidence))
    afters = [
        b
        for b in batches
        if b.kind == "population-after-duration" and b.measure == asked_item and b.entity == asked_loc
    ]
    if len(afters) != 1:
        return decline(
            f"initial population reconstruction requires one future count of {asked_item!r} in {asked_loc!r}"
        )
    after = afters[0]

    deltas = [b for b in batches if b.kind == "population-rate-delta"]
    matching_deltas: list[BatchEvidence] = []
    for d in deltas:
        if d.measure == asked_item or (
            ctx.reg.word_in_category(d.measure, "young_animal_noun") and d.attribute == asked_item
        ):
            matching_deltas.append(d)
    if not matching_deltas:
        return decline(f"no periodic birth/death rates found for {asked_item!r}")

    net_changes: list[float] = []
    for d in matching_deltas:
        periods = convert_duration(
            after.per_member,
            after.container,
            d.container,
            ctx.reg,
            ctx.log,
            source="population-rate-periods",
            allow_cadence=True,
        )
        if periods is None or periods <= 0:
            return decline(f"cannot convert {after.container!r} to rate period {d.container!r}")
        change = apply_rate(d, periods, ctx.log, source="population-rate-flow")
        net_changes.append(change if d.sign >= 0 else -change)

    total_delta = net_changes[0]
    for c in net_changes[1:]:
        expr = f"{total_delta} + {c}" if c >= 0 else f"{total_delta} - {abs(c)}"
        total_delta = evaluate(expr, {}, ctx.log, source="population-net-delta")

    initial = (
        evaluate(f"{after.value} - {total_delta}", {}, ctx.log, source="population-initial-stock")
        if total_delta >= 0
        else evaluate(f"{after.value} + {abs(total_delta)}", {}, ctx.log, source="population-initial-stock")
    )
    if initial < 0:
        return decline("reconstructed initial population would be negative")
    ctx.log.consumed_batch_keys.update(b.key() for b in (after, *matching_deltas))
    return Answer("number", initial, f"initial {asked_item!r} in {asked_loc!r} before net flow")
