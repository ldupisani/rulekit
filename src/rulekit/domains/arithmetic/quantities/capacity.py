"""Resolve container contents, fit, capacity and heterogeneous fleet totals."""

from __future__ import annotations

from dataclasses import dataclass

from ....kernel.answer import Answer
from ....kernel.composition_evidence import closed_evidence
from ....kernel.consumers import consumer, when_any_batch
from ....kernel.evaluate import evaluate
from ....kernel.evidence_selection import Selection, decline, singular_form, stated
from ....kernel.model import BatchEvidence, Quantity


@dataclass(frozen=True)
class ContainerLot:
    base: BatchEvidence
    additions: tuple[BatchEvidence, ...]

    def count(self, ctx):
        return evaluate(
            " + ".join(str(b.value) for b in (self.base, *self.additions)),
            {},
            ctx.log,
            source="container-total-count",
        )


def select_container_lot(ctx, container, content=None, *, buyer=None) -> Selection[ContainerLot] | None:
    """Select the purchased group before choosing a count, maximum or fill goal."""
    rows = tuple(
        r
        for r in ctx.store.by_kind(BatchEvidence)
        if r.kind in {"container-capacity-lot", "container-additional-lot"}
    )
    if not rows:
        return None
    bases = [r for r in rows if r.kind == "container-capacity-lot"]
    if len(bases) != 1:
        return Selection.blocked("a purchased group needs one capacity-rated lot")
    (base,) = bases
    adds = tuple(r for r in rows if r is not base)
    if (
        (buyer and buyer != base.entity)
        or (content and content != base.measure)
        or not base.entity_ref
        or not base.entity_ref.resolved
        or base.per_member <= 0
        or not float(base.per_member).is_integer()
        or any(
            r.entity != base.entity
            or r.container != container
            or r.provenance.assumption
            or r.value <= 0
            or not float(r.value).is_integer()
            for r in rows
        )
    ):
        return Selection.blocked("the container, buyer, count and content must identify one lot")
    if any(add.provenance.sentence <= base.provenance.sentence for add in adds):
        return Selection.blocked("an additional purchase needs an earlier container lot")
    operands = [(base, [base.value, base.per_member]), *((r, [r.value]) for r in adds)]
    if not closed_evidence(ctx, rows, operands):
        return Selection.blocked("the purchased lot must explain every quantity and condition")
    return Selection(ContainerLot(base, adds), (base,), adds)


def capacity_answer(ctx, selection, *, each=False):
    lot = selection.value
    if lot is None:
        return selection.decline()
    # A count needs only the same container kind. Sharing the maximum also
    # requires explicit equivalence with the rated containers.
    if any(
        not any(
            ctx.reg.word_in_category(t, "equal_partition_descriptor") for t in (add.attribute or "").split()
        )
        for add in lot.additions
    ):
        return decline("additional containers are not stated to be identical; capacity is unknown")
    if each:
        ctx.log.consumed_batch_keys.update(r.key() for r in selection.sources + selection.supporting)
        return stated(
            ctx,
            lot.base,
            lot.base.per_member,
            "container-capacity",
            unit=lot.base.measure,
            supporting=selection.supporting,
        )
    count = lot.count(ctx)
    value = evaluate(
        "count * capacity",
        {"count": count, "capacity": lot.base.per_member},
        ctx.log,
        source="container-fill-total",
    )
    return selection.project(
        ctx, "lot-capacity", value, "Container count times capacity per container", unit=lot.base.measure
    )


@consumer("container-fill-requirement",
    batch_kinds=(
        "container-additional-lot", "container-capacity-lot",
    ),
    fact_kinds=(),
)
def resolve_container_fill_requirement(ctx) -> Answer:
    """Compute total items needed to fill initial + identical additional containers."""
    goal = ctx.local("fill-target", "goal")
    if goal is None:
        return decline("fill requirement ask needs an explicit target container goal")
    entity = ctx.query["entity"]
    asked_item = singular_form(ctx.reg, ctx.query["item"])
    asked_cont = singular_form(ctx.reg, str(goal.get("container_noun", "")))

    lot = select_container_lot(ctx, asked_cont, asked_item, buyer=entity)
    if lot is None:
        return decline("a fill requirement needs a capacity-rated lot")
    return capacity_answer(ctx, lot)


@dataclass(frozen=True)
class CapacityPair:
    ratio: BatchEvidence
    state: BatchEvidence


def select_capacity_pair(ctx) -> Selection[CapacityPair]:
    src_owner = ctx.query["source_owner"]
    dst_owner = ctx.query["dest_owner"]
    item = singular_form(ctx.reg, ctx.query["item"])
    cont = singular_form(ctx.reg, ctx.query["container"])

    batches = list(ctx.store.by_kind(BatchEvidence))
    rels = [
        b
        for b in batches
        if b.kind == "relative-full-capacity"
        and b.container == cont
        and b.entity == dst_owner
        and b.site == src_owner
    ]
    caps = [
        b
        for b in batches
        if b.kind == "capacity-and-free-space"
        and b.container == cont
        and b.entity == src_owner
        and b.measure == item
    ]
    if len(rels) != 1 or len(caps) != 1:
        return Selection.blocked(
            "capacity fit ratio requires one relative full-capacity ratio and one full/free-space state"
        )
    pair = CapacityPair(rels[0], caps[0])
    return Selection(pair, (pair.state, pair.ratio))


@consumer("capacity-fit-multiple", batch_kinds=("capacity-and-free-space", "relative-full-capacity"),
    fact_kinds=(),
)
def resolve_capacity_fit_multiple(ctx) -> Answer:
    """How many times current contents of container B fit into full container A."""
    selected = select_capacity_pair(ctx)
    if selected.failure:
        return selected.decline()
    rel, cap = selected.value.ratio, selected.value.state
    src_owner, dst_owner, item, cont = cap.entity, rel.entity, cap.measure, cap.container

    current_amt = evaluate(f"{cap.value} - {cap.per_member}", {}, ctx.log, source="capacity-current-amount")
    if current_amt <= 0:
        return decline("current contents must be strictly positive to compute fit multiple")
    dest_full = evaluate(f"{cap.value} * {rel.value}", {}, ctx.log, source="capacity-dest-full")
    ratio = evaluate(f"{dest_full} / {current_amt}", {}, ctx.log, source="capacity-fit-multiple")

    return selected.project(
        ctx, "capacity-fit", ratio, f"times {src_owner}'s {item}s fit into {dst_owner}'s {cont}"
    )


@consumer(
    "partitioned-container-total",
    applicable=when_any_batch("container-tier-count", "container-tier-fraction", "container-tier-rest"),
    batch_kinds=("container-tier-count", "container-tier-fraction", "container-tier-rest"),
    fact_kinds=("Quantity",),
    applicable_kinds=("container-tier-count", "container-tier-fraction", "container-tier-rest"),
)
def resolve_partitioned_container_total(ctx) -> Answer:
    """Partitioned container tiers (fraction + count + rest) × per-container items."""
    asked_item = singular_form(ctx.reg, ctx.query["measure"])
    batches = list(ctx.store.by_kind(BatchEvidence))
    fracs = [b for b in batches if b.kind == "container-tier-fraction" and b.measure == asked_item]
    cnts = [b for b in batches if b.kind == "container-tier-count" and b.measure == asked_item]
    rests = [b for b in batches if b.kind == "container-tier-rest" and b.measure == asked_item]
    if not any((fracs, cnts, rests)):
        return decline("no partitioned container tiers found")
    containers = sorted({b.container for b in fracs if b.container})
    if len(containers) != 1:
        return decline("partitioned container tiers require one named container kind")
    cont_kind = containers[0]
    asked_place = ctx.query.get("place")
    cont_qs = [
        q
        for q in ctx.store.by_kind(Quantity)
        if q.measure == cont_kind
        and ctx.reg.word_in_category(q.verb, "state")
        and q.value > 0
        and (not asked_place or q.entity == asked_place)
    ]
    if len(cont_qs) != 1:
        return decline(f"partitioned container tiers require one total count for {cont_kind!r}")
    total_containers = cont_qs[0].value

    used_containers = 0.0
    item_terms: list[float] = []
    for f in fracs:
        if not 0.0 < f.value < 1.0:
            return decline("container tier fraction must lie strictly between 0 and 1")
        n = evaluate(f"{total_containers} * {f.value}", {}, ctx.log, source="container-tier-frac-count")
        used_containers = (
            evaluate(f"{used_containers} + {n}", {}, ctx.log, source="container-tier-used")
            if used_containers
            else n
        )
        item_terms.append(evaluate(f"{n} * {f.per_member}", {}, ctx.log, source="container-tier-frac-items"))
    for c in cnts:
        n = evaluate(str(c.value), {}, ctx.log, source="container-tier-count")
        used_containers = (
            evaluate(f"{used_containers} + {n}", {}, ctx.log, source="container-tier-used")
            if used_containers
            else n
        )
        item_terms.append(evaluate(f"{n} * {c.per_member}", {}, ctx.log, source="container-tier-count-items"))

    if used_containers > total_containers + 1e-9:
        return decline("container tier counts exceed total containers")

    if len(rests) == 1:
        rem = evaluate(
            f"{total_containers} - {used_containers}", {}, ctx.log, source="container-tier-rest-count"
        )
        if rem < -1e-9:
            return decline("negative remaining containers in tier partition")
        item_terms.append(
            evaluate(f"{rem} * {rests[0].per_member}", {}, ctx.log, source="container-tier-rest-items")
        )
    elif len(rests) > 1:
        return decline("multiple rest clauses in container tier partition")
    elif abs(used_containers - total_containers) > 1e-9:
        return decline("container tiers do not account for all containers")

    grand = (
        item_terms[0]
        if len(item_terms) == 1
        else evaluate(
            " + ".join(str(t) for t in item_terms), {}, ctx.log, source="partitioned-containers-total"
        )
    )
    ctx.log.consumed_batch_keys.update(b.key() for b in (*fracs, *cnts, *rests))
    return Answer("number", grand, f"total {asked_item!r} across partitioned {cont_kind!r} tiers")


@consumer("superclass-container-fleet-total", batch_kinds=("container-fleet-contents",), fact_kinds=())
def resolve_superclass_container_fleet_total(ctx) -> Answer:
    """Sum heterogeneous container fleets verified under a declared superclass."""
    super_cls = ctx.query["super_class"]
    c1 = singular_form(ctx.reg, ctx.query["c1"])
    c2 = singular_form(ctx.reg, ctx.query["c2"])
    fleets = [b for b in ctx.store.by_kind(BatchEvidence) if b.kind == "container-fleet-contents"]
    f1 = [b for b in fleets if b.container == c1]
    f2 = [b for b in fleets if b.container == c2]
    if len(f1) != 1 or len(f2) != 1:
        return decline(f"superclass fleet total requires one fleet statement each for {c1!r} and {c2!r}")
    used = [f1[0], f2[0]]
    for f in used:
        if not ctx.reg.word_in_category(f.measure, super_cls):
            return decline(f"{f.measure!r} is not a declared subtype of {super_cls!r}")
    t1 = evaluate(f"{f1[0].value} * {f1[0].per_member}", {}, ctx.log, source=f"fleet-{c1}-items")
    t2 = evaluate(f"{f2[0].value} * {f2[0].per_member}", {}, ctx.log, source=f"fleet-{c2}-items")
    total = evaluate(f"{t1} + {t2}", {}, ctx.log, source="superclass-fleet-total")
    ctx.log.consumed_batch_keys.update(b.key() for b in used)
    return Answer("number", total, f"total {super_cls!r} across {c1!r}s and {c2!r}s")
