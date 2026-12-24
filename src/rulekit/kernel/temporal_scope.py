"""Time evidence attached to a single occurrence. No implicit system calendar."""
from __future__ import annotations

from calendar import monthrange
from dataclasses import asdict, dataclass, field, replace
from datetime import date, timedelta
from enum import StrEnum

from .calendar_evidence import absolute_date, named_month, representative_dates
from .calendar_choices import CalendarContext, reference_choice

from .reference_identity import reference_from_unit
from .reporting_periods import ReportingPeriod, calendar_day, period_annotation, reporting_period


@dataclass(frozen=True)
class CalendarFrame:
    """A supplied date or weekday can locate a day within an ISO calendar week."""

    weekday: int | None = None
    reference_date: date | None = None
    sentences: tuple[int, ...] = ()
    conflict: bool = False
    conflicts: tuple[str, ...] = ()
    month: int | None = None
    day: int | None = None
    year: int | None = None
    after_first_day: bool = False
    after_first_month: bool = False
    previous_hour_day: int | None = None
    weekdays: tuple[int, ...] = tuple(range(7))
    context: CalendarContext | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class TemporalScope:
    """Keep the wording for recall, and the coordinate separately for reasoning."""

    label: str
    period: ReportingPeriod | None = None
    part: str = ""
    weekday: str = ""
    relative: str = ""
    antecedent: str = ""
    origin: str = "discourse"
    stamp: str = ""
    named: int | None = None
    year: int | None = None
    month_day: int | None = None
    group: str = ""
    relative_unit: str = ""
    shift: int | None = None
    relative_weekday: bool = False

    def to_dict(self):
        return {k: v for k, v in asdict(self).items() if v is not None and v != ""}

    @property
    def unresolved(self):
        return bool(self.relative and not self.antecedent)

    def day_offset(self, reg, frame):
        if self.stamp and frame.reference_date:
            return (date.fromisoformat(self.stamp) - frame.reference_date).days
        if self.period and self.period.unit == calendar_day(reg):
            return int(self.period.offset)
        if (self.weekday and self.period and frame.weekday is not None
                and reg.word_in_category(self.period.unit, "calendar_week_unit")):
            index = reg.attribute_value(self.weekday, "weekday_index")
            if index is not None:
                return 7 * int(self.period.offset) + int(index) - frame.weekday
        return None


def period_scope(reference, reg):
    period = reporting_period(reference, reg)
    if period:
        return TemporalScope(period_annotation(reference), period)


def calendar_unit(reg, category):
    units = {reg.plural_to_singular.get(w, w) for w in reg.cat_members_deep(category)}
    return next(iter(units)) if len(units) == 1 else None


def marker_scope(marker, reg):
    """Only a declared day marker can supply a relative day offset."""
    if not marker:
        return None
    if reg.word_in_category(marker, "day_deictic_marker"):
        unit, offset = calendar_day(reg), reg.temporal_offsets.get(marker)
        if unit and offset is not None:
            return TemporalScope(marker, ReportingPeriod(unit, offset))
    if reg.word_in_category(marker, "part_of_day"):
        return TemporalScope(marker, part=marker)
    if reg.word_in_category(marker, "named_weekday"):
        return TemporalScope(marker, weekday=marker)
    if reg.word_in_category(marker, "named_month") and marker in reg.month_numbers:
        return TemporalScope(marker, named=reg.month_numbers[marker])
    return TemporalScope(marker)


class Relation(StrEnum):
    SAME = "equivalent"
    WITHIN = "within"
    CONTAINS = "contains"
    BEFORE = "before"
    AFTER = "after"
    DISJOINT = "disjoint"
    OVERLAP = "possible-overlap"
    UNKNOWN = "unknown"

    @property
    def excludes(self):
        return self in (self.BEFORE, self.AFTER, self.DISJOINT)

    @property
    def entails(self):
        return self in (self.SAME, self.WITHIN)


def _bounds(scope, reg, frame):
    """Closed day bounds relative to the discourse date, only where knowable."""
    if (day := scope.day_offset(reg, frame)) is not None:
        return day, day
    period = scope.period
    if not period:
        return None
    offset = int(period.offset)
    if reg.word_in_category(period.unit, "calendar_week_unit") and frame.weekday is not None:
        start = 7 * offset - frame.weekday
        if scope.group:
            return (start + int(reg.attribute_value(scope.group, "weekday_start")),
                    start + int(reg.attribute_value(scope.group, "weekday_end")))
        return start, start + 6
    ref = frame.reference_date
    if ref and (months := reg.attribute_value(period.unit, "calendar_months")):
        size = int(months)
        index = (ref.year * 12 + ref.month - 1) // size * size + size * offset
        def boundary(i):
            year, month = divmod(i, 12)
            return (date(year, month + 1, 1) - ref).days
        if 1 <= index // 12 and (index + size) // 12 <= 9999:
            return boundary(index), boundary(index + size) - 1
    return None


def _interval_relation(x, y):
    if x[1] < y[0]:
        return Relation.BEFORE
    if x[0] > y[1]:
        return Relation.AFTER
    if x == y:
        return Relation.SAME
    if y[0] <= x[0] and x[1] <= y[1]:
        return Relation.WITHIN
    if x[0] <= y[0] and y[1] <= x[1]:
        return Relation.CONTAINS
    return Relation.OVERLAP


def consensus(relations):
    """Return only what all admissible origins prove, never a majority vote."""
    possible = set(relations)
    if not possible:
        return Relation.UNKNOWN
    if len(possible) == 1:
        return possible.pop()
    if all(r.entails for r in possible):
        return Relation.WITHIN
    if possible <= {Relation.SAME, Relation.CONTAINS}:
        return Relation.CONTAINS
    if all(r.excludes for r in possible):
        return Relation.DISJOINT
    return Relation.OVERLAP


def _month_bounds(period, size, origin):
    start = origin // size * size + size * int(period.offset)
    return start, start + size - 1


def _period_relation(left, right, reg, frame):
    a, b = left.period, right.period
    if not a or not b:
        if not a and not b:
            return Relation.SAME
        return Relation.WITHIN if a else Relation.CONTAINS
    if a == b and not left.group and not right.group:
        return Relation.SAME
    x, y = _bounds(left, reg, frame), _bounds(right, reg, frame)
    if x and y:
        return _interval_relation(x, y)
    months = [reg.attribute_value(p.unit, "calendar_months") for p in (a, b)]
    if all(months):
        origins = (frame.month - 1,) if frame.month else range(int(frame.after_first_month), 12)
        return consensus(_interval_relation(_month_bounds(a, int(months[0]), i),
                                            _month_bounds(b, int(months[1]), i))
                         for i in origins)
    for small, big, direct in ((a, b, True), (b, a, False)):
        if (small.offset == -1 and small.unit == calendar_day(reg) and frame.after_first_day
                and reg.attribute_value(big.unit, "calendar_months")):
            if big.offset == 0:
                return Relation.WITHIN if direct else Relation.CONTAINS
            before = big.offset > 0
            return Relation.BEFORE if before == direct else Relation.AFTER
        if (small.offset == -1 and frame.previous_hour_day is not None
                and reg.word_in_category(small.unit, "clock_hour_unit") and big.unit == calendar_day(reg)):
            if big.offset == frame.previous_hour_day:
                return Relation.WITHIN if direct else Relation.CONTAINS
            return Relation.BEFORE if (frame.previous_hour_day < big.offset) == direct else Relation.AFTER
    if a.offset == b.offset == 0:
        # A current calendar day lies in the current week, month and year,
        # even in the absence of an absolute date.
        if a.unit == calendar_day(reg) and reg.word_in_category(b.unit, "calendar_span_unit"):
            return Relation.WITHIN
        if b.unit == calendar_day(reg) and reg.word_in_category(a.unit, "calendar_span_unit"):
            return Relation.CONTAINS
    if a.precedes(b, reg):
        return Relation.BEFORE
    if b.precedes(a, reg):
        return Relation.AFTER
    return Relation.OVERLAP


def _calendar_relation(a, b, reg, frame):
    """Use absolute dates as coordinates only within the supplied story frame."""
    if (not frame.reference_date and frame.day and frame.month
            and not any(s.year or s.stamp for s in (a, b))):
        # A representative year can locate a day in an unnamed year only.
        return consensus(_calendar_relation(a, b, reg, replace(frame, reference_date=d, weekday=d.weekday()))
                         for d in representative_dates(frame.month, frame.day, frame.year, frame.weekday)
                         if d.weekday() in frame.weekdays)

    def bounds(s):
        if s.stamp:
            ordinal = date.fromisoformat(s.stamp).toordinal()
            return ordinal, ordinal
        if s.year:
            month = s.named or 12
            return (date(s.year, s.named or 1, 1).toordinal(),
                    date(s.year, month, monthrange(s.year, month)[1]).toordinal())
        if frame.reference_date and (period := _bounds(s, reg, frame)):
            return tuple(frame.reference_date.toordinal() + i for i in period)

    x, y = bounds(a), bounds(b)
    if x and y:
        relation = _interval_relation(x, y)
        if not relation.excludes and (a.part or b.part):
            if a.part and not b.part:
                return Relation.WITHIN if relation.entails else Relation.OVERLAP
            if a.part != b.part:
                return Relation.OVERLAP
        return relation
    if a.named and b.named and a.named != b.named:
        return Relation.DISJOINT
    if a.named and b.named and not x and not y:
        if a.month_day == b.month_day:
            return Relation.SAME
        if a.month_day and b.month_day:
            return Relation.DISJOINT
        return Relation.WITHIN if a.month_day else Relation.CONTAINS
    for interval, selector, direct in ((x, b, True), (y, a, False)):
        if not interval or interval[0] < 1 or interval[1] > date.max.toordinal():
            continue
        start, end = (date.fromordinal(i) for i in interval)
        if selector.named and start.month == end.month and start.year == end.year:
            if selector.named != start.month:
                return Relation.DISJOINT
            if selector.month_day:
                if start != end:
                    return Relation.OVERLAP
                if selector.month_day != start.day:
                    return Relation.DISJOINT
            return Relation.WITHIN if direct else Relation.CONTAINS
        if selector.weekday and not selector.period and start == end and not selector.part:
            if reg.attribute_value(selector.weekday, "weekday_index") != start.weekday():
                return Relation.DISJOINT
            return Relation.WITHIN if direct else Relation.CONTAINS
    # A known year can locate this month in that year without supplying a
    # day. A known month can likewise locate the previous month by name.
    for scope, selector, direct in ((a, b, True), (b, a, False)):
        if not scope.period or selector.stamp or selector.month_day:
            continue
        size = reg.attribute_value(scope.period.unit, "calendar_months")
        current_day = scope.period.unit == calendar_day(reg) and scope.period.offset == 0
        if not size and not current_day:
            continue
        if selector.year and not frame.year:
            continue
        def compare(month):
            origin = (frame.year or 0) * 12 + month
            span = _month_bounds(scope.period, int(size or 1), origin)
            if selector.year:
                year = selector.year * 12
                start = year + (selector.named or 1) - 1
                target = (start, start if selector.named else year + 11)
                rel = _interval_relation(span, target) if direct else _interval_relation(target, span)
                if rel == Relation.SAME and (current_day or scope.part):
                    return Relation.WITHIN if direct else Relation.CONTAINS
                return rel
            if selector.named and span[0] == span[1]:
                if span[0] % 12 + 1 != selector.named:
                    return Relation.DISJOINT
                return Relation.WITHIN if direct else Relation.CONTAINS
            return Relation.UNKNOWN

        origins = (frame.month - 1,) if frame.month else range(int(frame.after_first_month), 12)
        return consensus(compare(month) for month in origins)
    return Relation.UNKNOWN


def _weekday_reading(a, b, reg, frame, sentence):
    question = b.relative_weekday
    ref = b if question else a
    context = frame.context
    choice = reference_choice(context, ref.weekday, sentence, question=question) if context else None
    week = calendar_unit(reg, "calendar_week_unit")
    index = reg.attribute_value(ref.weekday, "weekday_index")
    if not week or index is None:
        return Relation.UNKNOWN
    def evaluate(mode):
        results = []
        for i in frame.weekdays if frame.weekday is None else (frame.weekday,):
            offset = 0 if mode == "recent" and index < i else -1
            candidate = replace(ref, relative_weekday=False, period=ReportingPeriod(week, offset))
            left, right = (a, candidate) if question else (candidate, b)
            results.append(relate(left, right, reg, replace(frame, weekday=i, context=None)))
        return consensus(results)

    if choice and choice.selected in choice.options:
        return evaluate(choice.selected)
    modes = (evaluate("prior-week"), evaluate("recent"))
    if choice and len({(m.entails, m.excludes) for m in modes}) > 1:
        context.offer(choice, question)
    return consensus(modes)


def relate(observed, requested, reg, frame=CalendarFrame(), *, sentence=None, event=None):
    """Compare an observation to a restriction. Containment is directional."""
    result = _relate(observed, requested, reg, frame, sentence)
    if frame.context and frame.context.query and sentence is not None and requested:
        entry = dict(sentence=sentence, event=event, observed=observed.label if observed else None,
                     requested=requested.label, relation=result.value,
                     decision="included" if result.entails else "excluded" if result.excludes else "unresolved")
        if entry not in frame.context.evidence:
            frame.context.evidence.append(entry)
    return result


def _relate(observed, requested, reg, frame, sentence):
    if not observed or not requested or observed.unresolved or requested.unresolved:
        return Relation.UNKNOWN
    if frame.conflict and "weekday" in frame.conflicts and frame.day and frame.month:
        # Do not reconstruct a disputed weekday from the other coordinates.
        # Month and day can still establish a month boundary independently.
        frame = replace(frame, year=None)
    if observed.relative_weekday or requested.relative_weekday:
        return _weekday_reading(observed, requested, reg, frame, sentence or 0)
    if (frame.context and sentence is not None and (observed.named or observed.weekday)
            and not (observed.year or observed.month_day or observed.period)):
        word = observed.weekday or observed.label.split()[-1]
        binding = frame.context.references.get((sentence, word))
        if binding:
            anchor, value = binding
            if value == "same":
                observed = replace(anchor, part=observed.part, origin="confirmed")
            elif value == "another" and relate(requested, anchor, reg, replace(frame, context=None)).entails:
                return Relation.DISJOINT
    if any(s.stamp or s.named or s.year for s in (observed, requested)):
        return _calendar_relation(observed, requested, reg, frame)
    if not all(s.period or s.part or s.weekday for s in (observed, requested)):
        return Relation.SAME if observed == requested else Relation.UNKNOWN
    # Vary the shared origin once per interpretation. Week-relative
    # coordinates of both occurrences move together.
    scopes = (observed, requested)
    if frame.day and not frame.reference_date:
        return consensus(_at_origin(observed, requested, reg, replace(frame, reference_date=d, weekday=d.weekday()))
                         for d in representative_dates(frame.month, frame.day, frame.year, frame.weekday)
                         if d.weekday() in frame.weekdays)
    if (frame.weekday is None
            and any(s.group or s.period and s.period.unit == calendar_day(reg) for s in scopes)
            and any(s.weekday or (s.period and reg.word_in_category(s.period.unit, "calendar_week_unit"))
                    for s in scopes)):
        return consensus(_at_origin(observed, requested, reg, replace(frame, weekday=i))
                         for i in frame.weekdays)
    return _at_origin(observed, requested, reg, frame)


def _at_origin(observed, requested, reg, frame):
    relation = _period_relation(observed, requested, reg, frame)
    if relation.excludes:
        return relation
    # A known day also supplies its weekday. A weekday by itself never
    # establishes which week the speaker means.
    def weekday(scope):
        if scope.weekday:
            index = reg.attribute_value(scope.weekday, "weekday_index")
            return index if index is not None else scope.weekday
        offset = scope.day_offset(reg, frame)
        if offset is not None and frame.weekday is not None:
            return (frame.weekday + offset) % 7

    same_week = (observed.period is not None and observed.period == requested.period
                 and reg.word_in_category(observed.period.unit, "calendar_week_unit"))
    same_day = (relation == Relation.SAME and (observed.day_offset(reg, frame) is not None
                or (same_week and observed.weekday and observed.weekday == requested.weekday)))
    constraints = {relation}
    for is_part, a, b in ((False, weekday(observed), weekday(requested)),
                          (True, observed.part, requested.part)):
        if a == b:
            continue
        if a not in (None, "") and b not in (None, ""):
            if is_part:
                ranks = [reg.attribute_value(p, "day_part_order") for p in (a, b)]
                if None in ranks or ranks[0] == ranks[1]:
                    return Relation.OVERLAP
                if same_day:
                    return Relation.BEFORE if ranks[0] < ranks[1] else Relation.AFTER
            elif same_week and isinstance(a, (int, float)) and isinstance(b, (int, float)):
                return Relation.BEFORE if a < b else Relation.AFTER
            return Relation.DISJOINT
        constraints.add(Relation.WITHIN if a not in (None, "") else Relation.CONTAINS)
    constraints.discard(Relation.SAME)
    if not constraints:
        return Relation.SAME
    if len(constraints) == 1:
        return constraints.pop()
    return Relation.OVERLAP


def in_scope(observed, requested, reg, frame=CalendarFrame()):
    relation = relate(observed, requested, reg, frame)
    return True if relation.entails else False if relation.excludes else None


# Day plus preposition, article and day part. Longer spans cannot match.
MAX_TEMPORAL_UNITS = 4


def temporal_phrase(units, reg):
    """Read a complete day expression from already analysed units.

    A plain reporting period and a lone prepositional day part have their
    own slots. Keep their determiner and attachment checks in those slots.
    """
    if not units or len(units) > MAX_TEMPORAL_UNITS:
        return None
    n = len(units)

    def has(i, category):
        return reg.unit_in_category(units[i], category)

    def bare(i):
        f = units[i].features
        return not (f.get("reference_qualifiers") or f.get("qualifier") or f.get("owner")
                    or f.get("label") or "value" in f or f.get("number") == "plural")

    def key(i):
        return units[i].features.get("lemma") or units[i].features["fold"]

    def part(i):
        return has(i, "part_of_day") and bare(i)

    label = " ".join(u.surface.casefold() for u in units)
    if n == 2 and has(0, "temporal_on_point_preposition"):
        if stamp := absolute_date(units[1]):
            return TemporalScope(label, stamp=stamp.isoformat(), origin="explicit")
        if (month := named_month(units[1], reg)) and month[1]:
            return TemporalScope(label, named=month[0], month_day=month[1], origin="explicit")
    if n == 2 and has(0, "temporal_in_point_preposition"):
        if (month := named_month(units[1], reg)) and not month[1]:
            return TemporalScope(label, named=month[0], year=month[2], origin="explicit")
        if units[1].surface.isdecimal() and len(units[1].surface) == 4 and int(units[1].surface):
            return TemporalScope(label, year=int(units[1].surface), origin="explicit")
    if has(0, "day_deictic_marker") and units[0].sense() == "time":
        day = marker_scope(key(0), reg)
        if n == 1:
            return day
        if part(-1) and (n == 2 or (n == 4 and has(1, "temporal_in_point_preposition")
                                   and has(2, "definite_article"))):
            return replace(day, label=label, part=key(-1))
    if n == 2 and has(0, "current_time_determiner") and bare(1):
        if part(1) and (unit := calendar_day(reg)):
            return TemporalScope(label, ReportingPeriod(unit, 0), part=key(1))
        if has(1, "calendar_span_unit"):
            return TemporalScope(label, ReportingPeriod(key(1), 0))
    if n <= 2:
        modifier = units[0].features.get("fold", "") if n == 2 else units[0].features.get("qualifier", "")
        if (has(-1, "named_weekday") and len(units[-1].words) == 3 - n
                and reg.word_in_category(modifier, "past_deictic_period_attribute")):
            return TemporalScope(label, weekday=key(-1), relative_weekday=True)
        group = key(-1)
        start = reg.attribute_value(group, "weekday_start")
        end = reg.attribute_value(group, "weekday_end")
        if start is not None and end is not None and 0 <= start <= end < 7:
            week = calendar_unit(reg, "calendar_week_unit")
            modifier = key(0) if n == 2 else units[0].features.get("qualifier", "")
            offset = reg.attribute_value(modifier, "relative_period_offset")
            if n == 2 and has(0, "current_time_determiner"):
                offset = 0
            if week and offset in (0, -1) and len(units[-1].words) == 3 - n:
                return TemporalScope(label, ReportingPeriod(week, int(offset)), group=group)
    if n == 3 and reg.attribute_value(key(1), "anaphoric_day_determiner") and bare(2):
        earlier = has(0, "earlier_time_modifier")
        later = reg.elapsed_time_forms.get(("", "counted", key(0))) == "exact"
        if (earlier or later) and any(has(2, c) for c in (
                "calendar_day_unit", "calendar_week_unit", "calendar_month_unit")):
            return TemporalScope(label, relative="earlier" if earlier else "later", relative_unit=key(2))
    if n == 2 and has(0, "definite_article") and len(units[1].words) == 2:
        modifier = units[1].features.get("qualifier", "")
        delta = reg.attribute_value(modifier, "relative_period_offset")
        # A definite final boundary is ordinal. It does not express a
        # backwards shift from the preceding event.
        if reg.word_in_category(modifier, "past_deictic_period_attribute"):
            return None
        if delta in (-1, 1) and (has(1, "part_of_day") or has(1, "calendar_day_unit")):
            if units[1].features.get("number") == "singular" and "value" not in units[1].features:
                return TemporalScope(label, part=key(1) if has(1, "part_of_day") else "",
                                     relative="day-shift", shift=int(delta))
    if n == 2 and has(0, "calendar_day_unit") and "value" in units[0].features:
        from .elapsed_time import elapsed_time
        span = elapsed_time(units, reg)
        if span and span.precision == "exact" and span.amount and float(span.amount).is_integer():
            return TemporalScope(label, relative="day-shift", shift=int(span.amount))
    if (n == 3 and has(0, "definite_article") and has(1, "following_time_modifier")
            and (part(2) or (has(2, "calendar_day_unit") and bare(2)))):
        return TemporalScope(label, part=key(2) if part(2) else "", relative="following", shift=1)
    if n == 2 and reg.attribute_value(key(0), "anaphoric_day_determiner") and part(1):
        return TemporalScope(label, part=key(1), relative="same-day")
    # A named weekday can modify a day part during nominal condensation.
    if n in (2, 3, 4) and has(-2, "temporal_on_point_preposition"):
        period = None
        if n == 4:
            if not (has(0, "current_time_determiner") and has(1, "calendar_week_unit") and bare(1)):
                return None
            period = ReportingPeriod(key(1), 0)
        if n == 3:
            if not (has(0, "calendar_week_unit") and units[0].features.get("number") == "singular"
                    and reg.word_in_category(units[0].features.get("qualifier", ""),
                                             "past_deictic_period_attribute")):
                return None
            period = reporting_period(reference_from_unit(units[0]), reg)
            if not period:
                return None
        last = units[-1]
        if has(-1, "named_weekday") and bare(-1):
            return TemporalScope(label, period, weekday=key(-1))
        if (has(-1, "part_of_day") and len(last.words) == 2 and "value" not in last.features
                and reg.word_in_category(last.features.get("qualifier", ""), "named_weekday")):
            return TemporalScope(label, period, part=key(-1), weekday=last.features["qualifier"])
    return None


def trailing_time(units, reg):
    """A single counted activity may own one complete trailing calendar phrase."""
    if units and units[-1].sense() == "punct":
        units = units[:-1]
    if (len(units) == 1 and units[0].features.get("qualifier")
            and units[0].features.get("number") == "singular" and "value" not in units[0].features):
        if reg.unit_in_category(units[0], "reporting_period_unit"):
            return period_scope(reference_from_unit(units[0]), reg)
    if units:
        time = temporal_phrase(units, reg)
        if len(units) == 1 and not (time and (time.group or time.relative_weekday)):
            return None
        if time and time.named and not time.year and not time.month_day:
            return replace(time, label=units[-1].features["fold"])
        if time and time.weekday and not time.relative_weekday and not time.part and not time.period:
            # The event-day field names the weekday, without its preposition.
            return replace(time, label=time.weekday)
        return time
    return None


def account_time(reading, units, time):
    """Account only values structurally bound as calendar coordinates."""
    if time and (time.year or time.relative):
        for u in units:
            if u.features.get("value_kind") == "count":
                reading.record("calendar-coordinate", u, {"pattern_consumed": True},
                               f"calendar coordinate in {time.label}")


def bind_relative(scope, candidates, reading, reg, journal=None):
    """Resolve a day relative to a uniquely evidenced occurrence in this discourse."""
    from . import deixis

    if not scope or not scope.unresolved:
        return scope
    origins = []
    for event, time, sentence in candidates:
        origins.append(deixis.Referent(deixis.TIME, event, payload=time, sentence=sentence))
    selected = deixis.resolve(
        origins, deixis.Origo(sentence=reading.sentence_index), deixis.constant,
        dimension=deixis.TIME, journal=journal, source="read/relative-day",
    )
    if not selected or not selected.payload or selected.payload.unresolved:
        return scope
    return relative_to(scope, selected.payload, selected.key, reg, reading.calendar)


def relative_to(scope, source, event, reg, frame):
    """Preserve the originating occurrence even if only its week is known."""
    bound = replace(scope, antecedent=event, origin="anaphor")
    delta = scope.shift or 0
    offset = source.day_offset(reg, frame)
    week = calendar_unit(reg, "calendar_week_unit")
    if scope.relative_unit and scope.relative_unit != calendar_day(reg):
        unit = scope.relative_unit
        if source.period and source.period.unit == unit:
            return replace(bound, period=source.period)
        if offset == 0:
            return replace(bound, period=ReportingPeriod(unit, 0))
        if offset is not None and unit == week and frame.weekday is not None:
            return replace(bound, period=ReportingPeriod(unit, (frame.weekday + offset) // 7))
        if offset is not None and frame.reference_date and reg.word_in_category(unit, "calendar_month_unit"):
            try:
                stamp = frame.reference_date + timedelta(days=offset)
            except OverflowError:
                return scope
            months = (stamp.year - frame.reference_date.year) * 12 + stamp.month - frame.reference_date.month
            return replace(bound, period=ReportingPeriod(unit, months))
        return scope
    if source.weekday and source.period and source.period.unit == week:
        index = reg.attribute_value(source.weekday, "weekday_index")
        if index is None:
            return scope
        jump, weekday = divmod(int(index) + delta, 7)
        names = {reg.plural_to_singular.get(w, w) for w in reg.cat_members_deep("named_weekday")
                 if reg.attribute_value(w, "weekday_index") == weekday}
        if len(names) == 1:
            return replace(bound, period=ReportingPeriod(week, source.period.offset + jump), weekday=names.pop())
    if source.stamp:
        try:
            stamp = date.fromisoformat(source.stamp) + timedelta(days=delta)
        except OverflowError:
            return scope
        return replace(bound, stamp=stamp.isoformat())
    if offset is not None:
        return replace(bound, period=ReportingPeriod(calendar_day(reg), offset + delta))
    return scope


def bind_observations(observations, premises, reading, store, reg, journal):
    """A counted activity may refer to one compatible earlier occurrence."""
    from .event_evidence import quantity_events
    from .model import Quantity

    for i, fact in enumerate(observations):
        time = fact.provenance.temporal
        if not isinstance(fact, Quantity) or not time or not time.unresolved:
            continue
        candidates = []
        for row in quantity_events(premises, store):
            q = row.quantity
            if (not row.event or q.provenance.assumption or q.is_state
                    or q.provenance.sentence >= reading.sentence_index
                    or (q.verb, q.entity_ref, q.measure, q.measure_qualifier, q.provenance.temporal_perspective)
                    != (fact.verb, fact.entity_ref, fact.measure, fact.measure_qualifier,
                        fact.provenance.temporal_perspective)):
                continue
            anchor = q.provenance.temporal
            if not anchor and len(row.moments) == 1:
                anchor = marker_scope(next(iter(row.moments)), reg)
            candidates.append((row.event, anchor, q.provenance.sentence))
        resolved = bind_relative(time, candidates, reading, reg, journal)
        observations[i] = replace(fact, provenance=replace(fact.provenance, temporal=resolved))
