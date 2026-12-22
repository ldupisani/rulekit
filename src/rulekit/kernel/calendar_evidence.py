"""Read complete calendar assertions. The story origin is independent of event time."""
from __future__ import annotations

from calendar import isleap
from dataclasses import dataclass, replace
from datetime import date, timedelta
from functools import lru_cache


@dataclass(frozen=True)
class CalendarAssertion:
    split: int
    weekday: int | None = None
    year: int | None = None
    month: int | None = None
    day: int | None = None


def absolute_date(unit):
    if unit.features.get("value_kind") == "date":
        try:
            return date.fromisoformat(unit.features["components"])
        except (ValueError, TypeError, KeyError):
            return None


def named_month(unit, reg):
    """A month, optionally labelled by day or four-digit year."""
    words = unit.words
    if len(words) not in (1, 2) or unit.sense() not in ("noun", "name"):
        return None
    month = reg.month_numbers.get(words[0].surface.casefold())
    if month is None:
        return None
    if len(words) == 1:
        return month, None, None
    label = words[1].surface
    if not label.isdecimal() or not int(label):
        return None
    if len(label) == 4:
        return month, None, int(label)
    if len(label) <= 2:
        try:
            date(2000, month, int(label))  # validate against a leap year, without assigning one
        except ValueError:
            return None
        return month, int(label), None


def calendar_statement(units, reg):
    """Type both operands and check tense before allowing the rule to bind them."""
    if len(units) < 4 or len(units) > 9 or units[-1].sense() != "punct":
        return None
    def has(i, category):
        return reg.unit_in_category(units[i], category)

    if has(0, "day_deictic_marker"):
        shift = reg.temporal_offsets.get(units[0].features["fold"])
        if shift is None:
            return None
        split = 1
    elif has(0, "current_time_determiner") and (has(1, "calendar_month_unit") or has(1, "calendar_year_unit")):
        if len(units[1].words) != 1 or units[1].features.get("number") != "singular":
            return None
        split, shift = 2, 0
    else:
        return None
    if not has(split, "singular_copula") or not has(split, "past_copula" if shift < 0 else "present_copula"):
        return None
    tail = units[split + 1:-1]
    if len(tail) == 1:
        point = tail[0]
        if split == 2 and has(1, "calendar_year_unit"):
            if point.surface.isdecimal() and len(point.surface) == 4 and int(point.surface):
                return CalendarAssertion(split, year=int(point.surface))
            return None
        if month := named_month(point, reg):
            m, d, y = month
            if not shift and (split == 1 or d is None):
                return CalendarAssertion(split, month=m, day=d, year=y)
        if split != 1:
            return None
        if has(-2, "named_weekday") and len(point.words) == 1:
            index = reg.attribute_value(point.features["fold"], "weekday_index")
            if index is not None:
                return CalendarAssertion(split, weekday=(int(index) - int(shift)) % 7)
        if stamp := absolute_date(point):
            try:
                stamp -= timedelta(days=int(shift))
            except OverflowError:
                return None
            return CalendarAssertion(split, stamp.weekday(), stamp.year, stamp.month, stamp.day)
    if (split == 1 and not shift and len(tail) == 5 and has(2, "definite_article")
            and has(3, "calendar_day_unit") and len(tail[1].words) == 2
            and has(4, "partitive") and has(5, "definite_article") and len(tail[4].words) == 1
            and all(tail[i].features.get("number") == "singular" for i in (1, 4))):
        ordinal = reg.attribute_value(tail[1].features.get("qualifier", ""), "ordinal_index")
        if ordinal and has(6, "calendar_month_unit") and 1 <= ordinal <= 31:
            return CalendarAssertion(split, day=int(ordinal))
        if ordinal == 1 and has(6, "calendar_year_unit"):
            return CalendarAssertion(split, month=1, day=1)


def add_assertion(frame, assertion, sentence):
    parts = dict(weekday=frame.weekday, year=frame.year, month=frame.month, day=frame.day)
    conflicts = set(frame.conflicts)
    for key, old in parts.items():
        value = getattr(assertion, key)
        if value is not None:
            if old is not None and old != value:
                conflicts.add(key)
            parts[key] = value
    stamp = frame.reference_date
    if parts["month"] and parts["day"]:
        try:
            valid = date(parts["year"] or 2000, parts["month"], parts["day"])
            if parts["year"]:
                stamp = valid
                if parts["weekday"] not in (None, stamp.weekday()):
                    conflicts.add("weekday")
                parts["weekday"] = stamp.weekday()
        except ValueError:
            conflicts.update(("month", "day", "year"))
    if conflicts:
        if stamp and conflicts.intersection(("year", "month", "day")):
            conflicts.add("weekday")
        stamp = None
        for key in conflicts:
            parts[key] = None
    return replace(frame, **parts, reference_date=stamp, conflict=bool(conflicts),
                   conflicts=tuple(sorted(conflicts)),
                   sentences=(*frame.sentences, sentence))


@lru_cache(maxsize=128)
def representative_dates(month, day, year, weekday):
    """A Gregorian cycle covers all leap and weekday alignments for a partial date."""
    dates = {}
    for y in ([year] if year else range(2000, 2400)):
        for m in ([month] if month else range(1, 13)):
            try:
                stamp = date(y, m, day)
            except ValueError:
                continue
            if weekday is None or stamp.weekday() == weekday:
                # The current and neighbouring years determine all short
                # relative-day calculations around a month/year boundary.
                key = (m, stamp.weekday(), *(isleap(y+i) for i in (-1, 0, 1)))
                dates.setdefault(key, stamp)
    return tuple(dates.values())
