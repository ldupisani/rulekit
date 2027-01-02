"""Schedules, journeys, commerce, resource accounting, and batch evidence fact models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..reference_identity import ReferenceIdentity
from .core import Fact


@dataclass(frozen=True)
class AgeAtYear(Fact):
    """One entity's stated age at an absolute calendar-year coordinate.

    This is deliberately not a timestamped :class:`Quantity`.  A dated age
    may be projected because age advances with elapsed years; an arbitrary
    dated quantity may not.  Keeping the source coordinate first-class also
    prevents a lone dated age from leaking into an undated ``how old`` ask.

    The identity qualifiers mirror ``Quantity`` sufficiently to keep
    same-headed people distinct.  Pattern templates render a missing optional
    feature as ``""``; normalizing that representation here keeps fact keys
    and Designer output honest.
    """

    entity: str
    measure: str
    value: float
    year: float
    verb: str = "be"
    owner: str | None = None
    qualifier: str | None = None
    label: str | None = None

    def __post_init__(self) -> None:
        for field_name in ("owner", "qualifier", "label"):
            if getattr(self, field_name) == "":
                object.__setattr__(self, field_name, None)

    def key(self) -> tuple:
        return (
            "age-at-year",
            self.entity,
            self.owner,
            self.qualifier,
            self.label,
            self.measure,
            self.year,
        )

    def value_part(self) -> Any:
        return self.value


@dataclass(frozen=True)
class TaskCompletionDuration(Fact):
    """One participant's exact elapsed duration for completing one task.

    This is intentionally separate from :class:`Quantity`: an elapsed time
    is neither a holding nor an additive event amount.  The declared unit is
    preserved so the dedicated comparative consumer can use the registry's
    conversion graph without widening ordinary quantity folds to durations.
    """

    participant: str
    task: str
    elapsed: float
    unit: str
    verb: str

    def key(self) -> tuple:
        return ("task-completion-duration", self.participant, self.task)

    def value_part(self) -> Any:
        return (self.elapsed, self.unit, self.verb)


@dataclass(frozen=True)
class RateThreshold(Fact):
    """A policy boundary per session, never a performed duration."""

    entity: str
    activity: str
    unit: str
    value: float
    period: str
    tier: str

    def key(self) -> tuple:
        return ("rate-threshold", self.entity, self.tier, self.provenance.sentence)

    def value_part(self) -> Any:
        return (self.activity, self.unit, self.value, self.period)


@dataclass(frozen=True)
class RatePremium(Fact):
    """A tier's additive fraction of a described base rate."""

    tier: str
    basis: str
    descriptor: str
    fraction: float

    def key(self) -> tuple:
        return ("rate-premium", self.tier, self.provenance.sentence)

    def value_part(self) -> Any:
        return (self.basis, self.descriptor, self.fraction)


@dataclass(frozen=True)
class RepeatedActivityDuration(Fact):
    """Per-period activity duration and a separate explicit repeat count."""

    entity: str
    activity: str
    elapsed: float
    unit: str
    period: str
    value: float

    def key(self) -> tuple:
        return ("repeated-activity-duration", self.entity, self.activity,
                self.provenance.sentence)

    def value_part(self) -> Any:
        return (self.elapsed, self.unit, self.period, self.value)


@dataclass(frozen=True)
class EventCadence(Fact):
    """One carrier event per interval, not a constant quantity rate."""

    entity: str
    verb: str
    series: str
    value: float
    elapsed: float
    unit: str
    entity_qualifier: str = ""

    def key(self) -> tuple:
        return ("event-cadence", self.entity, self.series, self.provenance.sentence)

    def value_part(self) -> Any:
        return (self.verb, self.value, self.elapsed, self.unit, self.entity_qualifier)


@dataclass(frozen=True)
class SequenceTotal(Fact):
    """An event amount over a bounded interval, never a per-event holding."""

    entity: str
    verb: str
    measure: str
    value: float
    elapsed: float
    unit: str
    entity_qualifier: str = ""

    def key(self) -> tuple:
        return ("sequence-total", self.entity, self.measure, self.provenance.sentence)

    def value_part(self) -> Any:
        return (self.verb, self.value, self.elapsed, self.unit, self.entity_qualifier)


@dataclass(frozen=True)
class SequenceStep(Fact):
    """Adjacent terms obey next = factor * previous + offset.

    The series is a class of distinct occurrences, not one self-related
    holder. It must never enter the ordinary two-holder Relation solver.
    """

    series: str
    measure: str
    factor: float = 1.0
    offset: float = 0.0

    def key(self) -> tuple:
        return ("sequence-step", self.series, self.measure, self.provenance.sentence)

    def value_part(self) -> Any:
        return (self.factor, self.offset)


ORDERED_SEQUENCE_KINDS = (EventCadence, SequenceTotal, SequenceStep)


@dataclass(frozen=True)
class AccumulationWindow(Fact):
    """A resource-saving interval, not a holding or an initial balance."""

    entity: str
    measure: str
    elapsed: float
    unit: str
    cadence: str
    owner: str = ""

    def key(self):
        return ("accumulation-window", self.entity, self.provenance.sentence)

    def value_part(self):
        return (self.measure, self.elapsed, self.unit, self.cadence, self.owner)


@dataclass(frozen=True)
class EarningRate(Fact):
    """A quoted periodic, service or excess rate, never earned cash.

    The Rate arithmetic protocol is shared; the distinct fact kind prevents
    ordinary holding/rate consumers from discarding its settlement scope.
    A missing service object remains unresolved until a unique declaration
    links the same actor and activity to an object.
    """

    entity: str
    measure: str
    per: str
    value: float
    verb: str
    basis: str
    source: str = ""
    position: int = 0
    numerator: float | None = None
    denominator: float | None = None
    entity_ref: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "entity"})

    def key(self):
        return ("earning-rate", self.entity, self.provenance.sentence, self.position)

    def value_part(self):
        return (self.measure, self.per, self.value, self.verb, self.basis, self.source,
                self.entity_ref.key() if self.entity_ref else None)


@dataclass(frozen=True)
class ServiceScope(Fact):
    """A participant offers an activity on an object; no count is asserted."""

    entity: str
    verb: str
    item: str

    def key(self):
        return ("service-scope", self.entity, self.verb, self.item, self.provenance.sentence)


@dataclass(frozen=True)
class PurchaseEndpoint(Fact):
    """A quoted whole-target cost or cash remaining after its purchase.

    Target units and qualifiers stay separate: a pair is not one shoe.
    The quoted stage alone never establishes that a purchase took place.
    """

    entity: str
    item: str
    qualifier: str
    stage: str
    measure: str
    value: float
    unit: str = ""
    owner: str = ""
    unit_qualifier: str = ""

    def key(self):
        return ("purchase-endpoint", self.entity, self.stage, self.provenance.sentence)

    def value_part(self):
        return (self.item, self.qualifier, self.measure, self.value, self.unit,
                self.owner, self.unit_qualifier)


EARNINGS_ACCOUNT_KINDS = (AccumulationWindow, EarningRate, ServiceScope, PurchaseEndpoint)


@dataclass(frozen=True)
class CommercialTerm(Fact):
    """A scoped quote, not cash held: setup cost, unit cost or sale price.

    A relative sale quote retains its factor until one preceding unit cost
    supplies its reference. An omitted producer or product remains unresolved.
    """

    entity: str
    item: str
    basis: str
    measure: str
    value: float
    qualifier: str = ""
    period: str = ""

    def key(self):
        return ("commercial-term", self.entity, self.item, self.basis,
                self.provenance.sentence, self.qualifier, self.period)

    def value_part(self):
        return (self.measure, self.value)


@dataclass(frozen=True)
class ProportionalBaseEvidence(Fact):
    """A scoped share or additive change of one changing resource base."""
    kind: str
    entity: str
    resource: str
    value: float
    period: str = ""
    scope: tuple[str, ...] = ()
    measure: str = ""
    owner: str = ""

    def key(self):
        return ("proportional-base", self.provenance.sentence, self.kind)

    def value_part(self):
        return (self.entity, self.resource, self.value, self.period, self.scope, self.measure, self.owner)



@dataclass(frozen=True)
class AllocationGroup(Fact):
    """An exhaustive named recipient set for one shared resource."""
    source: str
    resource: str
    members: tuple[str, ...]
    value: float | None = None

    def key(self):
        return ("allocation-group", self.provenance.sentence)

    def value_part(self):
        return (self.source, self.resource, self.members, self.value)


@dataclass(frozen=True)
class IndexedPathEvidence(Fact):
    """A bounded path's checkpoints, component distances and endpoint."""
    kind: str
    entity: str
    checkpoint: str = ""
    index: str = ""
    value: float = 0
    measure: str = ""
    route: str = ""
    site: str = ""

    def key(self):
        return ("indexed-path", self.provenance.sentence, self.kind, self.index)

    def value_part(self):
        return (self.entity, self.checkpoint, self.value, self.measure, self.route, self.site)


@dataclass(frozen=True)
class RegionEvidence(Fact):
    """One named measurement of a resource, or explicit scope for its removal.

    Measurements sharing a source position describe one region. A direct
    scalar amount carries its quantity basis instead of a geometric axis.
    Neither material identity nor stock form implies a measurement basis.
    """
    stage: str
    material: str
    entity: str
    shape: str
    value: float
    unit: str
    position: int
    dimension: str = ""
    quantity: str = ""
    source_scope: str = ""
    entity_number: str = ""

    def key(self):
        return ("region", self.provenance.sentence, self.position, self.stage, self.dimension)

    def value_part(self):
        return (self.material, self.entity, self.shape, self.value, self.unit,
                self.dimension, self.quantity, self.source_scope, self.entity_number)


@dataclass(frozen=True)
class MeasuredComponent(Fact):
    """A stated amount or numerical comparison between explicitly unit-labelled components."""
    entity: str
    component: str
    measure: str
    value: float
    reference: str = ""
    reference_measure: str = ""
    product: str = ""
    companion: str = ""

    def key(self):
        return ("measured-component", self.entity, self.component, self.measure, self.provenance.sentence)

    def value_part(self):
        return (self.value, self.reference, self.reference_measure, self.product, self.companion)


@dataclass(frozen=True)
class AllocationRatio(Fact):
    """Ordered participants' relative shares of an allocation or joint holding.

    Only an explicitly asserted holding can anchor a joint possession.
    Raw parts and the declared group size remain source-auditable.
    """

    resource: str
    source: str
    first: str
    second: str
    numerator: float
    denominator: float
    group_size: float
    # A distribution from a source does not state the recipients' joint holdings.
    holding: bool = False

    def key(self):
        return ("allocation-ratio", self.resource, self.source, self.first,
                self.second, self.provenance.sentence)

    def value_part(self):
        return (self.numerator, self.denominator, self.group_size)


@dataclass(frozen=True)
class InventoryScope(Fact):
    """One explicitly enumerated opening inventory, before any withdrawals."""

    container: str
    item: str

    def key(self):
        return ("inventory-scope", self.container, self.item, self.provenance.sentence)

    def value_part(self):
        return ()


@dataclass(frozen=True)
class InventoryWithdrawal(Fact):
    """An actor's absolute or explicitly anchored proportional removal."""

    actor: str
    item: str
    qualifier: str
    value: float | None = None
    factor: float | None = None
    standard_actor: str = ""
    standard_item: str = ""
    standard_qualifier: str = ""

    recipient: str = ""

    def key(self):
        return ("inventory-withdrawal", self.actor, self.item, self.qualifier,
                self.provenance.sentence)

    def value_part(self):
        return (self.value, self.factor, self.standard_actor, self.standard_item,
                self.standard_qualifier, self.recipient)


@dataclass(frozen=True)
class JourneyLeg(Fact):
    """One-way cost of an actor's exact route and travel mode."""

    entity: str
    mode: str
    destination: str
    value: float
    unit: str
    destination_owner: str = ""

    def key(self):
        return ("journey-leg", self.entity, self.mode, self.destination, self.provenance.sentence)

    def value_part(self):
        return (self.value, self.unit, self.destination_owner)


@dataclass(frozen=True)
class JourneySchedule(Fact):
    """Explicit repetitions per period, with directions kept separate."""

    entity: str
    mode: str
    destination: str
    value: float
    period: str
    legs: float

    def key(self):
        return ("journey-schedule", self.entity, self.mode, self.destination,
                self.period, self.provenance.sentence)

    def value_part(self):
        return (self.value, self.legs)


@dataclass(frozen=True)
class JourneyExtra(Fact):
    """A complete additional journey distance, not another one-way leg."""

    entity: str
    mode: str
    value: float
    unit: str
    period: str

    def key(self):
        return ("journey-extra", self.entity, self.mode, self.period, self.provenance.sentence)

    def value_part(self):
        return (self.value, self.unit)


@dataclass(frozen=True)
class JourneyPace(Fact):
    """A travel capability quote, not an asserted activity Rate."""

    entity: str
    mode: str
    measure: str
    per: str
    value: float

    def key(self):
        return ("journey-pace", self.entity, self.mode, self.provenance.sentence)

    def value_part(self):
        return (self.measure, self.per, self.value)


JOURNEY_KINDS = (JourneyLeg, JourneySchedule, JourneyExtra, JourneyPace)


@dataclass(frozen=True)
class RateScope(Fact):
    """The activity to which one participant's stated rate applies.

    ``Natalia earns $12 an hour for gardening`` does not license applying
    that rate to every elapsed duration associated with Natalia.  This fact
    preserves the explicit ``for ACTIVITY`` restriction independently of the
    numeric :class:`Rate`, so consumers can require an exact activity match.
    """

    participant: str
    activity: str
    verb: str

    def key(self) -> tuple:
        return ("rate-scope", self.participant, self.verb)

    def value_part(self) -> Any:
        return self.activity


@dataclass(frozen=True)
class ActivityDuration(Fact):
    """One participant's elapsed time spent on a named activity.

    This is not a Quantity holding: ``50 minutes of gardening`` records a
    duration qualified by an activity.  Keeping the unit and temporal label
    explicit permits ordinary conversion while preventing the duration from
    being borrowed by an unrelated rate.
    """

    participant: str
    activity: str
    elapsed: float
    unit: str
    verb: str
    time: str | None = None

    def key(self) -> tuple:
        return (
            "activity-duration",
            self.participant,
            self.activity,
            self.verb,
            self.time,
        )

    def value_part(self) -> Any:
        return (self.elapsed, self.unit)


@dataclass(frozen=True)
class ResourceAllocation(Fact):
    """An amount-bearing account phrase, before it has an event or owner.

    Source spans identify the exact grammatical head and amount. Recognizing
    this phrase alone does not establish whose allocation it is.
    """

    account: str
    measure: str
    value: float
    head_span: str
    amount_span: str
    owner: str = ""
    qualifier: str = ""
    amount_owner: str = ""
    period: str = ""

    def key(self) -> tuple:
        return ("resource-allocation", self.provenance.sentence, self.head_span)

    def value_part(self) -> Any:
        return (self.account, self.owner, self.amount_owner, self.qualifier, self.measure, self.value, self.amount_span, self.period)


@dataclass(frozen=True)
class PopulationEvidence(Fact):
    """A scoped population count or a classified share at an exact boundary.

    Numeric boundaries remain source operands; categorical boundaries retain
    their labels without inventing an ordering or converting them to counts.
    """
    kind: str
    position: int
    entity: str = ""
    member: str = ""
    scope: str = ""
    value: float = 0.0
    assessment: str = ""
    operator: str = ""
    boundary_label: str = ""
    boundary_value: float | None = None

    def key(self):
        return ("population-evidence", self.provenance.sentence, self.position, self.kind)

    def value_part(self):
        return (self.entity, self.member, self.scope, self.value, self.assessment,
                self.operator, self.boundary_label, self.boundary_value)


@dataclass(frozen=True)
class SpecificationEvidence(Fact):
    """Input/output roles of a specification and its explicitly stated application.

    Identical substance names and unit names do not collapse input into output.
    Values remain raw until one explicit ratio reuse and event are validated.
    """
    kind: str
    position: int
    entity: str = ""
    output_item: str = ""
    input_item: str = ""
    measure: str = ""
    value: float = 0.0
    output_measure: str = ""
    output_value: float = 0.0
    # A sized package has a modifier amount and, independently, a head count.
    output_container: str = ""
    output_number: str = ""
    output_count: float | None = None
    actor: str = ""
    actor_ref: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "actor"})
    activity: str = ""
    scope: str = ""
    population: float = 0.0
    scope_ref: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "scope"})
    population_item: str = ""

    def key(self):
        return ("specification-evidence", self.provenance.sentence, self.position, self.kind)

    def value_part(self):
        return (self.entity, self.output_item, self.input_item, self.measure, self.value,
                self.output_measure, self.output_value, self.output_container, self.output_number,
                self.output_count, self.actor, self.actor_ref.key() if self.actor_ref else None,
                self.activity, self.scope, self.population,
                self.scope_ref.key() if self.scope_ref else None, self.population_item)


@dataclass(frozen=True)
class BatchEvidence(Fact):
    """An opening population, independent acquisition, or local batch evidence.

    Source identity distinguishes equal-sized batches. Fractions remain raw
    evidence until a consumer checks scope, item identity and, for partitions,
    order and exhaustiveness. Classification alone does not assert removal.
    A uniform holder prefix records its content count in ``per_member``;
    a collective prefix records its combined content count in ``subtotal``.
    """

    kind: str
    entity: str
    measure: str
    value: float
    position: int
    verb: str = ""
    marker: str = ""
    fraction: float = 1.0
    container: str = ""
    attribute: str = ""
    sign: float = 0.0
    acquisition: str = ""
    acquisition_ref: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "acquisition"})
    per_member: float = 0.0
    # Contents of each inner unit in an explicitly nested collection.
    content_count: float = 0.0
    subtotal: float = 0.0
    year: float | None = None  # reference period, independent of the event time
    members: tuple[str, ...] = ()
    entity_ref: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "entity"})
    container_ref: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "container"})

    # The location and action of an arrangement are independent of its
    # purpose, capacity, intended participants and actual attendance.
    site: str = ""
    site_relation: str = ""
    site_ref: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "site"})
    placement: str = ""
    entity_number: str = ""

    @property
    def source_position(self) -> tuple[int, int]:
        return self.provenance.sentence, self.position

    def key(self):
        return ("batch-evidence", self.provenance.sentence, self.position, self.kind)

    def value_part(self):
        return (self.entity, self.measure, self.value, self.verb,
                self.marker, self.fraction, self.container, self.attribute,
                self.sign, self.acquisition, self.per_member, self.subtotal, self.members,
                self.entity_ref.key() if self.entity_ref else None,
                self.acquisition_ref.key() if self.acquisition_ref else None, self.content_count,
                self.container_ref.key() if self.container_ref else None,
                self.site, self.site_relation, self.placement, self.entity_number,
                self.site_ref.key() if self.site_ref else None)


@dataclass(frozen=True)
class CohortDiscount(BatchEvidence):
    """A monetary saving for members of a subgroup, optionally subject to a measured boundary."""

    operator: str = ""
    boundary_value: float | None = None
    boundary_unit: str = ""
    inclusive_marker: str = ""

    def value_part(self):
        return (*super().value_part(), self.operator, self.boundary_value, self.boundary_unit,
                self.inclusive_marker)


@dataclass(frozen=True)
class ActivityAccountEvidence(BatchEvidence):
    """Account activity with independently preserved reporting-period scope.

    A period's head and full reference remain separate from its duration:
    the current week is an accounting scope, not seven days of work. The
    inherited marker remains available for continuation/correction roles.
    """

    reporting_period: str = ""
    prior_period: str = ""
    reporting_period_ref: ReferenceIdentity | None = field(
        default=None, metadata={"reference_for": "reporting_period"})
    prior_period_ref: ReferenceIdentity | None = field(
        default=None, metadata={"reference_for": "prior_period"})

    def value_part(self):
        return (*super().value_part(), self.reporting_period, self.prior_period,
                self.reporting_period_ref.key() if self.reporting_period_ref else None,
                self.prior_period_ref.key() if self.prior_period_ref else None)


@dataclass(frozen=True)
class AccountEntry(Fact):
    """Source-local liability evidence, distinct from spendable cash.

    A limit is permission, a draw creates debt, a repayment reduces it, and
    a settlement requirement supplies a deadline without asserting payment.
    Empty actors require an explicit coordinated antecedent before use.
    """

    kind: str
    position: int
    entity: str = ""
    account: str = ""
    measure: str = ""
    value: float | None = None
    time: str = ""
    deadline: str = ""
    owner: str = ""
    reference_owner: str = ""
    description: str = ""
    qualifier: str = ""
    attachment: str = ""
    entity_number: str = ""

    @property
    def is_draw(self) -> bool:
        return self.kind in {"full-draw", "amount-drawn"}

    def key(self) -> tuple:
        return ("account-entry", self.provenance.sentence, self.position, self.kind)

    def value_part(self):
        return (self.entity, self.account, self.measure, self.value,
                self.time, self.deadline, self.owner, self.reference_owner,
                self.description, self.qualifier, self.attachment, self.entity_number)


@dataclass(frozen=True)
class ResourceBalance(Fact):
    """An explicit opening allocation or its closing remainder.

    The account label and participant must agree before a consumer may use
    these as the two endpoints of a conservation equation.
    """

    entity: str
    account: str
    stage: str
    measure: str
    value: float
    owner: str = ""
    qualifier: str = ""
    allocation_span: str = ""
    event: int = -1

    def key(self) -> tuple:
        return ("resource-balance", self.entity, self.account, self.qualifier, self.owner, self.stage,
                self.provenance.sentence)

    def value_part(self) -> Any:
        return (self.measure, self.value, self.allocation_span, self.event)


@dataclass(frozen=True)
class PurchaseTotal(Fact):
    """A stated transaction total, distinct from a budget or a unit price."""

    entity: str
    measure: str
    value: float
    position: int
    event: int

    def key(self) -> tuple:
        return ("purchase-total", self.entity, self.provenance.sentence, self.position)

    def value_part(self):
        return (self.measure, self.value, self.event)


@dataclass(frozen=True)
class Expenditure(Fact):
    """A total resource cost tied to a purchase target, never a unit price.

    An actual purchase may leave its cost unstated (value and measure None).
    Position distinguishes repeated costs even within the same sentence.
    """

    entity: str
    item: str
    verb: str
    value: float | None = None
    measure: str | None = None
    qualifier: str = ""
    position: int = 0
    event: int = 0
    basis: str = "purchase"
    supplier: str = ""
    supplier_qualifier: str = ""
    channel: str = ""
    account: str = ""
    account_qualifier: str = ""
    account_owner: str = ""
    account_span: str = ""
    # A counted purchase with an explicit per-unit price is not a stated
    # total. Keep both operands and their source positions until used.
    quantity: float | None = None
    unit_price: float | None = None
    quantity_position: int = -1
    # A whole-lot price does not multiply by its descriptive mass/count.
    lot_measure: str = ""
    lot_quantity: float | None = None
    lot_position: int = -1
    # A relative price points to one other purchase by this participant.
    cost_reference: str = ""
    cost_reference_qualifier: str = ""
    cost_factor: float | None = None
    cost_factor_position: int = -1
    # False when the list or buyer identity is not fully represented.
    complete: bool = True
    uniform_price: bool = False

    def key(self) -> tuple:
        return ("expenditure", self.entity, self.provenance.sentence,
                self.position, self.item, self.qualifier)

    def value_part(self) -> Any:
        return (self.verb, self.measure, self.value, self.basis, self.supplier,
                self.supplier_qualifier, self.channel, self.account,
                self.account_qualifier, self.account_owner, self.account_span,
                self.quantity, self.unit_price, self.quantity_position,
                self.lot_measure, self.lot_quantity, self.lot_position,
                self.cost_reference, self.cost_reference_qualifier,
                self.cost_factor, self.cost_factor_position, self.complete, self.uniform_price)


@dataclass(frozen=True)
class ResourceAccountingIssue(Fact):
    """Inspectable evidence that a resource interval is not closed/read.

    Consumers use these shared reading results; they do not reinterpret verbs
    or decide grammatical completeness themselves.
    """

    position: int
    reason: str
    # A cash-balance gap need not affect a separately stated purchase cost.
    # Existing producers default to the conservative, cross-resource scope.
    domain: str = "resource"

    def key(self) -> tuple:
        return ("resource-accounting-issue", self.provenance.sentence, self.position, self.reason)

    def value_part(self) -> Any:
        return (self.reason, self.domain)


@dataclass(frozen=True)
class BoundedActivityInquiry(Fact):
    """A non-assertive inquiry about one activity over a stated duration.

    ``Aven is wondering how much bread she can eat in one day`` does not
    state an eating rate or amount.  It does, however, establish the actor,
    theme, activity, and discourse interval that a later explicit totality
    event (``she eats it all``) may refer back to.  Keeping that frame as its
    own fact prevents the embedded question from folding into bogus
    membership or holding facts.
    """

    seeker: str
    actor: str
    activity: str
    content: str
    elapsed: float
    unit: str
    occurrence: int
    actor_ref: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "actor"})
    seeker_ref: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "seeker"})

    def key(self) -> tuple:
        return (
            "bounded-activity-inquiry",
            self.seeker_ref, self.actor_ref,
            self.activity,
            self.content,
            self.occurrence,
        )

    def value_part(self) -> Any:
        return (self.elapsed, self.unit)


