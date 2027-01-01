"""Quantity, relation, partition, ratio, rate, price, goal, and text-evidence fact models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..reference_identity import ReferenceIdentity, flat_reference
from .core import Fact, ItemClassReference

@dataclass(frozen=True)
class TextValue(Fact):
    """Literal text belonging to an explicitly identified attribute."""

    entity: str
    text: str
    measure: str
    owner: str | None = None
    entity_ref: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "entity"})

    def __post_init__(self):
        if self.entity_ref is None:
            object.__setattr__(self, "entity_ref", flat_reference(self.entity, self.owner))

    def key(self) -> tuple:
        return ("text_value", self.entity_ref.key(), self.measure)

    def value_part(self):
        return self.text


@dataclass(frozen=True)
class TextPrefixSplit(Fact):
    """A declared text composition anchored by an independently known prefix.

    The layout is opt-in; the default remains a bounded two-part split.
    The grammar specifies what the resulting component represents.
    """

    whole: str
    part: str
    prefix: str
    owner: str
    measure: str
    layout: str = "two-part"

    def key(self) -> tuple:
        return ("text_prefix_split", self.whole, self.part, self.owner, self.measure)

    def value_part(self):
        return (self.prefix, self.layout)


@dataclass(frozen=True)
class Quantity(Fact):
    entity: str
    measure: str  # what is counted/measured (noun lemma)
    value: float
    verb: str = "have"  # the stating verb's lemma (state vs event matters)
    time: str | None = None  # a time node's label, when timestamped
    # None for a STATE quantity (a holding — same-key disagreement is a
    # conflict); the sentence index for an EVENT (each occurrence is its own
    # fact: "finds 3 … finds 5" accumulates, never collides)
    occurrence: int | None = None
    # Legacy flat descriptor projections. Full participant identity lives in
    # entity_ref, independently of the display key or numerical value.
    owner: str | None = None
    qualifier: str | None = None
    # Item/subtype qualification is separate from participant identity. The
    # store preserves its existing part/whole and subtype-key discipline.
    measure_qualifier: str | None = None
    label: str | None = None
    # a within-sentence CONJUNCT index (mining candidate
    # conjoined-event-conjuncts): "sold 3 boxes to her aunt and 4 boxes to
    # her uncle" binds every conjunct to the SAME entity/measure/verb, and
    # `occurrence` alone (the sentence index) cannot tell them apart — the
    # second conjunct's fact collides with the first's at the identical
    # key(), even though they are two genuine, distinct events to be
    # SUMMED, not two disagreeing readings of one holding. `segment` carries
    # the conjunct's position (1, 2, 3, ... — the FIRST/only conjunct in a
    # sentence stays None). NOT part of key() or value_part() — the FIFTH
    # of FactStore.admit's collision-time mirrors (after owner/qualifier/
    # measure_qualifier/label): only consulted once a same-key VALUE
    # conflict has already happened and none of those four fields could
    # explain it (a genuinely unqualified repeated noun, "3 rolls to
    # grandma ... 3 rolls to a neighbour" — the distinguishing signal is
    # the conjunct's POSITION, never its value, so a SAME-VALUE pair
    # coexists as two facts too, instead of deduping and undercounting).
    # Ordering AFTER the other four matters: a genuinely qualifier-
    # differentiated conjunct pair ("1 purple hat" / "4 green hats") still
    # re-keys to measure[qualifier] exactly as it always did, keeping its
    # paired Price facts (which carry no `segment`) in lockstep. Left None
    # (and so never a factor) for STATE quantities: a same-key value
    # disagreement there is a genuine holding conflict, not a list of
    # distinct events, and must keep quarantining exactly as before.
    segment: int | None = None
    entity_ref: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "entity"})
    item_reference: ItemClassReference | None = field(default=None, repr=False)
    # Explicit partitive roles from the reader (e.g. packages of contents).
    # Keep them independent of legacy display-key qualification.
    measure_ref: ReferenceIdentity | None = None
    content_ref: ReferenceIdentity | None = None
    # Preserve distinct dimensions of one holder measured in the same unit.
    measurement_axis: str | None = None
    # Retain both operands of an explicit rate over a bounded interval.
    period_amount: float | None = None
    period_count: float | None = None
    period_unit: str | None = None
    activity_modifier: str | None = None
    metric: str | None = None  # explicitly named scale of a holding change
    # Committed lexical sub-sense of `measure` when disambiguated (e.g. currency vs. mass).
    measure_sub_sense: str | None = field(default=None, metadata={"sub_sense_for": "measure"})
    entity_number: str | None = None

    def __post_init__(self):
        if self.entity_ref is None:
            object.__setattr__(self, "entity_ref", flat_reference(
                self.entity, self.owner, self.label, self.qualifier))

    @property
    def is_state(self) -> bool:
        return self.occurrence is None

    def key(self) -> tuple:
        key = ("quantity", self.entity, self.measure, self.verb, self.time, self.occurrence)
        if self.provenance.scope and self.provenance.scope.site:
            key += (self.provenance.scope.key(),)
        if self.activity_modifier:
            key += ("activity", self.activity_modifier)
        if self.period_unit:
            key += ("period", self.period_unit, self.period_count)
        if self.metric:
            key += ("metric", self.metric)
        if self.measurement_axis:
            key += ("axis", self.measurement_axis)
        return key + ((self.entity_ref.key(),) if self.entity_ref.described else ())

    def value_part(self) -> Any:
        return self.value


@dataclass(frozen=True)
class Relation(Fact):
    """subject = factor * standard + offset (measure-scoped)."""

    subject: str
    standard: str
    # None only for a mining-candidate elided-measure-relations rule ("Ben
    # has twice as many as Ann" — no measure noun at all in the text): an
    # explicit UNRESOLVED sentinel, never a guess. saturate.py's
    # `_relations_synth` recovers it from the standard's own unique
    # in-play quantity before doing anything else with the relation;
    # every OTHER emitting rule always states a concrete measure, so this
    # stays `str` in practice everywhere except that one elided family.
    measure: str | None
    factor: float = 1.0
    offset: float = 0.0
    verb: str = "have"
    # the trailing index LABEL of `subject`/`standard`, when either side's
    # noun was merged from NOUN + single-capital-letter INDEX (condense.py
    # merge-label: "Jar A", "Class B") — mining candidate
    # labeled-entity-relations, the Relation-side mirror of Quantity.label
    # (increment 74). `subject`/`standard` themselves stay the bare entity
    # lemma everywhere they already worked (e.g. both sides of a "Jar A ...
    # Jar B ..." relation both read `subject='jar'`/`standard='jar'`, the
    # same as before this field existed); these two fields exist ONLY so
    # saturate.py's `_relations_synth` can (a) resolve a labeled standard
    # against the SPECIFIC labeled Quantity FactStore.admit's existing
    # label-collision re-key (facts.py) produces, instead of an arbitrary
    # same-lemma quantity, and (b) tag a derived subject Quantity with its
    # own label so a later same-lemma sibling can be told apart from it.
    # These flat projections remain in key() alongside the complete role
    # references; Quantity now also keys described participant identities.
    # Historically,
    # Relation.key() has no separate identity-collision-splitting path the
    # way Quantity/facts.py does, so two DIFFERENT labeled relations that
    # happen to share the same bare subject/standard/measure/verb (e.g. a
    # "Jar C = 2x Jar B" relation and a "Jar B = Jar A + 12" relation both
    # bare-key to subject='jar'/standard='jar') must not silently dedupe or
    # quarantine each other — including the label in the key keeps them
    # naturally distinct facts, with zero change to any existing (both
    # fields None) relation's key tuple.
    subject_label: str | None = None
    standard_label: str | None = None
    # Possessive owners of the two entity roles. Quantity already carries
    # the same owner field; these mirrors let relation saturation select the
    # exact owned standard (and tag an owned derived subject) instead of
    # collapsing `her child` and `his child` to the bare noun `child`.
    # Included in the relation key because differently-owned relations are
    # genuinely different assertions even when their bare heads coincide.
    subject_owner: str | None = None
    standard_owner: str | None = None
    # the attributive modifier of `measure`/`standard`, when the relation's
    # own ITEM or STANDARD noun was merged from ADJECTIVE+NOUN or NOUN+NOUN
    # (condense.py merge-attribute / merge-compound) — mining candidate
    # qualified-measure-keys, the Relation-side mirror of Quantity.
    # measure_qualifier (increment 70), one field over: "Sam has 16 red
    # apples. Sam has 12 more green apples than red apples" bare-folds
    # `item`/`std` to the SAME lemma 'apple' (patterns.py's qualifier-aware
    # `distinct_measure` where-predicate is what lets this rule match at
    # all instead of declining as self-referential); with no qualifier
    # carried through the Relation fact, saturate.py's same-holder subtype
    # branch had no way to (a) resolve the STANDARD side against the
    # SPECIFIC qualified sibling quantity (never an arbitrary same-lemma
    # one — the exact discipline `standard_label` already established for
    # index labels) or (b) tag the derived subject Quantity with its own
    # qualifier so a later same-key collision re-keys cleanly instead of
    # colliding null-vs-non-null (facts.py's own guard against exactly that
    # laundering). Included in `key()`, same reasoning as `subject_label`/
    # `standard_label`: two DIFFERENT qualified relations sharing a bare
    # subject/standard/measure/verb ("12 more green apples than red
    # apples" + "5 fewer blue apples than red apples") must not quarantine
    # each other as a same-key value disagreement. A direct measure-slot
    # emission retains its modifier when this field is omitted or null.
    # Explicit non-null YAML values, including empty strings, remain exact.
    measure_qualifier: str | None = field(default=None, metadata={"qualifier_for": "measure"})
    standard_qualifier: str | None = None
    # mining candidate temporal-offset-age-recut: "In N years, A will be K
    # times as old as B" states the ratio at a FUTURE (or past) point in
    # time, not today — `subject_offset`/`standard_offset` are the signed
    # year offsets (0 = today, the default every pre-existing relation
    # keeps) applied to each side's age BEFORE the factor/offset equation
    # is evaluated: age(subject)+subject_offset = factor*(age(standard)+
    # standard_offset)+offset. Purely additive like `subject_label`/
    # `standard_label` above: every relation that never sets them keeps
    # value 0.0 on both, so `_relations_synth`'s general formula (always
    # written in terms of these two fields) reduces to EXACTLY today's
    # arithmetic for every existing relation (adding/subtracting 0.0
    # changes no float result). Included in `key()`, mirroring `subject_
    # label`/`standard_label`'s own precedent: two relations for the same
    # (subject, standard, measure, verb) that state the ratio at DIFFERENT
    # time offsets are not a restatement of one fact, they are two
    # distinct facts — folding them to one key would make the second
    # either an agreement-dedupe false-positive or a spurious value
    # conflict, depending on which offset happened to be typed first.
    subject_offset: float = 0.0
    standard_offset: float = 0.0
    # Optional declarative antecedent gates for a reserved anaphoric
    # standard. A pattern rule may require the earlier Quantity's measure
    # and governing verb to belong to these registry categories before it
    # participates in anaphor resolution. A rule can also require the
    # relation's own action, with equivalent states sharing a holding key.
    # Include these gates in key() so differently scoped facts stay distinct.
    anaphor_measure_category: str | None = None
    anaphor_verb_category: str | None = None
    anaphor_same_action: bool | None = None
    subject_ref: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "subject"})
    standard_ref: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "standard"})
    # The standard of a comparison against a named group is their combined
    # amount. Keep the members for discourse without assigning anyone a share.
    standard_members: tuple[str, ...] | None = None
    # Duration explicitly modifying the repeated standard event.
    standard_span: tuple[str, float] | None = None
    # A counted offset can be more specific than the comparison's mass noun.
    offset_unit: str | None = None
    # An explicit object after a repeated predicate belongs to the standard.
    # With no such object, both participants compare the subject's item.
    standard_measure: str | None = None

    def operand_measure(self, reference):
        if self.standard_measure and reference == self.standard_ref:
            return self.standard_measure
        return self.measure

    def __post_init__(self):
        if self.subject_ref is None:
            object.__setattr__(self, "subject_ref", flat_reference(
                self.subject, self.subject_owner, self.subject_label))
        if self.standard_ref is None:
            object.__setattr__(self, "standard_ref", flat_reference(
                self.standard, self.standard_owner, self.standard_label))

    def key(self) -> tuple:
        return (
            "relation", self.subject, self.subject_label, self.subject_owner,
            self.standard, self.standard_label, self.standard_owner, self.measure,
            self.measure_qualifier, self.standard_qualifier, self.verb,
            self.subject_offset, self.standard_offset,
            self.anaphor_measure_category, self.anaphor_verb_category, self.anaphor_same_action,
            self.subject_ref.key(), self.standard_ref.key(),
        ) + (("standard_measure", self.standard_measure) if self.standard_measure else ()) + (
            (self.offset_unit,) if self.offset_unit else ()
        ) + (
            (self.standard_span,) if self.standard_span else ()
        ) + ((self.provenance.scope.key(), self.provenance.standard_scope.key())
             if self.provenance.scope else ()) + (
            (self.provenance.temporal_perspective,) if self.provenance.temporal_perspective else ()
        )

    def value_part(self) -> Any:
        return (self.factor, self.offset)


@dataclass(frozen=True)
class CollectionClaim(Fact):
    """A selector on a collection. An excluded count belongs to the complement."""

    entity: str
    verb: str
    kind: str
    measure: str = ""
    marker: str = ""
    value: float | None = None
    qualifier: str = ""
    recipient: str = ""
    credit: str = ""
    entity_ref: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "entity"})
    recipient_ref: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "recipient"})

    def key(self):
        return ("collection_claim", self.entity_ref or self.entity, self.verb, self.measure,
                self.qualifier, self.provenance.sentence, self.recipient)

    def value_part(self):
        return self.kind, self.marker, self.value


@dataclass(frozen=True)
class FractionQuantity(Fact):
    """'ate HALF of the sandwiches' — a fraction of the definite pool (the
    unique STATE quantity of the measure). Resolved to an event Quantity by
    the fraction synthesizer; UNRESOLVED ones veto any commit (a silently
    dropped 'half' is a confident-wrong factory)."""

    entity: str
    measure: str
    fraction: float
    verb: str = "have"
    occurrence: int | None = None
    time: str | None = None
    pool_qualifier: str = ""

    def key(self) -> tuple:
        return ("fraction_quantity", self.entity, self.measure, self.verb,
                self.occurrence, self.time, self.pool_qualifier)

    def value_part(self) -> Any:
        return self.fraction


@dataclass(frozen=True)
class RestQuantity(Fact):
    """'He picked THE REST' — the remainder of the unique pool after its
    events. Resolved by the rest synthesizer; unresolved ones veto."""

    entity: str
    verb: str
    occurrence: int | None = None
    time: str | None = None

    def key(self) -> tuple:
        return ("rest_quantity", self.entity, self.verb, self.occurrence, self.time)


@dataclass(frozen=True)
class QuantityEventContext(Fact):
    """An uncounted activity introduction, optionally at an explicit location.

    This preserves context, not an amount or a second counted occurrence.
    Only a leading introduction followed by compatible counts can be used
    as an elaborated summary; explicit unknown quantities remain unknown.
    """

    entity: str
    measure: str
    verb: str
    place: str
    entity_ref: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "entity"})

    def __post_init__(self):
        if self.entity_ref is None:
            object.__setattr__(self, "entity_ref", flat_reference(self.entity))

    def key(self) -> tuple:
        return ("quantity_event_context", self.entity_ref.key(), self.measure,
                self.verb, self.place, self.provenance.sentence)


@dataclass(frozen=True)
class CollectionAttribute(Fact):
    """An uncounted subset described by a nominal attribute.

    A statement that some cards have a flower design names a subset, not
    a number of cards or designs. Keep the attribute and its modifier
    separate; a later total must not silently omit a described subset.
    This does not assert a global class rule or an exhaustive partition.
    """

    collection: str
    attribute: str
    qualifier: str
    quantifier: str

    def key(self) -> tuple:
        return ("collection_attribute", self.provenance.sentence,
                self.collection, self.attribute, self.qualifier, self.quantifier)


@dataclass(frozen=True)
class CollectionContext(Fact):
    """An explicitly introduced, but not yet counted, collection.

    ``"Mira has a pantry with marbles"`` establishes both where later
    partitions belong and what plural an anaphor such as ``them`` denotes.
    It does *not* assert a zero quantity. Keeping that discourse evidence in
    its own fact prevents unknown cardinality from leaking into arithmetic.

    ``holder_owner`` preserves possessive identity for locations introduced
    through their owner (Mira's pantry versus Tova's pantry). The holder
    remains the ordinary noun lemma so existing in-place asks keep their
    established lookup shape.
    """

    holder: str
    collection: str
    verb: str = "have"
    holder_owner: str | None = None

    def key(self) -> tuple:
        return (
            "collection_context",
            self.holder,
            self.holder_owner,
            self.collection,
            self.verb,
        )


@dataclass(frozen=True)
class SequentialPartition(Fact):
    """A complete three-way allocation anchored by prior discourse.

    The first fraction is taken from the whole prior collection, the second
    from its remainder, and the final attribute receives what is left. The
    premise does not repeat the collection noun, so this remains a distinct
    unresolved fact until its synthesizer finds exactly one prior collection
    measure and holder. It then emits three ordinary ``PartitionQuantity``
    facts; every ask continues to consume the established partition contract.
    """

    first_attribute: str
    first_fraction: float
    second_attribute: str
    second_fraction: float
    rest_attribute: str
    verb: str

    def key(self) -> tuple:
        return (
            "sequential_partition",
            self.provenance.sentence,
            self.first_attribute,
            self.second_attribute,
            self.rest_attribute,
            self.verb,
        )

    def value_part(self) -> Any:
        return (self.first_fraction, self.second_fraction)


@dataclass(frozen=True)
class SequentialPartitionPrefix(Fact):
    """The first two stages of a partition completed by later discourse.

    This fact deliberately carries no population or final destination.  A
    synthesizer may combine it only with an immediately following
    ``SequentialPartitionRemainder``; the resulting complete partition then
    uses the ordinary unique-prior-collection resolution path.
    """

    first_attribute: str
    first_fraction: float
    second_attribute: str
    second_fraction: float
    verb: str

    def key(self) -> tuple:
        return (
            "sequential_partition_prefix",
            self.provenance.sentence,
            self.first_attribute,
            self.second_attribute,
            self.verb,
        )

    def value_part(self) -> Any:
        return (self.first_fraction, self.second_fraction)


@dataclass(frozen=True)
class SequentialPartitionRemainder(Fact):
    """A later ``the rest ...`` clause completing a staged partition."""

    rest_attribute: str
    verb: str

    def key(self) -> tuple:
        return (
            "sequential_partition_remainder",
            self.provenance.sentence,
            self.rest_attribute,
            self.verb,
        )


@dataclass(frozen=True)
class SequentialPartitionInitialShare(Fact):
    """The first whole-pool percentage in a sentence-split allocation."""

    first_attribute: str
    first_fraction: float
    verb: str

    def key(self) -> tuple:
        return (
            "sequential_partition_initial_share",
            self.provenance.sentence,
            self.first_attribute,
            self.verb,
        )

    def value_part(self) -> Any:
        return self.first_fraction


@dataclass(frozen=True)
class SequentialPartitionRemainingShare(Fact):
    """A percentage of the remainder after a preceding initial share."""

    second_attribute: str
    second_fraction: float
    verb: str

    def key(self) -> tuple:
        return (
            "sequential_partition_remaining_share",
            self.provenance.sentence,
            self.second_attribute,
            self.verb,
        )

    def value_part(self) -> Any:
        return self.second_fraction


@dataclass(frozen=True)
class PartitionQuantity(Fact):
    """'Ten of THEM are yellow' — N members of a prior collection share an
    attribute. `collection` starts as the plural pronoun's raw word ('them'/
    'these'/'those') and the partition synthesizer resolves it to the
    collection's actual measure via the same unique-pool-in-play principle
    FractionQuantity's pronoun form uses; an unresolved one (ambiguous or
    absent prior collection) vetoes any commit.

    `kind` distinguishes the ADJECTIVE form ("...are yellow", the default)
    from the MEMBERSHIP form ("8 of them are dogs" — `attribute` is a plural
    common noun naming a subset of the collection, not a modifier of it).
    The membership form additionally drives a companion Quantity synth (see
    saturate.py) so the general entity-less "how many NOUN are there" ask
    answers it directly, with no bespoke consumer.

    `is_fraction` marks a FRACTIONAL partition ("25%"/"half" OF THEM are
    ADJ|NOUN, the pattern's PREMISE-side counterpart to `is_fraction=False`'s
    stated cardinal): `value` starts as the raw fraction (0-1), and the
    collection synthesizer — once it resolves the pronoun to the real prior
    collection, exactly as the cardinal form does — additionally multiplies
    that fraction against the collection's own total before re-emitting, at
    which point the resolved fact carries a real count and `is_fraction`
    goes back to False. An unresolvable total (ambiguous or absent pool)
    leaves it unresolved, same decline discipline as fraction-of-pool.

    `is_rest` marks a REST partition ("THE REST are ADJ|NOUN" — mining
    candidate rest-partitions, the partition sibling of RestQuantity):
    `collection` starts as the bare "rest"/"remainder" word (never a real
    measure, exactly like the pronoun placeholder) and `value` starts as an
    unused 0 placeholder. The collection synthesizer resolves `collection`
    against the unique prior collection exactly as the cardinal/fractional
    forms do, but only once EVERY OTHER (non-rest) partition of that same
    collection has itself resolved to a real count — a still-pending
    sibling would make this an under-subtraction (a confident wrong, not a
    decline), so it stays unresolved that round instead. Once every sibling
    is in, `value` is re-sized to (the collection's own total as of this
    sentence) minus the signed sum of those prior partitions, and the
    resolved fact carries a real count with `is_rest` cleared, exactly like
    `is_fraction`.

    EXISTENCE, not use, counts as "read" for value accounting (like Quantity/
    FractionQuantity, unlike Rate/Price): this fact IS the captured stated
    count, not a dormant multiplier that arithmetic must actively consult —
    a partition mentioned but irrelevant to the asked attribute is exactly
    like an entity's quantity irrelevant to a different entity's question."""

    collection: str
    attribute: str
    value: float
    verb: str = "be"
    polarity: bool = True
    kind: str = "adjective"
    is_fraction: bool = False
    is_rest: bool = False

    def key(self) -> tuple:
        return ("partition_quantity", self.collection, self.attribute, self.verb)

    def value_part(self) -> Any:
        return (self.value, self.polarity)


@dataclass(frozen=True)
class PartitionAggregateShare(Fact):
    """A subgroup sized from an explicitly coordinated sibling total.

    For example, ``"25% as many green marbles as red and blue marbles"``
    states ``green = .25 * (red + blue)``. The fact remains unresolved until
    both named sibling partitions belong to one earlier collection; the
    synthesizer then emits an ordinary :class:`PartitionQuantity` so existing
    partition and qualified-measure consumers can reuse it.
    """

    collection: str
    attribute: str
    first_attribute: str
    second_attribute: str
    fraction: float
    verb: str = "be"

    def key(self) -> tuple:
        return (
            "partition_aggregate_share",
            self.collection,
            self.attribute,
            self.first_attribute,
            self.second_attribute,
            self.verb,
        )

    def value_part(self) -> Any:
        return self.fraction


@dataclass(frozen=True)
class RatioQuantity(Fact):
    """'the ratio of BOYS to GIRLS is 3:2' (mining candidate ratio-split-
    premises) — an UNRESOLVED share of an unnamed collection. `fraction`
    is this label's own portion (m/(m+n) for a two-part ratio) of
    whatever measure the ratio synthesizer (saturate.py's
    `_ratio_split_synth`) resolves as the collection anchor: the UNIQUE
    Quantity measure known as of this fact's OWN sentence — INCLUSIVE,
    not strictly prior. A ratio clause typically shares its sentence with
    its own anchor ("There are 100 students in class AND the ratio of
    boys to girls is 3:2" — one sentence, joined by 'and'), unlike the
    fraction/partition pool machinery's prior-sentence-only convention
    ("pools = signed sum of PRIOR-sentence facts" is load-bearing
    elsewhere), which is why this is its own fact kind with its own synth
    rather than a reuse of FractionQuantity/PartitionQuantity and
    `_pool_before` — the shared pool scan stays byte-for-byte untouched.

    Resolved into a real Quantity for `attribute` on the collection's
    unique holder once resolved. Unresolved ones (no unique non-ratio
    anchor measure known, or the only known measure is itself another
    label of the SAME ratio — a part is never its own whole) never
    commit anything: the downstream ask simply finds no Quantity for that
    label and declines, the same safety net every other "premise read but
    not yet computed" shape in this codebase relies on."""

    attribute: str
    fraction: float
    verb: str = "be"

    def key(self) -> tuple:
        return ("ratio_quantity", self.attribute, self.verb)

    def value_part(self) -> Any:
        return self.fraction


@dataclass(frozen=True)
class AnchorQuantity(Fact):
    """A bare numeral stated for an entity whose MEASURE NOUN is elided
    entirely — mining candidate elided-measure-anchors: "Quinn catches
    twice the amount of frogs as Alster WHO CAUGHT 2" (no 'frogs' in the
    relative clause), "...how many more turtles does Trey have than
    Kristen, IF KRISTEN HAS 12?" (the trailing conditional states a bare
    count, no 'turtles'). learn.py's generic SVO fold always needs a
    counted NOUN dobj to build a Quantity; a noun-less value has nowhere
    to go and would otherwise fall all the way to a valueless Predication
    (dobj holding the number's own surface, e.g. '2') — exactly the gap
    `_bare_age_anchor_synth` already patches for the age-specific case,
    generalized here to any measure via a proper fact kind instead of a
    bespoke per-category synth.

    Resolved to a real Quantity (measure filled in) by saturate.py's
    `_anchor_quantity_synth` — the anchor-quantity sibling of
    FractionQuantity/RestQuantity/PartitionQuantity: the measure comes
    from the UNIQUE measure already in play for this entity (a sibling
    Relation naming the entity as its subject/standard, or the entity's
    own other stated Quantity measure), the SAME unique-pool-in-play
    discipline `_relations_synth` (increment 85) already applies to
    elided-measure RELATIONS. Zero or two-or-more candidates is ambiguous
    and declines — never a guess.

    A SEPARATE fact kind from Quantity on purpose, not a nullable
    `measure` field on Quantity itself (Relation's increment-85 approach):
    Quantity is the single most-consumed fact kind in the engine (~30 call
    sites across answer.py/saturate.py/guards.py/facts.py, several
    building bare `{q.measure for q in ...}` sets used for ambiguity
    checks) — an unresolved `measure=None` sitting among them would
    silently pollute every one of those sets and collision-splitting
    mirrors in facts.py's `admit()` (all gated on `isinstance(fact,
    Quantity)`). A distinct class is invisible to all of that until this
    module's own synth explicitly promotes it into a real Quantity.

    UNRESOLVED ones veto any commit (guards.py's `unresolved-derivation`),
    exactly like Fraction/RestQuantity — a silently dropped bare count is
    a confident-wrong factory. EXISTENCE (not use) counts as value-
    accounting "read", same as Quantity/FractionQuantity/PartitionQuantity
    (unlike Rate/Price/Goal/GroupTotal): this fact IS the captured stated
    count the moment the fold sees it; the unresolved-derivation veto is
    what actually protects an anchor that never finds its measure."""

    entity: str
    value: float
    verb: str = "have"
    occurrence: int | None = None
    time: str | None = None
    owner: str | None = None
    qualifier: str | None = None
    label: str | None = None

    def key(self) -> tuple:
        return ("anchor_quantity", self.entity, self.verb, self.occurrence, self.time)

    def value_part(self) -> Any:
        return self.value


@dataclass(frozen=True)
class Rate(Fact):
    """'makes $18 an hour' / '4 cars a day' — value of measure PER unit.
    Informative on its own (never folds into holdings); the rate-span
    consumer multiplies it against an asked span.

    `numerator`/`denominator` are set ONLY for a COMPOUND rate stated as
    two numbers ("8 pages in 20 minutes" -> numerator=8, denominator=20,
    value=8/20) rather than the simple per-unit article form ("4 cars a
    day" -> value=4, numerator/denominator left None). `value` is always
    the per-ONE-unit quotient either way, read identically by every
    existing consumer — the split fields exist ONLY so value-accounting
    (guards.py) can credit the text's own TWO stated numbers as read when
    a consumer's arithmetic actually uses them; a consumer that instead
    multiplies/divides by the bare `value` never touches either raw
    number and value-accounting correctly declines rather than commit
    around them unread."""

    entity: str
    measure: str
    per: str  # the unit noun's lemma ("hour", "day")
    value: float
    verb: str = "make"
    occurrence: int | str | None = None  # sentence or the explicit predicate event ID
    numerator: float | None = None
    denominator: float | None = None

    content_ref: ReferenceIdentity | None = None

    def key(self) -> tuple:
        return ("rate", self.entity, self.measure, self.per, self.verb, self.occurrence) + (
            (self.content_ref.key(),) if self.content_ref else ()
        )


@dataclass(frozen=True)
class Price(Fact):
    """'3 toys at $10 each' — the per-unit PRICE of an item. Distinct from
    Rate: the quantity purchased is its own ordinary Quantity fact (not a
    rate over time); the purchase-total consumer multiplies the two."""

    item: str
    value: float
    verb: str = "buy"
    occurrence: int | None = None
    # the attributive modifier of `item`, when the priced noun was merged
    # from ADJECTIVE+NOUN or NOUN+NOUN (condense.py's merge-attribute /
    # merge-compound) — the Price mirror of Quantity.measure_qualifier
    # (mining candidate qualified-measure-keys). NOT part of key() or
    # value_part(): identity stays the bare item lemma everywhere it
    # already worked. Read ONLY by FactStore.admit's collision handling,
    # to split a genuine same-key VALUE conflict ("red shirt" priced at
    # $32 vs "blue shirt" priced at $27, both bare-folding to item='shirt')
    # into two items — never to change identity absent a real conflict.
    qualifier: str | None = None
    # Explicit currency and pricing unit for independently quoted packages.
    # Empty fields preserve the older item-price contract.
    measure: str | None = None
    per: str | None = None
    # Only an explicit per-item valuation licenses a worth question.
    # Legacy cost quotes and transaction prices do not assert a value.
    basis: str | None = None

    def key(self) -> tuple:
        if self.per or self.measure:
            key = ("price", self.item, self.qualifier, self.per, self.measure,
                   self.verb, self.occurrence)
        else:
            key = ("price", self.item, self.verb, self.occurrence)
        if self.basis:
            key += (self.basis,)
        # A whole-item price explicitly attributed to a buyer is local to
        # that buyer, even when no occurrence index was emitted. Quotes
        # and competing prices for the same buyer retain collision checks.
        event = self.provenance.attribution
        if self.occurrence is None and not self.per and event and event.actor and event.actor.resolved:
            return (*key, event.actor.key())
        return key

    def value_part(self) -> Any:
        return self.value


@dataclass(frozen=True)
class QualifiedQuantity(Fact):
    """A counted proposition scoped by a conditional, counterfactual, non-actual,
    epistemic, or speaker-attributed frame.

    Preserving the structured proposition keeps textual evidence intact in the
    FactStore and Designer while preventing unconditional folds from treating
    it as an established holding or completed event. Unqualified factual asks
    inspect these facts to emit an evidence-backed decline citing the scope,
    governing marker, and optional speaker.
    """

    entity: str
    measure: str
    value: float
    verb: str
    scope: str  # "conditional" | "counterfactual" | "nonactual" | "epistemic" | "attributed"
    marker: str
    speaker: str | None = None
    entity_ref: ReferenceIdentity | None = field(
        default=None, metadata={"reference_for": "entity"}
    )
    measure_qualifier: str | None = None
    position: int = 0

    def key(self) -> tuple:
        return (
            "qualified-quantity",
            self.provenance.sentence,
            self.position,
            self.scope,
            self.marker,
            self.entity,
            self.measure,
            self.verb,
        )

    def value_part(self) -> Any:
        return (self.value, self.scope, self.marker, self.speaker)


@dataclass(frozen=True)
class Goal(Fact):
    """A stated TARGET quantity, not a holding or an event.

    Surface constructions include direct requirements, infinitival intentions,
    and resource-building activities linked to a priced purpose. They normalize
    here because arithmetic needs the target, not a vocabulary-specific fact
    class. A goal can supply the target of a deficit calculation or
    directly answer a question about that target. It cannot establish a
    purchase, a holding or a completed activity.
    The matrix verb identifies the kind of goal. Provenance can separately
    name the intended action without asserting its completion."""

    entity: str
    measure: str
    value: float
    verb: str = "want"
    # Optional concrete purpose of the goal ("money for shoes"). Existing
    # quantity goals leave this unset; purpose-qualified asks may require an
    # exact target rather than borrowing an unrelated monetary goal.
    target: str | None = None

    def is_direct_preference(self, reg) -> bool:
        attribution = self.provenance.attribution
        # A purpose-qualified target (e.g. savings for a purchase) is
        # independent of a direct desire for a counted object. Legacy
        # purpose goals can share the same default matrix predicate.
        return (self.target is None
                and reg.word_in_category(self.verb, "quantity_preference_predicate")
                and (not attribution or attribution.predicate == self.verb))

    def key(self) -> tuple:
        # A requirement, preference and intended action can coexist.
        attribution = self.provenance.attribution
        action = attribution.predicate if attribution else self.verb
        key = ("goal", self.entity, self.measure, self.target, self.verb, action)
        period = self.provenance.temporal_perspective
        return key + ((period,) if period else ())

    def value_part(self) -> Any:
        return self.value


@dataclass(frozen=True)
class Contribution(Fact):
    """A stated contribution toward another entity's goal.

    The beneficiary owns the progress while the contributor remains explicit
    evidence. This avoids pretending that a decision to give has already
    changed either person's general-purpose holdings; only the deficit
    consumer incorporates these values into the named beneficiary's goal.
    """

    beneficiary: str
    contributor: str
    measure: str
    value: float
    verb: str = "give"
    segment: int | None = None

    def key(self) -> tuple:
        return (
            "contribution",
            self.beneficiary,
            self.contributor,
            self.measure,
            self.verb,
            self.segment,
        )

    def value_part(self) -> Any:
        return self.value


@dataclass(frozen=True)
class GroupTotal(Fact):
    """'There are 160 toys ALTOGETHER' / 'Tom and Devin have been teaching
    for a TOTAL of 70 years' — a stated SUM across whichever entities the
    passage names, never one entity's own holding (a sum-constraint linear
    system: mining candidate sum-constraint-relations). `scope` retains the
    exact normalized subject when the total construction itself binds one
    ("Total blue has 40 birds" -> scope='blue'). Tail-only constructions
    ("23 birds altogether") and synthesized totals have no mechanically
    available group identity and remain unscoped (`None`) rather than
    guessing one. This is exactly the premise arithmetic/existential-
    premise-bare's own `absent: {cat: aggregate}` guard REFUSES to read as a
    Quantity — it names the group total explicitly rather than widening that
    guard.

    USE-GATED for value accounting, like Rate/Price/Goal (the look #4-#7
    invariant every new fact kind must decide explicitly): a group total
    counts as used when a compatible comparison or ordered holding ratio
    actually consumes the total. A total alone cannot fix either share.
    Same-key (scope, measure) disagreement is a genuine conflict, exactly
    like a STATE Quantity. Distinct non-null scopes may coexist for the same
    measure; two unscoped totals still collide exactly as before."""

    measure: str
    value: float
    scope: str | None = None
    verb: str = "have"
    # None preserves a total without a member list. An empty tuple records
    # an explicit group reference whose membership is still unresolved.
    members: tuple[str, ...] | None = None
    restricted: bool | None = None

    @property
    def pending(self) -> bool:
        """An explicit group or an omitted measure still needs an antecedent."""
        return self.members == () or not self.measure

    def identifies_pair(self, first: str, second: str) -> bool:
        """Membership never determines which holder receives which share."""
        return (first != second and len(self.members or ()) == 2
                and set(self.members) == {first, second})

    def __post_init__(self):
        if self.scope == "":
            object.__setattr__(self, "scope", None)

    def key(self) -> tuple:
        if self.members:
            return ("group_total", tuple(sorted(self.members)), self.measure, self.verb,
                    self.provenance.temporal_perspective,
                    self.provenance.group_scope.site if self.provenance.group_scope else "")
        return ("group_total", self.scope, self.measure)

    def value_part(self) -> Any:
        return self.value


@dataclass(frozen=True)
class Discount(Fact):
    """'Tim buys a cabinet for $1200 and gets a 15% discount' / 'a $100
    discount' / 'a discount of $2 EACH' — a stated reduction applied to a
    priced purchase's total (mining candidate discounted-purchase-totals).
    USE-GATED for value accounting, like Rate/Price/Goal/GroupTotal (the
    look #4-#7 invariant every new fact kind must decide explicitly): a
    discount that merely EXISTS has not been read — only the purchase-total
    consumer (answer.py's `_purchase_total`) actually applying it to a
    committed total counts as use.

    `value` is the fraction (0.15 for '15%') for a percent discount, or the
    raw currency amount for a flat discount — `percent` disambiguates
    which. `scope` is 'total' (the bare/default reading: applies ONCE to
    the summed purchase total) or 'per_unit' (the surface explicitly scopes
    the discount to EACH unit bought — "a discount of $2 EACH" — so the
    consumer multiplies by the purchased quantity before subtracting).

    Same-key (global) disagreement is a genuine conflict, exactly like
    GroupTotal's single-measure invariant: a document states at most ONE
    discount the purchase-total consumer can safely apply. A SECOND,
    differently-valued discount mention (a compounding discount, e.g. "an
    additional 5% discount" stacked on a first one) is a genuinely
    different, out-of-scope arithmetic shape — colliding quarantines BOTH
    (facts.py's ordinary same-key-disagreement path), and the consumer
    checks `store.quarantined` too, so it declines rather than silently
    picking one discount, or worse, silently applying neither and
    committing the pre-discount total as though it were final."""

    value: float
    percent: bool
    scope: str = "total"
    threshold: float | None = None
    strict_threshold: bool | None = None
    seller_offer: bool | None = None

    def key(self) -> tuple:
        return ("discount",)

    def value_part(self) -> Any:
        return (self.value, self.percent, self.scope, self.threshold, self.strict_threshold)


@dataclass(frozen=True)
class PercentChange(Fact):
    """'Susie puts 20% MORE money into her piggy bank' — a stated percent
    INCREASE or DECREASE applied to an entity's own EXISTING currency
    holding (mining candidate percent-change-values). Self-referential by
    construction: unlike Relation's percent-comparative family ("20% more
    pines THAN Ann"), there is no second entity here — the subject scales
    its OWN prior total, so `entity` names the SAME holder `_entity_total`
    (answer.py) folds state/event Quantity facts for, and the consumer
    multiplies that fold's total by (1 + `sign` * `value`) rather than
    comparing two different holders' totals.

    `value` is the RAW stated fraction (0.20 for '20%' — never
    pre-multiplied by `sign`), read directly off the `type: percent`
    token exactly like Discount.value; `sign` is +1 for an INCREASE
    direction word ('more', `more_dir`/delta polarity) or -1 for a
    DECREASE direction word ('fewer'/'less', `less_dir`), computed at
    emit time via the same `sign(dir)` numeric-field mechanism the
    percent-comparative Relation rules already use — never a hardcoded
    Python constant. `measure` is always the 'currency' CATEGORY name
    (never a specific denomination, the SAME `measure: currency`
    convention ask/how-much-bare-entity's query already uses): this
    increment scopes to monetary percent-change events only — every
    structural sample in the brief is a price/salary/money change — so
    the pattern rule gates its own dobj slot to `cat: currency`
    (dollar/dollars/money/pound/pounds), never a bare noun, which is what
    keeps an unrelated non-money event ("20% more pines") from ever
    reaching this fact kind at all.

    USE-GATED for value accounting, like Discount/Rate/Price/Goal/
    GroupTotal (the look #4-#7 invariant every new fact kind must decide
    explicitly): a percent-change that merely EXISTS has not been read —
    only `_entity_total` (answer.py) actually multiplying a committed
    fold by it counts as use. In practice the stated percent TOKEN is
    also part of this rule's own pattern-match span, so it is marked
    `pattern_consumed` regardless (guards.py) — USE-gating is declared
    here anyway, for the SAME reason Discount's docstring declares it:
    consistency with every sibling premise-adjustment fact kind, and
    defense-in-depth for any future consumer of this fact that does NOT
    happen to hold the matching token.

    `occurrence` is the emitting sentence's index (mirrors Quantity's own
    EVENT convention, auto-assigned by patterns.py's `_build_fact` — a
    percent-change is inherently an event, never a state) — this is what
    lets TWO percent-change events on the SAME entity, stated in two
    DIFFERENT sentences, key apart and both admit (`_entity_total` applies
    them in ascending sentence order, chaining: decreased-then-increased
    composes correctly). Two percent-change events for the same entity
    stated in the SAME sentence (a same-sentence compounding pair, e.g. a
    conjoined "decreased by 15% and then increased by 40%") share one
    `occurrence` and so COLLIDE at facts.py's ordinary same-key path —
    exactly like Discount's own compounding-discount scope note, this is a
    genuinely different, out-of-scope arithmetic shape (conjunction
    recovery for a new verb category — a further hop, not this
    increment's mechanism) that quarantines-and-declines rather than
    silently picking one of the two."""

    entity: str
    value: float
    sign: float
    measure: str = "currency"
    verb: str = "change"
    occurrence: int | None = None

    def key(self) -> tuple:
        return ("percent_change", self.entity, self.occurrence)

    def value_part(self) -> Any:
        return (self.value, self.sign)


