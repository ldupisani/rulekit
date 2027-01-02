"""The fact store: dedupe, agreement, subsumption, and collision.

There is no mode in which two rules disagreeing about the same fact is
resolved by ordering: agreement dedupes, strict subsumption lets the more
specific rule win silently, and anything else quarantines BOTH facts,
declines the item, and records a Collision with both provenances.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from ..data.registry import Registry
from .evidence_contract import _active
from .elapsed_time import resolve_elapsed_anchor
from .model import (
    Atom, BatchEvidence, EventTime, Fact, Generic, GroupTotal, Predication, Price, Provenance, Quantity, VerbalRelation,
)
from .models.core import VerbalPredicate
from .patterns import RuleMatchResult, subsumes
from .reference_identity import ReferenceIdentity


@dataclass
class Collision:
    key: tuple
    a_source: str
    b_source: str
    a_value: object
    b_value: object


@dataclass(frozen=True)
class AgreementAmbiguity:
    """Two independently attributed derivations collapsed to one fact.

    This is diagnostic evidence only.  The store keeps its first fact and
    preserves the long-standing same-key/same-value dedupe behaviour; a later
    corpus report decides whether either derivation needs a semantic change.
    """

    key: tuple
    value: object
    retained: Provenance
    deduped: Provenance

    def to_trace_event(self) -> dict:
        return {
            "kind": "agreement-ambiguity",
            "key": list(self.key),
            "value": self.value,
            "retained": {
                "source": self.retained.source,
                "sentence": self.retained.sentence,
                "decision_seq": self.retained.decision_seq,
                "distributive": self.retained.distributive,
                **({"assumption": True} if self.retained.assumption else {}),
            },
            "deduped": {
                "source": self.deduped.source,
                "sentence": self.deduped.sentence,
                "decision_seq": self.deduped.decision_seq,
                "distributive": self.deduped.distributive,
                **({"assumption": True} if self.deduped.assumption else {}),
            },
            "reason": "separate derivations agreed on one fact; retained the first",
        }


@dataclass
class FactStore:
    facts: list[Fact] = field(default_factory=list)
    collisions: list[Collision] = field(default_factory=list)
    quarantined: list[Fact] = field(default_factory=list)
    agreement_ambiguities: list[AgreementAmbiguity] = field(default_factory=list)
    references: tuple[ReferenceIdentity, ...] = ()
    # Recomputed from actual reader bindings before item-class resolution.
    # A recorded link alone cannot certify that its clauses were eligible.
    item_reference_clauses: frozenset[Provenance] = frozenset()
    # Finite heads of prospective comparison operands. These observations
    # do not change the declared perspective or identity of a source fact.
    comparison_heads: dict[tuple[Provenance, str], str] = field(default_factory=dict, repr=False)
    # Links from this admission pass only. The original objects, including
    # the logic assertions, remain independently available to their consumers.
    batch_descriptions: list[tuple[BatchEvidence, Atom | VerbalRelation]] = field(
        default_factory=list, repr=False
    )

    # Exact per-occurrence descriptions, retained for verdicts and tracing.
    account_descriptions: list[tuple[Fact, tuple[Fact, ...]]] = field(
        default_factory=list, repr=False
    )

    def accounting_view(self) -> FactStore:
        """Collapse a second wording only while all its source facts survive."""
        if not self.account_descriptions:
            return self
        present = {id(f) for f in self.facts}
        duplicates = {
            id(description) for description, sources in self.account_descriptions
            if all(id(f) in present for f in sources)
        }
        return replace(self, facts=[f for f in self.facts if id(f) not in duplicates])

    def _compatibility_rekey(self, fact: Fact, **changes) -> Fact:
        """Carry exact surviving agreement attribution through display rekeys."""
        updated = replace(fact, **changes)
        if isinstance(fact, Quantity) and set(changes) <= {"entity", "measure"}:
            self.agreement_ambiguities = [
                replace(agreement, key=updated.key())
                if (agreement.key == fact.key()
                    and agreement.value == fact.value_part()
                    and agreement.retained == fact.provenance)
                else agreement
                for agreement in self.agreement_ambiguities
            ]
        return updated

    def _record_agreement(self, existing: Fact, fact: Fact) -> None:
        """Keep one event per provenance pair, even across saturation rounds."""
        if existing.provenance == fact.provenance:
            return
        event = AgreementAmbiguity(
            key=fact.key(),
            value=fact.value_part(),
            retained=existing.provenance,
            deduped=fact.provenance,
        )
        if event not in self.agreement_ambiguities:
            self.agreement_ambiguities.append(event)

    def admit(self, fact: Fact) -> bool:
        """Admit one fact. Same key + same value dedupes; same key +
        different value is a conflict → both quarantined — UNLESS both
        sides are Quantity facts carrying two DIFFERENT possessive owners
        of the same bare-lemma entity ("Kennedy's house" vs "Benedict's
        house", both fold to entity='house'): that is not a genuine
        disagreement, it is two distinct entities the bare lemma alone
        can't tell apart, so both re-key to entity[owner] and are admitted
        as separate facts instead. The owner split precedes agreement
        deduplication, so equal values from different owners also remain two
        facts. Later owned siblings enter the same qualified keyspace
        directly; a lone possessive noun keeps its bare identity untouched
        (cross-mention folding like "Tom's dog ... the dog ..." is
        unaffected). The same re-key applies, independently, when the
        two sides instead carry two DIFFERENT attributive-modifier
        qualifiers of the same bare-lemma entity ("coconut tree" vs
        "mango tree", both fold to entity='tree') — increment 34's mirror
        of the owner mechanism, gated on `qualifier` instead of `owner`.

        A THIRD, independent mirror (mining candidate qualified-measure-
        keys) applies the same discipline to the MEASURE key instead of
        the entity key: "12 white marbles" vs "6 blue marbles" both fold
        to measure='marble', and two differently-qualified Price facts
        ("a red shirt for $32" vs "3 blue shirts at $27 each") both fold
        to item='shirt'. When both sides carry a non-null
        `measure_qualifier` (Quantity) or `qualifier` (Price) and they
        DIFFER, re-key `measure`/`item` to `bare[qualifier]` and admit
        both instead of quarantining. Quantity measure qualifiers split
        before agreement deduplication, including equal-valued subtypes.
        A null-vs-non-null pairing (the
        collection total vs. one named subset, e.g. "20 marbles" then "12
        white marbles") is NOT a naming collision — it is a genuine
        part/whole relation and must keep declining, exactly like the
        owner/entity-qualifier mechanisms above only split when BOTH
        sides are non-null.

        A FOURTH, independent mirror (mining candidate labeled-entity-
        identity) applies the same entity-key discipline as `owner`/
        `qualifier` to a trailing INDEX label: "Jar A has 28 marbles" vs
        "Jar B has 15 marbles" both fold to entity='jar'; when both sides
        carry a non-null `label` (Quantity) and they DIFFER, re-key
        `entity` to `bare[label]` and admit both — same shape as `owner`/
        `qualifier`, no null-vs-non-null total guard needed (an index
        label never legitimately co-occurs with an unlabeled bare sibling
        the way a measure qualifier's part/whole total does).

        That null-vs-non-null guard alone is not enough when the total
        uses a DIFFERENT verb/occurrence than its parts ("collected 65
        shells… got 13 purple, 8 pink, 18 yellow, and 12 blue shells"): the
        total's key never even collides with the parts' key, so a chain of
        3+ mutually-different-qualifier parts can pairwise-split itself
        completely clean, leaving the untouched bare total looking like an
        uncontested, independent single holding — a confident wrong (found
        on dev-holdout during development). The fix generalizes the same
        invariant across the WHOLE store rather than just the colliding
        pair: a split is refused whenever any OTHER already-admitted fact
        for the same entity/item shares the bare measure with a null
        qualifier — a bare sibling anywhere means a total is in play, so
        this falls through to the ordinary quarantine-and-decline path
        instead of laundering a genuine part/whole relation into a clean
        store.

        A FIFTH, independent mirror (mining candidate conjoined-event-
        conjuncts) disambiguates by within-sentence CONJUNCT POSITION
        instead of any naming field: "sold 3 boxes to her aunt and 4 boxes
        to her uncle" — both conjuncts share the SAME bare entity/measure
        with no owner/qualifier/measure_qualifier/label to split on at all.
        Tried LAST, after all four naming mirrors, so a genuinely qualifier-
        differentiated pair ("1 purple hat" / "4 green hats") still takes
        the measure_qualifier path unchanged (keeping its paired Price
        facts, which carry no `segment`, in lockstep). Unlike the naming
        mirrors this one renames nothing — both sides admit as-is, sharing
        one key(); every consumer already reads Quantity facts by iterating
        `store.by_kind(Quantity)` and filtering by attribute, never by a
        unique key lookup, so the existing Sigma-events fold sums the
        conjuncts unchanged. A SAME-VALUE conjunct pair ("3 rolls to
        grandma ... 3 rolls to a neighbour") reaches this mirror too
        (segment still differs, so it never hits the top-of-loop agreement
        dedupe) and so is never silently undercounted to one occurrence."""
        # THE QUALIFIED SPLIT IS PAIRWISE, SO ODD LISTS STRANDED THE LAST ONE.
        #
        # The measure-qualifier split below only fires on a KEY COLLISION, and
        # re-keying both sides REMOVES the bare key they collided on. So a
        # third qualified sibling arrives, finds nothing to collide with, and
        # is stored BARE — a silently dropped qualifier, not a decline:
        #
        #   "15 brown bears, 24 white bears and 27 black bears"
        #     brown -> stored bare 'bear'
        #     white -> COLLIDES -> both re-keyed to bear[brown], bear[white]
        #     black -> no bare 'bear' left -> stored as bare 'bear'   <-- bug
        #
        # Confirmed by prediction before it was fixed: the defect is PARITY,
        # so n=3 and n=5 stranded the last conjunct while n=4 and n=6 were
        # clean (the 4th collides with the stranded 3rd and rescues it).
        #
        # The cure is to make the qualified keying ORDER-INDEPENDENT rather
        # than to add another pairwise case: if this measure already has a
        # qualified sibling on this entity, this fact belongs in that same
        # keyspace. The `no bare sibling` condition is copied verbatim from
        # the split below — a stated unqualified holding IS the whole, and
        # splitting alongside it would misread the whole as another part.
        # Ownership has the same odd-sibling problem but no part/whole
        # exception: once two owners coexist, every later owned sibling must
        # enter the owner-qualified entity keyspace directly.
        if isinstance(fact, Quantity) and fact.provenance.source.startswith("synth/"):
            # A legacy synthesizer may forward a stored compatibility key.
            # Recover the exact input reference only from one actual input
            # Quantity, never by parsing that projection or choosing a rival.
            aliases = {other.entity_ref for other in self.by_kind(Quantity)
                       if other.entity == fact.entity
                       and other.entity != other.entity_ref.head}
            if len(aliases) == 1 and fact.entity_ref.head == fact.entity:
                fact = self._compatibility_rekey(fact, entity_ref=next(iter(aliases)))
            elif len(aliases) > 1 and fact.entity_ref.head == fact.entity:
                heads = {ref.head for ref in aliases}
                fact = self._compatibility_rekey(
                    fact, entity_ref=ReferenceIdentity(
                        next(iter(heads)) if len(heads) == 1 else fact.entity,
                        resolved=False))
        if isinstance(fact, Quantity) and fact.entity_ref.described:
            siblings = [other for other in self.facts if isinstance(other, Quantity)
                        and other.entity_ref.head == fact.entity_ref.head
                        and other.entity_ref.described]
            if any(other.entity_ref != fact.entity_ref for other in siblings):
                # Actor identity precedes agreement, across all values, measures
                # and event predicates. Retain the old flat projection only for
                # display/legacy folds; the typed reference survives every copy.
                for other in siblings:
                    self.facts[self.facts.index(other)] = self._compatibility_rekey(
                        other, entity=other.entity_ref.display())
                fact = self._compatibility_rekey(fact, entity=fact.entity_ref.display())
        if (
            isinstance(fact, Quantity)
            and fact.owner
            and "[" not in str(fact.entity)
            and any(
                isinstance(other, Quantity)
                and other.owner
                and str(other.entity) == f"{fact.entity}[{other.owner}]"
                for other in self.facts
            )
        ):
            fact = self._compatibility_rekey(fact, entity=f"{fact.entity}[{fact.owner}]")
        # Measure qualifiers use the order-independent cure described above,
        # including their separate unqualified-total guard.
        if (
            isinstance(fact, Quantity)
            and fact.measure_qualifier
            and "[" not in str(fact.measure)
            and any(
                isinstance(other, Quantity)
                and other.entity == fact.entity
                and str(other.measure) == f"{fact.measure}[{other.measure_qualifier}]"
                for other in self.facts
            )
            and not any(
                isinstance(other, Quantity)
                and other.entity == fact.entity
                and other.measure == fact.measure
                and other.measure_qualifier is None
                for other in self.facts
            )
        ):
            fact = self._compatibility_rekey(fact, measure=f"{fact.measure}[{fact.measure_qualifier}]")
        practice = isinstance(fact, Atom) and isinstance(fact.pred, VerbalPredicate)
        for existing in self.facts:
            if existing.key() == fact.key() or (
                practice and isinstance(existing, Atom) and fact.conflicts_with_practice(existing)
            ):
                # A conjunct-segment split (mirror #5 below) must win even
                # when the two conjuncts happen to state the SAME value
                # ("3 rolls to grandma ... 3 rolls to a neighbour") — the
                # ordinary agreement-dedupe below would otherwise treat
                # them as one restated fact and the fold would UNDERCOUNT
                # (3 + 3 folding to a single 3 instead of 6). Checked here,
                # ahead of the dedupe, but the actual split still happens
                # at mirror #5 in its normal (last-resort) priority order.
                conjunct_split = (
                    isinstance(existing, Quantity)
                    and isinstance(fact, Quantity)
                    and (existing.segment is not None or fact.segment is not None)
                    and (existing.segment or 0) != (fact.segment or 0)
                )
                owner_split = (
                    isinstance(existing, Quantity)
                    and isinstance(fact, Quantity)
                    and bool(existing.owner)
                    and bool(fact.owner)
                    and existing.owner != fact.owner
                )
                # Equal amounts do not make explicitly different item types
                # the same holding. Use the same part/whole boundary as the
                # ordinary qualifier split, before agreement can erase one.
                measure_split = (
                    isinstance(existing, Quantity)
                    and isinstance(fact, Quantity)
                    and bool(existing.measure_qualifier)
                    and bool(fact.measure_qualifier)
                    and existing.measure_qualifier != fact.measure_qualifier
                    and not any(
                        isinstance(other, Quantity)
                        and other.entity == fact.entity
                        and other.measure == fact.measure
                        and other.measure_qualifier is None
                        for other in self.facts
                    )
                )
                if (
                    existing.value_part() == fact.value_part()
                    and not conjunct_split
                    and not owner_split
                    and not measure_split
                ):
                    self._record_agreement(existing, fact)
                    if (
                        isinstance(existing, Predication)
                        and isinstance(fact, Predication)
                        and fact.dobj_unquantified
                        and not existing.dobj_unquantified
                    ):
                        # Agreement about the predicate cannot erase newly
                        # stated uncertainty about its object's amount.
                        self.facts[self.facts.index(existing)] = self._compatibility_rekey(
                            existing, dobj_unquantified=True
                        )
                    return True  # agreement: dedupe
                if (
                    isinstance(existing, Quantity)
                    and isinstance(fact, Quantity)
                    and existing.owner
                    and fact.owner
                    and existing.owner != fact.owner
                ):
                    self.facts.remove(existing)
                    self.facts.append(
                        self._compatibility_rekey(existing, entity=f"{existing.entity}[{existing.owner}]")
                    )
                    self.facts.append(self._compatibility_rekey(fact, entity=f"{fact.entity}[{fact.owner}]"))
                    return True
                if (
                    isinstance(existing, Quantity)
                    and isinstance(fact, Quantity)
                    and existing.qualifier
                    and fact.qualifier
                    and existing.qualifier != fact.qualifier
                ):
                    self.facts.remove(existing)
                    self.facts.append(
                        self._compatibility_rekey(existing, entity=f"{existing.entity}[{existing.qualifier}]")
                    )
                    self.facts.append(
                        self._compatibility_rekey(fact, entity=f"{fact.entity}[{fact.qualifier}]")
                    )
                    return True
                if measure_split:
                    self.facts.remove(existing)
                    self.facts.append(
                        self._compatibility_rekey(
                            existing,
                            measure=f"{existing.measure}[{existing.measure_qualifier}]",
                        )
                    )
                    self.facts.append(
                        self._compatibility_rekey(fact, measure=f"{fact.measure}[{fact.measure_qualifier}]")
                    )
                    return True
                if (
                    isinstance(existing, Quantity)
                    and isinstance(fact, Quantity)
                    and existing.label
                    and fact.label
                    and existing.label != fact.label
                ):
                    self.facts.remove(existing)
                    self.facts.append(
                        self._compatibility_rekey(existing, entity=f"{existing.entity}[{existing.label}]")
                    )
                    self.facts.append(self._compatibility_rekey(fact, entity=f"{fact.entity}[{fact.label}]"))
                    return True
                if (
                    isinstance(existing, Quantity)
                    and isinstance(fact, Quantity)
                    and (existing.segment is not None or fact.segment is not None)
                    and (existing.segment or 0) != (fact.segment or 0)
                ):
                    # A FIFTH, independent mirror (mining candidate
                    # conjoined-event-conjuncts) — the within-sentence
                    # CONJUNCT position, tried only once none of the four
                    # mirrors above already explained the collision (so a
                    # genuinely qualifier/owner/label-differentiated pair
                    # still re-keys exactly as before, keeping its paired
                    # Price facts — which carry no `segment` — in
                    # lockstep). "sold 3 boxes to her aunt and 4 boxes to
                    # her uncle" folds both conjuncts to the SAME bare
                    # entity/measure with no other distinguishing field at
                    # all; unlike the other four mirrors this one needs no
                    # rename — downstream fold consumers iterate
                    # `store.by_kind(Quantity)` and filter by attribute, not
                    # by a unique key lookup — so both facts admit as-is,
                    # sharing one key(), and the existing Sigma-events fold
                    # sums them unchanged. A SAME-VALUE conjunct pair ("3
                    # rolls to grandma ... 3 rolls to a neighbour") takes
                    # this same path (segment still differs) instead of the
                    # top-of-loop agreement dedupe, so it is never silently
                    # undercounted to one occurrence.
                    #
                    # `None` normalizes to 0 in the comparison because the
                    # FIRST/head conjunct's own fact is emitted before its
                    # siblings are even walked (learn.py's pre-existing
                    # first-item emission site) and deliberately keeps
                    # `segment=None` rather than being retrofitted to 0 —
                    # every fact predating this field stays byte-identical.
                    # A head/first-conjunct pair (None vs 1) must still
                    # split here, so the `or 0` reads a bare None as segment
                    # position zero for this comparison only; requiring at
                    # least one side non-None keeps two ordinary unrelated
                    # facts (segment None on both sides, the overwhelming
                    # common case) falling through to quarantine exactly as
                    # before this mirror existed.
                    self.facts.append(fact)
                    return True
                if (
                    isinstance(existing, Price)
                    and isinstance(fact, Price)
                    and existing.qualifier
                    and fact.qualifier
                    and existing.qualifier != fact.qualifier
                    and not any(
                        isinstance(other, Price)
                        and other.item == fact.item
                        and other.qualifier is None
                        for other in self.facts
                    )
                ):
                    self.facts.remove(existing)
                    self.facts.append(
                        self._compatibility_rekey(existing, item=f"{existing.item}[{existing.qualifier}]")
                    )
                    self.facts.append(
                        self._compatibility_rekey(fact, item=f"{fact.item}[{fact.qualifier}]")
                    )
                    return True
                self.collisions.append(
                    Collision(
                        key=fact.key(),
                        a_source=existing.provenance.source,
                        b_source=fact.provenance.source,
                        a_value=existing.value_part(),
                        b_value=fact.value_part(),
                    )
                )
                self.facts.remove(existing)
                self.quarantined.extend([existing, fact])
                return False
        self.facts.append(fact)
        return True

    def _link_batch_descriptions(self, survivors: list[RuleMatchResult]) -> None:
        """Recognize a positive phrase reading of the very same batch clause.

        Sentence or actor equality alone cannot discharge a separate event.
        Require a single structured source and a wider span whose only extra
        units are incidental articles or punctuation. Neither reading may
        introduce a separate role, condition or alternative speaker.
        """
        for hit in survivors:
            if len(hit.facts) != 1:
                continue
            description = hit.facts[0]
            if not isinstance(description, (Atom, VerbalRelation)):
                continue
            if (not description.polarity or description.role or description.provenance.assumption
                    or description.provenance.modal):
                continue
            if isinstance(description, Atom):
                if description.site or description.area or description.site_relation:
                    continue
            elif description.prep or description.event:
                continue
            footprint = set(hit.match.consumed)
            incidental = hit.match.incidental_units()
            if not incidental:
                continue
            candidates = []
            for other in survivors:
                if len(other.facts) != 1 or not isinstance(other.facts[0], BatchEvidence):
                    continue
                row = other.facts[0]
                # A flat logic name cannot stand in for a different owner,
                # qualification or unresolved participant with the same head.
                if (not row.entity or row.entity_ref != ReferenceIdentity(description.entity)
                        or row.provenance.sentence != description.provenance.sentence
                        or row.provenance.assumption or row.provenance.modal
                        or (row.provenance.temporal_perspective and description.provenance.temporal_perspective
                            and row.provenance.temporal_perspective != description.provenance.temporal_perspective)
                        or other.match.specificity <= hit.match.specificity):
                    continue
                units = set(other.match.consumed)
                if units < footprint and footprint - units <= incidental:
                    candidates.append(row)
            if len(candidates) == 1:
                self.batch_descriptions.append((candidates[0], description))

    def _link_account_descriptions(self, survivors, reg):
        """A proposition may describe one or more explicit accounting clauses.

        Require coverage of every non-incidental unit, at this occurrence,
        by the structured readers themselves. Do not use pattern_consumed
        here: it includes the broad reading we are trying to verify.
        """
        from .model import Expenditure, MeasuredContentChange, Quantified, Relation, ServiceScope, UnresolvedClassClaim

        from .temporal import logic_perspective

        structured = [hit for hit in survivors if
                      any(isinstance(f, (BatchEvidence, Relation, ServiceScope, MeasuredContentChange, Predication, Expenditure))
                          for f in hit.facts)
                      or (not hit.facts and hit.match.rule.bindings and hit.match.rule.consumes)]
        if not structured:
            return
        for hit in survivors:
            if not hit.match.phrase_assertion() or len(hit.facts) != 1:
                continue
            desc = hit.facts[0]
            if (not isinstance(desc, (Atom, VerbalRelation, Quantified, UnresolvedClassClaim))
                    or not getattr(desc, "polarity", True) or getattr(desc, "role", "")
                    or desc.provenance.assumption or desc.provenance.modal
                    or getattr(desc, "site", "") or getattr(desc, "area", "")
                    or getattr(desc, "prep", "") or getattr(desc, "event", "")):
                continue
            footprint = set(hit.match.consumed)
            overlaps = [h for h in structured if footprint.intersection(h.match.consumed)]
            covered = {uid for h in overlaps for uid in h.match.consumed}
            if not covered or footprint - covered - hit.match.incidental_units():
                continue
            sources = tuple(f for h in overlaps for f in h.facts)
            if any(f.provenance.sentence != desc.provenance.sentence
                   or f.provenance.assumption or f.provenance.modal
                   or (f.provenance.temporal_perspective and desc.provenance.temporal_perspective
                       and logic_perspective(f.provenance.temporal_perspective, reg) != desc.provenance.temporal_perspective)
                   for f in sources):
                continue
            actors = {getattr(f, "entity", "") or getattr(f, "subject", "") for f in sources}
            actors.discard("")
            actor = getattr(desc, "entity", "")
            if actor and actors and actors != {actor}:
                # A relative clause has a different actor only if explicitly
                # attached to the object of this encounter.
                encounters = [f for f in sources if isinstance(f, Predication)
                              and f.provenance.attribution
                              and f.provenance.attribution.event_kind == "encounter"]
                if len(encounters) != 1 or encounters[0].subject != actor or actors != {actor, encounters[0].dobj}:
                    continue
            if isinstance(desc, UnresolvedClassClaim) and not any(
                isinstance(f, Atom) and f.entity in actors and f.polarity
                for other in survivors if other.match.consumed == hit.match.consumed for f in other.facts
            ):
                continue
            self.account_descriptions.append((desc, sources))

    def admit_sentence(self, results: list[RuleMatchResult], folded: list[Fact], reg: Registry) -> None:
        """Admit the rule and fold evidence for one sentence, then resolve its timing.

        Subsumption first: a match strictly subsumed by another (superset
        span, strictly higher specificity) is dropped silently — narrowing a
        category IS the conflict lever, so the narrow rule winning is the
        author's intent. Survivors' facts then admit individually, where
        same-key disagreement collides.
        """
        survivors: list[RuleMatchResult] = []
        for r in results:
            shadowed = any(
                other is not r and subsumes(other.match, r.match, reg)
                for other in results
            )
            if not shadowed:
                survivors.append(r)
        if len(survivors) > 1:
            self._link_batch_descriptions(survivors)
            self._link_account_descriptions(survivors, reg)
        # A time adjunct on a class description restricts the proposition.
        # The fold otherwise invents a dated event with the noun as actor.
        if any(f.provenance.class_reading or f.provenance.group_scope or isinstance(f, Generic)
               for result in survivors for f in result.facts):
            folded = [f for f in folded if not isinstance(f, EventTime)]
        timed_sentences = set()
        for group in [*(r.facts for r in survivors), folded]:
            for fact in group:
                # The discourse pass can still bind the matched group and
                # re-read the sentence. Until then there is no usable total.
                if isinstance(fact, GroupTotal) and fact.pending:
                    continue
                if fact.elapsed_time:
                    timed_sentences.add(fact.provenance.sentence)
                self.admit(fact)
        # Earlier predicates can come from a later rule or from the fold.
        # Resolve once both sources have passed collision and agreement checks.
        if timed_sentences:
            for i, fact in enumerate(self.facts):
                if fact.provenance.sentence in timed_sentences and fact.elapsed_time:
                    self.facts[i] = resolve_elapsed_anchor(fact, self.facts)

    def by_kind(self, kind: type) -> list[Fact]:
        if (event := _active.get()) is not None:
            from .model import BatchEvidence
            for cls in kind if isinstance(kind, tuple) else (kind,):
                if not issubclass(cls, BatchEvidence):
                    event.facts.add(cls.__name__)
        return [f for f in self.facts if isinstance(f, kind)]

    @property
    def clean(self) -> bool:
        return not self.collisions
