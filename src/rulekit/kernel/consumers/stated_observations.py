"""Select stated observations without projecting a balance, trip or rate."""
from . import consumer
from .stated import decline, select, stated, unscoped
from ..model import (
    ActivityAccountEvidence, BatchEvidence, CollectionAttribute, InventoryScope,
    JourneyPace, MeasuredContentChange, Quantity, RegionEvidence,
)
from ..temporal_scope import Relation as TimeRelation, period_scope, relate
from ..totals import _sign
from ..reference_identity import reference_from_unit


@consumer("stated-activity", time_scoped=True)
def activity(ctx):
    q = ctx.query
    if unscoped(ctx):
        return decline("the activity interval has an unsupported restriction")
    period = period_scope(ctx.query_reference("period"), ctx.reg)
    pause = ctx.query_reference("pause")

    def matches(row):
        if (row.kind != q["role"] or row.entity_ref != ctx.query_reference()
                or row.verb != q["verb"] or row.measure != q["measure"]):
            return False
        if pause:
            following = row.provenance.attribution
            return (following and following.event_kind == "following-pause"
                    and following.actor == row.entity_ref and following.subject == pause)
        # An observation of an interval can answer only for that interval.
        # Containment alone cannot establish the duration for a wider window.
        observed = period_scope(row.reporting_period_ref, ctx.reg)
        return period and relate(observed, period, ctx.reg, ctx.question.calendar) == TimeRelation.SAME

    row = select(ctx, filter(matches, ctx.store.by_kind(ActivityAccountEvidence)), "activity-interval")
    if not row:
        return decline("no unique observation of this activity at the requested boundary")
    ctx.log.consumed_batch_keys.add(row.key())
    if period:
        for other in ctx.store.by_kind(ActivityAccountEvidence):
            if (other.kind == row.kind and other.entity_ref == row.entity_ref
                    and other.verb == row.verb and other.measure == row.measure
                    and (other_period := period_scope(other.reporting_period_ref, ctx.reg))
                    and relate(other_period, period, ctx.reg, ctx.question.calendar) != TimeRelation.SAME):
                ctx.log.consumed_batch_keys.add(other.key())
    if pause:
        # The continuation is outside the requested interval. Account for
        # it only when the same activity actually resumes after this pause.
        continuation = select(ctx, (r for r in ctx.store.by_kind(ActivityAccountEvidence)
                                    if r.provenance.sentence == row.provenance.sentence
                                    and r.kind == row.kind and r.verb == row.verb
                                    and r.entity_ref == row.entity_ref and r.measure == row.measure
                                    and r.marker == "additional-duration" and r.position > row.position),
                              "resumption")
        if not continuation:
            return decline("the interruption must delimit one resumed activity")
        ctx.log.consumed_batch_keys.add(continuation.key())
    return stated(ctx, row, row.value, row.kind, unit=row.measure)


@consumer("stated-attributes", time_scoped=True)
def attributes(ctx):
    """Plural recall lists only the named descriptions in one assertion."""
    q = ctx.query
    rows = [r for r in ctx.store.by_kind(CollectionAttribute)
            if r.collection == q["collection"] and r.attribute == q["attribute"]
            and (not q.get("subset") or r.quantifier == q["subset"])]
    if (unscoped(ctx) or len({r.provenance.sentence for r in rows}) != 1
            or q.get("subset") and len(rows) != 1):
        return decline("the collection needs one unambiguous description or list")
    labels = ", ".join(dict.fromkeys(r.qualifier for r in rows))
    return stated(ctx, rows[0], labels, "named attributes", supporting=rows[1:])


@consumer("stated-pace", time_scoped=True)
def pace(ctx):
    q = ctx.query
    row = select(ctx, (r for r in ctx.store.by_kind(JourneyPace)
                       if r.mode == q["verb"] and (a := r.provenance.attribution)
                       and a.actor == ctx.query_reference() and a.event_kind == "modal-pace"
                       and a.predicate == q["modal"]), "modal-pace")
    if unscoped(ctx) or not row:
        return decline("a speed quote needs the stated modality, traveller and mode")
    for quote in ctx.store.by_kind(JourneyPace):
        a = quote.provenance.attribution
        if a and a.event_kind == "modal-pace" and a.actor and a.actor.resolved:
            ctx.log.consumed_journey_keys.add(quote.key())
    return stated(ctx, row, row.value, "modal-pace", unit=f"{row.measure}/{row.per}")


def _matches(ctx, row):
    q = ctx.query
    if row.kind != q["role"]:
        return False
    if "entity" in q and row.entity_ref != ctx.query_reference():
        return False
    if any(getattr(row, field) != q[field] for field in
           ("measure", "verb", "attribute", "acquisition", "marker", "container") if field in q):
        return False
    if row.kind == "unit-plan-link":
        # A scheduled count over the entire stated interval is not a
        # recurring rate. Never rescale it to fit a different span.
        if "site" in ctx.match.slots:
            site = reference_from_unit(ctx.match.slots["site"])
            if not site or not site.resolved or site != row.site_ref:
                return False
        return (not row.entity and row.per_member == float(q["span"])
                and row.attribute and row.attribute == row.acquisition
                and (not q.get("qualifier") or row.attribute == q["qualifier"]))
    if row.kind == "measured-calibration":
        return row.value == 1 and row.per_member is not None
    if row.kind == "contribution-target":
        return ctx.reg.word_in_category(row.measure, "monetary_amount_measure")
    if row.kind == "contribution-fraction":
        return row.container_ref == ctx.query_reference("container")
    if row.kind == "completion-amount":
        return not row.marker
    if row.kind == "removal-share":
        return "count" not in q or row.per_member == float(q["count"])
    if row.kind == "joint-relative":
        return (not ctx.match.slots["income"].features.get("qualifier")
                and row.container_ref == ctx.query_reference("container"))
    if row.kind == "periodic-promotion":
        return row.entity == q["recipients"] and row.marker and row.acquisition
    if row.kind == "task-difference":
        return (row.container_ref == ctx.query_reference("container")
                and row.container_ref.owner == row.entity_ref
                and row.sign == _sign(q["direction"], ctx.reg, strict=True))
    if row.kind == "owned-area-comparison":
        return (row.container_ref == ctx.query_reference("container")
                and row.entity_ref.resolved and row.container_ref.resolved
                and row.entity_ref != row.container_ref and row.fraction == float(q["scale"]))
    return True


# These questions require their explicit restrictions even when no matching
# fact was read. Filtering them out before selection lets a shorter event
# question discard, for example, the input of a calibration.
@consumer("stated-observation", time_scoped=True)
def observation(ctx):
    if unscoped(ctx):
        return decline("the observation needs a fully scoped question")
    rows = list(ctx.store.by_kind(BatchEvidence))
    row = select(ctx, (r for r in rows if _matches(ctx, r)), ctx.query["role"])
    if not row:
        return decline("the requested observation is missing or ambiguous")
    support = ()
    value, unit = row.value, row.measure
    if row.kind == "subset-nested-attribute-share":
        # The denominator is the named subset, never the whole population.
        parent = select(ctx, (r for r in rows if r.kind == "subset-parent-share"
                              and r.provenance.sentence == row.provenance.sentence
                              and r.measure == row.measure and r.position < row.position
                              and r.attribute == ctx.query["parent"]), "subset-parent")
        if not parent:
            return decline("the stated share must be relative to the requested subset")
        support, unit = (parent,), ""
    elif row.kind == "measured-calibration":
        value, unit = row.per_member, row.container
    elif row.kind in {"contribution-fraction", "joint-relative"}:
        unit = ""
    elif row.kind == "periodic-promotion":
        support = tuple(r for r in rows if r.kind == "promotion-seller"
                        and r.provenance.sentence == row.provenance.sentence)
        if ctx.query.get("site"):
            site = ctx.query_reference("site")
            if (not site or not site.resolved or site.qualifiers or site.label
                    or len(support) != 1 or support[0].entity_ref != site.owner
                    or support[0].container != site.head):
                return decline("the cadence must be stated for the requested seller and site")
        value, unit = f"{row.acquisition} {row.marker} {row.entity}", ""
    elif row.kind == "owned-area-comparison":
        unit = f"{row.measure}²"
    elif row.kind == "unit-plan-link" and "site" in ctx.match.slots and row.site_ref:
        # Only an explicitly selected route excludes other otherwise equal
        # observations. A competing report on the same route stays ambiguous.
        for other in rows:
            if (other.kind == row.kind and other.site_ref and other.site_ref.resolved
                    and other.site_relation == row.site_relation and other.site_ref != row.site_ref
                    and (other.measure, other.attribute, other.container, other.per_member)
                    == (row.measure, row.attribute, row.container, row.per_member)):
                ctx.log.consumed_batch_keys.add(other.key())
    elif row.kind in {"task-difference", "removal-share"}:
        # The contrast supplies a second standard or a different agent.
        # Exclude that peer from the operand, never another observation
        # of the selected role.
        for other in rows:
            if other.kind != row.kind or other.measure != row.measure:
                continue
            if row.kind == "task-difference":
                if (row.provenance.sentence == other.provenance.sentence
                        and other.marker == row.entity and other.entity != row.entity):
                    ctx.log.consumed_batch_keys.add(other.key())
            elif (other.attribute != row.attribute and other.entity_ref == row.entity_ref
                  and other.verb == row.verb):
                ctx.log.consumed_batch_keys.add(other.key())
    ctx.log.consumed_batch_keys.update(r.key() for r in (row, *support))
    if row.kind == "removal-share":
        return stated(ctx, row, value, row.kind, factor=100)
    return stated(ctx, row, value, row.kind, unit=unit, supporting=support)


def inventory(ctx):
    q = ctx.query
    scope = select(ctx, (r for r in ctx.store.by_kind(InventoryScope)
                         if r.container == q["entity"] and r.item == q["measure"]), "inventory")
    if unscoped(ctx) or not scope:
        return decline("no unique inventory for this holder and item")
    row = select(ctx, (r for r in ctx.store.by_kind(Quantity)
                       if r.entity_ref == ctx.query_reference() and r.verb == q["verb"]
                       and r.measure_qualifier == q["measure_qualifier"]
                       and r.provenance.sentence == scope.provenance.sentence
                       and r.provenance.source == scope.provenance.source), "inventory-class")
    if not row:
        return decline("this class is not enumerated in the inventory")
    ctx.log.consumed_inventory_keys.add(scope.key())
    return stated(ctx, row, row.value, "inventory-class", unit=scope.item, supporting=(scope,))


@consumer("stated-cohort", time_scoped=True,
          applicable=lambda s: any(r.kind == "cohort-pair" for r in s.by_kind(BatchEvidence)))
def cohort(ctx):
    q = ctx.query
    pair = select(ctx, (r for r in ctx.store.by_kind(BatchEvidence) if r.kind == "cohort-pair"
                        and r.entity == q["entity"] and r.measure == q["measure"]
                        and ("count" not in q or r.value == float(q["count"]))), "cohort-pair")
    if unscoped(ctx) or not pair:
        return decline("one explicitly contrasted cohort is required")
    label = q.get("counterpart", pair.marker)
    group = select(ctx, (r for r in ctx.store.by_kind(Quantity)
                         if r.entity_ref.head == pair.entity and r.entity_ref.qualifiers == (label,)
                         and r.measure == pair.measure and r.verb == q["verb"]
                         and r.provenance.sentence - pair.provenance.sentence in (
                             (0, 1) if q.get("counterpart") else (0,))), "cohort-members")
    if not group:
        return decline("no stated membership for this cohort")
    ctx.log.consumed_batch_keys.add(pair.key())
    return stated(ctx, group, group.value, "cohort-members", unit=pair.measure, supporting=(pair,))


@consumer("stated-resulting-weight", time_scoped=True)
def resulting_weight(ctx):
    q = ctx.query
    changes = list(ctx.store.by_kind(MeasuredContentChange))
    row = select(ctx, (r for r in changes if r.operation == "set_total" and r.measure == q["unit"]
                       and r.content == q["content"] and r.container == q["container"]
                       and (a := r.provenance.attribution) and a.actor == ctx.query_reference()
                       and ctx.reg.word_in_category(a.predicate, "measured_content_transfer_verb")),
                 "resulting-weight")
    if unscoped(ctx) or not row or len(changes) != 1:
        return decline("the aggregate needs one identified transfer into the requested container")
    return stated(ctx, row, row.value, "resulting-weight", unit=row.measure)


@consumer("stated-stock-size", time_scoped=True)
def stock_size(ctx):
    axes = [r for r in ctx.store.by_kind(RegionEvidence) if r.stage == "opening"
            and r.material == ctx.query["material"] and r.shape == "rectangle"]
    if (unscoped(ctx) or len(axes) != 2 or {r.dimension for r in axes} != {"length", "width"}
            or len({r.provenance.sentence for r in axes}) != 1 or any(r.value <= 0 for r in axes)):
        return decline("one pair of rectangular extents is required")
    ctx.log.consumed_component_keys.update(r.key() for r in axes)
    # Report the pair as given, without choosing which side is longer.
    def extent(row):
        unit = row.unit if row.value == 1 else ctx.reg.singular_to_plural.get(row.unit, row.unit)
        return f"{row.value:g} {unit}"

    return stated(ctx, axes[0], " × ".join(map(extent, axes)), "size", supporting=axes[1:])
