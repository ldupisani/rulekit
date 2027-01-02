"""Project a time-scoped age by a whole number of calendar intervals.

The temporal origo restricts which age can serve as the starting value.
Partial intervals require a birthday anchor beyond the stated age.
"""

from __future__ import annotations

from . import ConsumerContext, consumer


@consumer("age-projected", time_scoped=True,
    batch_kinds=(),
    fact_kinds=(
        "Atom", "Existential", "PercentChange", "Predication", "Quantified", "Quantity",
        "Relation", "TotalityTransfer", "VerbalRelation",
    ),
)
def age_projected(ctx: ConsumerContext):
    from ..answer import Answer
    from ..evaluate import evaluate
    from ..rate_calculation import convert_calendar_duration
    from ..totals import _entity_total

    entity, measure = ctx.query["entity"], ctx.query["measure"]
    offset_raw = ctx.query.get("offset")
    if offset_raw is None:
        return Answer(
            "decline", None, "projected age ask has no stated year offset",
        )

    unit = ctx.query.get("offset_unit")
    if not unit or not all(ctx.reg.attribute_value(u, "calendar_months") for u in (unit, measure)):
        return Answer("decline", None, "the age offset needs a known calendar relationship")
    offset = convert_calendar_duration(
        evaluate(str(offset_raw), {}, ctx.log, source="age-projected-offset"),
        unit, measure, ctx.reg, ctx.log, source="age-projected-calendar",
    )
    if offset is None or offset < 0 or not float(offset).is_integer():
        return Answer("decline", None, "a partial age interval needs a more precise birthday anchor")
    base = _entity_total(ctx.store, ctx.reg, entity, measure, ctx.log)
    if base is None:
        return Answer(
            "decline", None, f"no {measure} quantity known for {entity!r}",
        )
    return Answer(
        "number", base + offset,
        f"{entity!r}'s current {measure} {base} + stated offset {offset}",
    )


def _unique_additive_age_diff(
    ctx: ConsumerContext,
    target: str,
    anchor: str,
    target_unit: str,
) -> float | None:
    """Return `age(target) - age(anchor)` in `target_unit` across additive
    (factor == 1, zero-offset) age relations, or None if unreachable or
    inconsistent."""
    from collections import deque

    from ..model import Relation
    from ..rate_calculation import convert_calendar_duration

    if target == anchor:
        return 0.0

    # Build directed additive edges: u -> (v, age(v) - age(u) in target_unit).
    adj: dict[str, list[tuple[str, float]]] = {}
    for rel in ctx.store.by_kind(Relation):
        if rel.provenance.modal or rel.provenance.assumption:
            continue
        if (rel.subject_offset or 0) or (rel.standard_offset or 0):
            continue
        if abs(rel.factor - 1.0) > 1e-9:
            continue
        if not rel.measure or not ctx.reg.word_in_category(rel.measure, "age_measure"):
            continue
        offset = rel.offset
        if rel.measure != target_unit:
            converted = convert_calendar_duration(
                offset, rel.measure, target_unit, ctx.reg, ctx.log,
                source="age-at-milestone-diff-convert",
            )
            if converted is None:
                continue
            offset = converted
        # age(subject) = age(standard) + offset
        adj.setdefault(rel.standard, []).append((rel.subject, float(offset)))
        adj.setdefault(rel.subject, []).append((rel.standard, -float(offset)))

    visited: dict[str, float] = {anchor: 0.0}
    queue = deque([anchor])
    while queue:
        node = queue.popleft()
        cur = visited[node]
        for nxt, delta in adj.get(node, ()):
            candidate = cur + delta
            if nxt in visited:
                if abs(visited[nxt] - candidate) > 1e-6:
                    return None
                continue
            visited[nxt] = candidate
            queue.append(nxt)
    return visited.get(target)


@consumer("age-at-milestone", time_scoped=False, batch_kinds=("milestone-age",),
    fact_kinds=("Quantity", "Relation"),
)
def age_at_milestone(ctx: ConsumerContext):
    """Project an entity's age to a question-local milestone age of an anchor.

    Works in two exact cases:
    1. Time-invariant additive age chain (`factor == 1.0`, zero temporal offset):
       `age(target) = M + (age(target) - age(anchor))`.
    2. Anchored present ages for both `anchor` and `target` (even when derived
       from a multiplicative present relation): `elapsed = M - anchor_now`,
       `age(target) = target_now + elapsed`.
    Multiplicative relations WITHOUT anchored present ages decline safely.
    """
    from ..answer import Answer
    from ..evaluate import evaluate
    from ..model import BatchEvidence, Quantity
    from ..rate_calculation import convert_calendar_duration

    entity = ctx.query["entity"]
    unit_clause = ctx.local("answer-unit", "input")
    if unit_clause and unit_clause.get("requested_unit"):
        measure = str(unit_clause["requested_unit"])
    else:
        measure = ctx.query.get("measure") or "year"

    if not ctx.reg.attribute_value(measure, "calendar_months"):
        return Answer("decline", None, f"unsupported age unit {measure!r}")

    milestones = [
        b for b in ctx.store.by_kind(BatchEvidence)
        if b.kind == "milestone-age" and ctx.owns_local(b.provenance)
    ]
    if len(milestones) != 1:
        return Answer("decline", None, "milestone age ask needs exactly one question-local milestone")
    milestone = milestones[0]
    ctx.log.consumed_batch_keys.add(milestone.key())

    if not milestone.measure or not ctx.reg.attribute_value(milestone.measure, "calendar_months"):
        return Answer("decline", None, "milestone age unit lacks a known calendar relationship")
    milestone_val = convert_calendar_duration(
        milestone.value, milestone.measure, measure, ctx.reg, ctx.log,
        source="age-at-milestone-value",
    )
    if milestone_val is None or milestone_val < 0:
        return Answer("decline", None, "invalid milestone age")

    # Case 1: time-invariant additive relation chain.
    additive_diff = _unique_additive_age_diff(ctx, entity, milestone.entity, measure)
    additive_result = None
    if additive_diff is not None:
        additive_result = evaluate(
            f"{milestone_val} + ({additive_diff})", {}, ctx.log,
            source="age-at-milestone-additive",
        )

    # Case 2: both current ages are known (allows projecting multiplicative present relations).
    anchored_result = None
    present_by_entity: dict[str, set[float]] = {}
    for q in ctx.store.by_kind(Quantity):
        if q.provenance.assumption or q.provenance.modal:
            continue
        if not ctx.reg.word_in_category(q.measure, "age_measure"):
            continue
        conv = convert_calendar_duration(
            q.value, q.measure, measure, ctx.reg, ctx.log,
            source="age-at-milestone-present",
        )
        if conv is not None:
            present_by_entity.setdefault(q.entity, set()).add(float(conv))

    anchor_ages = present_by_entity.get(milestone.entity, set())
    target_ages = present_by_entity.get(entity, set())
    if len(anchor_ages) == 1 and len(target_ages) == 1:
        anchor_now = next(iter(anchor_ages))
        target_now = next(iter(target_ages))
        elapsed = evaluate(
            f"{milestone_val} - {anchor_now}", {}, ctx.log,
            source="age-at-milestone-elapsed",
        )
        if elapsed < 0:
            return Answer("decline", None, "future milestone precedes anchor's stated current age")
        anchored_result = evaluate(
            f"{target_now} + {elapsed}", {}, ctx.log,
            source="age-at-milestone-anchored",
        )

    if additive_result is not None and anchored_result is not None:
        if abs(additive_result - anchored_result) > 1e-6:
            return Answer("decline", None, "milestone projection disagrees with stated ages")
        result_val = additive_result
    elif additive_result is not None:
        result_val = additive_result
    elif anchored_result is not None:
        result_val = anchored_result
    else:
        return Answer(
            "decline", None,
            f"no time-invariant age offset or anchored current ages link {entity!r} to {milestone.entity!r}",
        )

    if result_val < 0:
        return Answer("decline", None, f"projected milestone age for {entity!r} is negative")
    return Answer(
        "number", result_val,
        f"{entity!r}'s age in {measure}s when {milestone.entity!r} is {milestone.value:g} {milestone.measure}s old",
    )
