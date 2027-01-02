"""Use a measured unit price for inverse purchases and changes in asset value."""

from math import isfinite

from ....data.schemas import PurchaseScope
from ....kernel.answer import (
    Answer,
    AnswerAssumption,
    AnswerProof,
    ClarificationOption,
    ClarificationRequest,
    ProofStep,
    SemanticNode,
)
from ....kernel.composition_evidence import closed_evidence, finish_batch_answer
from ....kernel.consumers import consumer
from ....kernel.deixis import Origo, Referent, resolve
from ....kernel.evaluate import evaluate
from ....kernel.model import BatchEvidence, Expenditure, Price, Quantity
from ....kernel.purchase_expenses import purchase_ledger
from ....kernel.rate_calculation import convert_units
from ....kernel.reference_bindings import referenced_forms_agree
from ....kernel.reference_identity import constrains, reference_from_unit
from ....kernel.resource_equations import resource_residual
from ....kernel.source_coverage import purchase_purpose_roles, quantity_ledger_source_units
from ....kernel.temporal import PAST, PRESENT, logic_perspective

ATTRIBUTION = "single-purchase-cash-difference"


def _display(ctx, value, unit):
    label = unit if value == 1 else ctx.reg.singular_to_plural.get(unit, unit)
    return f"{value:g} {label}"


def _attribution(ctx, spent, sentences):
    scope = ctx.log.purchase_scope
    amount = _display(ctx, spent, scope.currency)
    description = (f"The full cash decrease after other payments ({amount}) went toward {scope.item}."
                   if any(e.deduction is not None for e in scope.expenses) else
                   f"The entire cash decrease ({amount}) went toward {scope.item} on this outing.")
    assumption = AnswerAssumption(ATTRIBUTION, description, tuple(sorted(sentences)), scope,
                                  policy="purchase_reading")
    if ctx.reg.purchase_reading == "word-problem" and ctx.interpretation is None:
        return (assumption,), None
    prompt = f"Was the full remaining amount of {amount} spent on {scope.item} during this outing?"
    option = ClarificationOption(
        ATTRIBUTION, "Yes, attribute the full remainder", description,
        SemanticNode("PurchaseAttribution", (("actor", scope.actor), ("item", scope.item),
                                             ("amount", spent), ("currency", scope.currency))),
    )
    confirmed = ctx.interpretation == ATTRIBUTION
    return ((assumption,) if confirmed else ()), ClarificationRequest(
        prompt, (option,), selected=ATTRIBUTION if confirmed else None,
    )


def _purchase_time(ctx, movement, opening, closing):
    """Both clause layouts supply the same two finite observations.

    A completed preparation can precede a narrative present departure
    when the outing itself is in the narrative present. The reverse shift
    provides no such ordering. A habitual or prospective inquiry cannot
    select a completed purchase.
    """
    if not ctx.reg.word_in_category(ctx.match.slots["aux"].surface.casefold(), "past_factual_auxiliary"):
        return None
    outing, start, end = (
        logic_perspective(form, ctx.reg)
        for form in (movement.surface, opening.provenance.temporal_perspective, closing.provenance.temporal_perspective)
    )
    if outing == PRESENT and start == PAST and end == PRESENT:
        return "prior-preparation"
    if start == end == PAST and outing in (PAST, PRESENT):
        return "past"
    if start == end == outing == PRESENT:
        return "narrative-present"
    return None


def _purchase_proof(ctx, ledger, decrease, spent, amount, value, confirmed):
    scope = ctx.log.purchase_scope
    opening, closing, price = ledger.opening, ledger.closing, ledger.price
    target = SemanticNode("MeasuredPurchase", (("actor", scope.actor), ("item", scope.item),
                                              ("value", value), ("unit", ctx.query["unit"])))
    time = {
        "prior-preparation": "The opening amount was established before the departure described in the present tense.",
        "past": "Both cash observations describe a past visit.",
        "narrative-present": "Both observations use the narrative present.",
    }
    steps = [ProofStep("purchase-cash-change", SemanticNode("CashDecrease", (
        ("actor", scope.actor), ("item", scope.item), ("site", scope.site or ""),
        ("purpose_sentence", scope.purpose_sentence), ("basis", scope.basis),
        ("opening", scope.opening), ("closing", scope.closing), ("decrease", decrease),
        ("currency", scope.currency),
    )), (opening, closing), f"{time[scope.basis]} {scope.opening:g} − {scope.closing:g} = "
        f"{_display(ctx, decrease, scope.currency)}.")]
    for expense in scope.expenses:
        excluded = expense.deduction is None
        source = tuple(r for r in ledger.facts if r.provenance.sentence == expense.sentence)
        detail = f"{expense.actor} spent {_display(ctx, expense.value, expense.currency)}"
        if expense.item:
            detail += f" on {expense.item}"
        detail += (". This is a different participant's payment." if excluded else
                   f". Deduct {_display(ctx, expense.deduction, scope.currency)} once.")
        steps.append(ProofStep("purchase-separate-expense" if excluded else "purchase-other-expense",
                               SemanticNode("Payment", (("actor", expense.actor), ("item", expense.item),
                                                        ("included", not excluded), ("value", expense.value),
                                                        ("currency", expense.currency))), source, detail))
    origin = "stated" if ledger.allocation else "confirmed" if confirmed else "assumed"
    costs = "".join(f" − {e.deduction:g}" for e in scope.expenses if e.deduction is not None)
    attribution = f"{decrease:g}{costs} = " if costs else ""
    steps.append(ProofStep("purchase-attribution", SemanticNode("PurchaseAttribution", (
        ("origin", origin), ("item", scope.item), ("amount", spent), ("currency", scope.currency),
    )), (ledger.allocation,) if ledger.allocation else (),
        f"{origin.capitalize()} allocation to {scope.item} of {attribution}{_display(ctx, spent, scope.currency)}."))
    detail = f"{spent:g} ÷ {scope.price:g} = {_display(ctx, amount, scope.unit)}"
    if scope.unit != ctx.query["unit"]:
        detail += f" = {_display(ctx, value, ctx.query['unit'])}"
    steps.append(ProofStep("inverse-measured-purchase", target, (price,), detail + "."))
    return AnswerProof(target, tuple(steps))


def _decline(reason):
    return Answer("decline", None, reason)


def _inverse_purchase(ctx, rows, price):
    # Intent anchors the outing. Two visits by the same buyer are
    # still distinct candidates, even with identical products.
    actor = reference_from_unit(ctx.match.slots["who"])
    purposes = [
        Referent("purchase-purpose", (r.sentence_index, roles[0].display(), roles[1].display()),
                 roles, sentence=r.sentence_index)
        for r in ctx.premises if (roles := purchase_purpose_roles(r, ctx.reg))
    ]

    def same_purchase(candidate, origo):
        buyer, item, _, _ = candidate.payload
        return buyer == actor and item.head == ctx.query["item"] and not item.described

    purpose = resolve(purposes, Origo(sentence=ctx.question.sentence_index), dimension="purchase-purpose",
                      filters=(same_purchase,), journal=ctx.log.journal, source="measured-purchase-purpose")
    openings = [r for r in rows if r.kind == "purchase-cash-opening"]
    closings = [r for r in rows if r.kind == "purchase-cash-closing"]
    if (
        purpose is None or len(purposes) != 1
        or len(openings) != 1
        or len(closings) != 1
    ):
        return _decline(
            "an inverse purchase needs one product purpose and before-and-after cash amounts"
        )
    _, _, movement, site = purpose.payload
    opening, closing = openings[0], closings[0]
    if (
        any(r.entity_ref != actor for r in (opening, closing))
        or not referenced_forms_agree((*ctx.premises, ctx.question), actor, ctx.reg)
        or price.item != ctx.query["item"]
        or any(r.assumption for r in ctx.premises)
        or opening.provenance.sentence <= purpose.sentence
        or closing.source_position <= opening.source_position
        or any(not isfinite(r.value) or r.value < 0 for r in (opening, closing))
    ):
        return _decline(
            "the cash change and quoted product must belong to the same single purchase"
        )
    basis = _purchase_time(ctx, movement, opening, closing)
    if not basis:
        return _decline("the cash observations must bound one completed purchase in the same outing")
    amounts = [
        convert_units(
            r.value,
            r.measure,
            price.measure,
            ctx.reg,
            ctx.log,
            source="purchase-cash-denomination",
        )
        for r in (opening, closing)
    ]
    if any(v is None for v in amounts) or amounts[0] < amounts[1]:
        return _decline(
            "the closing cash must not exceed the opening amount in a compatible currency"
        )
    ctx.log.purchase_scope = PurchaseScope(
        actor=actor.display(), site=site.display() if site else None, item=price.item,
        movement=movement.surface, basis=basis, purpose_sentence=purpose.sentence,
        quote_sentence=price.provenance.sentence, opening_sentence=opening.provenance.sentence,
        closing_sentence=closing.provenance.sentence, opening=amounts[0], closing=amounts[1],
        currency=price.measure, price=price.value, unit=price.per,
    )
    ledger = purchase_ledger(ctx, actor, opening, closing, price)
    if ledger is None:
        prompt = ("Which other payments or receipts affected this buyer's cash during the outing? "
                  "Specify their amounts and what each payment covered.")
        return Answer("decline", None, prompt, clarification=ClarificationRequest(prompt, ()))
    facts = ledger.facts
    ctx.log.purchase_scope = ctx.log.purchase_scope.model_copy(update={
        "expenses": tuple(ledger.expenses),
        "allocation_sentence": ledger.allocation.provenance.sentence if ledger.allocation else None,
    })
    decrease = resource_residual(
        [amounts[0]], [amounts[1]], ctx.log, source="purchase-cash-spent"
    )
    deductions = [e.deduction for e in ledger.expenses if e.deduction is not None]
    spent = resource_residual([decrease], deductions, ctx.log,
                              source="purchase-other-expenses") if deductions else decrease
    if spent <= 0:
        return _decline("a completed purchase needs a positive expenditure")
    if price.per != ctx.query["unit"] and (price.per, ctx.query["unit"]) not in ctx.reg.conversions:
        return _decline("the purchased measure must match the quoted measurement dimension")
    assumptions, clarification = (), None
    if not ledger.allocation:
        sources = {purpose.sentence, price.provenance.sentence,
                   opening.provenance.sentence, closing.provenance.sentence}
        sources.update(e.sentence for e in ledger.expenses if e.deduction is not None)
        assumptions, clarification = _attribution(ctx, spent, sources)
        if clarification and not clarification.selected:
            return Answer("decline", None, clarification.prompt, clarification=clarification)
    amount = evaluate(
        "spent / unit_price",
        dict(spent=spent, unit_price=price.value),
        ctx.log,
        source="inverse-measured-purchase",
    )
    value = convert_units(
        amount,
        price.per,
        ctx.query["unit"],
        ctx.reg,
        ctx.log,
        source="purchased-measure-output",
    )
    ctx.log.consumed_expenditure_keys.update(r.key() for r in facts if isinstance(r, Expenditure))
    proof = _purchase_proof(ctx, ledger, decrease, spent, amount, value, clarification is not None)
    answer = finish_batch_answer(
        ctx, facts, value, "divide the attributed cash decrease by the measured unit price",
        assumptions=assumptions, proof=proof,
    )
    answer.clarification = clarification
    return answer


def _valuation_change(ctx, rows, price):
    quantities = list(ctx.store.by_kind(Quantity))
    facts = rows + [price] + quantities
    operands = [(price, [price.value])]
    covered = {}
    scales = [r for r in rows if r.kind == "valuation-scale"]
    sellers = [r for r in rows if r.kind == "valuation-seller"]
    if (
        len(scales) != 1
        or len(sellers) != 1
        or len(rows) != 2
        or len(quantities) != 1
    ):
        return _decline(
            "a value change needs one observed measurement, scale and matching unit quote"
        )
    scale, seller, opening = scales[0], sellers[0], quantities[0]
    asset = reference_from_unit(ctx.match.slots["who"])
    if (
        asset != opening.entity_ref
        or scale.entity_ref != asset
        or not constrains(seller.container_ref, asset)
        or asset.owner != seller.entity_ref
        or price.item != asset.head
        or ctx.query.get("property")
        and scale.measure != ctx.query["property"]
        or not ctx.reg.word_in_category(opening.verb, "measurement_mass_verb")
        or not ctx.reg.word_in_category(opening.measure, "mass_unit")
        or not isfinite(opening.value)
        or opening.value < 0
        or not isfinite(scale.fraction)
        or scale.fraction <= 1
        or scale.provenance.sentence <= opening.provenance.sentence
        or seller.provenance.sentence <= scale.provenance.sentence
    ):
        return _decline(
            "the valuation must identify the same owned asset, measurement and subsequent increase"
        )
    reading = next(
        r for r in ctx.premises if r.sentence_index == opening.provenance.sentence
    )
    footprint = quantity_ledger_source_units(reading, [opening], ctx.reg)
    if not footprint:
        return _decline(
            "the observed measurement must have a complete source clause"
        )
    covered[reading.sentence_index] = footprint
    growth = evaluate(
        "opening * (factor - 1)",
        dict(opening=opening.value, factor=scale.fraction),
        ctx.log,
        source="measured-asset-growth",
    )
    growth = convert_units(
        growth,
        opening.measure,
        price.per,
        ctx.reg,
        ctx.log,
        source="valuation-measure-unit",
    )
    if growth is None:
        return _decline(
            "the asset measurement must match the quoted price dimension"
        )
    value = evaluate(
        "growth * unit_price",
        dict(growth=growth, unit_price=price.value),
        ctx.log,
        source="measurement-based-value-increase",
    )
    operands += [(opening, [opening.value]), (scale, [scale.fraction])]
    if not closed_evidence(ctx, facts, operands, covered=covered):
        return _decline("every measurement, cash amount, quote and condition must be explained")
    return finish_batch_answer(
        ctx, facts, value, "apply the explicit unit quote to the conserved measurement or monetary difference",
    )


@consumer("measured-value-account", account_descriptions=True,
    batch_kinds=(
        "difference-allocation", "outing-expense", "personal-expense", "purchase-cash-closing",
        "purchase-cash-opening", "valuation-scale", "valuation-seller",
    ),
    fact_kinds=("Expenditure", "Price", "Quantity"),
)
def consume(ctx):
    rows = list(ctx.store.by_kind(BatchEvidence))
    prices = list(ctx.store.by_kind(Price))
    if len(prices) != 1:
        return _decline("one unambiguous measured unit quote is required")
    price = prices[0]
    if (
        not isfinite(price.value)
        or price.value <= 0
        or not price.per
        or not price.measure
    ):
        return _decline(
            "the measured quote needs a positive price and explicit denomination and unit"
        )
    if ctx.query["operation"] == "inverse-purchase":
        answer = _inverse_purchase(ctx, rows, price)
    elif ctx.query["operation"] == "valuation-change":
        answer = _valuation_change(ctx, rows, price)
    else:
        return _decline("the measured value operation is not declared")
    if answer.committed:
        ctx.log.consumed_currency_price_keys.add(price.key())
        ctx.log.consumed_quoted_price_keys.add(price.key())
    return answer
