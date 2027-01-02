"""Relative reporting scopes, distinct from elapsed work and rate cadence."""

from dataclasses import dataclass
from math import isfinite

from .dimensions import conversion_factor


@dataclass(frozen=True)
class ReportingPeriod:
    unit: str
    offset: float

    def precedes(self, other, reg=None):
        if self.unit == other.unit:
            return self.offset < other.offset
        # A previous calendar week/month/year ends before today. A previous
        # hour may still belong to today. Neither implies a rolling duration.
        return bool(reg and self.offset < 0 and other.offset == 0
                    and other.unit == calendar_day(reg)
                    and reg.word_in_category(self.unit, "calendar_span_unit"))


def calendar_day(reg):
    days = {reg.plural_to_singular.get(word, word)
            for word in reg.cat_members_deep("calendar_day_unit")}
    return next(iter(days)) if len(days) == 1 else None


def duration_fits(value, unit, period, reg):
    """Reject impossible containment without using a calendar bound as a rate."""
    if not isfinite(value) or value < 0:
        return False
    if reg.word_in_category(period, "reporting_time_marker"):
        period = calendar_day(reg)
        if not period:
            return False
    source = reg.attribute_value(unit, "calendar_months")
    target = reg.attribute_value(period, "calendar_months")
    if source and target:
        return value * source <= target
    budget = conversion_factor(reg, period, unit, category="duration_measure")
    if budget is None:
        day = calendar_day(reg)
        upper = reg.attribute_value(period, "maximum_days")
        lower = reg.attribute_value(unit, "minimum_days")
        if day and upper:
            scale = conversion_factor(reg, day, unit, category="duration_measure")
            if scale is not None:
                budget = upper * scale
        elif day and lower:
            scale = conversion_factor(reg, period, day, category="duration_measure")
            if scale is not None:
                budget = scale / lower
    # Unknown conversion supplies neither a contradiction nor an elapsed amount.
    return budget is None or value <= budget + 1e-9


def compatible_period_modifier(modifier, head, reg):
    """Only pack-licensed bare modifiers can locate a unit at the speech origin."""
    route = "deictic_relative_period_attribute"
    return (not reg.word_in_category(modifier, route)
            or not reg.word_in_category(head, "reporting_period_unit")
            or reg.attribute_applies_to(modifier, head, routes=(route,)))


def reporting_period(reference, reg):
    """Normalize a declared deictic marker or a qualified singular period.

    Bare unit references are supplied only by grammar with an explicit
    current-period determiner. Owners, labels and compounded restrictions
    cannot silently become reporting scope.
    """
    if (
        reference is None
        or not reference.resolved
        or reference.owner
        or reference.label
        or len(reference.qualifiers) > 1
    ):
        return None
    head = reg.plural_to_singular.get(reference.head, reference.head)
    if reg.word_in_category(head, "reporting_time_marker"):
        day = calendar_day(reg)
        offset = reg.temporal_offsets.get(head)
        if reference.qualifiers or day is None or offset is None:
            return None
        return ReportingPeriod(day, offset)
    if not reg.word_in_category(head, "reporting_period_unit"):
        return None
    offset = 0
    if reference.qualifiers:
        (qualifier,) = reference.qualifiers
        if (not reg.word_in_category(qualifier, "relative_period_attribute")
                or not compatible_period_modifier(qualifier, head, reg)):
            return None
        offset = reg.attribute_value(qualifier, "relative_period_offset")
    if offset is None or not isfinite(offset) or not float(offset).is_integer():
        return None
    return ReportingPeriod(head, offset)


def period_annotation(reference):
    """Render preserved source qualifiers for existing temporal metadata."""
    return " ".join((*reference.qualifiers, reference.head))


def continuation_assumption(row):
    from .answer import AnswerAssumption

    return AnswerAssumption(
        "additional-activity-duration",
        "Treat the continuation as additional time spent on the activity.",
        (row.provenance.sentence,),
    )
