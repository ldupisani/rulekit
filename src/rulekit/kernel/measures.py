"""Measure resolution: which fact key does the ask's measure word mean?

`answer.py` keeps the dispatch and the `Answer` type. `totals.py` holds
the folds that consume the measure this module resolves.

The import direction is one-way BY DESIGN: measures -> answer (for `Answer`)
and nothing in `answer.py` imports back. `totals.py` sits above both.
"""

from __future__ import annotations

import re

from ..data.registry import Registry
from . import deixis
from .answer import Answer
from .facts import FactStore
from .model import EventTime, Price, Quantity
from .monetary import priced_purchase


def _resolve_measure_against(
    measure: str,
    candidates: set[str],
    reg: Registry,
    journal=None,
    *,
    measure_sub_senses: dict[str, set[str | None]] | None = None,
) -> str | None:
    """Resolve a measure word against a CANDIDATE set of in-play measures.

    - an exact match or a concrete denomination keeps its own unit.
      Category membership is never an exchange rate.
    - a CATEGORY name ('currency' in a bare how-much ask) or a category
      member with no candidate of its own ('money') resolves to the UNIQUE
      candidate measure of that category — one currency in play uses it,
      mixed currencies are genuinely ambiguous and return None (decline).
      ONLY categories marked `interchangeable` in the packs resolve this
      way: currency amounts can answer a generic money ask; sibling count
      nouns never do (a 'cats' ask must not answer from 'dog' facts — a
      real confident-wrong: "20 pets. 8 of them are dogs. How many cats?"
      answered 8 via the unique in-store 'animal' member);
    - anything else passes through unresolved (the singular form, unchanged).
    """
    singular = reg.plural_to_singular.get(measure, measure)
    if (singular in candidates or reg.word_in_category(singular, "currency_unit")
            or reg.matching_sub_senses(singular, "currency")):
        return singular
    categories = (
        [singular] if singular in reg.category_parents
        else list(reg.word_categories.get(singular, ()))
    )
    categories = [c for c in categories if c in reg.interchangeable_categories]
    if not categories:
        return singular

    def _candidate_in_categories(m: str) -> bool:
        subs = measure_sub_senses.get(m) if measure_sub_senses is not None else None
        if subs:
            return any(
                reg.word_in_category(m, c, sub_sense=sub)
                for sub in subs
                for c in categories
            )
        return any(reg.word_in_category(m, c) for c in categories)

    present = sorted(m for m in candidates if _candidate_in_categories(m))

    def supported_sense(candidate, _origo):
        # Never resolve a mixed-denomination tie by discarding an ambiguous
        # amount. For one denomination, every term of the fold needs support.
        if len(present) != 1 or measure_sub_senses is None:
            return True
        subs = reg.word_sub_senses.get(candidate.key, ())
        if len(subs) <= 1:
            return True
        compatible = {
            sub for sub in subs
            if any(reg.word_in_category(candidate.key, c, sub_sense=sub) for c in categories)
        }
        observed = measure_sub_senses.get(candidate.key, set())
        return len(compatible) == len(subs) or (bool(observed) and observed <= compatible)

    winner = deixis.resolve(
        [deixis.Referent(dimension=deixis.DISCOURSE, key=m) for m in present],
        deixis.Origo(),
        deixis.constant,
        filters=(supported_sense,) if measure_sub_senses is not None else (),
        dimension=deixis.DISCOURSE,
        journal=journal,
        source="answer/resolve-measure",
    )
    if winner is not None:
        return winner.key
    if present:
        return None  # competing denominations or an unsupported sense
    return singular


def _holding_currency_sense(
    holding: Quantity, quantities: list[Quantity], store: FactStore, reg: Registry,
) -> str | None:
    """Only a transaction in this holding's own balance can clarify its unit."""
    if (not holding.is_state or not holding.entity_ref.resolved
            or holding.measure_qualifier or holding.measurement_axis
            or not reg.word_in_category(holding.verb, "possession_state")):
        return None
    senses = reg.matching_sub_senses(holding.measure, "currency")
    if len(senses) != 1:
        return None

    def unbound_time(q):
        # Some predicates carry a separate relative time even when the
        # amount lacks an occurrence anchor. Veto an unproven link, never
        # attach a time to a quantity by sentence proximity.
        return any(
            t.provenance.sentence == q.provenance.sentence
            and t.entity == q.entity and t.verb == q.verb and t.marker != q.time
            for t in store.by_kind(EventTime)
        )

    if holding.provenance.modal or unbound_time(holding):
        return None
    supported = False
    for event in quantities:
        if event.is_state or event.entity_ref != holding.entity_ref:
            continue
        payment = event.measure == holding.measure and event.measure_sub_sense == senses[0]
        purchase = reg.word_in_category(event.verb, "purchase") and any(
            p.measure == holding.measure and priced_purchase(p, quantities) is event
            for p in store.by_kind(Price)
        )
        if not (payment or purchase):
            continue
        # The downstream balance folds the whole history. A compatible
        # payment cannot license a second transaction in another frame.
        if (event.provenance.modal or event.time != holding.time
                or event.provenance.temporal_perspective != holding.provenance.temporal_perspective
                or event.provenance.assumption != holding.provenance.assumption
                or event.provenance.sentence < holding.provenance.sentence
                or unbound_time(event)):
            return None
        supported = True
    return senses[0] if supported else None


def _resolve_measure(
    measure: str, store: FactStore, reg: Registry, journal=None, *,
    entity: str | None = None, event_verb: str | None = None,
) -> str | None:
    """Resolve a measure without pooling a homonym's senses across holders."""
    quantities = store.by_kind(Quantity)
    sub_senses: dict[str, set[str | None]] = {}
    for q in quantities:
        if entity is not None and q.entity != entity:
            continue
        if event_verb is not None and q.verb != event_verb:
            continue
        sense = q.measure_sub_sense
        if sense is None and q.measure in reg.word_sub_senses:
            sense = _holding_currency_sense(q, quantities, store, reg)
        sub_senses.setdefault(q.measure, set()).add(sense)
    return _resolve_measure_against(
        measure, set(sub_senses), reg, journal=journal, measure_sub_senses=sub_senses
    )


def _resolve_category_measure(
    category: str,
    store: FactStore,
    reg: Registry,
    *,
    entities: list[str] | None = None,
    verb: str | None = None,
    journal=None,
) -> str | None:
    """Resolve one explicitly category-scoped ask to one in-play measure.

    This is deliberately opt-in and asymmetric.  An activity ask may declare
    that ``pieces`` requests the unique ``component_quantity_measure`` present
    in its matching event evidence, while an ordinary holdings ask still
    treats ``piece`` and ``slice`` as distinct nouns. Zero or several members
    decline; the resolver never turns category siblings into global synonyms.
    """

    candidates = sorted(
        {
            quantity.measure.split("[", 1)[0]
            for quantity in store.by_kind(Quantity)
            if (
                entities is None or quantity.entity in entities
            )
            and (verb is None or quantity.verb == verb)
            and reg.word_in_category(
                quantity.measure.split("[", 1)[0], category
            )
        }
    )
    winner = deixis.resolve(
        [
            deixis.Referent(dimension=deixis.DISCOURSE, key=measure)
            for measure in candidates
        ],
        deixis.Origo(),
        deixis.constant,
        dimension=deixis.DISCOURSE,
        journal=journal,
        source="answer/resolve-category-measure",
    )
    return winner.key if winner is not None else None


def _resolve_dimension_measure(
    measure: str,
    store: FactStore,
    reg: Registry,
    journal=None,
    entities: list[str] | None = None,
) -> str | None:
    """mining candidate dimension-aggregate-asks: resolve a DIMENSION word
    ('height'/'weight'/'age'/'distance'/'balance'/'earnings'/'cost' — an
    aggregate ask's measure named by WHAT is measured, not by the unit) or
    a unit-family CATEGORY NAME BOUND DIRECTLY ('time_measure', the way
    ask/how-long-is-total-dimension binds its `measure` field — mirrors
    `currency`'s own `measure: currency` precedent one level up) against
    the FACTS, by declared FAMILY membership (packs/core-english/
    categories/core.yaml's `length_measure`/`mass_measure`/`time_measure`/
    `currency_measure`, each `dimension: true`) — UNIQUE-OR-DECLINE exactly
    like `_resolve_measure_against`'s own currency-category discipline:
    zero or >=2 distinct family members present among the in-store
    measures is unresolvable and returns None, never a guess.

    Deliberately a SEPARATE function from `_resolve_measure`/
    `_resolve_measure_against`, consulting a SEPARATE registry set
    (`reg.dimension_categories`, never `interchangeable_categories`) —
    called ONLY from `_combined_holder_totals` when the ask opts in via
    `dimension_measure: true` (the new imperative-headed / dimension-
    adjective totality asks) and the imperative single-dimension ask. The
    single-holder caller supplies ``entities`` so an unrelated holder's unit
    cannot make its dimension ambiguous; aggregate callers retain the global
    fact scope. Every other ask keeps calling `_resolve_measure` unchanged
    (the shared-function blast-radius HANDOFF invariant)."""
    scoped_quantities = [
        q for q in store.by_kind(Quantity)
        if entities is None or q.entity in entities
    ]
    in_store = {q.measure for q in scoped_quantities}
    sub_senses: dict[str, set[str | None]] = {}
    for q in scoped_quantities:
        sub_senses.setdefault(q.measure, set()).add(q.measure_sub_sense)
    if measure in reg.dimension_categories:
        families = [measure]
    else:
        singular = reg.plural_to_singular.get(measure, measure)
        families = [
            c for c in reg.word_categories.get(singular, ())
            if c in reg.dimension_categories
        ]
    if not families:
        return None
    # Another site docs/deixis.md's inventory of fifteen missed: the same degenerate
    # rule again, over a DIFFERENT registry set (dimension_categories, never
    # interchangeable_categories). Same empty Origo() — a dimension ask asks from
    # nowhere too. Unlike _resolve_measure_against this one is BINARY, not tri-state:
    # zero candidates declines rather than passing through.
    winner = deixis.resolve(
        [
            deixis.Referent(dimension=deixis.DISCOURSE, key=m)
            for m in sorted(
                m for m in in_store
                if any(
                    reg.word_in_category(m, f, sub_sense=sub)
                    for sub in sub_senses.get(m, {None})
                    for f in families
                )
            )
        ],
        deixis.Origo(),
        deixis.constant,
        dimension=deixis.DISCOURSE,
        journal=journal,
        source="answer/resolve-dimension-measure",
    )
    # zero or ambiguous family members in the facts — never guess
    return winner.key if winner is not None else None


def _check_req_unit(
    req_unit: str | None, singular: str, store: FactStore, reg: Registry, journal=None
) -> bool:
    """Decline-safety for a parenthetical unit qualifier ("how much money,
    in dollars, ...", mining candidate unit-parenthetical-asks): the
    ask-bound unit must resolve to the SAME concrete measure the ask's own
    `measure` already resolved to (`singular`). Reuses
    `_resolve_measure_against` so generic currency words can resolve via
    the category fallback while a named denomination must match. `req_unit` absent
    (no parenthetical in the question) is always a pass-through."""
    if req_unit is None:
        return True
    in_store = {q.measure for q in store.by_kind(Quantity)}
    return _resolve_measure_against(req_unit, in_store, reg, journal=journal) == singular


def _measure_substance_guard(
    store: FactStore, measure: str, substance: str, entities: list[str] | None = None,
) -> Answer | None:
    """Decline-safety for a partitive-tail ask (mining candidate
    partitive-measure-ask-slot: "how many KILOGRAMS OF MEAT are left" /
    "... are there" / "... does WHO have"). The ask's `item` slot only ever
    binds the bare MEASURE noun ('kilogram') — the ASKED substance ('meat')
    names nothing any fact is keyed on, so a naive fold would silently sum
    every substance sharing that measure noun across the document, exactly
    the sibling-borrow wrong `_resolve_measure_against`'s own docstring
    warns about for non-interchangeable categories ("How many cats?"
    answered from 'dog' facts): a 'rice' quantity answering a 'meat'
    question.

    `measure_qualifier` (learn.py's `_measure_substance`, a fallback source
    for the SAME field `_qualifier`/`measure_qualifier` already use for
    adjective-qualified measures — mining candidate qualified-measure-keys)
    carries the STATED substance on every Quantity fact whose counted noun
    came from a partitive 'MEASURE of SUBSTANCE' phrase. Scanning the
    candidate facts (optionally scoped to `entities`, for a single-entity
    ask) for DISTINCT non-null `measure_qualifier` values:
    - more than one distinct substance attested -> the text names two+
      substances under this measure and the ask cannot tell which the fold
      already summed -> decline;
    - exactly one attested and it does not match the ASKED substance ->
      zero facts exist about the asked substance -> decline;
    - zero attested (the overwhelming case: no partitive tail anywhere, or
      every mention agrees with what was asked) -> None, proceed exactly as
      the bare (non-partitive) ask always has.

    Every EXISTING (non-partitive) ask never binds `measure_substance` in
    its query, so this function is never even called for them — a pure
    opt-in addition, zero change to any currently-shipped consumer path."""
    candidates = [
        q for q in store.by_kind(Quantity)
        if q.measure == measure and (entities is None or q.entity in entities)
    ]
    qualifiers = {q.measure_qualifier for q in candidates if q.measure_qualifier}
    if len(qualifiers) > 1:
        return Answer(
            "decline", None,
            f"measure {measure!r} names more than one substance in the "
            f"facts {sorted(qualifiers)!r} — asked for {substance!r}",
        )
    if len(qualifiers) == 1 and substance not in qualifiers:
        return Answer(
            "decline", None,
            f"no {substance!r} facts known for measure {measure!r}",
        )
    return None
