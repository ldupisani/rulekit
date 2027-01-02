"""Query-local evidence. None means inapplicable, a blocked selection is final."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Generic, TypeVar

from .answer import Answer, AnswerAssumption, AnswerProof, ProofStep, SemanticNode
from .composition_evidence import finish_batch_answer
from .model import BatchEvidence, Fact
from . import deixis
from .evaluate import evaluate
from .source_coverage import uncovered_units

T = TypeVar("T")


@dataclass(frozen=True)
class Selection(Generic[T]):
    """Keep occurrences, including equal-valued ones, until the projection is known."""

    value: T | None
    sources: tuple[Fact, ...]
    supporting: tuple[Fact, ...] = ()
    failure: str = ""

    def __post_init__(self):
        if self.failure:
            if self.value is not None or self.sources or self.supporting:
                raise ValueError("a blocked selection cannot credit evidence")
        elif self.value is None or not self.sources:
            raise ValueError("a successful selection requires a value and its source")

    @classmethod
    def blocked(cls, reason: str) -> Selection[T]:
        return cls(None, (), failure=reason)

    def decline(self) -> Answer:
        return Answer("decline", None, self.failure)

    def project(self, ctx, role: str, value: float, detail: str, *, unit: str = "",
                assumptions: tuple[AnswerAssumption, ...] = (), steps: tuple[ProofStep, ...] = ()) -> Answer:
        """Credit only evidence in the validated derivation, never the candidate pool."""
        if self.failure:
            return self.decline()
        facts = self.sources + self.supporting
        result = SemanticNode(role, (("value", value), ("unit", unit)))
        proof = AnswerProof(SemanticNode("projection", (("role", role),)), (
            *steps, ProofStep("inference/" + role, result, facts, detail),
        ))
        return finish_batch_answer(ctx, facts, value, detail, proof=proof, assumptions=assumptions)


def decline(reason):
    return Answer("decline", None, reason)


def unscoped(ctx):
    """Extra question material might name a competing time, place or condition."""
    return (not ctx.match or not ctx.question or ctx.store.collisions or ctx.store.quarantined
            or any(p.assumption for p in ctx.premises)
            or any(f.provenance.assumption for f in ctx.store.facts)
            or uncovered_units(ctx.question, ctx.match.consumed))


def select(ctx, candidates, role):
    """Keep repeated occurrences distinct even when their values are equal."""
    bound = deixis.resolve(
        [deixis.Referent(deixis.DISCOURSE, row.key(), payload=row,
                         sentence=row.provenance.sentence) for row in candidates],
        deixis.Origo(sentence=ctx.question.sentence_index), deixis.constant,
        dimension=deixis.DISCOURSE, journal=ctx.log.journal, source="ask/" + role,
    )
    return bound.payload if bound else None


def stated(ctx, row, value, role, *, unit="", factor=1, supporting=()):
    detail = f"Explicit {role} in sentence {row.provenance.sentence + 1}"
    kind = "text" if isinstance(value, str) else "number"
    if kind == "number":
        if factor == 1:
            value = evaluate("value", {"value": value}, ctx.log, source=role)
        else:
            value = evaluate("value * factor", {"value": value, "factor": factor}, ctx.log, source=role)
    result = SemanticNode("stated-value", (("value", value), ("unit", unit)))
    proof = AnswerProof(SemanticNode("stated", (("role", role),)), (
        ProofStep("inference/stated-value", result, (row, *supporting), detail),
    ))
    return Answer(kind, value, detail, proof)


def singular_form(reg, word: str) -> str:
    return reg.plural_to_singular.get(word, word)


def is_personal_pronoun(reg, word: str) -> bool:
    return bool(word) and (
        reg.word_in_category(word, "clause_subject_personal_pronoun")
        or reg.word_in_category(word, "singular_animate_object_pronoun")
    )


def matching_participant(batches: list[BatchEvidence], ask_entity: str, reg) -> list[BatchEvidence]:
    """Filter BatchEvidence to ask_entity, allowing an unresolved personal pronoun
    only when at most one distinct named entity appears across these batches."""
    named = {b.entity for b in batches if b.entity and not is_personal_pronoun(reg, b.entity)}
    if ask_entity and not is_personal_pronoun(reg, ask_entity):
        named.add(ask_entity)
    if len(named) > 1:
        # Multiple distinct named actors: require strict exact entity match.
        return [b for b in batches if b.entity == ask_entity]
    return [
        b for b in batches
        if b.entity == ask_entity
        or is_personal_pronoun(reg, b.entity)
        or is_personal_pronoun(reg, ask_entity)
    ]


def choose_reference(ctx, candidates):
    """Multiple observations of the same answer are supporting evidence, not a tie."""
    field = ctx.query["field"]
    dim = {"actor": deixis.PERSON, "time": deixis.TIME, "place": deixis.PLACE,
           "period": deixis.DISCOURSE, "text": deixis.DISCOURSE}[field]
    pool = defaultdict(list)
    for key, evidence in candidates:
        if key:
            pool[key].extend(evidence)
    if ctx.query.get("candidates"):
        rows = [{"entity": name, "status": "supported" if name in pool else "unknown"}
                for name in ctx.query["candidates"]]
        query = SemanticNode("event-witnesses", (("verb", ctx.query["verb"]),))
        steps = tuple(ProofStep("observed-event", SemanticNode("witness", (("actor", actor),)),
                                tuple(evidence)) for actor, evidence in pool.items())
        return Answer("witnesses", rows, "only direct observations establish the requested event",
                      AnswerProof(query, steps)) if steps else decline("no matching observed event")
    refs = [deixis.Referent(dim, k, sentence=facts[0].provenance.sentence)
            for k, facts in pool.items()]
    winner = deixis.resolve(refs, deixis.Origo(sentence=ctx.question.sentence_index),
                            deixis.constant, dimension=dim, journal=ctx.log.journal,
                            source="ask/event-reference")
    if not winner:
        return decline("the question needs one uniquely supported event reference")
    query = SemanticNode("event-reference", (("field", field),))
    conclusion = SemanticNode("reference", ((field, winner.key),))
    support = tuple(pool[winner.key])
    step = ProofStep("select-event-reference", conclusion, support)
    return Answer("text", winner.key, "select the requested reference from the matching event",
                  proof=AnswerProof(query, (step,)))
