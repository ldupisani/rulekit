"""Generation strategies for the compiled rule catalogue."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

from ..data.registry import Registry


@dataclass(frozen=True)
class Catalogue:
    registry: Registry

    @cached_property
    def calculations(self):
        grammar = self.registry.notation
        return {reader.id: key for key, reader in grammar.readers.items()} if grammar else {}

    @cached_property
    def declarations(self):
        grammar = self.registry.notation
        if not grammar:
            return {}
        return {rule_id: kind for kind, rule_id in sorted(grammar.suppliers.items())}

    @property
    def asks(self):
        return [a.id for a in self.registry.asks]

    @property
    def premises(self):
        return [r.id for r in self.registry.rules]
