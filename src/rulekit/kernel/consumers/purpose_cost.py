"""Project a closed ledger of actual charges onto one spending heading."""

from collections import Counter, defaultdict

from ...data.schemas import InferenceScope
from ..assumptions import assumption_source
from .stated import decline, stated, unscoped
from ..answer import Answer, AnswerAssumption, AnswerProof, ClarificationRequest, ProofStep, SemanticNode
from ..learn import _bound
from ..model import Expenditure, Price, Quantity
from ..monetary import priced_purchase
from ..numeric_evidence import audit_numeric_mentions
from ..pricing import expenditure_mentions, resolve_expenditure_prices
from ..purchase_expenses import explicit_payment_event
from ..reference_identity import reference_from_unit
from ..resource_equations import resource_residual
from ..settlement import settlement_view


def matches_denomination(ctx, currency):
    money = ctx.match.slots.get("money")
    return (not money or ctx.reg.unit_in_category(money, "uncountable_currency_noun")
            or reference_from_unit(money).head == currency)


def _heading(row, reg):
    """An explicit heading wins. Missing and competing classifications stay open."""
    if not row.qualifier and reg.word_in_category(row.item, "spending_purpose"):
        return row.item, True
    headings = {frame.purpose for frame in reg.expenditure_classes
                if reg.word_in_category(row.item, frame.item)
                and (frame.qualifier is None
                     or reg.word_in_category(row.qualifier, frame.qualifier))}
    return (next(iter(headings)) if len(headings) == 1 else None), False


def _evidence(ctx, rows):
    """Require an actual, fully attributed event per sentence.

    The purchase fold owns the complete coordinated list and its prices.
    Match each supporting count and price to its own line, never a sum.
    """
    expected = defaultdict(Counter)
    support = {}
    quantities = list(ctx.store.by_kind(Quantity))
    prices = list(ctx.store.by_kind(Price))
    if len(ctx.store.facts) != len(rows) + len(quantities) + len(prices):
        return None
    for row in rows:
        source = row.provenance
        reading = ctx.premises[source.sentence]
        verb = reading.unit(row.event)
        actor = _bound(verb, "subject") if verb else None
        if (not actor or actor.sense() not in {"name", "pronoun"} or not row.complete
                or source.assumption or source.modal or source.temporal
                or row.supplier or row.channel or row.account or row.cost_reference
                or (row.lot_measure and (row.lot_measure != row.item or row.lot_quantity != 1))
                or not ctx.reg.word_in_category(row.measure or "", "currency_unit")):
            return None
        ref = reference_from_unit(actor)
        if (not ref.resolved or ref.described or ref.head != row.entity
                or (ref != ctx.query_reference() and actor.sense() != "name")):
            return None
        expected[source.sentence].update(expenditure_mentions(row).values())
        counts = [q for q in quantities if q.provenance.sentence == source.sentence
                  and q.entity_ref == ref and q.verb == row.verb and not q.time]
        if row.basis == "payment":
            category = ("spending_purpose" if ctx.reg.word_in_category(row.item, "spending_purpose")
                        else "purchase_item")
            counts = [q for q in counts if explicit_payment_event(
                reading, row, q, ctx.reg, target_category=category)]
            quotes = []
        elif row.basis == "purchase":
            # A leading restriction, second predicate, or owned target needs
            # its own attribution before it can enter this projection.
            units = [u for u in reading.units if u.sense() not in {"article", "punct"}]
            if (units[:2] != [actor, verb] or not ctx.reg.word_in_category(row.verb, "purchase")
                    or any(u.sense() in {"verb", "modal", "time"} or u.features.get("owner")
                           or u.features.get("label") for u in units[2:])):
                return None
            counts = [q for q in counts if q.measure.split("[", 1)[0] == row.item
                      and (q.measure_qualifier or "") == row.qualifier
                      and q.value == (row.quantity if row.quantity is not None else 1)]
            quotes = [p for p in prices if p.provenance.sentence == source.sentence
                      and p.item.split("[", 1)[0] == row.item and (p.qualifier or "") == row.qualifier
                      and p.verb == row.verb and not p.per and (not p.measure or p.measure == row.measure)
                      and p.value == (row.unit_price if row.unit_price is not None else row.value)]
            if len(quotes) != 1 or len(counts) != 1:
                return None
            quote, = quotes
            # A structured line emits its own count and price together.
            # Folded prices instead carry the original event occurrence.
            if quote.occurrence is None:
                if not (quote.provenance.source == counts[0].provenance.source == source.source):
                    return None
            elif priced_purchase(quote, counts) is None:
                return None
            prices.remove(quote)
        else:
            return None
        if len(counts) != 1:
            return None
        quantities.remove(counts[0])
        support[row.key()] = (row, counts[0], *quotes)
    if (quantities or prices or set(expected) != {s.sentence_index for s in ctx.premises}
            or audit_numeric_mentions(ctx.premises, expected, missing="missing", duplicate="duplicate")):
        return None
    return support


def _uncertain(reason):
    return Answer("decline", None, reason, clarification=ClarificationRequest(reason, ()))


def expenditure_by_purpose(ctx):
    purpose = ctx.query["purpose"]
    buyer = ctx.query_reference()
    if unscoped(ctx) or ctx.query.get("qualifier") or not buyer or buyer.described or not buyer.resolved:
        return decline("the expense needs a resolved buyer and an unrestricted heading")
    rows = ctx.store.by_kind(Expenditure)
    support = _evidence(ctx, rows)
    if not support:
        return decline("every expense needs one complete actual transaction with its own price")
    view = settlement_view(ctx, record=False)
    if isinstance(view, Answer):
        return view
    _, settled = view
    # Reconcile before filtering. A settlement represents the same cost even
    # when that cost falls outside the question's purpose.
    payments = {payment.key() for _, payment, _ in settled}
    for _, payment, charge in settled:
        support[charge.key()] += support[payment.key()]
    own = [e for e in rows if e.entity == buyer.head and e.key() not in payments]
    if not own or len({e.measure for e in own}) != 1:
        return decline("one buyer and currency must identify the expenses")
    currency = own[0].measure
    if not matches_denomination(ctx, currency):
        return decline("the question names another denomination")
    resolved, error = resolve_expenditure_prices(own, ctx.log)
    if error or any(e.value is None for e in resolved):
        return decline(error or "every expense needs a price")
    classified = []
    for row in resolved:
        heading, explicit = _heading(row, ctx.reg)
        if not heading:
            return _uncertain(f"Which spending category covers the {row.item} in sentence {row.provenance.sentence + 1}?")
        classified.append((row, heading, explicit))
    selected = [e for e, heading, _ in classified if heading == purpose]
    if not selected:
        return decline("no expense establishes the requested purpose")
    if len({explicit for _, heading, explicit in classified if heading == purpose}) > 1:
        return _uncertain("Does the stated category amount already cover the individual charges?")
    paid = set()
    for row in selected:
        if row.basis != "payment":
            continue
        key = row.item, row.qualifier, row.value
        if key in paid and not any(ctx.reg.unit_in_category(u, "additive_discourse_adverb")
                                   for u in ctx.premises[row.provenance.sentence].units):
            return _uncertain("Do the repeated amounts describe separate payments?")
        paid.add(key)
    if len(rows) == 1 and selected[0].basis == "payment" and classified[0][2]:
        row, = selected
        ctx.log.consumed_expenditure_keys.add(row.key())
        return stated(ctx, row, row.value, "purpose-payment", unit=currency,
                      supporting=support[row.key()][1:])
    return _total(ctx, rows, classified, selected, support, currency)


def _assumptions(ctx, classified):
    """Only the actual classified lines, including justified exclusions.

    An event may price multiple items, so sentence or verb identity alone
    would attach the convention to the wrong evidence.
    """
    sources, descriptions = [], []
    for row, heading, explicit in classified:
        if explicit:
            continue
        item = f"{row.qualifier} {row.item}".strip()
        source = assumption_source(row, ctx.log)
        sources.append(source.model_copy(update={"details": (item, heading)}))
        unit = row.measure if row.value == 1 else ctx.reg.singular_to_plural.get(row.measure, row.measure)
        descriptions.append(f"Classify the {item} charge of {row.value:g} {unit} as {heading}.")
    if not sources:
        return ()
    scope = InferenceScope(ask=ctx.ask.id, question=ctx.question.sentence_index,
                           activity=ctx.query["consumer"], sources=tuple(sources))
    return (AnswerAssumption(
        "expenditure-classification",
        " ".join(descriptions),
        tuple(sorted({s.sentence for s in sources})), scope=scope,
    ),)


def _total(ctx, rows, classified, selected, support, currency):
    purpose = ctx.query["purpose"]
    total = resource_residual([e.value for e in selected], [], ctx.log, source="expenditure-by-purpose")
    target = SemanticNode("purpose-cost", (("entity", ctx.query["entity"]), ("purpose", purpose),
                                          ("unit", currency), ("value", total)))
    steps = []
    included_keys = set()
    for row, heading, explicit in classified:
        included = heading == purpose
        evidence = support[row.key()]
        node = SemanticNode("expense-class", (("item", row.item), ("qualifier", row.qualifier),
                                             ("heading", heading), ("included", included),
                                             ("value", row.value), ("unit", currency)))
        rule = "stated-purpose" if explicit else "conventional-purpose"
        detail = f"{'Include' if included else 'Exclude'} this charge under {heading}."
        steps.append(ProofStep("scope/" + rule, node, evidence, detail))
        if included:
            included_keys.update(e.key() for e in evidence if isinstance(e, Expenditure))
    others = tuple(e for e in rows if e.entity != ctx.query["entity"])
    if others:
        steps.append(ProofStep("scope/other-buyers", target, others, "Exclude charges made by other buyers."))
    ctx.log.consumed_expenditure_keys.update(included_keys)
    ctx.log.excluded_expenditure_keys.update(e.key() for e in rows if e.key() not in included_keys)
    # Each supporting quote has been matched to the same currency, event,
    # count and item, including the separately scoped excluded lines.
    ctx.log.consumed_currency_price_keys.update(p.key() for p in ctx.store.by_kind(Price))
    detail = f"Count each settled or priced charge for {purpose} once."
    steps.append(ProofStep("inference/expenditure-by-purpose", target, tuple(support[e.key()][0] for e in selected), detail))
    return Answer("number", total, detail, AnswerProof(target, tuple(steps)),
                  assumptions=_assumptions(ctx, classified))
