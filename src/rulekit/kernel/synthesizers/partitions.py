"""Fraction, rest, partition, sequential-partition, and ratio-split synthesizers."""

from __future__ import annotations

import itertools
from dataclasses import dataclass, replace

from ...data.registry import Registry
from ...numeric import whole_partition
from .. import deixis
from ..evaluate import ArithmeticLog, EvaluationError, evaluate
from ..facts import FactStore
from ..measures import _resolve_measure, _resolve_measure_against
from ..model import (
    Alias,
    AnchorQuantity,
    Atom,
    BoundedActivityInquiry,
    ClassRefinement,
    CollectionContext,
    Conditional,
    ContainerContent,
    Disjunction,
    EnumeratedDisjunction,
    Fact,
    Goal,
    GroupTotal,
    MeasuredContentChange,
    Membership,
    PartitionAggregateShare,
    PartitionQuantity,
    Predication,
    Price,
    Provenance,
    Quantified,
    QuantifiedAdjustment,
    QuantifiedQuantity,
    Quantity,
    Relation,
    TotalityEvent,
    TotalityTransfer,
    VerbalRelation,
)
from ..reference_identity import (
    ReferenceIdentity,
    reference_pool,
    resolve_reference,
    scope_reference_store,
)
from ..temporal import normalize_perspective, perspectives_match
from ..totals import _entity_total, _sign

def _pool_before(
    store: FactStore, reg: Registry, sentence: int, measure: str,
    log: ArithmeticLog, source: str,
) -> float | None:
    """The definite pool ('the sandwiches') as of a sentence: the signed sum
    of the measure's quantities from EARLIER sentences — states anchor,
    events add/subtract by verb polarity, previously-derived fraction events
    included (so chains sequence). Rest-derived facts are excluded (they'd
    make the rest's own fixpoint unstable). None when nothing is known."""

    prior = [
        q for q in store.by_kind(Quantity)
        if q.measure == measure
        and q.provenance.sentence < sentence
        and q.provenance.source != "synth/rest"
    ]
    if not prior:
        return None
    if len({q.time for q in prior}) > 1:
        return None  # mixed times — time arithmetic is unbuilt
    expr = " ".join(
        f"{'+' if q.is_state or _sign(q.verb, reg) > 0 else '-'} {q.value}"
        for q in prior
    ).lstrip("+ ")
    if expr.startswith("- "):
        expr = "0 " + expr
    return evaluate(expr, {}, log, source=source)


def _fraction_synth(store: FactStore, reg: Registry, log: ArithmeticLog) -> list[Fact]:
    """'ate half of THE SANDWICHES' — the fraction becomes an event sized
    against the pool as of its sentence. An unknown or non-positive pool
    leaves it unresolved (the guard declines)."""
    from ..model import FractionQuantity


    out: list[Fact] = []
    resolved = {
        (q.entity, q.verb, q.occurrence)
        for q in store.by_kind(Quantity)
        if q.provenance.source == "synth/fraction"
    }
    for fq in store.by_kind(FractionQuantity):
        # sequential chains: an earlier unresolved fraction still owes the
        # pool a depletion — resolving out of order would recompute next
        # round and collide with itself
        if any(
            other.provenance.sentence < fq.provenance.sentence
            and (other.entity, other.verb, other.occurrence) not in resolved
            for other in store.by_kind(FractionQuantity)
        ):
            continue
        # "40% of the MONEY" — the pool's measure resolves through the same
        # category machinery as the asks (money → the unique currency in play)
        measure = _resolve_measure(fq.measure, store, reg, journal=log.journal)
        if measure is None:
            continue
        if (not reg.word_in_category(fq.pool_qualifier, "remnant_adj")
                and any(other.provenance.sentence < fq.provenance.sentence
                        and _resolve_measure(other.measure, store, reg) == measure
                        for other in store.by_kind(FractionQuantity))):
            # Two unqualified fractions need not share a changing base.
            # Preserve the unresolved claim rather than silently choosing
            # the depleted pool over the original allocation.
            continue
        base = _pool_before(store, reg, fq.provenance.sentence, measure, log, "synth/fraction")
        if base is None:
            # "half OF IT": the measure word has no facts of its own — the
            # unique-measure principle resolves it when ONE pool is in play
            in_play = deixis.resolve(
                [
                    deixis.Referent(dimension=deixis.DISCOURSE, key=m)
                    for m in sorted({
                        q.measure for q in store.by_kind(Quantity)
                        if q.provenance.sentence < fq.provenance.sentence
                        and q.provenance.source != "synth/rest"
                    })
                ],
                deixis.Origo(sentence=fq.provenance.sentence),
                deixis.constant,
                dimension=deixis.DISCOURSE,
                journal=log.journal,
                source="synth/fraction",
            )
            if in_play is not None:
                measure = in_play.key
                base = _pool_before(
                    store, reg, fq.provenance.sentence, measure, log, "synth/fraction"
                )
        if base is None or base <= 0:
            continue
        value = evaluate(f"{fq.fraction} * {base}", {}, log, source="synth/fraction")
        out.append(
            Quantity(
                provenance=Provenance(source="synth/fraction", sentence=fq.provenance.sentence),
                entity=fq.entity, measure=measure, value=value,
                verb=fq.verb, occurrence=fq.occurrence, time=fq.time,
            )
        )
    return out


def _rest_synth(store: FactStore, reg: Registry, log: ArithmeticLog) -> list[Fact]:
    """'He picked THE REST' — the pool remainder as of its sentence. Only
    resolves once every earlier FractionQuantity has resolved (a premature
    rest would recompute next round and collide with itself), and only for
    a document with exactly ONE measure in play."""
    from ..model import FractionQuantity, RestQuantity

    out: list[Fact] = []
    # THE MOST ORIGO-LESS SITE IN THE TREE, and it is worth naming as such: "the rest"
    # of WHAT is answered by "whatever the document's only measure is" — no sentence
    # filter, no ordering, no reference point whatsoever. Hence the empty Origo(): the
    # field view will show this resolution standing nowhere, which is the truth.
    #
    # Its decline is also the only GLOBAL one: a two-measure document turns _rest_synth
    # off for EVERY RestQuantity in it, not just this one. Preserved exactly.
    winner = deixis.resolve(
        [
            deixis.Referent(dimension=deixis.DISCOURSE, key=m)
            for m in sorted({
                q.measure for q in store.by_kind(Quantity)
                if q.provenance.source != "synth/rest"
            })
        ],
        deixis.Origo(),
        deixis.constant,
        dimension=deixis.DISCOURSE,
        journal=log.journal,
        source="synth/rest",
    )
    if winner is None:
        return out
    measure = winner.key
    resolved_fractions = {
        (q.entity, q.verb, q.occurrence)
        for q in store.by_kind(Quantity)
        if q.provenance.source == "synth/fraction"
    }
    for rq in store.by_kind(RestQuantity):
        pending = any(
            fq.provenance.sentence < rq.provenance.sentence
            and (fq.entity, fq.verb, fq.occurrence) not in resolved_fractions
            for fq in store.by_kind(FractionQuantity)
        )
        if pending:
            continue
        # "gave 6 roses to his mother, 9 to his grandmother, 4 to his
        # sister, and he kept the rest" — a coordinated EVENT clause and the
        # 'kept the rest' clause sharing ONE sentence (mining candidate
        # conjoined-event-conjuncts unmasked this: those give-events used to
        # fold-conflict and decline the item outright, hiding this separate
        # gap). `_pool_before` only ever sums STRICTLY EARLIER sentences
        # (the "pools = signed sum of prior-sentence facts" invariant) — it
        # cannot see an event in the REST's own sentence at all, so
        # resolving here would silently return the pool BEFORE the
        # depleting events (a confident wrong, not a remainder). Declining
        # keeps this shape exactly as safe as it already was: same-sentence
        # rest-of-events is a distinct, not-yet-built consumer, not this
        # candidate's job.
        same_sentence_event = any(
            q.provenance.sentence == rq.provenance.sentence
            and q.provenance.source != "synth/rest"
            and not q.is_state
            for q in store.by_kind(Quantity)
        )
        if same_sentence_event:
            continue
        value = _pool_before(store, reg, rq.provenance.sentence, measure, log, "synth/rest")
        if value is None or value < 0:
            continue
        out.append(
            Quantity(
                provenance=Provenance(source="synth/rest", sentence=rq.provenance.sentence),
                entity=rq.entity, measure=measure, value=value,
                verb=rq.verb, occurrence=rq.occurrence, time=rq.time,
            )
        )
    return out


def _partition_synth(store: FactStore, reg: Registry, log: ArithmeticLog) -> list[Fact]:
    """'Ten of THEM are yellow' — the plural pronoun denotes the unique
    prior collection. Both its measure and its holder must be unambiguous.
    A named collection already carries its own identity and cannot be
    reassigned to a different noun by proximity.

    A FRACTIONAL partition ('25% of THEM are red', `is_fraction=True`) is
    resolved the same way, then additionally sized against the resolved
    collection's own total-as-of-this-sentence — exactly the pool
    `synth/fraction-of-pool` uses — before being re-emitted as a real count
    (`is_fraction=False`). An unresolvable total (no or ambiguous prior
    quantity for the measure) leaves it unresolved this round, same as an
    unresolved collection.

    A REST partition ('THE REST are grey', `is_rest=True` — mining
    candidate rest-partitions) resolves its 'rest'/'remainder' placeholder
    collection the same unique-pool-in-play way, but sizing it needs every
    OTHER (non-rest) partition of that same collection to have ALREADY
    resolved to a real count first — otherwise it would under-subtract a
    sibling still owed its share, a confident wrong rather than a decline.
    A `pending` scan gates on that; once clear, the value becomes
    (the collection's own total as of this sentence, via `_pool_before`)
    minus the signed sum of those prior partitions, re-emitted as a real
    count with `is_rest` cleared, in the SAME step as the collection
    resolution (never a separate round) — a two-step resolution would
    re-key the intermediate fact identically to the final one (collection/
    attribute/verb, unchanged by sizing) and collide with it as a
    same-key-different-value conflict.

    Pre-existing bug fixed here (batch 26 free finding #2): once an
    earlier MEMBERSHIP partition resolves, its companion synth
    (`_partition_membership_synth`) emits a Quantity for the named subset
    noun itself ("5 of them are dogs" -> Quantity(measure='dog', ...)) so
    the general entity-less "how many dogs" ask can read it directly. That
    synthesized Quantity used to count as its own candidate collection
    measure here, so a LATER pronoun/remnant in the SAME document ("The
    rest are cats") saw two distinct measures in play (the real collection
    AND the subset noun) and permanently failed to resolve — an unrelated
    synthesized side-effect masquerading as a second collection. Excluded
    below by source, mirroring `_pool_before`'s existing exclusion of
    `synth/rest` for the identical reason: a derived fact must never count
    as evidence for what the document's own collection measure is."""
    out: list[Fact] = []
    known_measures = _known_collection_measures(store)

    def _candidate_measure(sentence: int) -> str | None:
        # "Ten of THEM" retains the pronoun here even when discourse
        # identifies its referent. Arithmetic still needs a unique pool
        # and, for a fractional share, its explicit size.
        return _resolve_collection_measure(
            store,
            sentence,
            log,
            source="synth/partition",
        )

    for pq in store.by_kind(PartitionQuantity):
        if pq.collection in known_measures or not (
            pq.is_rest or reg.word_in_category(pq.collection, "plural_object_pronoun")
        ):
            continue
        measure = _candidate_measure(pq.provenance.sentence)
        if measure is None:
            continue
        if _resolve_collection_holder(
            store, measure, pq.provenance.sentence, log, source="synth/partition-holder"
        ) is None:
            continue
        # A pronoun delays the noun check used by the explicit partitive.
        # Resolve first so an adjective cannot select its own antecedent.
        if pq.kind == "adjective" and not reg.attribute_applies_to(pq.attribute, measure):
            continue
        if pq.is_rest:
            # A raw premise fact is never retracted, so an already-resolved
            # sibling's UNRESOLVED copy (collection still the placeholder)
            # lives on in the store forever alongside its resolved one —
            # checking "every fact has a resolved collection" would find
            # that stale copy and block forever. Identify siblings by
            # (attribute, verb, sentence) instead and ask whether EACH
            # identity has at least one resolved counterpart (collection
            # == measure), exactly the guard's own resolved-by-shape check.
            sibling_ids = {
                (sib.attribute, sib.verb, sib.provenance.sentence)
                for sib in store.by_kind(PartitionQuantity)
                if not sib.is_rest
                and sib.provenance.sentence < pq.provenance.sentence
                and _candidate_measure(sib.provenance.sentence) == measure
            }
            resolved_ids = {
                (p.attribute, p.verb, p.provenance.sentence)
                for p in store.by_kind(PartitionQuantity)
                if p.collection == measure and not p.is_rest
            }
            if not sibling_ids <= resolved_ids:
                continue
            prior_parts = [
                p for p in store.by_kind(PartitionQuantity)
                if p.collection == measure and not p.is_rest
                and p.provenance.sentence < pq.provenance.sentence
            ]
            if not prior_parts:
                # "the rest" names the EXACT COMPLEMENT of the STATED
                # subsets (the class definition itself) — with none stated,
                # committing the whole collection risks exactly the
                # confident wrong a hidden, non-partition subset (an
                # "equal men and women" algebra split, e.g.) would produce:
                # decline rather than assume "the rest" is everything.
                continue
            total = _pool_before(
                store, reg, pq.provenance.sentence, measure, log, "synth/partition"
            )
            if total is None:
                continue
            parts_expr = " ".join(
                f"{'+' if p.polarity else '-'} {p.value}" for p in prior_parts
            ) or "0"
            value = evaluate(
                f"{total} - ({parts_expr})", {}, log, source="synth/partition"
            )
            if not 0 <= value <= total:
                # an inconsistent premise (siblings sum past the collection
                # total) — same discipline as rest-of-pool: decline rather
                # than commit a nonsensical negative count.
                continue
            out.append(
                PartitionQuantity(
                    provenance=Provenance(
                        source="synth/partition", sentence=pq.provenance.sentence
                    ),
                    collection=measure, attribute=pq.attribute, value=value,
                    verb=pq.verb, polarity=pq.polarity, kind=pq.kind,
                    is_fraction=False, is_rest=False,
                )
            )
            continue
        value = pq.value
        total = _pool_before(
            store, reg, pq.provenance.sentence, measure, log, "synth/partition"
        )
        if pq.is_fraction:
            if total is None or total <= 0:
                continue
            value = evaluate(f"{pq.value} * {total}", {}, log, source="synth/partition")
        # An uncounted collection can ground a stated count, but a known
        # population bounds every subset before any downstream derivation.
        if value < 0 or (total is not None and value > total):
            continue
        out.append(
            PartitionQuantity(
                provenance=Provenance(
                    source="synth/partition", sentence=pq.provenance.sentence
                ),
                collection=measure, attribute=pq.attribute, value=value,
                verb=pq.verb, polarity=pq.polarity, kind=pq.kind,
                is_fraction=False,
            )
        )
    return out


def _base_collection_measure(measure: str) -> str:
    """Return the collection head behind an attribute-qualified key."""

    return measure.split("[", 1)[0]


def _known_collection_measures(store: FactStore) -> set[str]:
    """All explicitly counted or discourse-introduced collection heads."""

    return {
        _base_collection_measure(quantity.measure)
        for quantity in store.by_kind(Quantity)
    } | {
        context.collection for context in store.by_kind(CollectionContext)
    }


def _resolve_collection_measure(
    store: FactStore,
    sentence: int,
    log: ArithmeticLog,
    *,
    source: str,
    declared: str | None = None,
) -> str | None:
    """Resolve one prior collection without inventing a cardinality.

    Existing quantity anchors retain their historical role. A
    :class:`CollectionContext` adds only a measure candidate, allowing a
    plural anaphor to resolve after prose such as ``a pantry with marbles``
    even though the total is not known yet. Zero or several candidates still
    decline through the same discourse-deixis boundary.
    """

    known = _known_collection_measures(store)
    if declared in known:
        return declared
    candidates = {
        _base_collection_measure(quantity.measure)
        for quantity in store.by_kind(Quantity)
        if quantity.provenance.sentence < sentence
        and quantity.provenance.source != "synth/partition-membership"
    } | {
        context.collection
        for context in store.by_kind(CollectionContext)
        if context.provenance.sentence < sentence
    }
    winner = deixis.resolve(
        [
            deixis.Referent(dimension=deixis.DISCOURSE, key=measure)
            for measure in sorted(candidates)
        ],
        deixis.Origo(sentence=sentence),
        deixis.constant,
        dimension=deixis.DISCOURSE,
        journal=log.journal,
        source=source,
    )
    return winner.key if winner is not None else None


def _unqualified_entity(entity: str, owner: str | None) -> str:
    if owner and entity.endswith(f"[{owner}]"):
        return entity[: -(len(owner) + 2)]
    return entity


def _resolve_collection_holder(
    store: FactStore,
    collection: str,
    sentence: int,
    log: ArithmeticLog,
    *,
    source: str,
) -> tuple[str, str | None] | None:
    """Resolve the unique holder/owner identity for one collection."""

    identities = {
        (
            _unqualified_entity(quantity.entity, quantity.owner),
            quantity.owner,
        )
        for quantity in store.by_kind(Quantity)
        if _base_collection_measure(quantity.measure) == collection
        and quantity.provenance.sentence <= sentence
    } | {
        (context.holder, context.holder_owner)
        for context in store.by_kind(CollectionContext)
        if context.collection == collection
        and context.provenance.sentence < sentence
    }
    keyed = {
        f"{holder}\N{UNIT SEPARATOR}{owner or ''}": (holder, owner)
        for holder, owner in identities
    }
    winner = deixis.resolve(
        [
            deixis.Referent(dimension=deixis.PERSON, key=key)
            for key in sorted(keyed)
        ],
        deixis.Origo(sentence=sentence),
        deixis.constant,
        dimension=deixis.PERSON,
        journal=log.journal,
        source=source,
    )
    return keyed[winner.key] if winner is not None else None


def _partition_aggregate_share_synth(
    store: FactStore, reg: Registry, log: ArithmeticLog
) -> list[Fact]:
    """Materialize ``target = fraction * (named sibling A + sibling B)``."""

    out: list[Fact] = []
    for share in store.by_kind(PartitionAggregateShare):
        attributes = {
            share.attribute,
            share.first_attribute,
            share.second_attribute,
        }
        if len(attributes) != 3:
            continue
        collection = _resolve_collection_measure(
            store,
            share.provenance.sentence,
            log,
            source="synth/partition-aggregate-share",
            declared=share.collection,
        )
        if collection is None:
            continue
        by_attribute: dict[str, list[PartitionQuantity]] = {}
        for partition in store.by_kind(PartitionQuantity):
            if (
                partition.collection != collection
                or partition.provenance.sentence >= share.provenance.sentence
                or partition.is_fraction
                or partition.is_rest
                or not partition.polarity
            ):
                continue
            by_attribute.setdefault(partition.attribute, []).append(partition)
        first = by_attribute.get(share.first_attribute, [])
        second = by_attribute.get(share.second_attribute, [])
        if len(first) != 1 or len(second) != 1:
            continue
        value = evaluate(
            "fraction * (first + second)",
            {
                "fraction": share.fraction,
                "first": first[0].value,
                "second": second[0].value,
            },
            log,
            source="synth/partition-aggregate-share",
        )
        if value < 0:
            continue
        out.append(
            PartitionQuantity(
                provenance=Provenance(
                    source="synth/partition-aggregate-share",
                    sentence=share.provenance.sentence,
                ),
                collection=collection,
                attribute=share.attribute,
                value=value,
                verb=share.verb,
            )
        )
    return out


def _partition_attribute_quantity_synth(
    store: FactStore, reg: Registry, log: ArithmeticLog
) -> list[Fact]:
    """Project contextual adjective partitions into qualified quantities.

    A counted collection already has a whole-measure quantity, so projecting
    each of its partitions beside that total would manufacture competing
    part/whole quantities.  This bridge is intentionally limited to the
    explicitly uncounted collections introduced by ``CollectionContext``.
    """

    out: list[Fact] = []
    known_collections = _known_collection_measures(store)
    contextual_collections = {
        context.collection for context in store.by_kind(CollectionContext)
    }
    collections_with_explicit_totals = {
        quantity.measure
        for quantity in store.by_kind(Quantity)
        if "[" not in quantity.measure and quantity.measure_qualifier is None
    }
    for partition in store.by_kind(PartitionQuantity):
        if (
            partition.kind != "adjective"
            or partition.is_fraction
            or partition.is_rest
            or not partition.polarity
            or partition.collection not in known_collections
            or partition.collection not in contextual_collections
            or partition.collection in collections_with_explicit_totals
            or not reg.word_in_category(partition.attribute, "adjective")
        ):
            continue
        identity = _resolve_collection_holder(
            store,
            partition.collection,
            partition.provenance.sentence,
            log,
            source="synth/partition-attribute-quantity",
        )
        if identity is None:
            continue
        holder, owner = identity
        out.append(
            Quantity(
                provenance=Provenance(
                    source="synth/partition-attribute-quantity",
                    sentence=partition.provenance.sentence,
                ),
                entity=holder,
                owner=owner,
                measure=partition.collection,
                measure_qualifier=partition.attribute,
                value=partition.value,
                verb="have",
            )
        )
    return out


def _resolve_sequential_population(
    store: FactStore,
    reg: Registry,
    sentence: int,
    log: ArithmeticLog,
    source: str,
) -> tuple[str, float] | None:
    """Resolve one earlier collection measure, holder, and finite total."""
    prior = [
        quantity
        for quantity in store.by_kind(Quantity)
        if quantity.provenance.sentence < sentence
        and quantity.provenance.source != "synth/partition-membership"
    ]
    winner = deixis.resolve(
        [
            deixis.Referent(dimension=deixis.DISCOURSE, key=measure)
            for measure in sorted({quantity.measure for quantity in prior})
        ],
        deixis.Origo(sentence=sentence),
        deixis.constant,
        dimension=deixis.DISCOURSE,
        journal=log.journal,
        source=source,
    )
    if winner is None:
        return None
    measure = winner.key
    holders = {
        quantity.entity_ref for quantity in prior if quantity.measure == measure
    }
    if len(holders) != 1 or any(not holder or not holder.resolved for holder in holders):
        return None
    total = _pool_before(store, reg, sentence, measure, log, source)
    if total is None or total <= 0:
        return None
    return measure, total


def _sequential_partition_complement_synth(
    store: FactStore, reg: Registry, log: ArithmeticLog
) -> list[Fact]:
    """Resolve adjacent first-share/rest sentences as a two-way split."""
    from ..model import (
        PartitionQuantity,
        SequentialPartitionInitialShare,
        SequentialPartitionRemainder,
    )

    out: list[Fact] = []
    initial_shares = store.by_kind(SequentialPartitionInitialShare)
    for remainder in store.by_kind(SequentialPartitionRemainder):
        candidates = [
            initial
            for initial in initial_shares
            if initial.provenance.sentence == remainder.provenance.sentence - 1
            and initial.verb == remainder.verb
            and initial.first_attribute != remainder.rest_attribute
        ]
        if len(candidates) != 1:
            continue
        initial = candidates[0]
        if not 0.0 <= initial.first_fraction <= 1.0:
            continue
        resolved = _resolve_sequential_population(
            store,
            reg,
            remainder.provenance.sentence,
            log,
            "synth/sequential-partition-complement",
        )
        if resolved is None:
            continue
        measure, total = resolved
        if reg.word_in_category(measure, "population_member") and not whole_partition(
            total, initial.first_fraction
        ):
            continue
        first = evaluate(
            "first_fraction * total",
            {"first_fraction": initial.first_fraction, "total": total},
            log,
            source="synth/sequential-partition-complement",
        )
        rest = evaluate(
            "total - first",
            {"total": total, "first": first},
            log,
            source="synth/sequential-partition-complement",
        )
        for attribute, value in (
            (initial.first_attribute, first),
            (remainder.rest_attribute, rest),
        ):
            out.append(
                PartitionQuantity(
                    provenance=Provenance(
                        source="synth/sequential-partition-complement",
                        sentence=remainder.provenance.sentence,
                        assumption=(
                            initial.provenance.assumption
                            or remainder.provenance.assumption
                        ),
                    ),
                    collection=measure,
                    attribute=attribute,
                    value=value,
                    verb=initial.verb,
                )
            )
    return out


def _sequential_partition_prefix_join_synth(
    store: FactStore, reg: Registry, log: ArithmeticLog
) -> list[Fact]:
    """Join adjacent first-share and remaining-share sentences."""
    from ..model import (
        SequentialPartitionInitialShare,
        SequentialPartitionPrefix,
        SequentialPartitionRemainingShare,
    )

    out: list[Fact] = []
    initial_shares = store.by_kind(SequentialPartitionInitialShare)
    for remaining_share in store.by_kind(SequentialPartitionRemainingShare):
        candidates = [
            initial
            for initial in initial_shares
            if initial.provenance.sentence
            == remaining_share.provenance.sentence - 1
            and initial.verb == remaining_share.verb
            and initial.first_attribute != remaining_share.second_attribute
        ]
        if len(candidates) != 1:
            continue
        initial = candidates[0]
        out.append(
            SequentialPartitionPrefix(
                provenance=Provenance(
                    source="synth/sequential-partition-prefix-join",
                    sentence=remaining_share.provenance.sentence,
                    assumption=(
                        initial.provenance.assumption
                        or remaining_share.provenance.assumption
                    ),
                ),
                first_attribute=initial.first_attribute,
                first_fraction=initial.first_fraction,
                second_attribute=remaining_share.second_attribute,
                second_fraction=remaining_share.second_fraction,
                verb=initial.verb,
            )
        )
    return out


def _sequential_partition_join_synth(
    store: FactStore, reg: Registry, log: ArithmeticLog
) -> list[Fact]:
    """Join an allocation prefix to its immediately following rest clause.

    ``The rest`` is discourse-dependent, but this construction has a precise
    local antecedent: the two staged percentages in the previous sentence.
    Requiring exactly one compatible prefix in that sentence prevents an old
    or competing allocation from being selected by recency guesswork.
    """
    from ..model import (
        SequentialPartition,
        SequentialPartitionPrefix,
        SequentialPartitionRemainder,
    )

    out: list[Fact] = []
    prefixes = store.by_kind(SequentialPartitionPrefix)
    for remainder in store.by_kind(SequentialPartitionRemainder):
        candidates = [
            prefix
            for prefix in prefixes
            if prefix.provenance.sentence == remainder.provenance.sentence - 1
            and prefix.verb == remainder.verb
            and remainder.rest_attribute
            not in {prefix.first_attribute, prefix.second_attribute}
        ]
        if len(candidates) != 1:
            continue
        prefix = candidates[0]
        out.append(
            SequentialPartition(
                provenance=Provenance(
                    source="synth/sequential-partition-join",
                    sentence=remainder.provenance.sentence,
                    assumption=(
                        prefix.provenance.assumption
                        or remainder.provenance.assumption
                    ),
                ),
                first_attribute=prefix.first_attribute,
                first_fraction=prefix.first_fraction,
                second_attribute=prefix.second_attribute,
                second_fraction=prefix.second_fraction,
                rest_attribute=remainder.rest_attribute,
                verb=prefix.verb,
            )
        )
    return out


def _sequential_partition_synth(
    store: FactStore, reg: Registry, log: ArithmeticLog
) -> list[Fact]:
    """Resolve a complete staged allocation against one prior collection.

    The allocation sentence omits its collection because the preceding
    discourse already stated it. Exactly one prior measure and one holder are
    required; any competing quantity leaves the allocation unresolved. The
    second fraction is sized against the remainder after the first, and the
    third partition receives the exact residual.
    """
    from ..model import PartitionQuantity, SequentialPartition

    out: list[Fact] = []
    for allocation in store.by_kind(SequentialPartition):
        if not (
            0.0 <= allocation.first_fraction <= 1.0
            and 0.0 <= allocation.second_fraction <= 1.0
        ):
            continue
        resolved = _resolve_sequential_population(
            store,
            reg,
            allocation.provenance.sentence,
            log,
            "synth/sequential-partition",
        )
        if resolved is None:
            continue
        measure, total = resolved
        if reg.word_in_category(measure, "population_member") and not whole_partition(
            total, allocation.first_fraction, allocation.second_fraction
        ):
            continue
        first = evaluate(
            "first_fraction * total",
            {
                "first_fraction": allocation.first_fraction,
                "total": total,
            },
            log,
            source="synth/sequential-partition",
        )
        second = evaluate(
            "second_fraction * (total - first)",
            {
                "second_fraction": allocation.second_fraction,
                "total": total,
                "first": first,
            },
            log,
            source="synth/sequential-partition",
        )
        rest = evaluate(
            "total - first - second",
            {"total": total, "first": first, "second": second},
            log,
            source="synth/sequential-partition",
        )
        if rest < 0:
            continue
        for attribute, value in (
            (allocation.first_attribute, first),
            (allocation.second_attribute, second),
            (allocation.rest_attribute, rest),
        ):
            out.append(
                PartitionQuantity(
                    provenance=Provenance(
                        source="synth/sequential-partition",
                        sentence=allocation.provenance.sentence,
                    ),
                    collection=measure,
                    attribute=attribute,
                    value=value,
                    verb=allocation.verb,
                )
            )
    return out


def _partition_membership_synth(
    store: FactStore, reg: Registry, log: ArithmeticLog
) -> list[Fact]:
    """'8 of THEM are dogs' — once a MEMBERSHIP-kind partition's collection
    pronoun resolves (see `_partition_synth`), its `attribute` names a count
    of a plural common noun, not a modifier. Synthesize a Quantity for that
    noun so the general entity-less "how many NOUN are there" ask answers
    it, with no bespoke consumer. Fires only when the resolved collection's
    measure has EXACTLY one holding entity — an ambiguous holder (e.g. two
    entities both stated to have the collection) declines downstream
    exactly like partition-complement's whole-total check, never guesses.

    A collection counts as "resolved" either via synth/partition (the
    pronoun path) OR because the premise named the collection noun
    directly (the definite-NP partition surface, "8 of the animals are
    dogs"): both cases end with `collection` equal to a real known
    measure, so the gate checks that structural fact rather than the
    provenance tag, extending to the new surface without a per-rule
    special case."""
    from ..model import PartitionQuantity

    out: list[Fact] = []
    known_measures = {q.measure for q in store.by_kind(Quantity)}
    for p in store.by_kind(PartitionQuantity):
        if p.kind != "membership" or p.collection not in known_measures:
            continue
        # The only saturate site whose candidates are HOLDERS — a PERSON-shaped question
        # ("who holds the collection?"), with a REFERENTIAL origo (the collection
        # measure). Typing it PERSON is not cosmetic: it is what stops a measure
        # referent ever competing to be a holder.
        winner = deixis.resolve(
            [
                deixis.Referent(dimension=deixis.PERSON, key=e)
                for e in sorted({
                    q.entity for q in store.by_kind(Quantity)
                    if q.measure == p.collection
                })
            ],
            deixis.Origo(sentence=p.provenance.sentence),
            deixis.constant,
            dimension=deixis.PERSON,
            journal=log.journal,
            source="synth/partition-membership",
        )
        if winner is None:
            continue
        holder = winner.key
        # Explicit noun partitives do not go through pronoun resolution.
        # Do not promote an impossible subset to a standalone holding.
        total = _pool_before(
            store, reg, p.provenance.sentence, p.collection, log, "synth/partition-membership"
        )
        if p.value < 0 or (total is not None and p.value > total):
            continue
        out.append(
            Quantity(
                provenance=Provenance(
                    source="synth/partition-membership", sentence=p.provenance.sentence
                ),
                entity=holder, measure=p.attribute, value=p.value, verb="have",
            )
        )
    return out


def _complement_word(reg: Registry, word: str) -> str | None:
    """The pack-declared COMPLEMENT of a word ('girl' for 'boy'), mining
    candidate complement-labeled-subsets: two singleton categories linked
    by `antonym:` (packs/core-english/categories/core.yaml's structure,
    packs/difg-mined/categories/semantic.yaml's members) — the SAME
    antonym mechanism polarity pairs use (acquire/lose), reused here
    purely structurally (no `polarity` declared for this pair). A category
    with anything other than exactly one member on the antonym side is
    not a clean word-to-word pairing — decline (None) rather than guess
    which member is the intended complement."""
    for cat in reg.word_categories.get(word, ()):
        anto = reg.category_antonyms.get(cat)
        if anto is None:
            continue
        members = reg.category_members.get(anto, ())
        if len(members) == 1:
            return members[0]
    return None


def _partition_complement_synth(store: FactStore, reg: Registry, log: ArithmeticLog) -> list[Fact]:
    """Complement-labeled subset asks (mining candidate
    complement-labeled-subsets): "This bookshop has 40 books. 25% of them
    are graphic novels. How many are NOT graphic novels?" already answers
    via the `partition-complement` consumer's NEGATION path — but "How
    many TEXTBOOKS are in the bookshop?" (naming the complement by its OWN
    label, never by negating the stated one) has no fact to read, because
    the stated MEMBERSHIP partition only ever names the ONE subset it
    counts. This plugin closes that gap by EMITTING the missing measure
    directly, once a MEMBERSHIP partition ('boy') resolves its collection
    to a real measure with EXACTLY one holder and the asked label ('girl')
    is the PACK-DECLARED complement of the stated one (`_complement_word`
    above) — never an arbitrary unstated sibling noun, which increment
    16's own exhaustive-enumeration refusal still applies to. The declared
    pair is what makes exhaustiveness sound (a complementary pair
    partitions its collection BY DEFINITION), licensed by DATA instead of
    guessed.

    Declines (never fires) whenever: the partition is fractional/rest-
    kind/negative-polarity (only a plain stated MEMBERSHIP cardinal
    anchors a complement — those forms resolve to one here in a LATER
    round, same fixpoint discipline every other synth plugin uses); more
    than ONE membership partition is stated over the same collection (a
    3-way split is not a complement — a second stated subset makes the
    'exhaustive pair' assumption unsound); the collection's total has
    anything other than exactly one holder (never guess which entity the
    complement belongs to); the collection's own total is unresolvable as
    of the partition's sentence; the resulting count would be negative
    (an inconsistent premise); or the complement measure ALREADY has a
    Quantity of its own (never overwrite or double-emit — decline-safe by
    construction, mirrors every other synth plugin's `known_measures`
    guard)."""
    from ..model import PartitionQuantity

    out: list[Fact] = []
    known_measures = {q.measure for q in store.by_kind(Quantity)}
    for p in store.by_kind(PartitionQuantity):
        if (
            p.kind != "membership" or p.is_fraction or p.is_rest
            or not p.polarity or p.collection not in known_measures
        ):
            continue
        complement = _complement_word(reg, p.attribute)
        if complement is None or complement in known_measures:
            continue
        siblings = [
            s for s in store.by_kind(PartitionQuantity)
            if s.collection == p.collection and s.kind == "membership"
            and not s.is_fraction and not s.is_rest
        ]
        if len(siblings) != 1:
            continue  # more than one stated subset — not a clean complement
        holders = {q.entity for q in store.by_kind(Quantity) if q.measure == p.collection}
        if len(holders) != 1:
            continue
        (holder,) = holders
        total = _pool_before(
            store, reg, p.provenance.sentence, p.collection, log,
            "synth/partition-complement",
        )
        if total is None:
            continue
        value = evaluate(
            f"{total} - {p.value}", {}, log, source="synth/partition-complement"
        )
        if value < 0:
            continue  # an inconsistent premise — never commit a negative count
        out.append(
            Quantity(
                provenance=Provenance(
                    source="synth/partition-complement", sentence=p.provenance.sentence
                ),
                entity=holder, measure=complement, value=value, verb="have",
            )
        )
    return out


def _ratio_split_synth(store: FactStore, reg: Registry, log: ArithmeticLog) -> list[Fact]:
    """Resolves RatioQuantity facts (mining candidate ratio-split-
    premises): the collection anchor is the UNIQUE Quantity measure known
    as of the ratio fact's own sentence — INCLUSIVE of that same sentence
    (see RatioQuantity's own docstring, model.py, for why this differs
    from `_pool_before`'s strictly-prior convention; `_pool_before`/
    `_partition_synth` stay byte-for-byte untouched by this candidate).

    Two exclusions from the candidate set, both decline-safety, never a
    guess: (a) every measure this very synthesizer has already derived,
    so a SECOND, independent ratio statement later in the same document
    never treats the FIRST one's derived labels as a candidate
    collection (mirrors `_partition_synth`'s own exclusion of its
    `synth/partition-membership` derivations); (b) every label named by
    ANY RatioQuantity in the document — a ratio's own part is a SHARE,
    never the whole, so "There are 30 boys. The ratio of boys to girls is
    3:2." must not treat the already-known 'boy' count as the collection
    total and back out a wrong 'girl' share from it. Declining that shape
    is deliberate; it needs a different anchor (the part's own ratio
    number, not a collection total) that this candidate does not build.

    Fires only once the resolved collection measure has EXACTLY one
    holder (mirrors `_partition_membership_synth`'s own guard) and the
    label itself has no Quantity of its own yet (never overwrite or
    double-emit)."""
    from ..model import RatioQuantity

    out: list[Fact] = []
    known_measures = {q.measure for q in store.by_kind(Quantity)}
    ratio_attributes = {rq.attribute for rq in store.by_kind(RatioQuantity)}
    derived = {
        q.measure for q in store.by_kind(Quantity)
        if q.provenance.source == "synth/ratio-split"
    }
    for rq in store.by_kind(RatioQuantity):
        if rq.attribute in known_measures:
            continue  # already has its own Quantity — never overwrite
        candidates = {
            q.measure for q in store.by_kind(Quantity)
            if q.provenance.sentence <= rq.provenance.sentence
            and q.measure not in derived
            and q.measure not in ratio_attributes
        }
        if len(candidates) != 1:
            continue
        (measure,) = candidates
        holders = {q.entity for q in store.by_kind(Quantity) if q.measure == measure}
        if len(holders) != 1:
            continue
        (holder,) = holders
        total = _entity_total(store, reg, holder, measure, log)
        if total is None or total <= 0:
            continue
        value = evaluate(f"{rq.fraction} * {total}", {}, log, source="synth/ratio-split")
        out.append(
            Quantity(
                provenance=Provenance(
                    source="synth/ratio-split", sentence=rq.provenance.sentence
                ),
                entity=holder, measure=rq.attribute, value=value, verb="have",
            )
        )
    return out
