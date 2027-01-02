"""Register the arithmetic domain and its ordered projections on general consumers."""

from ...kernel.consumers import register_projection
from .accounts.chronology import resolve_annual_gift_accumulation, resolve_weekday_stock_balance
from .accounts.holdings import (
    resolve_denominated_cash_difference,
    resolve_denominated_cash_left,
    resolve_denominated_cash_total,
)
from .accounts.liabilities import resolve_fee_liability_shortfall
from .accounts.payments import (
    resolve_payment_balance,
    resolve_sequential_spend_remainder,
    select_member_payment,
)
from .accounts.transfers import transfer_amount
from .pricing.baskets import resolve_equal_spend_item_cost, resolve_relative_basket_total
from .pricing.coverage import resolve_service_coverage_net, resolve_shared_and_sole_spend
from .pricing.schedules import resolve_tiered_collection_spend, resolve_weekday_schedule_spend
from .pricing.valuation import resolve_coin_chain_monetary_total
from .quantities.allocation import resolve_qualified_pack_difference
from .quantities.capacity import capacity_answer, select_container_lot
from .quantities.partitions import resolve_labeled_group_count, resolve_partition_class_difference
from .quantities.relationships import resolve_ratio_combined_item_count
from .rates import activities as _rates_activities  # noqa: F401
from .rates import consumption as _rates_consumption  # noqa: F401
from .rates import motion as _rates_motion  # noqa: F401
from .rates import production as _rates_production  # noqa: F401
from .rates import resources as _rates_resources  # noqa: F401
from .rates import schedules as _rates_schedules  # noqa: F401
from .sequences import age as _sequences_age  # noqa: F401
from .sequences import reconstruction as _sequences_reconstruction  # noqa: F401

register_projection(
    "single-entity",
    resolve_service_coverage_net,
    batch_kinds=("definite-item-cost", "service-charge", "service-coverage-flat", "service-coverage-percent"),
)
register_projection(
    "single-entity",
    resolve_shared_and_sole_spend,
    batch_kinds=("measured-item-amount", "shared-split-group", "sole-purchase-cost"),
)
register_projection(
    "single-entity",
    resolve_weekday_schedule_spend,
    batch_kinds=("weekday-relative-price", "weekday-unit-price", "weekday-venue-visit"),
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
)
register_projection(
    "single-entity",
    resolve_ratio_combined_item_count,
    batch_kinds=("combined-item-pair-total", "item-count-ratio"),
)
register_projection(
    "single-entity",
    resolve_annual_gift_accumulation,
    batch_kinds=("annual-gift-horizon", "annual-gift-schedule", "end-of-period-multiple-gift"),
)
register_projection("single-entity", resolve_coin_chain_monetary_total, batch_kinds=("coin-count-offset",))
register_projection(
    "single-entity", resolve_denominated_cash_total, batch_kinds=("denominated-cash-component",)
)
register_projection(
    "single-entity",
    transfer_amount,
    batch_kinds=("recipient-relative-to-group", "recipient-relative-to-person"),
)
register_projection(
    "money-left", resolve_sequential_spend_remainder, batch_kinds=("sequential-spend-fraction",)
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
)
register_projection("money-left", resolve_denominated_cash_left, batch_kinds=("denominated-cash-component",))
register_projection(
    "label-difference", resolve_qualified_pack_difference, batch_kinds=("qualified-pack-lot",)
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
)
register_projection(
    "liability-remainder",
    resolve_fee_liability_shortfall,
    batch_kinds=("fee-coverage-percent", "fee-liability", "fee-payment-deadline", "periodic-pay-income"),
)
register_projection(
    "item-cost",
    resolve_equal_spend_item_cost,
    batch_kinds=("equal-spend-line-priced", "equal-spend-line-unpriced", "equal-spend-pair"),
)
register_projection(
    "budget-item-cost",
    resolve_relative_basket_total,
    batch_kinds=("basket-item-price", "basket-item-ratio", "basket-item-sum-fraction"),
)
register_projection(
    "difference", resolve_denominated_cash_difference, batch_kinds=("denominated-cash-component",)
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
)
register_projection(
    "single-entity",
    resolve_weekday_stock_balance,
    batch_kinds=("weekday-stock-fraction", "weekday-stock-ref-fraction"),
    role="chronological",
)
register_projection(
    "single-entity",
    select_container_lot,
    batch_kinds=("container-additional-lot", "container-capacity-lot"),
    role="purchased-lot",
)
register_projection(
    "container-capacity",
    select_container_lot,
    batch_kinds=("container-additional-lot", "container-capacity-lot"),
    role="purchased-lot",
)
register_projection("container-capacity", capacity_answer, batch_kinds=(), role="capacity")
register_projection(
    "stated-member-payment", select_member_payment, batch_kinds=("account-product",), role="payment"
)
