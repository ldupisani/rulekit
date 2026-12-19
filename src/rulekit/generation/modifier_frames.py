"""Shared feasibility checks for a locked modifier and its dependent roles."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from functools import lru_cache

from ..data.registry import Registry
from .fillers import GenerationError, _Filler

ModifierFrame = tuple[str, str, str | None, str, str | None]
AttributePair = tuple[str, str, bool, tuple[str, ...]]


class ModifierSearchLimit(GenerationError):
    """The request reached its work bound without deciding compatibility."""


class ModifierBudget:
    def __init__(self, limit: int = 50_000):
        self.remaining = limit

    def spend(self) -> None:
        if self.remaining <= 0:
            raise ModifierSearchLimit("Modifier compatibility search reached its work budget.")
        self.remaining -= 1


class ModifierFrames:
    def __init__(
        self, marker: str, frames: Iterable[ModifierFrame], attributes: Iterable[AttributePair],
        budget: ModifierBudget | None = None,
    ):
        self.marker = marker
        self.frames = tuple(sorted(
            dict.fromkeys(frame for frame in frames if frame[0] == marker),
            key=lambda frame: frame[3] == "verb",
        ))
        self.objects = tuple(sorted({obj for _, _, obj, _, _ in self.frames if obj is not None}))
        self.attributes = tuple(dict.fromkeys(
            pair for pair in attributes if pair[0] == marker and pair[1] in self.objects
        ))
        self.verb_hosts = {host for _, host, _, kind, _ in self.frames if kind == "verb"}
        self.slots = tuple(dict.fromkeys((
            marker, *self.objects,
            *(nominal for _, _, _, _, nominal in self.frames if nominal is not None),
            *(host for _, host, _, _, _ in self.frames),
        )))
        self.budget = budget or ModifierBudget()
        self._reg: Registry | None = None
        self._attribute_ok = lru_cache(maxsize=4096)(self._attribute_ok)
        self._host_ok = lru_cache(maxsize=32768)(self._host_ok)
        self._verb_frames = lru_cache(maxsize=4096)(self._verb_frames)
        self._verb_domain = lru_cache(maxsize=1024)(self._verb_domain)
        self._distinct_domain = lru_cache(maxsize=48)(self._distinct_domain)
        self._licensed = lru_cache(maxsize=4096)(self._licensed)

    def _attribute_ok(self, modifier: str, obj: str, when_declared: bool, routes: tuple[str, ...]) -> bool:
        self.budget.spend()
        return self._reg.attribute_applies_to(modifier, obj, when_declared=when_declared, routes=routes)

    def _verb_frames(self, modifier: str, verb: str):
        self.budget.spend()
        return self._reg.adposition_object_frames(modifier, verb)

    def _verb_domain(self, modifier: str, domain: tuple[_Filler, ...]) -> tuple[_Filler, ...]:
        return tuple(filler for filler in domain if self._verb_frames(modifier, filler.surface.casefold()))

    def _host_ok(self, modifier: str, kind: str, head: str, obj: str | None, name: bool) -> bool:
        self.budget.spend()
        if kind == "verb":
            return obj is not None and any(
                allow_name if name else self._reg.word_in_category(obj, category)
                for _, category, allow_name in self._verb_frames(modifier, head)
            )
        if kind == "nominal" and not self._reg.modifier_has_host_boundary(modifier):
            return False
        return self._reg.modifier_frame_compatible(modifier, head, obj)

    def _licensed(
        self, modifier: str, kind: str, obj: str | None, name: bool, domain: tuple[_Filler, ...],
    ) -> tuple[_Filler, ...]:
        return tuple(
            filler for filler in domain if self._host_ok(
                modifier, kind, filler.surface.casefold() if kind == "verb" else filler.identity,
                obj, name,
            )
        )

    def supports(
        self, reg: Registry, known: dict[str, _Filler],
        domain_for: Callable[[str], tuple[_Filler, ...]],
    ) -> bool | None:
        """Choose object witnesses first, then intersect the licensed host sets."""
        if self.marker not in known:
            return None
        if self._reg is None:
            self._reg = reg
        elif self._reg is not reg:
            raise ValueError("Modifier compatibility is scoped to one registry.")
        modifier = known[self.marker].identity
        domains = {
            slot: (known[slot],) if slot in known else domain_for(slot)
            for slot in self.slots if slot != self.marker
        }
        # A marker without a nominal fallback can never attach to a verb
        # with no licensed frame. Drop those verbs before looking at objects.
        nominal_possible = reg.modifier_has_host_boundary(modifier)
        try:
            for _, host, _, kind, nominal in self.frames:
                if kind == "verb" and (nominal is None or not nominal_possible):
                    domains[host] = self._verb_domain(modifier, domains[host])
            for _, noun, when_declared, routes in self.attributes:
                domains[noun] = tuple(
                    filler for filler in domains[noun] if self._attribute_ok(
                        modifier, filler.identity, when_declared, routes,
                    )
                )
        except ModifierSearchLimit:
            return None
        if any(not domain for domain in domains.values()):
            return False
        objects = sorted(self.objects, key=lambda slot: len(domains[slot]))

        def hosts(index: int, viable: dict[str, tuple[_Filler, ...]]) -> bool:
            if index == len(self.frames):
                return True
            _, host, obj, kind, nominal = self.frames[index]
            target = viable[obj][0] if obj is not None else None
            arms = [(host, kind)]
            if kind == "verb" and nominal is not None and nominal_possible:
                arms.insert(0, (nominal, "nominal"))
            for role, arm in arms:
                allowed = self._licensed(
                    modifier, arm, target.identity if target else None,
                    target is not None and target.kind == "name", viable[role],
                )
                if allowed and hosts(index + 1, {**viable, role: allowed}):
                    return True
            return False

        def assign_objects(index: int, viable: dict[str, tuple[_Filler, ...]]) -> bool:
            if index == len(objects):
                self.budget.spend()
                return hosts(0, viable)
            slot = objects[index]
            return any(
                assign_objects(index + 1, {**viable, slot: (filler,)})
                for filler in viable[slot]
            )

        try:
            return assign_objects(0, domains)
        except ModifierSearchLimit:
            return None

    def distinct_domain(self, slot: str, fillers: Iterable[_Filler]) -> tuple[_Filler, ...]:
        return self._distinct_domain(slot, tuple(fillers))

    def _distinct_domain(self, slot: str, fillers: tuple[_Filler, ...]) -> tuple[_Filler, ...]:
        # Amounts, articles and owners don't alter these lexical relations.
        return tuple({
            (filler.identity, filler.kind == "name",
             filler.surface.casefold() if slot in self.verb_hosts else ""): filler
            for filler in fillers
        }.values())
