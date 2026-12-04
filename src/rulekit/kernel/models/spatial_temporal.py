"""Spatial, mixture, container, temporal, and location fact models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..reference_identity import ReferenceIdentity, flat_reference
from .core import Fact

@dataclass(frozen=True)
class SpatialPlacement(Fact):
    """One entity positioned relative to a supporting reference object.

    This is deliberately not a property of the reference object.  Placing a
    vessel on an instrument changes the spatial relation between them; it does
    not make the vessel's mass an intrinsic property of the instrument.  The
    relation is retained explicitly so a later consumer can distinguish
    ``on`` from another supported spatial configuration.
    """

    entity: str
    reference: str
    relation: str
    occurrence: int | None = None

    def key(self) -> tuple:
        return ("spatial-placement", self.entity, self.occurrence)

    def value_part(self) -> Any:
        return (self.reference, self.relation)


@dataclass(frozen=True)
class MixtureEvidence(Fact):
    """Sample, composition or ordered process evidence for a mixture.

    Empty basis preserves the elementary same-dimension convention; explicit
    bases are never discarded. Entity/source identify the sample independently
    of its material. Non-numeric process evidence has value zero and is excluded
    from the numeric-mention audit, but must still be consumed.
    """

    kind: str
    source: str
    value: float
    entity: str = ""
    component: str = ""
    measure: str = ""
    basis: str = ""
    solvent: str = ""
    container: str = ""
    other_entity: str = ""
    other_source: str = ""
    retained: str = ""
    entity_reference: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "entity"})
    source_reference: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "source"})
    other_entity_reference: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "other_entity"})
    other_source_reference: ReferenceIdentity | None = field(default=None, metadata={"reference_for": "other_source"})

    def key(self) -> tuple:
        return ("mixture-evidence", self.kind, self.source, self.entity,
                self.component, self.other_entity, self.other_source,
                self.entity_reference, self.source_reference,
                self.other_entity_reference, self.other_source_reference,
                self.provenance.sentence)

    def value_part(self) -> Any:
        return (self.value, self.measure, self.basis, self.solvent, self.retained)


@dataclass(frozen=True)
class MeasuredContentChange(Fact):
    """One ordered change to the contents of a measured container.

    ``operation`` describes the effect on the aggregate reading, not an
    invented quantity for the added substance:

    - ``set_total`` records a stated resulting total;
    - ``multiply_total`` scales the prior total; and
    - ``add_quantity`` adds a stated amount in ``measure`` units.

    The content remains explicit even when its own amount is unknown.  Thus
    "enough brine to bring the weight to 4 kg" does not falsely assert that
    the brine itself weighs 4 kg.  ``container`` may carry the reserved
    discourse sentinel used by a rule whose surface omits the already-active
    measured container; the consumer resolves that sentinel only against one
    unique prior measurement stream.

    Numeric values are use-gated by ``guards.py``: merely extracting an update
    cannot account for a number.  A committing consumer must actually apply
    every update in narration order.
    """

    container: str
    content: str
    operation: str
    value: float
    dimension: str | None = None
    measure: str | None = None
    occurrence: int | None = None
    # Some scaling verbs encode the factor without a separate numeric operand.
    explicit_factor: bool = field(default=False, repr=False, compare=False)

    def key(self) -> tuple:
        return ("measured-content-change", self.container, self.occurrence)

    def value_part(self) -> Any:
        return (
            self.content,
            self.operation,
            self.value,
            self.dimension,
            self.measure,
        )


@dataclass(frozen=True)
class ContainerContent(Fact):
    """A named content introduced into a resolved container at one event.

    This is the inspectable container/content projection of a
    :class:`MeasuredContentChange`.  It carries no invented amount: the event
    may state only its effect on an aggregate reading.  Later containment
    reasoning can use the ordered events without reverse-engineering an
    internal active-stream sentinel.
    """

    container: str
    content: str
    operation: str
    occurrence: int

    def key(self) -> tuple:
        return (
            "container-content",
            self.container,
            self.content,
            self.occurrence,
        )

    def value_part(self) -> Any:
        return self.operation


@dataclass(frozen=True)
class TotalityTransfer(Fact):
    """A complete anaphoric collection placed into one destination.

    The surface may leave the collection's measure implicit ("put them all
    in the jar").  The source and destination remain explicit so saturation
    can resolve the transfer only when the source has one unambiguous
    non-container content total.  No amount is invented by this fact itself.
    """

    source: str
    destination: str
    verb: str
    occurrence: int
    # An explicit "both PACKAGE" surface selects two previously introduced
    # qualified package classes.  The ordinary anaphoric "them all" form
    # leaves this unset and retains its established unique-content contract.
    package_class_count: int | None = None
    # Explicit package-group surfaces retain their package and content heads.
    # They constrain which prior package quantities may satisfy the transfer;
    # neither field supplies an amount by itself.
    package: str | None = None
    content: str | None = None

    def key(self) -> tuple:
        return (
            "totality-transfer",
            self.source,
            self.destination,
            self.occurrence,
        )

    def value_part(self) -> Any:
        return (
            self.verb,
            self.package_class_count,
            self.package,
            self.content,
        )


@dataclass(frozen=True)
class TotalityEvent(Fact):
    """A participant performs an activity on one complete anaphoric pool.

    The surface deliberately carries no amount (``she eats it all``).  A
    synthesizer may materialize event quantities only when one compatible
    bounded inquiry and its acquired/held content totals identify the pool.
    """

    entity: str
    verb: str
    occurrence: int

    def key(self) -> tuple:
        return ("totality-event", self.entity, self.verb, self.occurrence)

    def value_part(self) -> Any:
        return True


@dataclass(frozen=True)
class ContainerCapacityInquiry(Fact):
    """A person's explicitly framed question about one container's capacity.

    This is discourse context, not evidence that the container has any
    particular capacity.  ``content`` is optional because ordinary assessment
    frames such as "measuring the capacity of a jar" name the container before
    a later clause identifies what is being counted.
    """

    seeker: str
    container: str
    content: str | None = None

    def __post_init__(self) -> None:
        if self.content == "":
            object.__setattr__(self, "content", None)

    def key(self) -> tuple:
        return (
            "container-capacity-inquiry",
            self.seeker,
            self.container,
            self.content,
        )


@dataclass(frozen=True)
class ContainerCapacityObservation(Fact):
    """Evidence constraining how much of one content a container can hold.

    ``all_available_fit`` establishes only a confirmed lower bound: every
    available item fitted, but a larger amount might also fit.
    ``remainder_after_fill`` is exact when the container is explicitly full:
    capacity is the available amount minus the stated remainder.  A missing
    container is resolved only through one compatible capacity inquiry.
    """

    content: str
    mode: str
    value: float = 0.0
    container: str | None = None

    def __post_init__(self) -> None:
        if self.container == "":
            object.__setattr__(self, "container", None)

    def key(self) -> tuple:
        return (
            "container-capacity-observation",
            self.provenance.sentence,
            self.container,
            self.content,
            self.mode,
        )

    def value_part(self) -> Any:
        return self.value


@dataclass(frozen=True)
class Before(Fact):
    """A strict ordering between two event identities.

    Relative event-time markers are observed as :class:`EventTime` facts;
    document inference emits this relation only when their pack-declared
    offsets differ.  Equal offsets assert simultaneity only through their
    shared coordinate and do not produce either direction.
    """

    earlier: str
    later: str

    def key(self) -> tuple:
        return ("before", self.earlier, self.later)


@dataclass(frozen=True)
class EventTime(Fact):
    """One predicate occurrence anchored by a relative temporal marker.

    ``event`` is a runtime-local identity (sentence plus verb unit), while
    the human-readable predicate fields keep the fact inspectable. ``offset``
    is read exclusively from pack data; the kernel contains no marker list.
    """

    event: str
    entity: str
    verb: str
    marker: str
    offset: float
    obj: str | None = None

    def key(self) -> tuple:
        return ("event-time", self.event)

    def value_part(self) -> Any:
        return (self.entity, self.verb, self.obj, self.marker, self.offset)


@dataclass(frozen=True)
class LocationEvent(Fact):
    """One event's exact effect on an entity's location fluent.

    ``effect`` is deliberately small and inspectable: ``initiates`` starts a
    location state, ``terminates`` ends one, and ``holds`` / ``not-holds``
    directly observe its positive or negative state at the event's stated
    time. The vocabulary that licenses an effect lives in pack categories;
    this fact only preserves the resulting event graph.
    """

    event: str
    entity: str
    place: str
    effect: str

    def key(self) -> tuple:
        return ("location-event", self.event, self.entity, self.place)

    def value_part(self) -> Any:
        return self.effect


@dataclass(frozen=True)
class LocationConstraint(Fact):
    """A scoped modal restriction on one location-state transition.

    The first supported form is an impossible termination (``nobody can
    leave PLACE``).  Keeping transition, modality, and subject class explicit
    prevents a prohibition from silently becoming a physical impossibility
    and leaves room for later entry/duration constraints without a new fact
    shape.
    """

    place: str
    transition: str
    modality: str
    subject_class: str

    def key(self) -> tuple:
        return (
            "location-constraint",
            self.place,
            self.transition,
            self.subject_class,
        )

    def value_part(self) -> Any:
        return self.modality


@dataclass(frozen=True)
class LocationTransitionAbsence(Fact):
    """An explicit statement that no transition occurred in an interval.

    Unlike :class:`LocationConstraint`, this is evidence about what happened,
    not a claim that the transition was impossible. The first controlled
    surface uses ``narrative-through-reference``: the current narrative up to
    the day selected by the question.
    """

    place: str
    transition: str
    scope: str
    subject_class: str

    def key(self) -> tuple:
        return (
            "location-transition-absence",
            self.place,
            self.transition,
            self.scope,
            self.subject_class,
        )


@dataclass(frozen=True)
class LocationConstraintViolation(Fact):
    """An observed transition conflicts with an active modal constraint."""

    event: str
    entity: str
    place: str
    transition: str

    def key(self) -> tuple:
        return ("location-constraint-violation", self.event)

    def value_part(self) -> Any:
        return (self.entity, self.place, self.transition)

