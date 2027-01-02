"""Determine a named share of a joint pool, then apply its own withdrawal."""

from collections import Counter, defaultdict
from math import isfinite

from ....kernel.answer import Answer
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.joint_totals import compatible_holding, ordered_share, whole_shares_required
from ....kernel.model import AllocationRatio, BatchEvidence, GroupTotal
from ....kernel.numeric_evidence import audit_numeric_mentions
from ....kernel.reference_bindings import anaphoric_forms_agree, referenced_forms_agree
from ....kernel.reference_identity import reference_from_unit
from ....kernel.resource_equations import resource_residual
from ....kernel.source_coverage import uncovered_document_units


@consumer("ratio-holder-remainder", applicable=lambda store: bool(store.by_kind(AllocationRatio)),
    batch_kinds=("ratio-withdrawal",),
    fact_kinds=("AllocationRatio", "GroupTotal"),
)
def consume(ctx):
    def decline(reason):
        return Answer("decline", None, reason)

    ratios = list(ctx.store.by_kind(AllocationRatio))
    rows = list(ctx.store.by_kind(BatchEvidence))
    totals = list(ctx.store.by_kind(GroupTotal))
    withdrawals = [r for r in rows if r.kind == "ratio-withdrawal"]
    if (
        len(ratios) != 1
        or len(totals) != 1
        or not withdrawals
        or len(rows) != len(withdrawals)
        or len(ctx.store.facts) != 1 + len(rows) + len(totals)
        or ctx.store.collisions
        or ctx.store.quarantined
    ):
        return decline(
            "one ordered ratio, joint pool and complete personal withdrawal account are required"
        )
    ratio = ratios[0]
    pool = totals[0]
    discrete = whole_shares_required(pool.measure, ctx.reg)
    if pool.scope or not compatible_holding(pool, ratio, ctx.reg):
        return decline("a joint total must identify exactly the ordered ratio holders")
    if not pool.identifies_pair(ratio.first, ratio.second):
        return decline("the total names a different holder group")
    who = reference_from_unit(ctx.match.slots["who"])
    if not who.resolved and ctx.match.slots["who"].sense() == "pronoun":
        latest = max((r.sentence_index for r in ctx.premises), default=-1)
        owners = {r.entity_ref for r in withdrawals if r.provenance.sentence == latest}
        if len(owners) != 1 or None in owners:
            return decline(
                "the follow-up has no unique immediately preceding depleted holder"
            )
        who = next(iter(owners))
        forms = [
            u.surface
            for reading in ctx.premises
            for u in reading.units
            if u.sense() == "pronoun"
            and reference_from_unit(u) == who
            and getattr(
                ctx.reg.lexicon.get(u.surface.casefold()), "anaphoric_form", None
            )
        ]
        if not anaphoric_forms_agree(
            [*forms, ctx.match.slots["who"].surface], "singular", ctx.reg
        ):
            return decline(
                "the follow-up pronoun conflicts with the depleted holder reference"
            )
    members = (ratio.first, ratio.second)
    described = [
        u
        for reading in ctx.premises
        for u in reading.units
        if u.sense() == "noun"
        and u.features.get("lemma") == ratio.resource
        and reference_from_unit(u).qualifiers
    ]
    if described:
        return decline("a qualified resource needs an equally qualified ratio pool")
    if (
        who.head not in members
        or ctx.query.get("measure", "") not in ("", ratio.resource)
        or any(
            not isfinite(v) or v < 0
            for v in (ratio.numerator, ratio.denominator, pool.value)
        )
        or ratio.numerator + ratio.denominator <= 0
        or (discrete and not pool.value.is_integer())
        or not referenced_forms_agree((*ctx.premises, ctx.question), who, ctx.reg)
    ):
        return decline(
            "the ordered holders, nonnegative ratio parts and discrete pool must agree"
        )
    # The roster establishes membership. Only the ordered ratio assigns parts.
    parts = (ratio.numerator, ratio.denominator)
    opening = ordered_share(pool, ratio, who.head, ctx.log)
    if discrete and not opening.is_integer():
        return decline("the ratio does not produce whole item shares")
    expected = defaultdict(Counter)
    expected[ratio.provenance.sentence].update(parts)
    expected[pool.provenance.sentence][pool.value] += 1
    balance = opening
    for row in sorted(withdrawals, key=lambda r: (r.provenance.sentence, r.position)):
        if (
            row.entity_ref != who
            or row.measure not in ("", ratio.resource)
            or row.measure and row.acquisition_ref != who
            or row.provenance.sentence < pool.provenance.sentence
            or not 0 <= row.value <= 1
        ):
            return decline(
                "a withdrawal must refer to the requested holder after the joint total"
            )
        expected[row.provenance.sentence][row.value] += 1
        used = evaluate(
            "balance * fraction",
            {"balance": balance, "fraction": row.value},
            ctx.log,
            source="personal-share-withdrawal",
        )
        balance = resource_residual(
            [balance], [used], ctx.log, source="personal-share-balance"
        )
        if discrete and not balance.is_integer():
            return decline("discrete remainders must be whole counts")
    if uncovered_document_units(
        ctx.premises, ctx.question, ctx.match.consumed
    ) or audit_numeric_mentions(
        (*ctx.premises, ctx.question),
        expected,
        missing="missing",
        duplicate="duplicate",
    ):
        return decline(
            "every ratio part, total, personal fraction and condition must be read"
        )
    ctx.log.consumed_allocation_ratio_keys.add(ratio.key())
    ctx.log.consumed_batch_keys.update(r.key() for r in rows)
    return Answer(
        "number",
        balance,
        "allocate the ordered ratio share, then subtract only that holder’s stated fractional spending",
    )
