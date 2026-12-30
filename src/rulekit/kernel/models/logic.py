"""Logic, predication, semantic graph, and quantified fact models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..reference_identity import ReferenceIdentity, flat_reference
from .core import Fact, VerbalPredicate


def predicate_key(fields: dict) -> str | VerbalPredicate:
    """One projection for YAML emissions, query consumers and hypotheses."""
    aspect = fields.get("aspect", "simple")
    if aspect == "simple":
        return fields["pred"]
    return VerbalPredicate(fields["pred"], aspect, fields.get("frequency", ""),
                           fields.get("recurrence", ""))


def predicate_fields(pred: str | VerbalPredicate) -> tuple:
    if isinstance(pred, str):
        return (("pred", pred),)
    return (("pred", pred.phrase), *((k, v) for k, v in pred.to_dict().items() if k != "phrase"))


def predicate_text(pred: str | VerbalPredicate) -> str:
    """Show the complete restriction without implementation details."""
    if isinstance(pred, str):
        return repr(pred)
    scope = ", ".join(filter(None, [pred.aspect, pred.frequency, pred.recurrence]))
    return f"{pred.phrase!r} ({scope})"


def predicate_supports(
    actual: str | VerbalPredicate, requested: str | VerbalPredicate, polarity: bool,
) -> bool:
    """An asserted regular practice supports the less specific habit.

    Never widen a denial of one frequency or one calendar pattern.
    Membership, object, place and the evidence perspective still have
    to match independently.
    """
    if actual == requested:
        return True
    if (not polarity and isinstance(actual, VerbalPredicate) and isinstance(requested, VerbalPredicate)
            and actual.aspect == requested.aspect == "habitual" and actual.frequency == "none"
            and actual.phrase == requested.phrase and not actual.recurrence):
        return True
    return (
        polarity and isinstance(actual, VerbalPredicate) and isinstance(requested, VerbalPredicate)
        and actual.aspect == requested.aspect == "habitual"
        and actual.phrase == requested.phrase
        and not requested.frequency and not requested.recurrence
    )


@dataclass(frozen=True)
class Predication(Fact):
    subject: str
    verb: str
    polarity: bool = True
    dobj: str | None = None
    # The object exists in an unstated quantity: either a bare quantifier
    # ("has SOME blocks") or a declarative rule that explicitly preserves an
    # unquantified object. Total folds must not silently omit its unknown
    # amount. Deliberately NOT part of key(): quantifiedness
    # is evidence ABOUT the same predication, not a different fact — two
    # mints differing only here must still dedupe, never quarantine.
    dobj_unquantified: bool = False
    # Unselected direct-object readings constrain a total without asserting
    # an event against any particular object.
    attribute_class: str = ""
    subject_ref: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "subject"})
    possible_objects: tuple[str, ...] | None = None
    transfer_recipient: str | None = None

    def may_affect(self, measure: str) -> bool:
        base = measure.split("[", 1)[0]
        return base == str(self.dobj).split("[", 1)[0] or base in (self.possible_objects or ())

    def __post_init__(self):
        if self.subject_ref is None:
            object.__setattr__(self, "subject_ref", flat_reference(self.subject))

    def key(self) -> tuple:
        key = ("predication", self.subject, self.verb, self.dobj)
        if self.subject_ref.described:
            key += (self.subject_ref.key(),)
        # Only explicitly attributed occurrences have a dated event identity.
        period = self.provenance.temporal_perspective
        return key + ((period,) if self.provenance.attribution and period else ())

    def value_part(self) -> Any:
        return self.polarity


@dataclass(frozen=True)
class Membership(Fact):
    member: str
    collection: str
    polarity: bool = True

    def key(self) -> tuple:
        key = ("membership", self.member, self.collection)
        period = self.provenance.temporal_perspective
        return key + ((period,) if period else ())

    def value_part(self) -> Any:
        return self.polarity


@dataclass(frozen=True)
class Atom(Fact):
    """A ground proposition keyed by its FULL canonical phrase, never a lemma
    head. "Tom is a citizen of Lawton Park" -> ('tom', 'citizen of lawton
    park'), NOT ('tom', 'citizen'): FOLIO-style logic prose distinguishes
    classes one NP-internal word apart ("devices belonging to the company" vs
    "... to employees"), and a head-lemma key would make them one class — the
    Fiedler trap ("Czech mathematician" premise silently answering a "French
    mathematician" question). The phrase is per-token lemma-normalized only;
    no semantic loosening.

    Read semantics (the every-new-fact-kind decision): the emitting rule
    CONSUMES the span's units, so consumption — not existence or use — is
    what marks the sentence read; the fragment guard (guards.py) audits the
    units no logic rule consumed."""

    entity: str
    pred: str | VerbalPredicate
    polarity: bool = True
    # True when the emitting span swallowed an INDEFINITE article ('a'/'an')
    # — the pred describes SOME object, not a particular one. Articles are
    # skippable senses and drop out of the phrase key, so 'plays for a
    # football club' and 'plays for THE football club' share one key; this
    # bit is what lets a consumer refuse the unsound cell of that matrix
    # (indefinite premise answering a definite-description question —
    # composition-design.md Phase 0). Deliberately NOT part of key() or
    # value_part(): two atoms differing only here are one fact, and either
    # dedup survivor is safe — a definite survivor answers (sound), an
    # indefinite survivor makes the definite question decline (monotone).
    indef_obj: bool = False
    # Canonical tails explicitly identified by definite articles. A
    # predicate may introduce a class while referring to a definite site.
    definite_tails: tuple[str, ...] | None = None

    # Optional projections of a situated role. The complete predicate
    # remains the only class used for entailment and membership.
    role: str = ""
    site: str = ""
    area: str = ""
    site_relation: str = ""

    def conflicts_with_practice(self, other: Atom) -> bool:
        """An absolute denial contradicts any stated practice in the same scope."""
        if (self.entity != other.entity or self.polarity == other.polarity
                or self.provenance.temporal_perspective != other.provenance.temporal_perspective):
            return False
        negative, positive = (other, self) if self.polarity else (self, other)
        return predicate_supports(negative.pred, positive.pred, False)

    def key(self) -> tuple:
        return ("logic-atom", self.entity, self.pred, self.provenance.temporal_perspective)

    def value_part(self) -> Any:
        return self.polarity


@dataclass(frozen=True)
class VerbalRelation(Fact):
    """A verbal predication whose DIRECT OBJECT is held structurally —
    the composition frontier's premise form (composition-design.md §2.2):
    "John Nash designed Oxford Circus" -> ('john nash', 'design', obj=
    'oxford circus'). Emitted BESIDE the flat Atom (whose one phrase key
    stays echo-exact and untouched); segmentation happens only in the
    emitting rule's match tokens, never by splitting a key string. `prep`
    is reserved for the PP form ("plays for Náutico") and stays '' for
    direct objects. Bridges (membership on the agent, later containment)
    run at QUERY time in consumers — no derived facts, no key surgery."""

    entity: str
    verb: str
    obj: str
    prep: str = ""
    # Optional semantic role licensed by a declarative verb–preposition–object
    # category triple. Empty on the older exact logic relations, whose packs
    # preserve the surface but make no role commitment.
    role: str = ""
    polarity: bool = True
    # same contract as Atom.indef_obj: the obj span swallowed an 'a'/'an',
    # so the object is SOME thing, never a particular referent — it must
    # not match a question's definite entity
    indef_obj: bool = False
    # Runtime-local predicate occurrence shared with EventTime and any
    # event-derived fluent evidence.  Pattern-emitted legacy relations leave
    # this unset; fold-derived governed relations always carry it.  Without a
    # shared identity, two same-verb events in one sentence cannot be joined
    # to their own time safely.
    event: str | None = None

    def key(self) -> tuple:
        return (
            "verbal-rel",
            self.entity,
            self.verb,
            self.prep,
            self.obj,
            self.role,
            self.event,
            self.provenance.temporal_perspective,
        )

    def value_part(self) -> Any:
        return self.polarity


@dataclass(frozen=True)
class SemanticGraphNode(Fact):
    """One first-class node in the structured semantic view.

    ``ref`` is a runtime-local identity supplied by the construction
    (``name:...``, ``entity:...``, or ``event:...``), never a benchmark
    variable.  Source spans remain metadata: they make the projection
    inspectable without changing semantic identity or conflict behavior.
    """

    ref: str
    kind: str
    span_start: str = ""
    span_end: str = ""

    def key(self) -> tuple:
        return (
            "semantic-node",
            self.provenance.sentence,
            self.ref,
            self.kind,
        )


@dataclass(frozen=True)
class SemanticGraphEdge(Fact):
    """One typed edge over ``SemanticGraphNode`` identities."""

    kind: str
    source: str
    target: str = ""
    label: str = ""
    span_start: str = ""
    span_end: str = ""

    def key(self) -> tuple:
        return (
            "semantic-edge",
            self.provenance.sentence,
            self.kind,
            self.source,
            self.target,
            self.label,
        )


@dataclass(frozen=True)
class Conditional(Fact):
    """A class-scoped implication read from a copular if-then sentence:
    "If a X is P, then it is [not] Q" -> Conditional(cls='x', pred='p',
    then_pred='q', polarity). Semantics: ∀e. e∈cls ∧ pred(e) → [¬]then_pred(e).

    Soundness boundaries (Stage 1, projects/scratch/ROADMAP.md):
    - Both antecedent conjuncts are queried POSITIVELY by the synth
      (synth/conditional-instantiation, packs/logic) — a negated-antecedent
      surface never matches an extraction rule, so its sentence stays whole-
      unread, which is monotone-safe.
    - cls and pred sit in DOWNWARD-monotone positions: they never decompose
      and never loosen; only exact atom phrases satisfy them. then_pred is
      the upward-monotone consequent and inherits Atom's phrase discipline.
    - A name-subject conditional ("If Rex is hungry, then it is ...") reads
      the name as a CLASS phrase — inert unless some premise asserts
      membership in that class, which is the compositional reading of that
      (unusual) English.

    Read semantics (the every-new-fact-kind decision): as Atom — the
    emitting rule consumes the whole construction's units or matches
    nothing; the fragment guard audits what no rule consumed."""

    cls: str
    pred: str
    then_pred: str
    polarity: bool = True

    def key(self) -> tuple:
        return ("logic-conditional", self.cls, self.pred, self.then_pred,
                self.provenance.temporal_perspective)

    def value_part(self) -> Any:
        return self.polarity


@dataclass(frozen=True)
class Disjunction(Fact):
    """A ground disjunction: x ∈ left ∨ right (inclusive) or left ⊕ right
    (exclusive). The `exclusive` flag is SURFACE-DECIDED, and the mapping is
    MEASURED from folio DEV golds (Stage 3, ROADMAP.md): bare 'or' is
    INCLUSIVE ("Heinrich Schmidt was German or Russian or both" golds True);
    'either...or' is EXCLUSIVE (the James minimal pair: same story, same
    disjuncts, bare-or conclusion golds True while the either-or conclusion
    golds False — both disjuncts hold; also the banked TikTok witness).

    Disjuncts are NOT in _DECOMPOSABLE_FIELDS and never decompose: XOR is
    non-monotone in both arguments, so stripping inside a disjunct is
    unsound for exclusive facts and stays off for both. Negated disjunctive
    surfaces are unread entirely (scope-ambiguous English)."""

    entity: str
    left: str
    right: str
    exclusive: bool = False

    def key(self) -> tuple:
        return ("logic-disj", self.entity, self.left, self.right,
                self.provenance.temporal_perspective)

    def value_part(self) -> Any:
        return self.exclusive


@dataclass(frozen=True)
class Equivalence(Fact):
    """A ground equivalence between two predicates of one named entity.

    The sole text reader is the narrow logic-pack construction
    ``X is either [both] A and B, or [PRONOUN is] neither``. That surface
    denotes ``A(X) ↔ B(X)``: knowing either predicate true licenses the
    other true, and knowing either explicitly false licenses the other
    false. The fact itself asserts neither side, preserving open-world
    behavior until another premise or a reductio hypothesis supplies one.

    ``left`` and ``right`` never decompose. They are exact Atom phrase keys;
    only the equivalence synth rules transfer an already established
    polarity between them.
    """

    entity: str
    left: str
    right: str

    def key(self) -> tuple:
        return ("logic-equivalence", self.entity, self.left, self.right,
                self.provenance.temporal_perspective)

    def value_part(self) -> Any:
        return True


@dataclass(frozen=True)
class Existential(Fact):
    """∃e. e ∈ cls ∧ [¬]pred(e) — "Some dogs are [not] pets". Emitted by the
    'some' extraction rules (which CONSUME the quantifier, relaxing the
    fragment guard's veto by capability, exactly as its docstring promises).
    The consumer answers 'yes' from an echo or a WITNESS (an entity holding
    both atoms — ∃-introduction at query time, no synth); 'no' ONLY from a
    matching NEGATIVE universal (∀¬ refutes ∃ soundly); everything else is
    'undetermined' — open world, no existential import from positive
    universals (classical FOL: "all dogs are animals" does not prove a dog
    exists)."""

    cls: str
    pred: str | VerbalPredicate
    polarity: bool = True

    def key(self) -> tuple:
        return ("logic-exis", self.cls, self.pred, self.provenance.temporal_perspective)

    def value_part(self) -> Any:
        return self.polarity


@dataclass(frozen=True)
class Alias(Fact):
    """A stated identity between two NAMES: "Edwin Smith was also known as
    Ted Smith" asserts the two names refer to one individual, so every
    ground Atom of either carries over to the other (synth/alias-copy-*,
    both directions — identity is symmetric).

    Deliberately narrow (Stage 9e): only the overt 'known as' construction
    with a PROPER NAME on each side ever mints one from TEXT. Epithets
    ("known as THE King of Pop" — refused by the definite-article gate on
    the alias slot) stay unbuilt. Name-shortening ('Islip' for 'Islip
    Speedway') is Stage 9j's saturate plugin (synth/name-prefix-alias):
    an INFERENCE, gated on both names being fact subjects and the long
    extension being unique — see its docstring for the boundary."""

    a: str
    b: str

    def key(self) -> tuple:
        return ("logic-alias", self.a, self.b)

    def value_part(self) -> Any:
        return True


@dataclass(frozen=True)
class QuantifiedDisjunction(Fact):
    """A class-scoped disjunction: ∀e ∈ cls. e ∈ left ∨/⊕ right ("Every pet
    is a dog or a cat"). Instantiates to a ground Disjunction per member
    (synth/qdisj-instantiation). Same surface-decided exclusivity and the
    same no-decomposition rule as Disjunction."""

    cls: str
    left: str
    right: str
    exclusive: bool = False

    def key(self) -> tuple:
        return ("logic-qdisj", self.cls, self.left, self.right, self.provenance.temporal_perspective)

    def value_part(self) -> Any:
        return self.exclusive


@dataclass(frozen=True)
class DisjunctiveConditional(Fact):
    """A GROUND conditional whose antecedent is a two-way disjunction over
    one named entity: "If Bubbles is either an osprey or a goldfish, then
    Bubbles is not also a fish" -> (osprey(b) ⊕ goldfish(b)) → ¬fish(b).
    `exclusive` carries Disjunction's surface-decided reading ('either…or'
    = ⊕, Stage 3's James minimal pair).

    Fired ONLY by the exactly-one synths (synth/disj-conditional-fire-*):
    one disjunct true AND the other explicitly false establishes the
    antecedent under BOTH readings (⊕ needs exactly one; L∧¬R satisfies
    L∨R too), so no exclusivity gate is needed at fire time. A single
    true disjunct with the other UNDECIDED fires nothing — under ⊕ the
    antecedent is not yet established, and reading it as ∨ to fire early
    is exactly the confident-wrong the Stage 3 measurement forbids.

    Disjuncts and consequent never decompose (not in _DECOMPOSABLE_FIELDS):
    the antecedent sides are non-monotone under ⊕, and the consequent may
    carry polarity false, where stripping widens the denial."""

    entity: str
    left: str
    right: str
    then_pred: str
    then_polarity: bool = True
    exclusive: bool = False

    def key(self) -> tuple:
        return ("logic-disj-conditional", self.entity, self.left,
                self.right, self.then_pred,
                self.provenance.temporal_perspective)

    def value_part(self) -> Any:
        return (self.then_polarity, self.exclusive)


@dataclass(frozen=True)
class GroundConditional(Fact):
    """A GROUND implication over one named entity whose antecedent is a
    NEGATED predicate — the negative-antecedent same-entity conditional
    (Phase B reader 6): "If Marvin is not from Earth, then Marvin is an
    extraterrestrial" -> ¬from-earth(m) → extraterrestrial(m). The negation
    is STRUCTURAL (the reading consumes 'not' as skeleton), so `pred` holds
    the plain predicate P of ¬P(e); there is deliberately no antecedent-
    polarity field — a positive COPULAR antecedent ground surface ("If Nancy
    is a teacher, ...") already reads as a name-classed Conditional and must
    not acquire a second representation here. Reader 47's positive
    POSSESSION construction instead uses PositiveGroundConditional below.

    Same-entity by construction: the repeated-name surface is pinned by
    `same_lemma`, the anaphoric surface consumes the grammatically bound
    subject pronoun as skeleton. A DIFFERENT name in the consequent is a
    cross-entity conditional and stays whole-unread (monotone-safe).

    Fired only by synth/ground-conditional-fire on an EXPLICIT negative
    atom of the same entity and pred; an undecided antecedent fires
    nothing (open world). Neither `pred` nor `then_pred` decomposes (not
    in _DECOMPOSABLE_FIELDS): the antecedent position is non-monotone
    under the structural negation, and the consequent may carry
    then_polarity false, where stripping widens the denial."""

    entity: str
    pred: str
    then_pred: str
    then_polarity: bool = True

    def key(self) -> tuple:
        return ("logic-ground-conditional", self.entity, self.pred,
                self.then_pred,
                self.provenance.temporal_perspective)

    def value_part(self) -> Any:
        return self.then_polarity


@dataclass(frozen=True)
class PositiveGroundConditional(Fact):
    """A positive-antecedent implication over one named entity.

    ``If Orion has a velvet badge, then Orion is a patient artist`` becomes
    ``have velvet badge(Orion) -> patient artist(Orion)``.  This is separate
    from :class:`GroundConditional`, whose antecedent is structurally
    NEGATED: the two constructions have different firing evidence and must
    not share a defaulted polarity field.

    Both predicate positions are exact atomic phrase keys.  The antecedent
    never decomposes; only an explicit positive Atom with the complete key
    fires the implication.  Same-entity identity is proved by the emitting
    rule's repeated-name ``same_lemma`` gate.
    """

    entity: str
    pred: str
    then_pred: str
    then_polarity: bool = True

    def key(self) -> tuple:
        return (
            "logic-positive-ground-conditional",
            self.entity,
            self.pred,
            self.then_pred,
            self.provenance.temporal_perspective,
        )

    def value_part(self) -> Any:
        return self.then_polarity


@dataclass(frozen=True)
class EnumeratedDisjunction(Fact):
    """An EXHAUSTIVE n-way class disjunction licensed by a COUNTED
    enumeration: "There are six types of wild turkeys: A, B, …, and F"
    with exactly six listed segments -> ∀e ∈ cls. e ∈ o₁ ∨ … ∨ oₙ.
    INCLUSIVE only — the count licenses exhaustiveness ("there are six"
    + six listed = the list is the whole class), never pairwise
    exclusivity, so the only sound consumer is n-way elimination
    (synth/enumeration-elimination: all options but one refuted for a
    member ⊢ the last), never "member of one ⊢ not the others".

    Minted ONLY when the stated count equals the segment count —
    patterns.py enforces it at emit and a mismatched enumeration emits
    nothing (fail closed; a partial list claims nothing). Options carry
    Atom's phrase-key discipline and sit in a DOWNWARD-monotone position:
    they never decompose and never loosen (not in _DECOMPOSABLE_FIELDS).

    The key is the CLASS alone: two different exhaustive enumerations of
    one class are a genuine disagreement, and the store's collision
    machinery quarantining both is the correct reading (decline)."""

    cls: str
    options: tuple[str, ...]

    def key(self) -> tuple:
        return ("logic-enum-disj", self.cls)

    def value_part(self) -> Any:
        return self.options


@dataclass(frozen=True)
class GroupClaim(Fact):
    """A group bears this proposition. Only licensed projections enter individual reasoning."""

    kind: str
    members: tuple[str, ...] = ()
    cls: str = ""
    quantifier: str = ""
    pred: str | VerbalPredicate = ""
    verb: str = ""
    polarity: bool = True
    measure: str = ""
    value: float | None = None
    allocation: str = ""
    indef_obj: bool = False

    completeness: str = ""
    offset: float | None = None
    fraction: float | None = None

    def key(self):
        source = self.provenance
        scope = source.group_scope
        return ("group", self.kind, tuple(sorted(self.members)), self.cls, self.quantifier,
                self.pred, self.verb, self.measure, self.allocation, self.indef_obj, source.temporal_perspective,
                scope.selected if scope else None, scope.anchor if scope else "",
                scope.event if scope else "", scope.site if scope else "", scope.site_relation if scope else "")

    def value_part(self):
        if self.completeness:
            return self.polarity, self.value, self.completeness, self.offset, self.fraction
        return self.polarity, self.value


@dataclass(frozen=True)
class UnresolvedClassClaim(Fact):
    """The statement has no selected scope. It never enters the closure."""

    cls: str
    pred: str | VerbalPredicate
    predicate_kind: str
    polarity: bool
    readings: tuple[str, ...] = ("class-wide", "generic")
    restriction: str = ""
    alternative: str = ""
    exclusive: bool | None = None
    class_site: str = ""
    class_relation: str = ""
    site: str = ""
    site_relation: str = ""

    def key(self) -> tuple:
        return ("unresolved-class", self.cls, self.predicate_kind, self.pred,
                self.polarity, self.restriction, self.alternative, self.exclusive,
                self.provenance.temporal_perspective)

    def value_part(self) -> bool:
        return True


@dataclass(frozen=True)
class Generic(Fact):
    """A stated characteristic of a class, with no individual consequences.

    The inner sign describes the property. The outer sign affirms or
    denies its typicality. Only the outer sign can negate this same claim.
    The surface marker and projected locations are explanatory evidence.
    """

    cls: str
    pred: str | VerbalPredicate
    predicate_kind: str
    genericity: str
    polarity: bool = True
    predicate_polarity: bool = True
    marker: str = ""
    class_site: str = ""
    class_relation: str = ""
    site: str = ""
    site_relation: str = ""

    def proposition(self) -> tuple:
        return (self.cls, self.predicate_kind, self.pred, self.genericity, self.predicate_polarity)

    def key(self) -> tuple:
        return ("generic", *self.proposition(), self.provenance.temporal_perspective)

    def value_part(self) -> bool:
        return self.polarity


@dataclass(frozen=True)
class Quantified(Fact):
    """A universally quantified statement over a class phrase: "All citizens
    of Lawton Park use the zip code 98199" -> Quantified('citizen of lawton
    park', 'use the zip code 98199', True); "No X are Y" is the same shape
    with polarity False. Same phrase-key discipline as LogicAtom. Contradictory
    universals ("All X are Y" / "No X are Y") share a key and differ in
    value_part -> the store's collision machinery quarantines both, which is
    the correct reading of contradictory premises: decline."""

    cls: str
    pred: str | VerbalPredicate
    polarity: bool = True

    def key(self) -> tuple:
        return ("quantified", self.cls, self.pred, self.provenance.temporal_perspective)

    def value_part(self) -> Any:
        return self.polarity


# A dated declaration constrains both forward inference and trial stores.
# A generic law can follow its witness through time without creating one.
LOGIC_LAWS = (Quantified, QuantifiedDisjunction, Conditional)
DATED_LOGIC = (
    *LOGIC_LAWS, Generic, GroupClaim, Atom, Disjunction, Existential, VerbalRelation, Equivalence,
    DisjunctiveConditional, GroundConditional, PositiveGroundConditional,
)


@dataclass(frozen=True)
class QuantifiedQuantity(Fact):
    """A class-wide numeric holding.

    ``All teachers at the university have 20 students`` is represented as
    one exact class phrase plus the ordinary arithmetic measure/value/verb
    fields.  It is deliberately separate from :class:`Quantified`: a numeric
    amount is not an opaque predicate phrase, and arithmetic consumers must
    receive a real :class:`Quantity` only after class membership is proven.
    """

    cls: str
    measure: str
    value: float
    verb: str = "have"

    def key(self) -> tuple:
        return ("quantified-quantity", self.cls, self.measure, self.verb)

    def value_part(self) -> Any:
        return self.value


@dataclass(frozen=True)
class QuantifiedAdjustment(Fact):
    """A class-wide additive adjustment awaiting one inherited baseline.

    ``All head teachers have 5 more students`` does not state an independent
    holding and does not name an entity-to-entity comparison standard.  It
    therefore remains first-class until an exact member, a declared class
    refinement, and one compatible :class:`QuantifiedQuantity` jointly supply
    the missing baseline.  Conflicting offsets for the same class and measure
    collide in the ordinary fact store rather than being ordered.
    """

    cls: str
    measure: str
    offset: float
    verb: str = "have"

    def key(self) -> tuple:
        return ("quantified-adjustment", self.cls, self.measure, self.verb)

    def value_part(self) -> Any:
        return self.offset


@dataclass(frozen=True)
class ClassRefinement(Fact):
    """One declared class is a subsective refinement of another.

    ``head teacher -> teacher`` is the motivating shape.  This is not an
    intersective assertion: it says nothing about membership in ``head``, and
    it is deliberately separate from ordinary right-headed compound folding.
    Only a pack-declared refining modifier may create this fact.
    """

    subclass: str
    superclass: str

    def key(self) -> tuple:
        return ("class-refinement", self.subclass)

    def value_part(self) -> Any:
        return self.superclass


@dataclass(frozen=True)
class Subset(Fact):
    part: str
    whole: str
    fraction: float | None = None  # part = fraction * whole, when stated

    def key(self) -> tuple:
        return ("subset", self.part, self.whole)

    def value_part(self) -> Any:
        return self.fraction

