"""Finite calendar schedules with explicit exception days and stated assumptions."""

from calendar import isleap
from collections import Counter, defaultdict
from math import isfinite

from ....kernel.answer import Answer, AnswerAssumption
from ....kernel.composition_evidence import closed_evidence, finish_batch_answer
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.evidence_contract import Evidence
from ....kernel.learn import simple_rate_evidence_units
from ....kernel.model import BatchEvidence, Rate
from ....kernel.numeric_evidence import audit_numeric_mentions
from ....kernel.rate_calculation import convert_units, rate_operands
from ....kernel.rate_query import unsupported_rate_modality
from ....kernel.reference_identity import ReferenceIdentity, constrains, reference_from_unit
from ....kernel.resource_equations import resource_residual
from ....kernel.source_coverage import (
    covered_temporal_annotation,
    uncovered_document_units,
    uncovered_units,
)
from .calendar_amounts import explicit_calendar_total

# Operation identifier defined by the calendar-resources ask contract.
WEEKLY_OPERATION = "week"


@consumer("calendar-resource-total", account_descriptions=True,
    batch_kinds=(),
    fact_kinds=("Rate",),
    branch="operation", cases=(
        ("days", Evidence((), (), selectors=(explicit_calendar_total,))),
        (WEEKLY_OPERATION, Evidence(("schedule-baseline", "schedule-exception"), (), supporting=("schedule-site",))),
        ("months", Evidence(("calendar-months", "daily-portion"), ())),
        ("savings", Evidence(("saving-group", "saving-share"), ())),
    ),
)
def consume(ctx):
    if ctx.query.get("operation") == "days":
        return explicit_calendar_total(ctx)
    rows = list(ctx.store.by_kind(BatchEvidence))
    rates = list(ctx.store.by_kind(Rate))
    operands = []
    facts = [*rows, *rates]
    op = ctx.query["operation"]
    covered = {}
    for rate in rates:
        if error := unsupported_rate_modality(ctx, rate):
            return Answer("decline", None, error)
        reading = next(
            (r for r in ctx.premises if r.sentence_index == rate.provenance.sentence),
            None,
        )
        footprint = (
            simple_rate_evidence_units(reading, rate, ctx.reg) if reading else ()
        )
        if (
            reading is None
            or not footprint
            and uncovered_units(reading)
            or any(
                reference_from_unit(u).described
                for u in reading.units
                if u.sense() in ("noun", "name", "pronoun")
            )
        ):
            return Answer(
                "decline",
                None,
                "each ordinary rate must have a complete, unqualified source clause",
            )
        covered[reading.sentence_index] = footprint

    def fail(s):
        return Answer("decline", None, s)

    if op == WEEKLY_OPERATION:
        schedule = ctx.local("opening-schedule", "state")
        if not schedule:
            return fail("a weekly schedule requires a scoped opening window")
        base = [r for r in rows if r.kind == "schedule-baseline"]
        changes = [r for r in rows if r.kind == "schedule-exception"]
        sites = [r for r in rows if r.kind == "schedule-site"]
        direct_base = bool(base)
        if not base and len(rates) == 1:
            rate = rates[0]
            base = [
                BatchEvidence(
                    provenance=rate.provenance,
                    kind="schedule-baseline",
                    entity=rate.entity,
                    entity_ref=ReferenceIdentity(rate.entity),
                    measure=rate.measure,
                    value=rate.value,
                    marker=rate.per,
                    verb=rate.verb,
                    position=0,
                )
            ]
        if (
            len(base) != 1
            or direct_base
            and rates
            or len(rates) > 1
            or len(sites) > 1
            or len(rows) != int(direct_base) + len(changes) + len(sites)
        ):
            return fail(
                "one daily baseline and explicit weekday exceptions are required"
            )
        base = base[0]
        if (
            not constrains(ctx.query_reference(), base.entity_ref)
            or base.measure != ctx.query["measure"]
            or ctx.reg.attribute_value(base.marker, "calendar_day_unit") != 1
            or ctx.reg.attribute_value(ctx.query["period"], "calendar_week_unit") != 1
            or base.verb != ctx.query["verb"]
            or any(r.entity_ref != base.entity_ref for r in rows)
            or sites
            and sites[0].container != schedule["site"]
        ):
            return fail("the actor, activity and open-site schedule must agree")
        first = ctx.reg.attribute_value(schedule["first"], "weekday_index")
        last = ctx.reg.attribute_value(schedule["last"], "weekday_index")
        if first is None or last is None:
            return fail("the weekday window is unknown")
        cycle = sorted(
            {a["weekday_index"] for a in ctx.reg.attrs.values() if "weekday_index" in a}
        )
        window = [
            (first + i) % len(cycle)
            for i in range(int((last - first) % len(cycle)) + 1)
        ]
        if len({r.marker for r in changes}) != len(changes):
            return fail("a weekday has competing exceptions")
        values = [base.value] * len(window)
        for r in changes:
            index = ctx.reg.attribute_value(r.marker, "weekday_index")
            if index not in window or r.measure != base.measure or r.verb != base.verb:
                return fail(
                    "an exception falls outside the stated schedule or activity"
                )
            values[window.index(index)] = evaluate(
                "base * (1 + delta)",
                dict(base=base.value, delta=r.value),
                ctx.log,
                source="weekday-rate-exception",
            )
        operands = [
            (base, [base.value]),
            *((r, [r.value]) for r in changes),
            *((r, []) for r in sites),
        ]
        value = evaluate(
            " + ".join(map(str, values)), {}, ctx.log, source="open-week-total"
        )
        metadata = [f for f in ctx.store.facts if f not in facts]
        periods = {(r.provenance.sentence, r.marker) for r in changes}
        if any(
            not covered_temporal_annotation(f, ctx.premises, base.entity, periods)
            for f in metadata
        ):
            return fail("an additional event lies outside the weekly schedule")
        facts += metadata
        reason = (
            ("Approximate total; " if any(r.attribute for r in changes) else "")
            + "ordinary-day baseline with the stated weekday exceptions, over the inclusive opening schedule"
        )
    elif op == "months":
        schedules = [r for r in rows if r.kind == "calendar-months"]
        portions = [r for r in rows if r.kind == "daily-portion"]
        if (
            len(schedules) != 1
            or not portions
            or rates
            or len(rows) != 1 + len(portions)
        ):
            return fail("one month schedule and complete daily portions are required")
        schedule = schedules[0]
        months = schedule.members
        metadata = [f for f in ctx.store.facts if f not in facts]
        if any(
            not covered_temporal_annotation(
                f,
                ctx.premises,
                schedule.entity,
                {(schedule.provenance.sentence, m) for m in months},
            )
            for f in metadata
        ):
            return fail("an additional event lies outside the calendar schedule")
        facts += metadata
        if (
            len(months) != int(float(ctx.query["month_count"]))
            or len(set(months)) != len(months)
            or not constrains(ctx.query_reference(), schedule.entity_ref)
            or len({r.marker for r in portions}) != len(portions)
            or any(r.entity_ref != schedule.entity_ref or r.source_position <= schedule.source_position
                   for r in portions)
        ):
            return fail(
                "the requested month count, participant and daily portions must agree"
            )
        material = ctx.query.get("material")
        if not material:
            return fail("the requirement must identify the material being measured")
        named_portions = {r.provenance.sentence for r in portions if r.attribute}
        if any(r.attribute and r.attribute != material for r in rows):
            return fail("the scheduled and requested materials must agree")
        if not schedule.attribute and any(
            r.provenance.sentence not in named_portions and (named_portions or r.verb != schedule.verb)
            for r in portions
        ):
            return fail("each portion needs a link to the same scheduled resource")
        resource_is_implied = False
        for verb in {r.verb for r in rows}:
            frames = ctx.reg.selectional_frames(verb, ("recipient_provision_action",))
            themes = {f["theme"] for _, f in frames
                      if "recipient" in f and ctx.reg.word_in_category(schedule.container, f["recipient"])
                      and ctx.reg.word_in_category(material, f["theme"])}
            if not themes:
                return fail("the provision action must accept both the recipient and the material")
            resource_is_implied |= material in themes
        year = int(schedule.subtotal) if schedule.subtotal else None
        if year is not None and (not 1 <= year <= 9999 or schedule.subtotal != year):
            return fail("the calendar year must be explicit and valid")
        length = "leap_year_days" if year and isleap(year) else "common_year_days"
        recipients = [
            u
            for rd in ctx.premises
            if rd.sentence_index == schedule.provenance.sentence
            for u in rd.units
            if u.features.get("lemma") == schedule.container and u.sense() == "noun"
        ]
        if len(recipients) != 1:
            return fail("the daily portions need one explicit recipient group")
        for r in portions:
            entry = ctx.reg.lexicon.get(r.container)
            form = entry.anaphoric_form if entry else None
            if (
                form is None
                or recipients[0].features.get("number") not in form.referent_numbers
                or (ctx.reg.word_in_category(r.container, "singular_animate_object_pronoun")
                    and not ctx.reg.word_in_category(schedule.container, "living_agent"))
            ):
                return fail(
                    "the portion recipient pronoun must agree with the scheduled recipient"
                )
        days = [ctx.reg.attribute_value(m, length) for m in months]
        if any(v is None for v in days):
            return fail("month lengths are unknown")
        amounts = []
        for r in portions:
            if not isfinite(r.value) or r.value < 0:
                return fail("daily portions must be finite and nonnegative")
            v = convert_units(
                r.value,
                r.measure,
                ctx.query["measure"],
                ctx.reg,
                ctx.log,
                source="daily-portion-unit",
            )
            if v is None:
                return fail("daily portions use incompatible units")
            amounts.append(v)
        operands = [
            (schedule, [schedule.subtotal] if schedule.subtotal else []),
            *((r, [r.value]) for r in portions),
        ]
        # An overt cardinal is a numeric mention. A pair quantifier has no numeral to audit.
        expected = defaultdict(Counter)
        for r, vs in operands:
            expected[r.provenance.sentence].update(vs)
        if ctx.match.slots["months"].features.get("value") is not None:
            expected[ctx.question.sentence_index][float(ctx.query["month_count"])] += 1
        if (
            ctx.store.collisions
            or ctx.store.quarantined
            or len(facts) != len(ctx.store.facts)
            or uncovered_document_units(ctx.premises, ctx.question, ctx.match.consumed)
            or audit_numeric_mentions(
                (*ctx.premises, ctx.question),
                expected,
                missing="missing",
                duplicate="duplicate",
            )
        ):
            return fail("every daily portion and calendar condition must be read")
        assumptions = []
        request = None
        calendar = f"Calendar year {year}" if year else "Same duration in either calendar"
        if not year:
            leap_days = [ctx.reg.attribute_value(m, "leap_year_days") for m in months]
            if any(v is None for v in leap_days):
                return fail("the possible calendar durations are unknown")
            if days != leap_days:
                from ....kernel.assumptions import alternatives
                request = alternatives(ctx, "Which calendar applies to these months?", [
                    ("non-leap-calendar", "Non-leap year", f"The schedule spans {sum(days):g} days."),
                    ("leap-calendar", "Leap year", f"The schedule spans {sum(leap_days):g} days."),
                ])
                if not request.selected and (ctx.reg.assumption_reading == "ordinary" or ctx.interpretation):
                    return Answer("decline", None, request.prompt, clarification=request)
                leap = request.selected == request.options[1].id
                if leap:
                    days = leap_days
                calendar = "Leap year" if leap else "Non-leap year"
                assumptions.append(AnswerAssumption(
                    "leap-calendar" if leap else "non-leap-calendar",
                    f"The schedule refers to a {calendar.lower()}.", (schedule.provenance.sentence,),
                    origin="confirmed" if request.selected else "assumed",
                ))
                if not request.selected:
                    calendar = "Assuming a non-leap year"
        value = evaluate(
            "daily * days", dict(daily=sum(amounts), days=sum(days)), ctx.log,
            source="named-month-resource-total",
        )
        if not schedule.attribute and not named_portions and not resource_is_implied:
            assumptions.append(AnswerAssumption(
                "queried-portion-material", f"The unlabeled portions are of the {material} named in the question.",
                tuple(sorted({r.provenance.sentence for r in portions} | {ctx.question.sentence_index})),
            ))
        result = finish_batch_answer(
            ctx, facts, value,
            f"{calendar} covers {sum(days):g} days with all stated portions supplied every day",
            assumptions=tuple(assumptions),
        )
        if request and request.selected:
            result.clarification = request
        return result
    elif op == "savings":
        groups = [r for r in rows if r.kind == "saving-group"]
        shares = [r for r in rows if r.kind == "saving-share"]
        if len(groups) != 1 or len(shares) != 1 or len(rows) != 2 or len(rates) != 2:
            return fail(
                "one explicit saving group, shared policy and each participant’s income are required"
            )
        group, share = groups[0], shares[0]
        if (
            (ctx.query.get("event") and ctx.query["event"] != (share.entity or group.entity))
            or (share.entity and group.entity and share.entity != group.entity)
            or group.provenance.sentence > share.provenance.sentence
            or {r.entity for r in rates} != {group.container, group.acquisition}
            or group.container_ref == group.acquisition_ref
            or not 0 <= share.value <= 1
            or len({r.per for r in rates}) != 1
            or len({r.measure for r in rates}) != 1
            or any(not ctx.reg.word_in_category(r.verb, "income_action") for r in rates)
            or any(
                ctx.reg.attribute_value(r.per, "calendar_day_unit") != 1 for r in rates
            )
        ):
            return fail("the joint policy must cover exactly these two daily incomes")
        days = ctx.reg.attribute_value(ctx.query["period"], "common_year_days")
        if days is None:
            return fail("the annual earning-day interpretation is unknown")
        value = evaluate(
            "income * fraction * days",
            dict(
                income=resource_residual(
                    [r.value for r in rates], [], ctx.log, source="joint-daily-income"
                ),
                fraction=share.value,
                days=days,
            ),
            ctx.log,
            source="joint-calendar-savings",
        )
        operands = [
            (group, []),
            (share, [share.value]),
            *((r, rate_operands(r)) for r in rates),
        ]
        reason = f"Assuming both earn on all {days:g} days of the year, and each saves the stated share"
    else:
        return fail("unsupported calendar schedule operation")
    if any(
        not isfinite(r.value) or r.value < 0 for r in (*rows, *rates)
    ) or not closed_evidence(ctx, facts, operands, covered=covered):
        return fail("every quantity, schedule and condition must be explained")
    assumptions = ()
    if op == "savings":
        assumptions = (AnswerAssumption(
            "annual-daily-earnings", f"Both participants earn on all {days:g} days of a non-leap year.",
            tuple(sorted({r.provenance.sentence for r in rates})),
        ),)
    return finish_batch_answer(ctx, facts, value, reason, assumptions=assumptions)
