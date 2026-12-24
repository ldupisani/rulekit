"""Scope and divisibility shared by comparisons and ordered holding ratios."""
from __future__ import annotations

from ..data.registry import Registry
from .model import AllocationRatio, GroupTotal


def whole_shares_required(measure: str, reg: Registry) -> bool:
    """A count of population members cannot silently turn into partial members."""
    return (any(reg.word_in_category(measure, cat) for cat in (
        "population_member", "living_agent", "partition_count_unit",
    )) and not any(reg.word_in_category(measure, cat) for cat in (
        "currency", "currency_unit", "mass_quantity_noun", "divisible_stock",
        "divisible_food_whole", "divisible_material_whole", "sliceable_material",
    )))


def compatible_holding(total: GroupTotal, ratio: AllocationRatio, reg: Registry) -> bool:
    """Check the joint holding before identifying its members or allocating a share."""
    stated, prior = total.provenance, ratio.provenance
    group = stated.group_scope
    return (
        ratio.holding and ratio.group_size == 2 and ratio.first != ratio.second
        and bool(ratio.resource) and (not total.measure or total.measure == ratio.resource)
        and prior.sentence < stated.sentence and not prior.assumption
        and not (stated.modal or prior.modal or stated.scope or prior.scope or total.restricted)
        and not (group and (group.anchor or group.site or group.temporal))
        and stated.temporal == prior.temporal
        and stated.temporal_perspective == prior.temporal_perspective
        and reg.word_in_category(total.verb, "state")
    )


def ordered_share(total: GroupTotal, ratio: AllocationRatio, holder: str, log=None) -> float:
    """Use the original parts in source order, including during generation checks."""
    from .evaluate import evaluate

    parts = {ratio.first: ratio.numerator, ratio.second: ratio.denominator}
    return evaluate(
        "total * share / (first + second)",
        dict(total=total.value, share=parts[holder], first=ratio.numerator, second=ratio.denominator),
        log, source="ordered-holder-share",
    )
