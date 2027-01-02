"""Exact, explicitly attested class characteristics under the query perspective."""
from __future__ import annotations

from ..models.logic import Atom, Generic, predicate_fields, predicate_key
from . import ConsumerContext, consumer


@consumer("generic-verdict", time_scoped=True, batch_kinds=(), fact_kinds=("Atom", "Generic"))
def generic_verdict(ctx: ConsumerContext):
    from ..answer import Answer, AnswerProof, ProofStep, SemanticNode
    from ..patterns import SKIPPABLE_SENSES

    unread = [u.surface for u in ctx.question.units if u.sense() not in SKIPPABLE_SENSES
              and u.uid not in ctx.match.consumed]
    if unread:
        return Answer("decline", None, f"question states {unread!r} but the generic query never read it")

    fields = ctx.query
    cls, kind = fields["cls"], fields["predicate_kind"]
    pred, operator = predicate_key(fields), fields["genericity"]
    inner = fields.get("predicate_polarity", "true") == "true"
    outer = fields.get("polarity", "true") == "true"
    query = SemanticNode("Generic", (
        ("cls", cls), ("predicate_kind", kind), *predicate_fields(pred),
        ("genericity", operator), ("predicate_polarity", inner), ("polarity", outer),
        ("evidence_temporal_perspective", fields["evidence_temporal_perspective"]),
    ))
    # Only a direct statement about this same class and property is evidence.
    # In particular, no witness search, universal instantiation or reductio.
    for fact in ctx.store.by_kind(Generic):
        if fact.proposition() != (cls, kind, pred, operator, inner):
            continue
        value = "yes" if outer == fact.polarity else "no"
        reason = "the text affirms this class tendency" if fact.polarity else "the text denies this class tendency"
        step = ProofStep("generic-evidence", SemanticNode("Verdict", (("value", value),)),
                         (fact,), reason)
        steps = [step]
        # An exception explains compatibility. It is never support for the
        # characteristic or grounds to reverse the class verdict.
        if fact.polarity:
            stated = [a for a in ctx.store.by_kind(Atom)
                      if a.provenance.sentence >= 0 and not a.provenance.assumption]
            members = {a.entity: a for a in stated if a.pred == cls and a.polarity}
            for a in stated:
                if a.entity in members and a.pred == pred and a.polarity != inner:
                    steps.append(ProofStep(
                        "compatible-exception", SemanticNode("Exception", (("entity", a.entity),)),
                        (members[a.entity], a), "This individual exception leaves the class tendency intact.",
                    ))
        return Answer("verdict", value, reason, AnswerProof(query, tuple(steps)))
    return Answer("verdict", "undetermined", "no matching class tendency was stated", AnswerProof(query))
