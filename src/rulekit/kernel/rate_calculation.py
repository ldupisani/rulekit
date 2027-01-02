"""Shared rate arithmetic and activity identity, without vocabulary defaults."""

from .dimensions import conversion_factor
from .evaluate import evaluate
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class _Ratio:
    numerator: float
    denominator: float


def apply_ratio(numerator, denominator, amount, log, *, source):
    """Apply an explicit input/output ratio without losing its raw operands.

    The caller validates resource identities, unit conversion, scope and the
    permission to reuse a ratio. This operation supplies only the arithmetic.
    """
    if (not all(isfinite(v) for v in (numerator, denominator, amount))
            or numerator < 0 or denominator <= 0 or amount < 0):
        return None
    return apply_rate(_Ratio(numerator, denominator), amount, log, source=source)


def convert_calendar_duration(value, source_unit, target_unit, reg, log, *, source):
    """Convert counts of calendar units without assigning months a day length."""
    before = reg.attribute_value(source_unit, 'calendar_months')
    after = reg.attribute_value(target_unit, 'calendar_months')
    if before is not None and after is not None:
        return evaluate('value * before / after', dict(value=value, before=before, after=after),
                        log, source=source)
    return convert_duration(value, source_unit, target_unit, reg, log, source=source)


def convert_exact_duration(value, unit, target, reg, log, *, source):
    """Use exact calendar or fixed-duration conversions, including unit chains."""
    result = convert_calendar_duration(value, unit, target, reg, log, source=source)
    if result is not None:
        return result
    factor = conversion_factor(reg, unit, target, category="duration_measure")
    if factor is None:
        return None
    return evaluate(
        "value * factor", dict(value=value, factor=factor), log, source=source
    )


def rate_operands(rate):
    # Scalar per-occurrence costs and frequencies share the same arithmetic
    # protocol; only explicitly compound rates carry raw ratio operands.
    return ((rate.numerator, rate.denominator) if getattr(rate, "numerator", None) is not None
            and getattr(rate, "denominator", None) is not None else (rate.value,))


def apply_rate(rate, amount, log, *, source, inverse=False):
    """Keep source numerator/denominator visible in either direction."""
    if len(rate_operands(rate)) == 2:
        expression = "amount * denominator / numerator" if inverse else "numerator * amount / denominator"
        operands = dict(amount=amount, numerator=rate.numerator, denominator=rate.denominator)
    else:
        expression = "amount / rate" if inverse else "rate * amount"
        operands = dict(amount=amount, rate=rate.value)
    return evaluate(expression, operands, log, source=source)


def convert_units(value, unit, target, reg, log, *, source, allow_cadence=False, record=True):
    if unit == target:
        return value
    factor = reg.conversions.get((unit, target))
    if factor is None and allow_cadence:
        factor = reg.cadence_conversions.get((unit, target))
    if factor is None:
        return None
    return evaluate("value * factor", dict(value=value, factor=factor),
                    log if record else None, source=source)


def convert_duration(value, unit, target, reg, log, *, source, allow_cadence=False, record=True):
    return convert_units(value, unit, target, reg, log, source=source,
                         allow_cadence=allow_cadence, record=record)


def activity_scope_matches(scope, rate, participant, activity):
    return (scope.participant == rate.entity == participant
            and scope.verb == rate.verb and scope.activity == activity)


def duration_with_cadence(value: float, src_unit: str, dst_unit: str, reg, log, *, source: str) -> float | None:
    """Convert durations via exact graph first, falling back to cadence conversions."""
    if src_unit == dst_unit:
        return value
    res = convert_exact_duration(value, src_unit, dst_unit, reg, log, source=source)
    if res is not None:
        return res
    return convert_duration(value, src_unit, dst_unit, reg, log, source=source, allow_cadence=True)


def complete_activity_schedule(ctx, rates, durations=()):
    """Account for every original operand, including competing cadence mentions."""
    from .composition_evidence import closed_evidence
    from .predicate_compatibility import predicates_compatible

    rows = [*durations, *rates]
    operands = [(r, rate_operands(r)) for r in rates]
    operands += [(r, [r.value, r.fraction]) for r in durations]
    return bool(rows and ctx.query.get('verb') and
                closed_evidence(ctx, rows, operands, additional_kinds=('attributive_count',))
                and all(r.entity == ctx.query['entity'] and predicates_compatible(
                    r.verb, ctx.query['verb'], r.measure, ctx.reg) for r in rows))


def cadence_fits(rate, reg):
    maximum = reg.conversions.get((rate.per, rate.measure))
    return (rate.value > 0 and float(rate.value).is_integer()
            and (maximum is None or rate.value <= maximum))
