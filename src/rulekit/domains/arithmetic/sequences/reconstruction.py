"""Reconstruct earlier balances and continue explicitly licensed sequences."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from ....kernel.answer import Answer, AnswerAssumption
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import Selection, decline, singular_form
from ....kernel.model import BatchEvidence, Quantity, RegionEvidence
from ....kernel.rate_calculation import convert_duration
from ....kernel.temporal_scope import calendar_unit


@dataclass(frozen=True)
class Progression:
    """A stated or uniquely inferred law. Observed terms always retain their values."""

    kind: Literal["arithmetic", "geometric"]
    step: float

    def extend(self, observed: list[float], length: int, log) -> list[float]:
        terms = list(observed)
        multiply = self.kind == "geometric"
        while len(terms) < length:
            terms.append(
                evaluate(
                    "prior * step" if multiply else "prior + step",
                    dict(prior=terms[-1], step=self.step),
                    log,
                    source="sequence-geom-term" if multiply else "sequence-arith-term",
                )
            )
        return terms

    @property
    def description(self) -> str:
        if self.kind == "geometric":
            return f"geometric progression (ratio {self.step:g})"
        return f"arithmetic progression (step {self.step:+g})"


def select_progression(terms: tuple[BatchEvidence, ...]) -> Selection[Progression]:
    """Infer one law from the ordered observations. A constant series uses step zero."""
    if len(terms) < 3:
        return Selection.blocked("sequence extrapolation requires at least 3 observed terms")
    vals = [t.value for t in terms]
    pairs = list(zip(vals, vals[1:]))
    delta = vals[1] - vals[0]
    arithmetic = all(math.isclose(b - a, delta, abs_tol=1e-9) for a, b in pairs)
    if all(v > 0 for v in vals):
        ratio = vals[1] / vals[0]
        if all(math.isclose(b, a * ratio, abs_tol=1e-9) for a, b in pairs):
            if not arithmetic:
                return Selection(Progression("geometric", ratio), terms)
            if not (math.isclose(delta, 0.0, abs_tol=1e-9) and math.isclose(ratio, 1.0, abs_tol=1e-9)):
                return Selection.blocked("observed terms are ambiguous between arithmetic and geometric laws")
    if arithmetic:
        return Selection(Progression("arithmetic", delta), terms)
    return Selection.blocked(
        "observed terms satisfy neither a constant arithmetic nor a constant geometric law"
    )


@consumer(
    "geometric-deposit-first-term", batch_kinds=(
        "accumulated-container-total", "geometric-deposit-schedule",
    ),
    fact_kinds=(),
)
def resolve_geometric_deposit_first_term(ctx) -> Answer:
    """Recover first (or Kth) period deposit from geometric scaling sum."""
    asked_unit = singular_form(ctx.reg, ctx.query["unit"])
    asked_cont = ctx.query["container"]
    asked_per = ctx.query["period"]
    asked_ord = ctx.query["ordinal"]
    target_idx = ctx.reg.attrs.get(asked_ord, {}).get("ordinal_index")
    if target_idx is None or target_idx < 1:
        return decline(f"unsupported ordinal period {asked_ord!r}")

    batches = list(ctx.store.by_kind(BatchEvidence))
    totals = [
        b
        for b in batches
        if b.kind == "accumulated-container-total" and b.container == asked_cont and b.measure == asked_unit
    ]
    scheds = [
        b
        for b in batches
        if b.kind == "geometric-deposit-schedule" and b.container == asked_cont and b.measure == asked_per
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
        ctx.reg.attrs.get(ord_tok, {}).get("ordinal_index") for ord_tok in (*prefix_ords, sched.attribute)
    ]
    if any(idx is None for idx in covered) or covered != list(range(2, int(last_idx) + 1)):
        return decline(
            "geometric deposit schedule must list every consecutive period from second through final"
        )
    if target_idx > last_idx:
        return decline("asked ordinal period exceeds total duration")

    weights = Progression("geometric", factor).extend([1.0], int(last_idx), ctx.log)
    weight_sum = evaluate(
        " + ".join(str(w) for w in weights),
        {},
        ctx.log,
        source="geometric-deposit-weight-sum",
    )
    first_amt = evaluate(f"{tot.value} / {weight_sum}", {}, ctx.log, source="geometric-deposit-first-term")
    ans = (
        first_amt
        if target_idx == 1
        else evaluate(
            f"{first_amt} * {weights[int(target_idx) - 1]}",
            {},
            ctx.log,
            source="geometric-deposit-target-term",
        )
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in (tot, sched))
    return Answer("number", ans, f"{asked_ord} {asked_per} deposit in {asked_unit!r}")


@consumer(
    "extrapolated-sequence-total",
    batch_kinds=("monthly-sequence-term", "sequence-continuation-clause", "sequence-saving-context"),
    fact_kinds=(),
)
def resolve_extrapolated_sequence_total(ctx) -> Answer:
    """Extrapolate >=3 consecutive monthly terms satisfying one exact arithmetic
    or geometric law, disclosing `extrapolated-sequence-pattern` under
    word-problem and prompting under ordinary."""
    dur_val = float(ctx.query["duration_value"])
    dur_unit = singular_form(ctx.reg, ctx.query["duration_unit"])
    month = calendar_unit(ctx.reg, "calendar_month_unit")
    if not month:
        return decline("a monthly sequence needs one calendar month unit")
    months_total = convert_duration(
        dur_val,
        dur_unit,
        month,
        ctx.reg,
        ctx.log,
        source="sequence-target-months",
        allow_cadence=True,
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

    currencies = {t.measure for t in terms}
    if len(currencies) > 1:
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

    selected = select_progression(tuple(t for _, t in indexed))
    if selected.failure:
        return selected.decline()
    law_desc = selected.value.description
    seq_vals = selected.value.extend(vals, n_months, ctx.log)
    total = evaluate(
        " + ".join(str(v) for v in seq_vals),
        {},
        ctx.log,
        source="extrapolated-sequence-total",
    )
    sents = tuple(sorted({b.provenance.sentence for b in (*terms, *conts)}))
    assumption = AnswerAssumption(
        "extrapolated-sequence-pattern",
        f"Extrapolates the {len(vals)} consecutive observed terms across {n_months} months using the unique {law_desc}.",
        sents,
    )
    series = Selection(selected.value, selected.sources, supporting=(*conts, *contexts))
    return series.project(
        ctx,
        "extrapolated-sequence-total",
        total,
        f"extrapolated {n_months}-month total ({law_desc})",
        assumptions=(assumption,),
    )


@consumer("two-period-percent-total", batch_kinds=("relative-period-percent-change",),
    fact_kinds=("RegionEvidence",),
)
def resolve_two_period_percent_total(ctx) -> Answer:
    """Base period measured usage + relative period % decrease/increase over 2 periods."""
    asked_sub = ctx.query["substance"]
    dur_val = float(ctx.query["duration_value"])
    dur_unit = singular_form(ctx.reg, ctx.query["duration_unit"])
    if abs(dur_val - 2.0) > 1e-9:
        return decline("two-period percent total requires a two-period horizon")

    batches = list(ctx.store.by_kind(BatchEvidence))
    deltas = [b for b in batches if b.kind == "relative-period-percent-change" and b.measure == dur_unit]
    regs = [
        r
        for r in ctx.store.by_kind(RegionEvidence)
        if r.stage == "removal" and r.material == asked_sub and r.value > 0
    ]
    if len(deltas) != 1 or len(regs) != 1:
        return decline(
            f"two-period total requires one base usage and one relative percent change for {asked_sub!r}"
        )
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


@consumer("backward-surface-initial-stock", batch_kinds=("backward-fraction-plus-offset-take",),
    fact_kinds=("Quantity",),
)
def resolve_backward_surface_initial_stock(ctx) -> Answer:
    """Invert x - (f*x + k) = r => x = (r + k) / (1 - f)."""
    asked_item = singular_form(ctx.reg, ctx.query["measure"])
    batches = list(ctx.store.by_kind(BatchEvidence))
    takes = [b for b in batches if b.kind == "backward-fraction-plus-offset-take"]
    rems = [
        q
        for q in ctx.store.by_kind(Quantity)
        if ctx.reg.word_in_category(q.verb, "counted_taking_verb")
        and q.measure_qualifier
        and ctx.reg.word_in_category(q.measure_qualifier, "prenominal_remnant_adj")
    ]
    if len(takes) != 1 or len(rems) != 1:
        return decline(
            "backward reconstruction requires one fraction-plus-offset removal and one remaining count"
        )
    take, rem = takes[0], rems[0]
    if not (
        _treats_compatible(ctx.reg, asked_item, take.measure)
        and _treats_compatible(ctx.reg, asked_item, rem.measure)
    ):
        return decline(
            f"removal items ({take.measure!r}, {rem.measure!r}) do not match asked item {asked_item!r}"
        )
    if not 0.0 < take.value < 1.0:
        return decline("taken fraction must lie strictly between 0 and 1")
    num = evaluate(f"{rem.value} + {take.per_member}", {}, ctx.log, source="backward-remainder-plus-offset")
    denom = evaluate(f"1 - {take.value}", {}, ctx.log, source="backward-remaining-fraction")
    initial = evaluate(f"{num} / {denom}", {}, ctx.log, source="backward-initial-stock")
    if initial <= 0:
        return decline("reconstructed initial stock must be positive")
    ctx.log.consumed_batch_keys.add(take.key())
    return Answer("number", initial, f"initial {asked_item!r} before fraction+offset and remainder removals")
