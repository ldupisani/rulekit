"""Phase 5 (GSM8K 201–300): Periodic net-flow initial stock, geometric deposit
recovery, iterative ordinal age growth, ordinal container-list averages,
extrapolated arithmetic/geometric sequence sums, two-period percent totals,
and backward surface-stock reconstruction.
"""

from __future__ import annotations

import math

from .answer import Answer, AnswerAssumption
from .consumers.stated import decline
from .evaluate import evaluate
from .model import BatchEvidence, Quantity, RegionEvidence
from .rate_calculation import convert_duration


def resolve_initial_population_from_rates(ctx) -> Answer:
    """Invert periodic birth/death net flow from a future count back to initial stock (r0=206)."""
    asked_item = ctx.reg.plural_to_singular.get(ctx.query["measure"], ctx.query["measure"])
    asked_loc = ctx.query["location"]
    batches = list(ctx.store.by_kind(BatchEvidence))
    afters = [
        b for b in batches
        if b.kind == "population-after-duration"
        and b.measure == asked_item
        and b.entity == asked_loc
    ]
    if len(afters) != 1:
        return decline(f"initial population reconstruction requires one future count of {asked_item!r} in {asked_loc!r}")
    after = afters[0]

    deltas = [b for b in batches if b.kind == "population-rate-delta"]
    matching_deltas: list[BatchEvidence] = []
    for d in deltas:
        if d.measure == asked_item or (
            ctx.reg.word_in_category(d.measure, "young_animal_noun")
            and d.attribute == asked_item
        ):
            matching_deltas.append(d)
    if not matching_deltas:
        return decline(f"no periodic birth/death rates found for {asked_item!r}")

    net_changes: list[float] = []
    for d in matching_deltas:
        periods = convert_duration(
            after.per_member, after.container, d.container, ctx.reg, ctx.log,
            source="population-rate-periods", allow_cadence=True,
        )
        if periods is None or periods <= 0:
            return decline(f"cannot convert {after.container!r} to rate period {d.container!r}")
        change = evaluate(f"{d.value} * {periods}", {}, ctx.log, source="population-rate-flow")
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


def resolve_geometric_deposit_first_term(ctx) -> Answer:
    """Recover first (or Kth) period deposit from geometric scaling sum (r0=216)."""
    asked_unit = ctx.reg.plural_to_singular.get(ctx.query["unit"], ctx.query["unit"])
    asked_cont = ctx.query["container"]
    asked_per = ctx.query["period"]
    asked_ord = ctx.query["ordinal"]
    target_idx = ctx.reg.attrs.get(asked_ord, {}).get("ordinal_index")
    if target_idx is None or target_idx < 1:
        return decline(f"unsupported ordinal period {asked_ord!r}")

    batches = list(ctx.store.by_kind(BatchEvidence))
    totals = [
        b for b in batches
        if b.kind == "accumulated-container-total"
        and b.container == asked_cont
        and b.measure == asked_unit
    ]
    scheds = [
        b for b in batches
        if b.kind == "geometric-deposit-schedule"
        and b.container == asked_cont
        and b.measure == asked_per
    ]
    if len(totals) != 1 or len(scheds) != 1:
        return decline("geometric deposit recovery requires one accumulated total and one scaling schedule")
    tot, sched = totals[0], scheds[0]
    factor = ctx.reg.attrs.get(sched.verb, {}).get("scaling_factor")
    last_idx = ctx.reg.attrs.get(sched.attribute, {}).get("ordinal_index")
    if factor is None or factor <= 0 or last_idx is None or last_idx < 2:
        return decline("invalid scaling factor or final ordinal in geometric deposit schedule")
    if tot.site != asked_per or abs(tot.per_member - last_idx) > 1e-9:
        return decline("accumulated duration disagrees with final ordinal period in schedule")
    prefix_ords = [tok.strip() for tok in sched.marker.split(",") if tok.strip()]
    covered = [
        ctx.reg.attrs.get(ord_tok, {}).get("ordinal_index")
        for ord_tok in (*prefix_ords, sched.attribute)
    ]
    if any(idx is None for idx in covered) or covered != list(range(2, int(last_idx) + 1)):
        return decline("geometric deposit schedule must list every consecutive period from second through final")
    if target_idx > last_idx:
        return decline("asked ordinal period exceeds total duration")

    weights = [factor ** i for i in range(int(last_idx))]
    weight_sum = evaluate(
        " + ".join(str(w) for w in weights),
        {}, ctx.log, source="geometric-deposit-weight-sum",
    )
    first_amt = evaluate(f"{tot.value} / {weight_sum}", {}, ctx.log, source="geometric-deposit-first-term")
    ans = (
        first_amt
        if target_idx == 1
        else evaluate(f"{first_amt} * {factor ** (target_idx - 1)}", {}, ctx.log, source="geometric-deposit-target-term")
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in (tot, sched))
    return Answer("number", ans, f"{asked_ord} {asked_per} deposit in {asked_unit!r}")


def resolve_ordinal_object_age_recurrence(ctx) -> Answer:
    """Iterate age_{k+1} = age_k * (1 + frac) from initial ordinal object to target ordinal (r0=224)."""
    asked_obj = ctx.query["measure"]
    asked_ord = ctx.query["ordinal"]
    target_idx = ctx.reg.attrs.get(asked_ord, {}).get("ordinal_index")
    if target_idx is None or target_idx < 1:
        return decline(f"unsupported target ordinal {asked_ord!r}")

    batches = list(ctx.store.by_kind(BatchEvidence))
    ages = [b for b in batches if b.kind == "ordinal-object-age" and b.measure == asked_obj]
    growths = [b for b in batches if b.kind == "ordinal-age-growth-fraction" and b.measure == asked_obj]
    counts = [
        q for q in ctx.store.by_kind(Quantity)
        if q.measure == asked_obj
        and ctx.reg.word_in_category(q.entity, "storage_fixture_container")
        and q.value > 0
    ]
    if len(ages) != 1 or len(growths) != 1:
        return decline(f"ordinal age recurrence requires one initial age and one growth rule for {asked_obj!r}")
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


def resolve_ordinal_container_average(ctx) -> Answer:
    """Average count across ordinal container clauses (r0=268)."""
    asked_item = ctx.reg.plural_to_singular.get(ctx.query["measure"], ctx.query["measure"])
    items = [
        b for b in ctx.store.by_kind(BatchEvidence)
        if b.kind == "ordinal-container-count" and b.measure == asked_item
    ]
    if len(items) < 2:
        return decline(f"container average requires at least two ordinal counts for {asked_item!r}")
    total = evaluate(
        " + ".join(str(b.value) for b in items),
        {}, ctx.log, source="ordinal-container-sum",
    )
    avg = evaluate(f"{total} / {len(items)}", {}, ctx.log, source="ordinal-container-average")
    ctx.log.consumed_batch_keys.update(b.key() for b in items)
    return Answer("number", avg, f"average number of {asked_item!r} across {len(items)} containers")


def resolve_extrapolated_sequence_total(ctx) -> Answer:
    """Extrapolate >=3 consecutive monthly terms satisfying one exact arithmetic
    or geometric law, disclosing `extrapolated-sequence-pattern` under
    word-problem and prompting under ordinary (r0=279)."""
    dur_val = float(ctx.query["duration_value"])
    dur_unit = ctx.reg.plural_to_singular.get(ctx.query["duration_unit"], ctx.query["duration_unit"])
    months_total = convert_duration(
        dur_val, dur_unit, "month", ctx.reg, ctx.log,
        source="sequence-target-months", allow_cadence=True,
    )
    if months_total is None or months_total < 1 or abs(months_total - round(months_total)) > 1e-9:
        return decline("sequence continuation requires a positive whole number of months")
    n_months = int(round(months_total))

    batches = list(ctx.store.by_kind(BatchEvidence))
    terms = [b for b in batches if b.kind == "monthly-sequence-term"]
    conts = [b for b in batches if b.kind == "sequence-continuation-clause"]
    contexts = [b for b in batches if b.kind == "sequence-saving-context"]
    if len(conts) != 1:
        return decline("sequence extrapolation requires an explicit pattern-continuation clause")
    if len(terms) < 3:
        return decline("sequence extrapolation requires at least 3 observed terms")

    currencies = {t.measure for t in terms}
    if len(currencies) != 1:
        return decline("sequence terms must share one currency")

    indexed: list[tuple[int, BatchEvidence]] = []
    for t in terms:
        m_idx = ctx.reg.attrs.get(t.container, {}).get("month_index")
        if m_idx is None:
            return decline(f"unknown calendar month {t.container!r} in sequence term")
        indexed.append((int(m_idx), t))
    indexed.sort(key=lambda pair: pair[0])

    # Require strictly consecutive months (zero gaps, zero duplicates).
    for i in range(len(indexed) - 1):
        if indexed[i + 1][0] != indexed[i][0] + 1:
            return decline("observed sequence terms must occupy strictly consecutive months")

    vals = [t.value for _, t in indexed]
    if n_months < len(vals):
        return decline("target duration is shorter than observed terms")

    # Test exact constant arithmetic difference AND exact constant geometric ratio.
    d = vals[1] - vals[0]
    is_arith = all(math.isclose(vals[i + 1] - vals[i], d, abs_tol=1e-9) for i in range(len(vals) - 1))
    is_geom = False
    r = 0.0
    if all(v > 0 for v in vals):
        r = vals[1] / vals[0]
        is_geom = all(math.isclose(vals[i + 1], vals[i] * r, abs_tol=1e-9) for i in range(len(vals) - 1))

    if not is_arith and not is_geom:
        return decline("observed terms satisfy neither a constant arithmetic nor a constant geometric law")
    if is_arith and is_geom and not (math.isclose(d, 0.0, abs_tol=1e-9) and math.isclose(r, 1.0, abs_tol=1e-9)):
        return decline("observed terms are ambiguous between arithmetic and geometric laws")

    seq_vals = list(vals)
    if is_geom and not (is_arith and math.isclose(d, 0.0, abs_tol=1e-9)):
        law_desc = f"geometric progression (ratio {r:g})"
        while len(seq_vals) < n_months:
            nxt = evaluate(f"{seq_vals[-1]} * {r}", {}, ctx.log, source="sequence-geom-term")
            seq_vals.append(nxt)
    else:
        law_desc = f"arithmetic progression (step {d:+g})"
        while len(seq_vals) < n_months:
            nxt = evaluate(f"{seq_vals[-1]} + {d}", {}, ctx.log, source="sequence-arith-term")
            seq_vals.append(nxt)

    total = evaluate(
        " + ".join(str(v) for v in seq_vals),
        {}, ctx.log, source="extrapolated-sequence-total",
    )
    sents = tuple(sorted({b.provenance.sentence for b in (*terms, *conts)}))
    assumption = AnswerAssumption(
        "extrapolated-sequence-pattern",
        f"Extrapolates the {len(vals)} consecutive observed terms across {n_months} months using the unique {law_desc}.",
        sents,
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in (*terms, *conts, *contexts))
    return Answer(
        "number", total,
        f"extrapolated {n_months}-month total ({law_desc})",
        assumptions=(assumption,),
    )


def resolve_two_period_percent_total(ctx) -> Answer:
    """Base period measured usage + relative period % decrease/increase over 2 periods (r0=291)."""
    asked_sub = ctx.query["substance"]
    dur_val = float(ctx.query["duration_value"])
    dur_unit = ctx.reg.plural_to_singular.get(ctx.query["duration_unit"], ctx.query["duration_unit"])
    if abs(dur_val - 2.0) > 1e-9:
        return decline("two-period percent total requires a two-period horizon")

    batches = list(ctx.store.by_kind(BatchEvidence))
    deltas = [
        b for b in batches
        if b.kind == "relative-period-percent-change" and b.measure == dur_unit
    ]
    regs = [
        r for r in ctx.store.by_kind(RegionEvidence)
        if r.stage == "removal" and r.material == asked_sub and r.value > 0
    ]
    if len(deltas) != 1 or len(regs) != 1:
        return decline(f"two-period total requires one base usage and one relative percent change for {asked_sub!r}")
    delta, base = deltas[0], regs[0]
    if not 0.0 < delta.value < 1.0:
        return decline("relative period percentage change must lie between 0% and 100%")

    change = evaluate(f"{base.value} * {delta.value}", {}, ctx.log, source="relative-period-delta")
    if ctx.reg.word_in_category(delta.verb, "less_dir"):
        other = evaluate(f"{base.value} - {change}", {}, ctx.log, source="relative-period-value")
    elif ctx.reg.word_in_category(delta.verb, "more_dir"):
        other = evaluate(f"{base.value} + {change}", {}, ctx.log, source="relative-period-value")
    else:
        return decline(f"unsupported comparative direction {delta.verb!r}")
    if other < 0:
        return decline("relative period usage cannot be negative")
    total = evaluate(f"{base.value} + {other}", {}, ctx.log, source="two-period-usage-total")
    ctx.log.consumed_batch_keys.add(delta.key())
    ctx.log.consumed_component_keys.add(base.key())
    return Answer("number", total, f"combined {base.unit!r} of {asked_sub!r} across 2 {dur_unit}s")


def _treats_compatible(reg, a: str, b: str) -> bool:
    """Exact match or shared pack-declared context_synonyms group (e.g., sweet_candy)."""
    if a == b:
        return True
    for _concept, (gate, forms) in reg.context_synonyms.items():
        if a in forms and b in forms and reg.word_in_category(a, gate) and reg.word_in_category(b, gate):
            return True
    return False


def resolve_backward_surface_initial_stock(ctx) -> Answer:
    """Invert x - (f*x + k) = r => x = (r + k) / (1 - f) (r0=298)."""
    asked_item = ctx.reg.plural_to_singular.get(ctx.query["measure"], ctx.query["measure"])
    batches = list(ctx.store.by_kind(BatchEvidence))
    takes = [b for b in batches if b.kind == "backward-fraction-plus-offset-take"]
    rems = [
        q for q in ctx.store.by_kind(Quantity)
        if ctx.reg.word_in_category(q.verb, "counted_taking_verb")
        and q.measure_qualifier
        and ctx.reg.word_in_category(q.measure_qualifier, "prenominal_remnant_adj")
    ]
    if len(takes) != 1 or len(rems) != 1:
        return decline("backward reconstruction requires one fraction-plus-offset removal and one remaining count")
    take, rem = takes[0], rems[0]
    if not (_treats_compatible(ctx.reg, asked_item, take.measure) and _treats_compatible(ctx.reg, asked_item, rem.measure)):
        return decline(f"removal items ({take.measure!r}, {rem.measure!r}) do not match asked item {asked_item!r}")
    if not 0.0 < take.value < 1.0:
        return decline("taken fraction must lie strictly between 0 and 1")
    num = evaluate(f"{rem.value} + {take.per_member}", {}, ctx.log, source="backward-remainder-plus-offset")
    denom = evaluate(f"1 - {take.value}", {}, ctx.log, source="backward-remaining-fraction")
    initial = evaluate(f"{num} / {denom}", {}, ctx.log, source="backward-initial-stock")
    if initial <= 0:
        return decline("reconstructed initial stock must be positive")
    ctx.log.consumed_batch_keys.add(take.key())
    return Answer("number", initial, f"initial {asked_item!r} before fraction+offset and remainder removals")
