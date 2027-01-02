"""Reconstruct ages from dated anchors, ordinal gaps and growth recurrences."""

from __future__ import annotations

from ....kernel.answer import Answer
from ....kernel.consumers import consumer, when_any_batch
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import decline, singular_form
from ....kernel.model import BatchEvidence, Quantity
from ....kernel.rate_calculation import duration_with_cadence
from ....kernel.temporal_scope import calendar_unit


@consumer(
    "ordinal-birth-chain-age",
    batch_kinds=(
        "birth-chain-anchor", "birth-chain-birthday-gap", "birth-chain-gap", "birth-chain-total",
    ),
    fact_kinds=(),
)
def resolve_ordinal_birth_chain_age(ctx) -> Answer:
    """Propagate child ages along an ordinal birth-interval chain."""
    target_ord = ctx.query["ordinal"]
    year = calendar_unit(ctx.reg, "calendar_year_unit")
    if not year:
        return decline("an ordinal birthday needs one calendar year unit")
    asked_unit = singular_form(ctx.reg, ctx.query.get("unit") or year)
    batches = list(ctx.store.by_kind(BatchEvidence))

    totals = [b for b in batches if b.kind == "birth-chain-total"]
    anchors = [b for b in batches if b.kind == "birth-chain-anchor"]
    gaps = [b for b in batches if b.kind in ("birth-chain-gap", "birth-chain-birthday-gap")]
    if len(anchors) != 1:
        return decline("birth-chain age requires exactly one anchor birth duration ago")
    anchor = anchors[0]

    anchor_age = duration_with_cadence(
        anchor.value, anchor.measure, asked_unit, ctx.reg, ctx.log, source="birth-anchor-age"
    )
    if anchor_age is None or anchor_age < 0:
        return decline("invalid anchor birth duration")
    known: dict[str, float] = {anchor.attribute: anchor_age}

    edges: list[tuple[str, str, float, BatchEvidence]] = []
    for g in gaps:
        if g.kind == "birth-chain-gap":
            delta = duration_with_cadence(
                g.value, g.measure, asked_unit, ctx.reg, ctx.log, source=f"birth-gap-{g.attribute}"
            )
        else:
            bday_idx = ctx.reg.attrs.get(g.container, {}).get("ordinal_index")
            if bday_idx is None or bday_idx <= 0:
                return decline(f"unsupported birthday ordinal {g.container!r}")
            delta = duration_with_cadence(
                float(bday_idx), year, asked_unit, ctx.reg, ctx.log, source=f"birth-bday-{g.attribute}"
            )
        if delta is None or delta < 0:
            return decline("invalid birth interval gap")
        edges.append((g.site, g.attribute, delta, g))

    changed = True
    while changed:
        changed = False
        for prev_ord, new_ord, delta, _ in edges:
            if prev_ord in known and new_ord not in known:
                age = evaluate(f"{known[prev_ord]} - {delta}", {}, ctx.log, source=f"birth-age-{new_ord}")
                if age < 0:
                    return decline(f"birth chain yields negative age for {new_ord!r}")
                known[new_ord] = age
                changed = True

    if target_ord not in known:
        return decline(f"birth chain does not determine age of {target_ord!r} child")

    # Verify target ordinal does not exceed stated total children if given.
    target_idx = ctx.reg.attrs.get(target_ord, {}).get("ordinal_index")
    for t in totals:
        if target_idx is not None and target_idx > t.value + 1e-9:
            return decline("asked child ordinal exceeds stated family size")

    ctx.log.consumed_batch_keys.update(b.key() for b in (anchor, *totals, *gaps))
    return Answer("number", known[target_ord], f"age of {target_ord} child in {asked_unit}s")


@consumer(
    "simultaneous-future-age",
    applicable=when_any_batch("simultaneous-age-chain"),
    batch_kinds=("future-age-anchor", "simultaneous-age-chain"),
    fact_kinds=(),
    applicable_kinds=("simultaneous-age-chain",),
)
def resolve_simultaneous_future_age(ctx) -> Answer:
    """Solve simultaneous future age ratio chain A = m1*B, B = m2*C."""
    target = ctx.query["entity"]
    batches = list(ctx.store.by_kind(BatchEvidence))
    chains = [b for b in batches if b.kind == "simultaneous-age-chain"]
    anchors = [b for b in batches if b.kind == "future-age-anchor"]
    if len(chains) != 1 or len(anchors) != 1:
        return decline("simultaneous age query requires one ratio chain and one future age anchor")
    chain, anchor = chains[0], anchors[0]

    a, b, c = chain.entity, chain.container, chain.site
    m1, m2 = chain.value, chain.per_member
    if m1 <= 0 or m2 <= 0 or anchor.value <= 0:
        return decline("age ratios and anchor age must be positive")
    if target not in (a, b, c) or anchor.entity not in (a, b, c):
        return decline("asked or anchored person is not part of the stated age ratio chain")

    # Convert anchor to chain's unit if needed
    anchor_val = duration_with_cadence(
        anchor.value, anchor.measure, chain.measure, ctx.reg, ctx.log, source="age-anchor-unit"
    )
    if anchor_val is None:
        return decline(f"cannot convert {anchor.measure!r} into {chain.measure!r}")

    if anchor.entity == c:
        b_age = evaluate(f"{anchor_val} * {m2}", {}, ctx.log, source="age-chain-middle")
        a_age = evaluate(f"{b_age} * {m1}", {}, ctx.log, source="age-chain-top")
        ages = {a: a_age, b: b_age, c: anchor_val}
    elif anchor.entity == b:
        a_age = evaluate(f"{anchor_val} * {m1}", {}, ctx.log, source="age-chain-top")
        c_age = evaluate(f"{anchor_val} / {m2}", {}, ctx.log, source="age-chain-bottom")
        ages = {a: a_age, b: anchor_val, c: c_age}
    else:
        b_age = evaluate(f"{anchor_val} / {m1}", {}, ctx.log, source="age-chain-middle")
        c_age = evaluate(f"{b_age} / {m2}", {}, ctx.log, source="age-chain-bottom")
        ages = {a: anchor_val, b: b_age, c: c_age}

    ctx.log.consumed_batch_keys.update((chain.key(), anchor.key()))
    return Answer("number", ages[target], f"simultaneous future age of {target}")


@consumer("ordinal-object-age-recurrence",
    batch_kinds=(
        "ordinal-age-growth-fraction", "ordinal-object-age",
    ),
    fact_kinds=("Quantity",),
)
def resolve_ordinal_object_age_recurrence(ctx) -> Answer:
    """Iterate age_{k+1} = age_k * (1 + frac) from initial ordinal object to target ordinal."""
    asked_obj = ctx.query["measure"]
    asked_ord = ctx.query["ordinal"]
    target_idx = ctx.reg.attrs.get(asked_ord, {}).get("ordinal_index")
    if target_idx is None or target_idx < 1:
        return decline(f"unsupported target ordinal {asked_ord!r}")

    batches = list(ctx.store.by_kind(BatchEvidence))
    ages = [b for b in batches if b.kind == "ordinal-object-age" and b.measure == asked_obj]
    growths = [b for b in batches if b.kind == "ordinal-age-growth-fraction" and b.measure == asked_obj]
    counts = [
        q
        for q in ctx.store.by_kind(Quantity)
        if q.measure == asked_obj
        and ctx.reg.word_in_category(q.entity, "storage_fixture_container")
        and q.value > 0
    ]
    if len(ages) != 1 or len(growths) != 1:
        return decline(
            f"ordinal age recurrence requires one initial age and one growth rule for {asked_obj!r}"
        )
    base, growth = ages[0], growths[0]
    start_idx = ctx.reg.attrs.get(base.attribute, {}).get("ordinal_index")
    if start_idx is None or start_idx > target_idx:
        return decline("target ordinal precedes stated base ordinal")
    if counts and target_idx > int(counts[0].value):
        return decline("target ordinal exceeds stated count of objects")
    if growth.value <= 0:
        return decline("growth fraction must be positive")

    cur = evaluate(str(base.value), {}, ctx.log, source="ordinal-age-base")
    for step_i in range(int(start_idx), int(target_idx)):
        inc = evaluate(f"{cur} * {growth.value}", {}, ctx.log, source=f"ordinal-age-inc-{step_i + 1}")
        cur = evaluate(f"{cur} + {inc}", {}, ctx.log, source=f"ordinal-age-step-{step_i + 1}")

    ctx.log.consumed_batch_keys.update(b.key() for b in (base, growth))
    return Answer("number", cur, f"age of {asked_ord} {asked_obj!r} in {base.container!r}s")
