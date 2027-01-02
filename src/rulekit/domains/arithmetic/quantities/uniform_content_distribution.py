"""Recover uniform contents from a retained part and an exhaustive equal share."""
from collections import Counter, defaultdict
from math import isclose, isfinite

from ....kernel.answer import (
    Answer,
    AnswerAssumption,
    ClarificationOption,
    ClarificationRequest,
    SemanticNode,
)
from ....kernel.composition_evidence import closed_evidence, finish_batch_answer
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.evidence_contract import Evidence
from ....kernel.model import BatchEvidence, Quantity
from ....kernel.numeric_evidence import audit_numeric_mentions
from ....kernel.rate_calculation import convert_units
from ....kernel.reference_identity import constrains
from ....kernel.resource_equations import equal_share, resource_residual
from ....kernel.source_coverage import (
    quantity_source_units,
    uncovered_document_units,
    uncovered_units,
)


@consumer("uniform-content-distribution", applicable=lambda s: any(
    r.kind in ("uniform-stock", "allocation-recipients", "measured-holder-total", "equal-contained-types")
    for r in s.by_kind(BatchEvidence)),
    batch_kinds=(),
    fact_kinds=("Quantity",),
    branch="mode", cases=(
        ("", Evidence(("uniform-stock", "retained-count", "remainder-recipients", "recipient-share"), ())),
        ("forward", Evidence(("allocation-pool", "allocation-recipients", "allocation-retained"), ())),
        ("remaining-holders", Evidence(("holder-population", "measured-holder-total", "measured-holder-share"), ())),
        ("relocation", Evidence(("equal-contained-types", "population-relocation-remainder",
                                 "population-equal-arrival-and-return", "contained-population-total"), ())),
    ),
    applicable_kinds=(
        "allocation-recipients", "equal-contained-types", "measured-holder-total",
        "uniform-stock",
    ),
)
def consume(ctx):
    if ctx.query.get("mode") == "relocation":
        return _relocated_population(ctx)
    if ctx.query.get("mode") == "remaining-holders":
        return _remaining_holders(ctx)
    if ctx.query.get("mode") == "forward":
        return _forward_share(ctx)
    def decline(reason):
        return Answer("decline", None, reason)
    rows = list(ctx.store.by_kind(BatchEvidence))
    kinds = ("uniform-stock", "retained-count", "remainder-recipients", "recipient-share")
    if (len(rows) != 4 or any(sum(r.kind == k for r in rows) != 1 for k in kinds)
            or len(ctx.store.facts) != 4 or ctx.store.collisions or ctx.store.quarantined):
        return decline("one uniform stock, retained count and complete recipient distribution are required")
    stock, retained, recipients, share = (next(r for r in rows if r.kind == k) for k in kinds)
    recipient_ref, share_ref = recipients.container_ref, share.container_ref
    if (recipient_ref is not None and share_ref is not None
            and (recipient_ref.qualifiers != share_ref.qualifiers
                 or recipient_ref.label != share_ref.label
                 or recipient_ref.owner and share_ref.owner and recipient_ref.owner != share_ref.owner)):
        return decline("recipient descriptions must identify the same allocation group")
    if (any(r.measure != ctx.query["item"] for r in rows)
            or stock.container != ctx.query["unit"]
            or any(r.entity != stock.entity for r in (retained, recipients))
            or share.entity not in ("", stock.entity)
            or share.attribute not in ("", stock.entity)
            or recipients.container != share.container
            or recipients.attribute and recipients.attribute != stock.entity
            or stock.provenance.sentence >= retained.provenance.sentence
            or retained.provenance.sentence != recipients.provenance.sentence
            or share.provenance.sentence <= recipients.provenance.sentence
            or any(r.provenance.assumption for r in (stock, retained, recipients))):
        return decline("contents, owner, recipients and event order must identify one distribution")
    if any(not isfinite(r.value) or r.value < 0 or not float(r.value).is_integer() for r in rows) or stock.value <= 0 or recipients.value <= 0:
        return decline("containers, recipients and discrete contents require nonnegative whole counts")
    expected = defaultdict(Counter)
    for row in rows:
        expected[row.provenance.sentence][row.value] += 1
    if (uncovered_document_units(ctx.premises, ctx.question, ctx.match.consumed)
            or audit_numeric_mentions((*ctx.premises, ctx.question), expected, missing="missing", duplicate="duplicate")):
        return decline("all quantities and restrictions must belong to this distribution")
    distributed = evaluate("recipients * each", {"recipients": recipients.value, "each": share.value}, ctx.log, source="equal-distributed-total")
    total = resource_residual([retained.value, distributed], [], ctx.log, source="reconstructed-opening-stock")
    value = evaluate("total / containers", {"total": total, "containers": stock.value}, ctx.log, source="uniform-container-contents")
    if not isclose(value, round(value), abs_tol=1e-9):
        return decline("the reconstructed stock does not divide into whole equal contents")
    ctx.log.consumed_batch_keys.update(r.key() for r in rows)
    return Answer("number", value, "retained amount plus recipients × each share, divided by equal containers")


def _recipient_clarification(group, interpretation):
    """Only a confirmed reading can add a share for the distributor."""
    participants = (("distributor", group.entity), ("recipients", group.container),
                    ("recipient_count", group.value))
    options = (
        ClarificationOption(
            "recipients-only", f"Only the {int(group.value)} recipients",
            "Divide the available amount among the stated recipients.",
            SemanticNode("equal-allocation", (*participants, ("include_distributor", False))),
        ),
        ClarificationOption(
            "include-distributor", "Include the distributor",
            "Give the distributor one equal share alongside the stated recipients.",
            SemanticNode("equal-allocation", (*participants, ("include_distributor", True))),
        ),
    )
    selected = interpretation if interpretation in {option.id for option in options} else None
    return ClarificationRequest("Who receives an equal share of this allocation?", options, selected)


def _forward_share(ctx):
    """Divide one explicitly transferred pool, with optional retention."""
    def decline(reason):
        return Answer("decline", None, reason)
    rows = list(ctx.store.by_kind(BatchEvidence))
    pools = [r for r in rows if r.kind == "allocation-pool"]
    holdings = list(ctx.store.by_kind(Quantity))
    # Ordinary possession remains ordinary Quantity evidence. It is adapted
    # only inside an explicit allocation query, never reclassified globally.
    if not pools and len(holdings) == 1:
        holding = holdings[0]
        is_currency = ctx.reg.word_in_category(holding.measure, "currency_measure")
        is_count_share = (
            ctx.reg.word_in_category(holding.measure, "ownable_quantity_object")
            and any(r.kind == "allocation-recipients" and r.attribute == "count" for r in rows)
        )
        if (not holding.is_state or holding.provenance.assumption
                or not ctx.reg.word_in_category(holding.verb, "possession_state")
                or not (is_currency or is_count_share)):
            return decline("an allocation needs one actual held pool")
        pool = BatchEvidence(provenance=holding.provenance, kind="allocation-pool",
                             entity=holding.entity, measure=holding.measure,
                             value=holding.value, position=-1, marker=holding.measure,
                             attribute="currency" if is_currency else "count")
        pools = [pool]
        rows.append(pool)
    elif holdings:
        return decline("an allocation cannot also absorb unrelated holdings")
    groups = [r for r in rows if r.kind == "allocation-recipients"]
    retained = [r for r in rows if r.kind == "allocation-retained"]
    if (len(pools) != 1 or len(groups) != 1 or len(retained) > 1
            or len(rows) != 2 + len(retained) or len(ctx.store.facts) != len(rows)
            or ctx.store.collisions or ctx.store.quarantined
            or any(r.provenance.assumption for r in rows)):
        return decline("one complete actual allocation and recipient population are required")
    pool, group = pools[0], groups[0]
    if (pool.entity != group.entity or group.container != ctx.query.get("recipient")
            or group.measure not in ("", pool.measure)
            or pool.provenance.sentence > group.provenance.sentence
            or any(r.entity != pool.entity or r.measure != pool.measure
                   or r.attribute != pool.attribute
                   or not pool.provenance.sentence < r.provenance.sentence <= group.provenance.sentence
                   for r in retained)):
        return decline("the pool, retention and recipients must identify the same allocation")
    if (ctx.query.get("item") not in ("", pool.measure)
            or ctx.query.get("quantity") not in ("", pool.attribute)):
        return decline("the question requests a different resource or physical basis")
    if (any(not isfinite(r.value) or r.value < 0 for r in rows)
            or group.value <= 0 or not float(group.value).is_integer()
            or pool.attribute == "count" and any(not float(r.value).is_integer() for r in rows)):
        return decline("recipient counts and discrete resources must be whole; measured amounts must be finite")
    unit = ctx.query.get("unit") or pool.marker
    total = convert_units(pool.value, pool.marker, unit, ctx.reg, ctx.log, source="allocation-pool-unit")
    removed = [convert_units(r.value, r.marker, unit, ctx.reg, ctx.log,
                             source="allocation-retention-unit") for r in retained]
    if total is None or any(v is None for v in removed):
        return decline("the requested units must match the allocated quantity")
    expected = defaultdict(Counter)
    for row in rows:
        expected[row.provenance.sentence][row.value] += 1
    footprints = {
        r.provenance.sentence: (
            r.provenance.footprint
            or quantity_source_units(ctx.premises[r.provenance.sentence], r, ctx.reg)
        )
        for r in holdings
    }
    unread = any(uncovered_units(reading, footprints.get(reading.sentence_index, ()))
                 for reading in ctx.premises)
    if (unread or uncovered_units(ctx.question, ctx.match.consumed)
            or audit_numeric_mentions((*ctx.premises, ctx.question), expected,
                                      missing="missing", duplicate="duplicate")):
        return decline("all amounts and distribution conditions must be read")
    available = resource_residual([total], removed, ctx.log, source="allocated-remainder")
    if available < 0:
        return decline("the retained amount exceeds the pool")
    count = group.value
    clarification = None
    if ctx.reg.word_in_category(group.marker, "coparticipant_preposition"):
        # Divisibility cannot establish membership. Resolve it before division.
        clarification = _recipient_clarification(group, ctx.interpretation)
        if clarification.selected is None:
            return Answer("decline", None, clarification.prompt, clarification=clarification)
        if clarification.selected == "include-distributor":
            count = evaluate("recipients + 1", {"recipients": count}, ctx.log, source="confirmed-participants")
    value = equal_share(available, count, ctx.log, source="uniform-recipient-share")
    if pool.attribute == "count" and not isclose(value, round(value), abs_tol=1e-9):
        return Answer("decline", None, "the discrete pool does not divide into whole shares",
                      clarification=clarification)
    ctx.log.consumed_batch_keys.update(r.key() for r in rows)
    return Answer("number", value, f"the actual allocated remainder divided equally among recipients, in {unit}",
                  clarification=clarification)


def _remaining_holders(ctx):
    """A measured whole less one uniform subset, shared by the remaining holders."""
    def decline(reason):
        return Answer('decline', None, reason)
    rows = list(ctx.store.by_kind(BatchEvidence))
    kinds = ('holder-population', 'measured-holder-total', 'measured-holder-share')
    if (len(rows) != 3 or len(ctx.store.facts) != 3 or ctx.store.collisions or ctx.store.quarantined
            or any(sum(row.kind == kind for row in rows) != 1 for kind in kinds)):
        return decline('one measured whole, holder population and uniform known subset are required')
    population, total, share = (next(row for row in rows if row.kind == kind) for kind in kinds)
    if (population.entity_ref is None or any(not ctx.reg.word_in_category(q, 'equal_size_descriptor')
                                            for q in population.entity_ref.qualifiers)):
        return decline('the container description has an unsupported restriction')
    from ....kernel.reference_identity import constrains, reference_from_unit
    if total.acquisition_ref and not constrains(reference_from_unit(ctx.match.slots['item']), total.acquisition_ref):
        return decline('the requested material must match the measured stock, including its variety')
    if (any(row.entity != ctx.query['holder'] for row in rows)
            or total.measure != ctx.query['item']
            or population.provenance.sentence != total.provenance.sentence
            or population.provenance.sentence >= share.provenance.sentence
            or population.provenance.assumption or total.provenance.assumption
            or share.provenance.assumption and not ctx.owns_local(share.provenance)
            or any(not isfinite(value) or value < 0 for value in
                   (population.value, total.value, share.value, share.per_member))
            or not float(population.value).is_integer() or not float(share.value).is_integer()
            or population.value <= share.value):
        return decline('the subset must belong to the same measured whole and leave actual remaining holders')
    unit = ctx.query.get('unit') or total.marker
    available = convert_units(total.value, total.marker, unit, ctx.reg, ctx.log,
                              source='remaining-holder-total-unit')
    each = convert_units(share.per_member, share.marker, unit, ctx.reg, ctx.log,
                         source='remaining-holder-subset-unit')
    if available is None or each is None:
        return decline('the total, known contents and requested units must be compatible')
    expected = defaultdict(Counter)
    expected[population.provenance.sentence].update((population.value, total.value))
    expected[share.provenance.sentence].update((share.value, share.per_member))
    if (uncovered_document_units(ctx.premises, ctx.question, ctx.match.consumed)
            or audit_numeric_mentions((*ctx.premises, ctx.question), expected, missing='missing', duplicate='duplicate')):
        return decline('every amount and holder restriction must belong to this partition')
    known = evaluate('count * each', {'count': share.value, 'each': each}, ctx.log,
                     source='known-measured-holder-subtotal')
    residual = resource_residual([available], [known], ctx.log, source='remaining-holder-content')
    remaining = resource_residual([population.value], [share.value], ctx.log, source='remaining-holder-count')
    if residual < 0:
        return decline('known contents exceed the measured whole')
    if population.acquisition_ref and not ctx.query.get('average') and residual > 0:
        return decline('Unequal container sizes do not specify how the remaining material is distributed. '
                       'State the individual contents or ask for their average; capacity alone cannot determine each amount.')
    value = evaluate('residual / remaining', {'residual': residual, 'remaining': remaining},
                     ctx.log, source='uniform-remaining-holder-share')
    ctx.log.consumed_batch_keys.update(row.key() for row in rows)
    reason = ('the average remaining contents; individual amounts need not be equal' if ctx.query.get('average')
              else 'the requested uniform contents of each remaining holder')
    return Answer('number', value, reason + ': residual amount divided by remaining holders',
                  assumptions=() if ctx.query.get('average') else (AnswerAssumption(
                      'uniform-remaining-contents',
                      'The question about each remaining holder is interpreted as specifying equal contents.',
                      (ctx.question.sentence_index,)),))


def _relocated_population(ctx):
    def decline(reason):
        return Answer("decline", None, reason)

    rows = list(ctx.store.by_kind(BatchEvidence))
    kinds = ("equal-contained-types", "population-relocation-remainder",
             "population-equal-arrival-and-return", "contained-population-total")
    groups = [[row for row in rows if row.kind == kind] for kind in kinds]
    if len(rows) != len(kinds) or any(len(group) != 1 for group in groups):
        return decline("relocation needs two equal types, a shared total, and their ordered movements")
    opening, moved, arriving, total = (group[0] for group in groups)
    target = ctx.query_reference()
    if (opening.entity_ref != total.entity_ref or target is None or arriving.entity_ref is None
            or not constrains(target, arriving.entity_ref) or arriving.entity_ref != moved.entity_ref
            or {opening.measure, opening.attribute} != {moved.measure, arriving.measure}
            or arriving.attribute != moved.measure or ctx.query["item"] != arriving.measure
            or ctx.reg.category_term_contains(opening.measure, opening.attribute)
            or ctx.reg.category_term_contains(opening.attribute, opening.measure)
            or any(not ctx.reg.category_term_contains(total.measure, item)
                   for item in (moved.measure, arriving.measure))
            or not opening.provenance.sentence < moved.provenance.sentence < arriving.provenance.sentence
            or any(row.provenance.assumption for row in (opening, moved, arriving))
            or not closed_evidence(ctx, rows, [(moved, [moved.value]), (arriving, [arriving.value]), (total, [total.value])])):
        return decline("the movements and total must describe distinct types and the same destination")
    per_type = evaluate("whole / 2", dict(whole=total.value), ctx.log, source="equal-contained-populations")
    arrival = resource_residual([per_type], [moved.value], ctx.log, source="relocated-from-first-population")
    count = evaluate("arrival * (1 - fraction)", dict(arrival=arrival, fraction=arriving.value),
                     ctx.log, source="relocated-population-after-return")
    if any(v < 0 or not isfinite(v) or not isclose(v, round(v), abs_tol=1e-9, rel_tol=0)
           for v in (per_type, arrival, count)):
        return decline("the total and movements must produce nonnegative whole populations")
    return finish_batch_answer(ctx, rows, round(count), "split the total equally, subtract the retained group, and apply the return share")
