"""Project a closed ledger of actual charges onto one spending heading."""

from collections import Counter, defaultdict
from dataclasses import dataclass, replace

from ....data.schemas import InferenceScope
from ....kernel.answer import (
    Answer,
    AnswerAssumption,
    AnswerProof,
    ClarificationRequest,
    ProofStep,
    SemanticNode,
)
from ....kernel.assumptions import assumption_source
from ....kernel.evidence_contract import Evidence, evidence_selector
from ....kernel.evidence_selection import decline, stated, unscoped
from ....kernel.learn import bound_unit, has_indefinite_singular_determiner
from ....kernel.model import Atom, Expenditure, Predication, Price, Quantity, VerbalRelation
from ....kernel.monetary import priced_purchase
from ....kernel.numeric_evidence import audit_numeric_mentions, numeric_mentions
from ....kernel.pricing import expenditure_mentions, resolve_expenditure_prices
from ....kernel.purchase_expenses import explicit_payment_event
from ....kernel.reference_identity import distinct_references, reference_from_unit
from ....kernel.resource_equations import resource_residual
from ....kernel.settlement import settlement_view


def matches_denomination(ctx, currency):
    money = ctx.match.slots.get("money")
    return (not money or ctx.reg.unit_in_category(money, "uncountable_currency_noun")
            or reference_from_unit(money).head == currency)


def _applies(frame, row, reg):
    if frame.basis and row.basis != frame.basis or not reg.word_in_category(row.item, frame.item):
        return False
    if not row.qualifier:
        return not frame.qualifier
    category = frame.qualifier or frame.preserving_qualifier
    return bool(category and reg.word_in_category(row.qualifier, category))


@dataclass(frozen=True)
class _Decision:
    row: Expenditure
    included: bool
    heading: str | None
    explicit: bool = False
    excluded_by: tuple[str, ...] = ()


def _product(row):
    item = f"{row.qualifier} {row.item}".strip()
    if row.lot_measure and row.lot_measure != row.item:
        return f"{row.lot_measure} of {item}"
    return item


def _classify(ctx, row, purpose):
    """Decide membership only for this question. An unknown is never a negative."""
    if not row.qualifier and ctx.reg.word_in_category(row.item, "spending_purpose"):
        return _Decision(row, row.item == purpose, row.item, explicit=True)
    frames = [f for f in ctx.reg.expenditure_classes if _applies(f, row, ctx.reg)]
    positive = {f.purpose for f in frames if f.effect == "include"}
    negative = {f.purpose for f in frames if f.effect == "exclude"}
    if not positive.intersection(negative):
        if len(positive) == 1:
            heading, = positive
            return _Decision(row, heading == purpose, heading)
        if purpose in negative:
            exclusions = tuple(sorted({f.item for f in frames if f.purpose == purpose}))
            return _Decision(row, False, None, excluded_by=exclusions)
    issue = "competing" if positive else "modifier" if row.qualifier else "missing"
    actor = ctx.query_reference().head.capitalize()
    unit = row.measure if row.value == 1 else ctx.reg.singular_to_plural.get(row.measure, row.measure)
    return _uncertain(
        f"Should the charge of {row.value:g} {unit} for the {_product(row)} in sentence "
        f"{row.provenance.sentence + 1} count toward {actor}'s spending on {purpose}?", issue,
    )


def _independent_event(ctx, reading, facts, buyer):
    """Only a separate, positively attributed event can leave the buyer's ledger.

    A dated or located purchase can retain a count and price without a
    complete Expenditure. Its price still needs its own event and source.
    """
    units = [u for u in reading.units if u.sense() not in {"article", "punct"}]
    if len(units) < 3 or not facts:
        return False
    actor, verb = units[:2]
    ref = reference_from_unit(actor)
    if (actor.sense() != "name" or not ref.resolved or ref.described
            or not distinct_references(ref, buyer) or verb.sense() != "verb"
            or bound_unit(verb, "subject") is not actor
            or not any(ctx.reg.unit_in_category(verb, cat) for cat in ("purchase", "spend_verb"))
            or any(u.sense() in {"name", "pronoun", "verb", "modal", "possessive"}
                   or u.features.get("owner") or u.features.get("label") for u in units[2:])):
        return False
    for fact in facts:
        event = fact.provenance.attribution
        if (fact.provenance.modal or not isinstance(fact, (Expenditure, Quantity, Price, Atom,
                                                         Predication, VerbalRelation))
                or (event and (event.actor != ref or event.position != verb.span[0] or event.recipient))
                or getattr(fact, "entity", ref.head) != ref.head
                or isinstance(fact, Predication) and fact.subject_ref != ref
                or isinstance(fact, Quantity) and fact.entity_ref != ref
                or isinstance(fact, Expenditure) and (
                    fact.account or fact.supplier or fact.channel or fact.cost_reference
                    or not fact.complete or fact.event != verb.uid)):
            return False
    rows = [f for f in facts if isinstance(f, Expenditure)]
    if rows:
        expected = Counter(v for e in rows for v in expenditure_mentions(e).values())
    else:
        # Only an attributed purchase may explain a detached price. A
        # quote, shared bill or unrelated number cannot be excluded by name.
        counts = [f for f in facts if isinstance(f, Quantity)]
        prices = [f for f in facts if isinstance(f, Price)]
        if (len(counts) != 1 or len(prices) != 1 or prices[0].per
                or not ctx.reg.unit_in_category(verb, "purchase")
                or not priced_purchase(prices[0], counts)):
            return False
        # Without the complete expense fold, require a known date or
        # venue attachment. An extra account or beneficiary may link buyers.
        for prep in (u for u in units if u.sense() == "preposition"):
            target = bound_unit(prep, "object")
            if not target or not (
                    ctx.reg.unit_in_category(prep, "transaction_price_preposition")
                    and ctx.reg.unit_in_category(target, "currency_measure")
                    or ctx.reg.unit_in_category(prep, "event_time_preposition")
                    and ctx.reg.unit_in_category(target, "named_calendar_period")
                    or ctx.reg.unit_in_category(prep, "spatial_location_preposition")
                    and ctx.reg.unit_in_category(target, "shopping_venue")):
                return False
        expected = Counter([prices[0].value])
        item = bound_unit(verb, "dobj")
        if item and item.features.get("value_kind"):
            expected.update([counts[0].value])
    return numeric_mentions(reading) == expected


def _buyer_scope(ctx, buyer):
    by_source = defaultdict(list)
    for fact in ctx.store.facts:
        by_source[fact.provenance.sentence].append(fact)
    outside = {r.sentence_index for r in ctx.premises
               if _independent_event(ctx, r, by_source[r.sentence_index], buyer)}
    return outside, tuple(f for f in ctx.store.facts if f.provenance.sentence in outside)


def _purchase_line(ctx, reading, actor, verb, row, counts, prices, assertions):
    """Recover exactly one product and its charge, retaining the lot as a separate operand."""
    units = [u for u in reading.units if u.sense() not in {"article", "punct"}]
    if (units[:2] != [actor, verb] or not ctx.reg.word_in_category(row.verb, "purchase")
            or any(u.sense() in {"verb", "modal", "time"} or u.features.get("owner")
                   or u.features.get("label") or len(reference_from_unit(u).qualifiers) > 1 for u in units[2:])):
        return None
    packaged = row.lot_measure and row.lot_measure != row.item
    head = row.lot_measure or row.item
    modifier = row.item if packaged else row.qualifier
    amount = row.quantity if row.quantity is not None else row.lot_quantity
    if packaged and any(reference_from_unit(u).described for u in units[2:]
                        if u.features.get("lemma") == head):
        return None
    if packaged and amount is None:
        # The purchase fold represents an unnumbered package by its
        # predication. It does not assert an implicit numerical count.
        lines = [f for f in assertions if f.provenance.sentence == row.provenance.sentence
                 and f.subject_ref == reference_from_unit(actor) and f.verb == row.verb
                 and f.dobj == head and f.polarity]
    else:
        lines = [q for q in counts if q.measure.split("[", 1)[0] == head
                 and (q.measure_qualifier or "") == modifier
                 and q.value == (amount if amount is not None else 1)
                 and (not packaged or (q.content_ref and q.content_ref.head == row.item
                                        and q.content_ref.resolved and not q.content_ref.described))]
    if len(lines) != 1:
        return None
    line, = lines
    quotes = [p for p in prices if p.provenance.sentence == row.provenance.sentence
              and p.item.split("[", 1)[0] == head and (p.qualifier or "") == modifier
              and p.verb == row.verb and not p.per and (not p.measure or p.measure == row.measure)
              and p.value == (row.unit_price if row.unit_price is not None else row.value)]
    if not quotes and row.lot_measure and row.value is not None:
        # A whole-lot cost is carried directly by Expenditure. Multiplying
        # this amount by the package count would treat it as a unit quote.
        amount_unit = reading.unit(row.position)
        if (not amount_unit or amount_unit.features.get("value") != row.value
                or amount_unit.features.get("lemma") != row.measure):
            return None
        return line, ()
    if len(quotes) != 1 or not isinstance(line, Quantity):
        return None
    quote, = quotes
    if quote.occurrence is None:
        if not (quote.provenance.source == line.provenance.source == row.provenance.source):
            return None
    elif priced_purchase(quote, lines) is None:
        return None
    return line, (quote,)


def _evidence(ctx, rows, outside):
    """Require an actual, fully attributed event per sentence.

    The purchase fold owns the complete coordinated list and its prices.
    Match each supporting count and price to its own line, never a sum.
    """
    expected = defaultdict(Counter)
    support = {}
    premises = [r for r in ctx.premises if r.sentence_index not in outside]
    facts = [f for f in ctx.store.facts if f.provenance.sentence not in outside]
    quantities = [f for f in facts if isinstance(f, Quantity)]
    prices = [f for f in facts if isinstance(f, Price)]
    assertions = [f for f in facts if isinstance(f, Predication)]
    if len(facts) != len(rows) + len(quantities) + len(prices) + len(assertions):
        return None
    for row in rows:
        source = row.provenance
        reading = ctx.premises[source.sentence]
        verb = reading.unit(row.event)
        actor = bound_unit(verb, "subject") if verb else None
        if (not actor or actor.sense() not in {"name", "pronoun"} or not row.complete
                or source.assumption or source.modal or source.temporal
                or row.supplier or row.channel or row.account or row.cost_reference
                or (row.lot_quantity is not None and row.lot_quantity <= 0)
                or (row.lot_measure and row.lot_measure != row.item
                    and not ctx.reg.partitive_applies_to(row.lot_measure, row.item))
                or not ctx.reg.word_in_category(row.measure or "", "currency_unit")):
            return None
        ref = reference_from_unit(actor)
        if (not ref.resolved or ref.described or ref.head != row.entity
                or ref != ctx.query_reference()):
            return None
        expected[source.sentence].update(expenditure_mentions(row).values())
        counts = [q for q in quantities if q.provenance.sentence == source.sentence
                  and q.entity_ref == ref and q.verb == row.verb and not q.time]
        if row.basis == "payment":
            counts = [q for q in counts if explicit_payment_event(
                reading, row, q, ctx.reg, for_classification=True)]
            if len(counts) != 1:
                return None
            line, quotes = counts[0], ()
        elif row.basis == "purchase":
            match = _purchase_line(ctx, reading, actor, verb, row, counts, prices, assertions)
            if not match:
                return None
            line, quotes = match
        else:
            return None
        (quantities if isinstance(line, Quantity) else assertions).remove(line)
        for quote in quotes:
            prices.remove(quote)
        support[row.key()] = (row, line, *quotes)
    if (quantities or prices or assertions or set(expected) != {s.sentence_index for s in premises}
            or audit_numeric_mentions(premises, expected, missing="missing", duplicate="duplicate")):
        return None
    return support


def _uncertain(prompt, issue="overlap"):
    return Answer("decline", None, f"[expense-{issue}] {prompt}", clarification=ClarificationRequest(prompt, ()))


@evidence_selector(Evidence((), ("Expenditure", "Price", "Quantity", "Predication", "VerbalRelation", "Atom")))
def expenditure_by_purpose(ctx):
    purpose = ctx.query["purpose"]
    buyer = ctx.query_reference()
    if unscoped(ctx) or ctx.query.get("qualifier") or not buyer or buyer.described or not buyer.resolved:
        return decline("[expense-scope] The buyer or the question’s restrictions are unresolved.")
    outside, others = _buyer_scope(ctx, buyer)
    rows = [e for e in ctx.store.by_kind(Expenditure) if e.provenance.sentence not in outside]
    support = _evidence(ctx, rows, outside)
    if not support:
        return decline("[expense-evidence] Each charge needs a complete transaction with its own price.")
    # Package counts refer to the container while the expense names its
    # contents. A payment for either might be the same transaction.
    for charge in rows:
        if charge.basis != "purchase":
            continue
        for payment in rows:
            if payment.basis != "payment" or payment.item not in (charge.item, charge.lot_measure):
                continue
            reading = ctx.premises[payment.provenance.sentence]
            count = charge.quantity or charge.lot_quantity or 1
            if (charge.lot_measure and charge.lot_measure != charge.item
                    or payment.lot_measure and payment.lot_measure != payment.item
                    or payment.lot_quantity is not None and payment.lot_quantity != count
                    or count != 1 and any(u.features.get("lemma") == payment.item
                                          and has_indefinite_singular_determiner(reading, u, ctx.reg)
                                          for u in reading.units)):
                return _uncertain("Which purchased lot does the payment settle?", "settlement")
    view = settlement_view(ctx, record=False)
    if isinstance(view, Answer):
        return replace(view, reason=f"[expense-settlement] {view.reason}")
    _, settled = view
    # Reconcile before filtering. A settlement represents the same cost even
    # when that cost falls outside the question's purpose.
    payments = {payment.key() for _, payment, _ in settled}
    for _, payment, charge in settled:
        support[charge.key()] += support[payment.key()]
    own = [e for e in rows if e.entity == buyer.head and e.key() not in payments]
    if not own or len({e.measure for e in own}) != 1:
        return decline("[expense-scope] One buyer and currency must identify the expenses.")
    currency = own[0].measure
    if not matches_denomination(ctx, currency):
        return decline("[expense-scope] The question names another denomination.")
    resolved, error = resolve_expenditure_prices(own, ctx.log)
    if error or any(e.value is None for e in resolved):
        return decline(error or "every expense needs a price")
    classified = []
    for row in resolved:
        decision = _classify(ctx, row, purpose)
        if isinstance(decision, Answer):
            return decision
        classified.append(decision)
    selected = [d.row for d in classified if d.included]
    if not selected:
        return decline("no expense establishes the requested purpose")
    if len({d.explicit for d in classified if d.included}) > 1:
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
    if not others and len(rows) == 1 and selected[0].basis == "payment" and classified[0].explicit:
        row, = selected
        ctx.log.consumed_expenditure_keys.add(row.key())
        return stated(ctx, row, row.value, "purpose-payment", unit=currency,
                      supporting=support[row.key()][1:])
    return _total(ctx, rows, classified, selected, support, currency, others)


def _assumptions(ctx, classified):
    """Only the actual classified lines, including justified exclusions.

    An event may price multiple items, so sentence or verb identity alone
    would attach the convention to the wrong evidence.
    """
    sources, descriptions = [], []
    for decision in classified:
        if decision.explicit:
            continue
        row = decision.row
        item = _product(row)
        source = assumption_source(row, ctx.log)
        unit = row.measure if row.value == 1 else ctx.reg.singular_to_plural.get(row.measure, row.measure)
        charge = f"the {item} charge of {row.value:g} {unit}"
        if decision.excluded_by:
            purpose = ctx.query["purpose"]
            details = (item, "exclude", purpose, *decision.excluded_by)
            descriptions.append(f"Exclude {charge} from {purpose}.")
        else:
            details = (item, decision.heading)
            descriptions.append(f"Classify {charge} as {decision.heading}.")
        sources.append(source.model_copy(update={"details": details}))
    if not sources:
        return ()
    scope = InferenceScope(ask=ctx.ask.id, question=ctx.question.sentence_index,
                           activity=ctx.query["consumer"], sources=tuple(sources))
    return (AnswerAssumption(
        "expenditure-classification",
        " ".join(descriptions),
        tuple(sorted({s.sentence for s in sources})), scope=scope,
    ),)


def _total(ctx, rows, classified, selected, support, currency, others):
    purpose = ctx.query["purpose"]
    total = resource_residual([e.value for e in selected], [], ctx.log, source="expenditure-by-purpose")
    target = SemanticNode("purpose-cost", (("entity", ctx.query["entity"]), ("purpose", purpose),
                                          ("unit", currency), ("value", total)))
    steps = []
    included_keys = set()
    for decision in classified:
        row, heading, included = decision.row, decision.heading, decision.included
        evidence = support[row.key()]
        node = SemanticNode("expense-class", (("item", row.item), ("qualifier", row.qualifier),
                                             ("heading", heading or ""), ("included", included),
                                             ("purpose", purpose), ("excluded_by", ", ".join(decision.excluded_by)),
                                             ("value", row.value), ("unit", currency)))
        if decision.excluded_by:
            rule = "purpose-exclusion"
            detail = f"Exclude {_product(row)} from {purpose} under {', '.join(decision.excluded_by)}."
        else:
            rule = "stated-purpose" if decision.explicit else "conventional-purpose"
            detail = f"Count this charge under {heading}." if included else f"This charge belongs to {heading}."
        steps.append(ProofStep("scope/" + rule, node, evidence, detail))
        if included:
            included_keys.update(e.key() for e in evidence if isinstance(e, Expenditure))
    if others:
        steps.append(ProofStep("scope/other-buyers", target, others, "Exclude charges made by other buyers."))
        ctx.log.excluded_expenditure_keys.update(f.key() for f in others if isinstance(f, Expenditure))
        ctx.log.excluded_price_keys.update((f.provenance.sentence, f.key()) for f in others if isinstance(f, Price))
    ctx.log.consumed_expenditure_keys.update(included_keys)
    ctx.log.excluded_expenditure_keys.update(e.key() for e in rows if e.key() not in included_keys)
    # Each supporting quote has been matched to the same currency, event,
    # count and item, including the separately scoped excluded lines.
    ctx.log.consumed_currency_price_keys.update(p.key() for p in ctx.store.by_kind(Price)
                                                if (p.provenance.sentence, p.key()) not in ctx.log.excluded_price_keys)
    detail = f"Count each settled or priced charge for {purpose} once."
    steps.append(ProofStep("inference/expenditure-by-purpose", target, tuple(support[e.key()][0] for e in selected), detail))
    return Answer("number", total, detail, AnswerProof(target, tuple(steps)),
                  assumptions=_assumptions(ctx, classified))
