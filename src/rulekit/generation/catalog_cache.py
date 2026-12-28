"""Temporary domains and progress reporting for catalogue reads."""
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from contextvars import ContextVar
from functools import wraps


class CatalogueCache:
    """Bound both the number of keys and the total number of candidates held."""

    def __init__(self, registry, *, max_entries=6400, max_candidates=300_000):
        self.registry = registry
        self.max_entries = max_entries
        self.max_candidates = max_candidates
        self._entries = OrderedDict()
        self._size = 0

    def get(self, key):
        items = self._entries.get(key)
        if items is not None:
            self._entries.move_to_end(key)
        return items

    def put(self, key, items):
        if len(items) > self.max_candidates:
            return
        self._size -= len(self._entries.pop(key, ()))
        self._entries[key] = items
        self._size += len(items)
        while len(self._entries) > self.max_entries or self._size > self.max_candidates:
            self._size -= len(self._entries.popitem(last=False)[1])


_current: ContextVar[CatalogueCache | None] = ContextVar("generation_catalogue", default=None)
catalogue_progress: ContextVar[Callable[[dict], None] | None] = ContextVar(
    "catalogue_progress", default=None,
)


def catalogue_stage(stage: str) -> None:
    if report := catalogue_progress.get():
        report(dict(stage=stage, completed=0, total=0))


def catalogue_items(stage, items):
    """Count completed items in this phase, never estimate overall duration."""
    report = catalogue_progress.get()
    if report is None:
        yield from items
        return
    total = len(items)
    report(dict(stage=stage, completed=0, total=total))
    for completed, item in enumerate(items, 1):
        yield item
        report(dict(stage=stage, completed=completed, total=total))


def catalogue_for(registry):
    cache = _current.get()
    return cache if cache is not None and cache.registry is registry else None


def with_catalogue(fn):
    @wraps(fn)
    def scoped(project):
        if catalogue_for(project.registry) is not None:
            return fn(project)
        token = _current.set(CatalogueCache(project.registry))
        try:
            return fn(project)
        finally:
            _current.reset(token)

    return scoped
