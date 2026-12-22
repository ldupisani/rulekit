"""Time evidence attached to a single occurrence. No implicit system calendar."""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import date
from enum import StrEnum

from .reference_identity import reference_from_unit
from .reporting_periods import ReportingPeriod, calendar_day, period_annotation, reporting_period


@dataclass(frozen=True)
class CalendarFrame:
    """A supplied date or weekday can locate a day within an ISO calendar week."""

    weekday: int | None = None
    reference_date: date | None = None
    sentences: tuple[int, ...] = ()
    conflict: bool = False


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

    def to_dict(self):
        return {k: v for k, v in asdict(self).items() if v is not None and v != ""}

    @property
    def unresolved(self):
        return bool(self.relative and not self.antecedent)

    def day_offset(self, reg, frame):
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


def _period_relation(left, right, reg, frame):
    a, b = left.period, right.period
    if not a or not b:
        if not a and not b:
            return Relation.SAME
        return Relation.WITHIN if a else Relation.CONTAINS
    if a == b:
        return Relation.SAME
    x, y = _bounds(left, reg, frame), _bounds(right, reg, frame)
    if x and y:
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


def relate(observed, requested, reg, frame=CalendarFrame()):
    """Compare an observation to a restriction. Containment is directional."""
    if not observed or not requested or observed.unresolved or requested.unresolved or frame.conflict:
        return Relation.UNKNOWN
    if not all(s.period or s.part or s.weekday for s in (observed, requested)):
        return Relation.SAME if observed == requested else Relation.UNKNOWN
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
    if n == 3 and has(0, "earlier_time_modifier") and reg.attribute_value(key(1), "anaphoric_day_determiner"):
        if has(2, "calendar_day_unit") and bare(2):
            return TemporalScope(label, relative="earlier")
    if (n == 3 and has(0, "definite_article") and has(1, "following_time_modifier")
            and part(2)):
        return TemporalScope(label, part=key(2), relative="following")
    if n == 2 and reg.attribute_value(key(0), "anaphoric_day_determiner") and part(1):
        return TemporalScope(label, part=key(1), relative="same-day")
    # A named weekday can modify a day part during nominal condensation.
    if n in (2, 3) and has(-2, "temporal_on_point_preposition"):
        period = None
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


def calendar_assertion(frame, reading, results, reg):
    """Accept only a complete, asserted calendar predication. Never consult the clock."""
    from .models.logic import Predication

    if reading.assumption:
        return frame
    for result in results:
        for fact in result.facts:
            if (not isinstance(fact, Predication) or not fact.polarity or not fact.dobj
                    or not reg.word_in_category(fact.subject, "current_day_marker")
                    or not reg.word_in_category(fact.dobj, "named_weekday")
                    or not all(u.uid in result.match.consumed for u in reading.units if u.sense() != "punct")
                    or not any(u.sense() == "verb" and reg.unit_in_category(u, "present_copula")
                               for u in reading.units)):
                continue
            weekday = reg.attribute_value(fact.dobj, "weekday_index")
            if weekday is not None:
                return replace(frame, weekday=int(weekday), sentences=(*frame.sentences, reading.sentence_index),
                               conflict=frame.conflict or frame.weekday not in (None, weekday))
    return frame


def trailing_time(units, reg):
    """A single counted activity may own one complete trailing calendar phrase."""
    if units and units[-1].sense() == "punct":
        units = units[:-1]
    if (len(units) == 1 and units[0].features.get("qualifier")
            and units[0].features.get("number") == "singular" and "value" not in units[0].features):
        if reg.unit_in_category(units[0], "reporting_period_unit"):
            return period_scope(reference_from_unit(units[0]), reg)
    if len(units) >= 2:
        time = temporal_phrase(units, reg)
        if time and time.weekday and not time.part and not time.period:
            # The event-day field names the weekday, without its preposition.
            return replace(time, label=time.weekday)
        return time
    return None


def bind_relative(scope, candidates, reading, reg, journal=None):
    """Resolve a day relative to a uniquely evidenced occurrence in this discourse."""
    from . import deixis

    if not scope or not scope.unresolved:
        return scope
    origins = []
    for event, time, sentence in candidates:
        offset = time.day_offset(reg, reading.calendar) if time and not time.unresolved else None
        origins.append(deixis.Referent(deixis.TIME, event, payload=offset, sentence=sentence))
    selected = deixis.resolve(
        origins, deixis.Origo(sentence=reading.sentence_index), deixis.constant,
        dimension=deixis.TIME, journal=journal, source="read/relative-day",
    )
    if not selected or selected.payload is None or reading.calendar.conflict:
        return scope
    day = selected.payload + int(scope.relative == "following")
    return replace(scope, period=ReportingPeriod(calendar_day(reg), day),
                   antecedent=selected.key, origin="anaphor")
