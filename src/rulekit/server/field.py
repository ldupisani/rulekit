"""Read-only projection of reference evidence for the Designer."""
from __future__ import annotations

from ..kernel.event_evidence import ONE_ITEM_PER_RECIPIENT, inferred_from_recipients, predicate_ids, quantity_events
from ..kernel.models.logic import Generic, UnresolvedClassClaim, VerbalPredicate
from ..kernel.model import (
    Atom, BatchEvidence, IndexedPathEvidence, JourneyLeg, JourneySchedule,
    LocationEvent, Price, Relation, SpatialPlacement, VerbalRelation,
)


def field_evidence(result, registry=None):
    """Keep source coordinates, explicit facts and question selection distinct."""
    loci, groups, periods, counts = [], [], [], []

    def count_surface(unit, value):
        if registry is None or value == 1:
            return unit
        return registry.singular_to_plural.get(unit, unit)

    def add(target, f, role, subject, relation, obj, event=None):
        target.append({
            "sentence": f.provenance.sentence, "source": f.provenance.source,
            "assumed": f.provenance.assumption, "role": role, "subject": subject,
            "relation": relation, "object": obj, "event": event,
        })

    def attach_time(row, temporal):
        if temporal:
            row["temporal"] = temporal.to_dict()

    predicates = predicate_ids(result.premises)
    purchase = result.log.purchase_scope
    if purchase:
        intent = dict(sentence=purchase.purpose_sentence, subject=purchase.actor, assumed=False,
                      role="purchase-purpose", relation=purchase.movement, object=purchase.item,
                      event=None, source="measured-purchase-purpose", basis=purchase.basis)
        periods.append(intent)
        if purchase.site:
            loci.append(dict(intent, role="purchase-site", object=purchase.site))
    seen_groups = set()
    for f in result.store.facts:
        reading = f.provenance.class_reading
        group = f.provenance.group_scope
        if group and group.id not in seen_groups:
            seen_groups.add(group.id)
            subject = ", ".join(group.members) or group.cls
            mode = group.selected or "unresolved"
            event = group.event or None
            add(groups, f, "participant-group", subject, group.activity or group.kind, group.predicate, event)
            groups[-1].update(members=list(group.members), cardinality=group.cardinality,
                              distribution=mode, allocation=group.allocation, origin=group.origin,
                              value=getattr(f, "value", None), anchor=group.anchor, site=group.site,
                              polarity=getattr(f, "polarity", True), quantifier=getattr(f, "quantifier", ""))
            if link := f.provenance.retention_scope:
                groups[-1].update(value=None, outcome_event=link.event, site_relation=group.site_relation,
                                  perspective=f.provenance.temporal_perspective)
                add(groups, f, "participant-group", subject, link.activity, link.measure, link.event)
                groups[-1].update(members=list(link.members), cardinality=len(link.members),
                                  distribution=mode, origin=link.origin, value=f.value,
                                  source_event=link.source_event, antecedent=link.antecedent, perspective=link.perspective,
                                  site=link.site, site_relation=link.site_relation, anchor=link.anchor,
                                  completeness=link.selected or "unresolved")
                attach_time(groups[-1], link.temporal)
                attach_time(groups[-2], group.temporal)
                if link.site:
                    add(loci, f, "activity-site", subject, link.site_relation, link.site, link.event)
                    loci[-1].update(distribution=mode, participants=list(link.members), anchor=link.anchor,
                                    activity=link.activity, scope=mode)
                add(periods, f, "group-scope", subject, link.activity, link.anchor, link.event)
                attach_time(periods[-1], link.temporal)
                periods[-1].update(perspective=link.perspective, participants=list(link.members),
                                   source_time_relation=link.ordering,
                                   source_event=link.source_event, distribution=mode)
            if not reading:
                if group.site:
                    role = {"location": "group-location", "activity": "activity-site"}.get(group.kind, "predicate-location")
                    add(loci, f, role, subject, group.site_relation, group.site, event)
                    loci[-1].update(distribution=mode, participants=list(group.members), anchor=group.anchor,
                                    activity=group.activity or group.predicate, scope=mode)
                if group.anchor or group.event:
                    add(periods, f, "group-scope", subject, group.activity, group.anchor, event)
                    attach_time(periods[-1], group.temporal)
                    periods[-1].update(anchor=group.anchor, perspective=f.provenance.temporal_perspective,
                                       distribution=mode, participants=list(group.members))
        if isinstance(f, (Generic, UnresolvedClassClaim)) or (reading and hasattr(f, "cls")):
            # A restriction has a source, never a participant or event coordinate.
            raw = getattr(f, "then_pred", getattr(f, "pred", ""))
            pred = raw if isinstance(raw, VerbalPredicate) else None
            activity = pred.phrase if pred else raw
            alternative = getattr(f, "alternative", "") or getattr(f, "right", "")
            if alternative:
                operator = " xor " if f.exclusive else " or "
                activity = (raw or f.left) + operator + alternative
            scope = f.genericity if isinstance(f, Generic) else (reading and reading.selected) or "unresolved"
            anchor = reading.anchor if reading else ""
            outer = f.polarity if isinstance(f, Generic) else True
            inner = f.predicate_polarity if isinstance(f, Generic) else getattr(f, "polarity", True)
            perspective = f.provenance.temporal_perspective
            detail = " · ".join(filter(None, [
                perspective, scope, anchor, pred.frequency if pred else "", pred.recurrence if pred else "",
            ]))
            add(periods, f, "class-scope", f.cls, activity, detail)
            periods[-1].update(perspective=perspective, genericity=scope, polarity=outer, anchor=anchor,
                               aspect=pred.aspect if pred else "simple",
                               predicate_polarity=inner, frequency=pred.frequency if pred else "",
                               recurrence=pred.recurrence if pred else "")
            origin = reading or f
            for role, relation, site in (("class-location", origin.class_relation, origin.class_site),
                                         ("predicate-location", origin.site_relation, origin.site)):
                if site:
                    add(loci, f, role, f.cls, relation, site)
                    loci[-1].update(scope=detail, activity=activity,
                                    polarity=outer, predicate_polarity=inner)
        elif (isinstance(f, Atom) and isinstance(f.pred, VerbalPredicate)
                and f.provenance.sentence >= 0):
            # These are qualitative scopes. They have no event coordinate
            # and do not add discourse candidates or arbitration decisions.
            pred = f.pred
            detail = " · ".join(filter(None, (
                f.provenance.temporal_perspective, pred.aspect, pred.frequency, pred.recurrence,
            )))
            add(periods, f, "activity-scope", f.entity, pred.phrase, detail)
            periods[-1].update(polarity=f.polarity, perspective=f.provenance.temporal_perspective,
                               aspect=pred.aspect, frequency=pred.frequency, recurrence=pred.recurrence)
            if pred.site:
                add(loci, f, "activity-restriction", f.entity, pred.site_relation, pred.site)
                loci[-1].update(polarity=f.polarity, activity=pred.phrase, scope=detail)
        elif isinstance(f, VerbalRelation) and f.role.startswith("spatial-"):
            add(loci, f, f.role, f.entity, f"{f.verb} {f.prep}", f.obj, f.event)
            loci[-1].update(polarity=f.polarity, indefinite=f.indef_obj)
        elif isinstance(f, LocationEvent):
            add(loci, f, "location-event", f.entity, f.effect, f.place, f.event)
        elif isinstance(f, Atom) and f.site and f.polarity:
            add(loci, f, "role-site", f"{f.entity} ({f.role})", f.site_relation, f.site)
            if f.area:
                add(loci, f, "site-area", f.site, "in", f.area)
        elif isinstance(f, SpatialPlacement):
            add(loci, f, "placement", f.entity, f.relation, f.reference)
        elif isinstance(f, (JourneyLeg, JourneySchedule)):
            add(loci, f, "journey-destination", f.entity, f.mode, f.destination)
        elif isinstance(f, Relation) and f.standard_span and f.provenance.comparison_event:
            event = f.provenance.comparison_event
            unit, duration = f.standard_span
            add(periods, f, "comparison-standard-duration", f.standard_ref.display(), f.verb,
                event.duration, event.event)
            periods[-1].update(duration=duration, unit=unit, compared=f.subject_ref.display(),
                               measure=f.measure)
        elif isinstance(f, IndexedPathEvidence):
            if f.site or f.route:
                add(loci, f, "route", f.entity, f.kind, f.site or f.route)
            if f.index:
                add(periods, f, "checkpoint", f.entity, f.kind, f"{f.index} {f.checkpoint}")
        elif isinstance(f, Price) and purchase and f.provenance.sentence == purchase.quote_sentence:
            add(periods, f, "purchase-quote", purchase.item, "unit price",
                f"{f.value:g} {count_surface(f.measure, f.value)} per {f.per}")
        elif isinstance(f, BatchEvidence):
            if f.kind in {"purchase-cash-opening", "purchase-cash-closing"}:
                add(periods, f, f.kind, f.entity, f.provenance.temporal_perspective,
                    f"{f.value:g} {count_surface(f.measure, f.value)}")
                periods[-1].update(position=f.position, value=f.value, currency=f.measure)
            elif f.kind == "difference-allocation":
                add(periods, f, f.kind, f.entity, "allocated the entire difference to", f.measure)
            elif f.kind == "partition-pool" and f.marker and f.attribute:
                # The activity supplies a frequency and a duration, never
                # an occurrence on a particular date. Keep both on declines.
                add(periods, f, "recurrence", f.entity, f.verb, f.measure)
                periods[-1].update(value=f.value, period=f.marker, surface=count_surface(f.measure, f.value))
                add(periods, f, "activity-duration", f.entity, f.verb, f.measure)
                periods[-1].update(duration=f.per_member, unit=f.attribute,
                                   surface=count_surface(f.attribute, f.per_member))
            elif f.kind == "placement" and f.site_ref and f.site_ref.resolved:
                event = predicates.get(f.event_position)
                destination = f.site_ref.display()
                add(loci, f, "placement-destination", f.entity, f"{f.verb} {f.site_relation}",
                    destination, event)
                loci[-1].update(reference=f.site_ref.to_dict(), measure=f.measure, value=f.value)
                outcome = None
                if f.key() in result.log.consumed_batch_keys:
                    outcome = "selected"
                elif f.key() in result.log.excluded_measurement_keys:
                    outcome = "excluded"
                counts.append({
                    "sentence": f.provenance.sentence, "source": f.provenance.source, "event": event,
                    "entity": f.entity, "verb": f.verb, "measure": f.measure, "value": f.value,
                    "assumed": f.provenance.assumption, "segment": None,
                    "places": [f"{f.site_relation} {destination}"], "times": [],
                    "outcome": outcome, "reason": "Placement event",
                })
            elif f.kind == "census-context":
                add(loci, f, "counting-site", f.entity, f.measure, f.container)
            elif f.kind in {"bill-population", "named-cost-account"} and f.site:
                # Only the introductory activity has a site. The subsequent
                # acquisition and its quotes have independent event anchors.
                event = f.provenance.attribution
                if event and f.site_ref and f.site_ref.resolved and f.site_relation:
                    subject = f.entity or ", ".join(f.members)
                    add(loci, f, "activity-site", subject, f"{event.predicate} {f.site_relation}",
                        f.site_ref.head, predicates.get(f.event_position))
                    loci[-1].update(reference=f.site_ref.to_dict(), position=event.position,
                                    participants=list(f.members), occasion=f.measure)
            elif f.kind == "unit-plan-link" and f.site_ref and f.site_relation:
                add(loci, f, "scheduled-route", f.measure, f.site_relation, f.site)
                loci[-1].update(reference=f.site_ref.to_dict(), qualifier=f.attribute,
                                interval=f.per_member, unit=f.container)
            elif f.kind == "capacity-attendance-plan" and f.site:
                add(loci, f, "placement", f.container, f.site_relation, f.site)
            elif f.kind == "visibility-partition":
                labels = (f.attribute, f.marker)
                for side, label in enumerate(labels):
                    if not label:
                        continue
                    share = 1 - f.value if side else f.value
                    add(groups, f, "remainder" if side else "share", f.measure,
                        f"{share:.6g}", label)
                    groups[-1].update(observer=f.entity, fraction=share, boundary=f.container,
                                      visibility=f.sign * (-1 if side else 1))
                    if f.container:
                        add(loci, f, "boundary", f.measure, label, f.container)
            elif f.kind in {"indexed-relation", "indexed-performance"}:
                label = f.attribute if f.kind == "indexed-relation" else f.marker
                add(periods, f, "period", f.entity, f.verb, label)
            elif f.kind == "share" and f.marker:
                add(groups, f, "group", f.entity, f.marker, f.measure)

    scope = result.log.event_scope
    for row in quantity_events(result.premises, result.store):
        q = row.quantity
        if not row.event and not q.time:
            continue
        decision = next((d for d in scope.decisions if d.row.quantity == q), None) if scope else None
        event = q.provenance.attribution
        places = [f"{r.prep} {r.obj}" for r in row.relations
                  if r.role.startswith("spatial-") and r.polarity]
        if event and event.site:
            site = event.site
            places.append(f"{event.site_preposition} {site.head}")
            add(loci, q, "spatial-location", q.entity, f"{q.verb} {event.site_preposition}",
                site.head, row.event)
            loci[-1].update(reference=site.to_dict())
        if q.provenance.temporal or (event and event.period and q.time):
            add(periods, q, "period", q.entity, q.verb, q.time, row.event)
            attach_time(periods[-1], q.provenance.temporal)
        if event and event.recipient_count is not None and event.recipient:
            add(groups, q, "recipient", q.entity, q.verb, event.recipient.head, row.event)
            groups[-1].update(value=event.recipient_count, reference=event.recipient.to_dict())
        counts.append({
            "sentence": q.provenance.sentence, "event": row.event, "segment": q.segment,
            "assumed": q.provenance.assumption, "source": q.provenance.source,
            "entity": q.entity, "verb": q.verb, "measure": q.measure, "value": q.value,
            "times": sorted(row.moments),
            "places": list(dict.fromkeys(places)),
            "outcome": decision.outcome if decision else None,
            "reason": decision.reason if decision else "",
        })
        if inferred_from_recipients(q):
            counts[-1]["assumption"] = ONE_ITEM_PER_RECIPIENT
    if purchase:
        for expense in purchase.expenses:
            excluded = expense.deduction is None
            periods.append(dict(sentence=expense.sentence, role="purchase-expense", subject=expense.actor,
                                relation="separate payment" if excluded else "other payment",
                                object=f"{expense.value:g} {count_surface(expense.currency, expense.value)}",
                                event=None, source="purchase-ledger", assumed=False, item=expense.item,
                                deduction=expense.deduction))
        periods.sort(key=lambda row: row["sentence"])
    return {"loci": loci, "groups": groups, "periods": periods, "counts": counts,
            "failure": scope.failure if scope else ""}
