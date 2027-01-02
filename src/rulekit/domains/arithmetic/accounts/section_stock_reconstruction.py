"""Recover a partitioned opening stock from observed lists and complementary fractions."""

from ....kernel.answer import Answer
from ....kernel.composition_evidence import closed_evidence, finish_batch_answer
from ....kernel.consumers import consumer
from ....kernel.evaluate import evaluate
from ....kernel.model import BatchEvidence
from ....kernel.reference_identity import constrains, reference_from_unit


@consumer("section-stock-reconstruction", account_descriptions=True,
    batch_kinds=("section-observed", "section-remainder", "section-removed-fraction"),
    fact_kinds=(),
    supporting_kinds=("section-stock-context",),
)
def consume(ctx):
    rows = list(ctx.store.by_kind(BatchEvidence))
    contexts = [r for r in rows if r.kind == "section-stock-context"]
    known = [r for r in rows if r.kind == "section-observed"]
    removed = [r for r in rows if r.kind == "section-removed-fraction"]
    rest = [r for r in rows if r.kind == "section-remainder"]

    def fail(s):
        return Answer("decline", None, s)

    if (
        len(contexts) > 1
        or not known
        or len(removed) != 1
        or not rest
        or len(rows) != len(contexts) + len(known) + 1 + len(rest)
    ):
        return fail(
            "one stock, disjoint observed section and exhaustive complementary section are required"
        )
    removed = removed[0]
    actor, holder, item = known[0].entity_ref, removed.container_ref, removed.measure
    if contexts:
        context = contexts[0]
        if (context.entity_ref != actor or context.measure != item
                or (context.container and context.container_ref != holder)):
            return fail("the stated opening stock must agree with the section observations")
    asked = reference_from_unit(ctx.match.slots["holder"])
    if asked.owner or asked.label or set(asked.qualifiers) - {item}:
        return fail("the requested container has an unstated identity or restriction")
    if (
        not constrains(ctx.query_reference(), actor)
        or not constrains(
            ctx.query_reference("other") or ctx.query_reference(), actor
        )
        or removed.container != ctx.query["holder"]
        or item != ctx.query["measure"]
        or any(
            (r.entity_ref != actor and not (r is removed and not r.entity))
            or r.container_ref != holder
            for r in [*known, removed, *rest]
        )
        or len({r.attribute for r in known}) != 1
        or any(r.attribute != removed.attribute for r in rest)
        or removed.acquisition != item
        and not ctx.reg.category_term_contains(item, removed.acquisition)
        or known[0].attribute == removed.attribute
        or not 0 <= removed.value < 1
        or any(
            r.measure != item
            and not ctx.reg.category_term_contains(item, r.measure)
            for r in [*known, *rest]
        )
    ):
        return fail(
            "the lists must cover the same stock in distinct sections and the remainder must identify the fraction’s section"
        )
    if any(not float(r.value).is_integer() or r.value < 0 for r in [*known, *rest]):
        return fail("stock components require whole nonnegative counts")
    if any(r.provenance.assumption for r in rows):
        return fail("stock reconstruction requires observed evidence")
    for group in (known, rest):
        identities = [(r.measure, r.acquisition_ref) for r in group]
        if len(set(identities)) != len(identities):
            return fail("a component list repeats an item identity")
    operands = [
        (removed, [removed.value]),
        *((r, [r.value]) for r in [*known, *rest]),
    ]
    if not closed_evidence(ctx, rows, operands):
        return fail("every stock component and condition must be explained")
    value = evaluate(
        "known + remaining / (1 - fraction)",
        dict(
            known=sum(r.value for r in known),
            remaining=sum(r.value for r in rest),
            fraction=removed.value,
        ),
        ctx.log,
        source="section-stock-reconstruction",
    )
    if not float(value).is_integer():
        return fail("the fraction does not determine a whole opening stock")
    return finish_batch_answer(
        ctx,
        rows,
        value,
        "sum the observed section and the other section reconstructed from its exhaustive remainder",
    )
