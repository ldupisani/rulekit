"""A fixed included block followed by an explicitly quoted excess rate.

Each step is a result a question can name, so a rule selects the time above
the block, the pay for it, or the whole amount without another handler.
"""

from . import consumer
from ..answer import Answer
from ..composition_evidence import closed_evidence, finish_batch_answer
from ..evaluate import evaluate
from ..model import BatchEvidence, EarningRate, RateThreshold
from ..rate_calculation import convert_duration, convert_units, rate_operands
from ..rate_steps import StepError, cost_over, only
from ..reference_identity import reference_from_unit
from ..source_coverage import covered_temporal_annotation


def _applicable(store, query, reg):
    """A question naming one result needs a stated block to take it from."""
    return "result" not in query or any(r.kind == "tariff-base" for r in store.by_kind(BatchEvidence))


@consumer("threshold-block-total", applicable_query=_applicable)
def consume(ctx):
    try:
        return _compose(ctx)
    except StepError as error:
        return Answer("decline", None, str(error))


def _one_account(ctx):
    """The block, excess quote and usage of one participant and activity."""
    reason = "one fixed block, excess rate and observed usage are required"
    rows = ctx.store.by_kind(BatchEvidence)
    base = only((r for r in rows if r.kind == "tariff-base"), reason)
    usage = only((r for r in rows if r.kind == "tariff-usage"), reason)
    rate = only(ctx.store.by_kind(EarningRate), reason)
    threshold = only(ctx.store.by_kind(RateThreshold), reason)
    actor = reference_from_unit(ctx.match.slots["owner"])
    asked = ctx.query.get("period")
    if (
        not actor.resolved
        or any(fact.entity_ref != actor for fact in (base, usage, rate))
        or threshold.entity != actor.head
        or rate.basis != "excess"
        or not ctx.reg.word_in_category(rate.source, "rate_tier_noun")
        or not base.container == usage.container == threshold.activity
        or not base.marker == usage.marker == threshold.period
        or ctx.query.get("tier") and ctx.query["tier"] != rate.source
        or asked and (asked, ctx.query.get("period_qualifier")) != (usage.marker, usage.attribute)
        or threshold.tier and threshold.tier != rate.source
        or rate.verb and rate.verb != base.container
        or threshold.provenance.sentence != base.provenance.sentence
        or usage.provenance.sentence <= max(base.provenance.sentence, rate.provenance.sentence)
    ):
        raise StepError("the block, rate and usage must identify the same participant, activity and period")
    return actor, base, usage, rate, threshold


def _compose(ctx):
    actor, base, usage, rate, threshold = _one_account(ctx)
    result = ctx.query.get("result", "total")
    actual = convert_duration(usage.value, usage.measure, threshold.unit, ctx.reg, ctx.log,
                              source="threshold-usage-unit")
    if actual is None or actual < threshold.value:
        raise StepError("usage below the fixed block needs an explicit prorating policy")
    value = evaluate("usage - included", {"usage": actual, "included": threshold.value}, ctx.log,
                     source="threshold-excess")
    reason = "usage above the included block"
    if result == "excess-time":
        value = convert_duration(value, threshold.unit, ctx.query["measure"], ctx.reg, ctx.log,
                                 source="threshold-excess-unit")
    else:
        value = convert_units(cost_over(rate, value, threshold.unit, ctx, source="explicit-excess-charge"),
                              rate.measure, base.measure, ctx.reg, ctx.log, source="threshold-currency")
        reason = "the explicitly priced usage above the included block"
    if value is None:
        raise StepError("the fixed block, excess rate and question need compatible units")
    if result == "total":
        value = evaluate("fixed + excess", {"fixed": base.value, "excess": value}, ctx.log,
                         source="fixed-block-plus-excess")
        reason = "fixed block plus the explicitly priced usage above its threshold"
    period = {(usage.provenance.sentence, usage.marker)}
    facts = [base, usage, rate, threshold, *(
        fact for fact in ctx.store.facts if getattr(fact, "verb", None) == usage.container
        and covered_temporal_annotation(fact, ctx.premises, actor.head, period))]
    if not closed_evidence(ctx, facts, [(rate, rate_operands(rate)),
                                        *((fact, [fact.value]) for fact in (base, usage, threshold))]):
        raise StepError("every amount, rate, threshold and period condition must be accounted for")
    ctx.log.consumed_earnings_account_keys.add(rate.key())
    ctx.log.consumed_rate_structure_keys.add(threshold.key())
    return finish_batch_answer(ctx, facts, value, reason)
