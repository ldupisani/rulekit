"""Dispatch, scope and evidence contracts for registered consumers.

The kernel owns shared operations and the dispatch points on either side
of the temporal filter. Built-in domains register dedicated handlers and
ordered projections during package initialization. Every applicable handler
must answer or decline explicitly. Only absence permits another projection.
"""

from __future__ import annotations

from collections.abc import Set
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Callable

from ..evidence_contract import Evidence, invoke

if TYPE_CHECKING:  # pragma: no cover - import cycle at runtime, types only
    from ..facts import FactStore
    from ..model import Reading
    from ...data.registry import Registry
    from ..evaluate import ArithmeticLog


@dataclass(frozen=True)
class Projection:
    """One ordered domain extension of a consumer's evidence contract."""

    role: str
    handler: Callable
    evidence: Evidence
    applicable: Callable | None = None
    dispatch_target: str | None = None

    @property
    def batch_kinds(self):
        return self.evidence.kinds()


@dataclass(frozen=True)
class ConsumerContract:
    """Declarative dispatch & accounting metadata for a registered consumer."""

    name: str
    evidence: Evidence
    time_scoped: bool = False
    internal: bool = False
    allowed_fact_kinds: tuple[type, ...] | None = None
    account_descriptions: bool = False
    require_clean_store: bool = False
    require_no_assumptions: bool = False
    require_full_coverage: bool = False
    contract_decline_reason: str | None = None
    projections: tuple[Projection, ...] = ()

    @property
    def direct_batch_kinds(self):
        return self.evidence.kinds()

    @property
    def batch_kinds(self) -> tuple[str, ...]:
        """Direct and delegated reads, preserving registration order."""
        delegated = (k for p in self.projections for k in p.batch_kinds)
        return tuple(dict.fromkeys((*self.direct_batch_kinds, *delegated)))


@dataclass(frozen=True)
class ConsumerContext:
    """Everything `answer()` has when it dispatches.

    Passed whole rather than as parameters chosen per consumer: the point of
    the extraction is a STABLE interface, and a signature that grows a field
    each time a consumer needs one is not stable. Frozen because a consumer
    computes an Answer — it has no business mutating the dispatch state.
    """

    query: dict[str, Any]
    question: "Reading"
    store: "FactStore"
    reg: "Registry"
    log: "ArithmeticLog"
    match: Any            # patterns.Match — the matched span, for read-checks
    ask: Any              # patterns.AskRule
    # Premise readings are optional for backward compatibility with direct
    # consumer probes. Most consumers reason over the saturated FactStore;
    # whole-document numeric consumers may additionally audit the original
    # unit-bearing values without reconstructing them from facts.
    premises: tuple["Reading", ...] = ()
    # An explicit absolute calendar coordinate supplied by the caller. The
    # kernel never reads the wall clock: deictic asks such as ``now`` decline
    # when this context is absent, keeping benchmarks and replay deterministic.
    reference_year: int | None = None
    # A caller-confirmed interpretation can also resolve an ambiguity whose
    # presence is discovered while composing premise evidence.
    interpretation: str | None = None

    def local(self, kind: str, role: str):
        clause = self.local_clause(kind, role)
        return dict(clause.fields) if clause else None

    def local_clause(self, kind: str, role: str):
        """Select exactly one dependent source on this ask, before projection."""
        if self.question is None or self.ask is None:
            return None
        frame = self.question.question_frame
        if not frame or frame.ask != self.ask.id:
            return None
        eligible = [clause for clause in frame.clauses if clause.sentence == frame.sentence
                    and clause.kind == kind and clause.role == role]
        if len(eligible) != 1:
            return None
        clause, = eligible
        self.question.used_clauses.add((clause.start, clause.end))
        return clause

    def owns_local(self, provenance):
        """Explicit ownership in solve, strict adjacency for standalone callers."""
        if self.question is None:
            return False
        frame = self.question.question_frame
        if frame is None:
            return provenance.assumption and provenance.sentence + 1 == self.question.sentence_index
        return frame.owns(provenance)

    def query_number(self, role: str) -> float:
        """Keep a numeric slot's original value through textual ask rendering."""
        from fractions import Fraction

        from ...numeric import ExactNumber
        from ..patterns import _TEMPLATE

        value = self.query[role]
        if isinstance(value, ExactNumber):
            return value
        raw = self.ask.resolves.get(role) if self.ask is not None else None
        if isinstance(raw, str):
            if raw == value:
                # A literal supplied by the pack, independent of surface text.
                return ExactNumber(Fraction(raw))
            binding = _TEMPLATE.fullmatch(raw)
            if binding and binding.group(2) == "value" and self.match is not None:
                slot = self.match.slots.get(binding.group(1))
                if slot is not None and not isinstance(slot, tuple):
                    source = slot.features.get("value")
                    if isinstance(source, ExactNumber) and source == float(value):
                        return source
        return float(value)

    def query_unit(self, role: str):
        """Return the source unit of a directly bound role, across ask shapes."""
        from ..model import Unit
        from ..patterns import _TEMPLATE

        raw = self.ask.resolves.get(role) if self.ask is not None else None
        binding = _TEMPLATE.fullmatch(raw) if isinstance(raw, str) else None
        if not binding or binding.group(2) or self.match is None:
            return None
        unit = self.match.slots.get(binding.group(1))
        return unit if isinstance(unit, Unit) else None

    def query_reference(self, role: str = "entity"):
        """Preserve the full identity projected by an ask's declared role."""
        from ..reference_identity import ReferenceIdentity
        from ..patterns import _template_reference

        evidence = self.query.get("evidence_" + role + "_reference")
        if evidence:
            return ReferenceIdentity.from_dict(evidence)
        raw = self.ask.resolves.get(role) if self.ask is not None else None
        if isinstance(raw, str) and self.match is not None:
            reference = _template_reference(raw, self.match.slots)
            if reference is not None:
                return reference
        value = self.query.get(role)
        return ReferenceIdentity(value) if isinstance(value, str) and value else None


CONSUMERS: dict[str, Callable[[ConsumerContext], Any]] = {}

# Resolve the question's reference time only for time-scoped operations.
# That step can itself decline or filter out earlier observations. Full-history
# projections must run before it, even on an otherwise time-scoped consumer.
TIME_SCOPED: set[str] = set()
# Internal/delegated consumers invoked by other consumers rather than directly by YAML asks.
INTERNAL_CONSUMERS: set[str] = set()
# Declarative contract metadata keyed by consumer name.
CONSUMER_CONTRACTS: dict[str, ConsumerContract] = {}


class _DeclaredBatchKinds(Set):
    """Read-only view of live contract declarations."""

    @classmethod
    def _from_iterable(cls, values):
        return frozenset(values)

    def __iter__(self):
        return iter({kind for contract in CONSUMER_CONTRACTS.values()
                     for path in (contract, *contract.projections)
                     for kind in path.evidence.kinds(include_checks=True)})

    def __contains__(self, kind):
        return kind in iter(self)

    def __len__(self):
        return sum(1 for _ in self)


DECLARED_BATCH_KINDS = _DeclaredBatchKinds()
# Optional typed-evidence prerequisites for overlapping question shapes.
QueryApplicability = Callable[["FactStore", dict[str, Any], "Registry"], bool]
APPLICABILITY: dict[str, QueryApplicability] = {}


def register_projection(name: str, handler: Callable, *, batch_kinds: tuple[str, ...], role="account",
                        fact_kinds, supporting_kinds=(), guard_kinds=(), applicable_kinds=(),
                        selectors=(), applicable=None):
    """Register in explicit precedence order. Share this contract with authoring and lint."""
    contract = CONSUMER_CONTRACTS[name]
    if any(p.handler is handler and p.role == role for p in contract.projections):
        raise RuntimeError(f"duplicate projection {name}/{role}/{handler.__name__}")
    extension = Projection(role, handler, Evidence(batch_kinds, fact_kinds, supporting_kinds,
                                                   guard_kinds, applicable_kinds, selectors), applicable)
    CONSUMER_CONTRACTS[name] = replace(
        contract,
        projections=(*contract.projections, extension),
    )


def register_delegate(name: str, target: str, *, role: str, dispatch=False):
    """Reuse a registered operation at a projection point with its original declaration."""
    contract = CONSUMER_CONTRACTS[name]
    handler = CONSUMERS[target]
    if any(p.role == role and p.handler is handler for p in contract.projections):
        raise RuntimeError(f"duplicate delegate {name}/{role}")
    link = Projection(role, handler, CONSUMER_CONTRACTS[target].evidence,
                      dispatch_target=target if dispatch else None)
    CONSUMER_CONTRACTS[name] = replace(contract, projections=(*contract.projections, link))


def projection_applies(name, role, store):
    return any(p.role == role and (not p.applicable or p.applicable(store))
               for p in CONSUMER_CONTRACTS[name].projections)


def project_from(name: str, ctx: ConsumerContext, *args, role="account", **kwargs):
    """Only absence may fall through. Both declines and blocked selections are final."""
    for projection in CONSUMER_CONTRACTS[name].projections:
        if projection.role == role and (not projection.applicable or projection.applicable(ctx.store)):
            if projection.dispatch_target:
                return dispatch_consumer(projection.dispatch_target, ctx)
            result = invoke(name, role, projection.handler, projection.evidence, ctx, *args, **kwargs)
            if result is not None:
                return result
    return None


def chronological_projection(name, store):
    """Only the registered evidence family can opt out of instant filtering."""
    from ..model import BatchEvidence

    contract = CONSUMER_CONTRACTS.get(name)
    if contract:
        for projection in contract.projections:
            if projection.role == "chronological" and any(
                row.kind in projection.batch_kinds for row in store.by_kind(BatchEvidence)
            ):
                return projection.handler
    return None


def project_history(name, handler, context, refs):
    projection = next(p for p in CONSUMER_CONTRACTS[name].projections
                      if p.role == "chronological" and p.handler is handler)
    return invoke(name, projection.role, handler, projection.evidence, context, refs)


def when_any_batch(*kinds: str):
    """Read-only eligibility check for an overlapping ask."""
    from ..model import BatchEvidence

    return lambda store: any(row.kind in kinds for row in store.by_kind(BatchEvidence))


def consumer_applicable(query: dict[str, Any], store: FactStore, reg: Registry) -> bool:
    name = query.get("consumer")
    predicate = APPLICABILITY.get(name) if name is not None else None
    return predicate is None or predicate(store, query, reg)


def dispatch_consumer(name: str | None, ctx: ConsumerContext):
    """Enforce any declared ConsumerContract before invoking the consumer handler."""
    if name is None:
        return None
    handler = CONSUMERS.get(name)
    if handler is None:
        return None
    contract = CONSUMER_CONTRACTS.get(name)
    if contract is not None:
        from ..answer import Answer

        reason = contract.contract_decline_reason or f"{name} evidence contract not satisfied"
        if contract.require_clean_store and (ctx.store.collisions or ctx.store.quarantined):
            return Answer("decline", None, reason)
        if contract.account_descriptions:
            ctx = replace(ctx, store=ctx.store.accounting_view())
        if contract.allowed_fact_kinds is not None and any(
            not isinstance(fact, contract.allowed_fact_kinds)
            for fact in ctx.store.facts
        ):
            return Answer("decline", None, reason)
        if contract.require_no_assumptions and any(
            fact.provenance.assumption for fact in ctx.store.facts
        ):
            return Answer("decline", None, reason)
        if contract.require_full_coverage:
            from ..source_coverage import uncovered_document_units

            if uncovered_document_units(ctx.premises, ctx.question, ctx.match.consumed):
                return Answer("decline", None, reason)
    result = invoke(name, "direct", handler, contract.evidence, ctx)
    frame = ctx.question.question_frame if ctx.question is not None else None
    if frame and result is not None and result.committed:
        for clause in frame.clauses:
            if (clause.sentence == frame.sentence and clause.role != "input"
                    and (clause.start, clause.end) not in ctx.question.used_clauses):
                from ..answer import Answer

                return Answer("decline", None, "the consumer did not use the question condition")
    return result


def consumer(
    name: str,
    *,
    time_scoped: bool = False,
    applicable: Callable[["FactStore"], bool] | None = None,
    applicable_query: QueryApplicability | None = None,
    internal: bool = False,
    batch_kinds: tuple[str, ...],
    fact_kinds: tuple[str, ...],
    supporting_kinds: tuple[str, ...] = (),
    guard_kinds: tuple[str, ...] = (),
    applicable_kinds: tuple[str, ...] = (),
    selectors: tuple[Callable, ...] = (),
    branch: str = "",
    cases: tuple[tuple[str, Evidence], ...] = (),
    allowed_fact_kinds: tuple[type, ...] | None = None,
    account_descriptions: bool = False,
    require_clean_store: bool = False,
    require_no_assumptions: bool = False,
    require_full_coverage: bool = False,
    contract_decline_reason: str | None = None,
):
    """Register a handler under the name its asks resolve to.

    `applicable` opts a structured family into question selection only when
    its required evidence exists. It must be read-only and must not infer an
    answer or weaken the consumer's validation. Structural generation can
    still match the question without a store. Use `applicable_query` instead
    when the evidence family depends on the bound target's lexical class.

    `time_scoped` marks a consumer that lived BELOW the temporal origo and must
    therefore receive the time-filtered store. Getting it wrong is invisible in
    the answer of any single question, so it is recorded per consumer at the
    point of extraction rather than inferred later.

    `internal` marks a helper consumer delegated to by another consumer rather
    than routed directly from a YAML ask.

    `batch_kinds` declares BatchEvidence subkind strings owned by this consumer
    including dynamically selected inputs. Declare ordinary model classes in
    fact_kinds. Both must be explicit, including empty tuples. The independent
    allowed_fact_kinds contract restricts the store before dispatch.
    """

    def register(fn):
        if name in CONSUMERS:
            raise RuntimeError(f"consumer {name!r} registered twice")
        evidence = Evidence(batch_kinds, fact_kinds, supporting_kinds, guard_kinds,
                            applicable_kinds, selectors, branch, cases)
        CONSUMERS[name] = fn
        CONSUMER_CONTRACTS[name] = ConsumerContract(
            name=name,
            time_scoped=time_scoped,
            internal=internal,
            evidence=evidence,
            allowed_fact_kinds=allowed_fact_kinds,
            account_descriptions=account_descriptions,
            require_clean_store=require_clean_store,
            require_no_assumptions=require_no_assumptions,
            require_full_coverage=require_full_coverage,
            contract_decline_reason=contract_decline_reason,
        )
        if applicable_query is not None:
            if applicable is not None:
                raise ValueError("declare only one applicability predicate")
            APPLICABILITY[name] = applicable_query
        elif applicable is not None:
            APPLICABILITY[name] = lambda store, query, reg: applicable(store)
        if time_scoped:
            TIME_SCOPED.add(name)
        if internal:
            INTERNAL_CONSUMERS.add(name)
        return fn

    return register


from . import (  # noqa: E402,F401  (import registers each handler)
    class_measures as _class_measures,
    stated as _stated,
    stated_context as _stated_context,
    stated_observations as _stated_observations,
    stated_relations as _stated_relations,
    event_reference as _event_reference,
    unit_plan as _unit_plan,
    cohort_capacity as _cohort_capacity,
    composite_output_duration as _composite_output_duration,
    cyclic_saving_average as _cyclic_saving_average,
    material_region_remainder as _material_region_remainder,
    item_expenditure_comparison as _item_expenditure_comparison,
    located_yield as _located_yield,
    specification_scale as _specification_scale,
    threshold_complement as _threshold_complement,
    proportional_base as _proportional_base,
    sales_revenue as _sales_revenue,
    liability_remainder as _liability_remainder,
    text_extent as _text_extent,
    production_profit as _production_profit,
    allocation_remainder as _allocation_remainder,
    allocation_total as _allocation_total,
    indexed_path as _indexed_path,
    ordered_measurement as _ordered_measurement,
    activity_evidence as _activity_evidence,
    component_tally as _component_tally,
    inventory_remainder as _inventory_remainder,
    journey_duration as _journey_duration,
    journey_distance as _journey_distance,
    compass_displacement as _compass_displacement,
    single_entity as _single_entity,
    event_period_total as _event_period_total,
    ordered_sequence as _ordered_sequence,
    rate_span as _rate_span,
    per_member_rate_chain as _per_member_rate_chain,
    rate_span_inverse as _rate_span_inverse,
    capacity as _capacity,
    container_capacity_observation as _container_capacity_observation,
    difference as _difference,
    completion_duration_difference as _completion_duration_difference,
    content_progress_remainder_fraction as _content_progress_remainder_fraction,
    change as _change,
    budget_item_cost as _budget_item_cost,
    unique_entity as _unique_entity,
    money_left as _money_left,
    single_entity_elided_measure as _single_entity_elided_measure,
    combined_elided_measure as _combined_elided_measure,
    combined as _combined,
    per_holder as _per_holder,
    average as _average,
    unit_price_from_total as _unit_price_from_total,
    cost_of_quantity as _cost_of_quantity,
    partition_complement as _partition_complement,
    partition_percentage as _partition_percentage,
    label_difference as _label_difference,
    item_cost as _item_cost,
    deficit as _deficit,
    age_at_year as _age_at_year,
    age_projected as _age_projected,
    membership_verdict as _membership_verdict,
    measurement_reading as _measurement_reading,
    mixture_component as _mixture_component,
    logic_disjunction_verdict as _logic_disjunction_verdict,
    verbal_obj_class_verdict as _verbal_obj_class_verdict,
    generic_verdict as _generic_verdict,
    group_evidence as _group_evidence,
    universal_verdict as _universal_verdict,
    existential_verdict as _existential_verdict,
    logic_verdict as _logic_verdict,
    passive_agent_verdict as _passive_agent_verdict,
    affine_convert as _affine_convert,
    arithmetic as _arithmetic,
    calendar as _calendar,
    coordinate as _coordinate,
    nested_distribution as _nested_distribution,
    event_attribution as _event_attribution,
    comparative_budget as _comparative_budget,
    discounted_total as _discounted_total,
    geometry as _geometry,
    list_statistic as _list_statistic,
    location_witnesses as _location_witnesses,
    measure_cost as _measure_cost,
    calculation as _calculation,
    molar_mass as _molar_mass,
    number_theory as _number_theory,
    rate_cost as _rate_cost,
    physics as _physics,
    reference_aggregate as _reference_aggregate,
    reference_lookup as _reference_lookup,
    temperature as _temperature,
    trigonometry as _trigonometry,
    unit_convert as _unit_convert,
    vector as _vector,
    wh_query as _wh_query,
    superlative as _superlative,
)
