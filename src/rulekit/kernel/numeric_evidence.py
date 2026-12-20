"""Source-local numeric accounting shared by composed calculations."""

from collections import Counter


def numeric_mentions(reading, *, additional_kinds=()):
    from .answer import _ACCOUNTED_VALUE_KINDS
    amounts = Counter(float(u.features["value"]) for u in reading.units
                      if u.features.get("value_kind") in (*_ACCOUNTED_VALUE_KINDS, *additional_kinds))
    if "attributive_count" in additional_kinds:
        # After an outer count merges, value holds that count. The original
        # hyphenated size remains a separate mention, even for equal values.
        amounts.update(float(u.features["attributive_value"]) for u in reading.units
                       if u.features.get("value_kind") == "count" and "attributive_value" in u.features)
    return amounts


def elapsed_numeric_mentions(rows):
    """A measured adjunct owns one source number even if it qualifies multiple facts."""
    seen = set()
    for row in rows:
        timing = row.elapsed_time
        if not timing or timing.amount is None:
            continue
        key = row.provenance.sentence, timing.span
        if key not in seen:
            seen.add(key)
            yield row.provenance.sentence, timing.amount


def audit_numeric_mentions(readings, expected, *, missing, duplicate, additional_kinds=()):
    """Every numeric mention needs one source-local use, including repeats."""
    for reading in readings:
        actual = numeric_mentions(reading, additional_kinds=additional_kinds)
        captured = expected.get(reading.sentence_index, Counter())
        if actual - captured:
            return missing
        if captured - actual:
            return duplicate
    return None
