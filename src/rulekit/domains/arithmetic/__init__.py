"""Register the arithmetic domain and its ordered projections on general consumers."""

from ...kernel.consumers import register_delegate, register_projection
from .accounts import activity_account as _activity_account  # noqa: F401
from .accounts import budget_allocation as _budget_allocation  # noqa: F401
from .accounts import cash_transaction_balance as _cash_transaction_balance  # noqa: F401
from .accounts import container_content_state as _container_content_state  # noqa: F401
from .accounts import entity_inventory, sole_holder
from .accounts import installment_balance as _installment_balance  # noqa: F401
from .accounts import measured_value_account as _measured_value_account  # noqa: F401
from .accounts import (
    recipient_stock_reconstruction as _recipient_stock_reconstruction,  # noqa: F401
)
from .accounts import relative_item_total as _relative_item_total  # noqa: F401
from .accounts import section_stock_reconstruction as _section_stock_reconstruction  # noqa: F401
from .accounts import shared_account as _shared_account  # noqa: F401
from .accounts import weighted_account as _weighted_account  # noqa: F401
from .accounts.chronology import resolve_annual_gift_accumulation, resolve_weekday_stock_balance
from .accounts.holdings import (
    resolve_denominated_cash_difference,
    resolve_denominated_cash_left,
    resolve_denominated_cash_total,
)
from .accounts.liabilities import initial_payment_balance, resolve_fee_liability_shortfall
from .accounts.payments import (
    resolve_payment_balance,
    resolve_sequential_spend_remainder,
    select_member_payment,
)
from .accounts.transfers import transfer_amount
from .pricing import calibrated_resource_value as _calibrated_resource_value  # noqa: F401
from .pricing import entity_payments
from .pricing import exchange_valuation as _exchange_valuation  # noqa: F401
from .pricing import lot_transactions as _lot_transactions  # noqa: F401
from .pricing import marginal_discount as _marginal_discount  # noqa: F401
from .pricing import measured_quote_total as _measured_quote_total  # noqa: F401
from .pricing import named_activity_cost as _named_activity_cost  # noqa: F401
from .pricing import packaged_unit_price as _packaged_unit_price  # noqa: F401
from .pricing import purchase_basket as _purchase_basket  # noqa: F401
from .pricing import threshold_block_total as _threshold_block_total  # noqa: F401
from .pricing.baskets import resolve_equal_spend_item_cost, resolve_relative_basket_total
from .pricing.coverage import resolve_service_coverage_net, resolve_shared_and_sole_spend
from .pricing.measured_payment import measured_payment
from .pricing.schedules import resolve_tiered_collection_spend, resolve_weekday_schedule_spend
from .pricing.valuation import resolve_coin_chain_monetary_total
from .quantities import batch_outcomes as _batch_outcomes  # noqa: F401
from .quantities import cohort_coverage as _cohort_coverage  # noqa: F401
from .quantities import component_accounts as _component_accounts  # noqa: F401
from .quantities import dependent_quantity_total as _dependent_quantity_total  # noqa: F401
from .quantities import group_members as _group_members  # noqa: F401
from .quantities import grouped_availability as _grouped_availability  # noqa: F401
from .quantities import holder_remainder as _holder_remainder  # noqa: F401
from .quantities import (
    participant_outcome_remainder as _participant_outcome_remainder,  # noqa: F401
)
from .quantities import partitioned_account as _partitioned_account  # noqa: F401
from .quantities import portion_remainder as _portion_remainder  # noqa: F401
from .quantities import process_part_remainder as _process_part_remainder  # noqa: F401
from .quantities import ratio_holder_remainder as _ratio_holder_remainder  # noqa: F401
from .quantities import relative_stock
from .quantities import scoped_capacity_balance as _scoped_capacity_balance  # noqa: F401
from .quantities import scoped_comparison as _scoped_comparison  # noqa: F401
from .quantities import (
    source_contribution_remainder as _source_contribution_remainder,  # noqa: F401
)
from .quantities import supplier_deliveries as _supplier_deliveries  # noqa: F401
from .quantities import uniform_content_distribution as _uniform_content_distribution  # noqa: F401
from .quantities import unit_distribution as _unit_distribution  # noqa: F401
from .quantities.allocation import resolve_qualified_pack_difference
from .quantities.capacity import capacity_answer, select_container_lot
from .quantities.fractional_resource_remainder import consume as fractional_remainder
from .quantities.partitions import resolve_labeled_group_count, resolve_partition_class_difference
from .quantities.relationships import resolve_ratio_combined_item_count
from .rates import activities as _rates_activities  # noqa: F401
from .rates import adjusted_unit_rate as _adjusted_unit_rate  # noqa: F401
from .rates import calendar_resource_total as _calendar_resource_total  # noqa: F401
from .rates import composed_duration as _composed_duration  # noqa: F401
from .rates import consumption as _rates_consumption  # noqa: F401
from .rates import entity_activity, scheduled_pay
from .rates import mean_required_rate as _mean_required_rate  # noqa: F401
from .rates import motion as _rates_motion  # noqa: F401
from .rates import periodic_resource_balance as _periodic_resource_balance  # noqa: F401
from .rates import population_rate_total as _population_rate_total  # noqa: F401
from .rates import production as _rates_production  # noqa: F401
from .rates import projected_measured_state as _projected_measured_state  # noqa: F401
from .rates import quantity_projection as _quantity_projection  # noqa: F401
from .rates import recurring_goal_shortfall as _recurring_goal_shortfall  # noqa: F401
from .rates import repeated_extents as _repeated_extents  # noqa: F401
from .rates import resources as _rates_resources  # noqa: F401
from .rates import schedule_attendance as _schedule_attendance  # noqa: F401
from .rates import schedules as _rates_schedules  # noqa: F401
from .rates import scoped_rate_total as _scoped_rate_total  # noqa: F401
from .rates import stored_resource_loss as _stored_resource_loss  # noqa: F401
from .rates import uniform_partition_duration as _uniform_partition_duration  # noqa: F401
from .sequences import age as _sequences_age  # noqa: F401
from .sequences import event_sequence as _event_sequence  # noqa: F401
from .sequences import reconstruction as _sequences_reconstruction  # noqa: F401

register_projection(
    "single-entity",
    entity_payments.purchase_profit,
    role="profit",
    batch_kinds=("buy-sell-profit",),
    fact_kinds=(),
)
register_projection(
    "single-entity",
    entity_activity.journey_legs,
    role="stock-event",
    batch_kinds=("compass-leg",),
    fact_kinds=(),
)
register_projection(
    "single-entity",
    entity_payments.pay_adjustment,
    role="stock-event",
    batch_kinds=("flat-pay-adjustment",),
    fact_kinds=("Quantity", "Rate"),
)
register_projection(
    "single-entity",
    entity_inventory.empty_container,
    role="stock-event",
    batch_kinds=("container-zeroed",),
    fact_kinds=("Quantity",),
)
register_projection(
    "single-entity",
    entity_activity.activity_removal,
    role="stock-event",
    batch_kinds=("activity-account-removal",),
    fact_kinds=("Rate",),
)
register_projection(
    "single-entity",
    entity_inventory.scale_holdings,
    role="stock-event",
    batch_kinds=("multiplicative-holding-scale",),
    fact_kinds=("Quantity",),
)
register_projection(
    "single-entity",
    entity_inventory.item_loss,
    role="stock-event",
    batch_kinds=("intransitive-item-loss",),
    fact_kinds=("Quantity",),
)
register_projection(
    "single-entity",
    entity_payments.price_adjustment,
    role="stock-event",
    batch_kinds=("flat-coupon", "flat-surcharge"),
    fact_kinds=("Price", "Quantity"),
)
register_projection(
    "single-entity",
    entity_activity.task_or_period,
    role="stock-event",
    batch_kinds=("periodic-scaled-rate", "task-target"),
    fact_kinds=("Quantity",),
)
register_projection(
    "single-entity",
    entity_inventory.remainder,
    role="stock-event",
    batch_kinds=(
        "all-but-remainder",
        "away-kept-rest",
        "equal-piece-length",
        "partition-other-complement",
        "remaining-state",
        "zero-action-object",
    ),
    fact_kinds=("Quantity",),
)
register_projection(
    "single-entity",
    entity_payments.payment_with_charge,
    role="paid-charge",
    batch_kinds=("flat-surcharge", "flat-tip"),
    fact_kinds=("Expenditure", "Quantity"),
)
register_projection(
    "unique-entity",
    sole_holder.sole_holder,
    role="stock-event",
    batch_kinds=("intransitive-item-loss", "task-target"),
    fact_kinds=("Quantity",),
)
register_delegate(
    "single-entity", "recipient-stock-reconstruction", role="recipient", dispatch=True
)

register_projection(
    "single-entity",
    resolve_service_coverage_net,
    batch_kinds=(
        "definite-item-cost",
        "service-charge",
        "service-coverage-flat",
        "service-coverage-percent",
    ),
    fact_kinds=(),
)
register_projection(
    "single-entity",
    resolve_shared_and_sole_spend,
    batch_kinds=("measured-item-amount", "shared-split-group", "sole-purchase-cost"),
    fact_kinds=("Expenditure", "Quantity"),
)
register_projection(
    "single-entity",
    resolve_weekday_schedule_spend,
    batch_kinds=("weekday-relative-price", "weekday-unit-price", "weekday-venue-visit"),
    fact_kinds=(),
)
register_projection(
    "single-entity",
    resolve_tiered_collection_spend,
    batch_kinds=(
        "collection-pool",
        "collection-tier-count",
        "collection-tier-remainder-fraction",
        "collection-tier-residual",
    ),
    fact_kinds=(),
)
register_projection(
    "single-entity",
    resolve_ratio_combined_item_count,
    batch_kinds=("combined-item-pair-total", "item-count-ratio"),
    fact_kinds=(),
)
register_projection(
    "single-entity",
    resolve_annual_gift_accumulation,
    batch_kinds=("annual-gift-horizon", "annual-gift-schedule", "end-of-period-multiple-gift"),
    fact_kinds=(),
)
register_projection(
    "single-entity",
    resolve_coin_chain_monetary_total,
    batch_kinds=("coin-count-offset",),
    fact_kinds=("Quantity", "Relation"),
)
register_projection(
    "single-entity",
    resolve_denominated_cash_total,
    batch_kinds=("denominated-cash-component",),
    fact_kinds=("Quantity",),
)
register_projection(
    "single-entity",
    transfer_amount,
    batch_kinds=("recipient-relative-to-group", "recipient-relative-to-person"),
    fact_kinds=("Quantity",),
)
register_projection(
    "money-left",
    resolve_sequential_spend_remainder,
    batch_kinds=("sequential-spend-fraction",),
    fact_kinds=("Quantity",),
)
register_projection(
    "money-left",
    resolve_payment_balance,
    batch_kinds=(
        "cash-gift-received",
        "debt-payment-relative",
        "gross-receipt",
        "itemized-cash-spend-line",
        "sequential-remainder-fraction",
    ),
    fact_kinds=("Price", "Quantity"),
)
register_projection(
    "money-left",
    resolve_denominated_cash_left,
    batch_kinds=("denominated-cash-component",),
    fact_kinds=("Price", "Quantity"),
)
register_projection(
    "label-difference",
    resolve_qualified_pack_difference,
    batch_kinds=("qualified-pack-lot",),
    fact_kinds=("Quantity",),
)
register_projection(
    "label-difference",
    resolve_partition_class_difference,
    batch_kinds=(
        "cohort-fraction-share",
        "cohort-total-count",
        "fleet-count",
        "fleet-unit-capacity",
        "promotion-seller",
    ),
    fact_kinds=("PartitionQuantity", "Quantity"),
)
register_projection(
    "liability-remainder",
    resolve_fee_liability_shortfall,
    batch_kinds=(
        "fee-coverage-percent",
        "fee-liability",
        "fee-payment-deadline",
        "periodic-pay-income",
    ),
    fact_kinds=(),
)
register_projection(
    "item-cost",
    resolve_equal_spend_item_cost,
    batch_kinds=("equal-spend-line-priced", "equal-spend-line-unpriced", "equal-spend-pair"),
    fact_kinds=(),
)
register_projection(
    "budget-item-cost",
    resolve_relative_basket_total,
    batch_kinds=("basket-item-price", "basket-item-ratio", "basket-item-sum-fraction"),
    fact_kinds=("Predication",),
)
register_projection(
    "difference",
    resolve_denominated_cash_difference,
    batch_kinds=("denominated-cash-component",),
    fact_kinds=(),
)
register_projection(
    "stated-members",
    resolve_labeled_group_count,
    batch_kinds=(
        "labeled-group-cohort",
        "labeled-group-offset",
        "labeled-group-percent",
        "labeled-group-rest",
    ),
    fact_kinds=("Relation",),
)
register_projection(
    "single-entity",
    resolve_weekday_stock_balance,
    batch_kinds=("weekday-stock-fraction", "weekday-stock-ref-fraction"),
    role="chronological",
    fact_kinds=("Quantity", "VerbalRelation"),
)
register_projection(
    "single-entity",
    select_container_lot,
    batch_kinds=("container-additional-lot", "container-capacity-lot"),
    role="purchased-lot",
    fact_kinds=(),
)
register_projection(
    "container-capacity",
    select_container_lot,
    batch_kinds=("container-additional-lot", "container-capacity-lot"),
    role="purchased-lot",
    fact_kinds=(),
)
register_projection(
    "container-capacity",
    capacity_answer,
    batch_kinds=("container-capacity-lot", "container-additional-lot"),
    role="capacity",
    fact_kinds=(),
)
register_projection(
    "stated-member-payment",
    select_member_payment,
    batch_kinds=("account-product",),
    role="payment",
    fact_kinds=(),
)


register_delegate("stated-measure", "container-content-state", role="contents")
register_delegate("partition-complement", "batch-outcomes", role="outcomes")
register_delegate("single-entity", "relative-item-total", role="relative-inventory")
register_projection(
    "single-entity",
    _batch_outcomes.stock_outcomes,
    role="outcomes",
    batch_kinds=(*sorted(_batch_outcomes.ACQUIRED_BATCH_KINDS), "population", "share"),
    fact_kinds=("Quantity",),
)
register_projection(
    "single-entity",
    _cohort_coverage.observed_count,
    role="census",
    batch_kinds=("census-count",),
    supporting_kinds=("census-context", "visibility-partition", "visibility-condition"),
    fact_kinds=(),
)
register_projection(
    "single-entity",
    _portion_remainder.individual_stock_view,
    role="stock-view",
    batch_kinds=("component-share",),
    fact_kinds=("FractionQuantity", "Quantity"),
)
for _consumer in ("single-entity", "single-entity-elided-measure"):
    register_projection(
        _consumer,
        _portion_remainder.relative_use,
        role="shared-lot",
        applicable=_portion_remainder.has_shared_lot,
        applicable_kinds=("shared-lot-relative-use",),
        batch_kinds=("shared-lot", "shared-lot-relative-use"),
        fact_kinds=(),
    )
register_projection(
    "material-region-remainder",
    fractional_remainder,
    role="fractional",
    batch_kinds=("fractional-resource-use", "resource-production-goal"),
    fact_kinds=("RegionEvidence",),
)


register_projection(
    "budget-item-cost",
    measured_payment,
    role="measured-payment",
    batch_kinds=("measured-payment-rate",),
    supporting_kinds=("measured-item-amount",),
    fact_kinds=("Quantity", "Expenditure"),
)
for _consumer in ("item-cost", "stated-measure"):
    register_projection(
        _consumer,
        _measured_quote_total.order_line,
        role="order-line",
        batch_kinds=(),
        selectors=(_measured_quote_total.select_order,),
        fact_kinds=(),
    )


register_projection(
    "liability-remainder",
    initial_payment_balance,
    batch_kinds=("definite-item-cost",),
    fact_kinds=("Quantity",),
)


register_projection(
    "rate-span",
    entity_payments.flat_pay_adjustment,
    role="pay",
    batch_kinds=("flat-pay-adjustment",),
    fact_kinds=("Quantity", "Rate"),
)


register_projection(
    "rate-span",
    scheduled_pay.earnings_for_span,
    role="scheduled-pay",
    batch_kinds=(),
    fact_kinds=(),
    selectors=(scheduled_pay.schedule,),
)

for _consumer in ("single-entity", "combined"):
    register_projection(
        _consumer,
        relative_stock.relative_stock,
        role="relative-stock",
        batch_kinds=("qualified-relative", "stock-comparison"),
        guard_kinds=("qualified-pool",),
        fact_kinds=("Quantity",),
    )
