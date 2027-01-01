"""Phase 6 resolver: periodic multi-species depletion (direct periodic losses
and multi-agent per-agent periodic capture/shipment rates) across an explicit
temporal horizon, supporting explicit conjunctions and pack-declared
coordinated superordinates.
"""

from __future__ import annotations

import math

from .answer import Answer
from .consumers.stated import decline
from .evaluate import evaluate
from .model import BatchEvidence, Quantity


def resolve_periodic_depletion_remainder(ctx) -> Answer:
    """Subtract periodic species losses (direct or multiplied by agent count) over a horizon."""
    horizon = ctx.local("depletion-horizon", "input")
    if horizon is None:
        return decline("periodic depletion ask requires an explicit time horizon")
    try:
        horizon_val = float(horizon["horizon_value"])
    except (KeyError, TypeError, ValueError):
        return decline("periodic depletion horizon needs a positive numeric duration")
    horizon_unit = ctx.reg.plural_to_singular.get(
        str(horizon.get("horizon_unit", "")),
        str(horizon.get("horizon_unit", "")),
    )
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
        a = ctx.reg.plural_to_singular.get(ctx.query["item_a"], ctx.query["item_a"])
        b = ctx.reg.plural_to_singular.get(ctx.query["item_b"], ctx.query["item_b"])
        if a == b:
            return decline("conjoined depletion ask names the same species twice")
        targets = [a, b]
    elif "group" in ctx.query:
        group = ctx.reg.plural_to_singular.get(ctx.query["group"], ctx.query["group"])
        if group in opening_by_species:
            targets = [group]
        elif group in ctx.reg.coordinated_superordinate_categories:
            targets = sorted(
                sp for sp in opening_by_species
                if ctx.reg.word_in_category(sp, group)
            )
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

    for loss in direct_losses:
        factor = ctx.reg.unit_conversion_factor(horizon_unit, loss.marker, allow_cadence=False)
        if factor is None:
            return decline(f"cannot convert horizon {horizon_unit!r} to loss period {loss.marker!r}")
        periods = evaluate(
            f"{horizon_val} * {factor}", {}, ctx.log, source="depletion-horizon-periods",
        )
        total_loss = evaluate(
            f"{loss.value} * {periods}", {}, ctx.log, source="depletion-direct-loss",
        )
        if loss.measure in losses_by_species:
            losses_by_species[loss.measure].append(total_loss)
            consumed_batches.append(loss)

    for loss in agent_losses:
        matched_cohorts = cohorts_by_agent.get(loss.entity, [])
        if len(matched_cohorts) != 1:
            return decline(f"per-agent rate for {loss.entity!r} requires exactly one agent count")
        cohort = matched_cohorts[0]
        if cohort.value <= 0 or not float(cohort.value).is_integer():
            return decline("active agent cohort count must be a positive whole number")
        factor = ctx.reg.unit_conversion_factor(horizon_unit, loss.marker, allow_cadence=False)
        if factor is None:
            return decline(f"cannot convert horizon {horizon_unit!r} to rate period {loss.marker!r}")
        periods = evaluate(
            f"{horizon_val} * {factor}", {}, ctx.log, source="depletion-agent-periods",
        )
        total_loss = evaluate(
            f"{cohort.value} * {loss.value} * {periods}", {}, ctx.log, source="depletion-agent-loss",
        )
        if loss.measure in losses_by_species:
            losses_by_species[loss.measure].append(total_loss)
            consumed_batches.append(loss)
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
                    " + ".join(str(x) for x in sp_losses), {}, ctx.log, source="depletion-species-loss",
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
