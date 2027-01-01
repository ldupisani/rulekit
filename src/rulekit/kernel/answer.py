"""Question answering: the few generic consumers over the saturated store.

These are the shared machinery difg's playbook says must stay few, central
and heavily tested (loosening them per-rule was a documented regression
source). Question SHAPES are data (asks in rule packs); consumers are code.

The epistemic square: yes / no / undetermined / conflict — a verdict is a
statement about what the text determines, never a guess.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from ..numeric import exact_value
from ..data.registry import Registry
from ..data.schemas import AssumptionScope
from . import deixis
from .calculations.results import Derivation
from .evaluate import ArithmeticLog
from .facts import FactStore
from .model import Reading
from .patterns import BoundAsk, bound_selection
from .patterns import match_ask as match_ask  # Public import for standalone callers.
from .temporal import PRESENT, TIMELESS, logic_perspective, perspectives_match

if TYPE_CHECKING:  # pragma: no cover - types only
    from .model import Fact


# The value kinds VALUE-ACCOUNTING holds a reading responsible for (guards.py
# imports this; it is the single definition so the two cannot drift). An
# ordinal/tuple is an index or a structure, never an operative quantity, so it is
# absent by design.
#
# A consumer taking guards.py's `_WHOLE_LIST_CONSUMERS` exemption inherits the
# duty this tuple describes — ALL of it. Reading it from here, rather than
# re-listing the kinds, is deliberate: the `physics` consumer originally
# re-implemented only the `count` third and silently ignored a stated
# multiplier/fraction ("travels HALF of 60 meters in 4 seconds" committed 15.0,
# true 7.5). Two copies of a contract drift; one does not.
_ACCOUNTED_VALUE_KINDS = ("count", "multiplier", "fraction")


@dataclass(frozen=True)
class SemanticNode:
    """One typed proposition in an answer proof.

    This is deliberately smaller than a Fact: a query or intermediate
    conclusion need not be materialized in the FactStore. Exact textual facts
    remain untouched; the proof records the semantic projection that used
    them.
    """

    kind: str
    fields: tuple[tuple[str, str | float | bool], ...]


@dataclass(frozen=True)
class ProofStep:
    """A named inference over evidence facts."""

    rule: str
    conclusion: SemanticNode
    evidence: tuple["Fact", ...] = ()
    detail: str = ""


@dataclass(frozen=True)
class AnswerProof:
    """Structured proof metadata for the designer and API."""

    query: SemanticNode
    steps: tuple[ProofStep, ...] = ()
    symbolic: Derivation | None = None

    def inspection_steps(self):
        """Expand the terminal calculation without changing the evidence chain."""
        if not self.steps or not self.symbolic:
            yield from self.steps
            return
        yield from self.steps[:-1]
        final = self.steps[-1]
        for label, value in self.symbolic.steps():
            yield ProofStep(
                "calculation/" + label,
                SemanticNode(label, (("value", value),)),
                final.evidence,
            )
        yield final


@dataclass(frozen=True)
class ClarificationOption:
    """One normalized interpretation the caller may explicitly confirm."""

    id: str
    label: str
    description: str
    query: SemanticNode


@dataclass(frozen=True)
class ClarificationRequest:
    """A paused answer whose surface has more than one supported reading."""

    prompt: str
    options: tuple[ClarificationOption, ...]
    selected: str | None = None
    premise_id: str | None = None


@dataclass(frozen=True)
class AnswerAssumption:
    """A defeasible interpretation used by this answer, never an asserted fact."""

    id: str
    description: str
    sentences: tuple[int, ...] = ()
    scope: AssumptionScope | None = None
    origin: Literal["assumed", "confirmed"] = "assumed"
    # Specialised readers can own their confirmation policy.
    policy: Literal["assumption_reading", "purchase_reading", "retention_reading", "collection_reading"] = "assumption_reading"


@dataclass
class Answer:
    kind: str  # "number" | "series" | "witnesses" | "text" | "verdict" | "decline"
    # A series is an ordered, JSON-native list of labelled records. Keeping
    # the entity and measure beside every value means a multi-answer result
    # can never lose its identity through a positional list such as [25, 20].
    value: float | str | list[dict[str, str | float]] | None
    reason: str
    proof: AnswerProof | None = None
    clarification: ClarificationRequest | None = None
    assumptions: tuple[AnswerAssumption, ...] = ()
    # Retain the stable scalar/text interface and optional lossless components.
    structured: dict | None = None
    # The executed mathematical operation can specialize the surface request.
    calculation_operation: str | None = None

    @property
    def symbolic(self) -> Derivation | None:
        return self.proof.symbolic if self.proof else None

    @property
    def exact_value(self) -> str | None:
        """Exact scalar spelling, including radicals verified by the algebra worker."""
        if self.kind == "number" and self.symbolic and len(self.symbolic.solutions) == 1:
            return self.symbolic.solutions[0].exact
        return exact_value(self.value)

    @property
    def committed(self) -> bool:
        # A verdict COMMITS only when it takes a side. 'undetermined' is the
        # epistemic square's "I don't know" and must never count as a
        # commitment — the day it does, every honest decline becomes a
        # scoreable wrong (HANDOFF, Frontier 2). The judge half of this
        # contract lives in harness/bench.py (_judge_typed / _judge): a
        # committed verdict at a non-verdict gold now scores WRONG there, in
        # the same increment that widened this — the two halves drift apart
        # or land together.
        return self.kind in ("number", "series", "witnesses", "text") or (
            self.kind == "verdict" and self.value in ("yes", "no")
        )


def assumption_records(answer: Answer) -> list[dict]:
    """One JSON contract shared by diagnostics and the Designer answer output."""
    return [
        {"id": item.id, "description": item.description, "sentences": list(item.sentences),
         **({"scope": item.scope.model_dump(mode="json"), "origin": item.origin} if item.scope else {})}
        for item in answer.assumptions
    ]


def _question_reference_time(
    question: Reading, reg: Registry, match, *, include_deictic: bool = False, include_days: bool = False,
) -> list:
    """The moment the QUESTION asks about — the ask's origo on the TIME dimension.

    docs/deixis.md §4 proved this field's absence is a confident-wrong factory: with
    no way to name a point in time, a matched ask will happily answer a March question
    with the January amount, and nothing anywhere compares them. This is the field that
    lets the ask say WHEN.

    A reference time is a `timeperiod` noun GOVERNED BY A PREPOSITION ("in March", "on
    Monday") that the ask's own slots did not take. Both tests are structural, and both
    are load-bearing:

      - the PREPOSITION test keeps a measure out. "How many MONTHS are there?" — `month`
        is what is being COUNTED, not when. A bare timeperiod noun is subject matter; a
        prepositional one is an adjunct.
      - the CONSUMED test keeps the ask's own bound slots out, for the same reason: a
        slot the ask read is what the question is ABOUT, never where it is asked FROM.

    Returns the candidate Referents (TIME-dimension), for `deixis.resolve` to arbitrate.
    A question naming two times is ambiguous and must decline — time arbitration (which
    of two moments is nearer) needs an ORDER, and there is none (deixis.md §1.3).
    """
    taken = set(match.consumed) | {
        u.uid
        for v in match.slots.values()
        for u in (v if isinstance(v, tuple) else (v,))  # span slots bind runs
    }
    out = []
    for i, unit in enumerate(question.units):
        if unit.uid in taken:
            continue
        lemma = unit.features.get("lemma", unit.features.get("fold", ""))
        if unit.sense() == "time" and (
            (include_deictic and reg.word_in_category(lemma, "deictic_temporal_marker"))
            or (include_days and reg.word_in_category(lemma, "day_deictic_marker"))
        ):
            out.append(deixis.Referent(
                dimension=deixis.TIME, key=lemma, payload=unit,
                sentence=question.sentence_index, span=unit.span,
            ))
            continue
        if unit.sense() != "noun" or "value" in unit.features:
            continue
        if not reg.word_in_category(lemma, "timeperiod"):
            continue
        prev = question.units[i - 1] if i > 0 else None
        if prev is None or prev.sense() != "preposition":
            continue
        out.append(
            deixis.Referent(
                dimension=deixis.TIME,
                key=unit.features.get("fold", ""),
                payload=unit,
                sentence=question.sentence_index,
                span=unit.span,
            )
        )
    return out


def _explicit_time_evidence_store(
    store: FactStore, reference_time: str, premises,
) -> FactStore:
    """A point-in-time lookup needs a dated fact, not merely a timeless one.

    Reuse an existing EventTime only when its source, actor, predicate and
    object identify this exact quantity assertion. This is an equality
    lookup, never an assumption that a container's contents persist.
    """
    from .event_evidence import quantity_events
    from .model import Quantity

    times = {id(row.quantity): {e.marker for e in row.times if e.obj == row.quantity.measure}
             for row in quantity_events(premises, store)}
    scoped = []
    for fact in store.facts:
        if not hasattr(fact, "measure"):
            scoped.append(fact)
            continue
        label = getattr(fact, "time", None)
        if label is None and isinstance(fact, Quantity):
            markers = times.get(id(fact), set())
            if len(markers) == 1:
                label = next(iter(markers))
        if label == reference_time:
            scoped.append(fact)
    return FactStore(facts=scoped)


def _temporal_evidence_store(
    query: dict, store: FactStore, reg: Registry
) -> FactStore:
    """Scope an opted-in temporal ask to evidence from its perspective.

    The ask names the semantic measure category to scope. That keeps this
    mechanism reusable: age asks currently declare ``age_measure``; another
    pack can opt a different family into the same contract without a new
    consumer branch. Untimed evidence in the scoped category is excluded—an
    unknown perspective cannot prove a present, past, or future state.
    """

    required = query.get("evidence_temporal_perspective")
    measure_category = query.get("evidence_measure_category")
    if required is None:
        return store
    consumer = query.get("consumer")
    if consumer in {
        "logic-verdict", "passive-agent-verdict", "existential-verdict",
        "group-verdict", "generic-verdict", "universal-verdict", "logic-disjunction-verdict", "verbal-obj-class-verdict",
    }:
        from .model import VerbalRelation
        from .models.logic import DATED_LOGIC, LOGIC_LAWS, GroupClaim

        period = logic_perspective(required, reg)

        def compatible(fact):
            actual = fact.provenance.temporal_perspective
            if isinstance(fact, GroupClaim) and fact.quantifier == "class-wide" and actual is None:
                return True
            if isinstance(fact, LOGIC_LAWS) and actual is None:
                return True  # a generic law, without existential import
            if isinstance(fact, VerbalRelation) and consumer == "passive-agent-verdict":
                # The completed event links the agent. Its independently
                # asserted occupation must still hold at the requested time.
                return actual != "future" and not (period == "past" and actual == "present")
            if isinstance(fact, DATED_LOGIC):
                return actual == TIMELESS or (period is not None and actual == period)
            return True

        # The reductio trial must see the same evidence as direct lookup.
        return FactStore(facts=[fact for fact in store.facts if compatible(fact)])
    if not measure_category:
        return store
    scoped = []
    for fact in store.facts:
        measure = getattr(fact, "measure", None)
        base_measure = (
            measure.split("[", 1)[0]
            if isinstance(measure, str)
            else measure
        )
        if (
            base_measure is None
            or not reg.word_in_category(base_measure, measure_category)
        ):
            scoped.append(fact)
            continue
        if perspectives_match(
            required, fact.provenance.temporal_perspective, reg
        ):
            scoped.append(fact)
    return FactStore(facts=scoped)


def answer(
    question: Reading,
    store: FactStore,
    reg: Registry,
    log: ArithmeticLog,
    premises: list[Reading] | None = None,
    interpretation: str | None = None,
    reference_year: int | None = None,
    *, bound: BoundAsk | None = None,
) -> Answer:
    from .model import LocationConstraintViolation

    violations = store.by_kind(LocationConstraintViolation)
    if violations:
        violation = violations[0]
        return Answer(
            "decline",
            None,
            "location constraint conflict: "
            f"{violation.entity!r} has a terminating event at "
            f"{violation.place!r}, where termination is impossible",
        )
    if not store.clean:
        c = store.collisions[0]
        return Answer(
            "decline", None,
            f"conflict: {c.a_source} and {c.b_source} disagree about {c.key} "
            f"({c.a_value} vs {c.b_value})",
        )

    log.reference_time = log.event_scope = None
    log.event_links.clear()
    log.opening_events.clear()
    log.balance_comparisons.clear()
    log.account_sites.clear()
    from .model import PercentChange
    if premises and store.by_kind(PercentChange):
        from .reference_identity import reference_from_unit
        for reading in premises:
            sites = tuple(reference_from_unit(u) for u in reading.units
                          if u.sense() == "noun" and reg.unit_in_category(u, "monetary_account"))
            if sites:
                log.account_sites[reading.sentence_index] = sites
    log.event_times.clear()
    from .model import EventTime
    if premises and store.by_kind(EventTime):
        from .event_evidence import quantity_events
        log.event_times.update((e.quantity.key(), e.times) for e in quantity_events(premises, store) if e.times)
    matched = bound_selection(question, reg, store, bound)
    if matched is None:
        return Answer("decline", None, "no ask shape recognizes this question")
    ask, query, _match = matched
    from .consumers import consumer_applicable

    if not consumer_applicable(query, store, reg):
        return Answer("decline", None, f"{query.get('consumer')} needs supporting story evidence")
    # A generic suffix match cannot discard a source explicitly requested
    # by the question, even if its speaker form is unsupported.
    if any(u.uid not in _match.consumed and reg.unit_in_category(u, "evidence_attribution_preposition")
           for u in question.units):
        return Answer("decline", None, "the question's source attribution was not resolved")

    clarification = None
    raw_choices = query.get("__interpretations__")
    if raw_choices is not None:
        def semantic_value(value: str) -> str | bool:
            if value == "true":
                return True
            if value == "false":
                return False
            return value

        def semantic_query(choice) -> SemanticNode:
            return SemanticNode(
                choice["kind"],
                tuple(
                    (key, semantic_value(value))
                    for key, value in choice["query"].items()
                    if key != "consumer"
                ),
            )

        options = tuple(
            ClarificationOption(
                choice["id"],
                choice["label"],
                choice["description"],
                semantic_query(choice),
            )
            for choice in raw_choices
        )
        selected = next(
            (choice for choice in raw_choices if choice["id"] == interpretation),
            None,
        )
        clarification = ClarificationRequest(
            query["__clarification__"],
            options,
            selected=interpretation if selected is not None else None,
        )
        if interpretation is None:
            return Answer(
                "decline",
                None,
                "the question has multiple supported interpretations",
                clarification=clarification,
            )
        if selected is None:
            return Answer(
                "decline",
                None,
                f"unknown interpretation {interpretation!r}; clarification is still required",
                clarification=clarification,
            )
        query = dict(selected["query"])

    frame = question.question_frame
    if frame and frame.ask == ask.id and ask.local_evidence:
        # Consumer compatibility only. The underlying query remains separate
        # from policies, processes and operands on the source frame.
        query = frame.project()
    consumer = query.get("consumer")

    if query.get("evidence_entity_reference") is not None:
        from .reference_identity import scope_query_store
        scoped = scope_query_store(store, query)
        if scoped is None:
            return Answer("decline", None,
                          f"no quantity known for {query.get('entity')!r}: "
                          "participant reference is unresolved or ambiguous")
        store = scoped

    store = _temporal_evidence_store(query, store, reg)
    from .comparison_scope import select_stated_scope
    from .event_scope import select_events, unsupported_adjunct
    stated = select_stated_scope(query, question, premises or (), store, reg, log)
    if stated is not None:
        log.event_scope = stated
        store = stated.project(store)
    unsupported_scope = unsupported_adjunct(query, question, _match, premises or (), store, reg, log)

    def finish(result: Answer) -> Answer:
        # Preserve a consumer's more specific reason for declining.
        if unsupported_scope and result.committed:
            return Answer("decline", None, "the question has a restriction that the evidence does not establish")
        if clarification is not None:
            result.clarification = clarification
        if result.committed and log.opening_events:
            from .assumptions import opening_assumption
            result.assumptions += (opening_assumption(log.opening_events),)
        if result.committed and log.balance_comparisons:
            result.assumptions += tuple(
                AnswerAssumption(
                    "change-relative-to-balance",
                    f"The comparison for {change.entity} changes the preceding balance "
                    f"in {base.measure} by the stated proportion.",
                    (base.provenance.sentence, change.provenance.sentence),
                )
                for base, change in log.balance_comparisons
            )
        return result

    # EXTRACTED CONSUMERS FIRST (kernel/consumers/). Consulted before the
    # if-chain below so an extracted consumer is unreachable from the chain and
    # the two can never silently diverge — a leftover branch would otherwise sit
    # there shadowed and rot. Imported lazily: `consumers` needs `Answer` from
    # this module, and a module-level import either way is a cycle.
    from .consumers import TIME_SCOPED, ConsumerContext, dispatch_consumer

    def _dispatch(scoped_store):
        return dispatch_consumer(
            consumer,
            ConsumerContext(
                query=query, question=question, store=scoped_store, reg=reg,
                log=log, match=_match, ask=ask, premises=tuple(premises or ()),
                reference_year=reference_year,
                interpretation=interpretation,
            ),
        )

    # Phase 1: consumers that lived ABOVE the temporal origo. They never saw the
    # time-filtered store, so dispatching here is exactly what they had.
    if consumer not in TIME_SCOPED:
        early = _dispatch(store)
        if early is not None:
            return finish(early)

    # Day-indexed sequential stock ledgers with fractional weekday updates
    # require the full chronological store before the temporal origo slices to
    # a single weekday.
    from .model import BatchEvidence

    if consumer == "single-entity" and any(
        b.kind in ("weekday-stock-fraction", "weekday-stock-ref-fraction")
        for b in store.by_kind(BatchEvidence)
    ):
        from .collection_and_day_accounts import resolve_weekday_stock_balance

        day_refs = _question_reference_time(
            question, reg, _match, include_deictic=False, include_days=True
        )
        weekday_ctx = ConsumerContext(
            query=query, question=question, store=store, reg=reg,
            log=log, match=_match, ask=ask, premises=tuple(premises or ()),
            reference_year=reference_year, interpretation=interpretation,
        )
        return finish(resolve_weekday_stock_balance(weekday_ctx, day_refs))

    # ------------------------------------------------------------------
    # THE TEMPORAL ORIGO (docs/deixis.md).
    # Event restrictions must select one coherent set of occurrences before
    # either folding or accounting. State questions retain their own time lens.
    scope = select_events(query, question, _match, premises or (), store, reg, log)
    if scope is not None:
        log.event_scope = scope
        if scope.failure:
            return finish(Answer("decline", None, scope.failure))
        store = scope.project(store)

    strict_time = query.get("evidence_reference_time_required") == "true"
    state_lookup = consumer in {"single-entity", "single-entity-elided-measure"} and scope is None
    time_candidates = [] if scope is not None else _question_reference_time(
        question, reg, _match, include_deictic=strict_time, include_days=state_lookup,
    )
    if state_lookup and time_candidates:
        # The perspective filter above already requires explicit present
        # evidence for the declared measure. It supports the current day
        # only, never another day or an unanchored named weekday.
        current_state = (
            query.get("evidence_measure_category")
            and perspectives_match(PRESENT, query.get("evidence_temporal_perspective"), reg)
            and all(reg.word_in_category(t.key, "current_day_marker") for t in time_candidates)
        )
        strict_time = strict_time or not current_state
    explicit_reference_time = query.get("reference_time")
    if explicit_reference_time:
        time_candidates.append(
            deixis.Referent(
                dimension=deixis.TIME,
                key=explicit_reference_time,
                sentence=question.sentence_index,
            )
        )
    if time_candidates:
        origo = deixis.resolve(
            time_candidates,
            deixis.Origo(sentence=question.sentence_index),
            deixis.constant,
            dimension=deixis.TIME,
            journal=log.journal,
            source="ask/reference-time",
        )
        if origo is None:
            # Two moments named, and no way to choose: arbitrating between times needs
            # an ORDER, and `time` is an opaque label with none (deixis.md §1.3).
            # Declining is the only honest move.
            return finish(Answer(
                "decline", None,
                "the question names more than one time, and time arbitration is unbuilt",
            ))
        reference_time = log.reference_time = origo.key
        if strict_time:
            store = _explicit_time_evidence_store(store, reference_time, premises or ())
        store = FactStore(facts=[
            f for f in store.facts
            if getattr(f, "time", None) in (None, reference_time)
        ])

    # Phase 2: consumers that lived BELOW the origo. `store` is now the
    # time-filtered copy, which is the state those consumers have always been
    # written against.
    if consumer in TIME_SCOPED:
        late = _dispatch(store)
        if late is not None:
            return finish(late)

    return finish(
        Answer("decline", None, f"ask {ask.id} names unknown consumer {consumer!r}")
    )
