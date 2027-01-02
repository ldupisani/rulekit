"""Close dependent stock, pooling and adjacent-period quantity accounts."""

from math import isfinite

from ....kernel.affine_graph import AffineError, AffineGraph
from ....kernel.answer import Answer, AnswerAssumption
from ....kernel.composition_evidence import closed_evidence, finish_batch_answer
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.event_evidence import predicate_ids
from ....kernel.evidence_contract import Evidence
from ....kernel.learn import bound_unit
from ....kernel.model import (
    BatchEvidence,
    Before,
    CommercialTerm,
    Expenditure,
    Predication,
    Quantity,
    VerbalRelation,
)
from ....kernel.ordinals import ordinal_index
from ....kernel.reference_identity import constrains, reference_from_unit
from ....kernel.resource_equations import resource_residual
from ....kernel.source_coverage import quantity_ledger_source_units


def _uncounted_purchase_expense(target, expense):
    return (target.event_position is not None and target.event_position == expense.event_position
            and (expense.entity, expense.verb, expense.item) == (target.subject, target.verb, target.dobj)
            and expense.complete and not expense.qualifier
            and all(x is None for x in (expense.value, expense.quantity, expense.lot_quantity, expense.unit_price)))


def _purchase_annotations(ctx, quantities):
    """Admit locations and explicit event ordering only for their stated occurrence."""
    encounters = [p for p in ctx.store.by_kind(Predication)
                  if p.provenance.attribution and p.provenance.attribution.event_kind == "encounter"]
    sites = [p for p in ctx.store.by_kind(VerbalRelation) if p.role == "spatial-location" and p.polarity]
    orders = list(ctx.store.by_kind(Before))
    ids = {}
    if sites or orders:
        ids = predicate_ids(ctx.premises)
        for site in sites:
            if not any(ids.get(q.event_position) == site.event and q.verb == site.verb
                       and q.entity == site.entity for q in quantities):
                return None, {}
        links = {(ids[q.event_position], ids[p.event_position])
                 for q in quantities for p in encounters
                 if q.event_position in ids and p.event_position in ids and q.entity_ref == p.subject_ref}
        if any((order.earlier, order.later) not in links for order in orders):
            return None, {}
    places = {q.event_position: {s.obj for s in sites if ids.get(q.event_position) == s.event}
              for q in quantities if sites}
    return [*encounters, *sites, *orders], places


_INCREMENTAL_RATES = {"incremental-ratio", "incremental-unit-rate"}


_QUANTITY_OPERATIONS = (
    ("pool", Evidence(("qualified-pool", "qualified-relative", "stock-comparison"), ())),
    ("incremental", Evidence(tuple(sorted(_INCREMENTAL_RATES)), ())),
    ("periods", Evidence(("previous-period-relative",), ())),
    ("collection-deposit", Evidence(("relative-period-deposit", "relative-period-stock-inflow"), ())),
)
_SOURCE_FACTS = ("Before", "CommercialTerm", "Expenditure", "Predication", "Quantity", "VerbalRelation")


@consumer("purchased-container-total", account_descriptions=True, batch_kinds=(), fact_kinds=_SOURCE_FACTS,
          branch="operation", cases=_QUANTITY_OPERATIONS)
@consumer(
    "dependent-quantity-total", account_descriptions=True, batch_kinds=(), fact_kinds=_SOURCE_FACTS,
    branch="operation", cases=_QUANTITY_OPERATIONS,
    applicable=lambda store: any(
        r.kind in {*_INCREMENTAL_RATES, "qualified-pool", "previous-period-relative", "relative-period-stock-inflow"}
        for r in store.by_kind(BatchEvidence)
    ),
    applicable_kinds=(
        "incremental-ratio", "incremental-unit-rate", "previous-period-relative",
        "qualified-pool", "relative-period-stock-inflow",
    ),
)
def consume(ctx):
    if ctx.query["operation"] == "pool":
        from .relative_stock import relative_stock
        return relative_stock(ctx, sharing=True)
    if ctx.query["operation"] == "collection-deposit":
        return _collection_deposit(ctx)
    def decline(reason):
        return Answer("decline", None, reason)

    rows = list(ctx.store.by_kind(BatchEvidence))
    observed = list(ctx.store.by_kind(Quantity))
    terms = list(ctx.store.by_kind(CommercialTerm))
    quantities = list(observed)
    if terms and ctx.query["operation"] != "periods":
        return decline(
            "an additional commercial term lies outside the quantity account"
        )
    for term in terms:
        reading = next(
            r for r in ctx.premises if r.sentence_index == term.provenance.sentence
        )
        verbs = [
            u
            for u in reading.units
            if u.sense() == "verb"
            and ctx.reg.word_in_category(u.features.get("lemma", ""), "sell")
        ]
        periods = [
            u
            for u in reading.units
            if ctx.reg.word_in_category(u.features.get("lemma", ""), "duration_measure")
            and u.features.get("qualifier")
        ]
        subject = bound_unit(verbs[0], "subject") if len(verbs) == 1 else None
        if (
            term.basis != "basket-count"
            or term.measure
            or term.qualifier
            or subject is None
            or len(periods) != 1
            or reference_from_unit(subject).head != term.entity
            or periods[0].features.get("lemma") != term.period
        ):
            return decline(
                "a commercial count needs an explicit participant and reporting period"
            )
        quantities.append(
            Quantity(
                provenance=term.provenance,
                entity=term.entity,
                entity_ref=reference_from_unit(subject),
                measure=term.item,
                value=term.value,
                verb=verbs[0].features["lemma"],
                time=periods[0].surface.casefold(),
            )
        )
    assumptions = ()
    facts = rows + observed + terms
    operands = [(q, [q.value]) for q in quantities]
    covered = {}
    for reading in ctx.premises:
        local = [q for q in observed if q.provenance.sentence == reading.sentence_index]
        if local:
            footprint = quantity_ledger_source_units(reading, local, ctx.reg)
            if not footprint:
                return decline(
                    "each observed stock or period count needs its complete source clause"
                )
            covered[reading.sentence_index] = footprint
    if any(
        not isfinite(q.value) or q.value < 0 or not float(q.value).is_integer()
        for q in quantities
    ):
        return decline("observed discrete stocks must be nonnegative whole counts")
    mode = ctx.query["operation"]
    if mode == "incremental":
        annotations, places = _purchase_annotations(ctx, observed)
        if annotations is None:
            return decline("the purchase context needs an identified event")
        facts.extend(annotations)
        targets = [p for p in ctx.store.by_kind(Predication) if p not in annotations]
        expenses = list(ctx.store.by_kind(Expenditure))
    if mode == "incremental" and not rows and ctx.query.get("verb"):
        if ctx.query.get("component") == "additional":
            return decline("the purchase account must distinguish additional containers from the opening purchase")
        who = reference_from_unit(ctx.match.slots["who"])
        item = reference_from_unit(ctx.match.slots["item"])
        # Per-package prices carry a literal lot count on the expense.
        # Never infer a count by dividing money, or conflate a lot with
        # the number of objects inside it.
        if expenses and not (targets or quantities or annotations):
            from ....kernel.evidence_selection import select, stated, unscoped
            lot = select(ctx, (e for e in expenses if e.basis == "purchase"
                               and e.entity == who.head and e.verb == ctx.query["verb"]
                               and e.lot_measure == ctx.query["measure"] and e.item == item.head
                               and not e.qualifier and e.lot_quantity is not None), "lot")
            if (lot and not unscoped(ctx) and not who.described and not item.described
                    and len(expenses) == 1 and who.resolved and item.resolved):
                ctx.log.consumed_expenditure_keys.add(lot.key())
                return stated(ctx, lot, lot.lot_quantity, "lot", unit=lot.lot_measure)
        purchases = [
            q for q in quantities if q.entity_ref == who
            and (q.measure_ref.head if q.measure_ref else q.measure) == ctx.query["measure"]
        ]
        if (any(q.time or not ctx.reg.word_in_category(q.verb, "purchase") for q in quantities)
                or any(q.content_ref is None or not q.content_ref.resolved for q in purchases)):
            return decline("the purchase total needs explicit contents for the requested buyer's containers")
        # An uncounted purchase by this buyer leaves their total open. Other
        # buyers' fully identified targets are independent of the requested count.
        for target in targets:
            if (target.subject_ref == who or not target.polarity or not target.dobj_unquantified
                    or not ctx.reg.word_in_category(target.verb, "purchase")):
                return decline("an additional purchase has an unspecified count")
        if targets or expenses:
            if (len(targets) != len(expenses)
                    or any(not any(_uncounted_purchase_expense(t, e) for e in expenses) for t in targets)):
                return decline("unquantified purchase evidence must identify its actor and product")
            facts.extend([*targets, *expenses])
        selected = [q for q in purchases if constrains(item, q.content_ref)]
        if not selected:
            return decline("no stated purchase matches the requested contents")
        value = evaluate(" + ".join(str(q.value) for q in selected), {}, ctx.log, source="packaged-purchase-total")
    elif mode == "incremental":
        ratios = [r for r in rows if r.kind in _INCREMENTAL_RATES]
        if len(ratios) != 1 or len(rows) != 1:
            return decline(
                "an incremental acquisition needs one additional ratio and one initial stock"
            )
        ratio = ratios[0]
        who = reference_from_unit(ctx.match.slots["who"])
        if (
            ratio.entity_ref != who
            or ratio.container_ref == who
            or ratio.per_member <= 0
            or (ratio.kind == "incremental-unit-rate" and ratio.per_member != 1)
            or ratio.value < 0
            or not all(float(n).is_integer() for n in (ratio.per_member, ratio.value))
            or ratio.measure != ctx.query["measure"]
        ):
            return decline(
                "the acquisition ratio must identify distinct buyers and the requested container unit"
            )
        owned = [q for q in quantities if q.entity_ref == who]
        standards = [q for q in quantities if q.entity_ref == ratio.container_ref]
        if len(standards) != 1 or len(owned) + len(standards) != len(quantities):
            return decline(
                "the additional ratio needs exactly one observed standard count"
            )
        standard = standards[0]
        if (
            standard.measure != ratio.measure
            or not ctx.reg.word_in_category(standard.verb, "purchase")
            or standard.measure_qualifier
            and (
                standard.content_ref is None
                or standard.measure_qualifier != standard.content_ref.head
            )
            or standard.time
        ):
            return decline(
                "the standard purchase must use the ratio's same container class"
            )
        content = reference_from_unit(ctx.match.slots["item"])
        if ratio.attribute and ratio.attribute != content.head:
            return decline("the additional containers hold a different product from the one asked for")
        standard_content = standard.content_ref
        if standard_content and standard_content.described:
            return decline("the comparison purchase specifies a narrower product")
        product = standard_content.head if standard_content else ""
        if targets or expenses:
            if len(targets) != 1 or len(expenses) != 1:
                return decline("the comparison needs one uncounted purchase naming its product")
            target, expense = targets[0], expenses[0]
            if (target.subject_ref != standard.entity_ref or not target.polarity
                    or not target.dobj_unquantified or not ctx.reg.word_in_category(target.verb, "purchase")
                    or target.provenance.sentence >= standard.provenance.sentence
                    or not _uncounted_purchase_expense(target, expense)
                    or product and product != target.dobj):
                return decline("the uncounted purchase must describe the observed comparison buyer and product")
            product = target.dobj
            facts.extend((target, expense))
        expected_product = ratio.marker or content.head
        if (not ratio.attribute and expected_product != content.head
                or product and product != expected_product
                or not product and ratio.marker and ratio.marker != content.head):
            return decline("the comparison count must identify the product specified by the ratio")
        if (len(owned) != 1 or owned[0].measure != ratio.measure or owned[0].content_ref != content
                or owned[0].time or not ctx.reg.word_in_category(owned[0].verb, "purchase")):
            return decline("the opening purchase must identify the requested containers and contents")
        opening, initial = owned[0], owned[0].value
        site = ctx.query.get("site")
        if site and places.get(opening.event_position) != {site}:
            return decline("the opening purchase must identify the requested site")
        if not isfinite(initial) or initial < 0 or not float(initial).is_integer():
            return decline(
                "the opening stock must be a nonnegative whole container count"
            )
        if opening.provenance.sentence >= ratio.provenance.sentence:
            return decline("the initial stock must precede the additional acquisition")
        if not ratio.attribute:
            assumptions = (AnswerAssumption(
                "additional-containers-same-content",
                f"Treat the additional containers as holding the same product ({content.head}) as the opening purchase.",
                (opening.provenance.sentence, ratio.provenance.sentence),
            ),)
        # A distributive singular supplies a unit denominator grammatically.
        # An explicit count, including an explicit one, must still be audited.
        stated = [ratio.value]
        if ratio.kind == "incremental-ratio":
            stated.append(ratio.per_member)
        operands.append((ratio, stated))
        factor = evaluate(
            "numerator / denominator",
            dict(numerator=ratio.value, denominator=ratio.per_member),
            ctx.log,
            source="additional-acquisition-ratio",
        )
        try:
            graph = AffineGraph(
                [("opening", initial), ("standard", standard.value)],
                [("additional", "standard", factor, 0)],
                ctx.log,
            )
            value = (graph.value("additional") if ctx.query.get("component") == "additional"
                     else graph.linear([("opening", 1), ("additional", 1)]))
        except AffineError as error:
            return decline(str(error))
        if not float(value).is_integer():
            return decline(
                "the acquisition ratio produces fractional indivisible containers"
            )
    elif mode == "periods":
        if (
            len(rows) != 1
            or rows[0].kind != "previous-period-relative"
            or len(quantities) != 1
        ):
            return decline(
                "an adjacent-period total needs one observed count and one preceding-period comparison"
            )
        edge, base = rows[0], quantities[0]
        who = reference_from_unit(ctx.match.slots["who"])
        if (
            edge.entity_ref != who
            or base.entity_ref != who
            or base.measure != ctx.query["measure"]
            or base.verb != ctx.query["verb"]
            or edge.verb != base.verb
            or ctx.query.get("period")
            and edge.marker != ctx.query["period"]
            or not base.time
            or "span_value" in ctx.query
            and float(ctx.query["span_value"]) != 2
            or base.provenance.sentence >= edge.provenance.sentence
        ):
            return decline(
                "the requested window must be exactly the two stated adjacent activity periods"
            )
        reading = next(
            r for r in ctx.premises if r.sentence_index == base.provenance.sentence
        )
        periods = [
            reference_from_unit(u)
            for u in reading.units
            if u.surface.casefold() == base.time.casefold()
        ]
        if (
            len(periods) != 1
            or periods[0].head != edge.marker
            or len(periods[0].qualifiers) != 1
            or not ctx.reg.word_in_category(
                periods[0].qualifiers[0], "past_relative_period_attribute"
            )
        ):
            return decline(
                "the observed count must establish the preceding period explicitly"
            )
        operands.append((edge, [edge.fraction]))
        try:
            graph = AffineGraph(
                [((who, 0), base.value)],
                [((who, -1), (who, 0), edge.fraction, 0)],
                ctx.log,
            )
            value = graph.linear([((who, 0), 1), ((who, -1), 1)])
        except AffineError as error:
            return decline(str(error))
        if not float(value).is_integer():
            return decline(
                "the relative period count must remain a whole number of items"
            )
    else:
        return decline("the dependent quantity operation is not declared")
    if not closed_evidence(ctx, facts, operands, covered=covered):
        return decline(
            "every stock, comparison, period and sharing condition must be accounted for"
        )
    ctx.log.consumed_commercial_term_keys.update(t.key() for t in terms)
    return finish_batch_answer(
        ctx,
        facts,
        value,
        "resolve the dependent quantities before totaling or sharing the complete account",
        assumptions=assumptions,
    )


def _collection_deposit(ctx):
    def decline(reason):
        return Answer("decline", None, reason)

    rows = list(ctx.store.by_kind(BatchEvidence))
    quantities = list(ctx.store.by_kind(Quantity))
    inflows = [row for row in rows if row.kind == "relative-period-stock-inflow"]
    deposits = [row for row in rows if row.kind == "relative-period-deposit"]
    if len(rows) != 2 or len(inflows) != 1 or len(deposits) != 1 or len(quantities) != 1:
        return decline("one opening stock, ordered collection and complete deposit are required")
    opening, inflow, deposit = quantities[0], inflows[0], deposits[0]
    reference = opening.entity_ref
    requested = ctx.query_reference()
    if (reference is None or not reference.resolved or requested is None
            or inflow.container != reference.head or deposit.container_ref is None
            or not constrains(requested, reference) or not constrains(deposit.container_ref, reference)
            or inflow.entity_ref is None or reference.owner is None
            or not ctx.reg.word_in_category(inflow.entity, "social_group")
            or inflow.container_ref is None or inflow.container_ref.owner != inflow.entity_ref
            or inflow.container_ref.qualifiers
            or inflow.entity not in reference.qualifiers
            or not opening.is_state or not opening.provenance.sentence < inflow.provenance.sentence < deposit.provenance.sentence
            or opening.provenance.assumption or inflow.provenance.assumption
            or any(row.measure != ctx.query["measure"] for row in [opening, *rows])):
        return decline("the collection and deposit must identify the same group, stock and resource")
    first_index = ordinal_index(inflow.marker, ctx.reg)
    previous = ordinal_index(inflow.attribute, ctx.reg)
    period = inflow.acquisition_ref
    if (first_index != 1 or previous != first_index or period is None or len(period.qualifiers) != 1
            or ordinal_index(period.qualifiers[0], ctx.reg) != first_index + 1):
        return decline("the collection must identify two consecutive periods and their comparison")
    reading = next(r for r in ctx.premises if r.sentence_index == opening.provenance.sentence)
    covered = {reading.sentence_index: quantity_ledger_source_units(reading, [opening], ctx.reg)}
    operands = [(opening, [opening.value]), (inflow, [inflow.fraction, inflow.value])]
    if not closed_evidence(ctx, [opening, *rows], operands, covered=covered):
        return decline("every stock count, comparison and deposit condition must be read")
    first = evaluate("opening * share", dict(opening=opening.value, share=inflow.fraction),
                     ctx.log, source="collection-share-of-opening")
    second = evaluate("first + offset", dict(first=first, offset=inflow.sign * inflow.value),
                      ctx.log, source="adjacent-period-collection")
    if any(value < 0 or not isfinite(value) or not float(value).is_integer()
           for value in (opening.value, first, second)):
        return decline("collected stocks must be nonnegative whole counts")
    total = resource_residual([opening.value, first, second], [], ctx.log, source="stock-with-collection")
    return finish_batch_answer(ctx, rows, total, "add both collected amounts to the opening stock")
