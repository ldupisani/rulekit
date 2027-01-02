"""Extracted answer consumers, one module per consumer family.

WHY. `answer.py` reached 3,479 lines against architecture.md's "each module
≤ ~400", and every one of its 41 consumers lives in one if-chain. That matters
beyond tidiness: the file is where every GUARD lives, and a guard is the
failure the corpus gates cannot see — a broken happy path costs a `correct`,
a broken guard produces a confident WRONG or nothing at all.

THE MOVE IS MECHANICAL AND MUST STAY THAT WAY. Each extraction is one consumer,
byte-for-byte, behind `ConsumerContext`, gated on the full eight slices AND the
consumer golden master (tests/test_consumer_golden_master.py), which asserts
both the routing and the behaviour of 102 probes. An extraction that changes an
answer is a bug, not a cleanup.

AN EXTRACTED CONSUMER IS ALSO DIRECTLY TESTABLE, and that turned out to be the
main prize rather than a side effect. Roughly half of answer.py's 92 guards
have no probe, and many are unreachable through ordinary input BY DESIGN —
molar-mass re-checks a symbol the formula reader already validated, and its
"needs a numeric rate" branch cannot fire because the ask's slot is
`type: counted`. Those are defensive guards, and inside a 3,479-line if-chain
there is no way to call them. Extraction is what makes them reachable, so the
honest order is EXTRACT FIRST, then close the guard gaps.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:  # pragma: no cover - import cycle at runtime, types only
    from ..facts import FactStore
    from ..model import Reading
    from ...data.registry import Registry
    from ..evaluate import ArithmeticLog


@dataclass(frozen=True)
class ConsumerContract:
    """Declarative dispatch & accounting metadata for a registered consumer."""

    name: str
    time_scoped: bool = False
    internal: bool = False
    batch_kinds: tuple[str, ...] = ()
    allowed_fact_kinds: tuple[type, ...] | None = None
    account_descriptions: bool = False
    require_clean_store: bool = False
    require_no_assumptions: bool = False
    require_full_coverage: bool = False
    contract_decline_reason: str | None = None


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


# name -> handler, dispatched BEFORE `answer()`'s if-chain so an extracted
# consumer is unreachable from the chain and the two cannot silently diverge.
CONSUMERS: dict[str, Callable[[ConsumerContext], Any]] = {}

# ⚠ THE TEMPORAL ORIGO SPLITS `answer()` IN TWO, and this is the trap the rest
# of the extraction has to respect.
#
# `answer()` resolves the question's reference time PART-WAY DOWN its body and
# rebinds `store` to a time-filtered copy. Consumers written ABOVE that point
# never see the filter; the 26 written BELOW it always do. So "dispatch the
# registry before the chain" is behaviour-preserving for an above-origo
# consumer and a SILENT REGRESSION for a below-origo one — it would drop the
# time scoping, and no corpus item need phrase the difference.
#
# Moving the single dispatch below the origo is not the fix either: the origo
# can itself DECLINE ("the question names more than one time"), so running it
# first would let above-origo consumers newly decline on questions they answer
# today.
#
# Hence two dispatch points and a flag. A consumer extracted from below the
# origo registers with `time_scoped=True` and is dispatched AFTER it, with
# `ctx.store` already filtered. All 15 extracted so far are above it — verified
# against the pre-refactor file, not assumed.
TIME_SCOPED: set[str] = set()
# Internal/delegated consumers invoked by other consumers rather than directly by YAML asks.
INTERNAL_CONSUMERS: set[str] = set()
# Declarative contract metadata keyed by consumer name.
CONSUMER_CONTRACTS: dict[str, ConsumerContract] = {}
# Explicitly declared BatchEvidence kind names owned by consumers (including dynamic prefixes).
DECLARED_BATCH_KINDS: set[str] = set()
# Optional typed-evidence prerequisites for overlapping question shapes.
QueryApplicability = Callable[["FactStore", dict[str, Any], "Registry"], bool]
APPLICABILITY: dict[str, QueryApplicability] = {}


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
    result = handler(ctx)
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
    batch_kinds: tuple[str, ...] = (),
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
    (especially dynamically constructed prefixes) for static lint cross-checking.
    """

    def register(fn):
        if name in CONSUMERS:
            raise RuntimeError(f"consumer {name!r} registered twice")
        CONSUMERS[name] = fn
        CONSUMER_CONTRACTS[name] = ConsumerContract(
            name=name,
            time_scoped=time_scoped,
            internal=internal,
            batch_kinds=tuple(batch_kinds),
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
        if batch_kinds:
            DECLARED_BATCH_KINDS.update(batch_kinds)
        return fn

    return register


from . import (  # noqa: E402,F401  (import registers each handler)
    class_measures as _class_measures,
    stated as _stated,
    stated_context as _stated_context,
    stated_observations as _stated_observations,
    stated_relations as _stated_relations,
    partitioned_account as _partitioned_account,
    event_reference as _event_reference,
    component_accounts as _component_accounts,
    group_members as _group_members,
    lot_transactions as _lot_transactions,
    unit_plan as _unit_plan,
    cohort_capacity as _cohort_capacity,
    activity_account as _activity_account,
    scoped_capacity_balance as _scoped_capacity_balance,
    adjusted_unit_rate as _adjusted_unit_rate,
    exchange_valuation as _exchange_valuation,
    calibrated_resource_value as _calibrated_resource_value,
    section_stock_reconstruction as _section_stock_reconstruction,
    calendar_resource_total as _calendar_resource_total,
    composite_output_duration as _composite_output_duration,
    measured_quote_total as _measured_quote_total,
    recipient_stock_reconstruction as _recipient_stock_reconstruction,
    projected_measured_state as _projected_measured_state,
    unit_distribution as _unit_distribution,
    container_content_state as _container_content_state,
    cash_transaction_balance as _cash_transaction_balance,
    named_activity_cost as _named_activity_cost,
    participant_outcome_remainder as _participant_outcome_remainder,
    relative_item_total as _relative_item_total,
    scoped_rate_total as _scoped_rate_total,
    weighted_account as _weighted_account,
    ratio_holder_remainder as _ratio_holder_remainder,
    installment_balance as _installment_balance,
    mean_required_rate as _mean_required_rate,
    schedule_attendance as _schedule_attendance,
    recurring_goal_shortfall as _recurring_goal_shortfall,
    source_contribution_remainder as _source_contribution_remainder,
    uniform_partition_duration as _uniform_partition_duration,
    process_part_remainder as _process_part_remainder,
    population_rate_total as _population_rate_total,
    periodic_resource_balance as _periodic_resource_balance,
    cyclic_saving_average as _cyclic_saving_average,
    stored_resource_loss as _stored_resource_loss,
    material_region_remainder as _material_region_remainder,
    uniform_content_distribution as _uniform_content_distribution,
    item_expenditure_comparison as _item_expenditure_comparison,
    batch_outcomes as _batch_outcomes,
    shared_account as _shared_account,
    located_yield as _located_yield,
    specification_scale as _specification_scale,
    threshold_complement as _threshold_complement,
    holder_remainder as _holder_remainder,
    portion_remainder as _portion_remainder,
    proportional_base as _proportional_base,
    sales_revenue as _sales_revenue,
    liability_remainder as _liability_remainder,
    text_extent as _text_extent,
    production_profit as _production_profit,
    allocation_remainder as _allocation_remainder,
    allocation_total as _allocation_total,
    indexed_path as _indexed_path,
    ordered_measurement as _ordered_measurement,
    quantity_projection as _quantity_projection,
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
    purchase_basket as _purchase_basket,
    composed_duration as _composed_duration,
    repeated_extents as _repeated_extents,
    cohort_coverage as _cohort_coverage,
    supplier_deliveries as _supplier_deliveries,
    threshold_block_total as _threshold_block_total,
    measured_value_account as _measured_value_account,
    grouped_availability as _grouped_availability,
    dependent_quantity_total as _dependent_quantity_total,
    scoped_comparison as _scoped_comparison,
    combined as _combined,
    per_holder as _per_holder,
    average as _average,
    unit_price_from_total as _unit_price_from_total,
    packaged_unit_price as _packaged_unit_price,
    cost_of_quantity as _cost_of_quantity,
    partition_complement as _partition_complement,
    partition_percentage as _partition_percentage,
    label_difference as _label_difference,
    item_cost as _item_cost,
    deficit as _deficit,
    age_at_year as _age_at_year,
    age_projected as _age_projected,
    reverse_partition as _reverse_partition,
    cohort_dimension as _cohort_dimension,
    periodic_depletion as _periodic_depletion,
    container_fill as _container_fill,
    phase8_accounts as _phase8_accounts,
    denominated_cash as _denominated_cash,
    sequential_balances as _sequential_balances,
    ratio_partitions as _ratio_partitions,
    tiered_capacities as _tiered_capacities,
    recurrences as _recurrences,
    schedule_rates as _schedule_rates,
    paired_chains as _paired_chains,
    coins_cuts_profit as _coins_cuts_profit,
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
    marginal_discount as _marginal_discount,
    nested_distribution as _nested_distribution,
    event_sequence as _event_sequence,
    event_attribution as _event_attribution,
    budget_allocation as _budget_allocation,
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
