"""Relate elapsed time and distance through constant and comparative speeds."""

from __future__ import annotations

from ....kernel.answer import Answer, AnswerAssumption
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import decline, singular_form
from ....kernel.model import BatchEvidence
from ....kernel.rate_calculation import duration_with_cadence


@consumer("constant-speed-distance", batch_kinds=("constant-speed-regime", "speed-capability"),
    fact_kinds=(),
)
def resolve_constant_speed_distance(ctx) -> Answer:
    """Distance covered at constant speed during a duration."""
    dur_val = float(ctx.query["dur_val"])
    dur_unit = singular_form(ctx.reg, ctx.query["dur_unit"])

    batches = list(ctx.store.by_kind(BatchEvidence))
    regimes = [b for b in batches if b.kind == "constant-speed-regime"]
    if len(regimes) != 1:
        return decline("missing speed regime assumption")
    regime = regimes[0]
    agent = singular_form(ctx.reg, regime.entity)
    req_qual = regime.attribute

    speeds = [b for b in batches if b.kind == "speed-capability" and b.entity == agent]
    if len(speeds) != 1:
        return decline(f"expected one stated speed for {agent!r}")
    spd = speeds[0]

    dur_in_rate_per = duration_with_cadence(
        dur_val, dur_unit, spd.container, ctx.reg, ctx.log, source="speed-duration-unit"
    )
    if dur_in_rate_per is None or dur_in_rate_per < 0:
        return decline(f"cannot convert {dur_unit!r} to {spd.container!r}")
    distance = evaluate(f"{spd.value} * {dur_in_rate_per}", {}, ctx.log, source="speed-distance-total")
    ctx.log.consumed_batch_keys.update((spd.key(), regime.key()))

    assumptions: tuple[AnswerAssumption, ...] = ()
    if ctx.reg.attrs.get(spd.attribute, {}).get("is_upper_bound_speed") and ctx.reg.attrs.get(
        req_qual, {}
    ).get("is_constant_speed"):
        assumptions = (
            AnswerAssumption(
                "constant-speed-at-stated-maximum",
                f"Equate the {agent}'s constant speed to its stated {spd.attribute} speed of {spd.value} {spd.measure} per {spd.container}.",
                (spd.provenance.sentence, regime.provenance.sentence),
            ),
        )
    return Answer("number", distance, f"distance in {spd.measure}", assumptions=assumptions)


@consumer("inverse-speed-pair-average", batch_kinds=("activity-speed-ratio", "work-activity-duration"),
    fact_kinds=(),
)
def resolve_inverse_speed_pair_average(ctx) -> Answer:
    """Average completion duration of two participants given inverse speed multiple.

    Explicitly named duration holders resolve unconditionally (`a1` -> slower
    is `mult * dur`; `a2` -> faster is `dur / mult`). When the coordinated
    duration clause uses an ambiguous pronoun ('her'/'him') with both names
    in scope, `ordinary` mode prompts for clarification while `word-problem`
    discloses `coordinated-clause-subject-antecedent` (binding to the subject
    of the preceding speed-ratio clause).
    """
    asked_unit = singular_form(ctx.reg, ctx.query["asked_unit"])
    pair_count = float(ctx.query["pair_count"])
    asked_verb = ctx.query.get("verb", "")
    asked_obj = singular_form(ctx.reg, ctx.query.get("object", ""))
    if abs(pair_count - 2.0) > 1e-9:
        return decline("inverse speed pair average requires pair count 2")

    batches = list(ctx.store.by_kind(BatchEvidence))
    ratios = [
        b for b in batches if b.kind == "activity-speed-ratio" and (not asked_verb or b.verb == asked_verb)
    ]
    durs = [
        b
        for b in batches
        if b.kind == "work-activity-duration"
        and (not asked_verb or b.verb == asked_verb)
        and (not asked_obj or b.container == asked_obj)
    ]
    if len(ratios) != 1 or len(durs) != 1:
        return decline("inverse speed pair average requires one speed ratio and one activity duration")
    ratio, dur = ratios[0], durs[0]
    mult = ratio.value
    if mult <= 0 or dur.value <= 0:
        return decline("speed multiplier and duration must be positive")

    stated_dur = duration_with_cadence(
        dur.value, dur.measure, asked_unit, ctx.reg, ctx.log, source="speed-pair-stated-unit"
    )
    if stated_dur is None:
        return decline(f"cannot convert {dur.measure!r} into {asked_unit!r}")

    ctx.log.consumed_batch_keys.update((ratio.key(), dur.key()))
    sentences = tuple(sorted({ratio.provenance.sentence, dur.provenance.sentence}))
    a1, a2 = ratio.entity, ratio.site

    # Explicit named actor: unambiguous in both reading modes.
    if dur.entity == a1:
        slow_dur = evaluate(f"{stated_dur} * {mult}", {}, ctx.log, source="speed-pair-slow-duration")
        total_dur = evaluate(f"{stated_dur} + {slow_dur}", {}, ctx.log, source="speed-pair-total")
        avg_dur = evaluate(f"{total_dur} / {pair_count}", {}, ctx.log, source="speed-pair-average")
        return Answer("number", avg_dur, f"average {asked_unit}s for {a1} and {a2}")

    if dur.entity == a2:
        fast_dur = evaluate(f"{stated_dur} / {mult}", {}, ctx.log, source="speed-pair-fast-duration")
        total_dur = evaluate(f"{fast_dur} + {stated_dur}", {}, ctx.log, source="speed-pair-total")
        avg_dur = evaluate(f"{total_dur} / {pair_count}", {}, ctx.log, source="speed-pair-average")
        return Answer("number", avg_dur, f"average {asked_unit}s for {a1} and {a2}")

    # Pronoun in coordinated clause ('her'/'him'): genuinely ambiguous between
    # first-clause subject `a1` and nearer object `a2`.
    if not ctx.reg.word_in_category(dur.entity, "singular_animate_object_pronoun"):
        return decline(f"duration holder {dur.entity!r} does not match {a1!r} or {a2!r}")

    slow_if_a1 = evaluate(f"{stated_dur} * {mult}", {}, ctx.log, source="speed-pair-slow-if-subject")
    tot_if_a1 = evaluate(f"{stated_dur} + {slow_if_a1}", {}, ctx.log, source="speed-pair-total-if-subject")
    avg_if_a1 = evaluate(f"{tot_if_a1} / {pair_count}", {}, ctx.log, source="speed-pair-avg-if-subject")

    fast_if_a2 = evaluate(f"{stated_dur} / {mult}", {}, ctx.log, source="speed-pair-fast-if-nearest")
    tot_if_a2 = evaluate(f"{fast_if_a2} + {stated_dur}", {}, ctx.log, source="speed-pair-total-if-nearest")
    avg_if_a2 = evaluate(f"{tot_if_a2} / {pair_count}", {}, ctx.log, source="speed-pair-avg-if-nearest")

    if ctx.reg.assumption_reading == "ordinary":
        from ....kernel.assumptions import alternatives

        req = alternatives(
            ctx,
            f"Does '{dur.entity}' refer to {a1} (subject of the speed comparison, average {avg_if_a1:g} {asked_unit}s) or {a2} (average {avg_if_a2:g} {asked_unit}s)?",
            [
                (
                    "subject-antecedent",
                    f"{a1} ({avg_if_a1:g} {asked_unit}s)",
                    f"Bind '{dur.entity}' to the first-clause subject {a1}.",
                ),
                (
                    "nearest-antecedent",
                    f"{a2} ({avg_if_a2:g} {asked_unit}s)",
                    f"Bind '{dur.entity}' to the nearer antecedent {a2}.",
                ),
            ],
        )
        if not req.selected:
            return Answer("decline", None, req.prompt, clarification=req)
        choice = req.selected.partition("/")[0]
        if choice == "nearest-antecedent":
            return Answer("number", avg_if_a2, f"average {asked_unit}s for {a1} and {a2}", clarification=req)
        return Answer(
            "number",
            avg_if_a1,
            f"average {asked_unit}s for {a1} and {a2}",
            clarification=req,
            assumptions=(
                AnswerAssumption(
                    "coordinated-clause-subject-antecedent",
                    f"Bind '{dur.entity}' in the coordinated duration clause to the subject '{a1}' of the preceding speed comparison.",
                    sentences,
                    origin="confirmed",
                ),
            ),
        )

    return Answer(
        "number",
        avg_if_a1,
        f"average {asked_unit}s for {a1} and {a2}",
        assumptions=(
            AnswerAssumption(
                "coordinated-clause-subject-antecedent",
                f"Bind '{dur.entity}' in the coordinated duration clause to the subject '{a1}' of the preceding speed comparison.",
                sentences,
            ),
        ),
    )
