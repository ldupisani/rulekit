"""Compute a period's shortfall, or carry daily minimums forward."""

from collections import Counter, defaultdict
from dataclasses import replace
from math import isfinite

from ....kernel.answer import Answer, AnswerAssumption, AnswerProof, ProofStep, SemanticNode
from ....kernel.assumptions import alternatives
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.model import BatchEvidence
from ....kernel.numeric_evidence import audit_numeric_mentions
from ....kernel.reference_bindings import referenced_forms_agree
from ....kernel.reference_identity import ReferenceIdentity, reference_from_unit
from ....kernel.reporting_periods import reporting_period
from ....kernel.resource_equations import resource_residual
from ....kernel.source_coverage import covered_temporal_annotation, uncovered_document_units


@consumer("recurring-goal-shortfall",
    batch_kinds=(
        "indexed-performance", "make-up-intention", "performance-progress-to-date",
        "recurring-minimum-goal",
    ),
    fact_kinds=(),
)
def consume(ctx):
    def decline(reason):
        return Answer("decline", None, reason)

    rows = sorted(
        ctx.store.by_kind(BatchEvidence),
        key=lambda r: (r.provenance.sentence, r.position),
    )
    goals = [row for row in rows if row.kind == "recurring-minimum-goal"]
    history = [row for row in rows if row.kind == "indexed-performance"]
    cumulative = [row for row in rows if row.kind == "performance-progress-to-date"]
    plans = [row for row in rows if row.kind == "make-up-intention"]
    annotations = [
        fact for fact in ctx.store.facts if not isinstance(fact, BatchEvidence)
    ]
    if (
        len(goals) != 1
        or not (history or cumulative)
        or len(rows) != len(goals) + len(history) + len(plans) + len(cumulative)
        or ctx.store.collisions
        or ctx.store.quarantined
    ):
        return decline(
            "one recurring goal and a performance history are required"
        )
    goal = goals[0]
    actor = reference_from_unit(ctx.match.slots["who"])
    if not referenced_forms_agree((*ctx.premises, ctx.question), actor, ctx.reg):
        return decline(
            "the participant and goal owners need compatible reference forms"
        )
    periods = {
        (row.provenance.sentence, row.marker) for row in (*history, *plans, *cumulative)
    }
    for fact in annotations:
        if not covered_temporal_annotation(fact, ctx.premises, actor.head, periods):
            return decline(
                "an additional event lies outside the stated performance and make-up plan"
            )
    if (
        any(
            row.entity_ref != actor
            or row.measure != ctx.query["measure"]
            or row.provenance.assumption
            or not isfinite(row.value)
            or row.value < 0
            or not float(row.value).is_integer()
            for row in rows
        )
        or goal.provenance.sentence
        >= min(row.provenance.sentence for row in (*history, *cumulative))
        or any(
            reference_from_unit(ctx.match.slots[slot]) != actor
            for slot in ("owner", "subject")
            if slot in ctx.match.slots
        )
    ):
        return decline(
            "the target, actual work, make-up intention and question must describe one participant and unit"
        )
    calendar_indices = {
        attributes["weekday_index"]
        for word, attributes in ctx.reg.attrs.items()
        if "weekday_index" in attributes
        and ctx.reg.word_in_category(word, "named_weekday")
    }
    cycle = len(calendar_indices)
    if goal.container_ref is None or any(
        not any(
            ctx.reg.word_in_category(qualifier, category)
            for category in (
                "performance_goal_context",
                "goal_recurrence_descriptor",
                "minimum_goal_descriptor",
            )
        )
        for qualifier in goal.container_ref.qualifiers
    ):
        return decline(
            "the goal has an unsupported qualifier or recurrence restriction"
        )
    declared = {goal.marker} if goal.marker else set()
    for qualifier in goal.container_ref.qualifiers:
        if not ctx.reg.word_in_category(qualifier, "goal_recurrence_descriptor"):
            continue
        units = {
            ctx.reg.plural_to_singular.get(unit, unit)
            for unit in ctx.reg.cat_members_deep("reporting_period_unit")
            if ctx.reg.attribute_applies_to(qualifier, unit)
        }
        if len(units) != 1:
            return decline("the goal descriptor needs one declared reporting unit")
        declared.update(units)
    if len(declared) > 1:
        return decline("the goal states conflicting recurrence periods")
    cadence = next(iter(declared), "")
    daily = ctx.reg.word_in_category(cadence, "calendar_day_unit")
    if ctx.query.get("mode") == "condition":
        return _condition_shortfall(ctx, rows, goal, history, cadence, actor)
    named_day_history = all(
        row.acquisition_ref is None or row.acquisition_ref == ReferenceIdentity(row.marker)
        for row in history
    )
    if ctx.query.get("mode") in {"observation", "daily-deficit", "compare-days"}:
        compare = ctx.query["mode"] == "compare-days"
        selected = history if compare else [r for r in history if r.marker == ctx.query["day"]]
        if (not daily or not named_day_history or cumulative or plans or len(selected) != (2 if compare else 1)
                or len({r.marker for r in history}) != len(history)
                or ctx.query.get("goal", goal.container) != goal.container):
            return decline("a daily observation needs one matching day and goal")
        expected = defaultdict(Counter)
        for row in rows:
            expected[row.provenance.sentence][row.value] += 1
        if (uncovered_document_units(ctx.premises, ctx.question, ctx.match.consumed)
                or audit_numeric_mentions((*ctx.premises, ctx.question), expected,
                                          missing="missing", duplicate="duplicate")):
            return decline("every observation must be fully accounted for")
        ctx.log.consumed_batch_keys.update(r.key() for r in rows)
        if compare:
            from ....kernel.evidence_selection import choose_reference
            extreme = max if ctx.reg.word_in_category(ctx.query["direction"], "quantity_more_dir") else min
            boundary = extreme(r.value for r in selected)
            return choose_reference(ctx, ((r.marker, tuple(history)) for r in selected if r.value == boundary))
        value = selected[0].value
        if ctx.query["mode"] == "observation":
            return Answer("number", value, "the recorded performance for the requested day")
        deficit = resource_residual([goal.value], [value], ctx.log, source="daily-goal-shortfall")
        return Answer("number", max(0, deficit), "the unmet portion of that day's goal")
    carry = ctx.local("carry-shortfall", "policy")
    if cycle and ctx.reg.word_in_category(cadence, "calendar_week_unit"):
        if carry is not None:
            return decline("a daily make-up policy cannot be applied to a weekly target")
        if plans or cumulative and (history or len(cumulative) != 1):
            return decline(
                "a cycle quota cannot add overlapping cumulative progress or daily make-up plans"
            )
        observations = [*history, *cumulative]
        indices = [
            ctx.reg.attrs.get(row.marker, {}).get("weekday_index")
            for row in observations
        ]
        asked = ctx.reg.attrs.get(ctx.query.get("day", ""), {}).get("weekday_index")
        if (
            not named_day_history
            or any(index is None for index in indices)
            or len(set(indices)) != len(indices)
            or indices != sorted(indices)
            or asked is not None
            and any(index >= asked for index in indices)
        ):
            return decline(
                "the observed work must belong to the same cycle and precede the requested day"
            )
        expected = defaultdict(Counter)
        for row in [goal, *observations]:
            expected[row.provenance.sentence][row.value] += 1
        if uncovered_document_units(
            ctx.premises, ctx.question, ctx.match.consumed
        ) or audit_numeric_mentions(
            (*ctx.premises, ctx.question),
            expected,
            missing="missing",
            duplicate="duplicate",
        ):
            return decline(
                "every quota, observation and period restriction must be read"
            )
        value = max(
            0,
            resource_residual(
                [goal.value],
                [row.value for row in observations],
                ctx.log,
                source="cycle-goal-remainder",
            ),
        )
        ctx.log.consumed_batch_keys.update(row.key() for row in rows)
        return Answer(
            "number",
            value,
            "the remaining cycle quota after stated progress, capped at zero when the goal is met",
        )
    if cumulative or cadence and not daily:
        return decline(
            "daily carryover needs indexed daily work; other quota periods need an explicit compatible scope"
        )
    indices = [
        ctx.reg.attrs.get(row.marker, {}).get("weekday_index") for row in history
    ]
    requested_day = ctx.query.get("day")
    asked = ctx.reg.attrs.get(requested_day, {}).get("weekday_index")
    if (
        not cycle
        or calendar_indices != set(range(cycle))
        or asked is None
        or not named_day_history
        or any(index is None for index in indices)
        or len(set(indices)) != len(indices)
        or any(
            (after - before) % cycle != 1 for before, after in zip(indices, indices[1:])
        )
        or (asked - indices[-1]) % cycle != 1
    ):
        return decline(
            "daily observations must be consecutive and end immediately before the requested day"
        )
    due = set()
    for plan in plans:
        actual = [
            row
            for row in history
            if row.provenance.sentence == plan.provenance.sentence
        ]
        next_index = ctx.reg.attrs.get(plan.marker, {}).get("weekday_index")
        if (
            len(actual) != 1
            or next_index is None
            or (next_index - ctx.reg.attrs[actual[0].marker]["weekday_index"]) % cycle
            == 0
        ):
            return decline("a make-up intention must identify a later named day")
        if plan.marker == requested_day:
            due.add(actual[0].provenance.sentence)
    expected = defaultdict(Counter)
    expected[goal.provenance.sentence][goal.value] += 1
    for row in history:
        expected[row.provenance.sentence][row.value] += 1
    if uncovered_document_units(
        ctx.premises, ctx.question, ctx.match.consumed
    ) or audit_numeric_mentions(
        (*ctx.premises, ctx.question),
        expected,
        missing="missing",
        duplicate="duplicate",
    ):
        return decline("every target, observation and make-up condition must be read")
    ctx.log.consumed_batch_keys.update(row.key() for row in rows)
    return _daily_projection(ctx, goal, history, plans, daily, carry is not None, due)


def _daily_projection(ctx, goal, history, plans, daily, explicit, due):
    """Compute the schedule separately from the decision to apply its arrears."""
    # An intention covers its own observation and deadline. A question asking
    # for all missed work already includes it. Never charge the same loss twice.
    scheduled = bool(due) and not explicit
    balances = []
    arrears = 0
    for row in history:
        applicable = not scheduled or row.provenance.sentence in due
        if applicable:
            arrears = max(0, resource_residual(
                [arrears, goal.value], [row.value], ctx.log, source="carried-minimum-shortfall",
            ))
        balances.append((row, applicable, arrears))
    return _select_daily_policy(ctx, goal, balances, plans, daily, explicit, scheduled)


def _select_daily_policy(ctx, goal, balances, plans, daily, explicit, scheduled):
    arrears = balances[-1][2]
    assumptions = []
    request = None
    policy = "question" if explicit else "intention" if scheduled else "independent"
    if not daily:
        assumptions.append(AnswerAssumption(
            "daily-goal-recurrence", "The target applies separately to each named day.",
            (goal.provenance.sentence,),
        ))
    if not explicit and not scheduled and arrears:
        request = alternatives(ctx, "How should the daily target treat missed work?", [
            ("shortfall-carryover", "Carry missed work forward",
             "Apply the target each day and add the outstanding shortfall to the requested day."),
            ("fresh-daily-target", "Start a fresh day",
             "Apply the daily target to the requested day independently of earlier shortfalls."),
        ])
        if not request.selected and (ctx.reg.assumption_reading == "ordinary" or ctx.interpretation):
            return Answer("decline", None, request.prompt, clarification=request)
        option = next((o for o in request.options if o.id == request.selected), request.options[0])
        policy = option.id.partition("/")[0]
        if policy == "fresh-daily-target":
            arrears = 0
        sentences = dict.fromkeys([goal.provenance.sentence, *(r.provenance.sentence for r, _, _ in balances)])
        assumptions.append(AnswerAssumption(policy, option.description, tuple(sentences)))
        if request.selected:
            # Both alternatives explicitly include the daily interpretation.
            assumptions = [replace(item, origin="confirmed") for item in assumptions]
        else:
            request = None
    elif ctx.interpretation and ctx.interpretation.startswith(("shortfall-carryover/", "fresh-daily-target/")):
        return Answer("decline", None, "the selected daily policy no longer applies")
    value = evaluate(
        "minimum + arrears", {"minimum": goal.value, "arrears": arrears}, ctx.log,
        source="next-day-minimum-with-make-up",
    )
    reason = "apply the requested day's minimum and its applicable shortfall"
    target = SemanticNode("projection", (
        ("ask", ctx.ask.id), ("entity", goal.entity), ("measure", goal.measure),
        ("day", ctx.query["day"]), ("question", ctx.question.sentence_index),
    ))
    steps = []
    for row, applicable, balance in balances:
        if applicable and policy != "fresh-daily-target":
            steps.append(ProofStep("daily-shortfall", SemanticNode("outstanding", (
                ("day", row.marker), ("minimum", goal.value), ("completed", row.value),
                ("value", balance),
            )), (goal, row)))
    evidence = (goal, *(r for r, _, _ in balances), *plans)
    steps.append(ProofStep("recurring-goal-shortfall", SemanticNode("required", (
        ("day", ctx.query["day"]), ("minimum", goal.value), ("policy", policy),
        ("shortfall", arrears), ("value", value),
    )), evidence, reason))
    return Answer("number", value, reason, proof=AnswerProof(target, tuple(steps)),
                  clarification=request, assumptions=tuple(assumptions))


def _period_position(reference, cadence, reg):
    if not reference or not reference.resolved or reference.owner or reference.label:
        return None
    if not reference.qualifiers:
        for unit, names, attribute in (
            ("calendar_day_unit", "named_weekday", "weekday_index"),
            ("calendar_month_unit", "named_month", "month_index"),
        ):
            if reg.word_in_category(cadence, unit) and reg.word_in_category(reference.head, names):
                index = reg.attribute_value(reference.head, attribute)
                return (attribute, index) if index is not None else None
    if reference.head != cadence or len(reference.qualifiers) != 1:
        return None
    (qualifier,) = reference.qualifiers
    ordinal = reg.attribute_value(qualifier, "ordinal_index")
    if ordinal is not None and reg.word_in_category(qualifier, "holder_ordinal"):
        return "ordinal", ordinal
    relative = reporting_period(reference, reg)
    if relative is not None:
        return "relative", relative.offset
    return None


def _condition_shortfall(ctx, rows, goal, history, cadence, actor):
    def decline(reason):
        return Answer("decline", None, reason)

    period = ctx.query_reference("period")
    requested_position = _period_position(period, cadence, ctx.reg)
    if not cadence or period is None or period.head != cadence and requested_position is None:
        return decline("the question needs an explicit goal at the requested recurrence")
    if period.qualifiers and requested_position is None:
        return decline("the requested period needs a recognized ordinal or relative reference")
    if not history or any(row.kind == "performance-progress-to-date" for row in rows):
        return decline("a condition-specific shortfall needs individual period totals")

    observations = {}
    for row in history:
        reference = row.acquisition_ref or ReferenceIdentity(row.marker)
        position = _period_position(reference, cadence, ctx.reg)
        if position is None or position in observations:
            return decline("each observation needs a distinct period at the goal recurrence")
        observations[position] = row
    if len({position[0] for position in observations}) != 1:
        return decline("the observed periods need a common frame of reference")
    matches = [
        row for position, row in observations.items()
        if (requested_position is None or position == requested_position)
        and (attribution := row.provenance.attribution) is not None
        and attribution.reason_actor == actor
        and attribution.reason_predicate == ctx.query["condition"]
        and any(ref.resolved and ref.head == ctx.query["state"]
                for ref in attribution.reason_entities)
    ]
    if len(matches) != 1:
        return decline("one observed period must match the stated condition")
    expected = defaultdict(Counter)
    for row in [goal, *history]:
        expected[row.provenance.sentence][row.value] += 1
    if uncovered_document_units(ctx.premises, ctx.question, ctx.match.consumed) or audit_numeric_mentions(
        (*ctx.premises, ctx.question), expected, missing="missing", duplicate="duplicate",
    ):
        return decline("every target, observation and condition must be read")
    value = max(0, resource_residual([goal.value], [matches[0].value], ctx.log,
                                     source="condition-specific-shortfall"))
    ctx.log.consumed_batch_keys.update(row.key() for row in rows)
    return Answer("number", value, "subtract the observed work in the identified period from its target")
