"""Resolve cross-item affine inventory comparisons within one explicit source."""

from collections import Counter, defaultdict
from math import isfinite

from ....kernel.answer import Answer, AnswerAssumption
from ....kernel.composition_evidence import closed_evidence, finish_batch_answer
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.model import BatchEvidence, Quantity
from ....kernel.numeric_evidence import audit_numeric_mentions
from ....kernel.reference_identity import ReferenceIdentity
from ....kernel.resource_equations import resource_residual
from ....kernel.source_coverage import quantity_ledger_source_units, uncovered_units


@consumer(
    "relative-item-total",
    applicable=lambda s: any(
        r.kind in {"item-relation", "relative-balance-receipt"} for r in s.by_kind(BatchEvidence)
    ),
    batch_kinds=("item-amount", "item-relation", "partitive-stock-loss", "relative-balance-receipt"),
    fact_kinds=("Quantity",),
    applicable_kinds=("item-relation", "relative-balance-receipt"),
)
def consume(ctx):
    if ctx.query.get("mode") == "replenished":
        return _replenished_inventory(ctx)
    def decline(reason):
        return Answer("decline", None, reason)

    rows = list(ctx.store.by_kind(BatchEvidence))
    known = [r for r in rows if r.kind == "item-amount"]
    pending = [r for r in rows if r.kind == "item-relation"]
    who = ctx.query_reference() or ReferenceIdentity(ctx.query["entity"])
    if any(
        ctx.query.get(key)
        for key in ("time", "measure_qualifier", "measure_owner", "place", "unit")
    ):
        return decline(
            "the relative inventory does not establish the requested additional scope"
        )
    quantities = list(ctx.store.by_kind(Quantity))
    if (
        not (known or quantities)
        or not pending
        or len(rows) != len(known) + len(pending)
        or len(rows) + len(quantities) != len(ctx.store.facts)
        or ctx.store.collisions
        or ctx.store.quarantined
        or any(
            r.entity_ref != who
            or r.verb != ctx.query["verb"]
            or r.provenance.assumption
            for r in [*rows, *quantities]
        )
    ):
        return decline(
            "one complete, actual item inventory with resolved comparisons is required"
        )
    expected = defaultdict(Counter)
    amounts = {}
    covered = defaultdict(set)
    for reading in ctx.premises:
        local = [q for q in quantities if q.provenance.sentence == reading.sentence_index]
        if not local:
            continue
        footprint = quantity_ledger_source_units(reading, local, ctx.reg)
        if not footprint or any(
            q.time or q.owner or q.label or q.qualifier or q.measure_qualifier
            or q.content_ref or not ctx.reg.word_in_category(q.measure, "inventory_item")
            for q in local
        ):
            return decline("absolute item counts must be plain counts for this source and activity")
        covered[reading.sentence_index].update(footprint)
    for row in [*known, *quantities]:
        if row.measure in amounts:
            return decline("an item has competing absolute counts")
        amounts[row.measure] = row.value
        expected[row.provenance.sentence][row.value] += 1
    standards = {}
    assumptions = []
    for row in pending:
        # A mixed comparison construction needs its own stated basis in
        # this list. A similarly named item elsewhere cannot supply it.
        if row.marker and ctx.reg.word_in_category(row.marker, "relational_marker"):
            if not any(
                base.provenance.sentence == row.provenance.sentence
                and base.position < row.position
                and base.measure == row.container
                for base in rows
            ):
                return decline("the comparison standard must occur earlier in the same inventory")
            assumptions.append(
                AnswerAssumption(
                    "local-multiplier-standard",
                    f"Read the mixed comparison as a multiplier of the earlier {row.container} count.",
                    (row.provenance.sentence,),
                )
            )
        if row.members or row.container:
            standards[row] = row.members or (row.container,)
            continue
        candidates = [
            base.measure for base in [*known, *quantities]
            if base.provenance.sentence < row.provenance.sentence
        ]
        if len(candidates) != 1:
            return decline("the unstated comparison standard needs one prior absolute item count")
        standards[row] = tuple(candidates)
    while pending:
        ready = [r for r in pending if set(standards[r]) <= amounts.keys()]
        if not ready:
            return decline(
                "the item comparisons contain a cycle or an unknown standard"
            )
        for row in ready:
            against = standards[row]
            if row.measure in amounts or len(set(against)) != len(against):
                return decline("an item has competing comparison counts")
            base = resource_residual(
                [amounts[item] for item in against], [], ctx.log, source="combined-inventory-standard",
            ) if row.members else amounts[against[0]]
            amounts[row.measure] = evaluate(
                "base * factor + delta * sign",
                {
                    "base": base,
                    "factor": row.fraction,
                    "delta": row.value,
                    "sign": row.sign,
                },
                ctx.log,
                source="relative-item-count",
            )
            expected[row.provenance.sentence][
                row.value if row.sign else row.fraction
            ] += 1
            pending.remove(row)
    if (
        any(
            not isfinite(v) or v < 0 or not float(v).is_integer()
            for v in amounts.values()
        )
        or any(uncovered_units(reading, covered[reading.sentence_index]) for reading in ctx.premises)
        or uncovered_units(ctx.question, ctx.match.consumed)
        or audit_numeric_mentions(
            (*ctx.premises, ctx.question),
            expected,
            missing="missing",
            duplicate="duplicate",
        )
    ):
        return decline(
            "all item counts and comparison scopes must be read and nonnegative whole numbers"
        )
    if any(
        left != right and ctx.reg.category_term_contains(left, right)
        for left in amounts
        for right in amounts
    ):
        return decline(
            "overlapping item classes cannot be added as independent inventory components"
        )
    requested = ctx.query["measure"]
    if requested in amounts:
        selected = [amounts[requested]]
    else:
        if any(
            not ctx.reg.category_term_contains(requested, item)
            and not ctx.reg.category_terms_disjoint(requested, item)
            for item in amounts
        ):
            return decline(
                "an item outside the requested class needs an explicit disjoint classification"
            )
        selected = [
            value
            for item, value in amounts.items()
            if ctx.reg.category_term_contains(requested, item)
        ]
    if not selected:
        return decline("no counted item belongs to the requested class")
    value = evaluate(
        " + ".join(map(str, selected)),
        {},
        ctx.log,
        source="relative-inventory-class-total",
    )
    ctx.log.consumed_batch_keys.update(r.key() for r in rows)
    return Answer(
        "number",
        value,
        "sum resolved item quantities belonging to the requested category",
        assumptions=tuple(assumptions),
    )


def _replenished_inventory(ctx):
    def decline(reason):
        return Answer("decline", None, reason)

    rows = list(ctx.store.by_kind(BatchEvidence))
    quantities = list(ctx.store.by_kind(Quantity))
    losses = [r for r in rows if r.kind == "partitive-stock-loss"]
    receipts = [r for r in rows if r.kind == "relative-balance-receipt"]
    if len(rows) != 2 or len(losses) != 1 or len(receipts) != 1 or len(quantities) != 1:
        return decline("a balance-relative receipt needs one opening, identified loss and receipt")
    opening, loss, receipt = quantities[0], losses[0], receipts[0]
    actor = ctx.query_reference()
    if (actor is None or not actor.resolved or any(r.entity_ref != actor or r.provenance.assumption
                                                    for r in [opening, *rows])
            or opening.measure != ctx.query["measure"] or opening.measure_qualifier or not opening.is_state
            or receipt.marker != loss.verb or receipt.container_ref == actor
            or not opening.provenance.sentence < loss.provenance.sentence < receipt.provenance.sentence
            or not float(opening.value).is_integer()):
        return decline("the opening, loss and receipt must belong to the same ordered stock")
    source = next(r for r in ctx.premises if r.sentence_index == opening.provenance.sentence)
    covered = {source.sentence_index: quantity_ledger_source_units(source, [opening], ctx.reg)}
    loss_mentions = [loss.value, 1] if loss.marker else [loss.value]
    operands = [(opening, [opening.value]), (loss, loss_mentions), (receipt, [receipt.value])]
    if not closed_evidence(ctx, [opening, *rows], operands, covered=covered):
        return decline("all stated stock changes must be read")
    lost = evaluate("base * fraction", dict(base=opening.value, fraction=loss.value),
                    ctx.log, source="stock-fraction-lost")
    remaining = resource_residual([opening.value], [lost], ctx.log, source="stock-after-loss")
    received = evaluate("balance * factor", dict(balance=remaining, factor=receipt.value),
                        ctx.log, source="relative-stock-receipt")
    if any(not float(v).is_integer() or not isfinite(v) for v in (lost, received)):
        return decline("a counted stock requires whole losses and receipts")
    return finish_batch_answer(ctx, rows, resource_residual(
        [remaining, received], [], ctx.log, source="replenished-stock",
    ), "apply the loss, then add the amount received using the resulting balance")
