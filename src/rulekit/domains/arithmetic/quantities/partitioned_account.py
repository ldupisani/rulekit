"""Named stock/output partitions, package scaling and partition-specific valuation."""

from math import isfinite

from ....data.schemas import RecurrenceScope
from ....kernel.answer import Answer, AnswerAssumption, AnswerProof, ProofStep, SemanticNode
from ....kernel.composition_evidence import closed_evidence, finish_batch_answer
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.model import BatchEvidence, Quantity
from ....kernel.rate_calculation import convert_exact_duration, convert_units
from ....kernel.reference_identity import reference_from_unit
from ....kernel.resource_equations import FractionalAllocation, FractionBasis
from ....kernel.source_coverage import quantity_ledger_source_units
from ....numeric import exact_value

KINDS = {
    "partition-pool",
    "partition-fraction",
    "partition-count",
    "partition-rest",
    "partition-price",
    "partition-price-offset",
    "partition-reference",
}


def _expenditure_targets(ctx, pool, amounts, shares, rest, count):
    """Select only after closing the ledger, including the price standard."""
    item = ctx.match.slots.get("item")
    if item is None:
        return amounts.keys()
    ref = reference_from_unit(item)
    if ref.head != pool.measure or ref.owner or ref.label or len(ref.qualifiers) > 1:
        return ()
    if count is None and item.features.get("number") != "plural":
        return ()
    # A number alone can introduce a new lot. Require a definite or plural
    # demonstrative article before using a description as a back-reference.
    if (ref.qualifiers or count is not None) and not any(
        u.span[1] + 1 == item.span[0] and u.sense() == "article"
        and (u.features.get("number") == "plural"
             or ctx.reg.word_in_category(u.features.get("lemma"), "definite_article"))
        for u in ctx.question.units
    ):
        return ()
    if ref.qualifiers:
        (modifier,) = ref.qualifiers
        if ctx.reg.word_in_category(modifier, "complementary_partition_attribute"):
            row = rest
        elif (ctx.reg.word_in_category(modifier, "stated_partition_attribute")
              and len(shares) == 1):
            row = shares[0]
        else:
            return ()
        target = (row.container_ref, row.attribute)
        if count is not None and count != amounts[target]:
            return ()
        return (target,)
    if count is None or count == pool.value:
        return amounts.keys()
    # A bare count may refer back to a stated share. A computed remainder
    # is not such an antecedent, and equal-sized parts need an explicit label.
    matches = [key for key, value in amounts.items() if value == count]
    if len(matches) != 1 or matches[0] == (rest.container_ref, rest.attribute):
        return ()
    return matches


def _display(value):
    return exact_value(value) or (str(int(value)) if float(value).is_integer() else str(value))


def _expenditure_proof(request, scope, rows, pool, subtotal, terms, value):
    """Describe the exact operands already selected by the closed account."""
    fields = {"actor": scope.actor, "item": scope.item, "target": scope.target, "basis": scope.basis}
    if request.get("span_unit"):
        fields.update(requested_duration=float(request["span_value"]), requested_unit=request["span_unit"])
    if request.get("period"):
        fields["period"] = request["period"]
    query = SemanticNode("RecurringExpenditure", tuple(fields.items()))
    chosen = " + ".join(terms)
    selection = {
        "per-period": "The question selects one recurrence.",
        "explicit-span": "The requested duration matches the entire activity.",
        "activity-total": "The question covers the entire activity.",
    }
    return AnswerProof(query, (
        ProofStep("partition-period-subtotal", SemanticNode("PeriodSubtotal", (
            ("target", scope.target), ("period", scope.period), ("unit", scope.unit),
            ("subtotal", subtotal),
        )), tuple(rows), f"{chosen} = {_display(subtotal)} per {scope.period}."),
        ProofStep("partition-repetition-periods", SemanticNode("RepetitionCount", (
            ("duration", scope.duration), ("duration_unit", scope.duration_unit),
            ("period", scope.period), ("activity_periods", scope.activity_periods),
            ("basis", scope.basis), ("selected_periods", scope.selected_periods),
        )), (pool,), selection[scope.basis]),
        ProofStep("partition-valued-total", SemanticNode("Expenditure", (
            ("subtotal", subtotal), ("periods", scope.selected_periods),
            ("unit", scope.unit), ("value", value),
        )), tuple(rows), f"{_display(subtotal)} × {scope.selected_periods} = {_display(value)} ({scope.unit})."),
    ))


@consumer(
    "partitioned-account",
    applicable=lambda s: any(r.kind in KINDS for r in s.by_kind(BatchEvidence)),
    batch_kinds=(
        "partition-count", "partition-fraction", "partition-pool", "partition-price",
        "partition-price-offset", "partition-reference", "partition-rest",
    ),
    fact_kinds=("Quantity",),
    applicable_kinds=(
        "partition-count", "partition-fraction", "partition-pool", "partition-price",
        "partition-price-offset", "partition-reference", "partition-rest",
    ),
)
def consume(ctx):
    def fail(reason):
        return Answer("decline", None, reason)

    rows = list(ctx.store.by_kind(BatchEvidence))
    quantities = list(ctx.store.by_kind(Quantity))
    pools = [r for r in rows if r.kind == "partition-pool"]
    shares = sorted(
        (r for r in rows if r.kind in {"partition-fraction", "partition-count"}),
        key=lambda r: (r.provenance.sentence, r.position),
    )
    rests = [r for r in rows if r.kind == "partition-rest"]
    quotes = [
        r for r in rows if r.kind in {"partition-price", "partition-price-offset"}
    ]
    references = [r for r in rows if r.kind == "partition-reference"]
    if (
        any(r.kind not in KINDS for r in rows)
        or len(rests) > 1
        or len(pools) > 1
        or not shares
    ):
        return fail("one complete partition with distinct labels is required")
    operands = []
    covered = {}
    scale = 1
    proof = None
    assumptions = ()
    # Ordinary stated output totals retain their Quantity contract.
    if not pools:
        if len(quantities) != 1:
            return fail("the partition requires one explicit total")
        pool = quantities[0]
        if not ctx.reg.word_in_category(pool.verb, "scoped_quantity_predicate"):
            return fail("the partition total must state a holding or completed output")
        total, measure = pool.value, pool.measure
        owners = {r.acquisition_ref for r in shares if r.acquisition_ref is not None}
        if len(owners) != 1:
            return fail("owned shares must identify one holder")
        actor = next(iter(owners))
        if pool.entity_ref != actor:
            if not (
                pool.entity_ref is not None
                and not pool.entity_ref.resolved
                and ctx.reg.word_in_category(
                    pool.entity, "discourse_subject_group_pronoun"
                )
                and ctx.reg.word_in_category(actor.head, "collective_reference_holder")
            ):
                return fail("the total and partition owner disagree")
        operands.append((pool, [total]))
    else:
        pool = pools[0]
        total, measure = pool.value, pool.measure
        actor = pool.entity_ref
        operands.append((pool, [total]))
        if pool.container:
            if len(quantities) != 1:
                return fail(
                    "a per-package partition needs one matching package population"
                )
            purchase = quantities[0]
            if (
                purchase.measure != pool.container
                or purchase.content_ref is None
                or purchase.content_ref.head != measure
                or purchase.owner
                or purchase.qualifier
                or not ctx.reg.word_in_category(purchase.verb, "purchase")
                or purchase.provenance.sentence >= pool.provenance.sentence
            ):
                return fail("the package population must contain the partitioned item")
            actor = purchase.entity_ref
            scale = purchase.value
            operands.append((purchase, [purchase.value]))
        elif quantities:
            return fail("an additional quantity lies outside this partition")
        if pool.marker:
            if pool.per_member <= 0 or not pool.attribute:
                return fail("a repeated partition needs an explicit complete duration")
            scale = convert_exact_duration(
                pool.per_member,
                pool.attribute,
                pool.marker,
                ctx.reg,
                ctx.log,
                source="partition-repetition-periods",
            )
            if scale is None or scale < 0 or not float(scale).is_integer():
                return fail("the repeated partition needs complete compatible periods")
            operands[0][1].append(pool.per_member)
    if actor is None or not actor.resolved:
        return fail("the partition needs one resolved owner")
    if ctx.query.get("entity") and reference_from_unit(ctx.match.slots["who"]) != actor:
        return fail("the question asks about another owner")
    labels = [(r.container_ref, r.attribute) for r in shares + rests]
    if len(labels) != len(set(labels)):
        return fail("partition labels must be distinct")
    amounts = {}
    try:
        ledger = FractionalAllocation(total, ctx.log)
    except ValueError as error:
        return fail(str(error))
    for index, row in enumerate(shares):
        if (
            row.measure != measure
            or row.acquisition_ref not in (None, actor)
            or row.entity_ref not in (None, actor)
            or row.provenance.assumption
            or not isfinite(row.value)
            or row.value < 0
        ):
            return fail("each share must name the same resource and owner")
        basis = FractionBasis.OPENING
        if row.marker:
            if not index or not ctx.reg.word_in_category(
                row.marker, "resource_remnant_attribute"
            ):
                return fail(
                    "a restricted resource share needs an established matching basis"
                )
            basis = FractionBasis.REMAINDER
        try:
            amount = (
                ledger.allocate(row.value, basis, source="partition-fraction-amount")
                if row.kind == "partition-fraction"
                else ledger.allocate_amount(row.value, source="partition-count-amount")
            )
        except ValueError as error:
            return fail(str(error))
        amounts[(row.container_ref, row.attribute)] = amount
        operands.append((row, [row.value]))
    remaining = ledger.balance
    if rests:
        rest = rests[0]
        if rest.measure and rest.measure != measure:
            return fail("the remainder names another resource")
        amounts[(rest.container_ref, rest.attribute)] = max(0, remaining)
        operands.append((rest, []))
    for row in references:
        if row.value != total or row.measure != measure:
            return fail("a repeated pool reference disagrees with its total")
        operands.append((row, [row.value]))
    if not all(
        isfinite(v) and v >= 0 and float(v).is_integer()
        for v in [total, scale, *amounts.values()]
    ):
        return fail("discrete partitions must contain whole nonnegative counts")
    operation = ctx.query.get("operation", "amount")
    question_values = []
    if operation == "value":
        period = ctx.query.get("period")
        span = ctx.query.get("span_unit")
        if (
            not pools or not pool.marker or any(r.provenance.assumption for r in rows)
            or not ctx.reg.word_in_category(pool.verb, "past_tense_clause_verb")
        ):
            return fail("past expenditure requires a completed repeated activity")
        activity_periods = scale
        if period:
            if span or period != pool.marker:
                return fail("the question must select only the stated recurrence")
            scale = 1
        elif span and convert_exact_duration(
            float(ctx.query["span_value"]),
            span,
            pool.marker,
            ctx.reg,
            ctx.log,
            source="partition-requested-span",
        ) != scale:
            return fail("the question must cover the complete stated duration")
        if not rests or len(quotes) != len(amounts):
            return fail("every exhaustive partition needs its own unit price")
        prices = {}
        for row in sorted(quotes, key=lambda r: (r.provenance.sentence, r.position)):
            label = (row.container_ref, row.attribute)
            if label not in amounts or label in prices:
                return fail("a unit price must identify exactly one partition")
            value = row.value
            if row.kind == "partition-price-offset":
                if len(prices) != 1 or row.measure != next(iter(prices.values()))[1]:
                    return fail(
                        "a relative unit price needs one same-currency standard"
                    )
                value = evaluate(
                    "base + offset",
                    dict(base=next(iter(prices.values()))[0], offset=row.value),
                    ctx.log,
                    source="partition-relative-price",
                )
            prices[label] = (value, row.measure)
            if not isfinite(value) or value < 0:
                return fail("unit prices must be finite and nonnegative")
            operands.append((row, [row.value]))
        unit = ctx.query.get("measure") or next(iter(prices.values()))[1]
        terms = {
            k: convert_units(
                prices[k][0] * amount,
                prices[k][1],
                unit,
                ctx.reg,
                ctx.log,
                source="partition-price-unit",
            )
            for k, amount in amounts.items()
        }
        if any(v is None for v in terms.values()):
            return fail("partition prices must use compatible currencies")
        count = float(ctx.query["count"]) if ctx.query.get("count") else None
        targets = _expenditure_targets(ctx, pool, amounts, shares, rests[0], count)
        if not targets:
            return fail("the requested items must identify one established partition or the pool")
        if count is not None:
            question_values.append(count)
        subtotal = sum(terms[k] for k in targets)
        value = evaluate(
            "subtotal * periods",
            dict(subtotal=subtotal, periods=scale),
            ctx.log,
            source="partition-valued-total",
        )
    else:
        if quotes or ctx.query["measure"] != measure:
            return fail("the requested resource must match this unvalued partition")
        scope = ctx.query_reference("scope")
        if scope is not None:
            target = (scope, "")
            amount = amounts.get(target)
        else:
            asked_item = reference_from_unit(ctx.match.slots["unit"])
            classifications = {
                q
                for q in asked_item.qualifiers
                if ctx.reg.word_in_category(q, "inventory_classification_attribute")
            }
            described = set(asked_item.qualifiers) - classifications
            known = (
                set(quantities[0].content_ref.qualifiers)
                if pools and pool.container
                else set()
            )
            if (
                asked_item.owner
                or asked_item.label
                or len(classifications) > 1
                or not described <= known
            ):
                return fail(
                    "the requested description does not match the stated item population"
                )
            amount = (
                amounts.get((None, next(iter(classifications))))
                if classifications
                else total
            )
        if amount is None:
            return fail("the requested partition label is not established")
        value = evaluate(
            "amount * population",
            dict(amount=amount, population=scale),
            ctx.log,
            source="partition-scaled-amount",
        )
    for q in quantities:
        reading = next(
            r for r in ctx.premises if r.sentence_index == q.provenance.sentence
        )
        footprint = quantity_ledger_source_units(reading, [q], ctx.reg)
        if footprint:
            covered[reading.sentence_index] = footprint
    if not closed_evidence(
        ctx, [*rows, *quantities], operands, covered=covered, question_values=question_values
    ):
        return fail("every total, package, fraction, price and condition must be read")
    if operation == "value":
        scope = RecurrenceScope(
            actor=actor.display(), activity=pool.verb, item=measure, items_per_period=total,
            period=pool.marker, duration=pool.per_member, duration_unit=pool.attribute,
            activity_periods=activity_periods, selected_periods=scale,
            basis="per-period" if period else "explicit-span" if span else "activity-total",
            target="whole" if len(targets) == len(amounts) else next(iter(targets))[1],
            unit=unit,
        )
        assumptions = (AnswerAssumption(
            "repeated-partition-composition",
            "Each stated period uses the same partition and unit prices.",
            tuple(sorted({row.provenance.sentence for row in rows})), scope,
        ),)
        contributions = []
        for key in targets:
            price, quoted_unit = prices[key]
            term = (f"{_display(amounts[key])} × {_display(price)}" if quoted_unit == unit
                    else _display(terms[key]))
            contributions.append(f"{key[1]} ({term})")
        proof = _expenditure_proof(ctx.query, scope, rows, pool, subtotal, contributions, value)
    elif pools and pool.marker:
        # A quantity-only projection has no price or expenditure selection.
        assumptions = (AnswerAssumption(
            "repeated-partition-composition",
            "Each stated period uses the same partition.",
            tuple(sorted({row.provenance.sentence for row in rows})),
        ),)
    return finish_batch_answer(
        ctx,
        rows,
        value,
        "partition the stated total before scaling or applying each partition’s unit price",
        assumptions=assumptions,
        proof=proof,
    )
