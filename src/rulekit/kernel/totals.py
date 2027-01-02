"""The total folds: every helper that turns facts into ONE number.

Moved out of `answer.py` UNCHANGED (session-4 refactor, step C) — each
function is byte-for-byte the one that lived there, and the consumer golden
master (tests/test_consumer_golden_master.py) plus the full eight-slice gate
pinned the move. `answer.py` keeps the dispatch (`answer()`), the `Answer`
type and the question-side reader (`_question_reference_time`); this module
holds the store-side arithmetic: the signed entity fold and its variants,
purchase/revenue/superordinate/qualified totals, the combined-holder
enumeration, and the conversion plumbing they share.

The import direction is one-way BY DESIGN: totals -> answer (for `Answer`)
and totals -> nothing else in the kernel above it. `answer.py` must never
import this module back — `_unit_price_from_total` lives HERE rather than
there for exactly that reason (it folds `_purchase_total`).
"""

from __future__ import annotations
from dataclasses import replace
from .reference_identity import ReferenceIdentity, scope_entity_store, scope_reference_store

from ..data.registry import Registry
from .evaluate import ArithmeticLog, evaluate
from .evidence_contract import Evidence, evidence_selector
from .facts import FactStore
from .model import (
    Discount,
    GroupTotal,
    PercentChange,
    Predication,
    Price,
    Quantity,
    Rate,
    Relation,
)
from .answer import Answer
from .measures import (
    _measure_substance_guard,
    _resolve_dimension_measure,
    _resolve_measure,
)


def accumulation_sign(verb: str, reg: Registry, strict: bool = False, measure: str | None = None) -> int | None:
    """The verb's accumulation direction from its polarity category. In
    strict mode an UNTAGGED verb returns None — defaulting 'put half in
    savings' to +1 is how a deposit inflates a balance. Sign facts are
    DATA (acquire/lose members); code never defaults them silently."""
    if measure is not None:
        base_measure = str(measure).split("[", 1)[0]
        if (
            reg.word_in_category(verb, "surface_recoating_verb")
            and reg.word_in_category(base_measure, "non_creative_paint_target")
        ):
            return 0
        if (
            reg.word_in_category(verb, "culinary_preparation_verb")
            and reg.word_in_category(base_measure, "raw_ingredient_noun")
        ):
            return None if strict else 0
    if (
        reg.word_in_category(verb, "replacement_neutral_verb")
        or reg.word_in_category(verb, "ambiguous_duplication_verb")
        or reg.word_in_category(verb, "non_loss_damage_verb")
    ):
        return None if strict else 0
    for tag in reg.word_categories.get(verb, ()):
        if reg.root_sense(tag) == "noun":
            continue
        chain = reg.cat_ancestors(tag)
        for cat in chain:
            if cat in reg.category_polarity:
                return reg.category_polarity[cat]
    inflected_polarities: set[int] = set()
    for surface, lem in reg.verb_lemmas.items():
        if lem != verb:
            continue
        for tag in reg.word_categories.get(surface, ()):
            if reg.root_sense(tag) == "noun":
                continue
            for cat in reg.cat_ancestors(tag):
                if cat in reg.category_polarity:
                    inflected_polarities.add(reg.category_polarity[cat])
                    break
    if len(inflected_polarities) == 1:
        return next(iter(inflected_polarities))
    if reg.word_in_category(verb, "holding_preserving_action") or any(
        lem == verb and reg.word_in_category(surface, "holding_preserving_action")
        for surface, lem in reg.verb_lemmas.items()
    ):
        if (
            measure is not None
            and reg.word_in_category(verb, "measurement_mass_verb")
            and reg.word_in_category(str(measure).split("[", 1)[0], "mass_measure")
        ):
            return None if strict else 1
        return 0
    return None if strict else 1


# Keep the original internal spelling for existing kernel callers.
_sign = accumulation_sign


def _resolve_relation(store: FactStore, relation: Relation, log: ArithmeticLog) -> Relation | None:
    """Recover an omitted item from the exact standard's unique inventory.

    Saturation and comparison validation share this projection. Other actors
    cannot supply the measure, and multiple measures remain ambiguous before
    filtering by the activity predicate.
    """
    if relation.measure is not None:
        return relation
    from . import deixis

    scoped = scope_reference_store(store, relation.standard_ref)
    if scoped is None:
        return None
    quantities = [q for q in scoped.by_kind(Quantity) if q.entity == relation.standard_ref.head]
    candidates = {q.measure for q in quantities}
    recovered = deixis.resolve(
        [deixis.Referent(dimension=deixis.DISCOURSE, key=measure)
         for measure in sorted(candidates)],
        deixis.Origo(sentence=relation.provenance.sentence),
        deixis.constant, dimension=deixis.DISCOURSE, journal=log.journal,
        source="relation-elided-measure",
    )
    if recovered is None:
        return None
    # The noun itself was omitted, so its unique observed modifier belongs to
    # the recovered item. This is not a bare-noun -> subset alias: an explicit
    # measure returned above unchanged. Rival modifiers retain an unconstrained
    # whole-item interpretation rather than selecting one of their amounts.
    modifiers = {q.measure_qualifier or None for q in quantities if q.measure == recovered.key}
    qualifier = relation.measure_qualifier
    if qualifier is None and len(modifiers) == 1:
        qualifier = next(iter(modifiers))
    return replace(relation, measure=recovered.key, measure_qualifier=qualifier)


def _relation_item_evidence(store, relation, reference, measure, reg, log):
    """The comparison supplies its item constraint and both observed roles."""
    if relation.standard_measure:
        standard = reference == relation.standard_ref
        return _item_evidence(store, reference, relation.operand_measure(reference), relation.verb,
                              relation.standard_qualifier if standard else relation.measure_qualifier,
                              (reference,), reg, log)
    return _item_evidence(store, reference, measure, relation.verb,
                          relation.measure_qualifier,
                          (relation.subject_ref, relation.standard_ref), reg, log)


def _combined_standard(store, reg, relation, log):
    """A named sum requires every member's independently supported amount.

    Never store the sum alongside its components or infer a missing share.
    """
    from .comparison_scope import compatible_evidence

    parts, evidence = [], []
    if not relation.standard_members or relation.provenance.scope:
        return None
    state = any(reg.word_in_category(relation.verb, c) for c in ("state", "non_event_verb"))
    for member in relation.standard_members:
        ref = ReferenceIdentity(member)
        projection = _relation_item_evidence(store, relation, ref, relation.measure, reg, log)
        if projection is None:
            return None
        scoped, rows, measure = projection
        if (measure != relation.measure or not compatible_evidence(relation, ref, rows, log)
                or any(q.provenance.modal or q.provenance.assumption or q.entity_ref.described
                       or q.provenance.scope or q.provenance.temporal for q in rows)):
            return None
        value = (_entity_total(scoped, reg, member, measure, log) if state
                 else _verb_total(scoped, member, measure, relation.verb, log))
        if value is None:
            return None
        parts.append(str(value))
        evidence.extend(rows)
    return evaluate(" + ".join(parts), {}, log, source="combined-standard"), tuple(evidence)


def _subtype_quantity(store, reg, relation, measure, qualifier, log):
    """One holder's exact item class, for synthesis and equation checking.

    Select the qualifier before normalizing compatibility keys. An activity
    comparison uses that class's complete activity total, never the running
    total across other classes. Unclassified counted events cannot be assigned
    to a class, and mixed-time anchors remain unresolved.
    """
    scoped = scope_reference_store(store, relation.subject_ref)
    if scoped is None:
        return None
    entity = relation.subject_ref.head

    def state(verb):
        return any(reg.word_in_category(verb, cat) for cat in ("state", "non_event_verb"))

    state_relation = state(relation.verb)
    candidates = [q for q in scoped.by_kind(Quantity)
                  if q.entity == entity and q.measure.split("[", 1)[0] == measure
                  and (not qualifier or q.measure_qualifier == qualifier)
                  and (state(q.verb) if state_relation else q.verb == relation.verb)]
    if len({(q.measure_qualifier, q.time) for q in candidates}) != 1:
        return None
    if qualifier and any(
        q.entity == entity and q.measure.split("[", 1)[0] == measure
        and not q.measure_qualifier and not state(q.verb)
        and (state_relation or q.verb == relation.verb)
        for q in scoped.by_kind(Quantity)
    ):
        return None
    scoped = FactStore(facts=[
        replace(f, measure=measure)
        if isinstance(f, Quantity) and f.entity == entity
        and f.measure.split("[", 1)[0] == measure else f
        for f in scoped.facts if not isinstance(f, Relation)
        and not (isinstance(f, Quantity) and f.entity == entity
                 and f.measure.split("[", 1)[0] == measure
                 and qualifier and f.measure_qualifier != qualifier)
    ], references=scoped.references)
    value = (_entity_total(scoped, reg, entity, measure, log) if state_relation else
             _verb_total(scoped, entity, measure, relation.verb, log))
    return replace(candidates[0], value=value) if value is not None else None


def _item_evidence(store, reference, measure, verb, qualifier, peers, reg, log):
    """Project one role onto its item, independently of its actor.

    Compatibility keys may have been split by the fact store; the separate
    item qualifier remains authoritative. An omitted flat modifier can alias
    an explicit modifier only in a unique compatible projection. A derived
    bare state is not permission to replace a stated qualified snapshot.
    The caller still chooses the state or activity fold and its time scope.
    """
    from .measures import _resolve_measure_against

    scoped = scope_reference_store(store, reference)
    if scoped is None:
        return None
    quantities = [q for q in scoped.by_kind(Quantity) if q.entity == reference.head]
    measure = _resolve_measure_against(
        measure, {q.measure.split("[", 1)[0] for q in quantities}, reg,
        journal=log.journal)
    if measure is None:
        return None
    quantities = [q for q in quantities if q.measure.split("[", 1)[0] == measure]
    state = any(reg.word_in_category(verb, category)
                for category in ("state", "non_event_verb"))
    if not state:
        quantities = [q for q in quantities if q.verb == verb]
        # A positive object-bearing predication states an event without a
        # count, even when no explicit quantifier is present. A known subtotal
        # cannot account for its unknown contribution to the requested item.
        if any(p.polarity and p.subject == reference.head and p.verb == verb
               and p.dobj is not None and p.dobj.split("[", 1)[0] == measure
               for p in scoped.by_kind(Predication)):
            return None
    wanted = qualifier or None
    if wanted:
        observed = set()
        for side in peers:
            other = scope_reference_store(store, side)
            if other is not None:
                observed.update(q.measure_qualifier for q in other.by_kind(Quantity)
                                if q.entity == side.head and q.measure.split("[", 1)[0] == measure
                                and (state or q.verb == verb) and q.measure_qualifier)
        exact = [q for q in quantities if q.measure_qualifier == wanted]
        bare = [q for q in quantities if not q.measure_qualifier]
        direct_bare = [q for q in bare if not q.provenance.source.startswith("synth/")]
        # A directly stated whole does not identify a part. A whole state
        # may coexist with a separately known part; an unqualified event is
        # an additional occurrence whose contribution to the part is unknown.
        if direct_bare and (not state or any(not q.is_state for q in direct_bare)):
            return None
        bare = [q for q in bare if q.provenance.source.startswith("synth/")]
        if state and any(q.is_state and not q.provenance.source.startswith("synth/")
                         for q in exact):
            # A synthesized whole projection cannot mask a directly asserted
            # part. A directly stated whole, however, is not that same part.
            bare = [q for q in bare if not (q.is_state and q.provenance.source.startswith("synth/"))]
        if bare and observed != {wanted}:
            return None
        if state and any(q.is_state for q in exact) and any(q.is_state for q in bare):
            return None  # a whole and its part cannot be added or identified
        quantities = exact + bare
    if not quantities:
        return None
    selected = set(quantities)
    # Explicit subsets use one local measure key. Unconstrained whole-item
    # folds retain their part keys so a whole never gets added to its parts.
    def project(q):
        return replace(q, measure=measure) if wanted or not state else q
    evidence = FactStore(
        facts=[project(f) if isinstance(f, Quantity) and f in selected else f
               for f in scoped.facts if not isinstance(f, Relation)
               and not (isinstance(f, Quantity) and f.entity == reference.head
                        and f.measure.split("[", 1)[0] == measure
                        and (state or f.verb == verb) and f not in selected)],
        references=scoped.references,
    )
    return evidence, [project(q) for q in quantities], measure


def _unmeasured_change(p: Predication, store: FactStore, reg: Registry | None = None) -> bool:
    """An asserted holding change cannot stand for a zero change.

    Keep explicit vagueness separate from an ordinary unnumbered object.
    A specialised reader may already have accounted for this occurrence.
    """
    if p.provenance.modal or not p.polarity or not p.dobj or p.provenance.source != "fold":
        return False
    if reg and (reg.word_in_category(p.verb, "state")
            or not reg.word_in_category(p.verb, "quantity_event_verb")
            or _sign(p.verb, reg, strict=True, measure=p.dobj) not in {-1, 1}):
        return False
    return not any(
        q.provenance.sentence == p.provenance.sentence and q.verb == p.verb
        and q.entity_ref == p.subject_ref and q.measure.split("[", 1)[0] == p.dobj
        for q in store.by_kind(Quantity)
    )


def _verb_total(
    store: FactStore, entity: str, measure: str, verb: str, log: ArithmeticLog,
    *, evidence: list[Quantity] | None = None,
) -> float | None:
    """Σ of an entity's quantities UNDER ONE VERB — the activity total
    ("how many did X sell"). Derived relation facts carry the verb too, so
    they participate; the by-verb resolution block prevents an event and
    its own re-derivation from both existing."""
    store, entity = scope_entity_store(store, entity)
    if store is None:
        return None

    from .model import QuantityEventContext
    contexts = [c for c in store.by_kind(QuantityEventContext)
                if c.entity == entity and c.measure == measure.split("[", 1)[0]
                and c.verb == verb]
    if contexts:
        stated = [q for q in store.by_kind(Quantity)
                  if q.entity == entity and q.verb == verb
                  and q.measure.split("[", 1)[0] == measure.split("[", 1)[0]]
        if (len(contexts) != 1 or contexts[0].provenance.sentence != 0
                or not stated or any(q.provenance.sentence <= 0 or q.time is not None for q in stated)):
            return None

    if not _qualified_relations_resolved(store, entity, measure, verb=verb):
        return None
    if any(
        p.polarity and p.subject == entity and p.verb == verb
        and p.may_affect(measure)
        and (p.dobj_unquantified or _unmeasured_change(p, store))
        for p in store.by_kind(Predication)
    ):
        # A counted event cannot stand in for another same-activity event
        # whose object amount was explicitly left unknown. Compare base
        # measures so a qualified subtotal cannot bypass this uncertainty.
        return None
    scoped = [
        q for q in store.by_kind(Quantity)
        if q.entity == entity and (
            q.measure == measure or ("[" not in measure and q.measure.split("[", 1)[0] == measure)
        )
        and (
            q.verb == verb
            or (
                q.entity,
                q.measure,
                q.verb,
                q.time,
                q.occurrence,
            ) not in log.consumed_totality_source_keys
        )
    ]
    matching = [q for q in scoped if q.verb == verb]
    if not matching:
        return None
    # A comparison about this same event is not an independently counted
    # event until saturation materialises the subject quantity from that
    # relation.  Reusing an older direct quantity while the relation only
    # resolved its standard would silently drop the comparative premise.
    if any(q.time is not None for q in matching):
        for relation in store.by_kind(Relation):
            if (
                relation.subject == entity
                and relation.measure == measure
                and relation.verb == verb
                and not any(
                    q.entity == entity
                    and q.measure == measure
                    and q.verb == verb
                    and q.provenance.source.startswith("synth/relation")
                    and q.provenance.sentence == relation.provenance.sentence
                    for q in matching
                )
            ):
                return None
    # THE CROSS-VERB TIME HOLE (docs/deixis.md §4's confident-wrong).
    #
    # This check used to run over `matching` — i.e. AFTER the verb filter — so it could
    # only ever see time-mixing WITHIN one verb. Cross-verb evidence was structurally
    # invisible to it:
    #
    #   "In January Benny adds $19 ... By the end of March he has $46.
    #    How many dollars did he add in March?"
    #
    #   matching = [add $19 @january]        <- the only 'add' fact
    #   the $46 @march state is verb='have', so it was FILTERED OUT BEFORE THIS LINE
    #   len({'january'}) == 1                <- no refusal
    #   => COMMITS 19. Gold is 8.
    #
    # Widening the set to every fact about this entity/measure makes the document's
    # timestamping visible: a document that speaks about MORE THAN ONE MOMENT cannot be
    # folded under a single verb without knowing WHICH moment is asked about. Until the
    # ask can say (see `reference_time`), the honest answer is to decline.
    #
    # Strictly a precision move: it can only turn a commit into a decline.
    times = {q.time for q in scoped}
    if len(times) > 1:
        # Independently asserted event quantities at explicit moments are
        # additive for an unscoped activity total.  Every other mixed-time
        # shape remains unsafe: an untimed fact may belong to the requested
        # period, a state is a snapshot rather than another event, and a
        # different verb may describe the same quantity from another view.
        if None in times or any(q.is_state or q.verb != verb for q in scoped):
            return None
    if evidence is not None:
        evidence.extend(matching)
    return evaluate(
        " + ".join(str(q.value) for q in matching), {}, log, source="verb-fold"
    )


@evidence_selector(Evidence(
    (),
    ("Discount", "Expenditure", "Predication", "Price", "Quantity"),
))
def _purchase_total(
    store: FactStore,
    reg: Registry,
    entity: str,
    log: ArithmeticLog,
    exclude_item: str | None = None,
    *,
    currency: str | None = None,
    require_discount: bool = False,
) -> float | None:
    """'3 toys at $10 each' priced purchases: Σ qty × unit price over every
    PURCHASE-verb quantity this entity holds. Any purchase whose item has
    no matching Price fact declines the WHOLE total rather than risk
    silently dropping a term (definitive-or-decline). A 'splits/shares the
    cost' predicate on the same buyer means the raw total isn't what they
    actually paid — the split factor is unbuilt, so decline rather than
    risk the pre-split number.

    `exclude_item` (opt-in, default None — every other caller is
    unaffected) omits one item's own purchase-verb quantities from the
    sum; the remaining-budget capacity path uses it to total the entity's
    OTHER priced purchases without double-counting the asked item.

    DISCOUNT (mining candidate discounted-purchase-totals): at most ONE
    in-play Discount fact (model.Discount, USE-gated for value accounting)
    is applied to the raw Σ price × qty total before it commits — a
    'total'-scoped discount multiplies the whole sum once (percent) or
    subtracts a flat amount once; a 'per_unit'-scoped discount (a flat
    amount stated "EACH") is multiplied by the summed purchased quantity
    first. TWO OR MORE stated discounts is a compounding scenario this
    consumer does not model (out of scope — see Discount's own docstring);
    facts.py's ordinary same-key collision already quarantines a second,
    differently-valued Discount, so `store.quarantined` is checked too —
    otherwise the ambiguity would silently vanish and this would commit
    the pre-discount total as though it were final, exactly the
    confident-wrong the whole USE-gating discipline exists to prevent."""
    store, entity = scope_entity_store(store, entity)
    if store is None:
        return None

    quantities = store.by_kind(Quantity)
    buys = [
        q for q in quantities
        if q.entity == entity
        and reg.word_in_category(q.verb, "purchase")
        and q.measure != exclude_item
    ]
    if not buys or any(q.provenance.outside_event_frames for q in buys):
        return None
    if any(
        p.subject == entity and reg.word_in_category(p.verb, "divide")
        for p in store.by_kind(Predication)
    ):
        return None
    from .monetary import canonical_currency, price_in_currency, price_terms, priced_purchase
    quotes = [p for p in store.by_kind(Price) if not p.basis]
    prices = {p.item: p for p in quotes}
    if any(len({price_terms(p, reg) for p in quotes if p.item == item}) != 1
           for item in prices):
        return None
    target = canonical_currency(reg)
    if currency and reg.word_in_category(currency, "currency_unit"):
        target = currency
    elif currency:
        # A generic spending question can report the purchase's own
        # denomination. A balance or an explicitly named unit constrains it.
        if (currency in reg.interchangeable_categories
                or reg.word_in_category(currency, "mass_currency_noun")):
            units = {prices[q.measure].measure for q in buys if q.measure in prices}
            currency = next(iter(units)) if len(units) == 1 else None
        if currency and len(reg.matching_sub_senses(currency, "currency")) == 1:
            target = currency
    lines: list[tuple[float, float]] = []
    for q in buys:
        price = prices.get(q.measure)
        if price and price.measure and reg.matching_sub_senses(price.measure, "currency"):
            # An ambiguous denomination is monetary only within the
            # purchase that licensed it. A matching item alone is insufficient.
            price = next((p for p in quotes if p.item == q.measure
                          and priced_purchase(p, quantities) is q), None)
        if price is None:
            return None
        unit_price = price_in_currency(price, target, reg, log)
        if unit_price is None:
            return None
        lines.append((q.value, unit_price))
    if any(isinstance(f, Discount) for f in store.quarantined):
        return None  # two or more stated discounts — ambiguous, decline
    discounts = store.by_kind(Discount)
    if len(discounts) > 1:
        return None
    from .pricing import purchase_total_expression
    discount = discounts[0] if discounts else None
    if discount is not None and discount.threshold is not None:
        raw_expr = purchase_total_expression(lines, None)
        if raw_expr is None:
            return None
        subtotal = evaluate(raw_expr, {}, log, source="purchase-subtotal")
        margin = evaluate(
            f"{subtotal} - {discount.threshold}", {}, log, source="discount-threshold",
        )
        qualifies = (margin > 0) if (discount.strict_threshold is not False) else (margin >= 0)
        if not qualifies:
            if require_discount:
                return None
            total = subtotal
            discount = None
        else:
            expr = purchase_total_expression(lines, discount)
            if expr is None:
                return None
            total = evaluate(expr, {}, log, source="purchase-total")
    else:
        if require_discount and discount is None:
            return None
        expr = purchase_total_expression(lines, discount)
        if expr is None:
            return None
        total = evaluate(expr, {}, log, source="purchase-total")
    if total < 0:
        return None
    if discount is not None:
        attached = any(q.provenance.sentence == discount.provenance.sentence for q in buys)
        log.applied_discounts.append((discount, entity, attached))
    # A legacy quantity × price calculation can consume the same purchase
    # represented by an explicit expense. Record only an exact event/item
    # correspondence, never a globally matching numeric value.
    from .model import Expenditure
    for q in buys:
        price = prices[q.measure]
        matches = [e for e in store.by_kind(Expenditure)
                   if e.entity == q.entity and e.item == q.measure
                   and (e.qualifier or "") == (q.measure_qualifier or "")
                   and e.provenance.sentence == q.provenance.sentence
                   and e.event == q.occurrence
                   and e.value == q.value * price.value]
        if len(matches) == 1:
            log.consumed_expenditure_keys.add(matches[0].key())
    return total


@evidence_selector(Evidence((), (), selectors=(_purchase_total,)))
def _unit_price_from_total(
    store: FactStore, reg: Registry, item: str, log: ArithmeticLog
) -> tuple[str, float, float] | None:
    """'Katerina purchases 3 pots and 4 pans. Each pot costs $20. The total
    cost of Katerina's items is $100. What is the cost of 2 pans?' (mining
    candidate unit-price-from-total, re-cut of the batch-47 review kill): a
    stated GRAND TOTAL for one buyer's whole purchase, minus every OTHER
    line item's already-priced cost (`_purchase_total`, UNCHANGED —
    exclude_item, the increment-19 remaining-budget discipline, reused
    verbatim), leaves the asked item's own total spend; dividing by its
    stated purchased COUNT recovers its per-unit price.

    The buyer is resolved STRUCTURALLY, never via a `who` slot (neither ask
    surface names one): exactly one entity may hold a purchase-verb
    Quantity of `item` — the same single-holder discipline
    ask/how-much-item-cost's item-cost consumer already applies. The grand
    total is read from an entity-OWNED currency Quantity (condense.py's
    merge-possessive: "TOM's items" -> owner='tom' on the copular "the
    total cost ... is $X" fold) — deliberately narrower than GroupTotal's
    unowned sum-across-the-passage reading, so this never fires on a
    total that belongs to a DIFFERENT buyer or to no buyer at all.

    Declines (never guesses) unless: (i) exactly one purchase-verb
    Quantity of `item` exists for that buyer, (ii) exactly one owned
    currency total exists for the SAME buyer, (iii) every OTHER
    purchase-verb item that buyer holds is fully priced (or there are
    none) — `_purchase_total`'s own definitive-or-decline invariant
    (increment 10) travels here unscoped, and (iv) the residual spend on
    `item` is non-negative. Returns (entity, unit_price, count) so a
    caller can multiply by its own asked quantity (1 for a bare "how much
    does each ITEM cost", or the question's own stated N)."""
    holders = [
        q for q in store.by_kind(Quantity)
        if q.measure == item and reg.word_in_category(q.verb, "purchase")
    ]
    if len(holders) != 1:
        return None
    holder = holders[0]
    entity = holder.entity
    count = holder.value
    if count <= 0:
        return None
    totals = [
        q for q in store.by_kind(Quantity)
        if q.owner == entity and reg.word_in_category(q.measure, "currency")
    ]
    spend_fallback = False
    if not totals:
        totals = [
            q for q in store.by_kind(Quantity)
            if q.entity == entity
            and q.owner is None
            and reg.word_in_category(q.measure, "currency")
            and reg.word_in_category(q.verb, "spend_verb")
        ]
        spend_fallback = bool(totals)
    if len(totals) != 1:
        return None
    total = totals[0]
    if ((not spend_fallback and not reg.word_in_category(total.entity, "purchase_collection_noun"))
            or total.provenance.sentence < holder.provenance.sentence
            or holder.provenance.assumption or total.provenance.assumption
            or holder.time != total.time or holder.measure_qualifier
            or any(p.item == item for p in store.by_kind(Price))):
        return None
    grand_total = total.value
    other_items = {
        q.measure for q in store.by_kind(Quantity)
        if q.entity == entity and q.measure != item
        and reg.word_in_category(q.verb, "purchase")
    }
    if other_items:
        other_total = _purchase_total(store, reg, entity, log, exclude_item=item)
        if other_total is None:
            return None
    else:
        other_total = 0.0
    residual = evaluate(
        f"{grand_total} - {other_total}", {}, log, source="unit-price-from-total"
    )
    if residual <= 0:
        return None
    unit_price = evaluate(
        f"{residual} / {count}", {}, log, source="unit-price-from-total"
    )
    return entity, unit_price, count


def _revenue_total(
    store: FactStore, reg: Registry, entity: str, log: ArithmeticLog
) -> float | None:
    """'sells 5 cakes at $3 each' priced sales: Σ qty × unit price over
    every SELL-verb quantity this entity holds — the sell-side mirror of
    _purchase_total (increment 10's discipline, unchanged): any sold item
    with no matching Price fact declines the WHOLE total rather than risk
    dropping a term (definitive-or-decline).

    A Rate fact for the same entity means a wage-earnings reading (rate ×
    worked span, increment 21's ask/earn-span/rate-span consumer) is ALSO
    live for this 'make'/'earn' verb — that's a genuine ambiguity between
    two different sources of money for the same person, so this declines
    rather than silently picking the sale-revenue interpretation."""
    store, entity = scope_entity_store(store, entity)
    if store is None:
        return None

    sales = [
        q for q in store.by_kind(Quantity)
        if q.entity == entity and reg.word_in_category(q.verb, "sell")
    ]
    if not sales or any(q.provenance.outside_event_frames for q in sales):
        return None
    if any(r.entity == entity for r in store.by_kind(Rate)):
        return None
    prices = {p.item: p for p in store.by_kind(Price) if not p.basis}
    parts: list[str] = []
    for q in sales:
        price = prices.get(q.measure)
        if price is None:
            return None
        parts.append(f"{q.value} * {price.value}")
    return evaluate(" + ".join(parts), {}, log, source="revenue-total")


def _qualified_relations_resolved(
    store: FactStore, entity: str, measure: str, *, verb: str | None = None,
) -> bool:
    """A whole-item total cannot omit an unresolved attribute comparison."""
    qualifiers = {
        q.measure_qualifier for q in store.by_kind(Quantity)
        if q.entity == entity and q.measure.split("[", 1)[0] == measure
        and (verb is None or q.verb == verb)
    }
    return all(
        {relation.measure_qualifier, relation.standard_qualifier} <= qualifiers
        for relation in store.by_kind(Relation)
        if relation.subject == entity
        and (verb is None or relation.verb == verb)
        and relation.measure == measure
        and relation.standard == measure
        and relation.measure_qualifier
        and relation.standard_qualifier
    )


@evidence_selector(Evidence(
    (),
    (
        "Atom", "Existential", "PercentChange", "Predication", "Quantified",
        "Quantity", "Relation", "TotalityTransfer", "VerbalRelation",
    ),
    guards=("intransitive-item-loss", "multiplicative-holding-scale"),
))
def _entity_total(
    store: FactStore, reg: Registry, entity: str, measure: str, log: ArithmeticLog,
    invert_events: bool = False,
) -> float | None:
    """The single-entity fold: state quantities anchor, event quantities
    accumulate signed by the verb's category polarity.

    `invert_events` (OPT-IN, default False — every existing caller is
    byte-identical) folds the START state instead of the current one: the stated
    quantity is the END state, so the events are UNDONE rather than applied.
    "Paco ate 19 cookies and had 35 cookies left" folds to 35 + (-19) = 16 today,
    which is the right answer to "how many does he have" and the WRONG answer to
    "how many did he have IN THE BEGINNING" (54 = 35 - (-19)). Only an ask that
    consumes a start-state marker binds it (rules/start-state.yaml); every other
    ask leaves it unset, exactly as `place_fallback_entity` is bound by one ask.

    It applies ONLY where the asked entity holds the events itself. "Rachel picked
    3 apples FROM HER TREE" folds as rachel/apple/3 — the TREE has no event, so
    there is nothing to undo and inverting returns the same wrong answer. That is
    source-marked transfer, a different mechanism (docs/negative-results.md).

    PERCENT CHANGE (mining candidate percent-change-values): an in-play
    PercentChange fact (model.PercentChange, USE-gated for value
    accounting like Discount/Rate/Price/Goal/GroupTotal) for this SAME
    entity scales the state+event total by (1 +/- its stated fraction),
    applied in ASCENDING SENTENCE ORDER — the same strict-sentence-order
    chaining convention the fraction/rest machinery already uses, so a
    "decreased by 15%, increased by 40%" pair composes correctly instead
    of arbitrarily. This is UNCONDITIONAL, not an opt-in parameter: the
    fact kind is brand new, so no PercentChange fact could ever have
    existed for ANY pre-increment caller — every existing call site's
    behavior is untouched by construction, and only a genuinely NEW
    percent-change event for this exact entity ever changes the answer
    (the HANDOFF shared-function-blast-radius discipline, satisfied here
    by the new fact's own non-existence everywhere else rather than by a
    threaded flag). Scoped to 'currency'-category measures only — every
    structural sample this increment targets is monetary, and the
    emitting pattern rule itself gates its dobj to `cat: currency`, so a
    non-currency fold never even has a PercentChange fact to find. Two
    percent-change events for the SAME entity in the SAME sentence share
    one `occurrence` and collide at facts.py's ordinary same-key path
    (quarantined) — checked here exactly like Discount's own compounding
    guard, so an unmodeled same-sentence pair declines rather than
    silently picking one."""
    store, entity = scope_entity_store(store, entity)
    if store is None:
        return None

    if not _qualified_relations_resolved(store, entity, measure):
        return None
    if any(
        p.polarity and entity in (p.subject, p.transfer_recipient)
        and p.may_affect(measure)
        and not reg.word_in_category(p.verb, "state")
        and (p.dobj_unquantified or _unmeasured_change(p, store, reg))
        for p in store.by_kind(Predication)
    ):
        # An unknown activity amount cannot be treated as a zero delta to
        # a holding, even when an earlier numeric anchor exists. Stative
        # unknowns retain the separate anchorless-fold contract below.
        return None
    state: list[Quantity] = []
    events: list[Quantity] = []
    for q in store.by_kind(Quantity):
        if q.entity != entity or q.measure != measure:
            continue
        if log.collections and q.key() in log.collections.event_only:
            return None
        if not q.is_state and reg.word_in_category(q.verb, "enumeration_action"):
            continue
        (state if q.is_state else events).append(q)
    # THE WHOLE IS THE SUM OF ITS PARTS — with two guards.
    #
    # "Gino has 15 brown bears and 24 white bears. How many bears?" holds
    # only PARTS (bear[brown], bear[white]); a BARE ask asks for the whole,
    # and folding the bare key alone finds nothing. Qualified siblings are
    # not a different measure — they are this measure's parts.
    #
    # (1) FAIL CLOSED ON A STATED WHOLE: only when NO bare state exists,
    #     because a stated bare holding IS the whole and adding the parts
    #     would DOUBLE-COUNT ("14 blue + 26 purple, and 200 jellybeans in
    #     the jar" must stay 200, never 280).
    #
    # (2) FAIL CLOSED ON AN UNATTRIBUTABLE EVENT: if a BARE event also
    #     exists, decline outright. "A farmer had 105 green tomatoes and 71
    #     red tomatoes ... picked 137 tomatoes" cannot be folded: the engine
    #     cannot know WHICH part the bare pick depletes, and 'pick' is
    #     (correctly) an `acquire` for the picker, so folding it yields 313
    #     against a gold of 39. Answering that needs SOURCE-MARKED TRANSFER
    #     (the garden is debited), a mechanism docs/negative-results.md
    #     records as deliberately absent. Declining is the honest outcome,
    #     and it is what keeps this fold from manufacturing a confident-wrong
    #     the moment a pronoun binds.
    if not state:
        parts = [
            q for q in store.by_kind(Quantity)
            if q.entity == entity
            and q.is_state
            and str(q.measure).split("[")[0] == measure
            and str(q.measure) != measure
        ]
        if parts:
            if events:
                return None  # guard (2): a bare event over parts-only state
            from .collection_extent import disjoint_classes
            if not disjoint_classes([q.measure.partition("[")[2].rstrip("]") for q in parts], reg, measure):
                return None
            state = parts
    # A CHANGE TO A PART IS A CHANGE TO THE WHOLE. "Ana bought 2 purple
    # grapes and 2 green grapes. She already had 3 grapes." holds a bare
    # STATE (3) plus two qualified BUY events; she now has 3+2+2. Unlike the
    # state branch there is no double-count to fail closed against — an event
    # is a delta, never a restatement of the whole.
    events.extend(
        q for q in store.by_kind(Quantity)
        if q.entity == entity
        and not q.is_state
        and str(q.measure).split("[")[0] == measure
        and str(q.measure) != measure
    )
    if not state and not events:
        return None
    # Unconsumed multiplicative state mutations ("He doubled/tripled/halved his
    # stamps") alter the entity's holding without emitting a counted Quantity;
    # decline rather than returning a stale opening balance.
    from .model import BatchEvidence, VerbalRelation
    base_measure = str(measure).split("[", 1)[0]
    has_scaling_evidence = any(
        b.kind == "multiplicative-holding-scale"
        and b.entity == entity
        and str(b.measure).split("[", 1)[0] == base_measure
        for b in store.by_kind(BatchEvidence)
    )
    if not has_scaling_evidence:
        if any(
            p.polarity
            and p.subject == entity
            and reg.word_in_category(p.verb, "multiplicative_state_mutation_verb")
            and (
                p.dobj is None
                or p.dobj == entity
                or str(p.dobj).split("[", 1)[0] == base_measure
            )
            for p in store.by_kind(Predication)
        ):
            return None
        if any(
            vr.polarity
            and vr.entity == entity
            and reg.word_in_category(vr.verb, "multiplicative_state_mutation_verb")
            and (vr.obj == base_measure or vr.obj == f"{entity} {base_measure}")
            for vr in store.by_kind(VerbalRelation)
        ):
            return None
    # Unconsumed intransitive uncounted quantity changes ("Tom's balance
    # increased.", "His apples multiplied.", "His savings shrank.") alter a
    # possessed holding or metric without emitting a counted change on that
    # sentence; decline rather than returning a stale opening balance.
    from .model import TotalityTransfer
    counted_sentences = (
        {q.provenance.sentence for q in store.by_kind(Quantity) if q.entity == entity}
        | {pc.provenance.sentence for pc in store.by_kind(PercentChange) if pc.entity == entity}
        | {t.provenance.sentence for t in store.by_kind(TotalityTransfer)}
        | {
            b.provenance.sentence
            for b in store.by_kind(BatchEvidence)
            if b.entity == entity or b.kind in {"multiplicative-holding-scale", "intransitive-item-loss"}
        }
    )
    def _matches_mutated_target(target: str | None, verb_name: str = "") -> bool:
        if not target:
            return False
        raw_head = target.split()[-1]
        head = reg.plural_to_singular.get(raw_head, raw_head)
        return (
            head == base_measure
            or (
                (
                    reg.word_in_category(head, "uncounted_metric_currency_noun")
                    or reg.word_in_category(raw_head, "uncounted_metric_currency_noun")
                )
                and reg.word_in_category(base_measure, "currency_unit")
            )
            or (
                reg.word_in_category(head, "uncounted_collection_holder_noun")
                and reg.word_in_category(base_measure, "ownable_quantity_object")
            )
            or (
                bool(verb_name)
                and reg.word_in_category(verb_name, "container_clearing_verb")
                and reg.word_in_category(head, "quantity_container")
                and reg.word_in_category(base_measure, "containable_quantity_object")
            )
        )

    # Structural backstop: an unconsumed currency-qualified transaction for the
    # same entity whose head noun did not normalize to the asked currency unit
    # (e.g. an unhandled "20 dollar <instrument>") must never be silently
    # ignored in favor of a stale opening balance.
    if reg.word_in_category(base_measure, "currency_unit") and any(
        q.entity == entity
        and str(q.measure).split("[", 1)[0] != base_measure
        and q.measure_qualifier == base_measure
        for q in store.by_kind(Quantity)
    ):
        return None

    def _is_uncounted_mutation_verb(verb_name: str) -> bool:
        return (
            reg.word_in_category(verb_name, "uncounted_quantity_change_verb")
            or reg.word_in_category(verb_name, "multiplicative_state_mutation_verb")
        )

    def _is_loss_verb(v: str) -> bool:
        return reg.word_in_category(v, "lose") or any(
            lem == v and reg.word_in_category(surface, "lose")
            for surface, lem in reg.verb_lemmas.items()
        )

    def _is_intransitive_holding_invalidation_verb(verb_name: str) -> bool:
        return (
            _is_uncounted_mutation_verb(verb_name)
            or _is_loss_verb(verb_name)
            or reg.word_in_category(verb_name, "non_loss_damage_verb")
            or reg.word_in_category(verb_name, "acquire")
            or reg.word_in_category(verb_name, "passive_removal_verb")
            or reg.word_in_category(verb_name, "source_claim_or_withhold_verb")
        )

    def _is_defect_or_spoilage_predicate(pred: str) -> bool:
        if not pred:
            return False
        return (
            reg.word_in_category(pred, "item_defect_or_spoilage_attribute")
            or _is_intransitive_holding_invalidation_verb(pred)
            or any(
                lem == pred and reg.word_in_category(surface, "item_defect_or_spoilage_attribute")
                for surface, lem in reg.verb_lemmas.items()
            )
        )

    def _is_holder_metric_noun(target: str | None) -> bool:
        if not target:
            return False
        raw_head = target.split()[-1]
        head = reg.plural_to_singular.get(raw_head, raw_head)
        return (
            (
                (
                    reg.word_in_category(head, "uncounted_metric_currency_noun")
                    or reg.word_in_category(raw_head, "uncounted_metric_currency_noun")
                )
                and reg.word_in_category(base_measure, "currency_unit")
            )
            or (
                reg.word_in_category(head, "uncounted_collection_holder_noun")
                and reg.word_in_category(base_measure, "ownable_quantity_object")
            )
        )

    sole_measure_holder = {
        q.entity
        for q in store.by_kind(Quantity)
        if str(q.measure).split("[", 1)[0] == base_measure
    } == {entity}

    if any(
        p.polarity
        and p.provenance.sentence not in counted_sentences
        and (
            (
                p.dobj is None
                and _is_intransitive_holding_invalidation_verb(p.verb)
                and p.subject_ref is not None
                and p.subject_ref.owner is not None
                and p.subject_ref.owner.head == entity
                and _matches_mutated_target(p.subject, p.verb)
            )
            or (
                p.dobj is None
                and _is_intransitive_holding_invalidation_verb(p.verb)
                and (p.subject_ref is None or p.subject_ref.owner is None)
                and sole_measure_holder
                and (
                    _is_holder_metric_noun(p.subject)
                    or _matches_mutated_target(p.subject, p.verb)
                )
            )
            or (
                p.dobj is None
                and p.attribute_class
                and _is_defect_or_spoilage_predicate(p.attribute_class)
                and (
                    (
                        p.subject_ref is not None
                        and p.subject_ref.owner is not None
                        and p.subject_ref.owner.head == entity
                        and _matches_mutated_target(p.subject)
                    )
                    or (
                        (p.subject_ref is None or p.subject_ref.owner is None)
                        and sole_measure_holder
                        and _matches_mutated_target(p.subject)
                    )
                )
            )
            or (
                p.subject == entity
                and p.dobj is not None
                and (
                    _is_uncounted_mutation_verb(p.verb)
                    or reg.word_in_category(p.verb, "uncounted_redistribution_verb")
                    or (
                        reg.word_in_category(p.verb, "depletion_phrasal_verb")
                        and p.dobj_unquantified
                    )
                )
                and _matches_mutated_target(p.dobj, p.verb)
            )
            or (
                p.subject != entity
                and p.dobj is not None
                and sole_measure_holder
                and (
                    _is_loss_verb(p.verb)
                    or reg.word_in_category(p.verb, "passive_removal_verb")
                    or reg.word_in_category(p.verb, "non_loss_damage_verb")
                )
                and _matches_mutated_target(p.dobj, p.verb)
                and p.dobj_unquantified
                and reg.word_in_category(p.subject, "indefinite_person_pronoun")
            )
            or (
                p.subject != entity
                and p.dobj is not None
                and sole_measure_holder
                and reg.word_in_category(entity, "quantity_container")
                and (
                    reg.word_in_category(p.verb, "container_addition_verb")
                    or reg.word_in_category(p.verb, "acquire")
                    or _is_loss_verb(p.verb)
                )
                and _matches_mutated_target(p.dobj, p.verb)
                and p.dobj_unquantified
            )
            or (
                reg.word_in_category(p.verb, "spatial_fallout_verb")
                and (
                    (
                        p.subject_ref is not None
                        and p.subject_ref.owner is not None
                        and p.subject_ref.owner.head == entity
                        and _matches_mutated_target(p.subject, p.verb)
                    )
                    or (
                        (p.subject_ref is None or p.subject_ref.owner is None)
                        and sole_measure_holder
                        and _matches_mutated_target(p.subject, p.verb)
                    )
                )
            )
        )
        for p in store.by_kind(Predication)
    ):
        return None
    # Explicit negated holding ("He no longer has them", "He does not have them
    # anymore") or zero-remnant ("He has none left") invalidates prior holdings.
    if any(
        not p.polarity
        and p.provenance.sentence not in counted_sentences
        and p.subject == entity
        and reg.word_in_category(p.verb, "state")
        and (
            p.dobj is None
            or _matches_mutated_target(p.dobj, p.verb)
            or (
                sole_measure_holder
                and (
                    reg.word_in_category(p.dobj, "discourse_group_pronoun")
                    or reg.word_in_category(p.dobj, "third_person_object_pronoun")
                )
            )
        )
        for p in store.by_kind(Predication)
    ):
        return None
    if any(
        p.polarity
        and p.provenance.sentence not in counted_sentences
        and p.subject == entity
        and reg.word_in_category(p.verb, "state")
        and p.dobj is not None
        and reg.word_in_category(p.dobj, "zero_remnant_pronoun")
        and sole_measure_holder
        for p in store.by_kind(Predication)
    ):
        return None
    from .model import Atom, Existential, Quantified

    if sole_measure_holder and any(
        p.polarity
        and p.provenance.sentence not in counted_sentences
        and (
            reg.word_in_category(p.verb, "uncounted_population_arrival_verb")
            or reg.word_in_category(p.verb, "uncounted_population_change_verb")
        )
        and _matches_mutated_target(p.subject, p.verb)
        for p in store.by_kind(Predication)
    ):
        return None

    def _matches_quantified_defect_target(cls_str: str) -> bool:
        if cls_str == base_measure:
            return sole_measure_holder
        toks = cls_str.split()
        if not toks:
            return False
        head = reg.plural_to_singular.get(toks[-1], toks[-1])
        if head == base_measure and (sole_measure_holder or entity in toks):
            return True
        if (
            sole_measure_holder
            and len(toks) == 2
            and reg.word_in_category(toks[0], "partitive")
            and (
                reg.word_in_category(toks[1], "discourse_group_pronoun")
                or reg.word_in_category(toks[1], "third_person_object_pronoun")
            )
        ):
            return True
        return False

    if any(
        ex.polarity
        and ex.provenance.sentence not in counted_sentences
        and (
            _is_defect_or_spoilage_predicate(ex.pred)
            or (
                bool(ex.pred.split())
                and (
                    reg.word_in_category(ex.pred.split()[0], "uncounted_population_change_verb")
                    or reg.word_in_category(ex.pred.split()[0], "spatial_fallout_verb")
                )
            )
        )
        and _matches_quantified_defect_target(ex.cls)
        for ex in store.by_kind(Existential)
    ):
        return None

    if any(
        q.polarity
        and q.provenance.sentence not in counted_sentences
        and _is_defect_or_spoilage_predicate(q.pred)
        and _matches_quantified_defect_target(q.cls)
        for q in store.by_kind(Quantified)
    ):
        return None

    def _is_vague_collective_event(pred: str) -> bool:
        parts = pred.split()
        if len(parts) < 4:
            return False
        verb_tok, coll_tok, prep_tok, item_tok = parts[0], parts[1], parts[2], parts[-1]
        item_head = reg.plural_to_singular.get(item_tok, item_tok)
        return (
            item_head == base_measure
            and reg.word_in_category(prep_tok, "partitive")
            and reg.word_in_category(coll_tok, "vague_collective_noun")
            and (
                reg.word_in_category(verb_tok, "acquire")
                or reg.word_in_category(verb_tok, "lose")
                or _is_uncounted_mutation_verb(verb_tok)
            )
        )

    def _is_unquantified_removal_atom(atom) -> bool:
        if atom.provenance.source != "logic/ground-verbal":
            return False
        parts = atom.pred.split()
        if len(parts) < 3:
            return False
        verb_tok = parts[0]
        is_removal = (
            reg.word_in_category(verb_tok, "passive_removal_verb")
            or reg.word_in_category(verb_tok, "source_claim_or_withhold_verb")
            or reg.word_in_category(verb_tok, "uncounted_redistribution_verb")
            or reg.word_in_category(verb_tok, "container_addition_verb")
            or _is_loss_verb(verb_tok)
            or reg.word_in_category(verb_tok, "non_loss_damage_verb")
            or reg.word_in_category(verb_tok, "acquire")
        )
        if not is_removal:
            return False
        tail = parts[1:]
        if not any(reg.plural_to_singular.get(t, t) == base_measure for t in tail):
            return False
        # Active redistribution/handout by holder ("He handed out some apples",
        # "He traded/swapped/exchanged/distributed his apples")
        if atom.entity == entity and reg.word_in_category(verb_tok, "uncounted_redistribution_verb"):
            return True
        # Third-party container addition/removal ("Tom put/poured some marbles in the jar")
        if (
            sole_measure_holder
            and atom.entity != entity
            and reg.word_in_category(entity, "quantity_container")
            and reg.word_in_category(verb_tok, "container_addition_verb")
        ):
            return True
        # Explicit source PP: "Mary stole some apples from Tom"
        for i in range(len(tail) - 1):
            if reg.word_in_category(tail[i], "from_source_preposition") and tail[i + 1] == entity:
                return True
        # Explicit owner possessive: "Mary stole several of Tom 's apples"
        for i in range(len(tail) - 1):
            if tail[i] == entity and tail[i + 1] == "'s":
                return True
        # Same-actor unquantified partitive/vague removal: "Tom sold some of his apples"
        if atom.entity == entity and any(
            reg.word_in_category(t, "partitive")
            or reg.word_in_category(t, "vague_quantity_adjective")
            or reg.word_in_category(t, "vague_unquantified_determiner")
            or (
                (ent := reg.lexicon.get(t)) is not None
                and "quantifier" in ent.senses
            )
            for t in tail
        ):
            return True
        # Cross-actor possessive removal/consumption/destruction against the sole holder:
        # "Mary stole/ate/ruined his apples" -> Atom('mary', 'steal/eat/ruin mary apple')
        if (
            sole_measure_holder
            and atom.entity != entity
            and (
                reg.word_in_category(verb_tok, "passive_removal_verb")
                or reg.word_in_category(verb_tok, "source_claim_or_withhold_verb")
                or _is_loss_verb(verb_tok)
                or reg.word_in_category(verb_tok, "non_loss_damage_verb")
            )
            and len(tail) >= 2
            and reg.plural_to_singular.get(tail[-1], tail[-1]) == base_measure
        ):
            return True
        return False

    if any(
        atom.polarity
        and atom.provenance.sentence not in counted_sentences
        and (
            ((atom.entity == entity or sole_measure_holder) and _is_vague_collective_event(atom.pred))
            or _is_unquantified_removal_atom(atom)
        )
        for atom in store.by_kind(Atom)
    ):
        return None
    from .model import VerbalRelation

    if any(
        vr.polarity
        and vr.provenance.sentence not in counted_sentences
        and (
            (
                vr.entity == entity
                and (
                    _is_uncounted_mutation_verb(vr.verb)
                    or vr.role == "source-holding-contested"
                )
                and _matches_mutated_target(vr.obj, vr.verb)
            )
            or (
                _is_uncounted_mutation_verb(vr.verb)
                and (
                    (vr.obj is not None and vr.obj.startswith(f"{entity} ") and _matches_mutated_target(vr.obj, vr.verb))
                    or (sole_measure_holder and _is_holder_metric_noun(vr.obj))
                )
            )
        )
        for vr in store.by_kind(VerbalRelation)
    ):
        return None

    entity_is_site = (
        reg.word_in_category(entity, "quantity_location")
        or reg.word_in_category(entity, "quantity_container")
    )
    if any(
        q.entity != entity
        and not q.is_state
        and str(q.measure).split("[", 1)[0] == base_measure
        and _is_loss_verb(q.verb)
        and (
            reg.word_in_category(q.entity, "event_cause_noun")
            or reg.word_in_category(q.entity, "cause_noun")
            or (
                entity_is_site
                and not any(
                    o.entity == q.entity
                    and o.is_state
                    and str(o.measure).split("[", 1)[0] == base_measure
                    for o in store.by_kind(Quantity)
                )
            )
        )
        for q in store.by_kind(Quantity)
    ):
        # An external hazard/event cause (e.g. storm/wind/heat/accident) or an
        # unlinked external actor on a place/container holding destroyed items
        # of this measure; returning the entity's opening count unchanged
        # would be stale.
        return None
    if any(q.provenance.outside_event_frames for q in events):
        # Dropping an unsupported event would silently return a stale anchor.
        return None
    if invert_events and not events and any(
        q.measure == measure and q.entity != entity and not q.is_state
        for q in store.by_kind(Quantity)
    ):
        # A NARRATED CHANGE THIS FOLD CANNOT SEE.
        #
        # Undoing nothing returns the CURRENT state. That is the right answer
        # when the document narrates no change at all ("Tomas has 30 red grapes
        # ... how many did he have in the beginning?" — nothing happened, so the
        # start IS 30), and a confident-wrong when a change WAS narrated and this
        # entity's fold simply did not receive it: "Rachel picked 3 apples FROM
        # HER TREE. Now the tree has 4" answers 4 (true: 7) because the pick
        # folds as rachel/apple/3 and the TREE holds no event to undo.
        #
        # So the test is not "this entity has no events" — that would decline the
        # legitimately-changeless case above, and it did (it broke
        # test_a_specific_variant_is_not_rolled_up). It is: an event of this
        # MEASURE exists on ANOTHER entity, so a change was narrated that this
        # fold cannot account for. Being unable to tell whether it was sourced
        # from this entity is exactly the reason to refuse — reading that is
        # SOURCE-MARKED TRANSFER ("from her tree" must debit the tree), a
        # mechanism that does not exist (rules/start-state.yaml).
        #
        # Deliberately conservative: it also declines a foreign event that is
        # genuinely irrelevant ("Mary ate 2 apples" while asking about Tom's
        # start). Without source-reading the two are indistinguishable, and a
        # decline is the safe half of that trade — 333 of the 336 marker items
        # across all six corpora already decline, so the coverage cost is ~0.
        #
        # Scoped by the opt-in parameter: unreachable for every non-start-state
        # caller, so the shared fold stays byte-identical.
        return None
    if len({q.time for q in state + events}) > 1:
        return None  # facts from DIFFERENT times — time arithmetic is unbuilt
    if any(_sign(q.verb, reg, strict=True, measure=q.measure) is None for q in events):
        return None  # an event with UNKNOWN polarity cannot be signed — decline
    # UNDOING an event is negating its polarity; nothing else about the fold
    # changes, so the anchor/ordering/percent-change machinery below is shared.
    def _esign(verb: str, q_measure: str | None = None) -> int:
        s_ = _sign(verb, reg, measure=q_measure)
        return -s_ if invert_events else s_
    if not state:
        # A stated unknown holding can name a dimension rather than a
        # denomination. It still rules out an empty starting balance.
        if invert_events or any(
            p.polarity and p.subject == entity and p.dobj_unquantified
            and reg.word_in_category(p.verb, "state")
            and (p.dobj == measure or (
                reg.word_in_category(p.dobj or "", "uncountable_currency_noun")
                and reg.word_in_category(measure, "currency_unit")))
            for p in store.by_kind(Predication)
        ):
            return None
    order = log.narrative_position
    if log.clause_order:
        # Calendar dates and the explicit ordering of two predicates are
        # independent constraints. Equal day offsets allow intra-day order.
        times = {q.provenance.sentence: log.event_times.get(q.key(), ()) for q in state + events}
        for earlier, later in log.clause_order:
            if any(a.offset > b.offset for a in times.get(earlier, ()) for b in times.get(later, ())):
                return None

    if state and events:
        earliest_event = min(map(order, events))
        if any(order(q) > earliest_event for q in state):
            # A state Quantity narrated AFTER a prior event for the same
            # entity/measure is structurally ambiguous: it may be an
            # independent additional holding (sum, the anchor-then-event
            # order below already handles) OR a RESTATEMENT of the
            # running post-event total ("Kendall finds 6 dimes. She now
            # has 6 dimes." is 6, not 12 — the state isn't a second
            # holding). Nothing in the fold distinguishes the two
            # readings, so decline rather than risk a confident double-
            # count; a state that precedes every event (the anchor
            # narrative order) is unaffected.
            return None
    # Check every narrated prefix, not only the final net change. An
    # acquisition cannot retrospectively fund a prior withdrawal.
    if events and not invert_events:
        # A derived event may have no token offset. Keep the reading's
        # original order for those sentences instead of sorting it first.
        incomplete = {q.provenance.sentence for q in events if q.event_position is None}
        events.sort(key=lambda q: (order(q), () if q.provenance.sentence in incomplete
                                    else q.event_position, q.segment or 0))
        if any(_esign(q.verb, q.measure) < 0 for q in events):
            # The order in the text is a fallback for an undated episode.
            # Only compare offsets attached to the actual predicate identities.
            dated = [log.event_times.get(q.key(), ()) for q in events]
            if any(dated):
                if any(len(times) != 1 for times in dated):
                    return None
                events.sort(key=lambda q: log.event_times[q.key()][0].offset)
                earliest = log.event_times[events[0].key()][0].offset
                if any(t.offset > earliest for q in state for t in log.event_times.get(q.key(), ())):
                    return None
            running = evaluate(" + ".join(str(q.value) for q in state), {}, log,
                               source="holding-opening") if state else 0
            for event in events:
                running = evaluate("prior + sign * amount",
                                   dict(prior=running, sign=_esign(event.verb, event.measure), amount=event.value),
                                   log, source="holding-after-event")
                if running < 0:
                    return None
    active_events = [q for q in events if _esign(q.verb, q.measure) != 0]
    if not state and not active_events:
        return None
    if state:
        expr = " + ".join(str(q.value) for q in state)
        if active_events:
            expr += " " + " ".join(
                f"{'+' if _esign(q.verb, q.measure) > 0 else '-'} {q.value}" for q in active_events
            )
    else:
        expr = " ".join(
            f"{'+' if _esign(q.verb, q.measure) > 0 else '-'} {q.value}" for q in active_events
        ).lstrip("+ ")
        if expr.startswith("- "):
            expr = "0 " + " ".join(
                f"{'+' if _esign(q.verb, q.measure) > 0 else '-'} {q.value}" for q in active_events
            )
    if reg.word_in_category(measure, "currency"):
        changes = [pc for pc in store.by_kind(PercentChange) if pc.entity == entity]
        if changes and (len(state) != 1 or any(
            (pc.measure != measure and pc.measure != "currency"
             and not reg.word_in_category(pc.measure, "uncountable_currency_noun"))
            or any(q.provenance.sentence >= pc.provenance.sentence for q in (*state, *events))
            for pc in changes
        )):
            # A transaction comparison has no automatic opening standard.
            # Never scale a later transaction or a different denomination.
            return None
        if changes and invert_events:
            # A PercentChange is an EVENT — it SCALES the running total by
            # (1 +/- fraction). `invert_events` negates the polarity of event
            # QUANTITIES; it says nothing about a multiplicative event, and
            # undoing one is a DIVISION, not a sign flip. Applying it forward on
            # top of an inverted fold would be a confident-wrong, so a start-state
            # question over an entity carrying a percent change declines.
            #
            # This is the same call as `_qualified_variant_total` and
            # `_superordinate_total` — opt out of a path that folds an EVENT in
            # ignorance of the flag — and deliberately NOT the call made for the
            # container-plus-loose composition, which touches only STATES and is
            # therefore already correct. What a helper FOLDS decides it, not
            # whether it has heard of the flag.
            return None
        if changes:
            if any(
                isinstance(f, PercentChange) and f.entity == entity
                for f in store.quarantined
            ):
                return None  # a same-sentence compounding pair — ambiguous, decline
            for pc in sorted(
                changes, key=lambda p: p.occurrence if p.occurrence is not None else 0
            ):
                before = log.account_sites.get(state[0].provenance.sentence, ())
                destination = log.account_sites.get(pc.provenance.sentence, ())
                # A placement needs a verified destination. A different
                # store or owner cannot explain a change to this balance.
                placement = reg.word_in_category(pc.verb, "resource_transfer_verb")
                if placement or destination:
                    if (len(destination) != 1 or before != destination
                            or not destination[0].resolved
                            or (destination[0].owner and destination[0].owner.head != entity)):
                        return None
                if not reg.word_in_category(pc.verb, "state"):
                    pair = (state[0], pc)
                    if pair not in log.balance_comparisons:
                        log.balance_comparisons.append(pair)
                op = "+" if pc.sign > 0 else "-"
                expr = f"({expr}) * (1 {op} {pc.value})"
    result = evaluate(expr, {}, log, source="fold")
    if not state and events and not reg.word_in_category(events[0].verb, "start_marker_verb"):
        log.opening_events.extend(q for q in events if q not in log.opening_events)
    return result


def _conversion_factor(
    reg: Registry,
    from_unit: str,
    to_unit: str,
    *,
    from_sub_sense: str | None = None,
    strict_sub_sense: bool = False,
) -> float | None:
    """The multi-hop conversion factor, DELEGATED to the shared dimensional
    algebra (`dimensions.conversion_factor`) — this module keeps the alias
    its existing callers (`_entity_total_convertible`, the
    completion-duration consumer) already import, so the extraction
    increment touches no call site. The implementation, and the contract
    (BFS over the declared pairs; None when no path connects the units), is
    owned in ONE place now."""
    from .dimensions import conversion_factor

    return conversion_factor(
        reg,
        from_unit,
        to_unit,
        from_sub_sense=from_sub_sense,
        strict_sub_sense=strict_sub_sense,
    )


@evidence_selector(Evidence((), (), selectors=(_entity_total,)))
def _entity_total_convertible(
    store: FactStore, reg: Registry, entity: str, measure: str, log: ArithmeticLog
) -> float | None:
    """mining candidate dimension-difference-asks: the opt-in sibling of
    `_entity_total` for a difference ask whose measure is a UNIT ("inches")
    that a compound-stated holder splits across TWO OR MORE separate
    Quantity facts for the SAME entity ("Vlad is 6 feet, 3 inches tall" —
    foot=6 and inch=3, two facts, one entity). The bare `_entity_total
    (entity, 'inch')` fold only ever sees the 3, discarding the feet
    entirely — the naive prototype's confident-wrong (75/34 read as
    3/10 — a 41-inch gap answered as 7). Folds every STATE quantity this
    entity holds whose measure has a declared `_conversion_factor` path to
    the target measure into one total; a quantity under a measure with NO
    such path (an unrelated holding, e.g. "has 3 dogs") is left OUT of the
    fold entirely rather than guessed at. Declines (returns None) the
    instant NOTHING this entity holds converts to the target measure at
    all — the same definitive-or-decline discipline `_entity_total` itself
    keeps, now over the WHOLE convertible family rather than one bare
    measure, so a holder whose only stated quantity is genuinely
    unconvertible to what's asked stays declined rather than committing a
    wrong from an empty fold.

    Never called except when a caller opts in (`difference`'s
    `fold_units` query flag, set only by the NEW unit-qualified
    dimension/age-comparative asks) — every PRE-EXISTING `difference` ask
    keeps calling the bare `_entity_total` exactly as before (the shared-
    function blast-radius invariant: this fold is felt by nobody who
    didn't ask for it)."""
    store, entity = scope_entity_store(store, entity)
    if store is None:
        return None

    state = [q for q in store.by_kind(Quantity) if q.entity == entity and q.is_state]
    if not state:
        return None
    if len({q.time for q in state}) > 1:
        return None  # facts from DIFFERENT times — time arithmetic is unbuilt
    parts: list[str] = []
    for q in state:
        sub_sense = q.measure_sub_sense
        if sub_sense is None and q.verb == "be":
            compatible = [
                sub
                for sub in reg.word_sub_senses.get(q.measure, ())
                if not reg.sub_sense_disjoint_with_word(q.measure, sub, measure)
            ]
            if len(compatible) == 1:
                sub_sense = compatible[0]
        factor = _conversion_factor(
            reg,
            q.measure,
            measure,
            from_sub_sense=sub_sense,
            strict_sub_sense=(q.verb != "be"),
        )
        if factor is None:
            continue  # unrelated to this measure entirely — never folded
        parts.append(str(q.value) if factor == 1.0 else f"{q.value} * {factor}")
    if not parts:
        return None
    return evaluate(" + ".join(parts), {}, log, source="dimension-fold")


@evidence_selector(Evidence(
    (),
    ("QuantityEventContext",),
    selectors=(_entity_total,),
))
def _superordinate_total(
    store: FactStore, reg: Registry, entity: str, measure: str, log: ArithmeticLog,
    verb: str | None = None,
) -> float | None:
    """Superordinate totality asks over same-holder subtype comparatives
    (mining candidate subtype-total-asks): "Sandro has six times as many
    daughters as sons... how many children does he have?" — the asked
    measure ('child') carries no fact of its own, but every measure this
    entity actually holds is a pack-DECLARED subtype of it (packs/core-
    english/categories/core.yaml + packs/core-english/categories: `reg.category_members[measure]` — the superordinate
    WORD doubles as its own category name, mirroring 'currency's
    structural role — resolved generically, never a hardcoded word list in
    Python, constitution rule 1).

    Fires ONLY when EVERY measure the entity holds is a declared member of
    the asked measure's category AND at least two distinct subtypes are
    held — so a partition ('Tom has 20 pets, 8 of them are dogs') never
    double-counts: 'pet' already carries its own fact and this consumer is
    only ever reached (from the `single-entity` branch) once that direct
    lookup has already come back empty. A single incidental subtype
    mention alone (only one declared member ever held) is not "every
    subtype", so it stays declined rather than risk answering a bare
    restatement as if it were the whole superordinate total.

    Closed categories opt in with `superordinate: true` and may compose
    subtype facts across premises. Open-ended categories opt in separately
    with `coordinated_superordinate: true`; those facts must all come from
    one coordinated pattern emission in one sentence, with a segment marker
    proving that the premise was a list. This permits explicit enumerations
    such as penguins + bears -> animals without reviving the rejected global
    animal roll-up, where an unresolved third subtype could be silently lost.

    `verb` (opt-in, default None — the STATE-ask caller is unaffected):
    when given (an EVENT ask, e.g. "how many total toys does he BUY"),
    scopes both which measures count as "held" and how each subtype is
    summed to THAT VERB alone, mirroring `_verb_total`'s own verb-scoping
    discipline — reusing the state/event `_entity_total` fold here would
    silently pull in an unrelated verb's facts for the same measure. Either
    way this never re-implements the underlying fold: state asks reuse
    `_entity_total`, event asks reuse `_verb_total`, so an ambiguous
    subtype (mixed times, unsigned event) declines the WHOLE total,
    definitive-or-decline exactly like `_purchase_total`/`_revenue_total`."""
    store, entity = scope_entity_store(store, entity)
    if store is None:
        return None

    closed_superordinate = measure in reg.superordinate_categories
    coordinated_superordinate = (
        measure in reg.coordinated_superordinate_categories
    )
    if not (closed_superordinate or coordinated_superordinate):
        # NOT merely "measure has declared members" — `pet` also has a
        # deliberately partial list for unrelated decline-safety coverage.
        # Only an explicitly closed or coordinated superordinate is eligible.
        return None
    members = set(reg.category_members.get(measure, ()))
    if not members:
        return None
    if verb is None:
        quantities = [
            q for q in store.by_kind(Quantity) if q.entity == entity
        ]
    else:
        quantities = [
            q for q in store.by_kind(Quantity)
            if q.entity == entity and q.verb == verb
        ]
    if any(q.provenance.outside_event_frames for q in quantities):
        return None
    held_measures = {q.measure for q in quantities}
    if not held_measures or not held_measures <= members:
        return None
    if len(held_measures) < 2:
        return None
    # A class named in the question cannot choose a noun's meaning in
    # the premise. Every surviving reading of each count must belong.
    for q in quantities:
        senses = ((q.measure_sub_sense,) if q.measure_sub_sense
                  else reg.word_sub_senses.get(q.measure, ()))
        if any(not reg.word_in_category(q.measure, measure, sub_sense=s) for s in senses):
            return None
    if coordinated_superordinate and not closed_superordinate:
        emission_sites = {
            (q.provenance.sentence, q.provenance.source) for q in quantities
        }
        if len(emission_sites) != 1 or not any(
            q.segment is not None for q in quantities
        ):
            return None
    parts: list[str] = []
    for m in sorted(held_measures):
        subtotal = (
            _entity_total(store, reg, entity, m, log) if verb is None
            else _verb_total(store, entity, m, verb, log)
        )
        if subtotal is None:
            return None
        parts.append(str(subtotal))
    return evaluate(" + ".join(parts), {}, log, source="superordinate-total")


@evidence_selector(Evidence(
    (),
    ("GroupTotal",),
    selectors=(_entity_total,),
))
def _qualified_variant_total(
    store: FactStore, reg: Registry, entity: str, measure: str, log: ArithmeticLog
) -> float | None:
    """Bare-measure roll-up over attribute-qualified measure variants
    (mining candidate qualified-measure-keys, gap (c)): 'Sam has 30 red
    balls. Sam has 36 green balls. How many balls does Sam have?' — no
    bare 'ball' fact exists (facts.py's admit-time measure-qualifier split,
    increment 70, already re-keyed both into 'ball[red]'/'ball[green]'),
    so the ordinary bare-key lookup the `single-entity` consumer already
    tries comes back empty. Reached ONLY once that lookup (and every other
    fallback) has already failed, and only for an ask that opted in via
    `sum_measure_variants` (never a blanket widening of this consumer —
    the HANDOFF shared-path invariant).

    Every `measure[qualifier]` sibling this ENTITY holds is summed via
    `_entity_total` (so an ambiguous per-sibling fold — mixed times,
    unsigned events — declines the WHOLE aggregate, exactly like
    `_purchase_total`/`_superordinate_total`: definitive or decline,
    never a partial sum). Fewer than two siblings is not a roll-up at
    all — a single qualified fact answering a bare-measure ask would
    silently assume no other variant exists — so this declines rather
    than guess. A compatible stated `GroupTotal` for the same bare measure
    means the document already names an explicit total some OTHER mechanism
    should reconcile against (mirroring the existing distributive-each guard
    elsewhere in this module): summing the qualified variants here too would
    risk double-counting against it, so this declines instead. A total
    explicitly scoped to another entity is not compatible and cannot block
    this entity's roll-up."""
    store, entity = scope_entity_store(store, entity)
    if store is None:
        return None

    if not _qualified_relations_resolved(store, entity, measure):
        return None
    if any(
        g.measure == measure and (g.scope is None or g.scope == entity)
        for g in store.by_kind(GroupTotal)
    ):
        return None
    prefix = f"{measure}["
    siblings = sorted({
        q.measure for q in store.by_kind(Quantity)
        if q.entity == entity and q.measure.startswith(prefix) and q.measure.endswith("]")
    })
    from .collection_extent import disjoint_classes
    if not disjoint_classes([item.partition("[")[2].rstrip("]") for item in siblings], reg, measure):
        return None
    parts: list[str] = []
    for sibling in siblings:
        subtotal = _entity_total(store, reg, entity, sibling, log)
        if subtotal is None:
            return None
        parts.append(str(subtotal))
    return evaluate(" + ".join(parts), {}, log, source="qualified-variant-total")


@evidence_selector(Evidence(
    (),
    ("QuantityEventContext",),
    selectors=(_entity_total, _superordinate_total),
))
def _combined_holder_totals(
    store: FactStore, reg: Registry, query: dict, log: ArithmeticLog,
    *, exclude_entity: str | None = None, allow_group_subtotals: bool = False,
) -> tuple[list[str], list[float]] | Answer:
    """The 'combined' consumer's holder enumeration, factored out so the
    'average' consumer (mining candidate average-asks) can reuse it
    UNCHANGED: resolve the measure, enumerate every entity that holds it
    (>=2 or decline — a combined/average ask asserts plurality), fold each
    holder's total (state-anchored or event-summed per the ask's verb),
    and retry with the sole in-play event verb when the ask's own verb
    resolves no totals. Returns either (entities, totals) or a decline
    Answer — never partial results.

    A named ask binds either the historical `a`/`b` pair or an exact
    `holders` list instead of leaving holder scope unbound. Sum EXACTLY those
    named holders, never the enumerate-all-holders fallback below, so an
    unnamed holder elsewhere in the passage can never silently inflate the
    result. A repeated or malformed explicit holder list declines rather
    than counting one entity twice. The pronoun path ('they'/'we', ask/
    how-many-combined, ask/how-much-combined, and the 'average' consumer that
    reuses this helper) is unchanged.

    `exclude_entity` (mining candidate entityless-total-recut, opt-in,
    default None — every existing caller above is UNCHANGED): the ask's
    `resolves` block may name a single entity (pack data, e.g.
    `exclude_entity: world` on ask/how-many-there-combined) that must be
    dropped from the enumerated holders before the >=2-holders-or-decline
    check below — this function never hardcodes which entity that is.
    ask/how-many-there-combined's own comment in packs/arithmetic/rules/
    core.yaml explains why: a bare `world` scene-holder (arithmetic/
    existential-premise-bare's unlocated "There are N X" fact) is a
    scene-level restatement, not an independent holding, and summing it
    alongside a real named entity is a confident-wrong."""
    measure = query["measure"]
    # `dimension_measure` (mining candidate dimension-aggregate-asks):
    # bound ONLY by the new imperative-headed / dimension-adjective
    # totality asks ("calculate their combined height", "how long is the
    # total X") — a no-op for every other 'combined'/'average' ask, which
    # never sets this key and keeps calling `_resolve_measure` exactly as
    # before. See `_resolve_dimension_measure`'s own docstring.
    if query.get("dimension_measure"):
        singular = _resolve_dimension_measure(measure, store, reg, journal=log.journal)
    else:
        singular = _resolve_measure(measure, store, reg, journal=log.journal)
    if singular is None:
        return Answer("decline", None,
                      f"measure {measure!r} is ambiguous across the facts")
    measure_qualifier = query.get("measure_qualifier")
    measure_substance = query.get("measure_substance")
    allow_superordinate = not measure_qualifier or measure_qualifier == measure_substance
    explicit_holders = query.get("holders")
    a, b = query.get("a"), query.get("b")
    if measure_substance:
        scoped = explicit_holders or ([a, b] if a and b else None)
        # A generic counter can be grounded by explicit subtype facts below.
        # Only that route can proceed without a fact for the counter itself.
        subtype_only = (allow_superordinate and
                        (measure_substance in reg.superordinate_categories or
                         measure_substance in reg.coordinated_superordinate_categories)
                        and not any(q.measure == singular and (not scoped or q.entity in scoped)
                                    for q in store.by_kind(Quantity)))
        if not subtype_only:
            guard = _measure_substance_guard(store, singular, measure_substance, entities=scoped)
            if guard is not None:
                return guard
    if explicit_holders is not None:
        if (
            not isinstance(explicit_holders, list)
            or not explicit_holders
            or not all(
                isinstance(holder, str) and holder
                for holder in explicit_holders
            )
            or (
                len(explicit_holders) == 1
                and not reg.word_in_category(
                    explicit_holders[0], "persongroup"
                )
            )
        ):
            return Answer(
                "decline", None,
                "an explicit combined-holder list must contain at least two "
                "entities or one declared collective group",
            )
        entities = list(explicit_holders)
        if len(set(entities)) != len(entities):
            return Answer(
                "decline", None,
                f"a combined ask repeats a named holder: {entities}",
            )
    elif a is not None and b is not None:
        entities = [a, b]
    else:
        entities = sorted(
            {q.entity for q in store.by_kind(Quantity)
             if q.measure == singular or (measure_qualifier and q.measure.split("[", 1)[0] == singular)}
        )
        if exclude_entity is not None:
            entities = [e for e in entities if e != exclude_entity]
        # mining candidate distributive-holder-enum: an entity whose OWN
        # Quantity(measure=singular) was CONSUMED by a bridging synth
        # (synth/container-contents, synth/distributive-container-total —
        # see ArithmeticLog.consumed_rate_keys's own docstring) to derive
        # some OTHER holder's total is a per-unit RATE-DEFINING artifact,
        # not an independent holding — "each row holds 5 chairs" must not
        # be summed alongside the bridged per-holder totals it was
        # composed into (the documented oversum: packs/core-english/
        # categories/core.yaml's time_measure note, gold 40 vs 44). This
        # can only ever DROP a spurious extra holder the synth already
        # proved was consumed elsewhere — it never adds one, and a holder
        # set that falls below two still hits the exact same decline below
        # exactly as before this fix.
        entities = [
            e for e in entities if (e, singular) not in log.consumed_rate_keys
        ]
        # SUPERORDINATE fallback (subtype-total over an aggregate ask): "how many
        # pieces of litter did they pick up altogether?" — no entity holds the
        # asked measure ('piece', or 'litter' itself) DIRECTLY, but that measure
        # or its partitive substance is a pack-declared SUPERORDINATE whose
        # subtypes (bottle, can) ARE held. The aggregate marker means "all of
        # it", which for a superordinate is the subtype sum, so reuse the
        # single-entity `_superordinate_total` per subtype-holder (verb-scoped,
        # definitive-or-decline). This is the ONLY path that reads a superordinate
        # through the combined/aggregate ask — `_superordinate_total` was
        # otherwise reachable only from the single-entity consumer.
        if not entities and allow_superordinate:
            super_measure = next(
                (
                    c
                    for c in (singular, measure_substance)
                    if c
                    and (
                        c in reg.superordinate_categories
                        or c in reg.coordinated_superordinate_categories
                    )
                ),
                None,
            )
            if super_measure is not None:
                members = set(reg.category_members.get(super_measure, ()))
                sub_holders = sorted(
                    {q.entity for q in store.by_kind(Quantity) if q.measure in members}
                )
                v = query.get("verb", "have")
                verb_arg = None if (
                    v in ("have", "be") or reg.word_in_category(v, "state")
                ) else v
                sub_totals: list[float] | None = []
                for e in sub_holders:
                    t = _superordinate_total(store, reg, e, super_measure, log, verb=verb_arg)
                    if t is None:
                        sub_totals = None
                        break
                    sub_totals.append(t)
                if sub_totals:
                    return sub_holders, sub_totals
        if len(entities) < 2 and not (
            len(entities) == 1 and query.get("subject_number") == "singular"
        ):
            # "how many do THEY have ALTOGETHER" asserts plurality — a
            # one-entity sum usually means a mangled parse (the permissive
            # scan's Σ-over-one artifact), and declining costs no real
            # coverage.
            #
            # EXCEPT a SINGULAR subject ("how much does HE have total"): the
            # aggregate marker there sums that ONE holder's OWN state+event
            # holdings (Henry had $54 and got $2 -> $56), never a multi-holder
            # combination, so exactly one holder is correct, not a mangled
            # parse. The >=2 guard's missed-second-holder rationale is a PLURAL
            # concern. Surfaced by the subject-gapping fix: with the second
            # clause's subject correctly attributed to Henry (not the object
            # 'toys'), the lucky two-holder sum that used to answer this
            # collapses to the real single holder.
            return Answer(
                "decline", None,
                f"a combined ask needs at least two holders of {singular!r}; "
                f"found {entities}",
            )

    # Per-unit statements are rates even when no count was available to
    # consume them. A container and its owner can describe the same stock.
    from .answer import ClarificationRequest
    from .synthesizers.containers import _distributive_rate_source
    selected_rows = [q for q in store.by_kind(Quantity)
                     if q.entity in entities and q.measure == singular]
    containers = {q.entity for q in selected_rows
                  if reg.word_in_category(q.entity, "quantity_container")}
    # A transfer re-describes a lot at its destination. It never creates
    # a second lot, including when the question follows a hypothetical.
    from .model import TotalityTransfer
    overlap = any(t.destination in entities and t.source in entities
                  and t.content in (None, singular) for t in store.by_kind(TotalityTransfer))
    if len(entities) > 1 and (overlap or (containers and (
        any(_distributive_rate_source(q) and q.entity in containers for q in selected_rows)
        or (any(q.entity in containers and q.is_state for q in selected_rows)
            and any(q.entity not in containers for q in selected_rows))
    ))):
        reason = "Which containers and holders have separate quantities at the requested time?"
        return Answer("decline", None, reason, clarification=ClarificationRequest(reason, ()))

    # A known collective amount covers the whole set exactly once. It
    # supplies no individual values for averages or partial selections.
    groups = {r.standard: r.standard_members for r in store.by_kind(Relation)
              if r.standard_members and r.measure == singular}
    for group, members in groups.items():
        if not any(q.entity == group and q.measure == singular for q in store.by_kind(Quantity)):
            continue
        selected = set(entities)
        if group not in selected and not selected.intersection(members):
            continue
        if not allow_group_subtotals or query.get("holder_count") is not None:
            return Answer("decline", None, "a group subtotal cannot stand for individual holdings")
        if group in selected:
            if selected.intersection(members):
                return Answer("decline", None, "a group subtotal overlaps a selected member")
        elif selected.issuperset(members):
            entities = [e for e in entities if e not in members] + [group]
        else:
            return Answer("decline", None, "a group subtotal does not determine a member's share")

    # An exact discourse group can ask through a declared superordinate even
    # when none of its members directly holds that head measure ("the crew
    # picked up bottles and cans; how much litter did they pick up?"). The
    # old superordinate fallback lived only inside fact-store enumeration,
    # because explicit holder lists did not yet exist for pronoun groups.
    # Apply the same definitive per-entity fold to those exact members, but
    # only when no selected member has a direct holding that should retain
    # ordinary precedence.
    if explicit_holders is not None and allow_superordinate and not any(
        q.entity in entities and q.measure == singular
        for q in store.by_kind(Quantity)
    ):
        super_measure = next(
            (
                candidate
                for candidate in (singular, measure_substance)
                if candidate
                and (
                    candidate in reg.superordinate_categories
                    or candidate in reg.coordinated_superordinate_categories
                )
            ),
            None,
        )
        if super_measure is not None:
            verb = query.get("verb", "have")
            verb_arg = None if (
                verb in ("have", "be")
                or reg.word_in_category(verb, "state")
            ) else verb
            super_totals = [
                _superordinate_total(
                    store,
                    reg,
                    entity,
                    super_measure,
                    log,
                    verb=verb_arg,
                )
                for entity in entities
            ]
            if all(total is not None for total in super_totals):
                return entities, super_totals
    ask_verb = query.get("verb", "have")
    state_ask = ask_verb in ("have", "be") or reg.word_in_category(ask_verb, "state")
    totals = []
    peers = tuple(ReferenceIdentity(name) for name in entities) if measure_qualifier else ()
    for entity in entities:
        evidence = store
        item = singular
        if measure_qualifier:
            subset = _item_evidence(store, ReferenceIdentity(entity), singular, ask_verb,
                                    measure_qualifier, peers, reg, log)
            if subset is None:
                return Answer("decline", None, f"the requested subset is undetermined for {entity!r}")
            evidence, _, item = subset
        t = (
            _entity_total(evidence, reg, entity, item, log)
            if state_ask
            else _verb_total(evidence, entity, item, ask_verb, log)
        )
        totals.append(t)
    if any(t is None for t in totals) and state_ask and not measure_qualifier:
        # the ask's verb trails out of pattern reach ("did X, Y and Z
        # READ?") — when every quantity of the measure shares exactly ONE
        # event verb, that activity is what the question sums
        verbs = {
            q.verb for q in store.by_kind(Quantity) if q.measure == singular
        } - {"have", "be"}
        if len(verbs) == 1:
            (only_verb,) = verbs
            totals = [
                _verb_total(store, entity, singular, only_verb, log)
                for entity in entities
            ]
    if any(t is None for t in totals):
        missing = entities[totals.index(None)]
        return Answer("decline", None, f"{missing!r} has no resolvable total")
    # `holder_count` (mining candidate combined-ask-holder-surfaces,
    # widened by mining candidate dimension-aggregate-asks to cover the
    # 'average' consumer too): bound ONLY by the cardinal-holder-set asks
    # ("the three of them have ... in total", "the average height of the
    # four people") via `holder_count: "{n.value}"`; a no-op for every
    # other 'combined'/'average' ask, which never sets this key. Those
    # asks bind no a/b, so entities above enumerates EVERY holder of the
    # measure — the ask's stated cardinal never selects which entities are
    # summed, it only ASSERTS how many there should be. When the premises
    # under-read a holder (a relation left one of N named holders
    # unresolved), the enumeration comes back short of the stated
    # cardinal and silently summing/averaging that subset would be a
    # confident wrong — decline instead. Checked HERE, in the SHARED
    # helper, rather than duplicated per consumer: 'combined' already had
    # this exact check inline; 'average' never did (a pre-existing gap —
    # no 'average' ask ever bound `holder_count` before this candidate's
    # own cardinal-holder-set ask, ask/imperative-average-dimension,
    # which is what surfaced it on dev-holdout: "average height of the
    # FOUR people" over premises that only resolve three holders averaged
    # the wrong three instead of declining). Moving the check here is
    # BEHAVIOR-PRESERVING for every existing 'combined' caller (same
    # condition, same decline) and closes the gap for 'average' for free.
    holder_count = query.get("holder_count")
    if holder_count is not None and int(float(holder_count)) != len(entities):
        return Answer(
            "decline", None,
            f"ask names {holder_count} holders; premises give "
            f"{len(entities)} ({entities})",
        )
    return entities, totals
