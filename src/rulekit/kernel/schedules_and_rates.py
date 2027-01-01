"""Phase 6 (GSM8K 201–300): Periodic activity schedules, mastery schedules,
remaining-rate quotas, vehicle fuel deficits, constant-vs-maximum speed
distances, venue workout schedules, time-bounded production stock remainders,
periodic service bills, device-setting frequency totals, and multi-occasion
packaged consumption.
"""

from __future__ import annotations

import math

from .answer import Answer, AnswerAssumption
from .assumptions import alternatives
from .consumers.stated import decline
from .evaluate import evaluate
from .model import BatchEvidence, Quantity
from .rate_calculation import convert_duration, convert_exact_duration, convert_units


def _norm(reg, word: str) -> str:
    return reg.plural_to_singular.get(word, word)


def _is_personal_pronoun(reg, word: str) -> bool:
    return bool(word) and (
        reg.word_in_category(word, "clause_subject_personal_pronoun")
        or reg.word_in_category(word, "singular_animate_object_pronoun")
    )


def _match_participant(batches: list[BatchEvidence], ask_entity: str, reg) -> list[BatchEvidence]:
    """Filter BatchEvidence to ask_entity, allowing an unresolved personal pronoun
    only when at most one distinct named entity appears across these batches."""
    named = {b.entity for b in batches if b.entity and not _is_personal_pronoun(reg, b.entity)}
    if ask_entity and not _is_personal_pronoun(reg, ask_entity):
        named.add(ask_entity)
    if len(named) > 1:
        # Multiple distinct named actors: require strict exact entity match.
        return [b for b in batches if b.entity == ask_entity]
    return [
        b for b in batches
        if b.entity == ask_entity
        or _is_personal_pronoun(reg, b.entity)
        or _is_personal_pronoun(reg, ask_entity)
    ]


def _duration_ratio(value: float, src_unit: str, dst_unit: str, reg, log, *, source: str) -> float | None:
    """Convert durations via exact graph first, falling back to cadence conversions."""
    if src_unit == dst_unit:
        return value
    res = convert_exact_duration(value, src_unit, dst_unit, reg, log, source=source)
    if res is not None:
        return res
    return convert_duration(value, src_unit, dst_unit, reg, log, source=source, allow_cadence=True)


def resolve_periodic_activity_duration_rate(ctx) -> Answer:
    """Total activity duration over a requested period from frequency × session duration (r0=207)."""
    entity = ctx.query["entity"]
    asked_unit = _norm(ctx.reg, ctx.query["unit"])
    asked_verb = ctx.query["verb"]
    target_per = _norm(ctx.reg, ctx.query["target_per"])

    schedules = [
        b for b in ctx.store.by_kind(BatchEvidence)
        if b.kind == "periodic-session-schedule"
        and b.entity == entity
        and b.verb == asked_verb
    ]
    if len(schedules) != 1:
        return decline(f"expected one periodic session schedule for {entity!r}/{asked_verb!r}")
    sched = schedules[0]

    periods = _duration_ratio(1.0, target_per, sched.container, ctx.reg, ctx.log, source="periodic-activity-periods")
    if periods is None or periods <= 0:
        return decline(f"cannot convert {target_per!r} into {sched.container!r}")
    session_dur = _duration_ratio(sched.value, sched.measure, asked_unit, ctx.reg, ctx.log, source="periodic-activity-session-unit")
    if session_dur is None or session_dur < 0:
        return decline(f"cannot convert {sched.measure!r} into {asked_unit!r}")

    sessions = evaluate(f"{sched.per_member} * {periods}", {}, ctx.log, source="periodic-activity-sessions")
    total = evaluate(f"{sessions} * {session_dur}", {}, ctx.log, source="periodic-activity-total")
    ctx.log.consumed_batch_keys.add(sched.key())
    return Answer("number", total, f"{asked_unit} of {asked_verb!r} per {target_per}")


def resolve_required_daily_hours_under_schedule(ctx) -> Answer:
    """Required daily hours to meet a total mastery goal across an age span and weekly/vacation schedule (r0=212)."""
    entity = ctx.query["entity"]
    asked_unit = _norm(ctx.reg, ctx.query["unit"])

    batches = list(ctx.store.by_kind(BatchEvidence))
    scheds = _match_participant([b for b in batches if b.kind == "practice-schedule-constraint"], entity, ctx.reg)
    if len(scheds) != 1:
        return decline("missing practice schedule constraint")
    sched = scheds[0]
    day_start = sched.attribute
    day_end = sched.site
    vac_val = sched.value
    vac_unit = _norm(ctx.reg, sched.measure)
    vac_per = _norm(ctx.reg, sched.container)

    ages = _match_participant([b for b in batches if b.kind == "participant-current-age"], entity, ctx.reg)
    goals = [b for b in batches if b.kind == "mastery-duration-goal"]
    deadlines = _match_participant([b for b in batches if b.kind == "target-age-deadline"], entity, ctx.reg)
    if len(ages) != 1 or len(goals) != 1 or len(deadlines) != 1:
        return decline("mastery schedule requires one current age, one mastery goal, and one target age")
    cur_age, goal, deadline = ages[0], goals[0], deadlines[0]

    if goal.per_member > 0:
        rule_in_goal = _duration_ratio(goal.per_member, goal.container, goal.measure, ctx.reg, ctx.log, source="mastery-rule-check")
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

    units_per_year = _duration_ratio(1.0, vac_per, vac_unit, ctx.reg, ctx.log, source="mastery-units-per-year")
    if units_per_year is None or units_per_year <= vac_val:
        return decline("vacation duration meets or exceeds full year")
    active_weeks_per_year = evaluate(f"{units_per_year} - {vac_val}", {}, ctx.log, source="mastery-active-weeks")
    total_weeks = evaluate(f"{years} * {active_weeks_per_year}", {}, ctx.log, source="mastery-total-weeks")
    total_days = evaluate(f"{total_weeks} * {days_per_week}", {}, ctx.log, source="mastery-total-days")
    if total_days <= 0:
        return decline("no active practice days available")

    goal_in_unit = _duration_ratio(goal.value, goal.measure, asked_unit, ctx.reg, ctx.log, source="mastery-goal-unit")
    if goal_in_unit is None:
        return decline(f"cannot convert mastery goal {goal.measure!r} into {asked_unit!r}")

    daily = evaluate(f"{goal_in_unit} / {total_days}", {}, ctx.log, source="mastery-daily-rate")
    ctx.log.consumed_batch_keys.update(b.key() for b in (cur_age, goal, deadline, sched))
    return Answer("number", daily, f"required {asked_unit} per day to reach mastery")


def resolve_required_remaining_rate(ctx) -> Answer:
    """Required per-period rate to complete remaining quota (r0=219 record & r0=222 assignment)."""
    mode = ctx.query.get("mode", "")
    entity = ctx.query["entity"]
    asked_item = _norm(ctx.reg, ctx.query["measure"])
    asked_per = _norm(ctx.reg, ctx.query["per"])
    batches = list(ctx.store.by_kind(BatchEvidence))

    if mode == "record":
        local = ctx.local("match-record-goal", "goal")
        if local is None:
            return decline("missing match-record goal in question")
        rec_owner = local["rec_owner"]
        targets = _match_participant([
            b for b in batches
            if b.kind == "quota-target-in-duration"
            and b.measure == asked_item
            and (not rec_owner or not b.site or b.site == rec_owner)
        ], entity, ctx.reg)
        progs = _match_participant([
            b for b in batches
            if b.kind == "partial-progress-count"
            and b.measure == asked_item
        ], entity, ctx.reg)
        if len(targets) != 1 or len(progs) != 1:
            return decline("record rate requires one target quota and one partial progress observation")
        target, prog = targets[0], progs[0]
        frac = ctx.reg.attrs.get(prog.attribute, {}).get("progress_fraction")
        if frac is None or not (0.0 < frac < 1.0):
            return decline(f"unsupported partial progress marker {prog.attribute!r}")

        remaining_items = evaluate(f"{target.value} - {prog.value}", {}, ctx.log, source="record-remaining-items")
        if remaining_items < 0:
            return decline("completed items already exceed target quota")
        total_time = _duration_ratio(target.per_member, target.container, asked_per, ctx.reg, ctx.log, source="record-total-time")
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
        for_unit = _norm(ctx.reg, local["for_dur_unit"])

        targets = _match_participant([
            b for b in batches
            if b.kind == "quota-target-obligation"
            and b.measure == asked_item
        ], entity, ctx.reg)
        progs = _match_participant([
            b for b in batches
            if b.kind == "progress-with-remaining-duration"
            and b.measure == asked_item
        ], entity, ctx.reg)
        if len(targets) != 1 or len(progs) != 1:
            return decline("assignment rate requires one quota obligation and one remaining-duration progress")
        target, prog = targets[0], progs[0]

        rem_in_asked = _duration_ratio(prog.per_member, prog.container, asked_per, ctx.reg, ctx.log, source="assignment-rem-periods")
        for_in_asked = _duration_ratio(for_val, for_unit, asked_per, ctx.reg, ctx.log, source="assignment-for-periods")
        if rem_in_asked is None or for_in_asked is None or rem_in_asked <= 0:
            return decline("cannot reconcile remaining duration with requested rate period")
        if abs(rem_in_asked - for_in_asked) > 1e-6:
            return decline("question horizon disagrees with remaining duration in premises")

        remaining_items = evaluate(f"{target.value} - {prog.value}", {}, ctx.log, source="assignment-remaining-items")
        if remaining_items < 0:
            return decline("completed items already exceed obligation")
        rate = evaluate(f"{remaining_items} / {rem_in_asked}", {}, ctx.log, source="assignment-required-rate")
        ctx.log.consumed_batch_keys.update(b.key() for b in (target, prog))
        return Answer("number", rate, f"required {asked_item} per {asked_per}")

    return decline("unsupported remaining-rate mode")


def resolve_additional_fuel_needed(ctx) -> Answer:
    """Additional fuel volume needed for a trip given vehicle rate and current stock (r0=220)."""
    local = ctx.local("trip-distance-goal", "goal")
    if local is None:
        return decline("missing trip distance goal in question")

    entity = ctx.query["entity"]
    asked_unit = _norm(ctx.reg, ctx.query["unit"])
    asked_sub = _norm(ctx.reg, ctx.query["substance"])
    dist_val = float(local["dist_val"])
    dist_unit = _norm(ctx.reg, local["dist_unit"])
    ret_adv = local.get("return_adv", "") or ""

    batches = list(ctx.store.by_kind(BatchEvidence))
    stocks = [
        q for q in ctx.store.by_kind(Quantity)
        if q.owner == entity
        and ctx.reg.word_in_category(q.entity, "vehicle")
        and ctx.reg.word_in_category(q.measure, "partitive_volume_measure")
        and ctx.reg.word_in_category(q.verb, "plain_have_state")
    ]
    if len(stocks) != 1:
        return decline(f"expected one vehicle fuel stock for {entity!r}")
    stock = stocks[0]

    rates = [
        b for b in batches
        if b.kind == "vehicle-fuel-rate"
        and b.container == stock.entity
        and b.attribute == asked_sub
        and (b.entity == entity or b.entity == "")
    ]
    if len(rates) != 1:
        return decline(f"expected one compatible fuel rate for {stock.entity!r}")
    rate = rates[0]

    trip_mult = 1.0
    if ret_adv:
        trip_mult = ctx.reg.attrs.get(ret_adv, {}).get("trip_multiplier")
        if trip_mult is None or trip_mult <= 0:
            return decline(f"unsupported return direction adverb {ret_adv!r}")
    total_dist = (
        evaluate(f"{dist_val} * {trip_mult}", {}, ctx.log, source="fuel-trip-distance")
        if trip_mult != 1.0
        else dist_val
    )
    dist_in_rate = convert_units(total_dist, dist_unit, rate.site, ctx.reg, ctx.log, source="fuel-dist-unit")
    if dist_in_rate is None or rate.per_member <= 0:
        return decline(f"cannot convert distance {dist_unit!r} to {rate.site!r}")

    fuel_needed_rate_unit = evaluate(
        f"{dist_in_rate} * {rate.value} / {rate.per_member}",
        {}, ctx.log, source="fuel-total-needed",
    )
    fuel_needed = convert_units(fuel_needed_rate_unit, rate.measure, asked_unit, ctx.reg, ctx.log, source="fuel-needed-unit")
    stock_in_unit = convert_units(stock.value, stock.measure, asked_unit, ctx.reg, ctx.log, source="fuel-stock-unit")
    if fuel_needed is None or stock_in_unit is None:
        return decline("incompatible fuel volume units")
    more_needed = evaluate(f"{fuel_needed} - {stock_in_unit}", {}, ctx.log, source="fuel-deficit")
    if more_needed < 0:
        return decline("on-hand fuel already exceeds trip requirement")

    ctx.log.consumed_batch_keys.add(rate.key())
    assumptions: tuple[AnswerAssumption, ...] = ()
    if rate.entity == "":
        assumptions = (
            AnswerAssumption(
                "generic-vehicle-fuel-rate",
                f"Apply the generic {rate.container} fuel consumption rate to {entity}'s {stock.entity}.",
                (rate.provenance.sentence, stock.provenance.sentence),
            ),
        )
    return Answer("number", more_needed, f"additional {asked_unit} of {asked_sub} needed", assumptions=assumptions)


def resolve_constant_speed_distance(ctx) -> Answer:
    """Distance covered at constant speed during a duration (r0=244)."""
    dur_val = float(ctx.query["dur_val"])
    dur_unit = _norm(ctx.reg, ctx.query["dur_unit"])

    batches = list(ctx.store.by_kind(BatchEvidence))
    regimes = [b for b in batches if b.kind == "constant-speed-regime"]
    if len(regimes) != 1:
        return decline("missing speed regime assumption")
    regime = regimes[0]
    agent = _norm(ctx.reg, regime.entity)
    req_qual = regime.attribute

    speeds = [
        b for b in batches
        if b.kind == "speed-capability" and b.entity == agent
    ]
    if len(speeds) != 1:
        return decline(f"expected one stated speed for {agent!r}")
    spd = speeds[0]

    dur_in_rate_per = _duration_ratio(dur_val, dur_unit, spd.container, ctx.reg, ctx.log, source="speed-duration-unit")
    if dur_in_rate_per is None or dur_in_rate_per < 0:
        return decline(f"cannot convert {dur_unit!r} to {spd.container!r}")
    distance = evaluate(f"{spd.value} * {dur_in_rate_per}", {}, ctx.log, source="speed-distance-total")
    ctx.log.consumed_batch_keys.update((spd.key(), regime.key()))

    assumptions: tuple[AnswerAssumption, ...] = ()
    if (
        ctx.reg.attrs.get(spd.attribute, {}).get("is_upper_bound_speed")
        and ctx.reg.attrs.get(req_qual, {}).get("is_constant_speed")
    ):
        assumptions = (
            AnswerAssumption(
                "constant-speed-at-stated-maximum",
                f"Equate the {agent}'s constant speed to its stated {spd.attribute} speed of {spd.value} {spd.measure} per {spd.container}.",
                (spd.provenance.sentence, regime.provenance.sentence),
            ),
        )
    return Answer("number", distance, f"distance in {spd.measure}", assumptions=assumptions)


def resolve_weekly_venue_duration(ctx) -> Answer:
    """Weekly venue duration from visit frequency × (base session + fractional add-on) (r0=266)."""
    entity = ctx.query["entity"]
    asked_unit = _norm(ctx.reg, ctx.query["unit"])
    place = _norm(ctx.reg, ctx.query["place"])
    target_per = _norm(ctx.reg, ctx.query["target_per"])

    batches = list(ctx.store.by_kind(BatchEvidence))
    freqs = _match_participant([b for b in batches if b.kind == "venue-visit-frequency" and b.site == place], entity, ctx.reg)
    bases = _match_participant([b for b in batches if b.kind == "session-day-duration"], entity, ctx.reg)
    addons = _match_participant([b for b in batches if b.kind == "session-day-fractional-addon"], entity, ctx.reg)
    if len(freqs) != 1 or len(bases) != 1:
        return decline("venue schedule requires one visit frequency and one per-day base session")
    freq, base = freqs[0], bases[0]
    if len(addons) > 1:
        return decline("ambiguous multiple fractional add-ons")

    base_dur = _duration_ratio(base.value, base.measure, asked_unit, ctx.reg, ctx.log, source="venue-base-unit")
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

    periods = _duration_ratio(1.0, target_per, freq.container, ctx.reg, ctx.log, source="venue-target-periods")
    if periods is None or periods <= 0:
        return decline(f"cannot convert {target_per!r} into {freq.container!r}")
    visit_days = evaluate(f"{freq.value} * {periods}", {}, ctx.log, source="venue-visit-days")
    visit_total = evaluate(f"{per_day_total} * {visit_days}", {}, ctx.log, source="venue-visit-scoped-total")

    cal_days = _duration_ratio(1.0, target_per, base.container, ctx.reg, ctx.log, source="venue-calendar-days")
    used = [freq, base] + ([addon] if addon is not None else [])
    ctx.log.consumed_batch_keys.update(b.key() for b in used)
    sentences = tuple(sorted({b.provenance.sentence for b in used}))

    if ctx.reg.assumption_reading == "ordinary" and cal_days is not None and abs(cal_days - visit_days) > 1e-9:
        cal_total = evaluate(f"{per_day_total} * {cal_days}", {}, ctx.log, source="venue-calendar-scoped-total")
        req = alternatives(
            ctx,
            f"Should 'each {base.container}' apply only to the {int(visit_days)} {place} visit days or all {int(cal_days)} days of the {target_per}?",
            [
                ("visit-days", f"Visit days only ({visit_total:g})", f"Scope 'each {base.container}' to the {int(visit_days)} stated visit days."),
                ("all-week-days", f"Every day of the {target_per} ({cal_total:g})", f"Scope 'each {base.container}' to all {int(cal_days)} days."),
            ],
        )
        if not req.selected:
            return Answer("decline", None, req.prompt, clarification=req)
        choice = req.selected.partition("/")[0]
        if choice == "all-week-days":
            return Answer("number", cal_total, f"{asked_unit} across all {base.container}s per {target_per}", clarification=req)
        return Answer(
            "number", visit_total, f"{asked_unit} at {place} per {target_per}",
            clarification=req,
            assumptions=(AnswerAssumption("activity-session-day-scope", f"Scope 'each {base.container}' to the stated {place} visit days.", sentences, origin="confirmed"),),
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


def resolve_remaining_stock_production_count(ctx) -> Answer:
    """Items makeable from leftover ingredient after time-bounded production (r0=267)."""
    entity = ctx.query["entity"]
    item = _norm(ctx.reg, ctx.query["item"])
    ing_name = _norm(ctx.reg, ctx.query["ing_name"])

    batches = list(ctx.store.by_kind(BatchEvidence))
    reqs = [
        b for b in batches
        if b.kind == "unit-ingredient-requirement"
        and b.container == item
        and b.attribute == ing_name
    ]
    if len(reqs) != 1:
        return decline("missing unit ingredient requirement")
    req = reqs[0]
    ing_amt = req.value
    ing_unit = _norm(ctx.reg, req.measure)
    if ing_amt <= 0:
        return decline("per-item ingredient requirement must be positive")

    budgets = _match_participant([b for b in batches if b.kind == "production-time-budget"], entity, ctx.reg)
    stocks = _match_participant([b for b in batches if b.kind == "production-ingredient-stock" and b.attribute == ing_name], entity, ctx.reg)
    unit_times = _match_participant([b for b in batches if b.kind == "unit-production-duration" and b.attribute == item], entity, ctx.reg)
    confirms = _match_participant([b for b in batches if b.kind == "elapsed-budget-confirmation" and b.attribute == ing_name], entity, ctx.reg)
    if len(budgets) != 1 or len(stocks) != 1 or len(unit_times) != 1:
        return decline("production remainder requires one time budget, one ingredient stock, and one unit production time")
    budget, stock, unit_time = budgets[0], stocks[0], unit_times[0]

    for conf in confirms:
        conf_in_budget = _duration_ratio(conf.value, conf.measure, budget.measure, ctx.reg, ctx.log, source="prod-confirm-budget")
        if conf_in_budget is None or abs(conf_in_budget - budget.value) > 1e-6:
            return decline("elapsed duration disagrees with allotted production budget")

    budget_in_unit = _duration_ratio(budget.value, budget.measure, unit_time.measure, ctx.reg, ctx.log, source="prod-budget-unit")
    if budget_in_unit is None or unit_time.value <= 0:
        return decline("cannot convert production time budget into unit production time")
    raw_made = evaluate(f"{budget_in_unit} / {unit_time.value}", {}, ctx.log, source="prod-items-made")
    made_count = float(math.floor(raw_made + 1e-9))

    req_in_stock = convert_units(ing_amt, ing_unit, stock.measure, ctx.reg, ctx.log, source="prod-ing-unit")
    if req_in_stock is None or req_in_stock <= 0:
        return decline(f"cannot convert {ing_unit!r} into {stock.measure!r}")

    used_ing = evaluate(f"{made_count} * {req_in_stock}", {}, ctx.log, source="prod-ing-used")
    left_ing = evaluate(f"{stock.value} - {used_ing}", {}, ctx.log, source="prod-ing-left")
    if left_ing < -1e-9:
        return decline("insufficient ingredient stock to cover time-bounded production")
    left_ing = max(0.0, left_ing)
    raw_extra = evaluate(f"{left_ing} / {req_in_stock}", {}, ctx.log, source="prod-extra-items")
    extra_items = float(math.floor(raw_extra + 1e-9))

    ctx.log.consumed_batch_keys.update(b.key() for b in (budget, stock, unit_time, req, *confirms))
    return Answer("number", extra_items, f"additional {item}s makeable from remaining {ing_name}")


def resolve_periodic_service_bill(ctx) -> Answer:
    """Periodic service bill from per-minute charge × call duration × customer cadence (r0=270)."""
    bill_per = _norm(ctx.reg, ctx.query["bill_per"])
    batches = list(ctx.store.by_kind(BatchEvidence))

    durs = [
        q for q in ctx.store.by_kind(Quantity)
        if q.provenance.distributive
        and ctx.reg.word_in_category(q.entity, "service_call_noun")
        and ctx.reg.word_in_category(q.measure, "duration_measure")
    ]
    if len(durs) != 1:
        return decline("missing unit call duration")
    dur = durs[0]
    dur_val = dur.value
    dur_unit = dur.measure
    call_noun = dur.entity

    rates = [b for b in batches if b.kind == "unit-service-charge-rate" and b.container == call_noun]
    if len(rates) != 1:
        return decline("periodic service bill requires one unit tariff rate")
    rate = rates[0]

    counts = [b for b in batches if b.kind == "periodic-customer-count"]
    if len(counts) != 1:
        return decline("periodic service bill requires one periodic customer count")
    count = counts[0]
    cust_val = count.value
    cust_per = count.container
    cust_sentence = count.provenance.sentence
    used: list[BatchEvidence] = [rate, count]

    dur_in_rate_unit = _duration_ratio(dur_val, dur_unit, rate.site, ctx.reg, ctx.log, source="bill-call-duration")
    if dur_in_rate_unit is None or dur_in_rate_unit <= 0:
        return decline(f"cannot convert call duration {dur_unit!r} to {rate.site!r}")

    cost_per_call_raw = evaluate(f"{rate.value} * {dur_in_rate_unit}", {}, ctx.log, source="bill-cost-per-call-raw")
    if ctx.reg.word_in_category(rate.measure, "coin_face_value_unit"):
        # Sub-dollar tariff converts to major currency unit (e.g. cents -> dollars) for total bill.
        dollar_targets = [
            dst for (src, dst), factor in ctx.reg.conversions.items()
            if src == rate.measure
            and factor < 1.0
            and ctx.reg.word_in_category(dst, "currency_unit")
            and not ctx.reg.word_in_category(dst, "coin")
        ]
        if len(dollar_targets) != 1:
            return decline("no unique major currency unit conversion for sub-unit tariff")
        cost_per_call = convert_units(cost_per_call_raw, rate.measure, dollar_targets[0], ctx.reg, ctx.log, source="bill-currency-convert")
    else:
        cost_per_call = cost_per_call_raw

    assumptions: tuple[AnswerAssumption, ...] = ()
    periods = _duration_ratio(1.0, bill_per, cust_per, ctx.reg, ctx.log, source="bill-periods")
    if periods is None:
        wp_weeks = ctx.reg.attrs.get(bill_per, {}).get("word_problem_weeks")
        if wp_weeks is not None and _duration_ratio(1.0, "week", cust_per, ctx.reg, ctx.log, source="bill-week-check") is not None:
            week_ratio = _duration_ratio(1.0, "week", cust_per, ctx.reg, ctx.log, source="bill-week-to-count")
            periods = evaluate(f"{wp_weeks} * {week_ratio}", {}, ctx.log, source="bill-word-problem-periods")
            assumptions = (
                AnswerAssumption(
                    "four-week-month",
                    f"Convert the {cust_per}ly customer rate to a {bill_per} using {int(wp_weeks)} weeks per {bill_per}.",
                    tuple(sorted({cust_sentence, ctx.question.sentence_index})),
                ),
            )
    if periods is None or periods <= 0:
        return decline(f"cannot convert {bill_per!r} to {cust_per!r}")

    total_calls = evaluate(f"{cust_val} * {periods}", {}, ctx.log, source="bill-total-calls")
    total_bill = evaluate(f"{total_calls} * {cost_per_call}", {}, ctx.log, source="bill-total-amount")
    ctx.log.consumed_batch_keys.update(b.key() for b in used)
    return Answer("number", total_bill, f"total {call_noun} bill for one {bill_per}", assumptions=assumptions)


def resolve_device_setting_event_total(ctx) -> Answer:
    """Total mechanical events experienced at a base or percentage-adjusted device setting (r0=284)."""
    entity = ctx.query["entity"]
    asked_event = _norm(ctx.reg, ctx.query["event"])

    batches = list(ctx.store.by_kind(BatchEvidence))
    rates = [b for b in batches if b.kind == "setting-event-rate" and b.measure == asked_event]
    deltas = [b for b in batches if b.kind == "setting-rate-delta"]
    usages = [b for b in batches if b.kind == "device-usage-at-setting" and b.entity == entity]
    if len(rates) != 1 or len(usages) != 1:
        return decline("device event total requires one baseline setting rate and one usage duration")
    base_rate, usage = rates[0], usages[0]

    used_batches = [base_rate, usage]
    if usage.attribute == base_rate.attribute:
        active_rate = base_rate.value
        used_batches.extend(d for d in deltas if d.verb == base_rate.verb)
    else:
        matching_deltas = [d for d in deltas if d.attribute == usage.attribute and d.verb == base_rate.verb]
        if len(matching_deltas) != 1:
            return decline(f"no unique setting rate adjustment for {usage.attribute!r}")
        delta = matching_deltas[0]
        sign = ctx.reg.attrs.get(delta.marker, {}).get("speed_delta_sign")
        if sign is None:
            return decline(f"unsupported speed comparative {delta.marker!r}")
        factor_expr = f"1 + {delta.fraction}" if sign > 0 else f"1 - {delta.fraction}"
        factor = evaluate(factor_expr, {}, ctx.log, source="setting-speed-factor")
        if factor <= 0:
            return decline("adjusted speed rate must be positive")
        active_rate = evaluate(f"{base_rate.value} * {factor}", {}, ctx.log, source="setting-active-rate")
        used_batches.append(delta)

    dur_in_rate_per = _duration_ratio(usage.value, usage.container, base_rate.container, ctx.reg, ctx.log, source="setting-usage-duration")
    if dur_in_rate_per is None or dur_in_rate_per < 0:
        return decline(f"cannot convert {usage.container!r} to {base_rate.container!r}")
    total_events = evaluate(f"{active_rate} * {dur_in_rate_per}", {}, ctx.log, source="setting-total-events")
    ctx.log.consumed_batch_keys.update(b.key() for b in used_batches)
    return Answer("number", total_events, f"total {asked_event}s at {usage.attribute} setting")


def resolve_containers_needed_for_duration(ctx) -> Answer:
    """Whole packages needed over N days from multi-occasion + daily doses (r0=299)."""
    entity = ctx.query["entity"]
    asked_cont = _norm(ctx.reg, ctx.query["container"])
    dur_val = float(ctx.query["dur_val"])
    dur_unit = _norm(ctx.reg, ctx.query["dur_unit"])

    batches = list(ctx.store.by_kind(BatchEvidence))
    multi_doses = _match_participant([b for b in batches if b.kind == "multi-occasion-dose"], entity, ctx.reg)
    whole_doses = _match_participant([b for b in batches if b.kind == "daily-whole-dose"], entity, ctx.reg)
    pkgs = _match_participant([b for b in batches if b.kind == "package-count-per-container" and b.container == asked_cont], entity, ctx.reg)
    if len(multi_doses) != 1 or len(pkgs) != 1:
        return decline("package duration count requires one multi-occasion dose and one package rate")
    multi, pkg = multi_doses[0], pkgs[0]
    if multi.measure != pkg.measure:
        return decline("packaged item differs from consumed item")

    used = [multi, pkg]
    whole_per_day = 0.0
    for w in whole_doses:
        if w.measure != multi.measure:
            return decline("daily whole dose item differs from multi-occasion item")
        whole_per_day = evaluate(f"{whole_per_day} + {w.value}", {}, ctx.log, source="dose-whole-sum") if whole_per_day > 0 else w.value
        used.append(w)

    days = _duration_ratio(dur_val, dur_unit, "day", ctx.reg, ctx.log, source="dose-horizon-days")
    if days is None or days <= 0 or pkg.value <= 0:
        return decline("invalid horizon duration or package size")

    per_occ_part = evaluate(f"{multi.fraction} * {multi.value}", {}, ctx.log, source="dose-per-occasion")
    per_occ_daily = evaluate(f"{per_occ_part} + {whole_per_day}", {}, ctx.log, source="dose-daily-distributive") if whole_per_day > 0 else per_occ_part
    per_occ_total = evaluate(f"{per_occ_daily} * {days}", {}, ctx.log, source="dose-total-distributive")
    per_occ_raw = evaluate(f"{per_occ_total} / {pkg.value}", {}, ctx.log, source="dose-boxes-distributive")
    per_occ_boxes = float(math.ceil(per_occ_raw - 1e-9))

    comb_daily = evaluate(f"{multi.fraction} + {whole_per_day}", {}, ctx.log, source="dose-daily-combined") if whole_per_day > 0 else multi.fraction
    comb_total = evaluate(f"{comb_daily} * {days}", {}, ctx.log, source="dose-total-combined")
    comb_raw = evaluate(f"{comb_total} / {pkg.value}", {}, ctx.log, source="dose-boxes-combined")
    comb_boxes = float(math.ceil(comb_raw - 1e-9))

    ctx.log.consumed_batch_keys.update(b.key() for b in used)
    sentences = tuple(sorted({b.provenance.sentence for b in used}))

    if ctx.reg.assumption_reading == "ordinary":
        req = alternatives(
            ctx,
            f"Does the {multi.fraction} dose apply to each occasion ({multi.attribute} and {multi.site}) separately or combined across both?",
            [
                ("per-occasion", f"Each occasion separately ({per_occ_boxes:g} {asked_cont}s)", f"Apply {multi.fraction} to each of the {int(multi.value)} occasions ({per_occ_daily:g}/day -> {per_occ_boxes:g} {asked_cont}s)."),
                ("combined", f"Combined across both occasions ({comb_boxes:g} {asked_cont}s)", f"Apply {multi.fraction} once across both occasions ({comb_daily:g}/day -> {comb_boxes:g} {asked_cont}s)."),
            ],
        )
        if not req.selected:
            return Answer("decline", None, req.prompt, clarification=req)
        choice = req.selected.partition("/")[0]
        if choice == "combined":
            return Answer("number", comb_boxes, f"{asked_cont}s needed under combined-occasion dose", clarification=req)
        return Answer(
            "number", per_occ_boxes, f"{asked_cont}s needed under per-occasion dose",
            clarification=req,
            assumptions=(AnswerAssumption("distributive-occasion-dose", f"Apply the {multi.fraction} dose to each of the {int(multi.value)} stated daily occasions.", sentences, origin="confirmed"),),
        )

    return Answer(
        "number",
        per_occ_boxes,
        f"{asked_cont}s needed for {dur_val:g} {dur_unit}s",
        assumptions=(
            AnswerAssumption(
                "distributive-occasion-dose",
                f"Apply the {multi.fraction} dose to each of the {int(multi.value)} stated daily occasions ({multi.attribute} and {multi.site}).",
                sentences,
            ),
        ),
    )
