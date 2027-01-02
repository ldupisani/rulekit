"""Core data model: Word, Unit, Obligation, Decision, Reading, Fact.

Invariants this module enforces:
- A Word's surface is immutable; findings accumulate as Unit features.
- Every mutation of a Unit goes through Reading.record() and is stored as a
  reversible before/after diff carrying provenance (rule id or stage name).
- Facts are frozen and hashable; the store dedupes by equality.
- All iteration surfaces are deterministic (insertion/sorted order only).
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, Iterator
from ..reference_identity import ReferenceIdentity
from ..temporal_scope import CalendarFrame, TemporalScope

# Sentinel target: an obligation discharged by a pattern rule rather than by
# binding to another unit (difg's _PATTERN_UNIT).
PATTERN: object = type("PatternSentinel", (), {"__repr__": lambda s: "<PATTERN>"})()


@dataclass(frozen=True)
class Word:
    """Immutable atom of input text."""

    surface: str
    index: int  # token position in the sentence
    # Optional spelling provenance. Grammar continues to use `surface` and
    # token indexes; literal-text projections can retain discarded separators
    # and the original spelling of expanded contractions through any merge.
    source: str | None = field(default=None, compare=False, repr=False)
    before: str = field(default=" ", compare=False, repr=False)
    after: str = field(default="", compare=False, repr=False)
    offset: int = field(default=0, compare=False, repr=False)


@dataclass
class Obligation:
    """A demand a word's role places on the rest of the sentence.

    `target` is None while unmet; a Unit once bound; PATTERN when a pattern
    rule consumed the unit. Replaced (never mutated in place) on binding so
    Decision diffs stay clean snapshots.
    """

    role: str  # the sense/role that imposed it, e.g. "quantifier"
    need: str  # what it must find, e.g. "collection"
    target: Any = None
    optional: bool = False

    @property
    def met(self) -> bool:
        return self.target is not None


@dataclass(frozen=True)
class ReaderDeficiency:
    """One inspectable reader gap; its display text has a single definition."""

    unit_uid: int
    surface: str
    role: str | None = None
    need: str | None = None

    @property
    def message(self) -> str:
        if self.need is None:
            return f"I have no information about the word '{self.surface}'."
        return (
            f"'{self.surface}' ({self.role}) needs a {self.need} and none was found."
        )


class Unit:
    """A unit of meaning: one or more words plus accumulated findings.

    Direct feature assignment is forbidden outside Reading.record; use
    reading.record(...) so the change is logged and reversible.
    """

    __slots__ = ("uid", "words", "features")

    def __init__(self, uid: int, words: tuple[Word, ...], features: dict[str, Any] | None = None):
        self.uid = uid
        self.words = words
        self.features: dict[str, Any] = features if features is not None else {}

    @property
    def surface(self) -> str:
        return " ".join(w.surface for w in self.words)

    @property
    def written(self) -> str:
        """Source spelling, separate from the historical token-space surface.

        An unparsed trailing separator belongs to the source view too; otherwise
        malformed terminal punctuation could disappear from literal evidence.
        """
        return "".join(
            (word.before if index else "")
            + (word.source if word.source is not None else word.surface)
            for index, word in enumerate(self.words)
        ) + (self.words[-1].after if self.words else "")

    @property
    def span(self) -> tuple[int, int]:
        return (self.words[0].index, self.words[-1].index)

    def obligations(self) -> list[Obligation]:
        return self.features.get("obligations", [])

    def unmet(self) -> list[Obligation]:
        return [o for o in self.obligations() if not o.met and not o.optional]

    def senses(self) -> list[str]:
        return self.features.get("senses", [])

    def sense(self) -> str | None:
        """The committed sense, once disambiguation has run."""
        s = self.senses()
        return s[0] if len(s) == 1 else self.features.get("sense")

    def sub_senses(self) -> list[str]:
        """Active lexical sub-senses within the base POS, if any."""
        return list(self.features.get("sub_senses", ()))

    def sub_sense(self) -> str | None:
        """The committed lexical sub-sense, or None when absent or unresolved."""
        explicit = self.features.get("sub_sense")
        if explicit is not None:
            return explicit
        subs = self.features.get("sub_senses", ())
        return subs[0] if len(subs) == 1 else None

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Unit({self.uid}:{self.surface!r})"


@dataclass
class Decision:
    """One reversible change: a feature diff on a target unit.

    `before`/`after` are deep-copied snapshots of the changed feature keys, so
    restoring `before` undoes the decision exactly. `target_surface` is the
    unit's surface AT RECORD TIME — merges retire uids, so the trace keeps
    its own name for the target.
    """

    seq: int
    kind: str  # e.g. "annotate-number", "assign-sense", "bind", "merge"
    target_uid: int
    before: dict[str, Any]
    after: dict[str, Any]
    reason: str
    rule_id: str | None = None  # pattern/synth rule provenance, if any
    target_surface: str = ""

    def to_json(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "kind": self.kind,
            "target": self.target_uid,
            "target_surface": self.target_surface,
            "before": _jsonable(self.before),
            "after": _jsonable(self.after),
            "reason": self.reason,
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True)
class VerbalPredicate:
    """Keep aspect and recurrence in the value bound by Horn variables.

    The full complement (including any place restriction) stays in phrase.
    Simple propositions retain the existing string identity.
    """

    phrase: str
    aspect: str
    frequency: str = ""
    recurrence: str = ""
    # A projection of the terminal restriction already present in phrase.
    # Equality and joins use the complete canonical phrase on both sides.
    site: str = field(default="", compare=False)
    site_relation: str = field(default="", compare=False)

    def to_dict(self) -> dict[str, str]:
        return {k: v for k, v in vars(self).items() if v}


def _jsonable(value: Any) -> Any:
    """Best-effort JSON projection for trace serialization."""
    if isinstance(value, (TemporalScope, ReferenceIdentity, ItemClassReference, EventAttribution, ElapsedTime, VerbalPredicate)):
        return value.to_dict()
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, Obligation):
        target = value.target
        if target is PATTERN:
            target = "<pattern>"
        else:
            # Group reference binds one obligation to a tuple of Units. Reuse
            # the recursive projection so neither a single nor grouped target
            # can leak a live Unit into an API trace.
            target = _jsonable(target)
        return {"role": value.role, "need": value.need, "target": target, "optional": value.optional}
    if isinstance(value, Unit):
        return f"unit:{value.uid}"
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return repr(value)


# ---------------------------------------------------------------------------
# Facts — frozen, hashable, provenance-carrying.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ElapsedTime:
    """A relative interval with source spans and candidate predicate positions."""

    precision: str
    unit: str | None
    amount: float | None
    phrase: str
    span: tuple[int, int]
    anchor_kinds: tuple[str, ...] = field(repr=False)
    candidates: tuple[tuple[int, int], ...] = ()
    anchor: tuple[int, int] | None = None

    def to_dict(self):
        return {key: _jsonable(value) for key, value in vars(self).items() if key != "anchor_kinds"}


@dataclass(frozen=True)
class EventAttribution:
    """An occurrence's stated participant and explanation, with source spans."""

    predicate: str
    position: int
    subject: ReferenceIdentity | None = None
    actor: ReferenceIdentity | None = None
    actor_span: tuple[int, int] | None = None
    actor_indefinite: bool = False
    reason_span: tuple[int, int] | None = None
    reason_actor: ReferenceIdentity | None = None
    reason_predicate: str | None = None
    reason_entities: tuple[ReferenceIdentity, ...] = ()
    elapsed_time: ElapsedTime | None = None
    event_kind: str | None = None
    recipient: ReferenceIdentity | None = None
    recipient_span: tuple[int, int] | None = None
    site: ReferenceIdentity | None = None
    site_preposition: str | None = None
    period: ReferenceIdentity | None = None
    recipient_count: float | None = None
    possible_actors: tuple[ReferenceIdentity, ...] | None = None
    transfer_source: ReferenceIdentity | None = None

    def to_dict(self):
        return {key: _jsonable(value) for key, value in vars(self).items()
                if key not in ("possible_actors", "elapsed_time", "event_kind", "recipient", "recipient_span",
                               "site", "site_preposition", "period", "recipient_count", "transfer_source") or value is not None}


@dataclass(frozen=True)
class ComparisonScope:
    """Restrictions on one operand. An unsupported attachment cannot be dropped."""

    time: str | None = None
    site: ReferenceIdentity | None = None
    marker: str | None = None
    role: str | None = None
    unresolved: bool = False
    temporal: TemporalScope | None = None

    def key(self) -> tuple:
        return (self.time, self.site.key() if self.site else None, self.marker, self.role, self.unresolved)

    def to_dict(self):
        return {key: _jsonable(value) for key, value in vars(self).items()
                if value is not None and value is not False}


@dataclass(frozen=True)
class ComparisonEvent:
    """Source of the standard's duration, with each clause's agreement and tense."""

    event: str
    duration: str
    subject_number: str | None
    standard_number: str | None
    subject_past: bool
    standard_past: bool


@dataclass(frozen=True)
class ClassReading:
    """One interpretation decision per premise occurrence, before saturation."""

    id: str
    sentence: int
    rule: str
    options: tuple[str, ...]
    selected: str | None
    origin: str
    class_relation: str = ""
    class_site: str = ""
    site_relation: str = ""
    site: str = ""
    anchor: str = ""


@dataclass(frozen=True)
class TimeReading(ClassReading):
    """The missing day of a particular morning, afternoon or evening."""

    dimension: str = "temporal"
    target: str = ""


@dataclass(frozen=True)
class ReportReading(ClassReading):
    """Whether two overlapping reports describe separate occurrences."""

    dimension: str = "reports"
    previous: str = ""


@dataclass(frozen=True)
class GroupScope(ClassReading):
    """Distribution over one roster or class, independent of its quantifier."""

    members: tuple[str, ...] = ()
    cls: str = ""
    predicate: str = ""
    activity: str = ""
    event: str = ""
    allocation: str = ""
    kind: str = ""
    dimension: str = "distribution"
    temporal: TemporalScope | None = None
    time_choice: TimeReading | None = None

    @property
    def cardinality(self) -> int | None:
        return len(self.members) if self.members else None


@dataclass(frozen=True)
class EventReading(ClassReading):
    """An ambiguous anaphor selects one of the preceding event occurrences."""

    dimension: str = "event"


@dataclass(frozen=True)
class RetentionScope(ClassReading):
    """An outcome and its source activity have distinct event coordinates."""

    source_event: str = ""
    ordering: str = ""
    antecedent: str = ""
    event: str = ""
    activity: str = ""
    members: tuple[str, ...] = ()
    measure: str = ""
    perspective: str = ""
    amount_text: str = ""
    participant_text: str = ""
    action_text: str = ""
    dimension: str = "retention"
    reference: EventReading | None = None
    time_choice: TimeReading | None = None
    reports: ReportReading | None = None
    temporal: TemporalScope | None = None


@dataclass(frozen=True)
class Provenance:
    source: str  # rule id, "fold", or synthesizer name
    sentence: int  # sentence index within the document
    decision_seq: int | None = None
    # Was the fact's SUBJECT scoped by a distributive determiner ('each'/'every'
    # box has 8 pens)? Metadata only — NOT part of any Fact.key(), so it never
    # affects dedup/conflict. saturate's distributive-container-total synth reads
    # it to tell a genuine PER-CONTAINER rate ('each box has 8 pens') from a
    # SPECIFIC instance's count ('bucket B has 30 seeds', 'the first warehouse
    # has 400 boxes') that folds to the identical (container, content) shape —
    # the conflation that produced garbage group totals (bucket seed=90,
    # warehouse box=800). Defaulted False: every non-fold provenance is unchanged.
    distributive: bool = False
    # True when a grammar rule explicitly emits a holder's count of
    # containers/packages. Ordinary folds remain eligible through their
    # historical source marker; rule-emitted quantities must opt in so a
    # rate-defining holder such as a video section cannot accidentally become
    # a package count merely because its measure belongs to a broad container
    # category.
    container_count: bool = False
    # True only when this fact depends on a clause promoted from the current
    # question's conditional frame ("If X, how many ...?"). Metadata only,
    # never part of a Fact.key(); omitted from repr so ordinary fact snapshots
    # remain stable.
    assumption: bool = field(default=False, repr=False)
    # The temporal perspective under which this fact is asserted. This is
    # evidence metadata. Dated logic assertions include it in their keys,
    # while quantities retain their existing identity: ``Bira was 20`` and ``Bira
    # is 20`` still describe the same quantity key and therefore conflict if
    # both are asserted without a rule explaining the change. Ask dispatch
    # may, however, require evidence from the matching perspective rather
    # than silently treating past, present, and future statements alike.
    temporal_perspective: str | None = field(default=None, repr=False)
    temporal: TemporalScope | None = field(default=None, repr=False)
    class_reading: ClassReading | None = field(default=None, repr=False, compare=False)
    # A projection can audit the exact operands even when another rule
    # also matched a different part of the same conditional.
    footprint: tuple[int, ...] = field(default=(), repr=False, compare=False)
    predicate_uid: int | None = field(default=None, repr=False, compare=False)
    retention_scope: RetentionScope | None = field(default=None, repr=False, compare=False)
    group_scope: GroupScope | None = field(default=None, repr=False, compare=False)
    attribution: EventAttribution | None = field(default=None, repr=False, compare=False)
    scope: ComparisonScope | None = field(default=None, repr=False)
    standard_scope: ComparisonScope | None = field(default=None, repr=False)
    # A modal scopes the predicate even when the amount itself is concrete.
    # It cannot certify an actual payment against an unmodalized balance.
    modal: bool = field(default=False, repr=False)
    # A direct count can be reported even when no applicable narrowed
    # frame supports treating its arguments as an actual change of state.
    outside_event_frames: tuple[str, ...] = field(default=(), repr=False)
    comparison_event: ComparisonEvent | None = field(default=None, repr=False, compare=False)
    # An incomplete comparative still names a possible object for an elided ask.
    unresolved_measure: str | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class Fact:
    provenance: Provenance

    def comparison_evidence(self) -> dict:
        return {role: scope.to_dict() for role, scope in (
            ("comparison_scope", self.provenance.scope),
            ("standard_scope", self.provenance.standard_scope),
        ) if scope is not None}

    @property
    def event_position(self) -> tuple[int, int] | None:
        attribution = self.provenance.attribution
        return (self.provenance.sentence, attribution.position) if attribution else None

    @property
    def elapsed_time(self) -> ElapsedTime | None:
        attribution = self.provenance.attribution
        return attribution.elapsed_time if attribution else None

    def key(self) -> tuple:
        """Identity for conflict adjudication: facts with the same key but
        different values conflict. Subclasses override."""
        raise NotImplementedError

    def value_part(self) -> Any:
        """The part compared for agreement between same-key facts."""
        return None



@dataclass(frozen=True)
class ItemClassReference:
    """A forward discourse link; the quantity's literal fields stay intact."""

    item: ReferenceIdentity
    participant: ReferenceIdentity
    predicate: str
    target: Provenance
    antecedents: tuple[Provenance, ...]

    def to_dict(self):
        return {"item": self.item.to_dict(), "participant": self.participant.to_dict(),
                "predicate": self.predicate, "target": _jsonable(vars(self.target)),
                "antecedents": [_jsonable(vars(source)) for source in self.antecedents]}




# ---------------------------------------------------------------------------
# Reading — one sentence's workspace.
# ---------------------------------------------------------------------------


def _snapshot(value: Any) -> Any:
    """Copy a feature value for a Decision diff.

    Immutable values cannot be mutated out from under the trace, so copying one
    is a no-op that still pays deepcopy's full dispatch cost — and 60% of the
    values passing through `record` are bare scalars. Everything else (notably
    obligation lists, whose `target` is a live Unit) must still be deep-copied
    or the "diff" would alias state that keeps changing.
    """
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return copy.deepcopy(value)


class Reading:
    """The per-sentence workspace. `record()` is the single mutation door."""

    def __init__(
        self,
        text: str,
        sentence_index: int = 0,
        tracing: bool = True,
        assumption: bool = False,
    ):
        self.text = text
        self.sentence_index = sentence_index
        self.tracing = tracing
        # A question assumption participates in this solve's blackboard but is
        # not an asserted project premise. solve() creates a fresh document on
        # every call, so the scope cannot escape the current question.
        self.assumption = assumption
        self.operand_span = None
        self.native_operand = None
        self.calculation = None
        self.declaration = None
        self.question_frame = None
        self.used_clauses = set()
        self.question_host = None
        self.attachment_reader = None
        self.calendar = CalendarFrame()
        self.units: list[Unit] = []
        self.decisions: list[Decision] = []
        self.facts: list[Fact] = []
        self._next_uid = 0

    # -- construction -------------------------------------------------------

    def new_unit(self, words: tuple[Word, ...], features: dict[str, Any] | None = None) -> Unit:
        unit = Unit(self._next_uid, words, features)
        self._next_uid += 1
        return unit

    # -- the mutation chokepoint --------------------------------------------

    def record(
        self,
        kind: str,
        target: Unit,
        changes: dict[str, Any],
        reason: str,
        rule_id: str | None = None,
    ) -> Decision:
        """Apply `changes` to target.features, logging a reversible diff.

        When `self.tracing` is off the diff is not snapshotted: the Decision is
        still recorded (same seq, kind, target, reason) but `before`/`after` are
        empty. Only `Reading.undo` and `engine.trace` read those, and neither
        runs during a bench — snapshotting them cost 61% of bench wall-clock.
        """
        if self.tracing:
            before = {k: _snapshot(target.features.get(k)) for k in changes}
            target.features.update(changes)
            after = {k: _snapshot(target.features.get(k)) for k in changes}
        else:
            before = {}
            after = {}
            target.features.update(changes)
        decision = Decision(
            seq=len(self.decisions),
            kind=kind,
            target_uid=target.uid,
            before=before,
            after=after,
            reason=reason,
            rule_id=rule_id,
            target_surface=target.surface,
        )
        self.decisions.append(decision)
        return decision

    def undo(self, decision: Decision) -> None:
        if not self.tracing:
            raise RuntimeError(
                "cannot undo on a Reading built with tracing=False — the "
                "before/after diffs were never snapshotted"
            )
        unit = self.unit(decision.target_uid)
        for key, val in decision.before.items():
            if val is None and key not in decision.after:
                unit.features.pop(key, None)
            else:
                unit.features[key] = copy.deepcopy(val)

    # -- accessors -----------------------------------------------------------

    def unit(self, uid: int) -> Unit:
        for u in self.units:
            if u.uid == uid:
                return u
        raise KeyError(uid)

    def iter_units(self) -> Iterator[Unit]:
        return iter(self.units)

    def unknown_words(self) -> list[str]:
        return [u.surface for u in self.units if u.features.get("unknown")]

    def deficiency_details(self) -> list[ReaderDeficiency]:
        """Typed gaps for authoring tools, without interpreting display strings."""
        out: list[ReaderDeficiency] = []
        for u in self.units:
            if u.features.get("unknown"):
                out.append(ReaderDeficiency(u.uid, u.surface))
            for ob in u.unmet():
                out.append(ReaderDeficiency(u.uid, u.surface, ob.role, ob.need))
        return out

    def deficiencies(self) -> list[str]:
        """Human-readable statements of what stops this reading being complete."""
        return [gap.message for gap in self.deficiency_details()]

    @property
    def saturated(self) -> bool:
        return not any(u.unmet() for u in self.units) and not any(
            u.features.get("unknown") for u in self.units
        )
