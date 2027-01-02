"""Concrete monetary units and the legacy canonical unit-price contract.

Currency identities and conversions are pack data. Abstract financial labels
are dimensions, never denominations. Untyped legacy prices retain their
canonical denomination; new concrete denominations must be consumed explicitly.
"""
from __future__ import annotations

from dataclasses import replace
from math import isfinite

from .dimensions import conversion_factor
from .evaluate import evaluate
from .model import Price, Quantity


def canonical_currency(reg):
    units = reg.category_members.get("canonical_currency_unit", ())
    return units[0] if len(units) == 1 else None


def retain_price_currency(price, reading, reg):
    if price.measure:
        return price
    units = {
        reg.plural_to_singular.get(u.features.get("lemma", u.features.get("fold", "")),
                                  u.features.get("lemma", u.features.get("fold", "")))
        for u in reading.units
        if u.features.get("value_kind") == "count"
        and u.features.get("value") == price.value
        and (reg.unit_in_category(u, "currency_unit")
             or reg.unit_matching_sub_senses(u, "currency"))
    }
    if len(units) == 1:
        unit = next(iter(units))
        # Preserve the established identity of canonical legacy prices.
        if unit != canonical_currency(reg):
            return replace(price, measure=unit)
    if len(units) > 1:
        return replace(price, measure="currency")
    return price


def priced_purchase(price: Price, quantities: list[Quantity]) -> Quantity | None:
    """Recover the unique event behind a price without guessing its buyer."""
    source = price.provenance
    actor = source.attribution.actor if source.attribution else None
    matches = [
        q for q in quantities
        if not q.is_state and q.measure == price.item and q.verb == price.verb
        and q.measure_qualifier == price.qualifier and q.occurrence == price.occurrence
        and q.provenance.sentence == source.sentence and q.event_position == price.event_position
        and q.provenance.assumption == source.assumption
        and q.provenance.modal == source.modal
        and q.provenance.temporal_perspective == source.temporal_perspective
        and (actor is None or q.entity_ref == actor)
    ]
    return matches[0] if len(matches) == 1 else None


def convert_money(value, source, target, reg, log):
    factor = conversion_factor(reg, source, target, category="currency_unit")
    if factor is None or not isfinite(value):
        return None
    return evaluate(f"{value!r} * {factor!r}", {}, log, source="currency-conversion")


def canonical_price(price, reg, log):
    return price_in_currency(price, canonical_currency(reg), reg, log)


def price_in_currency(price, target, reg, log):
    source = price.measure or canonical_currency(reg)
    if target is None or source is None or price.per and price.per != price.item:
        return None
    # A price supplies the monetary sense. Identical denominations need
    # no exchange rate, even if the unit also has a physical reading.
    if source == target and len(reg.matching_sub_senses(source, "currency")) == 1:
        value = price.value
    else:
        value = convert_money(price.value, source, target, reg, log)
    if value is None or not isfinite(value) or value <= 0:
        return None
    log.consumed_currency_price_keys.add(price.key())
    return value


def price_terms(price, reg):
    """A quote's amount, denomination and unit basis, independent of source."""
    return price.value, price.measure or canonical_currency(reg), price.per


def major_currency_for(unit, reg):
    """A monetary subunit must have one direct, non-coin major currency target."""
    targets = [dst for (src, dst), factor in reg.conversions.items()
               if src == unit and 0 < factor < 1
               and reg.word_in_category(dst, "currency_unit")
               and not reg.word_in_category(dst, "coin")]
    return targets[0] if len(targets) == 1 else None
