"""Count scheduled activities and solve for required rates over available periods."""

from __future__ import annotations

from ....kernel.answer import Answer, AnswerAssumption
from ....kernel.assumptions import alternatives
from ....kernel.consumers import consumer, when_any_batch
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import decline, matching_participant, singular_form
from ....kernel.model import BatchEvidence
from ....kernel.rate_calculation import duration_with_cadence
from .recurrence import RecurringSchedule


@consumer(
    "periodic-activity-duration-rate",
    applicable=when_any_batch("periodic-session-schedule"),
    batch_kinds=("periodic-session-schedule",),
    fact_kinds=(),
    applicable_kinds=("periodic-session-schedule",),
)
def resolve_periodic_activity_duration_rate(ctx) -> Answer:
    """Total activity duration over a requested period from frequency × session duration."""
    entity = ctx.query["entity"]
    asked_unit = singular_form(ctx.reg, ctx.query["unit"])
    asked_verb = ctx.query["verb"]
    target_per = singular_form(ctx.reg, ctx.query["target_per"])

    schedules = [
        b
        for b in ctx.store.by_kind(BatchEvidence)
        if b.kind == "periodic-session-schedule" and b.entity == entity and b.verb == asked_verb
    ]
    if len(schedules) != 1:
        return decline(f"expected one periodic session schedule for {entity!r}/{asked_verb!r}")
    sched = schedules[0]

    sessions = RecurringSchedule(sched.per_member, sched.container).total(
        ctx,
        1.0,
        target_per,
        allow_cadence=True,
        periods_source="periodic-activity-periods",
        source="periodic-activity-sessions",
    )
    if sessions is None:
        return decline(f"cannot convert {target_per!r} into {sched.container!r}")
    session_dur = duration_with_cadence(
        sched.value, sched.measure, asked_unit, ctx.reg, ctx.log, source="periodic-activity-session-unit"
    )
    if session_dur is None or session_dur < 0:
        return decline(f"cannot convert {sched.measure!r} into {asked_unit!r}")

    total = evaluate(f"{sessions} * {session_dur}", {}, ctx.log, source="periodic-activity-total")
    ctx.log.consumed_batch_keys.add(sched.key())
    return Answer("number", total, f"{asked_unit} of {asked_verb!r} per {target_per}")


@consumer(
    "required-daily-hours-under-schedule",
    batch_kinds=(
        "mastery-duration-goal",
        "participant-current-age",
        "practice-schedule-constraint",
        "target-age-deadline",
    ),
    fact_kinds=(),
)
def resolve_required_daily_hours_under_schedule(ctx) -> Answer:
    """Required daily hours to meet a total mastery goal across an age span and weekly/vacation schedule."""
    entity = ctx.query["entity"]
    asked_unit = singular_form(ctx.reg, ctx.query["unit"])

    batches = list(ctx.store.by_kind(BatchEvidence))
    scheds = matching_participant(
        [b for b in batches if b.kind == "practice-schedule-constraint"], entity, ctx.reg
    )
    if len(scheds) != 1:
        return decline("missing practice schedule constraint")
    sched = scheds[0]
    day_start = sched.attribute
    day_end = sched.site
    vac_val = sched.value
    vac_unit = singular_form(ctx.reg, sched.measure)
    vac_per = singular_form(ctx.reg, sched.container)

    ages = matching_participant([b for b in batches if b.kind == "participant-current-age"], entity, ctx.reg)
    goals = [b for b in batches if b.kind == "mastery-duration-goal"]
    deadlines = matching_participant([b for b in batches if b.kind == "target-age-deadline"], entity, ctx.reg)
    if len(ages) != 1 or len(goals) != 1 or len(deadlines) != 1:
        return decline("mastery schedule requires one current age, one mastery goal, and one target age")
    cur_age, goal, deadline = ages[0], goals[0], deadlines[0]

    if goal.per_member > 0:
        rule_in_goal = duration_with_cadence(
            goal.per_member, goal.container, goal.measure, ctx.reg, ctx.log, source="mastery-rule-check"
        )
        if rule_in_goal is None or abs(rule_in_goal - goal.value) > 1e-6:
            return decline("named mastery rule duration disagrees with stated required duration")

    years = evaluate(f"{deadline.value} - {cur_age.value}", {}, ctx.log, source="mastery-years-available")
    if years <= 0:
        return decline("target age must exceed current age")

    start_idx = ctx.reg.attrs.get(day_start, {}).get("weekday_index")
    end_idx = ctx.reg.attrs.get(day_end, {}).get("weekday_index")
    if start_idx is None or end_idx is None:
        return decline("weekday bounds lack weekday_index attributes")
    days_per_week = int((end_idx - start_idx) % 7) + 1

    units_per_year = duration_with_cadence(
        1.0, vac_per, vac_unit, ctx.reg, ctx.log, source="mastery-units-per-year"
    )
    if units_per_year is None or units_per_year <= vac_val:
        return decline("vacation duration meets or exceeds full year")
    active_weeks_per_year = evaluate(
        f"{units_per_year} - {vac_val}", {}, ctx.log, source="mastery-active-weeks"
    )
    total_weeks = evaluate(f"{years} * {active_weeks_per_year}", {}, ctx.log, source="mastery-total-weeks")
    total_days = evaluate(f"{total_weeks} * {days_per_week}", {}, ctx.log, source="mastery-total-days")
    if total_days <= 0:
        return decline("no active practice days available")

    goal_in_unit = duration_with_cadence(
        goal.value, goal.measure, asked_unit, ctx.reg, ctx.log, source="mastery-goal-unit"
    )
    if goal_in_unit is None:
        return decline(f"cannot convert mastery goal {goal.measure!r} into {asked_unit!r}")

    daily = evaluate(f"{goal_in_unit} / {total_days}", {}, ctx.log, source="mastery-daily-rate")
    ctx.log.consumed_batch_keys.update(b.key() for b in (cur_age, goal, deadline, sched))
    return Answer("number", daily, f"required {asked_unit} per day to reach mastery")


@consumer(
    "required-remaining-rate",
    batch_kinds=(
        "partial-progress-count",
        "progress-with-remaining-duration",
        "quota-target-in-duration",
        "quota-target-obligation",
    ),
    fact_kinds=(),
)
def resolve_required_remaining_rate(ctx) -> Answer:
    """Required per-period rate to complete remaining quota."""
    mode = ctx.query.get("mode", "")
    entity = ctx.query["entity"]
    asked_item = singular_form(ctx.reg, ctx.query["measure"])
    asked_per = singular_form(ctx.reg, ctx.query["per"])
    batches = list(ctx.store.by_kind(BatchEvidence))

    if mode == "record":
        local = ctx.local("match-record-goal", "goal")
        if local is None:
            return decline("missing match-record goal in question")
        rec_owner = local["rec_owner"]
        targets = matching_participant(
            [
                b
                for b in batches
                if b.kind == "quota-target-in-duration"
                and b.measure == asked_item
                and (not rec_owner or not b.site or b.site == rec_owner)
            ],
            entity,
            ctx.reg,
        )
        progs = matching_participant(
            [b for b in batches if b.kind == "partial-progress-count" and b.measure == asked_item],
            entity,
            ctx.reg,
        )
        if len(targets) != 1 or len(progs) != 1:
            return decline("record rate requires one target quota and one partial progress observation")
        target, prog = targets[0], progs[0]
        frac = ctx.reg.attrs.get(prog.attribute, {}).get("progress_fraction")
        if frac is None or not (0.0 < frac < 1.0):
            return decline(f"unsupported partial progress marker {prog.attribute!r}")

        remaining_items = evaluate(
            f"{target.value} - {prog.value}", {}, ctx.log, source="record-remaining-items"
        )
        if remaining_items < 0:
            return decline("completed items already exceed target quota")
        total_time = duration_with_cadence(
            target.per_member, target.container, asked_per, ctx.reg, ctx.log, source="record-total-time"
        )
        if total_time is None or total_time <= 0:
            return decline(f"cannot convert {target.container!r} into {asked_per!r}")
        rem_frac = evaluate(f"1 - {frac}", {}, ctx.log, source="record-remaining-fraction")
        rem_time = evaluate(f"{total_time} * {rem_frac}", {}, ctx.log, source="record-remaining-time")
        if rem_time <= 0:
            return decline("no remaining time")
        rate = evaluate(f"{remaining_items} / {rem_time}", {}, ctx.log, source="record-required-rate")
        ctx.log.consumed_batch_keys.update(b.key() for b in (target, prog))
        return Answer("number", rate, f"required {asked_item} per {asked_per} to tie record")

    if mode == "assignment":
        local = ctx.local("completion-horizon", "goal")
        if local is None:
            return decline("missing completion horizon in question")
        for_val = float(local["for_dur_val"])
        for_unit = singular_form(ctx.reg, local["for_dur_unit"])

        targets = matching_participant(
            [b for b in batches if b.kind == "quota-target-obligation" and b.measure == asked_item],
            entity,
            ctx.reg,
        )
        progs = matching_participant(
            [b for b in batches if b.kind == "progress-with-remaining-duration" and b.measure == asked_item],
            entity,
            ctx.reg,
        )
        if len(targets) != 1 or len(progs) != 1:
            return decline(
                "assignment rate requires one quota obligation and one remaining-duration progress"
            )
        target, prog = targets[0], progs[0]

        rem_in_asked = duration_with_cadence(
            prog.per_member, prog.container, asked_per, ctx.reg, ctx.log, source="assignment-rem-periods"
        )
        for_in_asked = duration_with_cadence(
            for_val, for_unit, asked_per, ctx.reg, ctx.log, source="assignment-for-periods"
        )
        if rem_in_asked is None or for_in_asked is None or rem_in_asked <= 0:
            return decline("cannot reconcile remaining duration with requested rate period")
        if abs(rem_in_asked - for_in_asked) > 1e-6:
            return decline("question horizon disagrees with remaining duration in premises")

        remaining_items = evaluate(
            f"{target.value} - {prog.value}", {}, ctx.log, source="assignment-remaining-items"
        )
        if remaining_items < 0:
            return decline("completed items already exceed obligation")
        rate = evaluate(f"{remaining_items} / {rem_in_asked}", {}, ctx.log, source="assignment-required-rate")
        ctx.log.consumed_batch_keys.update(b.key() for b in (target, prog))
        return Answer("number", rate, f"required {asked_item} per {asked_per}")

    return decline("unsupported remaining-rate mode")


@consumer(
    "weekly-venue-duration",
    applicable=when_any_batch("venue-visit-frequency"),
    batch_kinds=("session-day-duration", "session-day-fractional-addon", "venue-visit-frequency"),
    fact_kinds=(),
    applicable_kinds=("venue-visit-frequency",),
)
def resolve_weekly_venue_duration(ctx) -> Answer:
    """Weekly venue duration from visit frequency × (base session + fractional add-on)."""
    entity = ctx.query["entity"]
    asked_unit = singular_form(ctx.reg, ctx.query["unit"])
    place = singular_form(ctx.reg, ctx.query["place"])
    target_per = singular_form(ctx.reg, ctx.query["target_per"])

    batches = list(ctx.store.by_kind(BatchEvidence))
    freqs = matching_participant(
        [b for b in batches if b.kind == "venue-visit-frequency" and b.site == place], entity, ctx.reg
    )
    bases = matching_participant([b for b in batches if b.kind == "session-day-duration"], entity, ctx.reg)
    addons = matching_participant(
        [b for b in batches if b.kind == "session-day-fractional-addon"], entity, ctx.reg
    )
    if len(freqs) != 1 or len(bases) != 1:
        return decline("venue schedule requires one visit frequency and one per-day base session")
    freq, base = freqs[0], bases[0]
    if len(addons) > 1:
        return decline("ambiguous multiple fractional add-ons")

    base_dur = duration_with_cadence(
        base.value, base.measure, asked_unit, ctx.reg, ctx.log, source="venue-base-unit"
    )
    if base_dur is None:
        return decline(f"cannot convert {base.measure!r} into {asked_unit!r}")

    if addons:
        addon = addons[0]
        if addon.container != base.container:
            return decline("fractional add-on period differs from base session period")
        extra = evaluate(f"{base_dur} * {addon.fraction}", {}, ctx.log, source="venue-addon-duration")
        per_day_total = evaluate(f"{base_dur} + {extra}", {}, ctx.log, source="venue-per-day-total")
    else:
        addon = None
        per_day_total = base_dur

    visit_days = RecurringSchedule(freq.value, freq.container).total(
        ctx,
        1.0,
        target_per,
        allow_cadence=True,
        periods_source="venue-target-periods",
        source="venue-visit-days",
    )
    if visit_days is None:
        return decline(f"cannot convert {target_per!r} into {freq.container!r}")
    visit_total = evaluate(f"{per_day_total} * {visit_days}", {}, ctx.log, source="venue-visit-scoped-total")

    cal_days = duration_with_cadence(
        1.0, target_per, base.container, ctx.reg, ctx.log, source="venue-calendar-days"
    )
    used = [freq, base] + ([addon] if addon is not None else [])
    ctx.log.consumed_batch_keys.update(b.key() for b in used)
    sentences = tuple(sorted({b.provenance.sentence for b in used}))

    if (
        ctx.reg.assumption_reading == "ordinary"
        and cal_days is not None
        and abs(cal_days - visit_days) > 1e-9
    ):
        cal_total = evaluate(
            f"{per_day_total} * {cal_days}", {}, ctx.log, source="venue-calendar-scoped-total"
        )
        req = alternatives(
            ctx,
            f"Should 'each {base.container}' apply only to the {int(visit_days)} {place} visit days or all {int(cal_days)} days of the {target_per}?",
            [
                (
                    "visit-days",
                    f"Visit days only ({visit_total:g})",
                    f"Scope 'each {base.container}' to the {int(visit_days)} stated visit days.",
                ),
                (
                    "all-week-days",
                    f"Every day of the {target_per} ({cal_total:g})",
                    f"Scope 'each {base.container}' to all {int(cal_days)} days.",
                ),
            ],
        )
        if not req.selected:
            return Answer("decline", None, req.prompt, clarification=req)
        choice = req.selected.partition("/")[0]
        if choice == "all-week-days":
            return Answer(
                "number",
                cal_total,
                f"{asked_unit} across all {base.container}s per {target_per}",
                clarification=req,
            )
        return Answer(
            "number",
            visit_total,
            f"{asked_unit} at {place} per {target_per}",
            clarification=req,
            assumptions=(
                AnswerAssumption(
                    "activity-session-day-scope",
                    f"Scope 'each {base.container}' to the stated {place} visit days.",
                    sentences,
                    origin="confirmed",
                ),
            ),
        )

    return Answer(
        "number",
        visit_total,
        f"{asked_unit} at {place} per {target_per}",
        assumptions=(
            AnswerAssumption(
                "activity-session-day-scope",
                f"Scope 'each {base.container}' to the {int(visit_days)} stated {place} visit days per {target_per}.",
                sentences,
            ),
        ),
    )


@consumer("sets-reps-total", batch_kinds=("planned-sets-reps", "set-rep-adjustment"), fact_kinds=())
def resolve_sets_reps_total(ctx) -> Answer:
    """Counted sets × reps per set +/- single-set adjustment."""
    asked_reps = ctx.query["measure"]
    batches = list(ctx.store.by_kind(BatchEvidence))
    plans = [b for b in batches if b.kind == "planned-sets-reps" and b.measure == asked_reps]
    adjs = [b for b in batches if b.kind == "set-rep-adjustment" and b.measure == asked_reps]
    if len(plans) != 1:
        return decline(f"sets total requires one planned sets-of-reps statement for {asked_reps!r}")
    plan = plans[0]
    planned_total = evaluate(f"{plan.value} * {plan.per_member}", {}, ctx.log, source="planned-sets-total")
    current = planned_total
    for adj in adjs:
        if ctx.reg.word_in_category(adj.verb, "less_dir"):
            if adj.value > plan.per_member:
                return decline("single-set shortfall exceeds planned reps per set")
            current = evaluate(f"{current} - {adj.value}", {}, ctx.log, source="sets-reps-after-shortfall")
        elif ctx.reg.word_in_category(adj.verb, "more_dir"):
            current = evaluate(f"{current} + {adj.value}", {}, ctx.log, source="sets-reps-after-surplus")
        else:
            return decline(f"unsupported repetition adjustment direction {adj.verb!r}")
    if current < 0:
        return decline("total repetitions cannot be negative")
    ctx.log.consumed_batch_keys.update(b.key() for b in (plan, *adjs))
    return Answer("number", current, f"total {asked_reps!r} completed")
