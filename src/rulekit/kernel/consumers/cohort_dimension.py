"""`cohort-dimension` — Forward and inverse percentage dimension comparisons on labeled cohorts."""

from __future__ import annotations

from . import ConsumerContext, consumer


@consumer("cohort-dimension", time_scoped=False, batch_kinds=(
    "cohort-source-count",
    "cohort-dimension-percent-comp",
    "cohort-dimension-value",
))
def cohort_dimension(ctx: ConsumerContext):
    from ..linear_equations import resolve_cohort_dimension

    return resolve_cohort_dimension(ctx)
