"""Authoring contracts for premise-to-question coverage.

The runtime never consults these examples. Each case goes through the normal
reader, unrestricted ask competition and commitment guards.
"""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from ruamel.yaml import YAML

from ..data.project import Project
from ..data.schemas import StrictModel

Role = Literal["direct", "relation", "frame", "dependent", "guard"]
Expected = str | float | list[dict[str, str | float]]


class Variation(StrictModel):
    """Override a complete clause, preserving the other side of the pair."""

    premise: str | None = Field(default=None, min_length=1)
    question: str | None = Field(default=None, min_length=1)
    expect: Expected | None

    @model_validator(mode="after")
    def _changed(self):
        if not (self.premise or self.question):
            raise ValueError("a variation must change the premise or question")
        return self


class Target(StrictModel):
    ask: str
    premise: str = Field(min_length=1)
    question: str = Field(min_length=1)
    expect: Expected
    evidence: Literal["match", "fact", "proof"] = "fact"
    # A classified target also has to survive an attribution check. Ordinary
    # examples include frames, which can match without emitting their own fact.
    verification: Literal["example", "recall", "projection"] = "example"
    # The named producer takes over when the premise reader is removed.
    # This characterises an overlap, never an exclusive attribution.
    shared_source: str | None = Field(default=None, min_length=1)
    assumptions: list[str] = Field(default_factory=list)
    variations: list[Variation] = Field(default_factory=list)

    def examples(self) -> Iterator[tuple[str, Expected | None]]:
        yield f"{self.premise} {self.question}", self.expect
        for v in self.variations:
            yield f"{v.premise or self.premise} {v.question or self.question}", v.expect


class CalculationTarget(StrictModel):
    """Generate paired readings from the same explicitly named values."""

    statement: str
    question: str
    reuse: str
    bindings: list[dict[str, str]] = Field(min_length=2)

    def examples(self):
        for bindings in self.bindings:
            yield tuple(text.format_map(bindings) for text in (self.statement, self.question, self.reuse))


class AskCoverage(StrictModel):
    format: Literal["rulekit/ask-coverage@1"]
    targets: dict[Role, dict[str, list[Target]]]
    unverified: dict[Role, list[str]]
    calculations: dict[str, CalculationTarget] = Field(default_factory=dict)

    def validate_inventory(self, project: Project) -> None:
        """A new, deleted, duplicated or renamed rule requires an explicit review."""
        grammar = project.registry.notation
        if set(self.calculations) != (set(grammar.readers) if grammar else set()):
            raise ValueError("each calculation family needs a paired generation target")
        declared = set()
        asks = {a.id for a in project.registry.asks}
        for role, rules in self.targets.items():
            for rule, targets in rules.items():
                if rule in declared or not targets or role == "guard":
                    raise ValueError(f"{rule}: invalid or duplicated positive target")
                declared.add(rule)
                for target in targets:
                    if target.ask not in asks:
                        raise ValueError(f"{rule}: unknown ask {target.ask}")
                    if target.verification != "example" and target.evidence == "match":
                        raise ValueError(f"{rule}: verified targets require a source fact")
                    if target.assumptions and target.verification != "projection":
                        raise ValueError(f"{rule}: only projections can rely on answer assumptions")
                    if target.shared_source and (
                        target.shared_source == rule or target.verification != "example"
                        or target.evidence == "match"
                    ):
                        raise ValueError(f"{rule}: shared evidence requires a distinct source and an example fact")
                    if role == "dependent" and not any(
                        v.premise and v.expect is None for v in target.variations
                    ):
                        raise ValueError(f"{rule}: a dependent target needs a missing-context control")
        for rules in self.unverified.values():
            for rule in rules:
                if rule in declared:
                    raise ValueError(f"{rule}: duplicated coverage declaration")
                declared.add(rule)
        compiled = {r.id for r in project.registry.rules}
        safety = {r.id for r in project.registry.rules if r.generation == "safety"}
        if set(self.unverified.get("guard", ())) != safety:
            raise ValueError("guard declarations must match the safety rules")
        if grammar:
            for name in self.calculations:
                declared.update(grammar.suppliers[kind] for kind in grammar.sources[name])
        if declared != compiled:
            raise ValueError(f"missing premises {sorted(compiled - declared)}, "
                             f"stale premises {sorted(declared - compiled)}")

    @classmethod
    def read(cls, root: Path) -> AskCoverage:
        with (root / "ask-coverage.yaml").open(encoding="utf-8") as stream:
            return cls.model_validate(YAML(typ="safe").load(stream))
