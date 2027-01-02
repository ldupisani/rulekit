"""Read an explicitly asserted value with its original evidence and scope."""
from __future__ import annotations

from . import ConsumerContext, consumer
from .. import deixis
from ..answer import Answer, AnswerProof, ProofStep, SemanticNode
from ..dimensions import conversion_factor
from ..evaluate import evaluate
from ..model import (BatchEvidence, Goal, MeasuredComponent, MeasuredContentChange,
                     Quantity, RegionEvidence, ResourceAllocation, ResourceBalance)
from ..reference_identity import constrains, reference_from_unit, resolve_reference
from ..source_coverage import uncovered_units
from ..temporal import supported_by_auxiliary


def decline(reason):
    return Answer("decline", None, reason)


def unscoped(ctx):
    """Extra question material might name a competing time, place or condition."""
    return (not ctx.match or not ctx.question or ctx.store.collisions or ctx.store.quarantined
            or any(p.assumption for p in ctx.premises)
            or any(f.provenance.assumption for f in ctx.store.facts)
            or uncovered_units(ctx.question, ctx.match.consumed))


def select(ctx, candidates, role):
    """Keep repeated occurrences distinct even when their values are equal."""
    bound = deixis.resolve(
        [deixis.Referent(deixis.DISCOURSE, row.key(), payload=row,
                         sentence=row.provenance.sentence) for row in candidates],
        deixis.Origo(sentence=ctx.question.sentence_index), deixis.constant,
        dimension=deixis.DISCOURSE, journal=ctx.log.journal, source="ask/" + role,
    )
    return bound.payload if bound else None


def scoped_measurements(ctx, kind, *, entity=None):
    """Keep same-property competitors. Exclude only known other referents or times."""
    from ..temporal import factual_perspective, finite_source_agrees, logic_perspective

    copula = ctx.match.slots.get("be") if ctx.match else None
    rows = []
    for row in ctx.store.by_kind(BatchEvidence):
        if row.kind != kind:
            continue
        if copula and not finite_source_agrees(ctx, row, copula.surface):
            raw = row.provenance.temporal_perspective
            actual = factual_perspective(raw, ctx.reg) or logic_perspective(raw, ctx.reg)
            wanted = factual_perspective(copula.surface, ctx.reg)
            if (not row.provenance.modal and not row.provenance.assumption
                    and actual and wanted and actual != wanted):
                ctx.log.excluded_measurement_keys.add(row.key())
        elif entity and row.entity != entity:
            ctx.log.excluded_measurement_keys.add(row.key())
        else:
            rows.append(row)
    return rows


def stated(ctx, row, value, role, *, unit="", factor=1, supporting=()):
    detail = f"Explicit {role} in sentence {row.provenance.sentence + 1}"
    kind = "text" if isinstance(value, str) else "number"
    if kind == "number":
        if factor == 1:
            value = evaluate("value", {"value": value}, ctx.log, source=role)
        else:
            value = evaluate("value * factor", {"value": value, "factor": factor}, ctx.log, source=role)
    result = SemanticNode("stated-value", (("value", value), ("unit", unit)))
    proof = AnswerProof(SemanticNode("stated", (("role", role),)), (
        ProofStep("inference/stated-value", result, (row, *supporting), detail),
    ))
    return Answer(kind, value, detail, proof)


@consumer("stated-recipients", time_scoped=True)
def recipients(ctx):
    q = ctx.query
    if unscoped(ctx):
        return decline("a recipient count needs one supported transfer")
    audiences = [r for r in ctx.store.by_kind(BatchEvidence) if r.kind == "transfer-audience"]
    matching = [r for r in audiences if r.entity_ref == ctx.query_reference() and r.verb == q["verb"]
                and r.container == q["item"] and r.marker == q["period"] and r.measure == q["people"]
                and supported_by_auxiliary(r, ctx.match.slots["aux"].surface, ctx.reg)]
    # The question names the bare class. Counting that group never
    # requires guessing its possessor or the number of goods per member.
    matching.extend(r for r in ctx.store.by_kind(Quantity)
                    if r.entity_ref == ctx.query_reference() and r.verb == q["verb"]
                    and r.measure == q["item"] and r.time == q["period"]
                    and (a := r.provenance.attribution) and a.recipient_count is not None
                    and a.recipient and a.recipient.head == q["people"]
                    and (not r.provenance.temporal_perspective
                         or supported_by_auxiliary(r, ctx.match.slots["aux"].surface, ctx.reg)))
    row = select(ctx, matching, "recipient-count")
    if not row or not float(row.provenance.attribution.recipient_count).is_integer():
        return decline("no unique counted audience for the requested transfer and period")
    if audiences:
        if any(a.entity_ref != ctx.query_reference() or a.container != q["item"] or a.verb != q["verb"]
               or a.measure != q["people"] for a in audiences):
            return decline("the recipient groups must describe the same transfer series")
        ctx.log.consumed_batch_keys.update(a.key() for a in audiences)
    return stated(ctx, row, row.provenance.attribution.recipient_count, "recipient-count", unit=q["people"])


def _measurement(row):
    if isinstance(row, MeasuredComponent) and not row.reference:
        return row.component, row.measure
    if (isinstance(row, RegionEvidence) and not row.shape
            and (row.stage == "opening" or row.stage == "removal" and row.provenance.attribution)):
        return row.material, row.unit
    if isinstance(row, MeasuredContentChange) and row.operation == "add_quantity":
        return row.content, row.measure
    if isinstance(row, BatchEvidence):
        if row.kind == "content-opening-amount":
            return row.attribute, row.measure
        if row.kind == "measured-item-amount":
            return row.container, row.measure
    return None


def has_measurement(store):
    return any(_measurement(row) for row in store.facts)


@consumer("stated-measure", applicable=has_measurement, time_scoped=True)
def measured(ctx):
    if any(b.kind == "measured-item-relative" for b in ctx.store.by_kind(BatchEvidence)):
        from .measured_quote_total import order_line
        return order_line(ctx, "amount")
    if unscoped(ctx):
        return decline("the measured event has an unresolved restriction")
    actor = ctx.query_reference("actor")
    target = ctx.query_reference("material")
    destination = ctx.match.slots.get("destination")
    rows = [r for r in ctx.store.facts if _measurement(r)]
    identity = resolve_reference(actor, (a.actor for r in rows
                                 if (a := r.provenance.attribution) and a.actor))
    if identity is None:
        return decline("the measured subject is missing or ambiguous")
    candidates = []
    for row in rows:
        event = row.provenance.attribution
        if not event or not event.subject or not event.actor:
            return decline("an amount has no predicate-bound participants")
        if (event.actor != identity or event.predicate != ctx.query["predicate"]
                or not constrains(target, event.subject)):
            continue
        if destination:
            place = reference_from_unit(destination)
            if place.described or not place.resolved or getattr(row, "container", None) != place.head:
                continue
        candidates.append(row)
    row = select(ctx, candidates, "measured-occurrence")
    if not row:
        return decline("one stated measurement must match all requested roles")
    material, source = _measurement(row)
    if (
        isinstance(row, BatchEvidence)
        and row.kind == "content-opening-amount"
        and any(
            mc.container == identity.head and mc.provenance.sentence > row.provenance.sentence
            for mc in ctx.store.by_kind(MeasuredContentChange)
        )
    ):
        from dataclasses import replace
        from .container_content_state import consume as container_state_consume

        sub_query = dict(ctx.query)
        sub_query.pop("actor", None)
        sub_query.pop("predicate", None)
        sub_query["container"] = identity.head
        sub_query["content"] = material
        sub_match = ctx.match
        if sub_match is not None and "actor" in sub_match.slots:
            new_slots = {k: v for k, v in sub_match.slots.items() if k != "actor"}
            new_slots["container"] = sub_match.slots["actor"]
            sub_match = replace(sub_match, slots=new_slots)
        return container_state_consume(replace(ctx, query=sub_query, match=sub_match))
    from ..model import Predication, VerbalRelation

    counted_change_sentences = (
        {q.provenance.sentence for q in ctx.store.by_kind(Quantity)}
        | {mc.provenance.sentence for mc in ctx.store.by_kind(MeasuredContentChange)}
        | {
            re.provenance.sentence
            for re in ctx.store.by_kind(RegionEvidence)
            if re.stage == "removal"
        }
    )
    target_heads = {identity.head, material}

    def _is_uncounted_loss(verb: str) -> bool:
        return (
            ctx.reg.word_in_category(verb, "content_loss_verb")
            or ctx.reg.word_in_category(verb, "uncounted_quantity_change_verb")
            or ctx.reg.word_in_category(verb, "container_filling_verb")
        )

    if any(
        q.provenance.sentence != row.provenance.sentence
        and q.entity != identity.head
        and not q.is_state
        and (
            q.measure_qualifier == material
            or (q.content_ref is not None and q.content_ref.head == material)
            or str(q.measure).split("[", 1)[0] == material
        )
        and (
            ctx.reg.word_in_category(q.verb, "lose")
            or ctx.reg.word_in_category(q.verb, "content_loss_verb")
            or ctx.reg.word_in_category(q.verb, "content_addition_verb")
        )
        for q in ctx.store.by_kind(Quantity)
    ):
        return decline("container holding may have been altered by an unlinked substance removal")

    if any(
        p.polarity
        and p.provenance.sentence != row.provenance.sentence
        and p.provenance.sentence not in counted_change_sentences
        and _is_uncounted_loss(p.verb)
        and (
            p.subject in target_heads
            or (p.dobj and p.dobj.split()[-1] in target_heads)
        )
        for p in ctx.store.by_kind(Predication)
    ) or any(
        vr.polarity
        and vr.provenance.sentence != row.provenance.sentence
        and vr.provenance.sentence not in counted_change_sentences
        and (_is_uncounted_loss(vr.verb) or vr.role == "source-holding-contested")
        and (
            vr.entity in target_heads
            or (vr.obj and vr.obj.split()[-1] in target_heads)
        )
        for vr in ctx.store.by_kind(VerbalRelation)
    ):
        return decline("container holding was altered by an uncounted loss or change")
    unit = ctx.query["unit"]
    family = "component_measure" if isinstance(row, MeasuredComponent) else "resource_measure_unit"
    # A resource or component can carry several physical dimensions.
    # An ounce shared by two tables cannot turn volume into mass.
    source_dimensions = {d for d in ctx.reg.dimension_categories if ctx.reg.word_in_category(source, d)}
    shared = {d for d in source_dimensions if ctx.reg.word_in_category(unit, d)}
    if source_dimensions and not shared:
        return decline("no licensed measurement conversion for this substance")
    category = next(iter(shared)) if len(shared) == 1 else family
    factor = conversion_factor(ctx.reg, source, unit, category=category)
    if material != target.head or factor is None:
        return decline("no licensed measurement conversion for this substance")
    # Account for the entire typed selection. Only the selected row supplies
    # an operand. Distinct actors, substances and predicates are out of scope.
    for other in rows:
        if isinstance(other, (RegionEvidence, MeasuredComponent)):
            ctx.log.consumed_component_keys.add(other.key())
        if isinstance(other, BatchEvidence):
            ctx.log.consumed_batch_keys.add(other.key())
    if isinstance(row, MeasuredComponent):
        for comparison in ctx.store.by_kind(MeasuredComponent):
            if (comparison.provenance.sentence == row.provenance.sentence
                    and comparison.entity == row.entity and comparison.reference
                    and comparison.component != row.component):
                ctx.log.consumed_component_keys.add(comparison.key())
    return stated(ctx, row, row.value, "measurement", unit=unit, factor=factor)


@consumer("stated-goal", time_scoped=True)
def goal(ctx):
    q = ctx.query
    if unscoped(ctx):
        return decline("the target needs an unambiguous goal")
    row = select(ctx, (
        g for g in ctx.store.by_kind(Goal)
        if (g.entity, g.measure, g.verb) == (q["entity"], q["measure"], q["verb"])
        and (not g.provenance.temporal_perspective or supported_by_auxiliary(
            g, q.get("evidence_temporal_perspective"), ctx.reg))
        and (a := g.provenance.attribution) and a.predicate == q.get("action", q["verb"])
        and a.actor == ctx.query_reference() and a.subject == ctx.query_reference("measure")
    ), "goal")
    if not row:
        return decline("no unique target was stated for this participant and action")
    return stated(ctx, row, row.value, "goal", unit=row.measure)


@consumer("stated-budget", time_scoped=True)
def budget(ctx):
    q = ctx.query
    if unscoped(ctx) or not q.get("entity"):
        return decline("the allocation needs an unambiguous owner")
    balances = list(ctx.store.by_kind(ResourceBalance))
    row = select(ctx, (
        b for b in balances if b.stage == "opening" and b.entity == q["entity"]
        and b.account == q["account"] and b.qualifier == q.get("qualifier", "")
    ), "budget")
    if not row:
        return decline("one explicitly attributed opening allocation is required")
    if has_uncounted_entity_mutation(
        ctx,
        row.entity,
        None,
        row.provenance.sentence,
        source_assumption=row.provenance.assumption,
        extra_entities=(row.account,),
    ):
        return decline("stated budget was altered by an uncounted change")
    for allocation in ctx.store.by_kind(ResourceAllocation):
        if (allocation.provenance.sentence == row.provenance.sentence
                and allocation.head_span == row.allocation_span and not allocation.period):
            ctx.log.consumed_resource_balance_keys.add(allocation.key())
    ctx.log.consumed_resource_balance_keys.add(row.key())
    return stated(ctx, row, row.value, "budget", unit=row.measure)


@consumer("container-capacity", time_scoped=True)
def container_capacity(ctx):
    """Read the maximum for the identified individual or whole population."""
    from ..model import GroupTotal
    from ..source_coverage import quantity_source_units
    from ..temporal import PRESENT, logic_perspective
    from ..synthesizers.containers import capacity_population

    q = ctx.query
    if unscoped(ctx):
        return decline("capacity requires a complete, unambiguous scope")
    if "requested_count" not in q and not q.get("verb"):
        from ..transfers_and_fills import capacity_answer, select_container_lot
        lot = select_container_lot(ctx, q["entity"], q["measure"])
        if lot is not None:
            each = q.get("per_container") == "true"
            if not each and q["entity_number"] != "plural":
                return decline("a purchased group does not identify one definite container")
            return capacity_answer(ctx, lot, each=each)
    row = select(ctx, (r for r in ctx.store.by_kind(BatchEvidence)
                       if r.kind == "container-capacity" and r.entity_ref == ctx.query_reference()
                       and r.measure == q["measure"]), "container-capacity")
    if (not row or not float(row.value).is_integer()
            or q.get("verb") and (row.verb != q["verb"]
                                  or logic_perspective(row.provenance.temporal_perspective, ctx.reg,
                                                       singular=row.entity_number == "singular") != PRESENT)):
        return decline("no unique capacity for that container and content")
    if q.get("per_container") == "true":
        if row.marker != "distributive":
            return decline("a capacity for the group or one instance does not establish a uniform capacity")
        ctx.log.consumed_batch_keys.add(row.key())
        return stated(ctx, row, row.value, row.kind, unit=row.measure)
    if "requested_count" in q:
        if row.marker != "distributive":
            return decline("a definite single-venue capacity cannot be scaled to multiple units")
        req = ctx.query_number("requested_count")
        if req <= 0 or not float(req).is_integer():
            return decline("requested container count must be a positive integer")
        stock = capacity_population(ctx.store, row, ctx.reg)
        if stock is not None:
            if abs(stock.value - float(req)) > 1e-9:
                return decline("requested container count conflicts with stated population")
            source = next((r for r in ctx.premises if r.sentence_index == stock.provenance.sentence), None)
            if source is None:
                return decline("the stated population needs a recoverable source")
            heads = [u for u in source.units if u.sense() == "verb"]
            if len(heads) != 1 or logic_perspective(heads[0].surface, ctx.reg) != PRESENT:
                return decline("the current container population must be established")
            if uncovered_units(source, stock.provenance.footprint or quantity_source_units(source, stock, ctx.reg)):
                return decline("the container population has an unresolved restriction")
        val = evaluate(f"{req} * {row.value}", {}, ctx.log, source="requested-container-capacity")
        ctx.log.consumed_batch_keys.add(row.key())
        evidence = (stock, row) if stock is not None else (row,)
        return Answer(
            "number", val,
            f"{req:g} {row.entity} × {row.value:g} {row.measure} per {row.entity}",
            AnswerProof(SemanticNode("capacity", (("container", row.entity),)), (
                ProofStep("inference/requested-capacity",
                          SemanticNode("quantity", (("value", val), ("unit", row.measure))),
                          evidence, "Multiply the requested container count by its per-container capacity"),
            )),
        )
    if row.marker == "definite" and row.entity_number == q["entity_number"]:
        ctx.log.consumed_batch_keys.add(row.key())
        return stated(ctx, row, row.value, row.kind, unit=row.measure)
    if row.marker != "distributive" or q["entity_number"] != "plural":
        return decline("individual and aggregate capacity require the same population")
    stock = capacity_population(ctx.store, row, ctx.reg)
    total = select(ctx, (t for t in ctx.store.by_kind(GroupTotal)
                         if t.scope == row.entity and t.measure == row.measure and t.restricted
                         and t.provenance.modal), "aggregate-capacity")
    if not stock or not total:
        return decline("a per-container capacity needs one matching population")
    source = next((r for r in ctx.premises if r.sentence_index == stock.provenance.sentence), None)
    if source is None:
        return decline("the stated population needs a recoverable source")
    heads = [u for u in source.units if u.sense() == "verb"]
    if len(heads) != 1 or logic_perspective(heads[0].surface, ctx.reg) != PRESENT:
        return decline("the current container population must be established")
    if uncovered_units(source, stock.provenance.footprint or quantity_source_units(source, stock, ctx.reg)):
        return decline("the container population has an unresolved restriction")
    ctx.log.consumed_batch_keys.add(row.key())
    return Answer("number", total.value, "the stated capacity times the matching container count",
                  AnswerProof(SemanticNode("capacity", (("container", row.entity),)), (
                      ProofStep("inference/aggregate-capacity",
                                SemanticNode("quantity", (("value", total.value), ("unit", row.measure))),
                                (stock, row), "Multiply the population by its per-container capacity"),
                  )))


def owns_measurement(ctx, row, *, requested=None):
    """A named property can use one matching occurrence in the requested world."""
    source = row.provenance
    local = [s for s in ctx.premises if s.assumption]
    if local and (len(local) != 1 or local[0].sentence_index != source.sentence
                  or not ctx.owns_local(source)):
        return False
    if source.assumption and not local:
        return False
    if requested is None and ctx.ask and ctx.ask.question_subject:
        requested = ctx.match.slots.get(ctx.ask.question_subject)
    if requested is None:
        return True
    # A new indefinite in the question cannot pick an arbitrary earlier
    # instance of its class. An attached measurement can introduce it.
    index = ctx.question.units.index(requested)
    if index and ctx.reg.unit_in_category(ctx.question.units[index - 1], "indefinite_article"):
        if not local or not local[0].attachment_reader:
            return False
        # Two independent indefinites introduce two possible individuals.
        if ctx.reg.unit_in_category(local[0].units[0], "indefinite_article"):
            return False
    if not 0 <= source.sentence < len(ctx.premises):
        return False
    sentence = ctx.premises[source.sentence]
    heads = [o.target for unit in sentence.units if unit.sense() == "verb"
             for o in unit.obligations() if o.need == "subject" and hasattr(o.target, "features")]
    return len(heads) == 1 and constrains(reference_from_unit(requested), reference_from_unit(heads[0]))


def has_uncounted_entity_mutation(
    ctx: ConsumerContext,
    entity: str,
    entity_ref,
    source_sentence: int,
    *,
    source_assumption: bool = False,
    metric_categories: tuple[str, ...] = (),
    extra_entities: tuple[str, ...] = (),
) -> bool:
    """Detect an uncounted quantity/dimension mutation on a measured entity or
    one of its pack-declared metric nouns in another narrative sentence.
    Question-local assumptions (split-ask hypotheticals) remain isolated from
    unrelated document narrative."""
    if source_assumption:
        return False
    from ..model import Predication, Quantity, VerbalRelation

    targets = {entity, *(e for e in extra_entities if e)}
    counted_sentences = {
        q.provenance.sentence for q in ctx.store.by_kind(Quantity)
        if q.entity in targets
    }

    def _is_mutation_verb(verb_name: str) -> bool:
        return (
            ctx.reg.word_in_category(verb_name, "uncounted_quantity_change_verb")
            or ctx.reg.word_in_category(verb_name, "multiplicative_state_mutation_verb")
        )

    def _matches_target(name: str | None) -> bool:
        if not name:
            return False
        if name in targets:
            return True
        if any(ctx.reg.word_in_category(name, cat) for cat in metric_categories):
            return True
        raw_head = name.split()[-1]
        head = ctx.reg.plural_to_singular.get(raw_head, raw_head)
        return any(
            ctx.reg.word_in_category(head, cat) or ctx.reg.word_in_category(raw_head, cat)
            for cat in metric_categories
        )

    return any(
        p.polarity
        and not p.provenance.assumption
        and p.provenance.sentence != source_sentence
        and p.provenance.sentence not in counted_sentences
        and _is_mutation_verb(p.verb)
        and (
            _matches_target(p.subject)
            or (entity_ref is not None and p.subject_ref == entity_ref)
            or _matches_target(p.dobj)
        )
        for p in ctx.store.by_kind(Predication)
    ) or any(
        vr.polarity
        and not vr.provenance.assumption
        and vr.provenance.sentence != source_sentence
        and vr.provenance.sentence not in counted_sentences
        and _is_mutation_verb(vr.verb)
        and (_matches_target(vr.entity) or _matches_target(vr.obj))
        for vr in ctx.store.by_kind(VerbalRelation)
    )


def unique_motion_interval(ctx, entity):
    """Keep every competing travel rate. Require one declared interval reader."""
    from ..model import Rate

    rows = [row for row in ctx.store.by_kind(Rate) if row.entity == entity
            and ctx.reg.word_in_category(row.verb, "distance_travel_predicate")]
    if len(rows) != 1:
        return None
    row, = rows
    if (row.occurrence is None or row.numerator is None or row.denominator is None
            or row.provenance.modal or not any(rule.id == row.provenance.source
                                               and "physics" in rule.question_consumers
                                               for rule in ctx.reg.subject_premises)):
        return None
    return row


def property_result(subject, quantity, value, reason, *, source=None, detail=""):
    """Keep the precise measurement occurrence on the derived answer."""
    node = SemanticNode("derived-property", (("subject", subject), ("property", quantity)))
    step = ProofStep("derived-property", node, (source,) if source else (), detail=detail or reason)
    return Answer("number", value, reason, AnswerProof(node, (step,)))


def placement_answer(ctx, placements):
    """Recall one destination event or project an isolated resulting inventory."""
    from ..answer import AnswerAssumption
    from ..temporal import finite_source_agrees, logic_perspective

    q = ctx.query
    inventory = bool(q.get("place_fallback_entity"))
    if unscoped(ctx) or q.get("measure_qualifier"):
        return decline("the placement has unresolved scope")
    destination = ctx.query_reference() if inventory else ctx.query_reference("site")
    if not destination or not destination.resolved:
        return decline("the destination is not identified")

    def matches(row):
        if (row.provenance.modal or row.site_ref != destination or row.measure != q["measure"]
                or not row.entity_ref or not row.entity_ref.resolved):
            return False
        if inventory:
            return True
        return (row.entity_ref == ctx.query_reference() and row.verb == q["verb"]
                and finite_source_agrees(ctx, row, q.get("evidence_temporal_perspective")))

    row = select(ctx, filter(matches, placements), "placement")
    if not row:
        return decline("no unique placement matches the requested participants and time")
    if not inventory:
        ctx.log.consumed_batch_keys.add(row.key())
        ctx.log.excluded_measurement_keys.update(r.key() for r in placements if r is not row)
        return stated(ctx, row, row.value, "placement", unit=row.measure)

    # A place question supplies neither an opening balance nor a history.
    # Admit one isolated event, never competing stock or a backwards projection.
    verb = ctx.match.slots["verb"]
    if (len(ctx.premises) != 1 or len(ctx.store.facts) != 1
            or not ctx.reg.unit_in_category(verb, "present_copula")
            or not ctx.reg.unit_in_category(ctx.match.slots["prep"], "quantity_location_preposition")
            or not logic_perspective(row.provenance.temporal_perspective, ctx.reg,
                                     singular=row.entity_number == "singular")):
        return decline("a unique present inventory cannot be projected from the placement")
    ctx.log.consumed_batch_keys.add(row.key())
    value = evaluate("value", {"value": row.value}, ctx.log, source="placement")
    assumption = AnswerAssumption(
        "placement-complete-contents",
        "All placed items remain in the container and there are no other items of that kind.",
        (row.provenance.sentence,),
    )
    return Answer("number", value, "Resulting contents after one placement", assumptions=(assumption,))
