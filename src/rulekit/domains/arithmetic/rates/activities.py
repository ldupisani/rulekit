"""Bound production by participant and active days."""

from __future__ import annotations

import math

from ....kernel.answer import Answer
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import decline, singular_form
from ....kernel.model import BatchEvidence


def _same_single_participant(asked: str, stated: str, all_stated: set[str]) -> bool:
    if asked == stated:
        return True
    # Allow title/prefix match ('grandpa' -> 'grandpa lou') ONLY when the document has one participant.
    return len(all_stated) == 1 and asked in stated.split()


@consumer(
    "max-items-over-days",
    batch_kinds=(
        "day-activity-duration",
        "day-relative-item-count",
        "media-item-duration",
        "scheduled-event-duration",
        "uniform-section-size",
    ),
    fact_kinds=(),
)
def resolve_max_items_over_days(ctx) -> Answer:
    """Compute floor(day1_duration / item_duration) * (1 + sum(relative multipliers))."""
    horizon = ctx.local("day-count-horizon", "input")
    if horizon is None:
        return decline("maximum items ask requires an explicit day-count horizon")
    asked_entity = ctx.query["entity"]
    asked_item = singular_form(ctx.reg, ctx.query["item"])
    asked_days = float(horizon["day_count"])
    day_unit = singular_form(ctx.reg, str(horizon.get("day_unit", "")))
    if (
        asked_days < 2
        or not float(asked_days).is_integer()
        or not ctx.reg.word_in_category(day_unit, "calendar_day_unit")
    ):
        return decline("day-count horizon must name an integer number of days >= 2")

    batches = list(ctx.store.by_kind(BatchEvidence))
    item_durs = [
        b
        for b in batches
        if (b.kind in ("media-item-duration", "scheduled-event-duration") and b.entity == asked_item)
        or (b.kind == "uniform-section-size" and b.container == asked_item)
    ]
    sessions = [b for b in batches if b.kind == "day-activity-duration"]
    rels = [b for b in batches if b.kind == "day-relative-item-count"]

    if len(item_durs) != 1 or len(sessions) != 1:
        return decline("max-items calculation needs one per-item duration and one base day duration")
    item_dur = item_durs[0]
    session = sessions[0]
    if item_dur.value <= 0:
        return decline("per-item duration must be positive")
    if session.marker != asked_item:
        return decline(f"session item {session.marker!r} differs from asked {asked_item!r}")

    all_entities = {session.entity, *(r.entity for r in rels)}
    if not _same_single_participant(asked_entity, session.entity, all_entities):
        return decline(f"session participant {session.entity!r} differs from asked {asked_entity!r}")

    # Convert compound duration (d1 + d2) into item_dur's unit.
    f1 = ctx.reg.unit_conversion_factor(session.measure, item_dur.measure, allow_cadence=False)
    if f1 is None:
        return decline(f"cannot convert {session.measure!r} to {item_dur.measure!r}")
    total_dur = evaluate(f"{session.value} * {f1}", {}, ctx.log, source="activity-duration-part1")
    if session.attribute and session.per_member > 0:
        f2 = ctx.reg.unit_conversion_factor(session.attribute, item_dur.measure, allow_cadence=False)
        if f2 is None:
            return decline(f"cannot convert {session.attribute!r} to {item_dur.measure!r}")
        part2 = evaluate(f"{session.per_member} * {f2}", {}, ctx.log, source="activity-duration-part2")
        total_dur = evaluate(f"{total_dur} + {part2}", {}, ctx.log, source="activity-duration-total")

    raw_day1 = evaluate(f"{total_dur} / {item_dur.value}", {}, ctx.log, source="activity-day1-raw-items")
    day1_count = float(math.floor(raw_day1 + 1e-9))
    if day1_count <= 0:
        return decline("session duration is shorter than a single full-length item")

    day_counts: dict[str, float] = {session.container.casefold(): day1_count}
    consumed = [item_dur, session]
    for rel in rels:
        if rel.measure != asked_item:
            return decline(f"relative day item {rel.measure!r} differs from asked {asked_item!r}")
        if not _same_single_participant(asked_entity, rel.entity, all_entities):
            return decline("relative day activity names a different participant")
        ref_day = rel.marker.casefold()
        cur_day = rel.container.casefold()
        if ref_day not in day_counts or cur_day in day_counts:
            return decline("relative day count references an unknown or duplicate weekday")
        if rel.value <= 0:
            return decline("relative day multiplier must be positive")
        day_counts[cur_day] = evaluate(
            f"{day_counts[ref_day]} * {rel.value}",
            {},
            ctx.log,
            source="activity-relative-day-items",
        )
        consumed.append(rel)

    if len(day_counts) != int(asked_days):
        return decline(f"recorded {len(day_counts)} days, expected {int(asked_days)}")

    total_items = (
        day1_count
        if len(day_counts) == 1
        else evaluate(
            " + ".join(str(v) for v in day_counts.values()),
            {},
            ctx.log,
            source="activity-max-items-total",
        )
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in consumed)
    return Answer(
        "number",
        total_items,
        f"maximum full-length {asked_item}s watched across {int(asked_days)} days",
    )
