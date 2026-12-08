"""Bounded feasibility checks for a locked modifier and its shared roles."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from ..data.registry import Registry
from .fillers import _Filler

ModifierFrame = tuple[str, str, str | None, str, str | None]
AttributePair = tuple[str, str, bool]


class ModifierFrames:
    def __init__(
        self, marker: str, frames: Iterable[ModifierFrame], attributes: Iterable[AttributePair],
    ):
        self.marker = marker
        self.frames = tuple(frame for frame in frames if frame[0] == marker)
        objects = {obj for _, _, obj, _, _ in self.frames if obj is not None}
        self.attributes = tuple(pair for pair in attributes if pair[0] == marker and pair[1] in objects)
        self.verb_hosts = {host for _, host, _, kind, _ in self.frames if kind == "verb"}
        self.slots = tuple(dict.fromkeys((
            marker,
            *sorted(objects),
            *(nominal for _, _, _, _, nominal in self.frames if nominal is not None),
            *(host for _, host, _, _, _ in self.frames),
        )))

    def supports(
        self, reg: Registry, known: dict[str, _Filler],
        domain_for: Callable[[str], tuple[_Filler, ...]],
    ) -> bool | None:
        """Find one assignment shared by all frames, or None at the search bound."""
        bindings = {slot: known[slot] for slot in self.slots if slot in known}
        if self.marker not in bindings:
            return None
        modifier = bindings[self.marker].identity
        domains = {slot: domain_for(slot) for slot in self.slots if slot not in bindings}
        if any(not domain for domain in domains.values()):
            return False
        remaining = tuple(domains)
        budget = 4096

        def compatible() -> bool:
            for _, noun, when_declared in self.attributes:
                if noun in bindings and not reg.attribute_applies_to(
                    modifier, bindings[noun].identity, when_declared=when_declared,
                ):
                    return False
            for _, host, obj, kind, nominal in self.frames:
                if host not in bindings or obj is not None and obj not in bindings:
                    continue
                if nominal is not None and nominal not in bindings:
                    continue
                head = bindings[host]
                target = bindings.get(obj)
                if not reg.modifier_frame_compatible(
                    modifier, head.surface.casefold() if kind == "verb" else head.identity,
                    target.identity if target else None, host_type=kind,
                    name_object=target is not None and target.kind == "name",
                    nominal_host=bindings[nominal].identity if nominal is not None else None,
                ):
                    return False
            return True

        def search(index: int) -> bool | None:
            nonlocal budget
            if budget == 0:
                return None
            budget -= 1
            if not compatible():
                return False
            if index == len(remaining):
                return True
            slot = remaining[index]
            for filler in domains[slot]:
                bindings[slot] = filler
                result = search(index + 1)
                if result is not False:
                    return result
            del bindings[slot]
            return False

        return search(0)

    def distinct_domain(self, slot: str, fillers: Iterable[_Filler]) -> tuple[_Filler, ...]:
        # Amounts, articles and owners don't alter these lexical relations.
        return tuple({
            (filler.identity, filler.kind == "name",
             filler.surface.casefold() if slot in self.verb_hosts else ""): filler
            for filler in fillers
        }.values())
