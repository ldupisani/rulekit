"""One event identity for predicate-bound facts, quantities and their modifiers."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable

from .facts import FactStore
from .model import EventTime, Quantity, Reading, VerbalRelation
from .reference_identity import ReferenceIdentity


ONE_ITEM_PER_RECIPIENT = "one-item-per-recipient"


def inferred_from_recipients(quantity: Quantity) -> bool:
    """Both the initial item count and its dependent amounts need this assumption."""
    event = quantity.provenance.attribution
    return event is not None and event.event_kind == "unit-recipient-transfer"


def event_id(sentence: int, uid: int) -> str:
    return f"s{sentence}:u{uid}"


def conjunct_id(predicate: str, index: int) -> str:
    return f"{predicate}:c{index}"


def predicate_ids(readings: Iterable[Reading]) -> dict[tuple[int, int], str]:
    """An attribution stores a token offset, whereas a relation stores a unit ID."""
    candidates = defaultdict(set)
    for reading in readings:
        for u in reading.units:
            if u.sense() == "verb":
                candidates[reading.sentence_index, u.span[0]].add(event_id(reading.sentence_index, u.uid))
    return {k: next(iter(ids)) for k, ids in candidates.items() if len(ids) == 1}


@dataclass(frozen=True)
class EventEvidence:
    quantity: Quantity
    predicate: str | None
    event: str | None
    times: tuple[EventTime, ...]
    relations: tuple[VerbalRelation, ...]

    @property
    def moments(self) -> set[str]:
        if self.quantity.provenance.temporal:
            return {self.quantity.provenance.temporal.label}
        labels = {t.marker for t in self.times}
        if self.quantity.time:
            labels.add(self.quantity.time)
        return labels

    def places(self, role: str) -> set[str]:
        return {ref.head for ref in self.place_references(role)}

    def place_references(self, role: str) -> set[ReferenceIdentity]:
        event = self.quantity.provenance.attribution
        if role == "spatial-location" and event and event.site:
            return {event.site}
        return {ReferenceIdentity(r.obj) for r in self.relations if r.role == role and r.polarity}

    @property
    def transfer_source(self) -> ReferenceIdentity | None:
        """Only the incoming projection of this occurrence can identify its source."""
        q = self.quantity
        event = q.provenance.attribution
        if (not self.event or not event or event.event_kind != "recipient-transfer"
                or not event.actor or not event.recipient or event.recipient != q.entity_ref
                or not event.recipient.resolved or q.provenance.assumption or q.provenance.modal):
            return None
        if event.actor == event.recipient:
            return event.transfer_source
        return event.actor if not event.actor_indefinite else None


def quantity_events(readings: Iterable[Reading], store: FactStore) -> list[EventEvidence]:
    """Keep one row per amount, even for equal amounts in distinct conjuncts.

    Never attach an event modifier by sentence proximity. An unanchored row
    remains available to the caller so it cannot silently lose an operand.
    """
    readings = tuple(readings)
    ids = predicate_ids(readings)
    times = defaultdict(list)
    relations = defaultdict(list)
    for t in store.by_kind(EventTime):
        times[t.event, t.entity, t.verb].append(t)
    for rel in store.by_kind(VerbalRelation):
        if rel.event:
            relations[rel.event, rel.entity, rel.verb].append(rel)
    rows = []
    quantities = list(store.by_kind(Quantity))
    split = {q.event_position for q in quantities if q.segment is not None}
    for q in quantities:
        event = ids.get(q.event_position)
        if not event and q.is_state and times:
            # State quantities deliberately lack occurrence attribution. Only
            # a directly bound subject and counted object can date a state.
            from .learn import _bound, _lemma
            candidates = set()
            for r in readings:
                if r.sentence_index != q.provenance.sentence:
                    continue
                for u in r.units:
                    if u.sense() != "verb" or _lemma(u) != q.verb:
                        continue
                    subject, obj = _bound(u, "subject"), _bound(u, "dobj")
                    if (subject and obj and _lemma(subject) == q.entity and _lemma(obj) == q.measure
                            and obj.features.get("value") == q.value):
                        candidates.add(event_id(r.sentence_index, u.uid))
            if len(candidates) == 1:
                event = candidates.pop()
        predicate = event
        if event and q.event_position in split:
            # A modifier of the unsplit predicate cannot be inherited by an
            # arbitrary subset of its conjuncts.
            event = conjunct_id(event, q.segment or 0)
        key = event, q.entity, q.verb
        rows.append(EventEvidence(q, predicate, event, tuple(times.get(key, ())), tuple(relations.get(key, ()))))
    return rows
