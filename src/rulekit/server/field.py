"""Read-only projection of reference evidence for the Designer."""
from __future__ import annotations

from ..kernel.event_evidence import ONE_ITEM_PER_RECIPIENT, inferred_from_recipients, predicate_ids, quantity_events
from ..kernel.models.logic import Generic, UnresolvedClassClaim, VerbalPredicate
from ..kernel.model import (
    Atom, BatchEvidence, IndexedPathEvidence, JourneyLeg, JourneySchedule,
    LocationEvent, Relation, SpatialPlacement, VerbalRelation,
)


def field_evidence(result):
    """Keep source coordinates, explicit facts and question selection distinct."""
    loci, groups, periods, counts = [], [], [], []

    def add(target, f, role, subject, relation, obj, event=None):
        target.append({
            "sentence": f.provenance.sentence, "source": f.provenance.source,
            "assumed": f.provenance.assumption, "role": role, "subject": subject,
            "relation": relation, "object": obj, "event": event,
        })

    predicates = predicate_ids(result.premises)
    for f in result.store.facts:
        if isinstance(f, (Generic, UnresolvedClassClaim)):
            # A restriction has a source, never a participant or event coordinate.
            pred = f.pred if isinstance(f.pred, VerbalPredicate) else None
            activity = pred.phrase if pred else f.pred
            scope = f.genericity if isinstance(f, Generic) else "unresolved"
            outer, inner = f.polarity, getattr(f, "predicate_polarity", True)
            perspective = f.provenance.temporal_perspective
            detail = " · ".join(filter(None, [
                perspective, scope, pred.frequency if pred else "", pred.recurrence if pred else "",
            ]))
            add(periods, f, "class-scope", f.cls, activity, detail)
            periods[-1].update(perspective=perspective, genericity=scope, polarity=outer,
                               predicate_polarity=inner, frequency=pred.frequency if pred else "",
                               recurrence=pred.recurrence if pred else "")
            for role, relation, site in (("class-location", f.class_relation, f.class_site),
                                         ("predicate-location", f.site_relation, f.site)):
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
        elif isinstance(f, BatchEvidence):
            if f.kind == "census-context":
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
        if event and event.period and q.time:
            add(periods, q, "period", q.entity, q.verb, q.time, row.event)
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
    return {"loci": loci, "groups": groups, "periods": periods, "counts": counts,
            "failure": scope.failure if scope else ""}
