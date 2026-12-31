"""Evidence for quantitative projections. Selection belongs to the consumer."""

from ..numeric import exact_value
from .answer import AnswerProof, ProofStep, SemanticNode


def node(kind, **fields):
    """Keep exact operands beside the ordinary numeric interface."""
    exact = {
        name + "_exact": text
        for name, value in fields.items()
        if (text := exact_value(value)) is not None
    }
    return SemanticNode(kind, tuple(fields.items()) + tuple(exact.items()))


def clause_fields(clause):
    fields = dict(
        clause=clause.kind, role=clause.role, status=clause.status, reader=clause.reader,
        question=clause.sentence, start=clause.start, end=clause.end,
    )
    for name, binding in clause.bindings:
        if refs := binding.get("references"):
            fields["reference_" + name] = ", ".join(refs)
    return fields


def step(rule, *evidence, clause=None, **fields):
    """Anchor a condition to its question without asserting another fact."""
    if clause is not None:
        fields.update(clause_fields(clause))
    return ProofStep(rule, node(rule, **fields), evidence)


def projection(ctx, steps, **scope):
    """Record the actual query and already admitted occurrences in derivation order."""
    query = node(
        "quantitative-projection",
        ask=ctx.ask.id,
        consumer=ctx.query["consumer"],
        question=ctx.question.sentence_index,
        **scope,
    )
    return AnswerProof(query, tuple(steps))
