"""Recognize a complete relative-time adjunct against the pack's shared frames."""
from dataclasses import replace

from .model import ElapsedTime, EventAttribution, Unit
from .reference_identity import reference_from_unit


def elapsed_time(units, reg, anchor_kinds=()):
    """Retain the source words even when a quantity and its unit have condensed."""
    words = tuple(word for unit in units for word in unit.words)
    folds = [word.surface.casefold() for word in words]
    prefix, shape, suffix = " ".join(folds), "none", ""
    amount = measure = None
    for index, unit in enumerate(units):
        lemma = unit.features.get("lemma")
        if not lemma or not reg.word_in_category(lemma, "duration_measure"):
            continue
        if measure is not None or unit.sense() != "noun":
            return None
        measure = lemma
        head = unit.words[-1].surface.casefold()
        end = unit.span[1] - words[0].index
        # Obligation arbitration sees the same phrases before count + noun
        # condensation. Take a separate count only when it touches the head.
        counted = unit
        if (index and unit.features.get("value") is None
                and units[index - 1].sense() == "value"
                and units[index - 1].features.get("value_kind") == "count"):
            counted = units[index - 1]
        amount = counted.features.get("value")
        if amount is None:
            entry = reg.lexicon.get(head)
            if reg.plural_to_singular.get(head) != lemma and not (
                head == lemma and entry and entry.number_for_sense("noun") == "plural"
            ):
                return None
            shape = "plural"
            prefix = " ".join(folds[:end])
        else:
            if (counted.features.get("value_kind") != "count" or amount < 0
                    or any(unit.features.get(k) for k in ("owner", "qualifier", "label"))):
                return None
            shape = "counted"
            prefix = " ".join(folds[:counted.span[0] - words[0].index])
        suffix = " ".join(folds[end + 1:])
    precision = reg.elapsed_time_forms.get((prefix, shape, suffix))
    if precision is None:
        return None
    return ElapsedTime(precision, measure, amount, Unit(-1, words).written,
                       (words[0].index, words[-1].index), tuple(anchor_kinds))


def medial_elapsed_time(units, reg, anchor_kinds=()):
    """A modifier between subject and verb can be enclosed by two commas."""
    if len(units) > 2 and units[0].surface == units[-1].surface == ",":
        units = units[1:-1]
    if 0 < len(units) <= reg.elapsed_time_max_units:
        return elapsed_time(units, reg, anchor_kinds)
    return None


def subject_event_attribution(reading, subject, verb, reg, event_kind):
    """An ordinary subject–verb event, with one fronted or medial adjunct."""
    from .patterns import is_finite_verb_form

    predicate = verb.features["lemma"]
    if not is_finite_verb_form(verb.features["fold"], predicate, reg):
        return None
    units = reading.units
    start, end = units.index(subject), units.index(verb)
    if start >= end:
        return None
    prefix = units[:start]
    indefinite = bool(prefix and subject.sense() == "noun" and
                      reg.word_in_category(prefix[-1].features.get("fold", ""), "indefinite_article"))
    if prefix and subject.sense() == "noun" and prefix[-1].sense() == "article":
        prefix = prefix[:-1]
    if prefix and prefix[-1].surface == ",":
        prefix = prefix[:-1]
    medial = units[start + 1:end]
    if len(prefix) > reg.elapsed_time_max_units or (prefix and medial):
        return None
    timing = (elapsed_time(prefix, reg, (event_kind,)) if prefix else
              medial_elapsed_time(medial, reg, (event_kind,)))
    if (prefix or medial) and timing is None:
        return None
    return EventAttribution(predicate, verb.span[0], actor=reference_from_unit(subject),
                            actor_span=subject.span, actor_indefinite=indefinite,
                            elapsed_time=timing, event_kind=event_kind)


def resolve_elapsed_anchor(fact, prior_rows):
    """Resolve only a unique, adjacent predicate in the declared reference scope."""
    timing = fact.elapsed_time
    sentence = fact.provenance.sentence
    candidates = tuple(sorted({
        prior.event_position for prior in prior_rows
        if prior.event_position is not None
        and prior.event_position < (sentence, timing.span[0])
        and (prior.provenance.attribution.event_kind or getattr(prior, "kind", None)) in timing.anchor_kinds
    }))
    anchor = candidates[0] if len(candidates) == 1 and candidates[0][0] >= sentence - 1 else None
    timing = replace(timing, candidates=candidates, anchor=anchor)
    attribution = replace(fact.provenance.attribution, elapsed_time=timing)
    return replace(fact, provenance=replace(fact.provenance, attribution=attribution))
