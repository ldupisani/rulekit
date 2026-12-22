"""Discourse calendar choices and occurrence-local calendar interpretations."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from hashlib import sha256


@dataclass(frozen=True)
class CalendarChoice:
    id: str
    sentence: int
    anchor: str
    options: tuple[str, ...]
    labels: tuple[str, ...]
    selected: str | None = None
    origin: str = "ordinary"
    dimension: str = "calendar"
    rule: str = "calendar/origin"


@dataclass
class CalendarContext:
    """Private to one document. Never use a question to set the discourse clock."""
    fingerprint: str
    readings: dict[str, CalendarChoice] = field(default_factory=dict)
    evidence: list[dict] = field(default_factory=list)
    pending: CalendarChoice | None = None
    query: str = ""
    interpretation: str | None = None
    chosen: CalendarChoice | None = None
    references: dict = field(default_factory=dict)

    def choice(self, key, prompt, options, sentence=0, *, question=False):
        # All competing events are evaluated against the same question reading.
        material = (self.fingerprint, key, None if question else sentence, self.query if question else None)
        ident = "calendar-" + sha256(repr(material).encode()).hexdigest()
        if ident in self.readings:
            return self.readings[ident]
        choice = CalendarChoice(ident, sentence, prompt, tuple(options), tuple(options.values()))
        if question:
            for option in (*options, "unresolved"):
                if self.interpretation == ident + "/" + option:
                    self.chosen = replace(choice, selected=option, origin="confirmed")
                    return self.chosen
        return choice

    def offer(self, choice, question=False):
        if not question:
            self.readings[choice.id] = choice
        if self.pending is None and not choice.selected:
            self.pending = replace(choice, sentence=-1) if question else choice

    def confirmations(self):
        for choice in (*self.readings.values(), self.chosen):
            if choice and choice.selected:
                labels = dict(zip(choice.options, choice.labels))
                yield dict(question=choice.anchor, selected=choice.selected,
                           label=labels.get(choice.selected, "Leave unresolved"),
                           sentence=None if choice is self.chosen else choice.sentence)

    def clarify(self):
        from .answer import ClarificationOption, ClarificationRequest, SemanticNode

        choice = self.pending
        if not choice:
            return None
        question = choice.sentence < 0
        options = tuple(ClarificationOption(
            choice.id + "/" + key if question else key, label, choice.anchor,
            SemanticNode("calendar", (("reading", choice.id), ("choice", key))),
        ) for key, label in zip((*choice.options, "unresolved"), (*choice.labels, "Leave unresolved")))
        return ClarificationRequest(choice.anchor, options, premise_id=None if question else choice.id)


def weekdays(reg):
    return {int(i): w for w in sorted(reg.cat_members_deep("named_weekday"), reverse=True)
            if (i := reg.attribute_value(w, "weekday_index")) is not None
            and w not in reg.plural_to_singular}


def origin_options(frame, reg):
    if frame.weekday is None:
        names = weekdays(reg)
        if len(names) == 7:
            if len(frame.weekdays) == 7:
                yield "week-start", "Is today the first day of the calendar week?", {
                    names[0]: "Yes, " + names[0].capitalize(), "another": "Another weekday"}
            yield "weekday", "Which weekday is today in this story?", {
                names[i]: names[i].capitalize() for i in frame.weekdays}
    if frame.day is None and not frame.after_first_day:
        yield "month-start", "Is today the first day of the month?", {
            "first": "Yes, the first day", "later": "No, later in the month"}
    if frame.month is None and not frame.after_first_month:
        yield "year-start", "Is this the first month of the year?", {
            "first": "Yes, the first month", "later": "No, later in the year"}
    yield "hour-start", "Did the previous calendar hour fall on the preceding day?", {
        "previous-day": "Yes, before midnight", "same-day": "No, during today"}


def reference_choice(context, word, sentence, *, question=False):
    return context.choice(("weekday-reference", word),
                          f"Which occurrence of {word.capitalize()} is intended?",
                          {"prior-week": "In the previous calendar week",
                           "recent": "Most recently before today"},
                          sentence, question=question)


def landmark_choices(frame, reg, word, sentence):
    """Offer a date for a bare weekday or a year for a named month, locally."""
    from .temporal_scope import marker_scope, TemporalScope

    index = reg.attribute_value(word, "weekday_index")
    if index is not None and frame.weekday is not None:
        for day in sorted(reg.cat_members_deep("day_deictic_marker")):
            delta = reg.temporal_offsets.get(day)
            if delta in (-1, 0) and (frame.weekday + delta) % 7 == index:
                choice = frame.context.choice(("day", word, day), f"Does {word.capitalize()} mean {day}?",
                                              {"same": "Yes, " + day, "another": "Another occurrence"}, sentence)
                yield choice, marker_scope(day, reg)
    month = reg.month_numbers.get(word)
    if month and frame.reference_date:
        year = frame.reference_date.year - int(month > frame.reference_date.month)
        choice = frame.context.choice(("month", word, year), f"Does {word.capitalize()} refer to {year}?",
                                      {"same": f"Yes, {year}", "another": "Another year"}, sentence)
        yield choice, TemporalScope(word, named=month, year=year)


def prepare_calendar(doc, reg):
    frame = doc.calendar
    text = tuple((r.text, r.assumption) for r in doc.readings)
    fingerprint = sha256(repr((text, frame)).encode()).hexdigest()
    context = CalendarContext(fingerprint)
    frame = replace(frame, context=context)
    supplied = doc.premise_readings
    if any(k.startswith("calendar-") for k in supplied):
        for key, prompt, options in origin_options(frame, reg):
            choice = context.choice(key, prompt, options)
            if choice.id not in supplied:
                continue
            value = supplied[choice.id]
            confirm(context, choice, value)
            if value == "unresolved":
                continue
            if key == "week-start" and value == "another":
                frame = replace(frame, weekdays=tuple(range(1, 7)))
            elif key in ("weekday", "week-start"):
                day = int(reg.attribute_value(value, "weekday_index"))
                if day not in frame.weekdays or frame.weekday not in (None, day):
                    raise ValueError("incompatible calendar confirmations")
                frame = replace(frame, weekday=day)
            elif key == "month-start":
                frame = replace(frame, day=1 if value == "first" else None, after_first_day=value == "later")
            elif key == "year-start":
                frame = replace(frame, month=1 if value == "first" else None, after_first_month=value == "later")
            elif key == "hour-start":
                frame = replace(frame, previous_hour_day=-1 if value == "previous-day" else 0)
        for r in doc.readings:
            for u in r.units:
                word = u.features.get("lemma", "")
                if not any(reg.word_in_category(word, c) for c in ("named_weekday", "named_month")):
                    continue
                if u.features.get("qualifier"):
                    choice = reference_choice(context, word, r.sentence_index)
                    if choice.id in supplied:
                        confirm(context, choice, supplied[choice.id])
                else:
                    for choice, anchor in landmark_choices(frame, reg, word, r.sentence_index):
                        if choice.id in supplied:
                            confirm(context, choice, supplied[choice.id])
                            context.references[r.sentence_index, word] = (anchor, supplied[choice.id])
    return frame


def confirm(context, choice, value):
    if value not in (*choice.options, "unresolved"):
        raise ValueError("unsupported calendar choice")
    context.readings[choice.id] = replace(choice, origin="confirmed", selected=value)


def calendar_gap(a, b, reg, frame, sentence=0):
    """Offer a missing coordinate only when it distinguishes the two scopes."""
    from .temporal_scope import relate

    context = frame.context
    if not context or frame.conflict or not a or not b or a.unresolved or b.unresolved:
        return
    if context.pending:
        return
    if a.relative_weekday or b.relative_weekday:
        # Keep a confirmed interpretation while testing possible origins.
        # A trial must never add evidence to the real reading.
        if frame.weekday is not None:
            return
        ref = b if b.relative_weekday else a
        if reference_choice(context, ref.weekday, sentence, question=b.relative_weekday).selected == "unresolved":
            return

        def weekday_outcome(i):
            local = replace(context, evidence=[], readings=context.readings.copy())
            r = relate(a, b, reg, replace(frame, weekday=i, context=local), sentence=sentence)
            return r.entails, r.excludes

        if len({weekday_outcome(i) for i in frame.weekdays}) > 1:
            for key, prompt, options in origin_options(frame, reg):
                if key == "weekday":
                    context.offer(context.choice(key, prompt, options))
        return
    if not a.period and not a.year and not a.month_day and (a.named or a.weekday):
        word = a.weekday or a.label.split()[-1]
        for choice, anchor in landmark_choices(frame, reg, word, sentence):
            if not choice.selected and relate(anchor, b, reg, replace(frame, context=None)).entails:
                context.offer(choice)
                return
    def outcome(trial):
        rel = relate(a, b, reg, replace(trial, context=None))
        return rel.entails, rel.excludes

    for key, prompt, options in origin_options(frame, reg):
        choice = context.choice(key, prompt, options)
        # An explicitly open boundary still explains the uncertainty.
        # Do not immediately request a more precise version of that fact.
        if choice.selected and choice.selected != "unresolved":
            continue
        if key == "week-start":
            if len({outcome(replace(frame, weekday=i)) for i in range(1, 7)}) > 1:
                continue
            trials = [replace(frame, weekday=i) for i in (0, 1)]
        elif key == "weekday":
            trials = [replace(frame, weekday=i) for i in frame.weekdays]
        elif key == "month-start":
            trials = [replace(frame, day=1), replace(frame, after_first_day=True)]
        elif key == "year-start":
            trials = [replace(frame, month=1), replace(frame, after_first_month=True)]
        else:
            trials = [replace(frame, previous_hour_day=i) for i in (-1, 0)]
        if len({outcome(trial) for trial in trials}) > 1:
            context.offer(choice)
            return
