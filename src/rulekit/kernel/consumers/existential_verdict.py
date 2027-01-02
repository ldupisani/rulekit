"""`existential-verdict` — An existential conclusion, answered by a witness search.

Moved out of `answer.py` UNCHANGED. The only edits are `query`/`reg`/`store`/
`question`/`log`/`_match`/`ask` becoming `ctx.` lookups.

⚠ TIME-SCOPED: this consumer lived BELOW the temporal origo, so it has
always received the time-FILTERED store. It registers `time_scoped=True`
and is dispatched after the origo; without the flag it would silently
answer from unfiltered facts.
"""

from __future__ import annotations

from ..models.logic import predicate_fields, predicate_key, predicate_supports, predicate_text
from . import ConsumerContext, consumer


@consumer("existential-verdict", time_scoped=True,
    batch_kinds=(),
    fact_kinds=("Atom", "Existential", "GroupClaim", "Quantified"),
)
def existential_verdict(ctx: ConsumerContext):
    from ..answer import Answer, AnswerProof, ProofStep, SemanticNode

    # "Is it true that some CLS are [not] PRED?" — ∃-introduction at
    # query time (Stage 4): 'yes' from a stated Existential echo or from
    # a WITNESS entity holding both atoms; 'no' ONLY from a matching
    # NEGATIVE universal (∀¬ soundly refutes ∃); otherwise undetermined —
    # open world, and no existential import from positive universals
    # ("all dogs are animals" proves no dog exists). Full-read as the
    # verdict consumers above.
    from ..model import Atom, Existential, Quantified
    from ..patterns import SKIPPABLE_SENSES

    unread = [
        u.surface
        for u in ctx.question.units
        if u.sense() not in SKIPPABLE_SENSES and u.uid not in ctx.match.consumed
    ]
    if unread:
        return Answer(
            "decline", None,
            f"question states {unread!r} but the existential query never read it",
        )
    cls_p, pred = ctx.query["cls"], predicate_key(ctx.query)
    pol = ctx.query.get("polarity", "true") == "true"
    query_node = SemanticNode(
        "Existential",
        (
            ("cls", cls_p),
            *predicate_fields(pred),
            ("polarity", pol),
        ),
    )
    from .group_evidence import class_group_echo
    group = class_group_echo(ctx, query_node, "existential", cls_p, pred, pol)
    if group is not None:
        return group
    for f in ctx.store.by_kind(Existential):
        if f.cls == cls_p and predicate_supports(f.pred, pred, f.polarity):
            return Answer(
                "verdict", "yes" if f.polarity == pol else "undetermined",
                f"existential {cls_p!r}/{predicate_text(pred)} "
                f"({'+' if f.polarity else '-'}) via {f.provenance.source}",
                AnswerProof(
                    query_node,
                    (
                        ProofStep(
                            "existential-echo",
                            query_node,
                            (f,),
                            "the text states the same existential proposition",
                        ),
                    ) if f.polarity == pol else (),
                ),
            )
    # Phase 0: an indefinite-premise atom never witnesses a definite-
    # description pred (same contract as logic-verdict above)
    from ..patterns import field_definite_common

    q_defcom = field_definite_common(ctx.ask, "pred", ctx.match, ctx.question, ctx.reg)
    in_cls = {
        f.entity: f
        for f in ctx.store.by_kind(Atom)
        if f.pred == cls_p and f.polarity
    }
    for f in ctx.store.by_kind(Atom):
        if q_defcom and f.indef_obj:
            continue
        if f.entity in in_cls and predicate_supports(f.pred, pred, f.polarity) and f.polarity == pol:
            return Answer(
                "verdict", "yes",
                f"witness {f.entity!r}: {cls_p!r} and "
                f"{'not ' if not pol else ''}{predicate_text(pred)}",
                AnswerProof(
                    query_node,
                    (
                        ProofStep(
                            "existential-introduction",
                            query_node,
                            (in_cls[f.entity], f),
                            f"{f.entity!r} satisfies both required properties",
                        ),
                    ),
                ),
            )
    if pol:
        for f in ctx.store.by_kind(Quantified):
            if f.cls == cls_p and predicate_supports(f.pred, pred, f.polarity) and f.polarity is False:
                return Answer(
                    "verdict", "no",
                    f"negative universal {cls_p!r}/{predicate_text(pred)} refutes the "
                    f"existential via {f.provenance.source}",
                    AnswerProof(
                        query_node,
                        (
                            ProofStep(
                                "negative-universal-refutation",
                                SemanticNode(
                                    "Verdict",
                                    (
                                        ("value", "no"),
                                        ("query_kind", "Existential"),
                                    ),
                                ),
                                (f,),
                                "a universal denial excludes every possible witness",
                            ),
                        ),
                    ),
                )
    return Answer(
        "verdict",
        "undetermined",
        "no witness and no refuting universal",
        AnswerProof(query_node),
    )
