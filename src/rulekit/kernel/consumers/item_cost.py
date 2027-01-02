"""`item-cost` — The cost of one item from a stated price.

⚠ TIME-SCOPED: this consumer lived BELOW the temporal origo, so it has
always received the time-FILTERED store. It registers `time_scoped=True`
and is dispatched after the origo; without the flag it would silently
answer from unfiltered facts.
"""

from __future__ import annotations

from . import ConsumerContext, consumer
from ..patterns import is_singular_finite_form
from ..model import Price
from ..temporal import PRESENT, factual_perspective, finite_source_agrees
from ..pricing import resolve_unit_quotes, consume_unit_quotes


def _unit_request(ctx):
    from ..learn import _lemma

    noun = ctx.match.slots.get("item") if ctx.match else None
    return noun is not None and noun.features.get("number") == "singular" and any(
        u.span[1] + 1 == noun.span[0] and ctx.reg.word_in_category(_lemma(u), "indefinite_article")
        for u in ctx.question.units
    )


@consumer("item-cost", time_scoped=True,
    batch_kinds=("definite-item-cost",),
    fact_kinds=("Predication", "Price", "Quantity", "VerbalRelation"),
    supporting_kinds=(
        "existential-flat-discount", "existential-flat-surcharge", "stated-tax-rate",
        "verbal-item-discount",
    ),
    guard_kinds=("measured-item-amount",),
)
def item_cost(ctx: ConsumerContext):
    from ..answer import Answer
    from . import project_from
    from ..evaluate import evaluate
    from ..learn import _lemma
    from ..model import BatchEvidence, Quantity

    if any(b.kind == "measured-item-amount" for b in ctx.store.by_kind(BatchEvidence)):
        if _unit_request(ctx):
            return Answer("decline", None, "a measured order needs the explicit unit of pricing")
        return project_from("item-cost", ctx, "cost", role="order-line")

    equal_spend = project_from("item-cost", ctx)
    if equal_spend is not None:
        return equal_spend

    item = ctx.reg.plural_to_singular.get(ctx.query["item"], ctx.query["item"])
    subject = ctx.query_unit("item")
    if subject and subject.features.get("value_kind") == "count":
        from .purchase_evidence import quoted_cost
        return quoted_cost(ctx, item, subject) or Answer(
            "decline", None, "a counted price needs an explicit unit quote"
        )

    owner = ctx.query.get("entity")
    basis = "valuation" if owner else None
    if owner:
        holdings = [q for q in ctx.store.by_kind(Quantity)
                    if q.entity_ref == ctx.query_reference() and q.measure == item]
        if (len(holdings) != 1 or not holdings[0].is_state
                or not ctx.reg.word_in_category(holdings[0].verb, "possession_state")
                or holdings[0].measure_qualifier or holdings[0].provenance.modal
                or holdings[0].provenance.assumption):
            return Answer("decline", None,
                          f"possessed item valuation needs one holding of {item!r} for {owner!r}")
    prices = [p for p in ctx.store.by_kind(Price) if p.item == item
              and p.basis == basis]
    if owner:
        perspective = ctx.query.get("evidence_temporal_perspective")
        if not finite_source_agrees(ctx, holdings[0], perspective):
            return Answer("decline", None, "the holding does not establish the requested valuation time")
        prices = [p for p in prices if not p.qualifier and not p.provenance.modal
                  and not p.provenance.assumption and finite_source_agrees(ctx, p, perspective)]
    price = resolve_unit_quotes(prices, ctx.reg, ctx.log, basis=basis)
    if price is None:
        if not owner and not prices and not ctx.store.by_kind(Price):
            definite_costs = [
                b for b in ctx.store.by_kind(BatchEvidence)
                if b.kind == "definite-item-cost"
            ]
            matching_costs = [b for b in definite_costs if b.entity == item]
            if len(matching_costs) == 1 and len(definite_costs) == 1:
                from ..answer import AnswerAssumption
                from ..model import Predication, VerbalRelation
                from ..source_coverage import uncovered_units

                cost_row = matching_costs[0]
                aux = ctx.match.slots.get("aux") if ctx.match else None
                # Uncounted price/cost mutation guard ("The price rocketed/rockets.")
                def _is_price_mutation(v: str, target: str | None) -> bool:
                    if not target:
                        return False
                    head = ctx.reg.plural_to_singular.get(target.split()[-1], target.split()[-1])
                    return (
                        (ctx.reg.word_in_category(v, "uncounted_quantity_change_verb")
                         or ctx.reg.word_in_category(v, "multiplicative_state_mutation_verb"))
                        and (
                            head == item
                            or ctx.reg.word_in_category(head, "uncounted_metric_currency_noun")
                        )
                    )

                if any(
                    p.polarity and p.provenance.sentence != cost_row.provenance.sentence
                    and _is_price_mutation(p.verb, p.subject if p.dobj is None else p.dobj)
                    for p in ctx.store.by_kind(Predication)
                ) or any(
                    vr.polarity and vr.provenance.sentence != cost_row.provenance.sentence
                    and _is_price_mutation(vr.verb, vr.obj)
                    for vr in ctx.store.by_kind(VerbalRelation)
                ):
                    return Answer("decline", None, "the quoted price was altered by an uncounted change")
                if not aux or not finite_source_agrees(ctx, cost_row, aux.surface) or cost_row.provenance.assumption:
                    return Answer("decline", None, "the surcharge and price need a compatible time and scope")
                surcharges = [
                    b for b in ctx.store.by_kind(BatchEvidence)
                    if b.kind == "existential-flat-surcharge"
                ]
                discounts = [
                    b for b in ctx.store.by_kind(BatchEvidence)
                    if b.kind == "existential-flat-discount"
                ]
                # Uncounted nominalized or idiomatic price-change events in other
                # narrative sentences ("There was a discount/sale/markup/price hike",
                # "The coat went on sale", "The coat was marked down/up").
                accounted_price_sents = {
                    cost_row.provenance.sentence,
                    *(b.provenance.sentence for b in surcharges),
                    *(b.provenance.sentence for b in discounts),
                }
                for prem in ctx.premises:
                    if prem.assumption or prem.sentence_index in accounted_price_sents:
                        continue
                    has_numeric = any(
                        u.features.get("value") is not None for u in prem.units
                    )
                    if has_numeric:
                        continue
                    if any(
                        u.sense() == "noun"
                        and ctx.reg.word_in_category(_lemma(u), "price_mutation_event_noun")
                        for u in prem.units
                    ):
                        return Answer("decline", None, "the quoted price was altered by an uncounted commercial event")
                    for ui, u in enumerate(prem.units):
                        if (
                            u.sense() == "verb"
                            and ctx.reg.word_in_category(_lemma(u), "mark_price_verb")
                            and ui + 1 < len(prem.units)
                            and ctx.reg.word_in_category(
                                prem.units[ui + 1].features.get("fold", ""),
                                "price_direction_particle",
                            )
                        ):
                            return Answer("decline", None, "the quoted price was altered by an uncounted price adjustment")
                other_batches = [
                    b for b in ctx.store.by_kind(BatchEvidence)
                    if b.kind not in {"definite-item-cost", "existential-flat-surcharge", "existential-flat-discount"}
                ]
                if other_batches or len(surcharges) + len(discounts) > 1:
                    return Answer("decline", None, "flat surcharge requires one unique priced item in the same currency")
                base = evaluate(str(cost_row.value), {}, ctx.log, source="item-cost")
                if discounts:
                    disc = discounts[0]
                    if (
                        disc.value <= 0
                        or disc.value > cost_row.value
                        or cost_row.measure != disc.measure
                        or not finite_source_agrees(ctx, disc, aux.surface)
                        or disc.provenance.assumption
                    ):
                        return Answer("decline", None, "the discount and price need a compatible time and scope")
                    tail = uncovered_units(ctx.question, ctx.match.consumed)
                    before = (
                        len(tail) == 2
                        and ctx.reg.unit_in_category(tail[0], "temporal_before_preposition")
                        and _lemma(tail[1]) == disc.marker
                    )
                    if tail and not before:
                        return Answer("decline", None, "the discount does not establish that price restriction")
                    ctx.log.consumed_batch_keys.add(cost_row.key())
                    ctx.log.consumed_batch_keys.add(disc.key())
                    if before:
                        return Answer("number", base, "the quoted price before the discount")
                    total = evaluate(f"{base} - {disc.value}", {}, ctx.log, source="item-cost-with-discount")
                    return Answer(
                        "number", total,
                        f"price {cost_row.value} minus {disc.value} discount on {item!r}",
                        assumptions=(AnswerAssumption(
                            "discount-on-quoted-item",
                            f"The separate discount applies once to the quoted {item}.",
                            (cost_row.provenance.sentence, disc.provenance.sentence),
                        ),),
                    )
                if surcharges:
                    surcharge = surcharges[0]
                    if (
                        surcharge.value <= 0
                        or cost_row.measure != surcharge.measure
                        or not finite_source_agrees(ctx, surcharge, aux.surface)
                        or surcharge.provenance.assumption
                    ):
                        return Answer("decline", None, "the surcharge and price need a compatible time and scope")
                    tail = uncovered_units(ctx.question, ctx.match.consumed)
                    before = (
                        len(tail) == 2
                        and ctx.reg.unit_in_category(tail[0], "temporal_before_preposition")
                        and _lemma(tail[1]) == surcharge.marker
                    )
                    if tail and not before:
                        return Answer("decline", None, "the fee does not establish that price restriction")
                    ctx.log.consumed_batch_keys.add(cost_row.key())
                    ctx.log.consumed_batch_keys.add(surcharge.key())
                    if before:
                        return Answer("number", base, "the quoted price before the additional charge")
                    total = evaluate(f"{base} + {surcharge.value}", {}, ctx.log, source="item-cost-with-surcharge")
                    return Answer(
                        "number", total,
                        f"price {cost_row.value} plus {surcharge.value} surcharge on {item!r}",
                        assumptions=(AnswerAssumption(
                            "surcharge-on-quoted-item",
                            f"The separate fee applies once to the quoted {item}.",
                            (cost_row.provenance.sentence, surcharge.provenance.sentence),
                        ),),
                    )
                if uncovered_units(ctx.question, ctx.match.consumed):
                    return Answer("decline", None, "the fee does not establish that price restriction")
                ctx.log.consumed_batch_keys.add(cost_row.key())
                return Answer("number", base, f"definite quoted cost of {item!r}")
        return Answer(
            "decline", None,
            f"{len(prices)} price facts known for {item!r} — an "
            "item-cost ask needs exactly one",
        )
    # A cost and an explicit valuation for this item can coexist.
    # Account for the other basis without treating it as an operand.
    ctx.log.excluded_price_keys.update(
        (p.provenance.sentence, p.key()) for p in ctx.store.by_kind(Price)
        if p.item == item and p.basis != basis and not p.per
    )
    if owner:
        consume_unit_quotes(prices, ctx.log)
        ctx.log.consumed_valuation_keys.update(p.key() for p in prices)
        total = evaluate(
            f"{holdings[0].value} * {price.value}", {}, ctx.log, source="item-valuation"
        )
        return Answer(
            "number", total,
            f"{holdings[0].value} * {price.value} — valuation of {item!r} held by {owner!r}",
        )
    # Precision guard: an uncounted verbal item-discounting event ("The store
    # discounted the coat.") mutates the item's price by an unstated amount.
    vdiscs = [
        b for b in ctx.store.by_kind(BatchEvidence)
        if b.kind == "verbal-item-discount" and b.container == item
    ]
    vdisc_sentences = {b.provenance.sentence for b in vdiscs}
    for reading in ctx.premises:
        if reading.sentence_index in vdisc_sentences:
            continue
        for idx, u in enumerate(reading.units):
            if u.sense() != "verb":
                continue
            if not ctx.reg.word_in_category(u.features.get("fold", ""), "verbal_item_discount_verb"):
                continue
            matched_obj = any(
                ob.need == "dobj" and ob.met and ob.target is not None
                and ob.target.features.get("lemma") == item
                for ob in u.obligations()
            )
            if not matched_obj:
                for tail in reading.units[idx + 1:]:
                    if tail.sense() in ("punct", "conjunction"):
                        break
                    if tail.sense() == "noun" and tail.features.get("lemma") == item:
                        matched_obj = True
                        break
            if matched_obj:
                return Answer(
                    "decline", None,
                    f"uncounted discount applied to {item!r} — cannot use original price",
                )
    # Optional verbal flat item discount ("The store discounted the coat by 10
    # dollars. How much does the coat cost?").
    if vdiscs:
        if len(vdiscs) != 1 or len(prices) != 1:
            return Answer("decline", None, f"verbal item discount on {item!r} must be unique")
        from ..monetary import canonical_currency

        disc = vdiscs[0]
        supplier = price.provenance.attribution
        agent = disc.provenance.attribution
        if (
            disc.value <= 0
            or disc.value > price.value
            or (price.measure or canonical_currency(ctx.reg)) != disc.measure
            or (supplier and (not agent or supplier.actor != agent.actor))
            or ctx.log.narrative_position(disc) <= ctx.log.narrative_position(price)
            or any(q.measure == item for q in ctx.store.by_kind(Quantity))
        ):
            return Answer(
                "decline", None,
                f"verbal item discount {disc.value} cannot be applied safely to {item!r}",
            )
        net = evaluate(f"{price.value} - {disc.value}", {}, ctx.log, source="verbal-item-discount")
        consume_unit_quotes(prices, ctx.log)
        ctx.log.consumed_batch_keys.add(disc.key())
        return Answer(
            "number", net,
            f"price {price.value} minus {disc.value} verbal discount on {item!r}",
        )
    # Optional existential flat surcharge or discount ("A ticket costs 50
    # dollars. There is a 5 dollar surcharge / 10 dollar markdown. How much
    # does the ticket cost?").
    surcharges = [
        b for b in ctx.store.by_kind(BatchEvidence)
        if b.kind == "existential-flat-surcharge"
    ]
    discounts = [
        b for b in ctx.store.by_kind(BatchEvidence)
        if b.kind == "existential-flat-discount"
    ]
    if surcharges and discounts:
        return Answer(
            "decline", None,
            "flat surcharge requires one unique priced item in the same currency",
        )
    if discounts:
        from ..monetary import canonical_currency

        if (
            len(discounts) != 1
            or len(prices) != 1
            or len(ctx.store.by_kind(Price)) != 1
            or discounts[0].value <= 0
            or discounts[0].value > price.value
            or (price.measure or canonical_currency(ctx.reg)) != discounts[0].measure
            or any(
                q.measure == item
                and not (q.value == 1 and q.provenance.sentence == price.provenance.sentence)
                for q in ctx.store.by_kind(Quantity)
            )
        ):
            return Answer(
                "decline", None,
                "flat discount requires one unique priced item in the same currency",
            )
        from ..answer import AnswerAssumption
        from ..source_coverage import uncovered_units

        disc = discounts[0]
        aux = ctx.match.slots.get("aux") if ctx.match else None
        heads = [u for r in ctx.premises if r.sentence_index == price.provenance.sentence
                 for u in r.units if u.sense() == "verb" and _lemma(u) == price.verb]
        if (not aux or not finite_source_agrees(ctx, disc, aux.surface)
                or not finite_source_agrees(ctx, price, aux.surface)
                or len(heads) != 1 or (factual_perspective(aux.surface, ctx.reg) == PRESENT
                    and not is_singular_finite_form(heads[0].surface.casefold(), price.verb, ctx.reg))
                or disc.provenance.assumption or price.provenance.assumption):
            return Answer("decline", None, "the discount and price need a compatible time and scope")
        tail = uncovered_units(ctx.question, ctx.match.consumed)
        before = (len(tail) == 2 and ctx.reg.unit_in_category(tail[0], "temporal_before_preposition")
                  and _lemma(tail[1]) == disc.marker)
        if tail and not before:
            return Answer("decline", None, "the discount does not establish that price restriction")
        base = evaluate(str(price.value), {}, ctx.log, source="item-cost")
        consume_unit_quotes(prices, ctx.log)
        ctx.log.consumed_batch_keys.add(disc.key())
        if before:
            return Answer("number", base, "the quoted price before the discount")
        total = evaluate(f"{base} - {disc.value}", {}, ctx.log, source="item-cost-with-discount")
        return Answer(
            "number", total,
            f"price {price.value} minus {disc.value} discount on {item!r}",
            assumptions=(AnswerAssumption(
                "discount-on-quoted-item", f"The separate discount applies once to the quoted {item}.",
                (price.provenance.sentence, disc.provenance.sentence),
            ),),
        )
    if surcharges:
        from ..monetary import canonical_currency

        if (
            len(surcharges) != 1
            or len(prices) != 1
            or len(ctx.store.by_kind(Price)) != 1
            or surcharges[0].value <= 0
            or (price.measure or canonical_currency(ctx.reg)) != surcharges[0].measure
            or any(
                q.measure == item
                and not (q.value == 1 and q.provenance.sentence == price.provenance.sentence)
                for q in ctx.store.by_kind(Quantity)
            )
        ):
            return Answer(
                "decline", None,
                "flat surcharge requires one unique priced item in the same currency",
            )
        from ..answer import AnswerAssumption
        from ..source_coverage import uncovered_units

        surcharge = surcharges[0]
        aux = ctx.match.slots.get("aux") if ctx.match else None
        # A bare verb with a singular item cannot establish a present quote.
        heads = [u for r in ctx.premises if r.sentence_index == price.provenance.sentence
                 for u in r.units if u.sense() == "verb" and _lemma(u) == price.verb]
        if (not aux or not finite_source_agrees(ctx, surcharge, aux.surface)
                or not finite_source_agrees(ctx, price, aux.surface)
                or len(heads) != 1 or (factual_perspective(aux.surface, ctx.reg) == PRESENT
                    and not is_singular_finite_form(heads[0].surface.casefold(), price.verb, ctx.reg))
                or surcharge.provenance.assumption or price.provenance.assumption):
            return Answer("decline", None, "the surcharge and price need a compatible time and scope")
        tail = uncovered_units(ctx.question, ctx.match.consumed)
        before = (len(tail) == 2 and ctx.reg.unit_in_category(tail[0], "temporal_before_preposition")
                  and _lemma(tail[1]) == surcharge.marker)
        if tail and not before:
            return Answer("decline", None, "the fee does not establish that price restriction")
        base = evaluate(str(price.value), {}, ctx.log, source="item-cost")
        consume_unit_quotes(prices, ctx.log)
        ctx.log.consumed_batch_keys.add(surcharge.key())
        if before:
            return Answer("number", base, "the quoted price before the additional charge")
        total = evaluate(f"{base} + {surcharge.value}", {}, ctx.log, source="item-cost-with-surcharge")
        return Answer(
            "number", total,
            f"price {price.value} plus {surcharge.value} surcharge on {item!r}",
            assumptions=(AnswerAssumption(
                "surcharge-on-quoted-item", f"The separate fee applies once to the quoted {item}.",
                (price.provenance.sentence, surcharge.provenance.sentence),
            ),),
        )
    # Optional percentage sales tax ("A coat costs 50 dollars. The tax is 10
    # percent. How much does the coat cost in total?").
    tax_rows = [b for b in ctx.store.by_kind(BatchEvidence) if b.kind == "stated-tax-rate"]
    if ctx.query.get("include_tax") == "true":
        if len(tax_rows) != 1 or not (0 <= tax_rows[0].value <= 1):
            return Answer(
                "decline", None,
                "taxed item total requires one valid percentage tax rate",
            )
        tax = tax_rows[0]
        base = evaluate(str(price.value), {}, ctx.log, source="item-cost")
        total = evaluate(f"{base} + {base} * {tax.value}", {}, ctx.log, source="item-cost-with-tax")
        consume_unit_quotes(prices, ctx.log)
        ctx.log.consumed_batch_keys.add(tax.key())
        return Answer(
            "number", total,
            f"price {price.value} plus {tax.value * 100:g}% tax on {item!r}",
        )
    # An indefinite singular requests the unit quote, even when a purchased
    # lot is present. The definite form can still refer to the stated lot.
    noun = ctx.match.slots.get("item") if ctx.match else None
    if noun is not None and noun.features.get("qualifier") and ctx.reg.word_in_category(
        str(noun.features["qualifier"]), "discount_state_adjective"
    ):
        return Answer("decline", None, "discounted item asks must apply a stated discount")
    unit_request = _unit_request(ctx)
    quantities = [] if unit_request else [q for q in ctx.store.by_kind(Quantity) if q.measure == item]
    if not quantities:
        bare = evaluate(str(price.value), {}, ctx.log, source="item-cost")
        consume_unit_quotes(prices, ctx.log)
        return Answer(
            "number", bare, f"bare unit price of {item!r}"
        )
    if len(quantities) > 1:
        return Answer(
            "decline", None,
            f"{len(quantities)} quantities of {item!r} known — an "
            "item-cost ask needs exactly one to total",
        )
    qty = quantities[0]
    consume_unit_quotes(prices, ctx.log)
    total = evaluate(
        f"{qty.value} * {price.value}", {}, ctx.log, source="item-cost"
    )
    return Answer(
        "number", total,
        f"{qty.value} * {price.value} — qty x unit price of {item!r}",
    )
