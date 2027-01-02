"""Query-local evidence. None means inapplicable, a blocked selection is final."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Generic, TypeVar

from .answer import Answer, AnswerAssumption, AnswerProof, ProofStep, SemanticNode
from .composition_evidence import finish_batch_answer
from .model import Fact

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
