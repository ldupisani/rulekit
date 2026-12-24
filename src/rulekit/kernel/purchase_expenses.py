"""Close other monetary events against a single buyer's stated cash interval."""

from dataclasses import dataclass, field
from math import isfinite

from ..data.schemas import PurchaseExpense
from .composition_evidence import closed_evidence
from .model import BatchEvidence, Expenditure, Fact, Price, Quantity
from .monetary import convert_money
from .reference_identity import distinct_references, reference_from_unit
from .source_coverage import uncovered_units
from .temporal import PAST, PRESENT, logic_perspective


@dataclass
class PurchaseLedger:
    opening: BatchEvidence
    closing: BatchEvidence
    price: Price
    facts: list[Fact] = field(init=False)
    operands: list[tuple[Fact, list[float]]] = field(init=False)
    covered: dict[int, tuple[int, ...]] = field(default_factory=dict)
    expenses: list[PurchaseExpense] = field(default_factory=list)
    allocation: BatchEvidence | None = None

    def __post_init__(self):
        self.facts = [self.opening, self.closing, self.price]
        self.operands = [(r, [r.value]) for r in self.facts]

    def include(self, event, payer, item, deduction):
        self.facts.append(event)
        self.operands.append((event, [event.value]))
        self.expenses.append(PurchaseExpense(
            sentence=event.provenance.sentence, actor=payer.display(), item=item,
            value=event.value, currency=event.measure, deduction=deduction,
        ))


def explicit_payment_event(reading, expense, quantity, reg, *, for_classification=False):
    """Verify one complete payment and its co-emitted count at the same token."""
    if (expense.basis != "payment" or not expense.complete or expense.value is None
            or (not for_classification and (expense.qualifier or expense.lot_measure))
            or expense.supplier or expense.channel or expense.account
            or (quantity.entity, quantity.verb, quantity.measure, quantity.value, quantity.segment)
            != (expense.entity, expense.verb, expense.measure, expense.value, expense.position)):
        return None
    units = list(uncovered_units(reading))
    if len(units) >= 6 and reg.word_in_category(units[1].surface.casefold(), "additive_discourse_adverb"):
        units.pop(1)
    if len(units) < 5:
        return None
    subject, verb, amount, prep, head = units[:5]
    target = head
    if expense.lot_measure and expense.lot_measure != expense.item:
        from .expense_learning import purchase_target

        product = purchase_target(reading, head, reg)
        if (len(units) != 7 or not product or product[0] is not units[-1]
                or product[2].get("lot_measure") != expense.lot_measure
                or reference_from_unit(head).described):
            return None
        target = product[0]
    elif len(units) != 5:
        return None
    payer = reference_from_unit(subject)
    number = subject.features.get("number")
    if subject.sense() == "pronoun":
        number = reg.pronoun_agreement(subject.surface.casefold(), number)
    entry = reg.lexicon.get(verb.surface.casefold())
    if not entry or entry.number_for_sense("verb") not in (None, number):
        return None
    product = reference_from_unit(target)
    if (not payer.resolved or payer != quantity.entity_ref or payer.described
            or verb.uid != expense.event or amount.uid != expense.position
            or not reg.word_in_category(prep.surface.casefold(), "spend_target_prep")
            or not product.resolved or product.owner or product.label or product.head != expense.item
            or product.qualifiers != ((expense.qualifier,) if expense.qualifier else ())
            or not (reg.word_in_category(expense.item, "purchase_item") or for_classification and (
                reg.word_in_category(expense.item, "spending_purpose")
                or any(reg.word_in_category(expense.item, frame.item) for frame in reg.expenditure_classes)))):
        return None
    return payer, verb.surface


def purchase_ledger(ctx, buyer, opening, closing, price):
    """One attribution per sentence. No unmatched event or operand may disappear."""
    scope = ctx.log.purchase_scope
    ledger = PurchaseLedger(opening, closing, price)
    anchors = {scope.purpose_sentence, scope.opening_sentence, scope.closing_sentence, scope.quote_sentence}
    for reading in ctx.premises:
        index = reading.sentence_index
        if index in anchors:
            continue
        facts = [f for f in ctx.store.facts if f.provenance.sentence == index]
        if len(facts) == 1 and isinstance(facts[0], BatchEvidence):
            event = facts[0]
            payer, verb, item = event.entity_ref, event.provenance.temporal_perspective, event.container
            if not payer or not payer.resolved:
                return None
            if event.kind not in {"personal-expense", "outing-expense", "difference-allocation"}:
                return None
        elif len(facts) == 2 and any(isinstance(f, Expenditure) for f in facts):
            event = next(f for f in facts if isinstance(f, Expenditure))
            quantity = next((f for f in facts if isinstance(f, Quantity)), None)
            if not quantity or not (payment := explicit_payment_event(reading, event, quantity, ctx.reg)):
                return None
            payer, verb = payment
            item = event.item
            ledger.facts.append(quantity)
            ledger.covered[index] = tuple(u.uid for u in uncovered_units(reading))
        else:
            return None

        tense = logic_perspective(verb, ctx.reg)
        if tense != PAST and not (tense == PRESENT and scope.basis != "past"):
            return None
        if isinstance(event, BatchEvidence) and event.kind == "difference-allocation":
            if (ledger.allocation or payer != buyer or event.measure != scope.item
                    or index <= scope.opening_sentence):
                return None
            ledger.allocation = event
            ledger.facts.append(event)
            continue
        if not isfinite(event.value) or event.value <= 0:
            return None
        if distinct_references(payer, buyer):
            # A second name or an explicitly separate personal account.
            # A bare role alone could redescribe the buyer.
            if not (any(u.sense() == "name" and reference_from_unit(u) == payer for u in reading.units)
                    or (isinstance(event, BatchEvidence) and event.kind == "personal-expense"
                        and payer.owner == buyer)):
                return None
            ledger.include(event, payer, item, None)
            continue

        during = isinstance(event, BatchEvidence) and event.kind == "outing-expense"
        if (payer != buyer or not item or item == scope.item or index <= scope.opening_sentence
                or (index >= scope.closing_sentence and not during)):
            return None
        cost = convert_money(event.value, event.measure, price.measure, ctx.reg, ctx.log)
        if cost is None:
            return None
        ledger.include(event, payer, item, cost)

    if ledger.allocation and any(e.deduction is not None for e in ledger.expenses):
        return None
    if not closed_evidence(ctx, ledger.facts, ledger.operands, covered=ledger.covered):
        return None
    return ledger
