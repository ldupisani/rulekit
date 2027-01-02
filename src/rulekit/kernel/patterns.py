"""Pattern-rule matching over the annotated unit sequence.

The successor to difg's 129 hand-ordered system solvers. Differences that
matter:
- Rules match UNITS, not raw text — "1,200" and "twelve hundred" present the
  same value feature, so the comma-regex bug class is gone.
- ALL triggered rules run; nothing short-circuits. Emitted facts go to the
  fact store, which adjudicates agreement/subsumption/collision (facts.py).
- Priority does not exist. Specificity is computed for subsumption only.
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, fields, replace
from fractions import Fraction
from .reporting_periods import duration_fits
from .elapsed_time import elapsed_time
from .temporal_scope import MAX_TEMPORAL_UNITS, temporal_phrase
from .reference_identity import reference_from_unit
from .model import AllocationGroup, IndexedPathEvidence, MeasuredComponent, RegionEvidence
from .reference_bindings import construction_references, personal_form, project_references
from collections.abc import Iterable, Iterator, Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .facts import FactStore

from ..execution import exhaustive
from ..numeric import magnitude, subset_counts, whole_partition, whole_product
from ..data.registry import Registry, SLOT_PLACEHOLDER as _TEMPLATE
from .temporal import TIMELESS, logic_perspective
from ..data.schemas import AskRule, MatchToken, PatternRule, declared_match_tokens
from .evaluate import ArithmeticLog, EvaluationError, evaluate
from .model import (
    ActivityDuration,
    ResourceAllocation,
    ResourceBalance,
    AccountEntry,
    BatchEvidence,
    ActivityAccountEvidence,
    CohortDiscount,
    SpecificationEvidence,
    PopulationEvidence,
    ProportionalBaseEvidence,
    Expenditure,
    BoundedActivityInquiry,
    AgeAtYear,
    Alias,
    Before,
    ClassRefinement,
    CollectionAttribute,
    QuantityEventContext,
    CollectionContext,
    VerbalRelation,
    Conditional,
    ContainerCapacityInquiry,
    ContainerCapacityObservation,
    ContainerContent,
    Contribution,
    Discount,
    Price,
    Disjunction,
    DisjunctiveConditional,
    EnumeratedDisjunction,
    Equivalence,
    EventTime,
    Existential,
    Fact,
    Atom,
    CollectionClaim,
    FractionQuantity,
    Goal,
    GroundConditional,
    GroupTotal,
    LocationConstraint,
    LocationEvent,
    LocationTransitionAbsence,
    MeasuredContentChange,
    EventAttribution,
    MixtureEvidence,
    Membership,
    PartitionQuantity,
    PartitionAggregateShare,
    PositiveGroundConditional,
    Generic,
    UnresolvedClassClaim,
    GroupClaim,
    Quantified,
    QuantifiedAdjustment,
    QuantifiedQuantity,
    QuantifiedDisjunction,
    PercentChange,
    Predication,
    Provenance,
    Quantity,
    Rate,
    RateScope,
    RateThreshold,
    RatePremium,
    RepeatedActivityDuration,
    EventCadence,
    SequenceTotal,
    SequenceStep,
    AccumulationWindow,
    EarningRate,
    ServiceScope,
    PurchaseEndpoint,
    CommercialTerm,
    AllocationRatio,
    InventoryScope,
    InventoryWithdrawal,
    JourneyLeg,
    JourneySchedule,
    JourneyExtra,
    JourneyPace,
    Reading,
    Relation,
    RatioQuantity,
    RestQuantity,
    TotalityTransfer,
    TotalityEvent,
    SemanticGraphEdge,
    SemanticGraphNode,
    SequentialPartition,
    SequentialPartitionInitialShare,
    SequentialPartitionPrefix,
    SequentialPartitionRemainingShare,
    SequentialPartitionRemainder,
    SpatialPlacement,
    Subset,
    TaskCompletionDuration,
    TextValue,
    TextPrefixSplit,
    Unit,
)

SKIPPABLE_SENSES = {"article", "punct"}

_FACT_CLASSES = {
    "region_evidence": RegionEvidence,
    "allocation_group": AllocationGroup,
    "indexed_path_evidence": IndexedPathEvidence,
    "measured_component": MeasuredComponent,
    "batch_evidence": BatchEvidence,
    "cohort_discount": CohortDiscount,
    "activity_account_evidence": ActivityAccountEvidence,
    "specification_evidence": SpecificationEvidence,
    "population_evidence": PopulationEvidence,
    "proportional_base_evidence": ProportionalBaseEvidence,
    "account_entry": AccountEntry,
    "text_value": TextValue,
    "text_prefix_split": TextPrefixSplit,
    "commercial_term": CommercialTerm,
    "allocation_ratio": AllocationRatio,
    "inventory_scope": InventoryScope,
    "inventory_withdrawal": InventoryWithdrawal,
    "journey_leg": JourneyLeg,
    "journey_schedule": JourneySchedule,
    "journey_extra": JourneyExtra,
    "journey_pace": JourneyPace,
    "accumulation_window": AccumulationWindow,
    "earning_rate": EarningRate,
    "service_scope": ServiceScope,
    "purchase_endpoint": PurchaseEndpoint,
    "event_cadence": EventCadence,
    "sequence_total": SequenceTotal,
    "sequence_step": SequenceStep,
    "rate_threshold": RateThreshold,
    "rate_premium": RatePremium,
    "repeated_activity_duration": RepeatedActivityDuration,
    "resource_allocation": ResourceAllocation,
    "resource_balance": ResourceBalance,
    "expenditure": Expenditure,
    "activity_duration": ActivityDuration,
    "bounded_activity_inquiry": BoundedActivityInquiry,
    "age_at_year": AgeAtYear,
    "task_completion_duration": TaskCompletionDuration,
    "quantity": Quantity,
    "relation": Relation,
    "membership": Membership,
    "atom": Atom,
    "generic": Generic,
    "group_claim": GroupClaim,
    "quantified": Quantified,
    "quantified_adjustment": QuantifiedAdjustment,
    "quantified_quantity": QuantifiedQuantity,
    "class_refinement": ClassRefinement,
    "conditional": Conditional,
    "contribution": Contribution,
    "disjunction": Disjunction,
    "equivalence": Equivalence,
    "disjunctive_conditional": DisjunctiveConditional,
    "ground_conditional": GroundConditional,
    "positive_ground_conditional": PositiveGroundConditional,
    "existential": Existential,
    "quantified_disjunction": QuantifiedDisjunction,
    "alias": Alias,
    "subset": Subset,
    "predication": Predication,
    "before": Before,
    "event_time": EventTime,
    "collection_claim": CollectionClaim,
    "fraction_quantity": FractionQuantity,
    "rest_quantity": RestQuantity,
    "partition_quantity": PartitionQuantity,
    "partition_aggregate_share": PartitionAggregateShare,
    "collection_context": CollectionContext,
    "collection_attribute": CollectionAttribute,
    "quantity_event_context": QuantityEventContext,
    "sequential_partition": SequentialPartition,
    "sequential_partition_initial_share": SequentialPartitionInitialShare,
    "sequential_partition_prefix": SequentialPartitionPrefix,
    "sequential_partition_remaining_share": SequentialPartitionRemainingShare,
    "sequential_partition_remainder": SequentialPartitionRemainder,
    "ratio_quantity": RatioQuantity,
    "goal": Goal,
    "group_total": GroupTotal,
    "rate": Rate,
    "rate_scope": RateScope,
    "price": Price,
    "discount": Discount,
    "percent_change": PercentChange,
    "verbal_relation": VerbalRelation,
    "location_event": LocationEvent,
    "location_constraint": LocationConstraint,
    "location_transition_absence": LocationTransitionAbsence,
    "spatial_placement": SpatialPlacement,
    "measured_content_change": MeasuredContentChange,
    "mixture_evidence": MixtureEvidence,
    "container_content": ContainerContent,
    "container_capacity_inquiry": ContainerCapacityInquiry,
    "container_capacity_observation": ContainerCapacityObservation,
    "totality_transfer": TotalityTransfer,
    "totality_event": TotalityEvent,
    "semantic_graph_node": SemanticGraphNode,
    "semantic_graph_edge": SemanticGraphEdge,
}


def is_batch_fact(name: str) -> bool:
    """Recognize every emitted BatchEvidence subtype by its registered YAML name."""
    cls = _FACT_CLASSES.get(name)
    return cls is not None and issubclass(cls, BatchEvidence)


@dataclass
class Match:
    rule: PatternRule
    slots: dict[str, Unit]
    consumed: tuple[int, ...]  # uids of consumed units (the match span)
    specificity: tuple[int, int, int] = (0, 0, 0)
    token_units: dict[tuple[int, ...], tuple[Unit, ...]] | None = field(
        default=None, compare=False, repr=False
    )
    sub_sense_narrowings: dict[int, tuple[str, ...]] = field(
        default_factory=dict, compare=False, repr=False
    )

    def phrase_assertion(self) -> bool:
        """Does this reading capture a whole proposition as opaque phrases?"""
        return bool(self.rule.emits) and all(
            e.fact in {"atom", "verbal_relation", "quantified"} for e in self.rule.emits
        ) and any(isinstance(value, tuple) for value in self.slots.values())

    def incidental_units(self) -> set[int]:
        """Skippables captured inside a phrase, never explicitly claimed literals."""
        return {
            unit.uid for value in self.slots.values() if isinstance(value, tuple)
            for unit in value if unit.sense() in SKIPPABLE_SENSES
        }


_trace_positions = ContextVar("trace_pattern_positions", default=False)


@contextmanager
def trace_pattern_positions() -> Iterator[None]:
    """Keep token-to-input evidence for an authoring trace in this request."""
    flag = _trace_positions.set(True)
    try:
        yield
    finally:
        _trace_positions.reset(flag)


@dataclass
class RuleMatchResult:
    match: Match
    facts: list[Fact] = field(default_factory=list)


def looks_third_person_singular(fold: str) -> bool:
    """Does this verb surface carry the -s AGREEMENT suffix?

    `bare_form` reads `fold == lemma` as "uninflected", which is only ever as
    good as the lemma data: a verb whose 3sg form is registered as its OWN
    lemma (no mapping to the bare form) passes the test while being the most
    inflected form there is. 71 such verbs are in the lexicon today -- 'lives'
    among them -- so "Rochelle lives in Europe" minted a UNIVERSAL over the
    class 'rochelle' from a ground sentence about one named individual.

    So test the SUFFIX too, and fail closed. An English bare form ending in a
    single 's' is essentially nonexistent: the real ones double it or sit on a
    Latin stem ('pass', 'discuss', 'possess', 'focus', 'bus'), both excluded
    here. Refusing is monotone-safe -- it mints FEWER universals, never more.
    """
    return (
        len(fold) > 3
        and fold.endswith("s")
        and not fold.endswith(("ss", "us"))
    )


def is_past_participle_form(fold: str, lemma: str, reg: Registry) -> bool:
    """Productive participles and explicitly declared invariant forms."""
    entry = reg.lexicon.get(fold)
    return bool(entry and entry.verb and entry.verb.past_participle) or (
        fold.endswith(("ed", "en")) and fold != lemma)


def is_bare_verb_form(fold: str, lemma: str) -> bool:
    """Whether one analyzed verb surface supplies bare-form evidence.

    Kept public so the authoring-only generator and the runtime matcher use
    one structural definition.  Lexical lemma declarations still come from
    packs; the suffix check only fails closed when that declaration is absent.
    """

    # Condensation keeps a particle on the unit surface (``pick up``) while
    # the lexical lemma remains the head verb (``pick``). Agreement belongs
    # to that first word, so test it rather than rejecting every valid bare
    # particle verb merely because the complete folded surface differs.
    head = fold.split(" ", 1)[0]
    return (fold == lemma or head == lemma) and not looks_third_person_singular(
        head
    )


def is_finite_verb_form(fold: str, lemma: str, reg: Registry | None = None) -> bool:
    """Whether a verb surface can head a finite matrix clause.

    Lexical finiteness on the head distinguishes irregular participles
    from past forms. The productive fallback excludes bare progressive
    forms. Simple past remains admitted because
    regular ``-ed`` is ambiguous between finite past and participial form
    without an auxiliary; the surrounding rule owns that distinction.
    """

    entry = reg.lexicon.get(fold) if reg is not None else None
    head = fold.split(" ", 1)[0]
    if entry is None and reg is not None and " " in fold:
        entry = reg.lexicon.get(head)
    if entry is not None and entry.verb is not None and entry.verb.finite is not None:
        return entry.verb.finite
    return not (head.endswith("ing") and head != lemma)


def matches_simple_tense(token: MatchToken, surface: str, reg: Registry) -> bool:
    perspective = logic_perspective(surface, reg, singular=token.singular_finite)
    return perspective is not None and token.simple_tense in ("either", perspective)


def is_singular_finite_form(fold: str, lemma: str, reg: Registry) -> bool:
    """A bare plural present cannot predicate an event of a single name."""
    head = fold.split(" ", 1)[0]
    return is_finite_verb_form(fold, lemma, reg) and (
        not is_bare_verb_form(fold, lemma)
        or reg.word_in_category(fold, "invariant_past_verb")
        or reg.word_in_category(fold, "past_tense_clause_verb")
        or (
            " " in fold
            and (
                reg.word_in_category(head, "invariant_past_verb")
                or reg.word_in_category(head, "past_tense_clause_verb")
            )
        )
    )


def proportional_delta_is_compatible(
    value: object, polarity: int | None
) -> bool:
    """Whether ``1 + value * polarity`` stays in its valid quantity domain."""

    return (
        isinstance(value, (int, float))
        and float(value) >= 0.0
        and polarity is not None
        and (polarity >= 0 or float(value) <= 1.0)
    )


def is_bare_referent(unit: Unit) -> bool:
    """No owner, modifier or instance label, including through a pronoun.

    A reference does not erase the identity restrictions on its antecedent.
    Cyclic or unresolved references cannot establish a bare individual.
    """
    seen = set()
    while id(unit) not in seen:
        seen.add(id(unit))
        if any(unit.features.get(key) is not None for key in ("qualifier", "owner", "label")):
            return False
        if unit.sense() != "pronoun":
            return True
        targets = [ob.target for ob in unit.obligations()
                   if ob.need == "refers" and ob.met and isinstance(ob.target, Unit)]
        if len(targets) != 1:
            return False
        unit = targets[0]
    return False


def _nominal_form(unit: Unit, token: MatchToken, reg: Registry) -> bool:
    return any(reg.unit_in_category(unit, cat) for cat in token.nominal_categories)


def _slot_ok(unit: Unit, token: MatchToken, reg: Registry) -> bool:
    # Keep the written argument in the match. Test all nominal restrictions,
    # including the modifier, against the actual linked head.
    if token.resolved_subject and unit.sense() == "pronoun":
        if not (unit.features.get("relative_subject")
                or reg.unit_in_category(unit, "nonpersonal_subject_pronoun")):
            return False
        targets = [o.target for o in unit.obligations() if o.need == "refers"]
        if len(targets) != 1 or not isinstance(targets[0], Unit) or targets[0].sense() != "noun":
            return False
        if not reference_from_unit(unit).resolved:
            return False
        unit = targets[0]
    if (
        token.common_noun_cat is not None
        and unit.sense() == "noun"
        and not _unit_in_category(unit, token.common_noun_cat, reg)
    ):
        # A proper name (or resolved pronoun) is independently referential;
        # only a common noun needs the rule's positive semantic-role license.
        return False
    if token.single_word and len(unit.words) != 1:
        # OPT-IN (schemas.MatchToken.single_word): condensation preserves the
        # original words on the merged Unit, so this structurally refuses
        # particle/perfect verbs without naming either vocabulary class.
        return False
    if token.present_participle:
        fold = unit.features.get("fold") or ""
        if not fold.endswith("ing") or fold == _lemma_of(unit):
            # OPT-IN (schemas.MatchToken.present_participle): an active
            # reduced relative needs non-finite -ing morphology. Requiring
            # an actual lemma change prevents a bare lemma such as "sing"
            # from masquerading as participial syntax by suffix alone.
            return False
    if token.past_participle:
        fold = unit.features.get("fold") or ""
        if not is_past_participle_form(fold, _lemma_of(unit), reg):
            # OPT-IN (schemas.MatchToken.past_participle): a direct passive
            # needs productive participial morphology or an explicit lexical
            # declaration. Bare suffix lookalikes remain excluded.
            return False
    if token.simple_tense and (unit.features.get("perfect_auxiliary")
                               or not matches_simple_tense(token, unit.surface, reg)):
        return False
    if token.singular_finite and not is_singular_finite_form(
        unit.features.get("fold") or "", _lemma_of(unit), reg
    ):
        return False
    if token.bare_form and not is_bare_verb_form(
        unit.features.get("fold") or "",
        _lemma_of(unit),
    ):
        # OPT-IN (schemas.MatchToken.bare_form): only the verb's BARE form —
        # plural agreement is the structural generic-vs-ground signal after a
        # bare-plural subject ("Writers CREATE" ∀ vs "Mary CREATES" ground)
        return False
    if token.finite_form and not is_finite_verb_form(
        unit.features.get("fold") or "",
        _lemma_of(unit),
        reg,
    ):
        return False
    if token.unpossessed and unit.features.get("owner") is not None:
        return False
    if token.class_only and (unit.sense() != "noun" or any(
        unit.features.get(key) is not None for key in ("owner", "label")
    )):
        return False
    if token.labeled and (not unit.features.get("label") or unit.features.get("qualifier")):
        return False
    if token.bare and not is_bare_referent(unit):
        # OPT-IN (schemas.MatchToken.bare, default False — every pre-existing
        # slot is byte-identical): a compound noun keeps its HEAD's lemma, so a
        # category gate cannot tell "the dot product" from "the product". An
        # operation-naming slot sets `bare: true` to demand the head itself.
        return False
    if token.count_noun and (unit.sense() != "noun" or _lemma_of(unit) not in reg.singular_to_plural):
        return False
    if token.uncounted and unit.features.get("value_kind") is not None:
        return False
    if token.counted and not (
        unit.sense() == "noun"
        and (unit.features.get("value_kind") == "count"
             or token.attributive_unit and unit.features.get("value_kind") == "attributive_count")
    ):
        # OPT-IN (schemas.MatchToken.counted): category membership alone
        # admits the bare noun because a condensed count keeps its noun lemma.
        # Require the counted-unit structure as an independent gate.
        return False
    if token.possessed and not (
        unit.sense() == "noun" and unit.features.get("owner")
    ):
        # OPT-IN (schemas.MatchToken.possessed): category membership follows
        # the merged noun's lemma, so it otherwise also admits the bare head.
        # Require the independently represented possessive owner.
        return False
    if token.qualified and not (
        unit.sense() == "noun"
        and unit.features.get("qualifier") is not None
        and (
            unit.features.get("value_kind") != "attributive_count"
            or token.attributive_counted or token.attributive_unit
        )
    ):
        # OPT-IN (schemas.MatchToken.qualified): category membership follows
        # a merged noun's head lemma, so it otherwise also admits the bare
        # head. Require the independently represented qualifier.
        return False
    if (token.counted or token.type == "counted") and unit.features.get("value") == 1:
        entry = reg.lexicon.get(_lemma_of(unit))
        if entry is not None and entry.number == "plural":
            return False
    if token.attributive_counted and not (
        unit.sense() == "noun"
        and (unit.features.get("value_kind") == "attributive_count"
             or (token.allow_head_count and unit.features.get("value_kind") == "count"
                 and isinstance(unit.features.get("attributive_value"), (int, float))
                 and unit.features.get("number") == (
                     "singular" if unit.features.get("value") == 1 else "plural")))
        and isinstance(unit.features.get("value"), (int, float))
        and unit.features.get("qualifier") is not None
        and reg.measure_applies_to_holder(
            unit.features.get("attributive_unit") or unit.features["qualifier"],
            _lemma_of(unit),
        )
    ):
        # Numeric noun modifiers are structural, but their meaning is still
        # pack-owned: "100-page book" is licensed only when the qualifier is
        # a declared measure of the head noun.  An equally shaped
        # "100-rabbit book" remains unread.
        return False
    if token.qualifier_cat is not None and not reg.word_in_category(
        unit.features.get("qualifier", ""), token.qualifier_cat
    ):
        return False
    if token.qualifier_cat and not token.counted and "value" not in unit.features:
        from .reporting_periods import compatible_period_modifier
        if not compatible_period_modifier(unit.features["qualifier"], _lemma_of(unit), reg):
            return False
    if token.counted and token.qualifier_cat and reg.word_in_category(
            unit.features.get("qualifier", ""), "precardinal_attribute"):
        qualifier = unit.features["qualifier"]
        preceding = []
        for word in unit.words:
            if word.surface.casefold() == qualifier:
                break
            preceding.append(word.surface.casefold())
        if any(not reg.word_in_category(word, "article") for word in preceding):
            return False
    if token.all_qualifiers:
        # The ordinary qualifier gate names one modifier. Head projections
        # additionally opt in to checking the complete reference description.
        qualifiers = reference_from_unit(unit).qualifiers
        if not qualifiers or any(
            not reg.word_in_category(qualifier, token.qualifier_cat)
            for qualifier in qualifiers
        ):
            return False
    if (
        token.number is not None
        and unit.features.get("number") != token.number
    ):
        return False
    if (token.multiplier_cat and unit.features.get("value_kind") == "multiplier"
            and len(unit.words) == 1
            and not reg.word_in_category(unit.features["fold"], token.multiplier_cat)):
        return False
    if token.standalone and unit.sense() == "noun":
        # A condensed count ("6 marbles") deliberately retains
        # value_kind=count, so it satisfies the broad `number` type. Elided
        # scalar constructions opt out of that reading without constraining
        # how many source words formed the standalone number itself.
        return False
    if token.integer:
        value = unit.features.get("value")
        if not isinstance(value, (int, float)) or not value.is_integer():
            return False
    if token.word_form:
        if not any(ch.isalpha() for ch in unit.surface):
            return False
    if token.value_positive:
        value = unit.features.get("value")
        if not isinstance(value, (int, float)) or not 0 < magnitude(value) < float("inf"):
            return False
    if token.value_min is not None:
        value = unit.features.get("value")
        if not isinstance(value, (int, float)) or magnitude(value) < token.value_min:
            return False
    if token.value_max is not None:
        value = unit.features.get("value")
        if not isinstance(value, (int, float)) or magnitude(value) > token.value_max:
            return False
    if token.fraction_within_whole:
        value = unit.features.get("value")
        if not (
            isinstance(value, (int, float))
            and 0.0 <= magnitude(value) <= 1.0
        ):
            return False
    if token.fraction_proper:
        value = unit.features.get("value")
        if not isinstance(value, (int, float)):
            return False
        value = magnitude(value)
        endpoints = token.allow_percent_endpoints and unit.features.get("percent")
        if not (0.0 < value < 1.0 or (endpoints and value in (0.0, 1.0))):
            return False
    if (
        token.word_fraction_within_whole
        and unit.features.get("value_kind") == "fraction"
        and not unit.features.get("percent")
    ):
        value = unit.features.get("value")
        if not (
            isinstance(value, (int, float))
            and 0.0 <= magnitude(value) <= 1.0
        ):
            return False
    if token.fraction_positive:
        value = unit.features.get("value")
        if not (
            isinstance(value, (int, float)) and magnitude(value) > 0.0
        ):
            return False
    if token.type is not None:
        t = token.type
        sense = unit.sense()
        kind = unit.features.get("value_kind")
        if t == "scale_label":
            return kind == "scale_label"
        if t == "ordinal":
            return kind == "ordinal"
        if t == "number":
            return kind == "count"
        if t == "ratio" and kind == "multiplier":
            return True
        if t in {"fraction", "ratio"}:
            # A declared plural fraction surface ("fifths") is an
            # incomplete phrase until numbers.py merges an explicit word
            # count with it ("two fifths"). Singular forms and completed
            # counted forms remain ordinary fractions.
            return kind == "fraction" and not unit.features.get(
                "requires_count"
            )
        if t == "percent":
            # mining candidate discounted-purchase-totals: the PERCENT
            # subset of fraction tokens only — numbers.py sets the
            # `percent` feature exclusively for "%"/"percent" surface
            # forms, never for word fractions ("half", "one third"), so
            # "half off" structurally cannot satisfy this slot the way
            # "50% off" does. Keeps the discount rules structurally
            # disjoint from every existing fraction-consuming rule (the
            # relation rules read plain `type: fraction` under a
            # completely different trailing literal — "more"/"fewer"/"as
            # many as", never "off"/"discount" — so there is no overlap
            # even before this narrower gate).
            return kind == "fraction" and bool(unit.features.get("percent"))
        if t == "multiplier":
            return kind == "multiplier"
        if t == "nonunit_multiplier":
            value = unit.features.get("value")
            return (
                kind == "multiplier"
                and isinstance(value, (int, float))
                and float(value) != 1.0
            )
        if t == "formula":
            # a CHEMICAL FORMULA token (numbers.py `_FORMULA`, validated
            # against the element table). Disjoint from every scalar slot type
            # on the same argument as `point` and `date`: it carries no value.
            return kind == "formula"
        if t == "date":
            # an ISO date token (numbers.py _ISO_DATE). Disjoint from every
            # scalar slot type by construction: a date unit carries no `value`,
            # and a valued unit is never value_kind "date".
            return kind == "date"
        if t == "point":
            # a COORDINATE TUPLE ("(3,4)") — numbers.py's _TUPLE. Disjoint from
            # every scalar slot type by construction: a tuple unit carries no
            # `value`, and a valued unit is never value_kind "tuple".
            return kind == "tuple"
        if t == "name":
            # a RESOLVED pronoun satisfies a name slot (it denotes its
            # antecedent); an unresolved one never does (definitive-or-decline)
            if sense == "pronoun":
                return any(
                    ob.need == "refers" and ob.met for ob in unit.obligations()
                )
            return sense == "name"
        if t == "noun":
            return sense == "noun"
        if t == "preposition":
            return sense == "preposition"
        if t == "proper_name":
            # NAME sense only — no resolved-pronoun path (schemas.SLOT_TYPES:
            # a pronoun subject is definite reference, and the bare-plural
            # universal rule must never read "They are dogs" as a generic)
            if token.plural_class:
                word = unit.surface.casefold()
                if sense == "name" and _naive_singular(word) != word:
                    return True
                if token.allow_bare_plural:
                    return (
                        sense == "noun"
                        and unit.features.get("number") == "plural"
                        and unit.features.get("owner") is None
                        and unit.features.get("qualifier") is None
                        and kind != "count"
                    )
                return False
            return sense == "name"
        if t == "bare_plural":
            # a plural noun that can head a GENERIC (schemas.SLOT_TYPES):
            # possessive-merged, attribute-merged and COUNT-merged units all
            # refuse — "Three dogs are pets" is three particular dogs, and
            # merge-count leaves exactly a plural noun unit behind
            return (
                sense == "noun"
                and unit.features.get("number") == "plural"
                and unit.features.get("owner") is None
                and unit.features.get("qualifier") is None
                and kind != "count"
            )
        if t == "generic_plural":
            # The modifier-preserving sibling of `bare_plural`: a generic
            # class may be a compound ("head teachers"), but never a
            # possessive phrase or a numerically bounded group ("three
            # teachers"). The emitter uses `.qualified` to retain the full
            # class key rather than this unit's bare head lemma.
            return (
                sense == "noun"
                and unit.features.get("number") == "plural"
                and unit.features.get("owner") is None
                and kind != "count"
            )
        if t == "entity":
            if token.nominal_categories and _nominal_form(unit, token, reg):
                return True
            # anything that can HOLD a quantity: a name, a common noun
            # ("the factory"), or a resolved pronoun
            if sense == "pronoun":
                if any(ob.need == "refers" and ob.met for ob in unit.obligations()):
                    return True
                options = unit.features.get("actor_options", ())
                return bool(token.open_actor_of and len(options) > 1 and all(
                    ref.resolved and (target.sense() == "name" or reg.unit_in_category(target, token.common_noun_cat))
                    for ref, target in options
                ))
            return sense in ("name", "noun")
        if t == "possessed":
            # a noun merged from "OWNER 's NOUN" (condense.py merge-
            # possessive tags it with an `owner` feature) — structural
            # possessive 's, never a bare common noun or a plain name
            return sense == "noun" and unit.features.get("owner") is not None
        if t == "qualified":
            # a noun merged from ADJECTIVE+NOUN or NOUN+NOUN (condense.py
            # merge-attribute / merge-compound tags it with a `qualifier`
            # feature) — "coconut trees", "red apples"; a bare noun with no
            # attributive modifier never matches (increment 34 mirror of
            # `possessed`)
            return (
                sense == "noun"
                and unit.features.get("qualifier") is not None
                and (
                    kind != "attributive_count"
                    or token.attributive_counted
                )
            )
        if t == "plural":
            return (
                sense == "noun"
                and unit.features.get("number") == "plural"
                # A numeric hyphen modifier is a semantic restriction, not a
                # transparent plural surface. It needs a rule that explicitly
                # opts into `attributive_counted`; otherwise "four-minute
                # songs" could query all songs while silently dropping four.
                and kind != "attributive_count"
            )
        if t == "common_noun":
            # mining candidate conjunct-comparative-quantities: a BARE
            # common-noun holder — sense noun, no `owner` (never a
            # possessive-merged noun, `possessed`'s own tag), no
            # `qualifier` (never an attribute-merged noun, `qualified`'s
            # own tag), not plural (the plural-combined ask family's own
            # territory). Structurally disjoint from `possessed`/
            # `qualified`/`name` by construction — see SLOT_TYPES' comment.
            return (
                sense == "noun"
                and unit.features.get("owner") is None
                and unit.features.get("qualifier") is None
                and unit.features.get("number") != "plural"
            )
        if t == "counted":
            return sense == "noun" and (kind == "count" or (
                token.singleton_event_of is not None and "event_singleton" in unit.features))
        if t == "verb":
            return sense == "verb"
        if t == "nonstate_verb":
            # an EVENT verb: verb-sensed and not in the structural
            # `non_event_verb` category. `state` inherits that category, while
            # copular forms that must stay out of event readers need not gain
            # arithmetic holding semantics. BOTH fold and lemma are checked:
            # categories may list surface forms or canonical forms.
            return sense == "verb" and not (
                reg.word_in_category(
                    unit.features.get("fold", ""), "non_event_verb"
                )
                or reg.word_in_category(
                    unit.features.get("lemma", ""), "non_event_verb"
                )
            )
        if t == "auxiliary":
            return sense == "auxiliary"
        if t == "modal":
            # increment 14 split 'modal' (can/could/will/would/should/may/
            # might/must) from 'auxiliary' precisely so factual asks
            # (auxiliary-gated) exclude it and a capacity ask (budget ÷
            # unit price) can claim the modal token structurally.
            return sense == "modal"
        if t == "future_modal":
            # mining candidate will-tense-asks: an ordinary factual ask's
            # aux slot ALSO accepts the future/conditional modal pair
            # (will/would, the `future_modal` category — packs/core-
            # english/categories/core.yaml) alongside the plain auxiliary
            # (do/does/did) it already matched. The other 6 modal-sense
            # words (can/could/should/may/might/must — capacity/
            # hypothetical modals) are NOT in `future_modal`, so they stay
            # excluded here exactly as before: the increment-14 kirsty
            # lesson (a wanted/hypothetical purchase is not a purchase)
            # cannot recur through this slot.
            if sense == "auxiliary":
                return True
            if sense == "modal":
                word = unit.features.get("lemma", unit.features.get("fold", ""))
                return reg.word_in_category(word, "future_modal")
            return False
        if t == "pronoun":
            return sense == "pronoun"
        if t == "word":
            return sense not in (None, "punct")
        if t == "adjective":
            return sense == "adjective"
        return False
    assert token.cat is not None
    return reg.unit_in_category(unit, token.cat)


def _referential_slot_ok(
    units: list[Unit],
    index: int,
    unit: Unit,
    token: MatchToken,
    reg: Registry,
) -> bool:
    """Check the opt-in surface-reference boundary for one matched slot."""

    if not token.referential or (token.nominal_categories and _nominal_form(unit, token, reg)):
        return True
    if unit.sense() in {"name", "pronoun"}:
        return True
    if unit.sense() != "noun" and not (
        unit.sense() is None and "noun" in unit.features.get("senses", ())
    ):
        return False
    qualifier = unit.features.get("qualifier")
    if (
        token.determinerless_category is not None
        and (
            reg.word_in_category(
                _lemma_of(unit), token.determinerless_category
            )
            or (
                isinstance(qualifier, str)
                and reg.word_in_category(
                    qualifier, token.determinerless_category
                )
            )
        )
    ):
        if unit.features.get("owner"):
            return False
        if index > 0:
            predecessor = units[index - 1]
            predecessor_fold = predecessor.features.get("fold", "")
            if (
                predecessor.sense() == "article"
                or reg.word_in_category(
                    predecessor_fold, "possessive_determiner"
                )
            ):
                return False
    if unit.features.get("owner"):
        return True
    # A productive index label makes a common-noun entity specific without
    # an article: "team A", "jar B", and "period 3" identify one member of
    # the named series. The label is structural condense output, not a
    # lexical exception, and is already part of relation identity.
    if unit.features.get("label"):
        return True
    if unit.features.get("value_kind") == "count":
        return True
    # Bare plural noun phrases are grammatically complete arguments and can
    # name a comparison class ("twice as many nickels as dimes"). The
    # determiner requirement is for otherwise-unanchored singular common
    # nouns such as "as pencil" or "in garden".
    if unit.features.get("number") == "plural" and not token.determined_plural:
        return True
    lemma = _lemma_of(unit)
    if (
        token.bare_reference_category is not None
        and (token.bare_reference_category != "bare_pp_object"
             or not reg.word_in_category(lemma, "means_noun")
             or index > 0 and reg.word_in_category(
                 units[index - 1].features.get("fold", ""), "bare_means_marker"))
        and (
            reg.word_in_category(lemma, token.bare_reference_category)
            or (
                isinstance(qualifier, str)
                and reg.word_in_category(
                    qualifier, token.bare_reference_category
                )
            )
        )
    ):
        return True
    if index <= 0:
        return False
    predecessor = units[index - 1]
    fold = predecessor.features.get("fold", "")
    return (
        predecessor.sense() == "article"
        or (token.type == "entity" and predecessor.sense() == "name"
            and reg.word_in_category(lemma, "quantity_site_location"))
        or reg.word_in_category(fold, "possessive_determiner")
    )


def is_referential_entity(
    reading: Reading,
    unit: Unit,
    reg: Registry,
    *,
    bare_reference_category: str | None = None,
) -> bool:
    """Apply the matcher's entity-reference boundary outside a rule match.

    Discourse grouping needs to decide whether a prior common-noun subject
    denotes one recoverable entity.  Reusing this entry point keeps articles,
    possessives, labels, counted references, plurals, and declared bare
    exceptions aligned with ``MatchToken(referential=True)`` rather than
    growing a second hand-copied definition in ``document.py``.
    """

    try:
        index = reading.units.index(unit)
    except ValueError:
        return False
    return _referential_slot_ok(
        reading.units,
        index,
        unit,
        MatchToken(
            slot="entity",
            type="entity",
            referential=True,
            bare_reference_category=bare_reference_category,
        ),
        reg,
    )


_MEASURE_ANAPHOR_UNRESOLVED = "$anaphor:measure-unresolved$"


def _lemma_of(unit: Unit) -> str:
    # an elided measure-noun anaphor ("12 yellow ONES" — mining candidate
    # measure-noun-anaphor, condense.py's merge-measure-anaphor) speaks AS
    # the antecedent document.py's `_bind_measure_anaphor` resolved it to;
    # unresolved leaves the SAME reserved sentinel learn.py's own `_lemma`
    # falls back to — this compound's own fold ("yellow ones") is never a
    # real measure name, and its stale `lemma` feature (senses.py's
    # fallback assignment for every lexicon word, pronouns included) is
    # the anaphor's OWN word, not the antecedent — using either would be a
    # silent wrong, not a decline.
    if unit.features.get("measure_anaphor"):
        antecedent_lemma = unit.features.get("antecedent_lemma")
        return antecedent_lemma if antecedent_lemma is not None else _MEASURE_ANAPHOR_UNRESOLVED
    # a pronoun whose `refers` bound cross-sentence speaks AS its antecedent
    if unit.sense() == "pronoun":
        for ob in unit.obligations():
            if ob.need == "refers" and ob.met and isinstance(ob.target, Unit):
                reference = reference_from_unit(unit)
                if reference.resolved:
                    return reference.head
    return unit.features.get("lemma", unit.features.get("fold", unit.surface.lower()))


def verb_frames(verb: Unit, reg: Registry, frame_categories=()):
    """Select the same lexical frames for reading, sense resolution and projection."""
    # The surface can carry a role that the bare lemma does not. Only a
    # condensed auxiliary and participle need a separate lemma lookup.
    surface = verb.surface.casefold()
    frames = reg.selectional_frames(surface, frame_categories)
    if not frames and len(verb.words) > 1 and surface not in reg.lexicon:
        frames = reg.selectional_frames(_lemma_of(verb), frame_categories)
    return frames


def _role_is_proper_name(unit: Unit, reg: Registry) -> bool:
    """Whether a semantic role denotes a proper name, directly or by reference."""

    if _slot_ok(unit, MatchToken(slot="role", type="proper_name"), reg):
        return True
    if unit.sense() != "pronoun":
        return False
    return any(
        ob.need == "refers"
        and ob.met
        and isinstance(ob.target, Unit)
        and _slot_ok(
            ob.target,
            MatchToken(slot="role", type="proper_name"),
            reg,
        )
        for ob in unit.obligations()
    )


def _unit_in_category(unit: Unit, category: str, reg: Registry) -> bool:
    """Use resolved references unless the category requires overt forms."""

    if category in reg.surface_only_categories:
        return reg.unit_in_category(unit, category)
    subs = unit.sub_senses()
    if subs:
        lemma = _lemma_of(unit)
        fold = unit.features.get("fold", unit.surface.casefold())
        forms = (lemma, fold) if lemma != fold else (fold,)
        return any(
            reg.word_in_category(form, category, sub_sense=sub)
            for sub in subs
            for form in forms
        )
    return reg.word_in_category(
        _lemma_of(unit), category
    ) or reg.word_in_category(
        unit.features.get("fold", unit.surface.casefold()), category
    )


def _category_roles_overlap(left: Unit, right: Unit, reg: Registry) -> bool:
    """Whether unqualified noun roles are a declared category/member pair."""

    if left.sense() != "noun" or right.sense() != "noun":
        return False
    left_ref, right_ref = reference_from_unit(left), reference_from_unit(right)
    if (left_ref.head == right_ref.head and left_ref.described
            and right_ref.described and left_ref != right_ref):
        return False
    left_label = left.features.get("label")
    right_label = right.features.get("label")
    if left_label and right_label and left_label != right_label:
        return False
    left_owner = left.features.get("owner")
    right_owner = right.features.get("owner")
    if left_owner and right_owner and left_owner != right_owner:
        return False
    return reg.category_terms_overlap(_lemma_of(left), _lemma_of(right))


def _span_article_units(span: tuple, reading) -> list[tuple]:
    """(article_unit, successors) pairs for a span — its INTERNAL articles
    plus any article on its physical LEADING EDGE. The pre-token skip loop
    advances past leading skippables before a span starts capturing ("is A
    dog" — the article sits between the consumed lit and span[0]), so a
    span-internal scan alone misses exactly the copular construction; the
    walk-back over skippable predecessors is the blocks_skipped precedent."""
    pairs = []
    for i, u in enumerate(span):
        if u.sense() == "article":
            pairs.append((u, span[i + 1:]))
    if reading is not None and span:
        first = span[0]
        idx = next(
            (k for k, u in enumerate(reading.units) if u is first), None
        )
        j = (idx or 0) - 1
        while idx is not None and j >= 0:
            u = reading.units[j]
            if u.sense() not in SKIPPABLE_SENSES:
                break
            if u.sense() == "article":
                pairs.append((u, span))
                break
            j -= 1
    return pairs


def definite_tails(span: tuple, reading, reg: Registry) -> tuple[str, ...]:
    """Keep the attachment of each definite article within a flat phrase."""
    return tuple(
        _canonical_phrase(tail)
        for article, tail in _span_article_units(span, reading)
        if reg.word_in_category(article.features.get("fold", ""), "definite_article")
        and tail
    )


def span_swallowed_indefinite(span: tuple, reading, reg: Registry) -> bool:
    """The span's phrase was INDEFINITE — an 'a'/'an' rode inside it or on
    its leading edge (dropped from the key either way, being skippable)."""
    return any(
        reg.word_in_category(u.features.get("fold", ""), "indefinite_article")
        for u, _tail in _span_article_units(span, reading)
    )


def resolution_templates(
    fields: Mapping[str, str | list[str]],
) -> Iterable[str]:
    """Yield scalar templates from an ask's scalar-or-list query fields."""
    for value in fields.values():
        if isinstance(value, str):
            yield value
        else:
            yield from value


def field_definite_common(ask, field: str, match, reading, reg: Registry) -> bool:
    """True when the ask FIELD's span carries a DEFINITE article (internal
    or leading-edge) whose next nominal — past adjectives and skippables —
    is a COMMON noun: the question phrase is a definite DESCRIPTION ('the
    football club'), which must never be satisfied by an indefinite premise
    (composition-design.md Phase 0). A definite-surfaced NAME ('the Emmet
    Building', 'the United Kingdom') is NOT a description — the article is
    part of the name's surface — so a name successor passes. Scoped to the
    one field: a definite article in the question's OTHER spans must not
    poison unrelated matches."""
    templates = list(
        resolution_templates(
            {field: ask.resolves.get(field, "")}
        )
    )
    for choice in ask.interpretations:
        templates.extend(
            resolution_templates(
                {field: choice.resolves.get(field, "")}
            )
        )
    tpl = " ".join(templates)
    for mm in _TEMPLATE.finditer(tpl):
        span = match.slots.get(mm.group(1))
        if not isinstance(span, tuple):
            continue
        for art, successors in _span_article_units(span, reading):
            if not reg.word_in_category(
                art.features.get("fold", ""), "definite_article"
            ):
                continue
            for nxt in successors:
                s = nxt.sense()
                if s in SKIPPABLE_SENSES or s == "adjective":
                    continue
                if s == "noun":
                    return True
                break
    return False


def qualified_render(words: list[str], lemma: str) -> str:
    """THE one definition of the qualified-phrase render: a unit's fold words
    with the head canonicalized to the lemma ('chocolate dogs' -> 'chocolate
    dog'). A multi-word lemma is a WHOLE-UNIT lemma, never a head replacement
    — merge-name (condense.py) sets a merged name's lemma to its full fold,
    and prepending the fold's other words again duplicated them ('Emmet
    Building' -> 'emmet emmet building') in every phrase key and query built
    from one. Four call sites shared the broken idiom (span capture, atom
    decomposition's lead nominal, {slot.qualified}, the fold's Membership);
    they all call this now."""
    if len(words) > 1 and " " not in lemma:
        return " ".join(words[:-1] + [lemma])
    return lemma


def _try_match_at(
    units: list[Unit],
    start: int,
    tokens: list[MatchToken],
    reg: Registry,
    slots: dict[str, Unit],
    consumed: list[int],
    *,
    followed_by_tokens: bool = False,
    token_units: dict[tuple[int, ...], tuple[Unit, ...]] | None = None,
    parent_path: tuple[int, ...] = (),
    offset: int = 0,
) -> int | None:
    """Match tokens against units from `start`; returns the next unit index
    after the match, or None. Skippable units may sit between tokens."""
    i = start
    for k, token in enumerate(tokens):
        path = (*parent_path, offset + k) if token_units is not None else ()
        if token.opt is not None:
            sub_slots = dict(slots)
            sub_consumed = list(consumed)
            sub_units = dict(token_units) if token_units is not None else None
            end = _try_match_at(units, i, token.opt, reg, sub_slots, sub_consumed,
                                followed_by_tokens=followed_by_tokens or k + 1 < len(tokens),
                                token_units=sub_units, parent_path=path)
            if (len(token.opt) == 1 and token.opt[0].role
                    and reg.grammatical_roles[token.opt[0].role].kind in {"article", "determiner"}):
                # The absence of a determiner is a real alternative. A
                # different or doubled determiner cannot take that branch
                # via the next token's ordinary skippable prefix.
                if (i < len(units) and units[i].sense() == "article"
                        and (end != i + 1 or end < len(units) and units[end].sense() == "article")):
                    return None
            if end is not None:
                slots.update(sub_slots)
                consumed[:] = sub_consumed
                if token_units is not None:
                    token_units.update(sub_units)
                i = end
            continue
        # A closed phrase owns its determiners. Starting inside the phrase
        # would erase an unauthorized leading word from its evidence.
        if token.elapsed_time and i and (
            token.at_start or units[i - 1].uid not in consumed
        ):
            # A coordinated prefix must immediately follow a token explicitly
            # matched by this clause. A floating retry cannot trim a modifier.
            return None
        if (token.elapsed_time and 0 < i < len(units)
                and reg.word_in_category(_lemma_of(units[i]), "conditional_consequent_marker")
                and any(
                    reg.word_in_category(_lemma_of(u), "conditional_subordinator")
                    or (
                        u.sense() == "conjunction"
                        and reg.word_in_category(u.features.get("fold", ""), "conditional_subordinator")
                    )
                    for u in units[:i]
                )):
            # The consequent of a condition supplies no chronological link.
            return None
        while i < len(units) and not (token.elapsed_time or token.temporal_adjunct or token.calendar_role) and units[i].sense() in SKIPPABLE_SENSES:
            if (
                token.lit is not None
                and token.consume_skipped
                and units[i].features.get("fold") in token.lit_options
            ):
                # a consume_skipped lit CLAIMS its skippable unit — the skip
                # stops here and the normal lit match below consumes it
                break
            i += 1
        if i >= len(units):
            return None
        if (
            token.blocks_skipped
            and i > 0
            and units[i - 1].sense() in SKIPPABLE_SENSES
            and reg.word_in_category(
                units[i - 1].features.get("fold", ""), token.blocks_skipped
            )
        ):
            # the token's PHYSICAL predecessor is a skippable unit of the
            # blocked category — the construction is not the one this rule
            # reads (the indefinite-existential gate). Checked against the
            # predecessor, NOT this attempt's own skip walk: match_all
            # floats, and a retry that starts AFTER the article would
            # otherwise never see it.
            return None
        # A possessive determiner may remain a separate unit even though the
        # noun already records it as owner. A possessed slot can consume the
        # pair only when that exact local link exists.
        anchor = i
        if (token.possessed and units[i].sense() == "pronoun" and i + 1 < len(units)
                and units[i + 1].features.get("owner_ref_uid") == units[i].uid):
            consumed.append(units[i].uid)
            i += 1
        if token.at_start and any(
            u.sense() not in SKIPPABLE_SENSES for u in units[:anchor]
        ):
            # OPT-IN anchor (schemas.MatchToken.at_start): nothing MEANINGFUL may
            # precede. Skippables stay invisible here exactly as they are to the
            # loop above — an anchor that tripped on a leading article would be a
            # different rule than the one the author wrote.
            return None
        if token.resolved_subject:
            # A nominal's article belongs to the same source occurrence.
            # A reference owns only its written subject. Never skip a second
            # determiner, conjunction or other prefix when replacing a noun.
            if i:
                if i != 1 or units[0].sense() != "article" or units[i].sense() != "noun":
                    return None
                consumed.append(units[0].uid)
        if token.article_on_qualifier:
            first = units[i].words[0].surface.casefold()
            has_article = i > 0 and units[i - 1].sense() == "article"
            if has_article and units[i - 1].uid not in consumed:
                return None
            if has_article != (units[i].features.get("qualifier") == first):
                return None
        if not _referential_slot_ok(units, i, units[i], token, reg):
            return None
        if (
            token.explicit_unit_fraction
            and units[i].features.get("value_kind") == "fraction"
            and units[i].features.get("fraction_lemma") is not None
            and units[i].features.get("fold") == units[i].features.get("fraction_lemma")
            and not reg.word_in_category(
                units[i].features.get("fold", ""), "bare_pre_determiner_fraction"
            )
            and not (i > 0 and units[i - 1].sense() == "article")
        ):
            return None
        if token.span:
            # OPT-IN phrase capture (schemas.MatchToken.span): bind a RUN of
            # units, GREEDY-LONGEST with backtracking — the longest capture
            # whose remainder still matches wins, so an inner copula stays
            # inside the phrase ("buildings that are tall" under a
            # `... {lit: are} ...` rule) unless the trailing tokens need it.
            # A FINAL span (nothing after it) must therefore run to the
            # sentence end: shorter captures only survive when the rest of
            # the sequence consumes what they leave, and an empty rest
            # consumes nothing — silently dropping a phrase TAIL would turn
            # exact-phrase matching into prefix matching, which is the
            # overclaim this flag exists to prevent.
            rest = tokens[k + 1:]
            stop = len(units)
            if token.calendar_role:
                from .calendar_evidence import calendar_statement
                assertion = calendar_statement(units, reg)
                if not assertion:
                    return None
                stop = assertion.split if token.calendar_role == "origin" else len(units) - 1
            if token.temporal_adjunct:
                stop = min(stop, i + MAX_TEMPORAL_UNITS)
            if token.elapsed_time:
                stop = min(stop, i + reg.elapsed_time_max_units)
            for end in range(stop, i, -1):
                captured = tuple(units[i:end])
                if token.calendar_role and end != stop:
                    break
                if token.temporal_adjunct and not temporal_phrase(captured, reg):
                    continue
                if token.elapsed_time and elapsed_time(captured, reg) is None:
                    continue
                if token.numeric_sequence and not _numeric_sequence(captured, token.numeric_sequence, reg):
                    continue
                if token.enumeration_cat:
                    members = _category_enumeration(
                        captured, token.enumeration_cat, reg,
                        counted=token.enumeration_counted,
                        shared_unit=token.enumeration_shared_unit,
                        qualified=token.enumeration_qualified,
                    )
                    if members is None or len(members) < token.enumeration_min_members:
                        continue
                    if token.enumeration_distinct_heads and len(set(members)) != len(members):
                        continue
                if not any(u.sense() not in SKIPPABLE_SENSES for u in captured):
                    continue  # a span must capture something meaningful
                # A closed elapsed phrase at the end of an optional group can
                # precede its parent's next token, e.g. subject [delay] verb.
                if not rest and not ((token.elapsed_time or token.temporal_adjunct) and followed_by_tokens) and any(
                    u.sense() not in SKIPPABLE_SENSES for u in units[end:]
                ):
                    continue  # final span: nothing meaningful may trail it
                if (token.span_blocks_infinitive_after and i and len(captured) >= 2
                        and _unit_in_category(units[i - 1], token.span_blocks_infinitive_after, reg)
                        and _unit_in_category(captured[0], "infinitival_marker", reg)
                        and "verb" in captured[1].senses()
                        and is_bare_verb_form(captured[1].features.get("fold", ""), _lemma_of(captured[1]))):
                    continue
                # An overt article introduces a nominal description, even
                # if its first modifier is also a verbal participle.
                if token.span_blocks_progressive and not (i and units[i - 1].sense() == "article"):
                    first = next((u for u in captured if u.sense() not in SKIPPABLE_SENSES), None)
                    if first is not None and "verb" in first.senses():
                        fold = first.features.get("fold") or ""
                        if fold.endswith("ing") and fold != _lemma_of(first):
                            continue
                if token.span_location:
                    place = location_restriction(captured, reg)
                    start = next((u for u in captured if u.sense() not in SKIPPABLE_SENSES), None)
                    whole = bool(place and start is place[0])
                    if (token.span_location == "exclude_whole" and start
                            and start.sense() == "preposition"
                            and _unit_in_category(start, "spatial_location_preposition", reg)):
                        continue
                    if token.span_location == "attached":
                        if not place or whole:
                            continue
                    elif (token.span_location == "whole") != whole:
                        continue
                if token.span_head_number:
                    # Keep the complete restriction in the key. A noun in
                    # a trailing PP does not control subject agreement.
                    head = None
                    for member in captured:
                        if member.sense() == "preposition":
                            break
                        if member.sense() not in SKIPPABLE_SENSES:
                            head = member
                    if token.span_requires_noun and (
                        head is None or head.sense() != "noun" or head.features.get("owner")
                        or head.features.get("number") != token.span_head_number
                        # A class must not end mid-restriction when a copula
                        # precedes two adjacent nominal spans.
                        or next(u for u in reversed(captured)
                                if u.sense() not in SKIPPABLE_SENSES).sense() == "preposition"
                    ):
                        continue
                    if (head is not None and head.sense() == "noun"
                            and head.features.get("number") not in (None, token.span_head_number)):
                        continue
                if token.span_blocks_values == "operators":
                    # A fraction in a reported proposition belongs to the
                    # embedded predicate. A free year or comparison count can
                    # also be part of prose. Neither supplies a numeric fact.
                    # Licensed particles have already joined the verb.
                    # An intervening unbound particle breaks the report.
                    reported = (i and captured[0].sense() == "complementizer"
                                and _unit_in_category(units[i - 1], "factive_report_verb", reg))
                    if not reported and any(
                        u.features.get("value_kind") in {"fraction", "multiplier"} for u in captured
                    ):
                        continue
                elif token.span_blocks_values and any(u.features.get("value_kind") for u in captured):
                    continue
                if token.span_blocks_counted and any(
                    (
                        u.sense() == "noun" and (
                            "value" in u.features or str(u.features.get("label", "")).isdecimal()
                        )
                    )
                    or (
                        u.sense() == "value"
                        and u.features.get("value_kind") == "count"
                        and any(
                            ob.need == "quantifies" and ob.met and isinstance(ob.target, Unit)
                            for ob in u.obligations()
                        )
                    )
                    for u in captured
                ):
                    # An indexed head also carries a numeric operand. A
                    # prose span would render its trailing index as the head
                    # lemma and collapse two independently identified groups.
                    continue
                blocked_cats = (
                    [token.span_blocks] if isinstance(token.span_blocks, str)
                    else (token.span_blocks or [])
                )
                # both the lemma AND the fold are checked: an anaphora-
                # RESOLVED pronoun's lemma is its antecedent ('either' ->
                # 'rex'), so a lemma-only check waves the blocked word
                # through; the fold is the folded SURFACE and survives
                # resolution. (Every negation-block user has fold == lemma,
                # so this widening changes nothing for them.)
                # Root-sense and sense-typed category refusals follow the
                # selected part of speech: a resolved preposition ('for', 'in',
                # 'near') must not be rejected as a conjunction or verb
                # particle, while an unresolved unit with a blocked candidate
                # still fails closed.
                def _blocked_by(unit: Unit, cat: str) -> bool:
                    cat_root = reg.root_sense(cat)
                    if cat_root == cat:
                        return cat in unit.senses()
                    u_sense = unit.sense()
                    if u_sense is not None and cat_root is not None and u_sense != cat_root:
                        return False
                    return (
                        reg.word_in_category(_lemma_of(unit), cat)
                        or reg.word_in_category(unit.features.get("fold", ""), cat)
                    )

                if blocked_cats and any(
                    _blocked_by(u, c)
                    for u in captured for c in blocked_cats
                ):
                    # a blocked word (e.g. a negation) may NEVER be swallowed
                    # into a phrase — negation is read structurally by an
                    # explicit token or not at all. No shorter fallback that
                    # silently drops the tail: the guard above already keeps
                    # final spans full-length, and a non-final shorter capture
                    # still re-checks this condition on ITS OWN contents.
                    continue
                sub_slots = dict(slots)
                sub_consumed = list(consumed) + [u.uid for u in captured]
                sub_units = dict(token_units) if token_units is not None else None
                tail = _try_match_at(units, end, rest, reg, sub_slots, sub_consumed,
                                     followed_by_tokens=followed_by_tokens, token_units=sub_units,
                                     parent_path=parent_path, offset=offset + k + 1)
                if tail is None:
                    continue
                sub_slots[token.slot] = captured  # type: ignore[assignment]
                slots.update(sub_slots)
                consumed[:] = sub_consumed
                if token_units is not None:
                    token_units.update(sub_units)
                    token_units[path] = captured
                return tail
            return None
        unit = units[i]
        if token.lit is not None:
            # `lit_options` is a one-element tuple for a scalar literal, so an
            # alternation takes the identical path (schemas.MatchToken)
            if unit.features.get("fold") not in token.lit_options:
                return None
            if token.capture_role and unit.sense() != token.capture_role:
                return None
            if token.cat and not reg.word_in_category(unit.features["fold"], token.cat):
                return None
        elif not _slot_ok(unit, token, reg):
            return None
        if token.slot is not None:
            name = token.slot
            if name in slots and (
                isinstance(slots[name], tuple)  # a span slot never re-binds
                or reference_from_unit(slots[name]) != reference_from_unit(unit)
            ):
                return None  # repeated slot must bind the same lemma
            slots[name] = unit
        if token_units is not None:
            token_units[path] = (unit,)
        if token.lookahead:
            return i if consumed else None
        consumed.append(unit.uid)
        i += 1
    return i


def match_sequence(
    reading: Reading, tokens: list[MatchToken], reg: Registry
) -> Match | None:
    """First (leftmost) match of a token sequence anywhere in the sentence."""
    matches = match_all(reading, tokens, reg, limit=1)
    return matches[0] if matches else None


def _context_roles(prefix, tokens, slots, reg):
    """Borrow roles from the original clause without claiming any of its words."""
    if not prefix:
        return False
    roles = {"antecedent": prefix[-1]}
    if any(t.context_role != "antecedent" for t in tokens):
        # A single affirmative subject–predicate head controls its participle.
        # Additional predicates, negation, coordination and clause boundaries
        # prevent a unique attachment. Nominal and prepositional objects can vary.
        words = [u for u in prefix if u.sense() != "article"]
        if len(words) < 2:
            return False
        subject, predicate, *complements = words
        if (predicate.sense() != "verb"
                or not is_finite_verb_form(predicate.features["fold"], _lemma_of(predicate), reg)
                or not any(o.need == "subject" and o.target is subject for o in predicate.obligations())
                or any(not (u.sense() in {"noun", "name", "preposition"}
                            or u.sense() is None and "noun" in u.senses()) for u in complements)):
            return False
        roles.update(matrix_subject=subject, matrix_predicate=predicate)
    for token in tokens:
        unit = roles[token.context_role]
        if unit is None or unit not in prefix:
            return False
        index = prefix.index(unit)
        if (token.context_role == "antecedent" and index and prefix[index - 1].sense() == "conjunction"
                or not _slot_ok(unit, token, reg)
                or not _referential_slot_ok(prefix, index, unit, token, reg)
                or token.referential and not reference_from_unit(unit).resolved):
            return False
        slots[token.slot] = unit
    return True


def match_all(
    reading: Reading,
    tokens: list[MatchToken],
    reg: Registry,
    limit: int = 8,
    *,
    overlapping: bool = False,
    sentence_initial: bool = False,
) -> list[Match]:
    """All leftmost matches, non-overlapping unless explicitly requested.

    The default keeps compound-clause matching unchanged. Opt-in overlapping
    matching advances one unit after the previous match START, allowing one
    local rule to see both links in an adjacent chain such as N-P-N-P-N.
    """
    units = reading.units
    if tokens and tokens[0].syntax:
        token = tokens[0]
        capture = reading.operand_span or reading.calculation
        if not capture or capture.kind != token.slot or len(tokens) != 1:
            return []
        return [Match(None, {token.slot: tuple(units)}, tuple(u.uid for u in units),
                      token_units={(0,): tuple(units)})]
    role_tokens = ()
    if tokens and tokens[0].context_role:
        role_count = next((i for i, t in enumerate(tokens) if not t.context_role), len(tokens))
        role_tokens = tokens[:role_count]
        tokens = tokens[role_count:]
        if not tokens:
            return []
    stop = 1 if sentence_initial else len(units)
    limits = None if role_tokens or exhaustive.get() else reg.match_limits.get(id(tokens))
    literals = ()
    if limits is not None:
        stop = min(stop, len(units) - limits.minimum + 1)
        if stop <= 0:
            return []
        if limits.anchored and stop > 1:
            for i, unit in enumerate(units):
                if unit.sense() not in SKIPPABLE_SENSES:
                    stop = min(stop, i + 1)
                    break
        literals = limits.literals
    unit_index = {u.uid: i for i, u in enumerate(units)} if role_tokens or overlapping else {}
    out: list[Match] = []
    trace_positions = _trace_positions.get()
    start = 0
    while start < len(units) and len(out) < limit:
        matched_here = None
        for begin in range(start, stop):
            # Leading articles and other skippable units can still lead to
            # the literal. Only discard starts that cannot reach it.
            if (literals and units[begin].features.get("fold") not in literals
                    and units[begin].sense() not in SKIPPABLE_SENSES):
                continue
            slots: dict[str, Unit] = {}
            consumed: list[int] = []
            token_units = {} if trace_positions else None
            end = _try_match_at(units, begin, tokens, reg, slots, consumed,
                                token_units=token_units, offset=len(role_tokens))
            if end is not None:
                if role_tokens and not _context_roles(units[:unit_index[consumed[0]]], role_tokens, slots, reg):
                    continue
                if token_units is not None:
                    token_units.update(
                        ((index,), (slots[token.slot],)) for index, token in enumerate(role_tokens)
                    )
                matched_here = (
                    Match(rule=None, slots=slots, consumed=tuple(consumed), token_units=token_units),
                    end,
                    begin,
                )  # type: ignore[arg-type]
                break
        if matched_here is None:
            break
        out.append(matched_here[0])
        if overlapping:
            # `begin` may point at a skippable article immediately before the
            # first consumed unit. Advance from the ACTUAL match start or the
            # same semantic window is rediscovered once through the article
            # and once through its head.
            actual_start = min(unit_index[uid] for uid in matched_here[0].consumed)
            start = actual_start + 1
        else:
            start = matched_here[1]
    return out


def _modifier_target(modifier, obj, rule, reg):
    # A weekday qualifying a day part governs the preposition. Only a
    # construction retaining the full time expression can take this route.
    if (obj.features.get("qualifier") and reg.unit_in_category(obj, "part_of_day")
            and any(t.temporal_adjunct for t in declared_match_tokens(rule.match).values())):
        phrase = temporal_phrase((modifier, obj), reg)
        if phrase and phrase.weekday:
            return phrase.weekday
    return _lemma_of(obj)


def _check_where(
    rule: PatternRule | AskRule,
    slots: dict[str, Unit],
    reading: Reading,
    reg: Registry,
    *, predicates=None,
) -> bool:
    for pred in rule.where if predicates is None else predicates:
        if pred.same_lemma is not None:
            # span slots (tuple-valued) have no single lemma; they cannot
            # participate in where-predicates and are simply skipped
            lemmas = {
                _lemma_of(slots[s])
                for s in pred.same_lemma
                if s in slots and not isinstance(slots[s], tuple)
            }
            if len(lemmas) > 1:
                return False
        if pred.same_surface is not None:
            # Surface agreement is opt-in and stronger than lemma agreement.
            # Every slot must be present and single-unit: an absent optional
            # or a captured span cannot provide repeated-form evidence.
            if any(
                s not in slots or isinstance(slots[s], tuple)
                for s in pred.same_surface
            ):
                return False
            surfaces = {
                slots[s].surface.casefold() for s in pred.same_surface
            }
            if len(surfaces) > 1:
                return False
        if pred.text_prefix_split is not None:
            from .text_evidence import prefix_remainder

            spec = pred.text_prefix_split
            if spec.text not in slots or spec.prefix not in slots:
                return False
            if prefix_remainder(
                _slot_value(slots[spec.text], "written"),
                _slot_value(slots[spec.prefix], spec.prefix_attr),
                spec.layout,
            ) is None:
                return False
        if pred.same_number is not None:
            numbers = []
            for name in pred.same_number:
                unit = slots.get(name)
                if unit is None or isinstance(unit, tuple):
                    return False
                number = unit.features.get("number")
                if unit.features.get("value_kind") == "count":
                    value = unit.features.get("value")
                    if not isinstance(value, (int, float)):
                        return False
                    number = "singular" if float(value) == 1 else "plural"
                if number not in ("singular", "plural"):
                    return False
                numbers.append(number)
            if len(set(numbers)) > 1:
                return False
        if pred.same_category_membership is not None:
            agreement = pred.same_category_membership
            memberships = []
            for name in agreement.slots:
                unit = slots.get(name)
                if unit is None:
                    continue
                if isinstance(unit, tuple):
                    return False
                in_cat = _unit_in_category(unit, agreement.cat, reg)
                if not in_cat and (perfect_aux := unit.features.get("perfect_auxiliary")):
                    if reg.word_in_category(perfect_aux, agreement.cat):
                        in_cat = True
                    else:
                        # Present perfect (e.g. "has traveled") spans past-to-present
                        # and pairs grammatically with both simple past and present clauses.
                        continue
                memberships.append(in_cat)
            if len(memberships) >= 2 and len(set(memberships)) > 1:
                return False
            if agreement.same_lemma_outside and not any(memberships):
                lemmas = {_lemma_of(slots[name]) for name in agreement.slots if name in slots}
                if len(lemmas) > 1:
                    return False
        if pred.number_compatible is not None:
            numbers = []
            for name in pred.number_compatible:
                unit = slots.get(name)
                # This predicate rejects an EXPLICIT conflict. An optional
                # slot that is absent contributes no contrary evidence.
                if unit is None:
                    continue
                if isinstance(unit, tuple):
                    return False
                number = unit.features.get("number")
                if unit.sense() == "pronoun":
                    number = reg.pronoun_agreement(unit.surface.casefold(), number)
                if unit.sense() in {"auxiliary", "modal"}:
                    lemma = _lemma_of(unit)
                    entry = reg.lexicon.get(lemma)
                    if entry is not None and entry.number is None:
                        # English past do-support and future/conditional
                        # modals are number-neutral. Annotation gives every
                        # standalone lexical unit a fallback number, but that
                        # fallback is not morphological agreement evidence.
                        number = None
                token_def = declared_match_tokens(rule.match).get(name)
                is_verb_slot = token_def is not None and (
                    token_def.type == "verb"
                    or (
                        token_def.cat is not None
                        and reg.root_sense(token_def.cat) == "verb"
                    )
                )
                entry = reg.lexicon.get(unit.surface.casefold())
                if entry is None:
                    agreement_form = (
                        unit.features.get("perfect_auxiliary")
                        or unit.features.get("particle_head_fold")
                    )
                    if agreement_form:
                        entry = reg.lexicon.get(agreement_form)
                if entry is not None and "verb" in entry.senses and (
                    unit.sense() == "verb" or is_verb_slot
                ):
                    # Use lexical verb agreement even when a construction selects
                    # the verb reading of a dual noun/verb. Past forms can be number-neutral.
                    number = entry.number_for_sense('verb')
                if unit.features.get("value_kind") == "count":
                    value = unit.features.get("value")
                    if not isinstance(value, (int, float)):
                        return False
                    number = "singular" if float(value) == 1 else "plural"
                if number in ("singular", "plural"):
                    numbers.append(number)
            if len(set(numbers)) > 1:
                return False
        if pred.polarity_compatible is not None:
            polarities = [
                polarity
                for slot_name, category in zip(
                    pred.polarity_compatible.slots,
                    pred.polarity_compatible.categories,
                    strict=True,
                )
                if (
                    unit := slots.get(slot_name)
                ) is not None
                and not isinstance(unit, tuple)
                if (
                    polarity := _scoped_polarity_of(
                        unit, category, reg
                    )
                )
                is not None
            ]
            if len(set(polarities)) > 1:
                return False
        if pred.proportional_delta_compatible is not None:
            compatibility = pred.proportional_delta_compatible
            fraction = slots.get(compatibility.fraction)
            direction = slots.get(compatibility.direction)
            if (
                fraction is None
                or direction is None
                or isinstance(fraction, tuple)
                or isinstance(direction, tuple)
            ):
                return False
            value = fraction.features.get("value")
            polarity = _scoped_polarity_of(
                direction, compatibility.direction_cat, reg
            )
            if not proportional_delta_is_compatible(value, polarity):
                return False
        if pred.same_presence is not None:
            presence = [name in slots for name in pred.same_presence]
            if len(set(presence)) > 1:
                return False
        if pred.mutually_exclusive is not None:
            if sum(name in slots for name in pred.mutually_exclusive) > 1:
                return False
        if pred.verb_role_compatible is not None:
            compatibility = pred.verb_role_compatible
            verb = slots.get(compatibility.verb)
            if verb is None and compatibility.allow_unbound_trigger:
                continue
            if verb is None or isinstance(verb, tuple):
                return False
            if _unit_in_category(verb, compatibility.verb_cat, reg):
                for role_name in compatibility.roles:
                    role = slots.get(role_name)
                    if role is None or isinstance(role, tuple):
                        return False
                    if (
                        compatibility.role_cat is not None
                        and not (
                            _role_is_proper_name(role, reg)
                            or (
                                compatibility.allow_plural_class
                                and role.features.get("number") == "plural"
                            )
                            or _unit_in_category(
                                role, compatibility.role_cat, reg
                            )
                        )
                    ):
                        return False
                    if (
                        compatibility.excluded_role_cat is not None
                        and _unit_in_category(
                            role, compatibility.excluded_role_cat, reg
                        )
                    ):
                        return False
        if pred.verb_roles_compatible is not None:
            compatibility = pred.verb_roles_compatible
            verb = slots.get(compatibility.verb)
            if verb is None and compatibility.allow_unbound_trigger:
                continue
            if verb is None or isinstance(verb, tuple):
                return False
            frames = verb_frames(verb, reg, compatibility.frame_categories)
            # Like the historical conditional predicate, verbs with no
            # declared lexical frame remain open. Once a verb category owns a
            # contract, one complete most-specific frame must accept every
            # mapped role; sibling senses are alternatives, never a mix.
            if not frames and compatibility.require_declared_frame:
                return False
            if frames:
                accepted = False
                for _category, frame in frames:
                    if not set(compatibility.roles) <= set(frame):
                        continue
                    frame_ok = True
                    for semantic_role, role_names in (
                        compatibility.roles.items()
                    ):
                        role_category = frame[semantic_role]
                        role_number = reg.selectional_role_number(
                            _category, semantic_role
                        )
                        for role_name in role_names:
                            role = slots.get(role_name)
                            if role is None and role_name in compatibility.allow_ellipsis:
                                continue
                            if role is None or isinstance(role, tuple):
                                frame_ok = False
                                break
                            if (
                                role_number is not None
                                and role.features.get("number") != role_number
                            ):
                                frame_ok = False
                                break
                            if (
                                role_name in compatibility.allow_proper_name
                                and _role_is_proper_name(role, reg)
                            ):
                                continue
                            if (
                                role_name in compatibility.allow_plural_pronoun
                                and role.sense() == "pronoun"
                                and role.features.get("number") == "plural"
                            ):
                                continue
                            if (
                                role_name in compatibility.allow_plural_class
                                and role.features.get("number") == "plural"
                            ):
                                continue
                            if not _unit_in_category(
                                role, role_category, reg
                            ):
                                frame_ok = False
                                break
                        if not frame_ok:
                            break
                    if frame_ok:
                        accepted = True
                        break
                if not accepted:
                    return False
        if pred.measure_holder_compatible is not None:
            compatibility = pred.measure_holder_compatible
            measure = slots.get(compatibility.measure_slot(slots))
            if measure is None or isinstance(measure, tuple):
                return False
            measure_lemma = _lemma_of(measure)
            attribute = (
                slots.get(compatibility.attribute)
                if compatibility.attribute is not None
                else None
            )
            if attribute is not None and isinstance(attribute, tuple):
                return False
            attribute_lemma = (
                _lemma_of(attribute) if attribute is not None else None
            )
            if (
                compatibility.when_declared
                and not reg.measure_has_holder_boundary(measure_lemma)
            ):
                continue
            for holder_name in compatibility.holders:
                holder = slots.get(holder_name)
                if holder is None or isinstance(holder, tuple):
                    return False
                if (
                    compatibility.allow_proper_name
                    and _role_is_proper_name(holder, reg)
                    and (
                        not compatibility.proper_name_measure_categories
                        or any(
                            (
                                attribute_lemma is None
                                and reg.word_in_category(
                                    measure_lemma, category
                                )
                            )
                            or (
                                attribute_lemma is not None
                                and any(
                                    reg.category_routes_overlap(
                                        route_category, category
                                    )
                                    for _, route_category in (
                                        reg.attribute_compatibility_pairs(
                                            attribute_lemma, measure_lemma
                                        )
                                    )
                                )
                            )
                            for category in (
                                compatibility.proper_name_measure_categories
                            )
                        )
                    )
                ):
                    continue
                if not reg.measure_applies_to_holder(
                    measure_lemma,
                    _lemma_of(holder),
                    attribute_lemma,
                ):
                    return False
        if pred.partitive_compatible is not None:
            compatibility = pred.partitive_compatible
            measure = slots.get(compatibility.measure)
            substance = slots.get(compatibility.substance)
            # The predicate may qualify an optional ``of SUBSTANCE`` branch.
            # With no complement there is no partitive claim to validate; once
            # the complement is present, the declared measure/substance pair
            # is mandatory. A missing measure is never optional because it is
            # the head the predicate is anchored to.
            if substance is None:
                continue
            if (
                measure is None
                or isinstance(measure, tuple)
                or isinstance(substance, tuple)
            ):
                return False
            m_subs = measure.sub_senses() or [None]
            s_subs = substance.sub_senses() or [None]
            if not any(
                reg.partitive_applies_to(
                    measure.features.get("qualifier", "") if compatibility.use_qualifier else _lemma_of(measure),
                    _lemma_of(substance),
                    measure_sub_sense=None if compatibility.use_qualifier else ms,
                    substance_sub_sense=ss,
                )
                for ms in m_subs
                for ss in s_subs
            ):
                return False
        if pred.category_nonoverlap is not None:
            roles = []
            for role_name in pred.category_nonoverlap:
                role = slots.get(role_name)
                if role is None or isinstance(role, tuple):
                    return False
                roles.append(role)
            if any(
                _category_roles_overlap(left, right, reg)
                for index, left in enumerate(roles)
                for right in roles[index + 1:]
            ):
                return False
        if pred.category_contains is not None:
            containment = pred.category_contains
            collection = slots.get(containment.collection)
            members = [slots.get(name) for name in containment.members]
            if (
                collection is None
                or isinstance(collection, tuple)
                or any(
                    member is None or isinstance(member, tuple)
                    for member in members
                )
                or any(
                    not reg.category_term_contains(
                        _lemma_of(collection), _lemma_of(member)
                    )
                    for member in members
                    if member is not None and not isinstance(member, tuple)
                )
            ):
                return False
        if pred.bound_requires_type is not None:
            requirement = pred.bound_requires_type
            if requirement.bound not in slots:
                continue
            unit = slots.get(requirement.slot)
            if unit is None or isinstance(unit, tuple):
                return False
            if not _slot_ok(
                unit,
                MatchToken(slot=requirement.slot, type=requirement.type),
                reg,
            ):
                return False
        if pred.bound_requires_category is not None:
            requirement = pred.bound_requires_category
            if requirement.bound not in slots:
                continue
            if requirement.bound_cat is not None:
                trigger = slots[requirement.bound]
                if isinstance(trigger, tuple):
                    return False
                if not _slot_ok(trigger, MatchToken(slot=requirement.bound, cat=requirement.bound_cat), reg):
                    continue
            unit = slots.get(requirement.slot)
            if unit is None or isinstance(unit, tuple):
                return False
            if not (
                requirement.allow_proper_name
                and _role_is_proper_name(unit, reg)
            ) and not _slot_ok(
                unit,
                MatchToken(slot=requirement.slot, cat=requirement.cat),
                reg,
            ):
                return False
        if pred.bound_rejects_category is not None:
            requirement = pred.bound_rejects_category
            if requirement.bound not in slots:
                continue
            unit = slots.get(requirement.slot)
            if unit is None or isinstance(unit, tuple):
                return False
            if _slot_ok(
                unit,
                MatchToken(slot=requirement.slot, cat=requirement.cat),
                reg,
            ):
                return False
        if pred.category_requires_bound is not None:
            requirement = pred.category_requires_bound
            unit = slots.get(requirement.slot)
            if unit is None or isinstance(unit, tuple):
                return False
            if (
                _slot_ok(
                    unit,
                    MatchToken(slot=requirement.slot, cat=requirement.cat),
                    reg,
                )
                and requirement.bound not in slots
            ):
                return False
        if pred.unbound_requires_category is not None:
            requirement = pred.unbound_requires_category
            if requirement.unbound not in slots:
                unit = slots.get(requirement.slot)
                if unit is None or isinstance(unit, tuple):
                    return False
                if not (
                    reg.word_in_category(_lemma_of(unit), requirement.cat)
                    or reg.word_in_category(unit.surface.casefold(), requirement.cat)
                ):
                    return False
        if pred.distinct_attribute is not None:
            seen_values: list[object] = []
            for slot_name in pred.distinct_attribute.slots:
                unit = slots.get(slot_name)
                if unit is None:
                    continue
                if isinstance(unit, tuple):
                    return False
                attr_val = reg.attribute_value(
                    _lemma_of(unit), pred.distinct_attribute.attr
                )
                if attr_val is None:
                    continue
                if attr_val in seen_values:
                    return False
                seen_values.append(attr_val)
        if pred.subset_counts is not None:
            parts = [slots.get(key) for key in pred.subset_counts]
            if not all(isinstance(part, Unit) for part in parts) or not subset_counts(
                *(part.features.get("value") for part in parts)
            ):
                return False
        if pred.fits_period is not None:
            parts = [slots.get(key) for key in pred.fits_period]
            if not all(isinstance(part, Unit) for part in parts):
                return False
            span, period, *extra = parts
            value = span.features.get("value")
            factor = extra[0].features.get("value") if extra else 0
            if not isinstance(value, (int, float)) or not isinstance(factor, (int, float)):
                return False
            if not duration_fits(value * (1 + factor), _lemma_of(span), _lemma_of(period), reg):
                return False
        if pred.smaller_unit is not None:
            smaller_slot, larger_slot = pred.smaller_unit
            smaller_unit = slots.get(smaller_slot)
            larger_unit = slots.get(larger_slot)
            if smaller_unit is not None and larger_unit is not None:
                if isinstance(smaller_unit, tuple) or isinstance(larger_unit, tuple):
                    return False
                factor = reg.unit_conversion_factor(
                    _lemma_of(larger_unit),
                    _lemma_of(smaller_unit),
                    allow_cadence=True,
                )
                if factor is None or factor <= 1.0:
                    return False
                smaller_val = smaller_unit.features.get("value")
                if isinstance(smaller_val, (int, float)) and magnitude(smaller_val) > factor:
                    return False
        if pred.whole_partition is not None:
            operands = [slots.get(key) for key in pred.whole_partition]
            if not all(isinstance(unit, Unit) for unit in operands) or not whole_partition(
                *(unit.features.get("value") for unit in operands)
            ):
                return False
        if pred.whole_product is not None:
            left, right = (slots.get(key) for key in pred.whole_product)
            if not (isinstance(left, Unit) and isinstance(right, Unit)
                    and whole_product(left.features.get("value"), right.features.get("value"))):
                return False
        if pred.less_than is not None:
            left_slot, right_slot = pred.less_than
            left_unit = slots.get(left_slot)
            right_unit = slots.get(right_slot)
            if left_unit is not None and right_unit is not None:
                if isinstance(left_unit, tuple) or isinstance(right_unit, tuple):
                    return False

                def _order_value(unit: Unit) -> float | None:
                    raw = unit.features.get("value")
                    if isinstance(raw, (int, float)):
                        return raw
                    for key in (
                        unit.features.get("qualifier"),
                        _lemma_of(unit),
                        unit.features.get("fold"),
                    ):
                        if key:
                            idx = reg.attrs.get(key, {}).get("ordinal_index")
                            if isinstance(idx, (int, float)):
                                return float(idx)
                    return None

                left_val = _order_value(left_unit)
                right_val = _order_value(right_unit)
                if left_val is None or right_val is None or not (magnitude(left_val) < magnitude(right_val)):
                    return False
        if pred.bound_requires_form is not None:
            requirement = pred.bound_requires_form
            if requirement.bound not in slots:
                continue
            unit = slots.get(requirement.slot)
            if unit is None or isinstance(unit, tuple):
                return False
            fold = unit.features.get("fold") or ""
            lemma = _lemma_of(unit)
            if requirement.form == "bare":
                if not is_bare_verb_form(fold, lemma):
                    return False
            elif not is_finite_verb_form(fold, lemma, reg):
                return False
        if pred.owner_matches is not None:
            relation = pred.owner_matches
            owner = slots.get(relation.owner)
            possessed = slots.get(relation.possessed)
            if owner is None or possessed is None:
                continue
            if (
                isinstance(owner, tuple)
                or isinstance(possessed, tuple)
                or possessed.features.get("owner") != _lemma_of(owner)
            ):
                return False
        if pred.qualifier_matches is not None:
            relation = pred.qualifier_matches
            qual = slots.get(relation.qualifier)
            qualified = slots.get(relation.qualified)
            if (
                qual is None
                or qualified is None
                or isinstance(qual, tuple)
                or isinstance(qualified, tuple)
                or qualified.features.get("qualifier") != _lemma_of(qual)
            ):
                return False
        if pred.same_phrase is not None:
            # Unlike same_lemma, this predicate is designed for span slots:
            # compare the exact canonical value each slot would emit. Missing
            # optional slots do not create equality evidence, so every named
            # slot must be bound before the predicate can pass.
            if any(s not in slots for s in pred.same_phrase):
                return False
            values = {_slot_value(slots[s], None) for s in pred.same_phrase}
            if len(values) > 1:
                return False
        if pred.distinct is not None:
            # Full role descriptions can distinguish two labelled/owned
            # participants. Missing constraints cannot establish inequality:
            # a bare holder and its possessed description may be the same.
            from itertools import combinations
            from .reference_identity import distinct_references
            values = [
                reference_from_unit(slots[s])
                for s in pred.distinct if s in slots
            ]
            if any(not distinct_references(a, b) for a, b in combinations(values, 2)):
                return False
        if pred.distinct_owner is not None:
            owners = [
                slots[s].features.get("owner")
                for s in pred.distinct_owner
                if s in slots and not isinstance(slots[s], tuple)
            ]
            if (
                len(owners) != len(pred.distinct_owner)
                or any(not owner for owner in owners)
                or len(owners) != len(set(owners))
            ):
                return False
        if pred.distinct_from_owner is not None:
            entity = slots.get(pred.distinct_from_owner.entity)
            possessed = slots.get(pred.distinct_from_owner.possessed)
            if (
                entity is None
                or possessed is None
                or isinstance(entity, tuple)
                or isinstance(possessed, tuple)
                or not possessed.features.get("owner")
                or _lemma_of(entity) == possessed.features.get("owner")
            ):
                return False
        if pred.attribute_compatible is not None:
            attribute_name = pred.attribute_compatible.attribute
            noun_name = pred.attribute_compatible.noun
            attribute = slots.get(attribute_name)
            noun = slots.get(noun_name)
            if attribute is None or noun is None:
                # Compatibility asserts a relation only when both roles bind.
                # This covers both a wholly optional adjunct and a rule whose
                # optional explicit noun qualifies a mandatory descriptor.
                continue
            if (
                isinstance(attribute, tuple)
                or isinstance(noun, tuple)
                or not reg.attribute_applies_to(
                    _lemma_of(attribute), _modifier_target(attribute, noun, rule, reg),
                    routes=pred.attribute_compatible.routes,
                    when_declared=pred.attribute_compatible.when_declared
                )
            ):
                return False
        if pred.modifier_host_compatible is not None:
            modifier_name = pred.modifier_host_compatible.modifier
            host_name = pred.modifier_host_compatible.host
            object_name = pred.modifier_host_compatible.object
            modifier = slots.get(modifier_name)
            host = slots.get(host_name)
            object_ = slots.get(object_name) if object_name is not None else None
            if modifier is None:
                # The modifier may live in an omitted optional branch.
                continue
            if (
                host is None
                or isinstance(modifier, tuple)
                or isinstance(host, tuple)
            ):
                return False
            if object_name is not None and (object_ is None or isinstance(object_, tuple)):
                return False
            nominal_name = pred.modifier_host_compatible.nominal_host
            nominal = slots.get(nominal_name) if nominal_name else None
            if nominal_name is not None and (nominal is None or isinstance(nominal, tuple)):
                return False
            if not reg.modifier_frame_compatible(
                    _lemma_of(modifier),
                    host.surface.casefold() if pred.modifier_host_compatible.host_type == "verb" else _lemma_of(host),
                    _modifier_target(modifier, object_, rule, reg) if object_ is not None else None,
                    host_type=pred.modifier_host_compatible.host_type,
                    name_object=object_ is not None and object_.sense() == "name",
                    nominal_host=_lemma_of(nominal) if nominal is not None else None):
                return False
        if pred.adverb_verb_compatible is not None:
            adverb_name = pred.adverb_verb_compatible.adverb
            verb_name = pred.adverb_verb_compatible.verb
            adverb = slots.get(adverb_name)
            verb = slots.get(verb_name)
            if adverb is None:
                # Optional adverb omitted: there is no modifier relation to
                # validate, so the predicate is deliberately neutral.
                continue
            if (
                verb is None
                or isinstance(adverb, tuple)
                or isinstance(verb, tuple)
                or not reg.adverb_applies_to_verb(
                    adverb.surface.casefold(), verb.surface.casefold()
                )
            ):
                return False
        if pred.distinct_measure is not None:
            # mining candidate qualified-measure-keys: the (lemma, label)
            # pair from `distinct` above, PLUS each slot's own `qualifier`
            # feature — "12 more green apples than red apples" shares
            # lemma 'apple' and label None on both sides but carries two
            # DIFFERENT non-null qualifiers ('green' vs 'red'), so this is
            # NOT the self-referential "compares a measure to itself" shape
            # (lemma, label, qualifier) all matching still blocks (a bare,
            # unqualified repeat, or two qualifiers that happen to agree,
            # is genuinely self-referential); only rules that opt into this
            # predicate (instead of plain `distinct`) get the widened
            # comparison — `distinct: [who, std]` elsewhere is untouched.
            values = [
                (
                    _lemma_of(slots[s]),
                    slots[s].features.get("label"),
                    slots[s].features.get("qualifier"),
                )
                for s in pred.distinct_measure if s in slots
            ]
            if len(values) != len(set(values)):
                return False
        if scope := pred.unmarked_present:
            verb = slots.get(scope.verb)
            complement = slots.get(scope.complement)
            if not isinstance(verb, Unit) or not isinstance(complement, tuple):
                return False
            unmarked = (
                not verb.features.get("perfect_auxiliary")
                and logic_perspective(verb.surface, reg, singular=True) == "present"
                and not any(
                    u.sense() in {"time", "multiplier"} or any(
                        _unit_in_category(u, category, reg)
                        for category in ("named_calendar_period", "current_holding_anchor_adverb")
                    )
                    for u in complement
                )
            )
            if unmarked != scope.required:
                return False
        if pred.preceding_verb_category is not None:
            spec = pred.preceding_verb_category
            unit = slots.get(spec["slot"])
            if not isinstance(unit, Unit):
                return False
            preceding = reading.units[:reading.units.index(unit)]
            verb = next((u for u in reversed(preceding) if "verb" in u.senses()), None)
            if verb is None or not _unit_in_category(verb, spec["cat"], reg):
                return False
            if spec.get("subject") == "shared":
                # A floating match may start at the verb, past a written
                # subject. Inspect the actual coordination boundary.
                between = preceding[preceding.index(verb) + 1:]
                while between and reg.unit_in_category(between[-1], "narration_sequence_adverb"):
                    between.pop()
                if not between or not (between[-1].surface == "," or
                                       reg.unit_in_category(between[-1], "holder_list_conjunction")):
                    return False
                if not any(o.need == "subject" and isinstance(o.target, Unit)
                           and reference_from_unit(o.target).resolved for o in verb.obligations()):
                    return False
        if pred.slot_not_category is not None:
            # A TIME PERIOD IS NOT A HOLDER. "he made three fewer tables
            # than this month" bound `std` to 'month' and minted a Relation
            # whose standard was a timeperiod, from which the engine then
            # invented a 'carpenter/month' quantity — a category error, not
            # a near-miss. Scoped to the SLOT, so the sentence's own time
            # adverbials are untouched.
            slot_name = pred.slot_not_category["slot"]
            cat = pred.slot_not_category["cat"]
            unit = slots.get(slot_name)
            if unit is not None:
                # Mirror ordinary category-slot matching: a declarative
                # boundary may name either the canonical lemma or an overt
                # inflected form, respecting disambiguated lexical sub-senses.
                # Only an everyday `non_unit_homograph_noun` sub-sense (e.g.
                # 'hand#body_part' vs 'hand#length') can survive a unit
                # exclusion; cross-unit homonyms like 'pound' (#currency vs
                # #mass) stay rejected when unresolved.
                subs = unit.sub_senses()
                if subs:
                    matched_subs = set(reg.unit_matching_sub_senses(unit, cat, subs))
                    if matched_subs:
                        surviving = [s for s in subs if s not in matched_subs]
                        everyday = set(
                            reg.unit_matching_sub_senses(
                                unit, "non_unit_homograph_noun", surviving
                            )
                        )
                        if not everyday:
                            return False
                elif _unit_in_category(unit, cat, reg):
                    return False
        if pred.absent is not None:
            cat = pred.absent["cat"]
            for u in reading.units:
                word = u.features.get("lemma", u.features.get("fold", ""))
                # Modifiers remain part of the sentence after noun folding.
                if any(reg.word_in_category(part, cat)
                       for part in (word, *u.features.get("attributes", ()))):
                    return False
        if pred.name_count is not None:
            exactly = pred.name_count.get("exactly")
            names = {u.features["fold"] for u in reading.units if u.sense() == "name"}
            if exactly is not None and len(names) != exactly:
                return False
        if pred.unbound is not None:
            # mining candidate elided-comparative-standards: a general
            # negative-lookahead mirror (schemas.py's own comment) — these
            # slots are only ever reachable through an OPTIONAL sub-
            # sequence in the rule's own match tokens, so "bound" means
            # that optional continuation actually matched text.
            if any(s in slots for s in pred.unbound):
                return False
    return True


def _consistent_sub_senses(
    rule: PatternRule | AskRule,
    slots: dict[str, Unit],
    reg: Registry,
) -> dict[int, tuple[str, ...]] | None:
    """Ensure every sub-sensed unit satisfies all rule constraints under one consistent sub-sense.

    Returns a mapping ``uid -> narrowed_sub_senses`` for any unit narrowed by
    cross-slot linguistic evidence (selectional frames, partitives, attribute
    compatibility, or explicit ``rule.disambiguates``), or ``None`` if no
    consistent sub-sense assignment exists. A bare unary ``token.cat`` gate on
    an otherwise neutral construction checks consistency without fabricating a
    committed sub-sense for an unresolved homonym (e.g. "Sam has 3 pounds.").
    """
    if not reg.word_sub_senses:
        return {}
    original: dict[int, tuple[str, ...]] = {}
    allowed: dict[int, list[str]] = {}
    evidenced_uids: set[int] = set()
    disambiguated_slots = set(getattr(rule, "disambiguates", ()))
    for value in slots.values():
        if isinstance(value, Unit):
            subs = value.sub_senses()
            if subs:
                original.setdefault(value.uid, tuple(subs))
                allowed.setdefault(value.uid, list(subs))
    if not allowed:
        return {}

    def _narrow_cat(unit: Unit, cat: str, *, evidenced: bool = False) -> bool:
        if unit.uid not in allowed:
            return True
        kept = list(reg.unit_matching_sub_senses(unit, cat, allowed[unit.uid]))
        if not kept:
            return False
        if evidenced and len(kept) < len(allowed[unit.uid]):
            evidenced_uids.add(unit.uid)
        allowed[unit.uid] = kept
        return True

    for slot_name, token in declared_match_tokens(rule.match).items():
        unit = slots.get(slot_name)
        if not isinstance(unit, Unit) or unit.uid not in allowed:
            continue
        is_explicit = slot_name in disambiguated_slots
        if token.cat is not None and not _narrow_cat(unit, token.cat, evidenced=is_explicit):
            return None
        if (
            token.common_noun_cat is not None
            and unit.sense() == "noun"
            and not _narrow_cat(unit, token.common_noun_cat, evidenced=is_explicit)
        ):
            return None

    for pred in rule.where:
        if pred.slot_not_category is not None:
            slot_name = pred.slot_not_category["slot"]
            cat = pred.slot_not_category["cat"]
            unit = slots.get(slot_name)
            if isinstance(unit, Unit) and unit.uid in allowed:
                excluded = set(reg.unit_matching_sub_senses(unit, cat, allowed[unit.uid]))
                if excluded:
                    surviving = [s for s in allowed[unit.uid] if s not in excluded]
                    kept = list(
                        reg.unit_matching_sub_senses(
                            unit, "non_unit_homograph_noun", surviving
                        )
                    )
                    if not kept:
                        return None
                    if len(kept) < len(allowed[unit.uid]):
                        evidenced_uids.add(unit.uid)
                    allowed[unit.uid] = kept
        if pred.verb_role_compatible is not None:
            compat = pred.verb_role_compatible
            verb = slots.get(compat.verb)
            if isinstance(verb, Unit) and _unit_in_category(verb, compat.verb_cat, reg):
                if compat.role_cat is not None:
                    for role_name in compat.roles:
                        role = slots.get(role_name)
                        if not isinstance(role, Unit) or role.uid not in allowed:
                            continue
                        if _role_is_proper_name(role, reg) or (
                            compat.allow_plural_class
                            and role.features.get("number") == "plural"
                        ):
                            continue
                        if not _narrow_cat(role, compat.role_cat, evidenced=True):
                            return None
        if pred.verb_roles_compatible is not None:
            compat = pred.verb_roles_compatible
            verb = slots.get(compat.verb)
            if isinstance(verb, Unit):
                frames = verb_frames(verb, reg, compat.frame_categories)
                if frames:
                    union_kept: dict[int, set[str]] = {}
                    touched_uids: set[int] = set()
                    any_frame = False
                    for _category, frame in frames:
                        if not set(compat.roles) <= set(frame):
                            continue
                        frame_kept: dict[int, set[str]] = {}
                        frame_ok = True
                        for semantic_role, role_names in compat.roles.items():
                            role_cat = frame[semantic_role]
                            role_number = reg.selectional_role_number(
                                _category, semantic_role
                            )
                            for role_name in role_names:
                                role = slots.get(role_name)
                                if not isinstance(role, Unit):
                                    frame_ok = False
                                    break
                                if (
                                    role_number is not None
                                    and role.features.get("number") != role_number
                                ):
                                    frame_ok = False
                                    break
                                if (
                                    role_name in compat.allow_proper_name
                                    and _role_is_proper_name(role, reg)
                                ) or (
                                    role_name in compat.allow_plural_pronoun
                                    and role.sense() == "pronoun"
                                    and role.features.get("number") == "plural"
                                ) or (
                                    role_name in compat.allow_plural_class
                                    and role.features.get("number") == "plural"
                                ):
                                    continue
                                if role.uid in allowed:
                                    touched_uids.add(role.uid)
                                    cur = frame_kept.get(role.uid, set(allowed[role.uid]))
                                    matched = set(
                                        reg.unit_matching_sub_senses(
                                            role, role_cat, sorted(cur)
                                        )
                                    )
                                    if not matched:
                                        frame_ok = False
                                        break
                                    frame_kept[role.uid] = matched
                                elif not _unit_in_category(role, role_cat, reg):
                                    frame_ok = False
                                    break
                            if not frame_ok:
                                break
                        if frame_ok:
                            any_frame = True
                            for uid, subs in frame_kept.items():
                                union_kept.setdefault(uid, set()).update(subs)
                    if not any_frame:
                        return None
                    for uid in touched_uids:
                        kept = [s for s in allowed[uid] if s in union_kept.get(uid, set())]
                        if not kept:
                            return None
                        if len(kept) < len(allowed[uid]):
                            evidenced_uids.add(uid)
                        allowed[uid] = kept
        if pred.partitive_compatible is not None:
            compat = pred.partitive_compatible
            measure = slots.get(compat.measure)
            substance = slots.get(compat.substance)
            if isinstance(measure, Unit) and isinstance(substance, Unit):
                if measure.uid in allowed or substance.uid in allowed:
                    m_opts: list[str | None] = (
                        list(allowed[measure.uid]) if measure.uid in allowed else [None]
                    )
                    s_opts: list[str | None] = (
                        list(allowed[substance.uid]) if substance.uid in allowed else [None]
                    )
                    valid = [
                        (ms, ss)
                        for ms in m_opts
                        for ss in s_opts
                        if reg.partitive_applies_to(
                            measure.features.get("qualifier", "") if compat.use_qualifier else _lemma_of(measure),
                            _lemma_of(substance),
                            measure_sub_sense=None if compat.use_qualifier else ms,
                            substance_sub_sense=ss,
                        )
                    ]
                    if not valid:
                        return None
                    if measure.uid in allowed:
                        kept_m = [
                            ms for ms in allowed[measure.uid] if any(v[0] == ms for v in valid)
                        ]
                        if len(kept_m) < len(allowed[measure.uid]):
                            evidenced_uids.add(measure.uid)
                        allowed[measure.uid] = kept_m
                    if substance.uid in allowed:
                        kept_s = [
                            ss for ss in allowed[substance.uid] if any(v[1] == ss for v in valid)
                        ]
                        if len(kept_s) < len(allowed[substance.uid]):
                            evidenced_uids.add(substance.uid)
                        allowed[substance.uid] = kept_s
        if pred.attribute_compatible is not None:
            compat = pred.attribute_compatible
            attribute = slots.get(compat.attribute)
            noun = slots.get(compat.noun)
            if isinstance(attribute, Unit) and isinstance(noun, Unit) and noun.uid in allowed:
                kept = [
                    sub
                    for sub in allowed[noun.uid]
                    if reg.attribute_applies_to(
                        _lemma_of(attribute),
                        _lemma_of(noun),
                        routes=compat.routes,
                        when_declared=compat.when_declared,
                        noun_sub_sense=sub,
                    )
                ]
                if not kept:
                    return None
                if len(kept) < len(allowed[noun.uid]):
                    evidenced_uids.add(noun.uid)
                allowed[noun.uid] = kept

    return {
        uid: tuple(subs)
        for uid, subs in allowed.items()
        if uid in evidenced_uids and len(subs) < len(original[uid])
    }


_SIGN = re.compile(r"sign\((\w+)\)")
_SCALAR_ATTRIBUTE = re.compile(r"attr\((\w+),\s*(\w+)\)")


def _naive_singular(word: str) -> str:
    """Naive English plural -> singular, for words the LEXICON CANNOT FOLD.
    Reached only through the opt-in `.singular` template attr, and there only
    for unknown-word folds — a lexicon word's plural already folds to its
    lemma. The rules that opt in are constructions whose GRAMMAR marks the
    position plural (a bare-plural generic subject, a span after plural-
    agreeing 'are'), so the fold is morphology licensed by the construction,
    never a loose match: keys are still materialized at emission and compared
    exactly. 'ss'/short words stay verbatim ('chess', 'gas')."""
    if len(word) > 3 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("es") and word[-3] in "sxz":
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _canonical_phrase(units: tuple[Unit, ...], singularize_unknown: bool = False) -> str:
    """A span slot's value: per-token lemma normalization ONLY (plurals and
    known inflections fold to their lexicon lemma; unknown words stay
    verbatim), articles/punct dropped because they are already skippable
    senses. NO semantic loosening — 'opera singer' never becomes 'singer';
    a mismatch is a decline, never a guess (the phrase-key discipline,
    model.Atom docstring).

    A MERGED unit (condense.py's compound/attribute passes) renders as its
    full qualified phrase — fold words with the head canonicalized to the
    lemma — never the bare head lemma. The bare-lemma render silently
    re-opened the Fiedler trap the moment a modifier word entered the
    lexicon: with 'czech'/'choral' known, 'Czech choral conductor' condensed
    to ONE unit whose lemma is 'conductor', so "X is a Czech conductor"
    minted atom(x, 'conductor') and confidently answered "Is it true that X
    is a CHORAL conductor?" — the phrase-key discipline held only while the
    modifiers were UNKNOWN words (unmerged, verbatim in the span). Admitting
    a word must never loosen a phrase key."""
    parts = []
    for u in units:
        if u.sense() in SKIPPABLE_SENSES:
            continue
        words = (u.features.get("fold") or "").split()
        lemma = _lemma_of(u)
        particle = u.features.get("verb_particle")
        if particle and len(words) >= 2 and words[-1] == particle:
            rendered = f"{lemma} {particle}"
        else:
            rendered = qualified_render(words, lemma)
        if singularize_unknown and not u.senses():
            # only the SENSELESS unknown folds naively — a lexicon word's
            # plural already folded to its lemma above, and a name-sensed
            # unit mid-span ('Knicks players') keeps its surface key
            rendered = " ".join(_naive_singular(w) for w in rendered.split())
        parts.append(rendered)
    return " ".join(parts)


def intersective_split(
    words: list[str], head_lemma: str, reg: Registry
) -> tuple[list[str], list[str]]:
    """THE one definition of the intersectivity contract — learn.py's copular
    fold and the Atom variant emission below both call this, because a
    contract with two copies has already drifted (the _ACCOUNTED_VALUE_KINDS
    lesson).

    `words` is a merged nominal's fold words; returns (intersective, rest)
    where `intersective` are the modifier words in the opt-in
    `intersective_modifier` category (a structural NAME — the members live in
    packs; an empty category means nothing ever splits) and `rest` are the
    remaining modifiers. Dropping a modifier from a predicate, or asserting
    it alone, is sound ONLY for intersective ones: "Czech choral conductor"
    entails "a Czech", but "guard dog" does not entail "a guard" and "former
    president" does not entail "a president" — which is also why callers
    must never emit a bare-head variant unless every modifier was stripped
    as intersective."""
    mods = words[:-1]
    inter = [w for w in mods if reg.word_in_category(w, "intersective_modifier")]
    rest = [w for w in mods if w not in inter]
    return inter, rest


# Relative markers heading a restrictive relative clause inside a predicate
# span ('who'/'that'/'which'). Sense NAMES as kernel structure (the
# SKIPPABLE_SENSES pattern); the words live in the packs.
_RELATIVE_MARKER_SENSES = ("interrogative", "complementizer", "wh_which")


def _enumeration_segments(span: tuple, *, shared_unit: bool = False) -> list[tuple]:
    """Split an enumeration span at its list separators — comma punct and
    conjunction-sensed units (', and' yields an empty middle segment, which
    drops). Structural only: senses and the comma, never words."""
    segs: list[tuple] = []
    cur: list = []
    for u in span:
        if u.sense() == "conjunction" or (
            u.sense() == "punct" and u.features.get("fold") == ","
        ):
            if cur:
                segs.append(tuple(cur))
                cur = []
        else:
            cur.append(u)
            if shared_unit and u.sense() == "value" and u.surface.endswith(","):
                segs.append(tuple(cur))
                cur = []
    if cur:
        segs.append(tuple(cur))
    return [
        s for s in segs
        if any(u.sense() not in SKIPPABLE_SENSES for u in s)
    ]


def _numeric_sequence(span, kind, reg):
    """Keep operand boundaries. A comma can be attached to a value or tokenized separately."""
    count = 0
    comma = joined = False
    for unit in span:
        is_final_counted = (
            kind == "counted_list"
            and unit is span[-1]
            and unit.sense() == "noun"
            and unit.features.get("value_kind") == "count"
        )
        if (unit.sense() == "value" and unit.features.get("value_kind") == "count") or is_final_counted:
            if unit.features.get("currency") or (count and not comma and not joined):
                return False
            count += 1
            comma = unit.surface.endswith(",")
            if joined and (unit is not span[-1] or comma):
                return False
        elif unit.surface == "," and count and not comma and not joined:
            comma = True
        elif (kind in ("list", "counted_list") and count and not joined and unit.sense() == "conjunction"
              and _unit_in_category(unit, "holder_list_conjunction", reg)):
            joined = True
        else:
            return False
    if kind == "counted_list":
        return count >= 2 and span[-1].sense() == "noun" and span[-1].features.get("value_kind") == "count" and not comma
    return count >= 2 and span[-1].sense() == "value" and not comma


def _named_enumeration(span: tuple, reg: Registry) -> list[str] | None:
    """Require at least two coordinated names using the shared list grammar."""
    members = _category_enumeration(span, "name", reg)
    return list(members) if members and len(members) >= 2 else None


def _category_enumeration(span, category, reg, *, counted=False, qualified=False, shared_unit=False, strict=False):
    """An exact singleton or conjunctive list of category-compatible heads."""
    if category == "name" and any(
        u.sense() == "conjunction" and not _unit_in_category(u, "holder_list_conjunction", reg)
        for u in span
    ):
        return None
    segments = _enumeration_segments(span, shared_unit=shared_unit)
    if not segments:
        return None
    if shared_unit:
        final = span[-1]
        if final.sense() != "noun" or final.features.get("value_kind") != "count":
            return None
        if not reg.word_in_category(_lemma_of(final), category) or final.features.get("reference_qualifiers"):
            return None
    names = []
    for segment in segments:
        content = [u for u in segment if u.sense() not in SKIPPABLE_SENSES]
        if len(content) != 1:
            return None
        unit = content[0]
        if shared_unit:
            if (unit.sense() == "value" and unit.features.get("value_kind") == "count"
                    and not unit.features.get("currency")):
                names.append(_lemma_of(final))
                continue
            if _lemma_of(unit) != _lemma_of(final) or unit.features.get("reference_qualifiers"):
                return None
        if counted:
            if unit.sense() != "noun" or unit.features.get("value_kind") != "count":
                return None
        elif (unit.features.get("reference_qualifiers") and not qualified) or "value" in unit.features:
            return None
        if not (unit.sense() == category or reg.word_in_category(_lemma_of(unit), category)):
            return None
        names.append(_lemma_of(unit))
    conjunctions = [i for i, u in enumerate(span) if u.sense() == "conjunction"]
    if any(not reg.word_in_category(span[i].features.get("fold", ""), "holder_list_conjunction")
           for i in conjunctions):
        return None
    if any(u.sense() == "punct" and u.surface != "," for u in span):
        return None
    if counted or strict or category == "name":
        # Exact rosters and numeric lists require complete, separated members.
        # The legacy segment splitter drops empty segments; do not let that
        # turn a doubled separator or dangling conjunction into valid stock.
        heads = [i for i, u in enumerate(span)
                 if u.sense() not in SKIPPABLE_SENSES and u.sense() != "conjunction"]
        if (not heads or any(u.sense() != "article" for u in span[:heads[0]])
                or any(u.sense() != "article" for u in span[heads[-1] + 1:])):
            return None
        for left, right in zip(heads, heads[1:]):
            separators = [u.sense() for u in span[left + 1:right] if u.sense() != "article"]
            if shared_unit and span[left].sense() == "value" and span[left].surface.endswith(","):
                separators.insert(0, "punct")
            if separators not in (["punct"], ["conjunction"], ["punct", "conjunction"]):
                return None
    if len(names) > 1:
        heads = [i for i, u in enumerate(span) if u.sense() not in SKIPPABLE_SENSES and u.sense() != "conjunction"]
        if not conjunctions or not heads[-2] < conjunctions[-1] < heads[-1]:
            return None
    return tuple(names)


# Which fact kinds decompose, and on WHICH field. Only UPWARD-monotone
# positions may ever appear here: Atom.pred (a ground predicate),
# Quantified.pred and Conditional.then_pred (consequents). Quantified.cls and
# Conditional.cls/pred are ANTECEDENTS — downward-monotone; stripping there
# WIDENS the quantification and is unsound everywhere, forever.
_DECOMPOSABLE_FIELDS = {Atom: "pred", Quantified: "pred", Conditional: "then_pred"}


def atom_variants(fact: Fact, emit_fields: dict, slots: dict, reg: Registry) -> list[Fact]:
    """Decomposition of a rule-emitted fact's PREDICATE field —
    intersection-elimination at the predicate's TOP LEVEL only, for the
    upward-monotone positions in _DECOMPOSABLE_FIELDS (Stage 2.4 widened
    this from Atom.pred to Quantified.pred and Conditional.then_pred: "Every
    european is a czech conductor" also quantifies 'conductor' and 'czech',
    and synth-derived atoms inherit the decomposition transitively because
    every variant quantified/conditional instantiates separately).
    POSITIVE-polarity facts only — under negation the consequent position
    flips downward ("no dog is a czech mammal" says nothing about mammals).

    Two constructions decompose (each an entailment English licenses
    structurally):

    - INTERSECTIVE MODIFIERS on the leading nominal (Stage A, category-gated):
      "czech choral conductor who ..." additionally yields the span with the
      gated modifiers stripped, and each stripped modifier as its own
      single-word predicate ("czech" — no tail: the modifier predicates the
      subject directly). No bare-head variant unless every modifier stripped
      as intersective (the 'former president' safety).
    - A RESTRICTIVE RELATIVE CLAUSE immediately after the leading nominal
      (Stage 2.1, structural — no category): a predicate-position relative is
      a restriction, so "conductor who specialized in X" entails "conductor".
      The marker must sit ADJACENT to the lead (unambiguous attachment); a
      deeper marker decomposes nothing. The clause's INTERNAL content is
      irrelevant to the entailment ("who is not a smoker" still restricts),
      and negation cannot occur inside a span anyway (span_blocks).

    Everything else in the span is untouched: stripping inside an ARGUMENT
    position ("specialized in czech music" -> "specialized in music") is not
    structurally provable — predicate positions are not uniformly monotone.
    NEGATIVE atoms never decompose (neg(A and B) licenses neither neg(A) nor
    neg(B)), and quantified cls NEVER strips anywhere (a universal's
    antecedent is downward-monotone; widening it is unsound)."""
    field_name = _DECOMPOSABLE_FIELDS.get(type(fact))
    if field_name is None or getattr(fact, "polarity", None) is not True:
        return []
    raw = emit_fields.get(field_name)
    if not isinstance(raw, str):
        return []
    m = _TEMPLATE.fullmatch(raw.strip())
    # `.singular` is the ONE attr decomposition sees through: it renames the
    # same span's render (unknown plurals folded), so variants must fold the
    # same way or their keys drift from the primary's. Any other attr means
    # the field is not a plain span key — no decomposition.
    if not m or m.group(2) not in (None, "singular"):
        return []
    singularize = m.group(2) == "singular"
    span = slots.get(m.group(1))
    if not isinstance(span, tuple):
        return []
    units = [u for u in span if u.sense() not in SKIPPABLE_SENSES]
    # The lead must head a nominal: a KNOWN noun, or a SENSELESS unknown —
    # the decomposable fields are all copular predicate positions (pred /
    # then_pred), where the construction (copula + article + span) puts a
    # nominal at the lead whether or not the lexicon knows the word ("is an
    # AUTHOR who created X" ⊨ 'author'; the sense gate alone refused every
    # unknown-word lead, so the drop never fired on exactly the items whose
    # keys the lexicon cannot fold). A unit with a DIFFERENT sense (verb,
    # adjective, name) still refuses — only the lexicon's silence defers to
    # the construction's evidence.
    if not units or not (units[0].sense() == "noun" or not units[0].senses()):
        return []
    # Stage 9f: the lead nominal may be an UNMERGED run of noun/senseless
    # units — 'referee observer' stays two units when 'observer' is a word
    # the lexicon doesn't know, so condense never compounds them. The run
    # extends through contiguous noun-or-senseless units; the drop's tail
    # then starts at the first MARKED unit exactly as before. This only
    # ADDS variants: a second nominal unit can never satisfy any of the
    # tail_droppable arms below, so every previously-decomposing span had a
    # one-unit lead and is byte-identical through the single-unit branch.
    lead_end = 1
    while lead_end < len(units) and (
        units[lead_end].sense() == "noun" or not units[lead_end].senses()
    ):
        lead_end += 1
    lead = units[0]
    if lead_end == 1:
        words = (lead.features.get("fold") or "").split()
        lemma = _lemma_of(lead)
        lead_qualified = qualified_render(words, lemma)
        inter, rest = intersective_split(words, lemma, reg) if len(words) > 1 else ([], [])
        stripped_lead = " ".join(rest + [lemma]) if inter else None
    else:
        # a multi-unit run renders like the primary key does (canonical
        # phrase) and keeps NO modifier machinery — the intersective split
        # reads one merged unit's fold words, and an unmerged run has no
        # merged fold to split
        lead_qualified = _canonical_phrase(
            tuple(units[:lead_end]), singularize_unknown=singularize
        )
        inter, rest, stripped_lead = [], [], None
    tail_units = tuple(units[lead_end:])
    tail = _canonical_phrase(tail_units, singularize_unknown=singularize)
    tail_droppable = bool(tail_units) and (
        tail_units[0].sense() in _RELATIVE_MARKER_SENSES
        # Stage 2.2: a PP immediately after the lead nominal is a restrictive
        # modifier — "student at yale" entails "student" — UNLESS the PP
        # contains a QUANTIFIER: "a friend of no one" is not a friend-of
        # anyone ('no' flips the surface restriction into a denial; the
        # quantifier sense is the structural signal for every such flip).
        # Relative clauses need no such guard: "a man who knows every
        # senator" is still a man — the clause's finite verb scopes its own
        # quantifiers; a PP has no verb to scope them.
        or (
            tail_units[0].sense() == "preposition"
            and not any(u.sense() == "quantifier" for u in tail_units)
        )
        # Stage 9d: a REDUCED relative — a participial verb heading the tail
        # ("a van produced by Chevrolet", "a business run and owned by X") is
        # a restrictive postmodifier of the predicate nominal, so the head
        # entailment holds exactly as with an overt marker. Two guards, both
        # structural: (1) a 3sg-FINITE form ('serves') is never a
        # postmodifier — in this position it can only come from a garbled
        # sentence, so the single-s suffix refuses (the 9c fail-closed
        # precedent; real participles end in -ed/-en/-ing or are irregular
        # bare forms like 'run', none of which end in a single 's');
        # (2) the participle is NON-finite, so unlike a marked relative it
        # cannot scope a quantifier in its own clause — the PP quantifier
        # guard applies verbatim ("a van produced by no company").
        # An unknown (senseless) tail lead still refuses: only a lexicon
        # verb is evidence of the construction.
        or (
            tail_units[0].sense() == "verb"
            and not (
                (tail_units[0].features.get("fold") or "").endswith("s")
                and not (tail_units[0].features.get("fold") or "").endswith("ss")
            )
            and not any(u.sense() == "quantifier" for u in tail_units)
        )
    )

    preds: list[str] = []
    if inter:
        preds.append(f"{stripped_lead} {tail}".strip())
        preds.extend(inter)
    if tail_droppable:
        preds.append(lead_qualified)
        if inter:
            preds.append(stripped_lead)
    # Stage 2.3: a TOP-LEVEL conjunctive predicate — exactly [nominal,
    # conjunction, nominal] — asserts BOTH conjuncts ("a singer and an
    # actor" is a singer and is an actor), each with its own intersective
    # variants. Gated on the opt-in `conjunctive_marker` CATEGORY, not the
    # conjunction sense: 'or' ALSO carries the conjunction sense
    # (core-english), and a sense gate would split a DISJUNCTION into two
    # asserted disjuncts — a confident-wrong machine
    # (test_disjunction_asserts_neither_side caught it pre-ship). A
    # disjunction asserts NEITHER side; case analysis is Stage 3's
    # machinery, never a split. Longer spans stay whole — a deeper 'and'
    # has ambiguous scope.
    if (
        len(units) == 3
        and units[1].sense() == "conjunction"
        and reg.word_in_category(units[1].features.get("fold", ""), "conjunctive_marker")
        and units[2].sense() == "noun"
    ):
        for side in (units[0], units[2]):
            w = (side.features.get("fold") or "").split()
            lm = _lemma_of(side)
            preds.append(" ".join(w[:-1] + [lm]) if len(w) > 1 else lm)
            if len(w) > 1:
                s_inter, s_rest = intersective_split(w, lm, reg)
                if s_inter:
                    # may be the bare lemma — sound exactly then: every
                    # modifier was stripped as intersective
                    preds.append(" ".join(s_rest + [lm]))
                    preds.extend(s_inter)
    import dataclasses

    seen = {getattr(fact, field_name)}
    prov = replace(fact.provenance, source=f"{fact.provenance.source}/intersective")
    variants = []
    for p in preds:
        if p and p not in seen:
            seen.add(p)
            variants.append(
                dataclasses.replace(fact, provenance=prov, **{field_name: p})
            )
    return variants


def _slot_value(unit: Unit, attr: str | None) -> str:
    if attr == "uid":
        return str(unit.uid) if isinstance(unit, Unit) else ""
    if attr == "written":
        if isinstance(unit, tuple):
            return Unit(-1, tuple(word for part in unit for word in part.words)).written
        return unit.written
    if attr in ("span_start", "span_end"):
        units = unit if isinstance(unit, tuple) else (unit,)
        if not units:
            return ""
        index = 0 if attr == "span_start" else -1
        span_index = 0 if attr == "span_start" else -1
        return str(units[index].span[span_index])
    if isinstance(unit, tuple):
        if attr == "shared_unit":
            return _lemma_of(unit[-1])
        if attr == "numeric_csv":
            return ",".join(
                str(u.features["value"])
                for u in unit
                if u.features.get("value_kind") == "count" and "value" in u.features
            )
        # a span slot (MatchToken.span) binds a RUN of units; its rendering
        # is the canonical phrase — `.singular` additionally folds unknown-
        # word plurals (the plural-agreeing-construction attr, see
        # _naive_singular). A ONE-unit capitalized fallback-name span is the
        # same grammatical value as a one-unit slot and must follow that
        # slot's fold below: plural predicate nominals such as `Americans`
        # otherwise remain plural merely because the rule used `span: true`
        # to enforce whole-construction matching. Multi-unit name spans stay
        # untouched. Every other attr renders the plain phrase.
        rendered = _canonical_phrase(unit, singularize_unknown=(attr == "singular"))
        content = tuple(u for u in unit if u.sense() not in SKIPPABLE_SENSES)
        if (
            attr == "singular"
            and len(content) == 1
            and len(content[0].words) == 1
            and content[0].sense() == "name"
        ):
            rendered = " ".join(_naive_singular(w) for w in rendered.split())
        return rendered
    if attr == "singular":
        # a single-unit key in a construction whose grammar marks it PLURAL
        # (a bare-plural generic subject): the lemma render, then the naive
        # fold for a unit the lexicon cannot fold — the senseless unknown
        # and the sentence-initial capitalized unknown senses.py fell back
        # to naming (the universal-bare-plural-name rules' subject; a real
        # name cannot reach these slots — plural copular agreement). A
        # lexicon word keeps its untouched lemma path.
        rendered = _lemma_of(unit)
        if not unit.senses() or unit.sense() == "name":
            rendered = " ".join(_naive_singular(w) for w in rendered.split())
        return rendered
    if attr == "aspect":
        return "perfect" if unit.features.get("perfect_auxiliary") else "simple"
    if attr == "surface":
        return unit.surface
    if attr == "value":
        v = unit.features.get("value")
        return str(v) if v is not None else ""
    if attr == "components":
        # the comma-separated components of a `point`-typed slot (numbers.py
        # _TUPLE) — an ask's `p1: "{p1.components}"` template reads this and the
        # `coordinate` consumer splits it. A tuple has no scalar `value`, so
        # this is the only way to read one.
        return unit.features.get("components", "") or ""
    if attr == "owner_identity":
        owner = reference_from_unit(unit).owner
        return owner.head if owner and owner.resolved and not owner.described else ""
    if attr == "owner":
        # the possessive owner of a `possessed`-typed slot (condense.py
        # merge-possessive) — an ask's `entity_owner: "{who.owner}"`
        # template reads this to retry an owner-qualified entity key when
        # the bare one comes back empty (facts.py's collision-time split).
        return unit.features.get("owner", "") or ""
    if attr == "qualifier":
        # the attributive modifier of a `qualified`-typed slot (condense.py
        # merge-attribute / merge-compound) — an ask's `entity_qualifier:
        # "{who.qualifier}"` template reads this to retry a qualifier-
        # tagged entity key when the bare one comes back empty (facts.py's
        # collision-time split). Increment 34's mirror of `owner`.
        return unit.features.get("qualifier", "") or ""
    if attr == "attributive_unit":
        return unit.features.get("attributive_unit", "") or unit.features.get("qualifier", "") or ""
    if attr == "label":
        # the trailing index label of a noun merged from NOUN + single-
        # capital-letter INDEX (condense.py merge-label) — mining
        # candidate labeled-entity-relations: a relation rule's
        # `subject_label: "{who.label}"` / `standard_label: "{std.label}"`
        # reads this so saturate.py's `_relations_synth` can resolve a
        # labeled standard against the SPECIFIC same-label Quantity
        # instead of an arbitrary same-lemma one. Mirrors `owner`/
        # `qualifier` above, one field over (increment 74's field).
        return unit.features.get("label", "") or ""
    if attr == "number":
        # grammatical number of a pronoun/noun slot ('singular'/'plural') — a
        # combined ask's `subject_number: "{who.number}"` reads this to tell a
        # SINGULAR subject ("how much does HE have total"; one holder IS the
        # answer) from a PLURAL one ("...do THEY have altogether"; one holder
        # means a missed second). A structural feature (senses.py), no lexicon.
        return unit.features.get("number", "") or ""
    if attr == "qualified":
        # the FULL qualified phrase of a (possibly compound) noun: its fold
        # words with the head canonicalized to the lemma ('chocolate dogs' ->
        # 'chocolate dog'); a bare noun falls through to its lemma unchanged.
        # ask/is-membership queries THIS instead of the bare head lemma, so a
        # qualified question can never be satisfied by a bare-head fact —
        # "Rex is a dog" must not answer "Is Rex a CHOCOLATE dog?" (the
        # default `_lemma_of` render collapsed the compound to 'dog' and
        # answered 'yes'; a compound keeps its head's lemma by design, so the
        # collapse is correct for entity gates and loose for membership).
        words = (unit.features.get("fold") or "").split()
        return qualified_render(words, _lemma_of(unit))
    return _lemma_of(unit)


def _polarity_of(unit: Unit, reg: Registry) -> int:
    """sign(<slot>): the polarity of the deepest polarity-carrying category
    containing this word; +1 when none carries one."""
    word = _lemma_of(unit)
    best_depth, best = -1, 1
    for w in (word, unit.features.get("fold", "")):
        for tag in reg.word_categories.get(w, ()):
            chain = reg.cat_ancestors(tag)
            for depth, cat in enumerate(reversed(chain)):
                if cat in reg.category_polarity and depth > best_depth:
                    best_depth, best = depth, reg.category_polarity[cat]
    return best


def _scoped_polarity_of(
    unit: Unit, scope: str, reg: Registry
) -> int | None:
    """Declared polarity below one category scope, or neutral when absent."""

    best_depth, best = -1, None
    for word in (_lemma_of(unit), unit.features.get("fold", "")):
        for tag in reg.word_categories.get(word, ()):
            chain = reg.cat_ancestors(tag)
            if scope not in chain:
                continue
            for depth, category in enumerate(reversed(chain)):
                if (
                    category in reg.category_polarity
                    and depth > best_depth
                ):
                    best_depth = depth
                    best = reg.category_polarity[category]
    return best


def _resolve_field(
    raw: str | float | bool,
    slots: dict[str, Unit],
    reg: Registry,
    numeric: bool,
    log: ArithmeticLog | None,
    rule_id: str,
) -> object:
    if not isinstance(raw, str):
        return raw
    # pure template? ("{who}", "{item.lemma}")
    m = _TEMPLATE.fullmatch(raw.strip())
    if m and numeric and m.group(2) in {"attributive_value", "head_count"}:
        unit = slots.get(m.group(1))
        if not isinstance(unit, Unit) or "attributive_value" not in unit.features:
            raise EvaluationError(f"rule {rule_id}: numeric modifier needs a sized noun")
        if m.group(2) == "attributive_value":
            return unit.features["attributive_value"]
        return unit.features["value"] if unit.features.get("value_kind") == "count" else None
    if m and not numeric:
        name, attr = m.group(1), m.group(2)
        if attr == "group_members":
            # An omitted group leaves the total unscoped. A present but
            # unresolved group must never fall back to an unscoped total.
            unit = slots.get(name)
            return None if unit is None else unit.features.get("referent_group", ())
        if name not in slots:
            # An explicitly optional string emission may omit its phrase.
            # Ordinary templates remain strict, so misspelled bindings still
            # fail loudly. This never supplies a missing numeric operand.
            if attr == "optional":
                return ""
            raise EvaluationError(f"rule {rule_id}: emit references unbound slot {name!r}")
        if attr == "group_measure":
            return slots[name].features.get("referent_measure", "")
        if attr == "members":
            span = slots[name]
            return tuple(_lemma_of(next(u for u in segment if u.sense() not in SKIPPABLE_SENSES))
                         for segment in _enumeration_segments(span))
        return _slot_value(slots[name], attr)
    if not numeric:
        # Embedded placeholders obey the same explicit optionality contract
        # as a standalone placeholder; ordinary missing bindings stay errors.
        return _TEMPLATE.sub(
            lambda mm: str(_resolve_field(mm.group(0), slots, reg, False, log, rule_id)),
            raw,
        )
    def _attr_sub(mm: re.Match[str]) -> str:
        slot_name, attr_name = mm.group(1), mm.group(2)
        unit = slots.get(slot_name)
        if not isinstance(unit, Unit):
            raise EvaluationError(f"rule {rule_id}: attr references unbound slot {slot_name!r}")
        val = reg.attribute_value(_lemma_of(unit), attr_name)
        if val is None:
            raise EvaluationError(f"rule {rule_id}: slot {slot_name!r} has no attribute {attr_name!r}")
        return str(val)

    # numeric expression: slot names are variables; sign(x) and attr(x, k) precomputed
    expr = _SIGN.sub(lambda mm: str(_polarity_of(slots[mm.group(1)], reg)), raw)
    expr = _SCALAR_ATTRIBUTE.sub(_attr_sub, expr)
    expr = _TEMPLATE.sub(lambda mm: mm.group(1), expr)  # allow {n} in expressions too
    env = {
        name: u.features["value"]
        for name, u in slots.items()
        if isinstance(u, Unit) and "value" in u.features
    }
    return evaluate(expr, env, log, source=rule_id)


_NUMERIC_FIELDS = {
    "period_amount", "period_count",
    "unit_price", "lot_quantity", "per_member", "content_count", "subtotal", "output_value", "output_count", "population", "boundary_value",
    "group_size",
    "value", "year", "factor", "offset", "fraction", "numerator", "denominator",
    "elapsed",
    "first_fraction", "second_fraction",
    # mining candidate temporal-offset-age-recut: Relation's two new
    # signed-year offset fields (model.py) — a pattern rule emits them as
    # arithmetic expressions over bound slot values ("n", "-n"), the SAME
    # numeric-field discipline `offset` itself already gets, never a
    # template string.
    "subject_offset", "standard_offset",
    # mining candidate percent-change-values: PercentChange's own signed
    # direction, resolved via the SAME `sign(dir)` numeric-expression
    # mechanism the percent-comparative Relation rules already use for
    # `factor` — no rule anywhere else emits a field literally named
    # `sign`, so this addition changes zero existing rule's resolution.
    "sign",
}


def _template_reference(raw, slots):
    if not isinstance(raw, str):
        return None
    matched = _TEMPLATE.fullmatch(raw)
    if matched is None:
        return None
    unit = slots.get(matched.group(1))
    if not isinstance(unit, Unit):
        return None
    reference = reference_from_unit(unit)
    if matched.group(2) == "owner":
        return reference.owner
    return reference if matched.group(2) in (None, "optional", "members") else None


def _split_time_anchor(content, reg):
    """Separate a trailing time adjunct for projection only. Keep the full proposition key."""
    if not content:
        return content, ""
    last = content[-1]
    if last.sense() == "time" or _unit_in_category(last, "current_holding_anchor_adverb", reg):
        return content[:-1], _lemma_of(last)
    if (len(content) >= 2 and content[-2].sense() == "preposition"
            and _unit_in_category(last, "named_calendar_period", reg)):
        return content[:-2], _canonical_phrase(tuple(content[-2:]))
    return content, ""


def location_restriction(span, reg: Registry) -> tuple[Unit, Unit] | None:
    """Return a terminal locative attachment without reconstructing a phrase."""
    if not isinstance(span, tuple):
        return None
    content = [u for u in span if u.sense() not in SKIPPABLE_SENSES]
    content, _ = _split_time_anchor(content, reg)
    if content and _unit_in_category(content[-1], "collective_marker", reg):
        content = content[:-1]
    if len(content) >= 2:
        prep, obj = content[-2:]
        if (prep.sense() == "preposition"
                and _unit_in_category(prep, "spatial_location_preposition", reg)
                and (obj.sense() == "name" or _unit_in_category(obj, "quantity_location", reg))):
            return prep, obj
    return None


def _scope_total(
    total: GroupTotal, item: Unit, reading: Reading, reg: Registry, consumed,
    subject_head: Unit | None = None,
):
    """A totality marker cannot erase the subject or relabel an action as a state."""
    index = reading.units.index(item)
    # A fronted marker belongs to the match, outside the bound subject.
    start = reading.units.index(subject_head) if subject_head is not None else 0
    prefix = reading.units[start:index]
    if (item.features.get("reference_qualifiers") or item.features.get("owner")
            or any(u.uid not in consumed and u.sense() not in SKIPPABLE_SENSES
                   for u in reading.units[index + 1:])):
        # Preserve the governing predicate even when another restriction
        # prevents using the total as an unrestricted sum.
        total = replace(total, restricted=True)
    if not any(u.sense() not in SKIPPABLE_SENSES for u in prefix):
        return total

    verb = prefix[-1]
    if verb.sense() != "verb":
        return replace(total, restricted=True)
    subject = tuple(prefix[:-1])
    site = location_restriction(subject, reg)
    if site:
        subject = subject[:subject.index(site[0])]
    content = [u for u in subject if u.sense() not in SKIPPABLE_SENSES]
    source = replace(total.provenance, temporal_perspective=logic_perspective(verb.surface, reg),
                     footprint=tuple(sorted({u.uid for u in prefix}.union(consumed))),
                     predicate_uid=verb.uid)
    if (len(content) == 1 and content[0].sense() == "existential"
            and _unit_in_category(verb, "copula", reg) and not site):
        return replace(total, provenance=source)
    total = replace(total, provenance=source, verb=_lemma_of(verb))
    names = _named_enumeration(subject, reg) if subject else None
    if not names and len(content) >= 3 and all(
        u.sense() == "conjunction" or u.uid in consumed and not u.features.get("owner")
        for u in content
    ):
        # Only an independently matched coordination licenses common
        # holders. A suffix match cannot supply the missing subject.
        names = _category_enumeration(subject, "quantity_holder", reg)
    pronoun = len(content) == 1 and _unit_in_category(
        content[0], "discourse_referential_group_pronoun", reg,
    )
    if pronoun or names:
        # A suffix cannot rescue a clause that failed plural agreement
        # or lacks a finite predicate. Past verbs can be number-neutral.
        fold = verb.surface.casefold()
        entry = reg.lexicon.get(fold)
        if (not is_finite_verb_form(fold, _lemma_of(verb), reg)
                or entry and entry.number_for_sense("verb") == "singular"):
            return None
    if pronoun:
        # Empty membership keeps the reference available to the discourse
        # pass without admitting an anonymous total in the meantime.
        names = content[0].features.get("referent_group", ())
        if not names:
            return replace(total, members=(), scope=_lemma_of(content[0]))
    if names and len(names) >= 2 and len(names) == len(set(names)):
        return replace(total, members=tuple(names),
                       scope=_canonical_phrase(site) if site else None)
    # A single holder (including a common noun) or an incompletely
    # understood subject cannot turn into a sum over unrelated people.
    scope = _canonical_phrase(subject) if content and not any(
        u.sense() == "verb" for u in content
    ) else None
    return replace(total, scope=scope, restricted=True)


def class_subject_slots(rule: PatternRule) -> Iterator[str]:
    """Class variables stay in the statement, even when parsed as names."""
    for emission in rule.emits:
        if emission.bare_class or emission.fact in {"quantified", "generic", "existential"}:
            for binding in _TEMPLATE.finditer(emission.fields["cls"]):
                yield binding.group(1)


def _field_location(template, slots, reg) -> tuple[str, str]:
    for binding in _TEMPLATE.finditer(template):
        if pair := location_restriction(slots.get(binding.group(1)), reg):
            prep, obj = pair
            return _lemma_of(prep), _canonical_phrase((obj,))
    return "", ""


def _build_fact(
    emit_fields: dict, fact_kind: str, slots: dict[str, Unit], reg: Registry,
    provenance: Provenance, log: ArithmeticLog | None, rule_id: str,
    reading=None, temporal_perspective: str | None = None,
    sub_sense_narrowings: Mapping[int, tuple[str, ...]] | None = None,
) -> Fact | None:
    if fact_kind == "declaration":
        from .operands import Declaration
        span = reading.operand_span
        if not span or span.kind != emit_fields["kind"]:
            return None
        reading.declaration = Declaration(provenance, span.kind, span.start, span.end,
                                          span.fields, span.spans)
        return reading.declaration
    cls = _FACT_CLASSES[fact_kind]
    if temporal_perspective is not None:
        perspective = _resolve_field(
            temporal_perspective, slots, reg, False, log, rule_id
        )
        if perspective != TIMELESS and cls in (
            Atom, Disjunction, Alias, VerbalRelation, Existential, Generic, Goal, GroupTotal, AllocationRatio,
        ):
            # Named event readers require singular finite agreement. A
            # plural existential cannot inherit that disambiguation.
            perspective = logic_perspective(perspective, reg, singular=cls in (Atom, VerbalRelation))
            if perspective is None:
                return None
        provenance = replace(provenance, temporal_perspective=str(perspective))
    kwargs = {}
    for key, raw in emit_fields.items():
        if isinstance(raw, str) and raw.endswith(".event_id}"):
            binding = _TEMPLATE.fullmatch(raw)
            if binding and binding.group(2) == "event_id":
                predicate = slots.get(binding.group(1))
                if not isinstance(predicate, Unit):
                    return None
                kwargs[key] = f"s{provenance.sentence}:u{predicate.uid}"
                continue
        # Quantity is numeric for a priced expenditure, and threshold is numeric
        # for a threshold-gated discount.
        numeric = (
            key in _NUMERIC_FIELDS
            or (cls is Expenditure and key == "quantity")
            or (cls is Discount and key == "threshold")
        )
        attribute = _SCALAR_ATTRIBUTE.fullmatch(raw) if numeric and isinstance(raw, str) else None
        if attribute:
            slot, name = attribute.groups()
            unit = slots.get(slot)
            if not isinstance(unit, Unit):
                return None
            value = reg.attribute_value(_lemma_of(unit), name)
            if value is None:
                return None
            kwargs[key] = value
            continue
        kwargs[key] = _resolve_field(raw, slots, reg, numeric, log, rule_id)
    if cls in (Expenditure, AccountEntry, EarningRate, BatchEvidence, CohortDiscount, ActivityAccountEvidence,
               SpecificationEvidence, PopulationEvidence, RegionEvidence):
        # Source positions are identifiers, not arithmetic operands.
        for key in ("position", "event", "lot_position", "quantity_position", "cost_factor_position"):
            if key in kwargs:
                kwargs[key] = int(kwargs[key])
    for item in fields(cls):
        role = item.metadata.get("reference_for")
        reference = _template_reference(emit_fields.get(role), slots) if role else None
        if reference is not None:
            kwargs[item.name] = reference
        qualifier_role = item.metadata.get("qualifier_for")
        if qualifier_role and emit_fields.get(item.name) is None:
            raw = emit_fields.get(qualifier_role)
            binding = _TEMPLATE.fullmatch(raw) if isinstance(raw, str) else None
            unit = slots.get(binding.group(1)) if binding and binding.group(2) is None else None
            if isinstance(unit, Unit) and unit.features.get("qualifier") is not None:
                kwargs[item.name] = unit.features["qualifier"]
        sub_sense_role = item.metadata.get("sub_sense_for")
        if sub_sense_role and emit_fields.get(item.name) is None:
            raw = emit_fields.get(sub_sense_role)
            binding = _TEMPLATE.fullmatch(raw) if isinstance(raw, str) else None
            unit = slots.get(binding.group(1)) if binding and binding.group(2) is None else None
            if isinstance(unit, Unit):
                narrowed = (
                    sub_sense_narrowings.get(unit.uid)
                    if sub_sense_narrowings is not None
                    else None
                )
                if narrowed and len(narrowed) == 1:
                    kwargs[item.name] = narrowed[0]
                else:
                    sub = unit.sub_sense()
                    if sub is not None:
                        kwargs[item.name] = sub
    _indef_field = {Atom: "pred", VerbalRelation: "obj"}.get(cls)
    if _indef_field is not None and "indef_obj" not in kwargs:
        # composition-design.md Phase 0: record whether the pred/obj span
        # swallowed an INDEFINITE article (skippable, so it drops out of the
        # phrase key) — 'plays for a football club' must not later answer
        # "…plays for THE football club?", and an indefinite direct object
        # ("designed a tower") is never a particular referent
        # (model.Atom.indef_obj / model.VerbalRelation.indef_obj)
        pred_tpl = emit_fields.get(_indef_field)
        if isinstance(pred_tpl, str):
            spans = [span for mm in _TEMPLATE.finditer(pred_tpl)
                     if isinstance(span := slots.get(mm.group(1)), tuple)]
            # A span may still contain an unresolved argument before the
            # document rematch. Its spelling is not a ground participant key.
            if any(u.sense() == "pronoun" and any(o.need == "refers" for o in u.unmet())
                   and personal_form(u, reg)
                   for span in spans for u in span):
                return None
            kwargs["indef_obj"] = any(span_swallowed_indefinite(span, reading, reg) for span in spans)
            if cls is Atom and kwargs["indef_obj"]:
                kwargs["definite_tails"] = tuple(
                    tail for span in spans for tail in definite_tails(span, reading, reg)
                ) or None
    if cls in (Quantity, FractionQuantity, RestQuantity) and "occurrence" not in kwargs:
        # a rule-emitted quantity is an event unless its verb is stative
        verb = kwargs.get("verb", "have")
        if not reg.word_in_category(verb, "state") and verb not in ("have", "be"):
            kwargs["occurrence"] = provenance.sentence
    elif cls in (
        PercentChange,
        SpatialPlacement,
        MeasuredContentChange,
        TotalityTransfer,
        TotalityEvent,
        BoundedActivityInquiry,
    ) and "occurrence" not in kwargs:
        # These are ALWAYS events (never states, unlike Quantity/
        # FractionQuantity/RestQuantity above, which branch on verb
        # category). Their occurrence is the narration coordinate that keeps
        # repeated changes distinct and lets consumers apply them in order.
        kwargs["occurrence"] = provenance.sentence
    if "aspect" in kwargs and cls in (Atom, Existential, Quantified, Generic):
        from .models.logic import predicate_key
        predicate = predicate_key(kwargs)
        if not isinstance(predicate, str):
            relation, site = _field_location(emit_fields["pred"], slots, reg)
            if site:
                predicate = replace(predicate, site=site, site_relation=relation)
        kwargs["pred"] = predicate
        for name in ("aspect", "frequency", "recurrence"):
            kwargs.pop(name, None)
    if cls is Quantity and kwargs.get("time"):
        # Only the period actually referenced by this emission can supply
        # its calendar coordinate. A neighbouring clause's period cannot.
        from .temporal_scope import period_scope
        for match in _TEMPLATE.finditer(emit_fields["time"]):
            unit = slots.get(match.group(1))
            if (unit and not isinstance(unit, tuple) and unit.features.get("qualifier")
                    and reg.unit_in_category(unit, "reporting_period_unit")):
                observed = period_scope(reference_from_unit(unit), reg)
                if observed and observed.label == kwargs["time"]:
                    provenance = replace(provenance, temporal=observed)
                    break
    fact = cls(provenance=provenance, **kwargs)
    if isinstance(fact, ActivityAccountEvidence) and fact.kind == "activity-account-closing":
        from .reporting_periods import reporting_period
        from .temporal import PAST, PRESENT
        period = reporting_period(fact.reporting_period_ref, reg)
        perspective = logic_perspective(provenance.temporal_perspective, reg)
        if (not period or period.offset < 0 and perspective == PRESENT
                or period.offset > 0 and perspective == PAST):
            return None
        fact = replace(fact, provenance=replace(provenance, temporal_perspective=perspective))
    if isinstance(fact, Price) and reading is not None:
        from .monetary import retain_price_currency
        fact = retain_price_currency(fact, reading, reg)
    return fact


def _event_attribution(roles, slots, reading, reg) -> EventAttribution | None:
    predicate = slots.get(roles.predicate)
    if predicate is None:
        return None
    actor = slots.get(roles.actor)
    recipient = slots.get(roles.recipient)
    count = slots.get(roles.recipient_count)
    period = slots.get(roles.period)
    pair = roles.site or roles.observation
    prep, site = (slots.get(name) for name in pair) if pair else (None, None)
    if site and (not prep or "spatial-location" not in reg.matching_adposition_roles(
            _lemma_of(prep), _lemma_of(site), _lemma_of(predicate), name_object=site.sense() == "name")):
        site = None
    subject = slots.get(roles.subject)
    reason_actor = slots.get(roles.reason_actor)
    reason_predicate = slots.get(roles.reason_predicate)
    reason_tail = slots.get(roles.reason_tail)
    first, last = (slots.get(name) for name in roles.reason) if roles.reason else (None, None)
    reason_units = [slots[name] for name in roles.reason_entities if name in slots]
    if first is not None and last is not None:
        end_units = [last, *reason_units]
        if reason_tail is not None:
            end_units.append(reason_tail)
        reason_span = first.span[0], max(unit.span[1] for unit in end_units)
    else:
        reason_span = None

    def indefinite(participant):
        return participant is not None and participant.sense() == "noun" and any(
            unit.span[1] == participant.span[0] - 1 and reg.word_in_category(_lemma_of(unit), "indefinite_article")
            for unit in reading.units
        )

    source = slots.get(roles.transfer_source)
    source_ref = reference_from_unit(source) if source is not None else None
    if indefinite(source):
        source_ref = replace(source_ref, resolved=False)
    return EventAttribution(
        predicate=_lemma_of(predicate),
        event_kind=roles.event_kind,
        position=predicate.span[0],
        actor=reference_from_unit(actor) if actor is not None else None,
        recipient=reference_from_unit(recipient) if recipient is not None else None,
        transfer_source=source_ref,
        recipient_count=count.features.get("value") if count else None,
        site=reference_from_unit(site) if site else None,
        site_preposition=_lemma_of(prep) if site else None,
        period=reference_from_unit(period) if period else None,
        actor_span=actor.span if actor is not None else None,
        recipient_span=recipient.span if recipient is not None else None,
        actor_indefinite=indefinite(actor),
        subject=reference_from_unit(subject) if subject is not None else None,
        elapsed_time=(elapsed_time(slots[roles.elapsed_time], reg, roles.elapsed_anchors)
                      if roles.elapsed_time in slots else None),
        reason_span=reason_span,
        reason_actor=reference_from_unit(reason_actor) if reason_actor is not None else None,
        reason_predicate=_lemma_of(reason_predicate) if reason_predicate is not None else None,
        reason_entities=tuple(reference_from_unit(unit) for unit in reason_units),
    )


def rule_specificity(rule: PatternRule, reg: Registry) -> tuple[int, int, int]:
    """(required tokens, Σ category gate DEPTHS, where-count). Computed,
    never authored — a narrower category (pet ⊂ animal) scores strictly
    higher, which is what makes narrowing the conflict lever.

    A `lit` ALTERNATION counts as ONE required token and contributes ZERO gate
    depth — the same as the scalar literal it replaces. That is deliberate, not
    an oversight: it makes collapsing N sibling rules into one alternation
    rank-identical to whichever sibling would have fired, so the collapse is a
    provable no-op rather than a behaviour change wearing a refactor's clothes.
    Do not "fix" this without re-gating every collapsed family."""
    gate_depth = 0
    required = 0
    for seq in rule.match.values():
        flat = seq if seq and not isinstance(seq[0], list) else [t for s in seq for t in s]
        for tok in flat:
            if getattr(tok, "opt", None) is not None:
                continue
            required += 1
            cat = getattr(tok, "cat", None)
            if cat and tok.lit is None:
                gate_depth += len(reg.cat_ancestors(cat)) if cat in reg.category_parents else 1
    return (required, gate_depth, len(rule.where))


def specificity(match: Match, reg: Registry) -> tuple[int, int, int]:
    """Rank structural coverage without rewarding incidental phrase contents.

    A span keeps every captured unit for rendering, references and containment.
    Absorbing an article or punctuation that another reader can skip is not
    additional evidence. An explicit literal claiming the same unit still
    counts, for example when the determiner establishes definiteness.
    """
    key = rule_specificity(match.rule, reg)
    return (len(match.consumed) - len(match.incidental_units()), key[1], key[2])


def subsumes(a: Match, b: Match, reg: Registry) -> bool:
    """a strictly subsumes b: a consumed a superset of b's units and is
    strictly more specific — the narrow rule silently wins."""
    if a.phrase_assertion() and any(
        e.fact not in {"atom", "verbal_relation", "quantified"} for e in b.rule.emits
    ):
        # A longer opaque predicate says nothing about the operands of a
        # calculation inside it. Only a structured reading can replace them.
        return False
    if b.rule.overlapping:
        # An opt-in overlapping rule declares a LOCAL edge/window that must
        # coexist with an enclosing construction match. Dropping it because a
        # whole-clause rule consumed a superset would defeat the only purpose
        # of overlapping matching.
        return False
    return set(a.consumed) >= set(b.consumed) and specificity(a, reg) > specificity(b, reg)


def _licensed_object(link, slots, reading, reg, document, log):
    """A transitive activity can inherit the object of one established rate.

    Only earlier explicit facts are available. Repeated rates remain distinct
    even if both their values and their objects happen to agree.
    """
    from . import deixis
    from .rate_query import rate_subject_reference

    actor, verb = slots.get(link.actor), slots.get(link.predicate)
    if not isinstance(verb, Unit) or not isinstance(actor, Unit):
        return False
    if _unit_in_category(verb, link.standalone, reg):
        return True
    if document is None:
        return False
    subject = reference_from_unit(actor)
    candidates = [
        deixis.Referent(deixis.DISCOURSE, (index, rate.key()), sentence=index, payload=rate)
        for index, results in document.rule_results.items() if index < reading.sentence_index
        for result in results for rate in result.facts
        if isinstance(rate, Rate) and rate.measure and not rate.provenance.assumption
        and rate.verb == _lemma_of(verb)
        and rate_subject_reference(rate, document.readings, reg) == subject
    ]
    return deixis.resolve(
        candidates, deixis.Origo(sentence=reading.sentence_index), deixis.constant,
        dimension=deixis.DISCOURSE, journal=log.journal if log else None,
        source="activity-object",
    ) is not None


def _actor_support(rule, slots, reading, reg):
    """Check the original guards under each jointly admissible actor.

    Evaluated before emission, without an ask, account balance or answer.
    A projection never binds the source units. Coupled, unproved and blocked
    alternatives are withheld by the participant resolver.
    """
    declared = declared_match_tokens(rule.match)
    participants = [(name, slots.get(t.open_actor_of)) for name, t in declared.items() if t.open_actor_of]
    if not participants:
        return None
    unresolved = {}
    fixed = set()
    for name, verb in participants:
        actor = slots.get(name)
        if actor is None or verb is None or not any(
                o.need == "subject" and o.target is actor for o in verb.obligations()):
            return None
        if options := actor.features.get("actor_options"):
            unresolved[name] = dict(options)
        else:
            fixed.add(reference_from_unit(actor))
    if not unresolved:
        return None
    first = next(iter(unresolved))
    common = []
    for identity, target in unresolved[first].items():
        if (fixed - {identity}) or not all(identity in options for options in unresolved.values()):
            continue
        projections = project_references(
            {name: "@" for name in unresolved}, {**slots, "@": target}, reg,
            sentence_index=reading.sentence_index)
        if projections and _check_where(rule, projections, reading, reg):
            common.append(identity)
    if not common:
        return None
    # Attribution-only effects must be the same for ALL supported actors.
    # Comparisons instead record a pending relation for a scoped consumer.
    if rule.emits[0].fact == "measured_content_change" and len(common) != len(unresolved[first]):
        return None
    return slots[first], slots[declared[first].open_actor_of], tuple(common)


def run_rules(
    reading: Reading,
    reg: Registry,
    phase: str,
    log: ArithmeticLog | None = None,
    is_question: bool = False,
    *, document=None,
) -> list[RuleMatchResult]:
    """Match ALL rules of the phase against the sentence; no short-circuit."""
    results: list[RuleMatchResult] = []
    sentence_folds = {u.features.get("fold") for u in reading.units}
    if reading.operand_span:
        sentence_folds.add(("\0syntax", reading.operand_span.kind))
    for rule, seq, scalar_enumerations in reg.candidate_premises(phase, is_question, sentence_folds):
        if seq and seq[0].syntax and not reading.operand_span:
            continue
        for m in match_all(reading, seq, reg, overlapping=rule.overlapping,
                           sentence_initial=rule.sentence_initial):
            m.rule = rule
            m.specificity = specificity(m, reg)
            effective_slots = project_references(
                construction_references(rule, m.slots), m.slots, reg, sentence_index=reading.sentence_index
            )
            if effective_slots is None:
                continue
            # Only the declaring event may read a singleton as an amount.
            # Keep the source unit and all other matches uncounted.
            singleton = None
            if any(isinstance(u, Unit) and "event_singleton" in u.features for u in effective_slots.values()):
                valid_event = True
                for name, token in declared_match_tokens(rule.match).items():
                    item = effective_slots.get(name)
                    if not token.singleton_event_of or not isinstance(item, Unit) or "event_singleton" not in item.features:
                        continue
                    predicate = effective_slots.get(token.singleton_event_of)
                    if not isinstance(predicate, Unit) or predicate.uid != item.features["event_singleton"]:
                        valid_event = False
                        break
                    singleton = item
                    effective_slots = {**effective_slots, name: Unit(
                        item.uid, item.words, {**item.features, "value_kind": "count", "value": 1.0})}
                if not valid_event:
                    continue
            open_actor = None
            if any(isinstance(u, Unit) and u.features.get("actor_options")
                   and (token := declared_match_tokens(rule.match).get(name)) and token.open_actor_of
                   for name, u in effective_slots.items()):
                open_actor = _actor_support(rule, effective_slots, reading, reg)
                if open_actor is None:
                    continue
            elif not _check_where(rule, effective_slots, reading, reg):
                continue
            elif rule.event_roles:
                # A common head alone cannot equate two differently owned
                # or qualified givers in an otherwise grounded comparison.
                actors = [reference_from_unit(effective_slots[name])
                          for roles in rule.event_roles.values() for role, name in roles.items()
                          if role in ("actor", "comparison-actor") and name in effective_slots]
                if len(actors) > 1 and (not all(a.resolved for a in actors) or len(set(actors)) != 1):
                    continue
            if rule.object_from_rate and not _licensed_object(
                rule.object_from_rate, effective_slots, reading, reg, document, log
            ):
                continue
            narrowings = _consistent_sub_senses(rule, effective_slots, reg)
            if narrowings is None:
                continue
            m.sub_sense_narrowings = narrowings
            if rule.disambiguates:
                selected_slots = set(rule.disambiguates)
                pending_tokens = [token for s in rule.match.values() for token in s]
                while pending_tokens:
                    tok = pending_tokens.pop()
                    pending_tokens.extend(tok.opt or ())
                    if tok.slot not in selected_slots or not tok.cat:
                        continue
                    bound_u = effective_slots.get(tok.slot)
                    if not isinstance(bound_u, Unit) or len(bound_u.senses()) <= 1:
                        continue
                    root = reg.root_sense(tok.cat)
                    old_senses = set(bound_u.senses())
                    if root not in old_senses:
                        continue
                    fold = bound_u.features.get("fold", "")
                    new_lemma = None
                    if root == "noun" and "verb" in old_senses:
                        new_lemma = reg.plural_to_singular.get(fold, fold)
                    elif root in ("adjective", "preposition", "adverb") and "verb" in old_senses:
                        new_lemma = fold
                    elif root == "verb" and "noun" in old_senses:
                        new_lemma = reg.verb_lemmas.get(fold, fold)
                    if new_lemma is not None and new_lemma != bound_u.features.get("lemma"):
                        projected = Unit(bound_u.uid, bound_u.words, dict(bound_u.features))
                        projected.features["senses"] = [root]
                        projected.features["sense"] = root
                        projected.features["lemma"] = new_lemma
                        projected.features["ambiguous"] = False
                        effective_slots = dict(effective_slots)
                        effective_slots[tok.slot] = projected
            provenance = Provenance(
                source=rule.id,
                sentence=reading.sentence_index,
                assumption=reading.assumption,
            )
            if rule.group_subjects:
                from .group_scope import coordinated_property
                provenance, claim = coordinated_property(
                    provenance, rule, effective_slots, reading, reg, document)
                if claim is not None:
                    results.append(RuleMatchResult(match=m, facts=[claim]))
                    continue
                if provenance is None:
                    continue
            log_start = len(log.entries) if log is not None else 0
            facts = []
            local_modifiers = set()
            for e in rule.emits:
                if e.when_bound is not None and e.when_bound not in effective_slots:
                    continue
                emit_provenance = replace(
                    provenance,
                    distributive=e.distributive,
                    container_count=e.container_count,
                    attribution=_event_attribution(e.attribution, effective_slots, reading, reg) if e.attribution else None,
                )
                if open_actor:
                    actor, verb, alternatives = open_actor
                    attribution = emit_provenance.attribution or EventAttribution(
                        predicate=_lemma_of(verb), position=verb.span[0])
                    stated = attribution.actor if attribution.actor and attribution.actor.resolved else None
                    attribution = replace(attribution, actor=stated, reason_actor=None,
                                          actor_span=attribution.actor_span if stated else actor.span,
                                          possible_actors=alternatives)
                    emit_provenance = replace(emit_provenance, attribution=attribution)
                if e.options_from is not None:
                    # Stage 9h: whole-list emission (schemas.FactEmit
                    # .options_from) — ONE EnumeratedDisjunction over every
                    # enumeration segment, minted ONLY when the stated
                    # count equals the segment count: exhaustiveness is
                    # what the numeral licenses ("There are SIX types …:"
                    # + six listed = the list is the whole class), and a
                    # mismatched or countless enumeration emits nothing
                    # (fail closed — a partial list claims nothing).
                    # Options render exactly like the sibling per-item
                    # emit's {item.singular} so the keys join.
                    span = m.slots.get(e.options_from)
                    if not isinstance(span, tuple):
                        continue
                    options = tuple(
                        _canonical_phrase(seg, singularize_unknown=True)
                        for seg in _enumeration_segments(span)
                    )
                    count_raw = _resolve_field(
                        e.fields.get("count", ""), effective_slots, reg, False,
                        log, rule.id,
                    )
                    try:
                        count = Fraction(str(count_raw))
                    except (ValueError, ZeroDivisionError):
                        continue
                    # Cardinality licenses an exhaustive list only if each
                    # segment supplies a different canonical alternative.
                    if (len(options) < 2 or count != len(options)
                            or not all(options) or len(set(options)) != len(options)):
                        continue
                    cls_key = _resolve_field(
                        e.fields["cls"], effective_slots, reg, False, log, rule.id,
                    )
                    facts.append(EnumeratedDisjunction(
                        provenance=emit_provenance, cls=cls_key, options=options,
                    ))
                    continue
                if e.each is not None:
                    # Stage 9g: one fact per enumeration segment (see
                    # schemas.FactEmit.each). The segment binds as the
                    # reserved `item` slot, rendered like any span. An item
                    # whose NAME contains a conjunction ('Trinidad and
                    # Tobago') would split wrongly — enumeration rules must
                    # match constructions whose items are type names, where
                    # that cannot occur.
                    span = m.slots.get(e.each)
                    if not isinstance(span, tuple):
                        continue
                    token = scalar_enumerations.get(e.each)
                    for seg in _enumeration_segments(span, shared_unit=bool(token and token.enumeration_shared_unit)):
                        sub_slots = dict(effective_slots)
                        content = tuple(u for u in seg if u.sense() not in SKIPPABLE_SENSES)
                        # A category-validated member is one scalar nominal.
                        # Keep its qualifiers and reference identity for both
                        # measured and uncounted source enumerations. Legacy
                        # free-form spans keep their tuple representation.
                        sub_slots["item"] = (content[0] if e.each in scalar_enumerations else seg)
                        fact = _build_fact(
                            e.fields, e.fact, sub_slots, reg, emit_provenance,
                            log, rule.id, reading=reading,
                            temporal_perspective=e.temporal_perspective,
                            sub_sense_narrowings=narrowings,
                        )
                        if fact is None:
                            break
                        facts.append(fact)
                        facts.extend(atom_variants(fact, e.fields, sub_slots, reg))
                    else:
                        continue
                    break
                fact = _build_fact(
                    e.fields, e.fact, effective_slots, reg, emit_provenance, log, rule.id,
                    reading=reading,
                    temporal_perspective=e.temporal_perspective,
                    sub_sense_narrowings=narrowings,
                )
                if fact is None:
                    break
                if singleton is not None and isinstance(fact, Quantity):
                    verb_uid = singleton.features["event_singleton"]
                    fact = replace(fact, provenance=replace(
                        fact.provenance, predicate_uid=verb_uid,
                        footprint=(verb_uid, singleton.features["event_determiner"], singleton.uid)))
                if open_actor and isinstance(fact, BatchEvidence):
                    # Only the comparison and its possible actors are stated.
                    # No account owns this event before a scoped interpretation.
                    event = replace(fact.provenance.attribution, recipient=fact.container_ref)
                    fact = replace(fact, kind="pending-recipient-relation", entity="", entity_ref=None,
                                   provenance=replace(fact.provenance, attribution=event))
                if (isinstance(fact, BoundedActivityInquiry) and document
                        and any(document.competing_person(fact.actor_ref, m.slots[name],
                                                          reading.sentence_index, reg)
                                for name in rule.references)):
                    break
                if e.attribution and e.attribution.observation:
                    from .comparison_scope import scope_quantity
                    prep, obj = (effective_slots.get(name) for name in e.attribution.observation)
                    if prep and obj:
                        local_modifiers.add(prep.uid)
                    fact = scope_quantity(fact, prep, obj, reading, m.consumed, reg)
                if isinstance(fact, (GroupClaim, Relation, Discount)):
                    fact = replace(fact, provenance=replace(fact.provenance, footprint=tuple(m.consumed)))
                if e.total_item:
                    subject = _TEMPLATE.fullmatch(e.fields.get("scope", ""))
                    fact = _scope_total(
                        fact, effective_slots[e.total_item], reading, reg, m.consumed,
                        effective_slots.get(subject.group(1)) if subject else None,
                    )
                    if fact is None:
                        break
                if e.bare_class or isinstance(fact, (Generic, Quantified, Existential)):
                    cr, cs = _field_location(e.fields["cls"], effective_slots, reg)
                    pr, ps = _field_location(e.fields.get("then_pred", e.fields.get("pred", "")), effective_slots, reg)
                    if e.bare_class or cs or ps:
                        from .class_scope import class_reading
                        from .models.core import VerbalPredicate
                        content = [u for u in reading.units if u.sense() not in SKIPPABLE_SENSES]
                        _, anchor = _split_time_anchor(content, reg)
                        if isinstance(getattr(fact, "pred", None), VerbalPredicate) and fact.pred.recurrence:
                            anchor = ""
                        fact = class_reading(fact, e.bare_class or "explicit", reg.bare_plural_reading, reading.text,
                                             document.premise_readings if document else {},
                                             cr, cs, pr, ps, anchor)
                    if isinstance(fact, (Generic, UnresolvedClassClaim)):
                        fact = replace(fact, class_relation=cr, class_site=cs, site_relation=pr, site=ps)
                if (e.participation or e.bare_class or isinstance(fact, (Generic, Quantified, Existential))
                        or isinstance(fact, GroupTotal) and fact.members):
                    from .group_scope import scope_group
                    fact = scope_group(fact, e, effective_slots, reading, reg, document)
                    if fact is None:
                        break
                if isinstance(fact, Relation):
                    from .comparison_scope import scope_relation
                    relation = fact
                    if rule.comparison_where and not _check_where(
                        rule, effective_slots, reading, reg, predicates=rule.comparison_where,
                    ):
                        fact = None
                    else:
                        fact = scope_relation(
                            relation, reading, effective_slots, e.fields, reg,
                            consumed=m.consumed if rule.complete_comparison else None,
                            local_modifiers=local_modifiers,
                        )
                    if fact is None:
                        # A rejected standard cannot erase an independently
                        # asserted count in the preceding conjunct.
                        if rule.complete_comparison and facts and isinstance(facts[-1], Quantity):
                            count = facts[-1]
                            if count.entity_ref == relation.subject_ref:
                                facts[-1] = replace(count, provenance=replace(
                                    count.provenance, unresolved_measure=relation.measure))
                                continue
                        break
                facts.append(fact)
                # intersective decomposition (atom_variants): a no-op unless
                # the registry declares the opt-in category AND the emitted
                # fact is a positive span-pred Atom — no benchmark pack does
                # either, so every benchmark corpus is byte-identical
                facts.extend(atom_variants(fact, e.fields, effective_slots, reg))
            else:
                results.append(RuleMatchResult(match=m, facts=facts))
                continue
            if log is not None:
                del log.entries[log_start:]
    return results


def interpreted_query(query: dict, interpretation: str | None) -> dict:
    """Project a caller-confirmed query from an ordinary ask match."""
    if interpretation is None:
        return query
    for choice in query.get("__interpretations__", ()):
        if choice["id"] == interpretation:
            return choice["query"]
    raise ValueError(f"unknown interpretation {interpretation!r}")


@dataclass(frozen=True)
class BoundAsk:
    """One selection after discourse binding, local to this solve.

    Reading.record logs every edit even with tracing disabled. A new decision
    (including obligation satisfaction), different store or changed evidence
    requires another ordinary match. None is itself a completed selection.
    """
    reading: Reading
    registry: Registry
    store: FactStore
    last_decision: object
    facts: tuple
    selected: tuple[AskRule, dict[str, Any], Match] | None

    @classmethod
    def bind(cls, reading, registry, store):
        return cls(reading, registry, store, reading.decisions[-1] if reading.decisions else None,
                   tuple(store.facts), match_ask(reading, registry, store=store))

    def current(self, reading, registry, store):
        return (self.reading is reading and self.registry is registry and self.store is store
                and self.last_decision is (reading.decisions[-1] if reading.decisions else None)
                and len(self.facts) == len(store.facts)
                and all(a is b for a, b in zip(self.facts, store.facts)))


def bound_selection(reading, registry, store, bound: BoundAsk | None):
    """Direct answer/guard calls and exhaustive checks still match independently."""
    if bound is not None and not exhaustive.get() and bound.current(reading, registry, store):
        return bound.selected
    return match_ask(reading, registry, store=store)


def _change_roles(ask, slots, store, reading, reg):
    """Project a supported payer on this match only, preserving the source tie."""
    from .settlement import change_payer

    for name, token in declared_match_tokens(ask.match).items():
        subject = slots.get(name)
        if not token.open_actor_of or not subject or not (options := subject.features.get("actor_options")):
            continue
        verb = slots.get(token.open_actor_of)
        if not verb or not any(o.need == "subject" and o.target is subject for o in verb.obligations()):
            return None
        payer = change_payer(store, reg, options)
        if payer is None:
            return None
        projected = project_references({name: "@"}, {**slots, "@": payer}, reg,
                                       sentence_index=reading.sentence_index)
        if projected is None:
            return None
        return {**slots, name: projected[name]}
    return slots


def match_ask(
    reading: Reading, reg: Registry, *, store: FactStore | None = None,
    target_id: str | None = None, target_form: str | None = None,
) -> tuple[AskRule, dict[str, Any], Match] | None:
    """Match question shapes; the MOST SPECIFIC matching ask wins (max
    consumed units — a longer match read more of the question), then Σ CATEGORY
    GATE DEPTH, with id order as the deterministic tie-break. Re-landed alone
    from the reverted increment 8 per docs/negative-results.md.

    The gate-depth term is the same second key `rule_specificity` has always used
    for RULES, brought to asks: a category-gated slot read MORE than a bare typed
    one, so on an equal-length match it is the more specific reading. Without it
    the tie fell to ALPHABETICAL ID ORDER, which encodes nothing — "How many
    inches are in 3 feet?" went to ask/how-many-in-place (which reads "3 feet" as
    a PLACE and declines) purely because 'h' < 'u'. Ties are the only matches
    affected; any match that already won on length still wins.

    A supplied store filters consumers by their typed-evidence prerequisites.
    A complete question with an explicit local clause remains recognizable.
    In isolation a unique complete shape can also explain what evidence is
    missing, but it must never displace an applicable reader. Answer dispatch
    still requires applicability.
    """
    from .consumers import consumer_applicable

    class AskResolutionMismatch(Exception):
        pass

    def render(raw: str, match: Match) -> str:
        return _TEMPLATE.sub(
            lambda mm: _slot_value(match.slots[mm.group(1)], mm.group(2)), raw
        )

    def resolve_template(raw: str, match: Match) -> str | list[str]:
        whole = _TEMPLATE.fullmatch(raw)
        if whole is not None and whole.group(2) in {"members", "qualifier"}:
            name, attr = whole.groups()
            span = match.slots.get(name)
            if isinstance(span, tuple):
                token = declared_match_tokens(match.rule.match).get(name)
                if token and token.enumeration_cat and not token.enumeration_qualified:
                    if attr == "qualifier":
                        return ""
                    members = _category_enumeration(span, token.enumeration_cat, reg, strict=True)
                    if not members or any(u.features.get("owner") or u.features.get("label")
                                          or u.features.get("qualifier") for u in span):
                        raise AskResolutionMismatch
                    return list(members)
        if whole is not None and whole.group(2) == "numeric_values":
            name = whole.group(1)
            token = declared_match_tokens(match.rule.match).get(name)
            span = match.slots.get(name)
            if not token or not token.numeric_sequence or not isinstance(span, tuple):
                raise AskResolutionMismatch
            return [str(u.features["value"]) for u in span if u.sense() == "value"]
        if whole is not None and whole.group(2) == "name_list":
            span = match.slots.get(whole.group(1))
            if not isinstance(span, tuple):
                raise AskResolutionMismatch
            names = _named_enumeration(span, reg)
            if names is None:
                raise AskResolutionMismatch
            return names
        if whole is not None and whole.group(2) == "group_members":
            unit = match.slots.get(whole.group(1))
            if not isinstance(unit, Unit):
                raise AskResolutionMismatch
            members = unit.features.get("referent_group")
            if (
                not isinstance(members, tuple)
                or not members
                or not all(isinstance(member, str) and member for member in members)
                or (
                    len(members) == 1
                    and not reg.word_in_category(members[0], "persongroup")
                )
            ):
                raise AskResolutionMismatch
            return list(members)
        return render(raw, match)

    def resolve(
        fields: dict[str, str | list[str]], match: Match
    ) -> dict[str, Any]:
        resolved_fields: dict[str, Any] = {}
        for key, raw in fields.items():
            try:
                if isinstance(raw, str):
                    # A required pronoun may be recognized before its roster
                    # is resolved. Only the very same subject may defer that
                    # binding. Other group templates still require evidence.
                    if (key == "holders" and (subject := _TEMPLATE.fullmatch(raw))
                            and subject.group(2) == "group_members"
                            and fields.get("require_discourse_group") == "{" + subject.group(1) + "}"):
                        unit = match.slots.get(subject.group(1))
                        if not isinstance(unit, Unit) or not unit.features.get("referent_group"):
                            continue
                    value = resolve_template(raw, match)
                    if key == "evidence_temporal_perspective" and (slot := _TEMPLATE.fullmatch(raw)):
                        token = declared_match_tokens(match.rule.match).get(slot.group(1))
                        if token and token.singular_finite:
                            value = logic_perspective(value, reg, singular=True)
                            if value is None:
                                raise AskResolutionMismatch
                    resolved_fields[key] = value
                else:
                    values = [
                        resolve_template(template, match) for template in raw
                    ]
                    if not all(isinstance(value, str) for value in values):
                        raise AskResolutionMismatch
                    resolved_fields[key] = values
            except KeyError:
                # the template references an OPTIONAL slot that didn't bind
                # ("verb: {verb}" with the opt-group absent) — omit the key
                # and let the consumer's default apply
                continue
        if resolved_fields.get("consumer") in ("single-entity", "single-entity-elided-measure", "label-difference"):
            role = "holder" if resolved_fields["consumer"] == "label-difference" else "entity"
            reference = _template_reference(fields.get(role), match.slots)
            if reference is not None:
                resolved_fields["evidence_entity_reference"] = reference.to_dict()
        if resolved_fields.get("consumer") == "mixture-component":
            for role in ("entity", "source"):
                reference = _template_reference(fields.get(role), match.slots)
                if reference is not None:
                    resolved_fields[role + "_reference"] = reference.to_dict()
        return resolved_fields

    best: tuple[AskRule, dict[str, Any], Match] | None = None
    unsupported = []
    folds = {u.features.get("fold") for u in reading.units}
    for ask in reg.candidate_asks(folds):  # rule order also breaks ties between forms
        if target_id is not None and ask.id != target_id:
            continue
        if ask.match["question"][0].syntax:
            if not reading.calculation or reading.calculation.kind != ask.match["question"][0].slot:
                continue
            ask = ask.model_copy()
            ask._question_form = reading.calculation.form
        if target_form is not None and ask.question_form != target_form:
            continue
        seq = ask.match["question"]
        m = match_sequence(reading, seq, reg)
        if m is None:
            continue
        # Keep the winning ask attached to the ordinary Match just as premise
        # matching attaches its PatternRule.  Ask-level structural obligation
        # satisfaction uses this shared match contract after discourse binding.
        m.rule = ask  # type: ignore[assignment]
        if ask.resolves.get("consumer") == "change":
            projected = _change_roles(ask, m.slots, store, reading, reg)
            if projected is None:
                continue
            m.slots = projected
        if not _check_where(ask, m.slots, reading, reg):
            continue
        narrowings = _consistent_sub_senses(ask, m.slots, reg)
        if narrowings is None:
            continue
        m.sub_sense_narrowings = narrowings
        try:
            if ask.interpretations:
                resolved = {
                    "__clarification__": render(ask.clarification or "", m),
                    "__interpretations__": tuple(
                        {
                            "id": choice.id,
                            "label": render(choice.label, m),
                            "description": render(choice.description, m),
                            "kind": choice.kind,
                            "query": resolve(choice.resolves, m),
                        }
                        for choice in ask.interpretations
                    ),
                }
            else:
                resolved = resolve(ask.resolves, m)
                if seq[0].syntax:
                    resolved.update(reading.calculation.fields)
        except AskResolutionMismatch:
            continue
        if store is not None and not consumer_applicable(resolved, store, reg):
            from .source_coverage import uncovered_units

            if uncovered_units(reading, m.consumed):
                continue
            if not any(not spec.when_bound or spec.when_bound in m.slots for spec in ask.local_evidence):
                if (reading.sentence_index == 0 and not reading.assumption
                        and not store.facts and store.clean and not store.quarantined):
                    unsupported.append((ask, resolved, m))
                continue
        if best is None or _ask_rank(m, ask, reg) > _ask_rank(best[2], best[0], reg):
            best = (ask, resolved, m)
    return unsupported[0] if best is None and len(unsupported) == 1 else best


def _ask_rank(m: Match, ask: AskRule, reg: Registry) -> tuple[int, int]:
    """(consumed units, Σ category-gate depth) — see match_ask. Strictly `>`
    keeps id order as the final tie-break, exactly as before."""
    gate_depth = 0
    for tok in ask.match["question"]:
        if getattr(tok, "opt", None) is not None:
            continue
        cat = getattr(tok, "cat", None)
        if cat and tok.lit is None:
            gate_depth += len(reg.cat_ancestors(cat)) if cat in reg.category_parents else 1
    return (len(m.consumed), gate_depth)
