"""Equal-face-value exchange followed by an explicitly priced subset."""

from math import isclose

from ....kernel.answer import Answer
from ....kernel.composition_evidence import (
    batch_evidence_with_descriptions,
    closed_evidence,
    finish_batch_answer,
)
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.model import BatchEvidence, Quantity
from ....kernel.rate_calculation import convert_units
from ....kernel.reference_bindings import possessor_unit, referenced_forms_agree, referent_number
from ....kernel.reference_identity import constrains
from ....kernel.source_coverage import quantity_ledger_source_units


@consumer("exchange-valuation",
    batch_kinds=("coin-exchange-completed", "coin-exchange-plan", "coin-subset-value"),
    fact_kinds=("Quantity",),
)
def consume(ctx):
    rows = list(ctx.store.by_kind(BatchEvidence))
    holdings = list(ctx.store.by_kind(Quantity))
    plans = [r for r in rows if r.kind == "coin-exchange-plan"]
    completed = [r for r in rows if r.kind == "coin-exchange-completed"]
    priced = [r for r in rows if r.kind == "coin-subset-value"]

    def fail(s):
        return Answer("decline", None, s)

    funds = ctx.query_reference("funds")
    if (
        not funds or not funds.resolved or not funds.owner
        or funds.owner != ctx.query_reference()
        or funds.label is not None or funds.qualifiers
    ):
        return fail("the valuation requires an identified owner and the whole exchanged holding")

    # The unique resulting state can anchor the present instant. A day
    # restriction needs independent calendar evidence even at offset zero.
    when = ctx.query.get("when")
    if when and (
        ctx.reg.temporal_offsets.get(when) != 0
        or ctx.reg.word_in_category(when, "day_deictic_marker")
    ):
        return fail("the exchange establishes a resulting state, without a dated valuation")
    if len(priced) != 1 or len(plans) + len(completed) != 1 or len(rows) != 2:
        return fail(
            "one completed equal-value exchange and one priced subset are required"
        )
    exchange = (plans or completed)[0]
    special = priced[0]
    head = ctx.query_unit("funds")
    owner = possessor_unit(head, ctx.question) if head else None
    if (
        not owner or referent_number(owner) != exchange.entity_number
        or (special.entity and special.entity_number != exchange.entity_number)
        or not referenced_forms_agree(
            (*ctx.premises, ctx.question), exchange.entity_ref, ctx.reg,
            exchange.entity_number, antecedent=owner,
        )
    ):
        return fail("the owner and the exchange participants must agree")
    covered = {}
    operands = []
    if plans:
        if (
            len(holdings) != 1
            or holdings[0].provenance.sentence >= exchange.provenance.sentence
            or not special.entity
            or special.provenance.sentence <= exchange.provenance.sentence
        ):
            return fail(
                "an intention needs the later return-and-discovery evidence to establish completion"
            )
        old = holdings[0]
        old_coin = old.measure
        count = old.value
        reading = next(
            r for r in ctx.premises if r.sentence_index == old.provenance.sentence
        )
        footprint = quantity_ledger_source_units(reading, [old], ctx.reg, allow_stated_holding=True)
        if (
            not footprint
            or not old.is_state
            or old.measure_qualifier or old.content_ref or old.time
            or (old.measure_ref and old.measure_ref.described)
            or old_coin == exchange.measure
            or old.entity_ref != exchange.entity_ref
            or (old.entity_number and old.entity_number != exchange.entity_number)
            or referent_number(reading.unit(footprint[0])) != exchange.entity_number
        ):
            return fail(
                "the exchange must refer to the actor’s single original coin holding"
            )
        covered[reading.sentence_index] = footprint
        operands.append((old, [count]))
        operands.append((exchange, []))
    else:
        if holdings:
            return fail("an additional holding lies outside the exchange")
        old_coin = exchange.container
        count = exchange.value
        operands.append((exchange, [count]))
    if (
        special.provenance.sentence <= exchange.provenance.sentence
        or not constrains(funds.owner, exchange.entity_ref)
        or (special.entity and special.entity_ref != exchange.entity_ref)
        or special.measure != exchange.measure
        or special.container != exchange.measure
        or not special.container_ref
        or special.container_ref.owner or special.container_ref.label
        or len(special.container_ref.qualifiers) != 1
        or not 0 <= special.value <= 1
        or count < 0
        or not float(count).is_integer()
    ):
        return fail(
            "the original holding, exchanged denomination and special subset must agree"
        )
    source = ctx.reg.attribute_value(old_coin, "cents")
    target = ctx.reg.attribute_value(exchange.measure, "cents")
    units = ctx.reg.category_members.get("coin_face_value_unit", ())
    if source is None or target is None or target <= 0 or len(units) != 1:
        return fail("the coin face values and their denomination must be declared")
    exchanged = evaluate(
        "count * old / new",
        dict(count=count, old=source, new=target),
        ctx.log,
        source="equal-value-coin-exchange",
    )
    subset = evaluate(
        "count * fraction",
        dict(count=exchanged, fraction=special.value),
        ctx.log,
        source="revalued-coin-subset",
    )
    if not isclose(exchanged, round(exchanged), abs_tol=1e-8) or not isclose(
        subset, round(subset), abs_tol=1e-8
    ):
        return fail("a coin exchange and subset require whole coin counts")
    ordinary = convert_units(
        (exchanged - subset) * target,
        next(iter(units)),
        special.attribute,
        ctx.reg,
        ctx.log,
        source="ordinary-coin-value",
    )
    if ordinary is None:
        return fail(
            "the special price and coin face values use incompatible currencies"
        )
    operands.append((special, [special.value, special.per_member]))
    # The intention can also be a logical assertion of this exact clause.
    # It supplies no operands and cannot establish completion.
    evidence = batch_evidence_with_descriptions(ctx.store, plans, [*completed, special, *holdings])
    if not closed_evidence(ctx, evidence, operands, covered=covered):
        return fail("every exchange, valuation and condition must be read")
    value = evaluate(
        "ordinary + count * price",
        dict(ordinary=ordinary, count=subset, price=special.per_member),
        ctx.log,
        source="exchanged-money-value",
    )
    return finish_batch_answer(
        ctx,
        rows,
        value,
        "ordinary coins retain face value; only the stated special subset receives the quoted value",
    )
