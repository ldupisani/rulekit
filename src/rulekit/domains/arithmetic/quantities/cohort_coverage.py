"""Counts admitted from disjoint cohorts and complements of observed subsets."""
from math import isclose

from ....kernel.answer import Answer, AnswerAssumption
from ....kernel.composition_evidence import closed_batch_rows, finish_batch_answer
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.rate_calculation import apply_ratio
from ....kernel.resource_equations import resource_residual


def observed_count(ctx):
    """A counted subset is an observation, even if its extent is unknown."""
    from ....kernel.evidence_selection import decline, select, stated, unscoped
    rows = closed_batch_rows(ctx, {
        "census-context": (), "visibility-partition": ("value",),
        "visibility-condition": (), "census-count": ("value",),
    })
    q = ctx.query
    if not rows or unscoped(ctx) or q.get("measure_qualifier") or q.get("measure_substance"):
        return decline("the count needs an unambiguous observation and scope")
    row = select(ctx, (r for r in rows if r.kind == "census-count"
                       and r.entity_ref == ctx.query_reference() and r.verb == q["verb"]
                       and r.measure == q["measure"] and _whole(r.value)
                       and (not q.get("place") or (q["position"] == r.attribute
                            and ctx.query_reference("place") == r.container_ref))), "observed-count")
    if not row:
        return decline("no single count matches this observer, population and boundary")
    ctx.log.consumed_batch_keys.update(r.key() for r in rows)
    return stated(ctx, row, row.value, "observed-count", unit=row.measure)


def _whole(value):
    return value is not None and value >= 0 and isclose(value, round(value), abs_tol=1e-8, rel_tol=0)


@consumer("screened-cohort-total",
    batch_kinds=("entry-screening", "group-rejected"),
    fact_kinds=(),
)
def admitted(ctx):
    rows = closed_batch_rows(ctx, {"group-rejected": ("value", "fraction"), "entry-screening": ()})
    if not rows:
        return Answer("decline", None, "each rejection share needs its own complete cohort count")
    groups = [r for r in rows if r.kind == "group-rejected"]
    contexts = [r for r in rows if r.kind == "entry-screening"]
    site = ctx.query.get("site")
    if (not groups or len(contexts) > 1 or (site and (not contexts or contexts[0].measure != site))
            or len({r.entity_ref for r in groups + contexts}) != 1
            or len({r.entity_number for r in rows if r.entity_number}) > 1
            or len({r.container_ref for r in groups}) != len(groups)
            or any(r.measure != ctx.query["measure"]
                   or r.provenance.assumption or not _whole(r.value) for r in groups)):
        return Answer("decline", None, "the groups must be distinct and screened for the requested event")
    denied = [apply_ratio(r.fraction, 1, r.value, ctx.log, source="cohort-rejections") for r in groups]
    if not all(_whole(v) for v in denied):
        return Answer("decline", None, "the rejection shares must identify whole people in each cohort")
    total = resource_residual([r.value for r in groups], denied, ctx.log, source="cohorts-admitted")
    outcomes = AnswerAssumption(
        "screening-complement", "The named groups are distinct, and everyone who was not denied got in.",
        tuple(sorted({r.provenance.sentence for r in groups})),
    )
    return finish_batch_answer(ctx, rows, total, "sum the admitted members of each distinct cohort",
                               assumptions=(outcomes,))


def _distinct_classes(reg, conditions):
    """Only compare disjoint labels on one property of the same population."""
    labels = {r.attribute for r in conditions}
    return (len(labels) == len(conditions) and all(labels)
            and reg.share_attribute_family(labels)
            and all(reg.attribute_applies_to(r.attribute, r.measure) for r in conditions))


@consumer("visibility-verdict",
    batch_kinds=("visibility-condition",),
    fact_kinds=(),
)
def visibility_verdict(ctx):
    """Decide only the stated subject, with the same modifiers and copula."""
    rows = closed_batch_rows(ctx, {"visibility-condition": ()})
    target = ctx.reg.attribute_value(ctx.query["state"], "visibility")
    if not rows or not target:
        return Answer("decline", None, "a complete visibility statement is required")
    matches = [r for r in rows if r.entity == ctx.query["subject"]]
    if (len(matches) != 1 or (len(rows) > 1 and not _distinct_classes(ctx.reg, rows))
            or any(r.measure != matches[0].measure
                   or r.verb.casefold() != ctx.query["copula"].casefold() for r in rows)):
        return Answer("decline", None, "the subject and observation must identify one visibility state")
    return Answer("verdict", "yes" if matches[0].sign == target else "no",
                  "the stated visibility condition applies to the requested subject")


def _observation_sides(ctx, partition, count, conditions):
    """Return whether the count and query each describe the fraction's side.

    A position is a usable group label without implying visibility. For a
    property split, require explicit opposite visibility for both classes.
    """
    place = ctx.query.get("place")
    target = ctx.reg.attribute_value(ctx.query.get("state", ""), "visibility")
    if target and ctx.query.get("polarity") == "negative":
        target = -target
    observed = count.sign or ctx.reg.attribute_value(count.attribute, "visibility")
    if partition.container:
        if conditions or (place and place != partition.container):
            return None
        if count.container and count.container != partition.container:
            return None
        positions = {partition.attribute: True, partition.marker: False}
        counted = positions.get(count.attribute) if count.container else None
        requested = positions.get(ctx.query.get("position")) if place else None
        # The sight-limit construction explicitly assigns the second position
        # to the unseen remainder. Ordinary position statements do not.
        if partition.sign:
            if not count.container and (observed or not count.attribute):
                counted = (observed or 1) == partition.sign
            if target:
                requested = target == partition.sign
        if counted is None or requested is None:
            return None
        return counted, requested

    if place or count.container or not target:
        return None
    first = partition.sign
    if first:
        if conditions:
            return None
    else:
        states = {r.attribute: r.sign for r in conditions}
        if (len(conditions) != 2 or not _distinct_classes(ctx.reg, conditions)
                or set(states) != {partition.attribute, partition.marker}
                or set(states.values()) != {-1, 1}
                or any(r.measure != partition.measure or r.verb != partition.verb for r in conditions)):
            return None
        first = states[partition.attribute]
        if not observed:
            observed = states.get(count.attribute)
    if not observed:
        return None
    return observed == first, target == first


@consumer("unseen-population",
    batch_kinds=("census-count", "visibility-partition"),
    fact_kinds=(),
    supporting_kinds=("census-context", "visibility-condition"),
)
def unseen(ctx):
    rows = closed_batch_rows(ctx, {
        "census-context": (), "visibility-partition": ("value",),
        "visibility-condition": (), "census-count": ("value",),
    })
    if not rows:
        return Answer("decline", None, "a complete population share and its observed count are required")
    partitions = [r for r in rows if r.kind == "visibility-partition"]
    counts = [r for r in rows if r.kind == "census-count"]
    contexts = [r for r in rows if r.kind == "census-context"]
    conditions = [r for r in rows if r.kind == "visibility-condition"]
    if len(partitions) != 1 or len(counts) != 1 or len(contexts) > 1:
        return Answer("decline", None, "the observation must identify one partition and one count")
    p, count = partitions[0], counts[0]
    sides = _observation_sides(ctx, p, count, conditions)
    if (not sides or not 0 < p.value <= 1 or not _whole(count.value) or p.measure != count.measure
            or p.verb != ctx.query["copula"]
            or (p.entity and p.entity != count.entity)
            or ctx.query.get("measure", "") not in ("", p.measure)
            or any(r.entity_ref != count.entity_ref or r.measure != p.measure for r in contexts)):
        return Answer("decline", None, "the count and the question must identify the same population and boundary")
    counted_first, requested_first = sides
    share = p.value if counted_first else resource_residual([1], [p.value], ctx.log, source="complement-share")
    if not share:
        return Answer("decline", None, "an empty share cannot determine the population")
    total = apply_ratio(1, share, count.value, ctx.log, source="observed-share-to-whole")
    if not _whole(total):
        return Answer("decline", None, "the observed share implies a fractional population")
    value = count.value
    if counted_first != requested_first:
        value = resource_residual([round(total)], [count.value], ctx.log, source="unseen-complement")
    assumption = AnswerAssumption("complete-visible-count", "The observer counted every member of the stated group.",
                                  (count.provenance.sentence,))
    return finish_batch_answer(ctx, rows, value, "recover the whole from the counted share and select the requested group",
                               assumptions=(assumption,))


@consumer("two-set-remainder",
    batch_kinds=(
        "agent-count", "intersection-share", "joint-membership-share", "membership-share",
        "removal-share",
    ),
    fact_kinds=(),
)
def two_set_remainder(ctx):
    if ctx.query.get("mode") == "membership":
        return _membership_remainder(ctx)

    rows = closed_batch_rows(ctx, {
        "agent-count": ("value",),
        "removal-share": lambda row: ("value", "per_member") if row.attribute == "counted" else ("value",),
        "intersection-share": ("value",),
    })
    if not rows:
        return Answer("decline", None, "the two effects and their overlap must refer to one population")
    effects = [r for r in rows if r.kind == "removal-share"]
    overlaps = [r for r in rows if r.kind == "intersection-share"]
    supplies = [r for r in rows if r.kind == "agent-count"]
    descriptor = ctx.query.get("descriptor")
    if (len(effects) != 2 or {r.attribute for r in effects} != {"counted", "additional"}
            or len(overlaps) != 1 or len(supplies) > 1
            or ctx.local("joint-application", "event") is None
            or any(r.entity != ctx.query["agents"] for r in effects)
            or any(r.verb != effects[0].verb or r.measure != ctx.query["item"] for r in effects + overlaps)
            or any(r.value != 2 or r.measure != ctx.query["agents"] for r in supplies)
            or (descriptor and (not supplies or supplies[0].attribute != descriptor))
            or overlaps[0].entity not in ("", ctx.query["agents"])
            or any(r.provenance.assumption for r in rows)):
        return Answer("decline", None, "both removals must identify the same target and treatment pair")
    overlap = overlaps[0]
    assumptions = ()
    if overlap.attribute == "affected":
        assumptions = (AnswerAssumption(
            "whole-population-overlap",
            "The overlap percentage is taken as a share of the entire original population.",
            (overlap.provenance.sentence,),
        ),)
    return _complement_of_union(ctx, rows, effects, overlap, assumptions)


def _membership_remainder(ctx):
    rows = closed_batch_rows(ctx, {"membership-share": ("value",), "joint-membership-share": ("value",)})
    if not rows:
        return Answer("decline", None, "each membership share must have an identified source")
    shares = [r for r in rows if r.kind == "membership-share"]
    overlaps = [r for r in rows if r.kind == "joint-membership-share"]
    # An omitted denominator inherits a previously stated population. A new
    # explicit population changes the scope and cannot enter the same union.
    population = rows[0].entity
    groups = {r.measure for r in shares}
    if (not population or len(shares) != 2 or len(groups) != 2 or len(overlaps) != 1
            or ctx.query.get("population", "") not in ("", population)
            or any(r.entity not in ("", population) or r.verb != ctx.query["verb"] for r in rows)):
        return Answer("decline", None, "the two distinct groups and their overlap need the same population")
    overlap = overlaps[0]
    for first, second, family in ((overlap.container, overlap.acquisition, overlap.marker),
                                  (ctx.query.get("first"), ctx.query.get("second"), ctx.query.get("class"))):
        if ((first or second) and {first, second} != groups
                or family and not all(ctx.reg.category_term_contains(family, group) for group in groups)):
            return Answer("decline", None, "the overlap and question must identify the same two groups")
    for broader, narrower in (shares, reversed(shares)):
        if ctx.reg.category_term_contains(broader.measure, narrower.measure) and not isclose(overlap.value, narrower.value):
            return Answer("decline", None, "an included group must lie entirely in the stated intersection")
    return _complement_of_union(ctx, rows, shares, overlap)


def _complement_of_union(ctx, rows, shares, overlap, assumptions=()):
    a, b = (r.value for r in shares)
    intersection = overlap.value
    if not (0 <= intersection <= min(a, b) and max(a, b) <= 1 and a + b - intersection <= 1 + 1e-12):
        return Answer("decline", None, "the stated intersection is incompatible with the two population shares")
    value = evaluate("100 * (1 - a - b + overlap)", dict(a=a, b=b, overlap=intersection),
                     ctx.log, source="complement-of-union")
    return finish_batch_answer(ctx, rows, max(0, value), "subtract the union of the two shares from the population",
                               assumptions=assumptions)
