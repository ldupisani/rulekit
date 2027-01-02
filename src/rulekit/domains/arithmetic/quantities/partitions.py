"""Select one cohort and project class counts, complements, shares and differences."""

from __future__ import annotations

from dataclasses import dataclass

from ....kernel.answer import Answer
from ....kernel.consumers import consumer, when_any_batch
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import Selection, decline, singular_form
from ....kernel.model import BatchEvidence, PartitionQuantity, Quantity, RatioQuantity, Relation
from ....kernel.quantity_account import IncompleteAccount, directed_difference, whole_count


def _single_cohort_total(ctx) -> Selection[float] | None:
    """Resolve one cohort total from fleet*capacity, cohort-total-count, or a
    single population Quantity."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    fleets = [b for b in batches if b.kind == "fleet-count"]
    caps = [b for b in batches if b.kind == "fleet-unit-capacity"]
    totals = [b for b in batches if b.kind == "cohort-total-count"]
    holder = ctx.query.get("holder")
    if holder and (
        fleets or caps or totals or not ctx.reg.word_in_category(ctx.query.get("verb", ""), "state")
    ):
        # An anonymous capacity or sales total cannot establish a named holding.
        return None
    if fleets or caps:
        if len(fleets) != 1:
            return None
        f = fleets[0]
        if len(caps) == 1:
            c = caps[0]
            if f.measure != c.measure:
                return None
            if f.container and c.container and f.container != c.container:
                return None
            total = evaluate(f"{f.value} * {c.value}", {}, ctx.log, source="fleet-total-capacity")
            return Selection(total, (f, c))
        if not caps:
            unit_qs = [
                q
                for q in ctx.store.by_kind(Quantity)
                if q.entity == f.measure and (not f.container or q.measure == f.container) and q.value > 0
            ]
            if len(unit_qs) == 1:
                total = evaluate(
                    f"{f.value} * {unit_qs[0].value}", {}, ctx.log, source="fleet-total-capacity"
                )
                return Selection(total, (f, unit_qs[0]))
        return None

    if totals:
        if len(totals) != 1:
            return None
        t = totals[0]
        val = evaluate(str(t.value), {}, ctx.log, source="cohort-total")
        return Selection(val, (t,))

    pop_qs = [
        q for q in ctx.store.by_kind(Quantity) if ctx.reg.word_in_category(q.verb, "state") and q.value > 0
    ]
    if len(pop_qs) == 1 and (not holder or pop_qs[0].entity == holder):
        val = evaluate(str(pop_qs[0].value), {}, ctx.log, source="population-total")
        return Selection(val, (pop_qs[0],))
    return None


def _is_binary_complement(reg, cls_a: str, cls_b: str) -> bool:
    if cls_a == cls_b:
        return False
    pa = reg.attrs.get(cls_a, {}).get("binary_cohort_pair")
    pb = reg.attrs.get(cls_b, {}).get("binary_cohort_pair")
    return pa is not None and pb is not None and pa == pb


@consumer(
    "complement-class-count",
    batch_kinds=("cohort-subset-count", "cohort-total-count", "fleet-count", "fleet-unit-capacity"),
    fact_kinds=("Quantity",),
)
def resolve_complement_class_count(ctx) -> Answer:
    """Fleet or population total minus one named binary complement class."""
    asked_cls = ctx.query["measure"]
    batches = list(ctx.store.by_kind(BatchEvidence))
    subsets = [b for b in batches if b.kind == "cohort-subset-count"]
    if len(subsets) != 1:
        return decline("complement class count requires exactly one stated subset count")
    sub = subsets[0]
    if not _is_binary_complement(ctx.reg, sub.measure, asked_cls):
        return decline(f"{asked_cls!r} is not a declared binary complement of {sub.measure!r}")
    total_res = _single_cohort_total(ctx)
    if total_res is None:
        return decline("complement class count requires one unambiguous cohort total")
    total = total_res.value
    if sub.value > total:
        return decline("stated subset count exceeds cohort total")
    comp = evaluate(f"{total} - {sub.value}", {}, ctx.log, source="binary-complement-count")
    return Selection(comp, (sub,), total_res.sources).project(
        ctx,
        "binary-complement",
        comp,
        f"remaining {asked_cls!r} after removing {sub.value:g} {sub.measure!r}",
    )


@dataclass(frozen=True)
class CohortPartition:
    counts: tuple[tuple[str, float], ...]
    rests: tuple[PartitionQuantity, ...]


def select_partition(ctx) -> Selection[CohortPartition] | None:
    """Solve percentage/fraction shares + optional 'the rest' membership against a single cohort total."""
    batches = list(ctx.store.by_kind(BatchEvidence))
    shares = [b for b in batches if b.kind == "cohort-fraction-share"]
    if not shares:
        return None
    total_res = _single_cohort_total(ctx)
    if total_res is None:
        return Selection.blocked("a partition requires one unambiguous cohort total")
    total = total_res.value
    supporting = list(total_res.sources)
    # Consume any matching business-ownership context for the total's owner/venue.
    for t in total_res.sources:
        if isinstance(t, BatchEvidence) and t.kind == "cohort-total-count" and t.entity and t.container:
            supporting.extend(
                b
                for b in batches
                if b.kind == "promotion-seller" and b.entity == t.entity and b.container == t.container
            )
    rests = [p for p in ctx.store.by_kind(PartitionQuantity) if p.is_rest and p.attribute]
    counts: dict[str, float] = {}
    frac_sum = 0.0
    for s in shares:
        if not 0.0 < s.value < 1.0:
            return Selection.blocked("the stated shares do not form a unique partition")
        if s.measure in counts:
            return Selection.blocked("the stated shares do not form a unique partition")
        frac_sum += s.value
        counts[s.measure] = evaluate(
            f"{total} * {s.value}", {}, ctx.log, source=f"partition-share-{s.measure}"
        )
    if frac_sum > 1.0 + 1e-9:
        return Selection.blocked("the stated shares do not form a unique partition")

    used_pqs: list[PartitionQuantity] = []
    if len(rests) == 1:
        rest_attr = rests[0].attribute
        if rest_attr in counts:
            return Selection.blocked("the stated shares do not form a unique partition")
        used_sum = (
            next(iter(counts.values()))
            if len(counts) == 1
            else evaluate(
                " + ".join(str(v) for v in counts.values()), {}, ctx.log, source="partition-named-sum"
            )
        )
        rest_val = evaluate(f"{total} - {used_sum}", {}, ctx.log, source=f"partition-rest-{rest_attr}")
        if rest_val < -1e-9:
            return Selection.blocked("the stated shares do not form a unique partition")
        counts[rest_attr] = rest_val
        used_pqs.append(rests[0])
    elif len(rests) > 1:
        return Selection.blocked("the stated shares do not form a unique partition")

    partition = CohortPartition(tuple(counts.items()), tuple(used_pqs))
    return Selection(partition, (*shares, *used_pqs), tuple(supporting))


def _project_partition(ctx, selected, value, detail):
    result = selected.project(ctx, "cohort-partition", value, detail)
    if result.committed:
        ctx.log.consumed_partition_keys.update(p.key() for p in selected.value.rests)
    return result


def resolve_partition_class_difference(ctx) -> Answer | None:
    """Difference between two partitioned classes of a cohort."""
    if not any(b.kind == "cohort-fraction-share" for b in ctx.store.by_kind(BatchEvidence)):
        return None
    a_raw = ctx.query.get("a_class") or ctx.query.get("a") or ""
    b_raw = ctx.query.get("b_class") or ctx.query.get("b") or ""
    a_cls = singular_form(ctx.reg, a_raw)
    b_cls = singular_form(ctx.reg, b_raw)
    solved = select_partition(ctx)
    if solved is None:
        return decline("partition class difference requires a valid cohort total and class shares")
    if solved.failure:
        return solved.decline()
    counts = dict(solved.value.counts)
    if a_cls not in counts or b_cls not in counts:
        return decline(f"partition classes {a_cls!r} and {b_cls!r} are not both resolved")
    try:
        counts = {cls: whole_count(n, "partition classes require whole counts") for cls, n in counts.items()}
    except IncompleteAccount as exc:
        return decline(str(exc))
    answer = directed_difference(
        ctx,
        (a_cls, counts[a_cls]),
        (b_cls, counts[b_cls]),
        source="partition-class-difference",
    )
    if not answer.committed:
        return answer
    return _project_partition(ctx, solved, answer.value, answer.reason)


@consumer(
    "cohort-class-count",
    batch_kinds=(
        "cohort-fraction-share",
        "cohort-total-count",
        "fleet-count",
        "fleet-unit-capacity",
        "promotion-seller",
    ),
    fact_kinds=("PartitionQuantity", "Quantity"),
)
def resolve_cohort_class_count(ctx) -> Answer:
    """Count of one named or remainder class in a fractionally partitioned total."""
    asked_cls = ctx.query["measure"]
    solved = select_partition(ctx)
    if solved is None:
        return decline("cohort class count requires a valid total and fractional shares")
    if solved.failure:
        return solved.decline()
    counts = dict(solved.value.counts)
    if asked_cls not in counts:
        return decline(f"partition class {asked_cls!r} not found in resolved shares")
    return _project_partition(ctx, solved, counts[asked_cls], f"partitioned count of {asked_cls!r}")


@consumer(
    "ratio-subgroup-share",
    batch_kinds=(
        "cohort-total-count",
        "fleet-count",
        "fleet-unit-capacity",
        "ratio-part",
        "subgroup-shared-pool",
    ),
    fact_kinds=("Quantity", "RatioQuantity"),
)
def resolve_ratio_subgroup_share(ctx) -> Answer:
    """Equal currency share per member of a ratio-defined subgroup."""
    asked_cls = ctx.query["measure"]
    batches = list(ctx.store.by_kind(BatchEvidence))
    pools = [b for b in batches if b.kind == "subgroup-shared-pool" and b.measure == asked_cls]
    if len(pools) != 1:
        return decline(f"subgroup share requires one shared pool for {asked_cls!r}")
    pool = pools[0]

    total_res = _single_cohort_total(ctx)
    if total_res is None:
        return decline("subgroup ratio share requires one unambiguous total population")
    total = total_res.value

    ratio_parts = [b for b in batches if b.kind == "ratio-part"]
    used_ratio: list[BatchEvidence | RatioQuantity]
    if len(ratio_parts) == 2:
        by_cls = {rp.measure: rp.value for rp in ratio_parts}
        if asked_cls not in by_cls:
            return decline(f"ratio does not include subgroup {asked_cls!r}")
        if any(v <= 0 for v in by_cls.values()):
            return decline("ratio parts must be positive")
        part_sum = evaluate(
            " + ".join(str(rp.value) for rp in ratio_parts),
            {},
            ctx.log,
            source="ratio-parts-sum",
        )
        member_count = evaluate(
            f"{total} * {by_cls[asked_cls]} / {part_sum}",
            {},
            ctx.log,
            source="ratio-subgroup-count",
        )
        used_ratio = ratio_parts
    else:
        ratios = [r for r in ctx.store.by_kind(RatioQuantity) if r.attribute == asked_cls]
        if len(ratios) != 1:
            return decline(f"ratio share requires one ratio specification for {asked_cls!r}")
        used_ratio = ratios
        member_count = evaluate(
            f"{total} * {ratios[0].fraction}",
            {},
            ctx.log,
            source="ratio-subgroup-count",
        )

    if member_count <= 0 or abs(member_count - round(member_count)) > 1e-9:
        return decline("ratio does not divide population into an integer subgroup count")
    per_member = evaluate(f"{pool.value} / {member_count}", {}, ctx.log, source="subgroup-equal-share")
    selected = Selection(pool, (pool, *used_ratio), total_res.sources)
    return selected.project(
        ctx, "subgroup-share", per_member, f"equal {pool.container!r} share per {asked_cls!r}"
    )


@consumer(
    "labeled-group-count",
    applicable=when_any_batch(
        "labeled-group-cohort", "labeled-group-offset", "labeled-group-percent", "labeled-group-rest"
    ),
    batch_kinds=(
        "labeled-group-cohort",
        "labeled-group-offset",
        "labeled-group-percent",
        "labeled-group-rest",
    ),
    fact_kinds=("Relation",),
    applicable_kinds=(
        "labeled-group-cohort", "labeled-group-offset", "labeled-group-percent",
        "labeled-group-rest",
    ),
)
def resolve_labeled_group_count(
    ctx,
    *,
    measure_override: str | None = None,
    group_override: str | None = None,
) -> Answer:
    """Resolve anaphoric 'this <group>' over labeled-group ('class A/B/C') partitions."""
    asked_member = measure_override or ctx.query["measure"]
    asked_group = group_override or ctx.query["group"]
    batches = list(ctx.store.by_kind(BatchEvidence))
    cohorts = [
        b
        for b in batches
        if b.kind == "labeled-group-cohort" and b.measure == asked_member and b.container == asked_group
    ]
    if len(cohorts) != 1:
        return decline(f"labeled-group partition requires one cohort for {asked_member!r} in {asked_group!r}")
    cohort = cohorts[0]
    pcts = [
        b
        for b in batches
        if b.kind == "labeled-group-percent"
        and b.measure == asked_member
        and b.container == asked_group
        and b.attribute
    ]
    offsets = [
        b
        for b in batches
        if b.kind == "labeled-group-offset"
        and b.measure == asked_member
        and b.container == asked_group
        and b.attribute
        and b.site
    ]
    rel_offsets = [
        r
        for r in ctx.store.by_kind(Relation)
        if r.subject == asked_group
        and r.standard == asked_group
        and r.measure == asked_member
        and r.subject_label
        and r.standard_label
        and abs(r.factor - 1.0) < 1e-9
    ]
    rests = [
        b for b in batches if b.kind == "labeled-group-rest" and b.container == asked_group and b.attribute
    ]
    all_group_events = sorted(
        [*pcts, *offsets, *rests],
        key=lambda b: (b.provenance.sentence, b.position),
    )
    if not all_group_events and not rel_offsets:
        return decline("no labeled groups found to resolve demonstrative reference")
    # Strict anaphoric resolution: 'this <group>' binds ONLY to the unique
    # labeled group introduced in the immediately preceding sentence (and only
    # when that sentence mentions exactly one target labeled group).
    sent_labels: list[tuple[int, str]] = [(b.provenance.sentence, b.attribute) for b in all_group_events] + [
        (r.provenance.sentence, r.subject_label) for r in rel_offsets
    ]
    last_sent = max(s for s, _ in sent_labels)
    last_sent_labels = sorted({lbl for s, lbl in sent_labels if s == last_sent})
    if len(last_sent_labels) != 1:
        return decline(f"ambiguous demonstrative antecedent for 'this {asked_group}'")
    target_label = last_sent_labels[0]

    total = cohort.value
    known: dict[str, float] = {}
    for p in pcts:
        if not 0.0 < p.value < 1.0 or p.attribute in known:
            return decline("invalid or duplicate labeled-group percentage")
        known[p.attribute] = evaluate(
            f"{total} * {p.value}", {}, ctx.log, source=f"labeled-group-{p.attribute}-pct"
        )

    unresolved_entries: list[tuple[str, str, float]] = []
    for off in offsets:
        if off.attribute == off.site:
            return decline("labeled group cannot compare against itself")
        if ctx.reg.word_in_category(off.verb, "less_dir"):
            unresolved_entries.append((off.attribute, off.site, -off.value))
        elif ctx.reg.word_in_category(off.verb, "more_dir"):
            unresolved_entries.append((off.attribute, off.site, off.value))
        else:
            return decline(f"unsupported comparative direction {off.verb!r}")
    for rel in rel_offsets:
        if rel.subject_label == rel.standard_label:
            return decline("labeled group cannot compare against itself")
        unresolved_entries.append((rel.subject_label, rel.standard_label, rel.offset))

    progressed = True
    while unresolved_entries and progressed:
        progressed = False
        next_unres = []
        for dst, src, delta in unresolved_entries:
            if src in known and dst not in known:
                expr = f"{known[src]} - {abs(delta)}" if delta < 0 else f"{known[src]} + {delta}"
                val = evaluate(expr, {}, ctx.log, source=f"labeled-group-{dst}-offset")
                if val < 0:
                    return decline(f"labeled group {dst!r} count became negative")
                known[dst] = val
                progressed = True
            else:
                next_unres.append((dst, src, delta))
        unresolved_entries = next_unres
    if unresolved_entries:
        return decline("unresolved comparative offset between labeled groups")

    if len(rests) == 1:
        r = rests[0]
        if r.attribute in known:
            return decline("rest group duplicates an already specified labeled group")
        used_sum = (
            next(iter(known.values()))
            if len(known) == 1
            else evaluate(
                " + ".join(str(v) for v in known.values()), {}, ctx.log, source="labeled-groups-known-sum"
            )
        )
        rest_val = evaluate(f"{total} - {used_sum}", {}, ctx.log, source=f"labeled-group-{r.attribute}-rest")
        if rest_val < 0:
            return decline("labeled groups exceed total cohort count")
        known[r.attribute] = rest_val
    elif len(rests) > 1:
        return decline("multiple rest clauses in labeled-group partition")

    if cohort.content_count and len(known) != int(cohort.content_count):
        return decline("number of resolved labeled groups does not match stated group count")
    if target_label not in known:
        return decline(f"target labeled group {target_label!r} not resolved")

    ctx.log.consumed_batch_keys.update(b.key() for b in (cohort, *all_group_events))
    return Answer("number", known[target_label], f"{asked_member!r} in {asked_group} {target_label}")
