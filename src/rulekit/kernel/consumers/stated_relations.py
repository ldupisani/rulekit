"""Retrieve independently stated relationships without inventing either operand."""
from . import consumer
from .stated import decline, select, stated, unscoped
from ..model import (
    AllocationRatio, BatchEvidence, FractionQuantity, MixtureEvidence, Quantity,
    Rate, Relation,
)
from ..totals import _sign
from ..source_coverage import uncovered_units


def _simple_relation(ctx, row):
    q = ctx.query
    return (row.measure == q["measure"] and row.verb == q["verb"]
            and not row.provenance.scope
            and not row.measure_qualifier and not row.standard_qualifier
            and not row.subject_offset and not row.standard_offset
            and not row.subject_ref.described and not row.standard_ref.described
            and row.subject_ref.resolved and row.standard_ref.resolved
            and {row.subject, row.standard} == {q["a"], q["b"]})


def _complete_comparison(ctx, row):
    """A shorter reader cannot discard a repeated predicate or its polarity."""
    premise = next((p for p in ctx.premises if p.sentence_index == row.provenance.sentence), None)
    if not premise:
        return False
    # A coordinator between two independently read comparisons belongs to
    # neither fact. Both predicates must still have a complete reading.
    predicates = [u.span[0] for u in premise.units if u.sense() == "verb"
                  and u.features.get("pattern_consumed")]
    return all(u.sense() == "conjunction" and predicates and min(predicates) < u.span[0] < max(predicates)
               for u in uncovered_units(premise))


def direct_difference(ctx):
    """A pure delta can stand on its own. Keep the two-total calculation
    when there are holdings or changes to reconcile.
    """
    if not ctx.query.get("direction") or ctx.store.by_kind(Quantity):
        return None
    rows = [r for r in ctx.store.by_kind(Relation)
            if _simple_relation(ctx, r) and r.factor == 1]
    if not rows:
        return None
    row = select(ctx, rows, "offset")
    sign = _sign(ctx.query["direction"], ctx.reg, strict=True)
    if (not row or not sign or unscoped(ctx) or ctx.query.get("qualifier")
            or not _complete_comparison(ctx, row)):
        return decline("an explicit difference needs one directed, unqualified relation")
    offset = row.offset if row.subject == ctx.query["a"] else -row.offset
    if offset * sign < 0:
        return decline("the requested direction contradicts the stated offset")
    return stated(ctx, row, abs(offset), "offset", unit=row.measure)


@consumer("stated-factor", time_scoped=True)
def factor(ctx):
    extent = ctx.match.slots.get("extent") if ctx.match else None
    if extent and (extent.features.get("qualifier") or not ctx.query_reference("b")
                   or not ctx.query_reference("b").resolved):
        return decline("the comparison standard and dimension must be unambiguous")
    row = select(ctx, (r for r in ctx.store.by_kind(Relation)
                       if _simple_relation(ctx, r) and not r.offset
                       and r.subject == ctx.query["a"]), "factor")
    if unscoped(ctx) or not row or row.factor <= 0 or not _complete_comparison(ctx, row):
        return decline("a factor needs the same action, standard and item")
    return stated(ctx, row, row.factor, "factor")


@consumer("stated-ratio", time_scoped=True)
def ratio(ctx):
    q = ctx.query
    row = select(ctx, (r for r in ctx.store.by_kind(AllocationRatio)
                       if r.resource == q["item"] and r.group_size == 2
                       and not r.source and {r.first, r.second} == {q["first"], q["second"]}),
                 "ordered-ratio")
    if (unscoped(ctx) or not row or q["first"] == q["second"]
            or any(ctx.match.slots[k].features.get("qualifier") for k in ("left", "right"))):
        return decline("one ordered allocation of the requested resource is required")
    a, b = row.numerator, row.denominator
    if q["first"] == row.second:
        a, b = b, a
    return stated(ctx, row, f"{a:g}:{b:g}", "ordered-ratio")


def _share_action(row):
    if isinstance(row, FractionQuantity) or row.kind == "acquired-discard":
        return row.verb
    if row.kind == "group-rejected" and row.provenance.attribution:
        return row.provenance.attribution.predicate
    return None


@consumer("stated-share", time_scoped=True)
def share(ctx):
    q = ctx.query
    if unscoped(ctx):
        return decline("the requested share is not fully scoped")
    rows = list(ctx.store.by_kind(BatchEvidence))
    if q["role"] == "visibility":
        candidates = [r for r in rows if r.kind == "visibility-partition"
                      and r.measure == q["item"] and r.attribute == q["attribute"]]
    else:
        candidates = [r for r in [*ctx.store.by_kind(FractionQuantity), *rows]
                      if (r.entity, r.measure, _share_action(r)) == (q["entity"], q["item"], q["verb"])]
    row = select(ctx, candidates, "stated-share")
    if not row:
        return decline("the requested share must be stated for this population and predicate")
    if isinstance(row, FractionQuantity):
        if row.pool_qualifier:
            return decline("the requested population must identify the qualified pool")
        ctx.log.consumed_fraction_keys.add(row.key())
    else:
        ctx.log.consumed_batch_keys.add(row.key())
    fraction = row.value if q["role"] == "visibility" else row.fraction
    percent = "scale" not in q or ctx.reg.word_in_category(q["scale"], "percent_word")
    return stated(ctx, row, fraction, "share", factor=100 if percent else 1)


@consumer("stated-rate", time_scoped=True, applicable=lambda s: bool(s.by_kind(Rate)) or any(
    r.kind == "activity-duration" for r in s.by_kind(BatchEvidence)))
def rate(ctx):
    q = ctx.query
    if q.get("activity"):
        rows = [r for r in ctx.store.by_kind(BatchEvidence)
                if r.kind == "activity-duration" and r.marker == q["per"]
                and r.container == q["activity"]]
    else:
        rows = [r for r in ctx.store.by_kind(Rate)
                if r.per == q["per"] and r.denominator is None]
    row = select(ctx, (r for r in rows if (r.entity, r.verb, r.measure)
                        == (q["entity"], q["verb"], q["measure"])), "stated-rate")
    if unscoped(ctx) or not row:
        return decline("the rate must be stated on the requested basis")
    if isinstance(row, BatchEvidence):
        ctx.log.consumed_batch_keys.add(row.key())
    return stated(ctx, row, row.value, "rate", unit=row.measure)


def direct_composition(ctx):
    rows = list(ctx.store.by_kind(MixtureEvidence))
    if ctx.query.get("result") != "percentage" or not rows or any(r.kind != "share" for r in rows):
        return None
    q = ctx.query
    row = select(ctx, (r for r in rows if r.source == q["source"] and r.component == q["component"]
                       and (not q.get("entity") or r.entity == q["entity"])
                       and (not q.get("quantity_basis") or r.basis == q["quantity_basis"])),
                 "composition")
    if not row or unscoped(ctx):
        return decline("no unique composition with the requested substance and basis")
    ctx.log.consumed_mixture_keys.add(row.key())
    return stated(ctx, row, row.value, "composition", factor=100, unit=row.basis)


@consumer("stated-discount", time_scoped=True)
def discount(ctx):
    from ..model import Discount

    row = select(ctx, (r for r in ctx.store.by_kind(Discount)
                       if r.percent and (event := r.provenance.attribution)
                       and event.actor == ctx.query_reference()
                       and event.predicate == ctx.query["verb"]), "discount")
    if unscoped(ctx) or not row:
        return decline("the discount needs an explicitly named recipient")
    return stated(ctx, row, row.value, "discount", factor=100)


@consumer("stated-extent-fraction", time_scoped=True)
def relative_extent(ctx):
    entity, standard = ctx.query_reference(), ctx.query_reference("standard")
    rows = [r for r in ctx.store.by_kind(BatchEvidence) if r.kind == "ordinal-material-relation"]
    row = select(ctx, (r for r in rows if r.entity_ref == entity and r.container_ref == standard
                       and ctx.reg.word_in_category(r.attribute, "relative_extent_noun")), "extent")
    if unscoped(ctx) or entity == standard or not row or not 0 < row.value <= 1:
        return decline("the fraction needs the stated subject and standard in order")
    ctx.log.consumed_batch_keys.add(row.key())
    return stated(ctx, row, row.value, "extent-fraction")


@consumer("stated-policy", time_scoped=True)
def policy(ctx):
    row = select(ctx, (r for r in ctx.store.by_kind(BatchEvidence)
                       if r.kind == "marginal-discount-policy"
                       and r.measure == r.attribute == ctx.query["item"]), "discount-policy")
    if unscoped(ctx) or not row:
        return decline("one explicit policy must identify both the threshold and the discount")
    # A conditional discount is a rule, never an unconditional price reduction.
    return stated(ctx, row, f"{100 * row.fraction:g}% (>{row.subtotal:g})", "discount-policy",
                  unit=row.measure)
