"""Evidence shared by quoted costs, purchase counts and purchased capacity."""
from __future__ import annotations

from dataclasses import replace

from .stated import decline, stated, unscoped
from ..composition_evidence import closed_evidence
from ..evidence_selection import Selection
from ..evaluate import evaluate
from ..model import BatchEvidence, Expenditure, Price
from ..monetary import canonical_currency, canonical_price
from ..pricing import consume_unit_quotes, resolve_unit_quotes
from ..temporal import PAST, PRESENT, factual_perspective, finite_source_agrees, logic_perspective


def item_quote(ctx, item) -> Selection[Price] | None:
    prices = tuple(p for p in ctx.store.by_kind(Price) if p.item == item)
    if not prices:
        return None
    target = ctx.query_reference("item")
    price = resolve_unit_quotes(prices, ctx.reg, ctx.log)
    if price is None or (target and (not target.resolved or target.owner or target.label
                                    or target.qualifiers != ((price.qualifier,) if price.qualifier else ()))):
        return Selection.blocked("the requested item needs one agreeing price and unit basis")
    return Selection(price, prices)


def quoted_cost(ctx, item, subject=None):
    """A self-contained current quote has no buyer, bill or adjustment to infer."""
    if not ctx.store.facts or not all(isinstance(p, Price) for p in ctx.store.facts):
        return None
    selected = item_quote(ctx, item)
    if selected is None:
        return None
    if selected.failure:
        return selected.decline()
    prices = selected.sources
    aux = ctx.match.slots.get("aux") or ctx.match.slots.get("be")
    counted = subject is not None or "qty_value" in ctx.query
    qty = (float(subject.features["value"]) if subject is not None
           else ctx.query_number("qty_value") if counted else 1)
    # Preserve the original mention of each agreeing restatement, even
    # when the store retained only one Price. Only other items are disjoint.
    quotes = tuple(ctx.store.by_kind(Price))
    repeated = tuple(replace(p, provenance=agreement.deduped)
                     for p in quotes for agreement in ctx.store.agreement_ambiguities
                     if p.key() == agreement.key and p.provenance == agreement.retained
                     and agreement.deduped.sentence != p.provenance.sentence)
    if (not aux or factual_perspective(aux.surface, ctx.reg) != PRESENT
            or unscoped(ctx) or qty <= 0 or not float(qty).is_integer()
            or any(p.provenance.attribution or p.provenance.assumption or p.basis or p.per
                   or not ctx.reg.word_in_category(p.verb, "price_verb")
                   or not finite_source_agrees(ctx, p, aux.surface) for p in quotes + repeated)):
        return decline("a direct quote needs a single explicit current price basis")
    from ..source_coverage import price_source_units
    covered = {p.provenance.sentence: price_source_units(ctx.premises[p.provenance.sentence], p, ctx.reg)
               for p in quotes + repeated if p.provenance.source == "fold"}
    if not closed_evidence(ctx, quotes, [(p, [p.value]) for p in quotes + repeated],
                           covered=covered, question_values=[qty] if counted else ()):
        return decline("the quote has an unread restriction")
    selected = replace(selected, supporting=tuple(r for r in repeated if r.item == item))
    price = canonical_price(selected.value, ctx.reg, ctx.log)
    if price is None:
        return decline("the quoted currency must be convertible")
    value = evaluate("price * count", dict(price=price, count=qty), ctx.log, source="quoted-cost")
    if subject is not None:
        ctx.log.source_operands[ctx.question.sentence_index, subject.uid] = qty
    ctx.log.excluded_price_keys.update((r.provenance.sentence, r.key()) for r in quotes if r.item != item)
    consume_unit_quotes(prices, ctx.log)
    return selected.project(ctx, "quoted-cost", value, "Apply the agreed quote to the requested count",
                            unit=canonical_currency(ctx.reg))


def purchase_count(ctx):
    """An actual purchased lot establishes a count even with an unknown price."""
    from . import project_from

    q = ctx.query
    verb = q.get("verb", "")
    if not ctx.reg.word_in_category(verb, "purchase") or not ctx.match:
        return None
    expenses = list(ctx.store.by_kind(Expenditure))
    if not (any(b.kind == "container-capacity-lot" for b in ctx.store.by_kind(BatchEvidence))
            or (len(expenses) == len(ctx.store.facts) == 1 and expenses[0].lot_quantity is not None)):
        return None
    aux = ctx.match.slots.get("aux")
    if (unscoped(ctx) or not aux or factual_perspective(aux.surface, ctx.reg) != PAST
            or q.get("measure_qualifier") or ctx.query_reference().described):
        return decline("purchase recall needs one completed, matching lot")
    for reading in ctx.premises:
        heads = [u for u in reading.units if u.sense() == "verb" and u.features.get("lemma") == verb]
        if len(heads) != 1 or logic_perspective(heads[0].surface, ctx.reg) != PAST:
            return decline("the stated purchase must match the completed activity")
    lot = project_from("single-entity", ctx, q["measure"], buyer=q["entity"], role="purchased-lot")
    if lot is not None:
        if lot.failure:
            return lot.decline()
        return lot.project(ctx, "purchased-containers", lot.value.count(ctx),
                           "Count the containers purchased in this lot", unit=q["measure"])
    row, = expenses
    if (not row.complete or row.basis != "purchase" or row.verb != verb or row.qualifier
            or row.entity != q["entity"] or row.lot_measure != q["measure"]
            or row.lot_quantity <= 0 or not float(row.lot_quantity).is_integer()
            or not closed_evidence(ctx, expenses, [(row, [row.lot_quantity])])):
        return decline("the purchase must establish the requested lot count")
    ctx.log.consumed_expenditure_keys.add(row.key())
    return stated(ctx, row, row.lot_quantity, "purchase-count", unit=row.lot_measure)


def uniform_lot_price(ctx, item):
    """An owned bill can price a single explicitly uniform unpriced lot."""
    from ..model import Quantity
    from ..source_coverage import uncovered_units

    lots = [e for e in ctx.store.by_kind(Expenditure) if e.uniform_price]
    totals = list(ctx.store.by_kind(Quantity))
    if len(lots) != 1 or len(totals) != 1 or len(ctx.store.facts) != 2:
        return None
    lot, = lots
    bill, = totals
    aux = ctx.match.slots.get("aux")
    if (unscoped(ctx) or not aux or factual_perspective(aux.surface, ctx.reg) != PAST
            or not lot.complete or lot.basis != "purchase" or lot.item != item or lot.qualifier
            or lot.value is not None or not lot.lot_quantity or lot.lot_quantity <= 0
            or lot.entity != bill.owner or bill.provenance.sentence <= lot.provenance.sentence
            or not ctx.reg.word_in_category(bill.measure, "currency_unit")
            or not ctx.reg.word_in_category(bill.entity, "basket_summary_noun")
            or not finite_source_agrees(ctx, lot, aux.surface)):
        return decline("a uniform lot needs its own buyer and total bill")
    index = bill.provenance.sentence
    units = uncovered_units(ctx.premises[index])
    if (len(units) != 6 or not ctx.reg.unit_in_category(units[0], "prenominal_group_total_marker")
            or not ctx.reg.unit_in_category(units[1], "price_anaphor")
            or not ctx.reg.unit_in_category(units[2], "partitive")
            or not ctx.reg.unit_in_category(units[3], "basket_summary_noun")
            or not ctx.reg.unit_in_category(units[4], "copula") or units[5].features.get("value") != bill.value
            or not closed_evidence(ctx, [lot, bill], [(lot, [lot.lot_quantity]), (bill, [bill.value])],
                                   covered={index: tuple(u.uid for u in units)})):
        return decline("the stated total must price the whole lot")
    value = evaluate("total / count", dict(total=bill.value, count=lot.lot_quantity),
                     ctx.log, source="uniform-lot-price")
    ctx.log.consumed_expenditure_keys.add(lot.key())
    return Selection(lot, (lot, bill)).project(ctx, "uniform-lot-price", value,
                                              "Divide the bill equally among the purchased items", unit=bill.measure)


def purchased_contents(ctx):
    """An actual load may be per container or stated for the group."""
    from ..model import Quantity
    from ..source_coverage import uncovered_units
    from ..reference_identity import reference_from_unit

    q = ctx.query
    if not q.get("place_fallback_entity") or not ctx.match:
        return None
    lots = [r for r in ctx.store.by_kind(BatchEvidence) if r.kind == "container-capacity-lot"]
    amounts = list(ctx.store.by_kind(Quantity))
    if not lots or not amounts:
        return None
    place = ctx.match.slots.get("place")
    prep = ctx.match.slots.get("prep")
    be = ctx.match.slots.get("verb")
    if (len(lots) != 1 or len(amounts) != 1 or unscoped(ctx)
            or not place or place.features.get("number") != "plural"
            or not prep or not ctx.reg.unit_in_category(prep, "measurement_container_location_preposition")
            or not be or factual_perspective(be.surface, ctx.reg) != PRESENT):
        return decline("the load needs a single identified container group")
    lot, = lots
    load, = amounts
    index = load.provenance.sentence
    units = uncovered_units(ctx.premises[index])
    each = len(units) == 4 and ctx.reg.unit_in_category(units[0], "partitive_distributive_quantifier")
    if (len(units) != 3 + int(each) or index <= lot.provenance.sentence
            or load.entity_ref != ctx.query_reference() or lot.container != load.entity
            or load.measure != q["measure"] or load.measure != lot.measure or load.measure_qualifier
            or not ctx.reg.unit_in_category(units[-2], "contain_include_verb")
            or logic_perspective(units[-2].surface, ctx.reg) != PRESENT
            or reference_from_unit(units[-3]) != load.entity_ref
            or units[-3].features.get("number") != ("singular" if each else "plural")
            or units[-1].features.get("value") != load.value or min(lot.value, lot.per_member) <= 0
            or not closed_evidence(ctx, [lot, load], [(lot, [lot.value, lot.per_member]), (load, [load.value])],
                                   covered={index: tuple(u.uid for u in units)})):
        return decline("only explicit contents of the purchased containers establish the load")
    value = evaluate("count * load" if each else "load", dict(count=lot.value, load=load.value),
                     ctx.log, source="purchased-contents")
    if value > lot.value * lot.per_member:
        return decline("the stated load exceeds capacity")
    return Selection(load, (load,), (lot,)).project(ctx, "purchased-contents", value,
                                                  "Actual contents of the purchased containers", unit=load.measure)
