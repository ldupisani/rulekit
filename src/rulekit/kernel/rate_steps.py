"""Single rate steps which any composition can chain.

Each step reads typed evidence, performs one conversion and names the facts
and source numbers it used. A step never inspects unrelated evidence. The
caller joins the steps and closes the account, so an unused fact, number or
clause still prevents a commitment.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from math import isfinite

from .model import BatchEvidence, EarningRate, Fact, Goal, Rate, ServiceScope
from .rate_calculation import apply_rate, convert_duration


class StepError(ValueError):
    """The text does not establish this step. The message is a decline reason."""


@dataclass(frozen=True)
class Step:
    """One derived amount with the evidence that licensed it."""

    value: float
    unit: str
    facts: tuple[Fact, ...] = ()
    # (sentence, stated number) for every source mention consumed here
    mentions: tuple[tuple[int, float], ...] = ()
    assumptions: tuple = field(default=())


def stated_numbers(steps):
    """Merge the source numbers used by a chain for the document audit."""
    expected = defaultdict(Counter)
    for step in steps:
        for sentence, value in step.mentions:
            expected[sentence][value] += 1
    return expected


def only(rows, reason):
    """Definitive or decline: a step cannot choose between two sources."""
    rows = list(rows)
    if len(rows) != 1:
        raise StepError(reason)
    return rows[0]


def positive(value, reason):
    if value is None or not isfinite(value) or value <= 0:
        raise StepError(reason)
    return value


def rate_mentions(rate):
    numbers = ((rate.numerator, rate.denominator) if rate.denominator is not None
               else (rate.value,))
    return tuple((rate.provenance.sentence, number) for number in numbers)


def one_period(rate, log, *, source):
    """'36 lawns in 9 months' restated for one of its own periods."""
    return apply_rate(rate, 1, log, source=source)


def purpose_of(ctx, rate, target, qualifier=None):
    """The one spending purpose stated by this rate's own clause.

    A recurring cost for supplies says nothing about food, and a second
    purpose cannot be merged into the first.
    """
    purpose = only((row for row in ctx.store.by_kind(BatchEvidence) if row.kind == "expense-purpose"),
                   "the recurring cost needs one stated purpose")
    if (purpose.entity != rate.entity or purpose.provenance.sentence != rate.provenance.sentence
            or purpose.measure != target or qualifier and qualifier != purpose.attribute
            or purpose.container and purpose.container != rate.entity):
        raise StepError("the recurring cost has a different purpose")
    return purpose


def cost_over(rate, count, unit, ctx, *, source):
    """A recurring cost accumulated over an explicit extent of time."""
    periods = convert_duration(count, unit, rate.per, ctx.reg, ctx.log, source=source + "-periods")
    if periods is None:
        raise StepError("the cost period and its extent need compatible units")
    return apply_rate(rate, periods, ctx.log, source=source)


def goal_amount(ctx, who):
    """A stated target for money to be gathered, never money already held."""
    goal = only(ctx.store.by_kind(Goal), "one stated money goal is required")
    event = goal.provenance.attribution
    action = event.predicate if event else goal.verb
    gathers = ("wage_verb", "purpose_resource_goal_activity", "direct_quantity_goal_predicate")
    if (goal.entity != who or goal.provenance.assumption
            or not ctx.reg.word_in_category(goal.measure, "currency_measure")
            or not any(ctx.reg.word_in_category(action, category) for category in gathers)):
        raise StepError("the goal must be money this participant intends to gather")
    return Step(positive(goal.value, "the goal must be a positive amount"), goal.measure, (goal,),
                ((goal.provenance.sentence, goal.value),))


def income_per_unit(ctx, who, item="", verb=""):
    """The money one unit of work brings in, whichever tariff form states it.

    "$5 for each" leaves its unit to the activities offered before it. An
    explicit unit must be the requested one.
    """
    from .rate_query import unsupported_rate_modality

    def brings_money(row):
        return isinstance(row, EarningRate) or any(
            ctx.reg.word_in_category(row.verb, category) for category in ("service_tariff_verb", "wage_verb"))

    tariff = only((row for kind in (EarningRate, Rate) for row in ctx.store.by_kind(kind) if brings_money(row)),
                  "one uniform price per unit of work is required")
    offered = tuple(ctx.store.by_kind(ServiceScope))
    if tariff.entity != who or not ctx.reg.word_in_category(tariff.measure, "currency_measure"):
        raise StepError("the same participant must be paid for the work")
    positive(tariff.value, "the price per unit of work must be positive")
    if isinstance(tariff, Rate) and (error := unsupported_rate_modality(ctx, tariff)):
        raise StepError(error)
    if getattr(tariff, "basis", "") == "uniform-service":
        if (item or not offered or any(task.provenance.sentence >= tariff.provenance.sentence for task in offered)):
            raise StepError("a price for each needs the activities it covers")
    elif item and tariff.per != item or getattr(tariff, "basis", "") == "service" and verb and tariff.verb != verb:
        raise StepError("the price must cover the requested unit of work")
    elif not item and {task.item for task in offered} != {tariff.per}:
        raise StepError("the price must cover every offered activity")
    if any(task.entity not in ("", who) for task in offered) or len({t.verb for t in offered}) != len(offered):
        raise StepError("the offered activities must belong to one participant")
    return tariff, offered


def units_for(amount, tariff, ctx, *, source):
    """How many paid units reach an amount in the tariff's own currency."""
    if amount.unit != tariff.measure:
        raise StepError("the amount and the price need the same currency")
    return apply_rate(tariff, amount.value, ctx.log, source=source, inverse=True)
