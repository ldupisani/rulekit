"""Algorithmic saturation synthesizer plugins grouped by domain family."""

from __future__ import annotations

from ..text_evidence import text_evidence

# Explicit aliases retain the internal helpers imported by kernel.saturate.
from .containers import (
    _ACTIVE_MEASURED_CONTAINER as _ACTIVE_MEASURED_CONTAINER,
    _container_contents_synth,
    _container_totality_transfer_synth,
    _distributive_container_total_synth,
    _distributive_rate_source as _distributive_rate_source,
    _measured_container_content_synth,
    _totality_event_synth,
)
from .logic import (
    _class_refinement_synth,
    _class_scope_compatible as _class_scope_compatible,
    _declared_refinement as _declared_refinement,
    _enumeration_elimination_synth,
    _name_head_sortal_synth,
    _name_prefix_alias_synth,
    _quantified_quantity_materialization_synth,
    _subject_role_derivation_synth,
)
from .partitions import (
    _base_collection_measure as _base_collection_measure,
    _complement_word as _complement_word,
    _fraction_synth,
    _known_collection_measures as _known_collection_measures,
    _partition_aggregate_share_synth,
    _partition_attribute_quantity_synth,
    _partition_complement_synth,
    _partition_membership_synth,
    _partition_synth,
    _pool_before as _pool_before,
    _ratio_split_synth,
    _resolve_collection_holder as _resolve_collection_holder,
    _resolve_collection_measure as _resolve_collection_measure,
    _resolve_sequential_population as _resolve_sequential_population,
    _rest_synth,
    _sequential_partition_complement_synth,
    _sequential_partition_join_synth,
    _sequential_partition_prefix_join_synth,
    _sequential_partition_synth,
    _unqualified_entity as _unqualified_entity,
)
from .relations import (
    _ANAPHOR_PRICE_STANDARD as _ANAPHOR_PRICE_STANDARD,
    _ANAPHOR_QUANTITY_STANDARD as _ANAPHOR_QUANTITY_STANDARD,
    _ELIDED_STANDARD as _ELIDED_STANDARD,
    _GOAL_STANDARD as _GOAL_STANDARD,
    _anchor_quantity_synth,
    _bare_age_anchor_synth,
    _goal_progress_synth,
    _goal_relation_synth,
    _relations_synth,
    _sum_constraint_synth,
)

PLUGINS = {
    "synth/declared-class-refinement": _class_refinement_synth,
    "synth/enumeration-elimination": _enumeration_elimination_synth,
    "synth/name-prefix-alias": _name_prefix_alias_synth,
    "synth/name-head-sortal": _name_head_sortal_synth,
    "synth/measured-container-content": _measured_container_content_synth,
    "synth/subject-role-derivation": _subject_role_derivation_synth,
    "synth/goal-relation": _goal_relation_synth,
    "synth/goal-progress": _goal_progress_synth,
    # Runs after every membership-producing plugin (notably the declared
    # refinement and subject-role bridges). A monotone materializer cannot
    # retract a prematurely emitted 25 when a second compatible baseline
    # becomes visible later in the same fixpoint.
    "synth/universal-quantity-materialization": _quantified_quantity_materialization_synth,
    "synth/relation-to-quantity": _relations_synth,
    "synth/bare-age-anchor": _bare_age_anchor_synth,
    "synth/anchor-quantity": _anchor_quantity_synth,
    "synth/fraction-of-pool": _fraction_synth,
    "synth/rest-of-pool": _rest_synth,
    "synth/partition-of-collection": _partition_synth,
    "synth/partition-aggregate-share": _partition_aggregate_share_synth,
    "synth/partition-attribute-quantity": _partition_attribute_quantity_synth,
    "synth/sequential-partition-complement": _sequential_partition_complement_synth,
    "synth/sequential-partition-join": _sequential_partition_join_synth,
    "synth/sequential-partition-prefix-join": _sequential_partition_prefix_join_synth,
    "synth/sequential-partition": _sequential_partition_synth,
    "synth/partition-membership-quantity": _partition_membership_synth,
    "synth/partition-complement-quantity": _partition_complement_synth,
    "synth/ratio-split-quantity": _ratio_split_synth,
    "synth/sum-constraint": _sum_constraint_synth,
    "synth/container-contents": _container_contents_synth,
    "synth/container-totality-transfer": _container_totality_transfer_synth,
    "synth/totality-event": _totality_event_synth,
    "synth/distributive-container-total": _distributive_container_total_synth,
    "synth/text-evidence": text_evidence,
}
