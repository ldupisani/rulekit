"""Chain rate steps into the paid work a money target requires.

The target is a stated goal, or a recurring cost over its active period. The
result is a count of paid units, or their average over the complementary part
of a declared cycle. No step depends on the order in which its facts appear.
"""

from dataclasses import replace

from . import consumer
from ..answer import Answer, AnswerAssumption
from ..composition_evidence import evidence_complete
from ..evaluate import evaluate
from ..learn import simple_rate_evidence_units
from ..model import BatchEvidence, EarningRate, Goal, Rate, ServiceScope, VerbalRelation
from ..rate_calculation import convert_duration
from ..rate_steps import (
    Step, StepError, cost_over, goal_amount, income_per_unit, only, positive,
    purpose_of, rate_mentions, stated_numbers, units_for,
)
from ..reference_identity import constrains


def _rows(ctx, kind):
    return [row for row in ctx.store.by_kind(BatchEvidence) if row.kind == kind]


def _period_reference(row):
    """The activity named by a period phrase, without its counted length."""
    ref = row.container_ref
    if ref is not None and (row.marker == "measured-period" or row.attribute == "measured-period"):
        ref = replace(ref, qualifiers=tuple(q for q in ref.qualifiers if q != row.measure),
                      owner=ref.owner or row.entity_ref)
    return ref


def _seasonal_cost(ctx, who):
    """A recurring cost charged only while its activity period lasts."""
    cost = only((r for r in ctx.store.by_kind(Rate) if ctx.reg.word_in_category(r.verb, "spend_verb")),
                "one recurring cost is required")
    active = only(_rows(ctx, "active-period"), "one active period with a stated duration is required")
    plan = only(_rows(ctx, "inactive-saving-plan"), "one plan to save outside the active period is required")
    purpose = purpose_of(ctx, cost, ctx.query["target"], ctx.query.get("target_qualifier"))
    if any(fact.entity != who for fact in (cost, active, plan)) or ctx.query["owner"] != who:
        raise StepError("the cost, period and plan must belong to one participant")
    scopes = _rows(ctx, "expense-active-period")
    named = set(getattr(_period_reference(active), "qualifiers", ()))
    if scopes:
        scope = only(scopes, "the expense must explicitly name the same owned active period")
        ref, period = _period_reference(scope), _period_reference(active)
        if (scope.attribute != who or scope.provenance.sentence != purpose.provenance.sentence
                or ref is None or period is None or not (constrains(ref, period) or constrains(period, ref))):
            raise StepError("the expense must explicitly name the same owned active period")
        named.update(ref.qualifiers)
    activities = {name for name in (purpose.attribute, plan.container) if name}
    if len(named) > 1 or named and activities - named or not scopes and named and not activities:
        raise StepError("the expense period and saving activity must agree")
    if len(activities) > 1:
        raise StepError("the expense and saving plan name different activities")
    if not scopes and plan.container and not purpose.attribute:
        raise StepError("a named activity does not establish when an unrelated recurring expense is incurred")
    positive(active.value, "the active period must have a positive duration")
    amount = cost_over(cost, active.value, active.measure, ctx, source="active-period-cost")
    return (Step(positive(amount, "the recurring cost must be positive"), cost.measure,
                 (cost, purpose, active, *scopes),
                 (*rate_mentions(cost), (active.provenance.sentence, active.value))), active, plan)


def _complementary_window(ctx, active, plan, period):
    """What remains of the cycle that contains one active period."""
    if not active.marker or not isinstance(active.fraction, (int, float)) or plan.measure != active.measure:
        raise StepError("the activity period needs an explicit declared enclosing cycle")
    whole = convert_duration(active.fraction, active.marker, active.measure, ctx.reg, ctx.log,
                             source="enclosing-cycle-duration", allow_cadence=True)
    if whole is None or whole <= active.value:
        raise StepError("the active period must leave a positive compatible saving window")
    rest = evaluate("whole - active", {"whole": whole, "active": active.value}, ctx.log,
                    source="complementary-saving-window")
    periods = positive(convert_duration(rest, active.measure, period, ctx.reg, ctx.log,
                                        source="saving-average-periods"),
                       "the requested average period must match the saving window")
    # The general reader can restate the plan's own window as a relation.
    restated = tuple(
        relation for relation in ctx.store.by_kind(VerbalRelation)
        if relation.entity == plan.entity and relation.provenance.sentence == plan.provenance.sentence
        and relation.obj == plan.measure and relation.role == "temporal-duration" and relation.polarity
        and ctx.reg.word_in_category(relation.verb, "resource_accumulation_verb"))
    return Step(periods, period, (plan, *restated), assumptions=(AnswerAssumption(
        "activity-enclosing-cycle",
        f"The activity period occurs once per {active.fraction:g} {active.marker} cycle.",
        (active.provenance.sentence,)),))


_ACCOUNT = dict(
    account_descriptions=True, require_clean_store=True, require_no_assumptions=True,
    batch_kinds=("expense-purpose", "active-period", "inactive-saving-plan", "expense-active-period"),
    contract_decline_reason="the money target and the price of work need one unconflicted account",
)


# Reviewed questions record the consumer they resolve to, so the seasonal
# account keeps its published name while sharing every step.
@consumer("cyclic-saving-average", **_ACCOUNT)
@consumer("required-work", applicable_query=lambda store, query, reg: bool(store.by_kind(Goal)), **_ACCOUNT)
def consume(ctx):
    try:
        return _compose(ctx)
    except StepError as error:
        return Answer("decline", None, str(error))


def _compose(ctx):
    query, who = ctx.query, ctx.query["entity"]
    if "target" in query:
        target, active, plan = _seasonal_cost(ctx, who)
    else:
        target = goal_amount(ctx, who)
    tariff, offered = income_per_unit(ctx, who, query.get("item", ""), query.get("verb", ""))
    if offered and "target" in query and any(t.provenance.sentence != plan.provenance.sentence for t in offered):
        raise StepError("the offered activities must be part of the saving plan")
    work = Step(units_for(target, tariff, ctx, source="required-work-units"), tariff.per,
                (tariff, *offered), rate_mentions(tariff))
    steps, value = [target, work], work.value
    reason = f"{target.value:g} required at {tariff.value:g} per unit of work"
    if "period" in query:
        window = _complementary_window(ctx, active, plan, query["period"])
        steps.append(window)
        value = evaluate("work / periods", {"work": work.value, "periods": window.value}, ctx.log,
                         source="average-work-per-period")
        reason = (f"{target.value:g} required, earned over {window.value:g} saving periods; using the declared "
                  f"{active.fraction:g} {active.marker} cycle for the activity period")
    elif not ctx.reg.word_in_category(tariff.per, "duration_measure") and abs(value - round(value)) > 1e-9:
        raise StepError("the target is not reached by a whole number of paid units")
    used = [fact for step in steps for fact in step.facts]
    if any(not any(fact is item for item in used) for fact in ctx.store.facts):
        raise StepError("an additional stated fact is outside the target and its paid work")
    # A folded tariff ("earns $9 per hour") has no rule of its own to mark its words.
    source = next((p for p in ctx.premises if p.sentence_index == tariff.provenance.sentence), None)
    folded = isinstance(tariff, Rate) and source is not None
    covered = (source.sentence_index, simple_rate_evidence_units(source, tariff, ctx.reg)) if folded else None
    if not evidence_complete(ctx, stated_numbers(steps), additional_kinds=("attributive_count",), covered=covered):
        raise StepError("every cost, activity and saving condition must be represented")
    ctx.log.consumed_batch_keys.update(f.key() for f in used if isinstance(f, BatchEvidence))
    ctx.log.consumed_earnings_account_keys.update(
        f.key() for f in used if isinstance(f, (EarningRate, ServiceScope)))
    return Answer("number", value, reason, assumptions=tuple(a for step in steps for a in step.assumptions))
