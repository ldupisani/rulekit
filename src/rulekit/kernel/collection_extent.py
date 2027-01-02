"""Counted collections, the occurrences that introduce them and evidence of coverage.

Each document rebuild starts with an empty field. Descriptions can be
compatible without denoting one lot. A selected lot supplies a denominator,
never an assertion that an event exhausted it.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Literal

from .class_scope import occurrence_id
from .evidence_contract import Evidence, evidence_selector
from .model import (
    CollectionClaim, GroupClaim, GroupTotal, Quantity, Reading, ReferenceIdentity, flat_reference,
)
from .nominal_number import NominalChoice
from .reference_identity import reference_from_unit


@dataclass(frozen=True)
class Cardinality:
    lower: float | None = None
    upper: float | None = None

    @classmethod
    def exact(cls, value):
        return cls(value, value)

    @property
    def value(self):
        return self.lower if self.lower == self.upper else None

    @property
    def kind(self):
        if self.lower is None:
            return "unknown" if self.upper is None else "upper"
        if self.upper is None:
            return "lower"
        return "exact" if self.lower == self.upper else "interval"

    def intersect(self, other):
        lo = max((x for x in (self.lower, other.lower) if x is not None), default=None)
        hi = min((x for x in (self.upper, other.upper) if x is not None), default=None)
        if lo is not None and hi is not None and lo > hi:
            return None
        return Cardinality(lo, hi)


@dataclass(frozen=True)
class CollectionIdentity:
    holders: tuple[ReferenceIdentity, ...]
    measure: str
    qualifiers: tuple[str, ...]
    unit: str
    verb: str
    sentence: int
    predicate: int | None
    mention: int | None
    site: tuple[tuple[str, ReferenceIdentity], ...]
    time: tuple[str, ...]
    assumption: bool
    basis: Literal["original", "acquired", "current", "remaining", "restricted", "event"]
    source: str


@dataclass(frozen=True)
class Extent:
    identity: CollectionIdentity
    count: Cardinality
    membership: Literal["individual", "subset", "remainder", "entire", "unknown"]
    completeness: Literal["complete", "partial", "unresolved"]
    relationship: Literal["equal", "contained", "disjoint", "overlapping", "unknown"] = "unknown"
    authority: Literal["wording", "derived", "confirmed", "convention"] = "wording"
    evidence: tuple[int, ...] = ()
    choice: str | None = None
    reason: str = ""


def _identity(fact, reading, reg, basis, *, measure=None, unit=""):
    p = fact.provenance
    holders = (tuple(flat_reference(m) for m in fact.members or ()) if isinstance(fact, (GroupTotal, GroupClaim))
               else (getattr(fact, "entity_ref", None) or flat_reference(fact.entity),))
    name = (measure or getattr(fact, "measure", "")).split("[", 1)[0]
    heads = [u for u in reading.units if u.sense() == "noun" and u.features.get("lemma") == name]
    head = heads[0] if len(heads) == 1 else None
    verbs = [u for u in reading.units if u.sense() == "verb" and u.features.get("lemma") == fact.verb]
    predicate = p.predicate_uid
    if predicate is None and len(verbs) == 1:
        predicate = verbs[0].uid
    qualifier = getattr(fact, "measure_qualifier", None) or (head and head.features.get("qualifier"))
    sites, times = [], []
    for u in reading.units:
        if u.sense() == "preposition" and reg.unit_in_category(u, "spatial_location_preposition"):
            target = next((o.target for o in u.obligations() if o.need == "object"), None)
            if not hasattr(target, "features") or target is head:
                continue
            if target.sense() == "name" and not reg.unit_in_category(u, "quantity_location_preposition"):
                continue
            if any(reg.unit_in_category(target, cat) for cat in ("named_weekday", "named_month", "timeperiod")):
                times.append(target.surface)
                continue
            if reg.word_in_category(fact.verb, "expenditure_predicate") and reg.unit_in_category(u, "spend_on_prep"):
                continue
            if not isinstance(fact, CollectionClaim) or fact.kind != "bound":
                sites.append((u.features["lemma"], reference_from_unit(target)))
        if u.sense() == "time" or reg.unit_in_category(u, "timeperiod"):
            times.append(u.surface)
    if getattr(fact, "time", None) and fact.time not in times:
        times.append(fact.time)
    scope = p.group_scope
    if scope and scope.site:
        place = (scope.site_relation, flat_reference(scope.site))
        if place not in sites:
            sites.append(place)
    temporal = p.temporal or (scope and scope.temporal)
    if temporal:
        times.append(str(temporal))
    return CollectionIdentity(holders, name, (qualifier,) if qualifier else (), unit, fact.verb,
                              p.sentence, predicate, head.uid if head else None,
                              tuple(sites), tuple(times), p.assumption, basis, p.source)


@dataclass
class CollectionField:
    readings: list[Reading]
    requests: dict[str, str]
    rows: list[Extent] = field(default_factory=list)
    choices: dict[str, NominalChoice] = field(default_factory=dict)
    sources: dict[tuple, CollectionIdentity] = field(default_factory=dict)
    blocked: dict[tuple[ReferenceIdentity, str, int], str] = field(default_factory=dict)
    balances: dict[tuple[ReferenceIdentity, str], tuple[int, float]] = field(default_factory=dict)

    convention: tuple[int, ...] = ()
    collective_sources: dict[tuple, tuple[int, ...]] = field(default_factory=dict)
    # The activity is countable, but it may describe how existing stock
    # was acquired. Adding that amount to the stock could count it twice.
    event_only: set[tuple] = field(default_factory=set)
    derivations: dict[tuple, tuple] = field(default_factory=dict)

    def choose(self, fact, identity, dimension, anchor, alternatives, *, operands=()):
        """Bind the choice to the premise prefix and the alternatives, never the ask."""
        prefix = tuple((r.text, r.assumption) for r in self.readings if r.sentence_index <= identity.sentence)
        basis = tuple((q.provenance.sentence, q.key()) for q in operands)
        key = occurrence_id(fact.provenance, (prefix, identity, basis, tuple(alternatives)), dimension)
        options, labels = zip(*alternatives)
        selected = self.requests.get(key)
        if selected is not None and selected != "unresolved" and selected not in options:
            raise ValueError("unknown collection reading")
        choice = NominalChoice(key, identity.sentence, anchor, options, labels,
                               selected if selected in options else None,
                               "confirmed" if selected is not None else "ordinary",
                               dimension=dimension, rule=identity.source)
        self.choices[key] = choice
        return choice

    def observe(self, store, reg):
        from .totals import _sign
        for fact in store.facts:
            if not isinstance(fact, (Quantity, GroupTotal, GroupClaim)) or fact.value is None or not fact.measure:
                continue
            p = fact.provenance
            if not 0 <= p.sentence < len(self.readings):
                continue
            state = isinstance(fact, Quantity) and fact.is_state
            basis = ("original" if state else "acquired" if _sign(fact.verb, reg, strict=True) == 1 else "event")
            identity = _identity(fact, self.readings[p.sentence], reg, basis)
            if isinstance(fact, GroupClaim):
                link = p.retention_scope
                mode = (link.selected if link else None) or fact.completeness
                complete = mode == "complete"
                self.rows.append(Extent(identity, Cardinality.exact(fact.value),
                                        "entire" if complete else "subset" if mode == "partial" else "unknown",
                                        "complete" if complete else "partial" if mode == "partial" else "unresolved",
                                        "equal" if complete else "contained" if mode == "partial" else "unknown",
                                        "confirmed" if link and link.origin == "confirmed" else "wording",
                                        (p.sentence,), link.id if link else None))
                continue
            restricted = ((identity.qualifiers and not getattr(fact, "content_ref", None))
                          or any(site not in identity.holders for _, site in identity.site)
                          or getattr(fact, "restricted", False))
            if restricted:
                identity = replace(identity, basis="restricted")
            self.sources[fact.key()] = identity
            event = isinstance(fact, Quantity) and not state
            self.rows.append(Extent(identity, Cardinality.exact(fact.value),
                                    "subset" if restricted else "unknown" if event else "entire",
                                    "unresolved" if restricted or event else "complete", evidence=(p.sentence,)))

    def partitions(self, store):
        """Keep a resolved partition attached to its actual source collection."""
        from .model import PartitionQuantity
        parts = list(store.by_kind(PartitionQuantity))
        for part in parts:
            p = part.provenance
            if p.source != "synth/partition":
                continue
            sources = [identity for identity in self.sources.values()
                       if identity.measure == part.collection and identity.sentence < p.sentence
                       and (p.assumption or not identity.assumption)]
            if not sources or len({source.holders for source in sources}) != 1:
                continue
            rest = any(raw.provenance.sentence == p.sentence and raw.is_rest for raw in parts)
            prior = [other.provenance.sentence for other in parts if rest and other.collection == part.collection
                     and other.provenance.sentence < p.sentence]
            identity = replace(sources[0], sentence=p.sentence, verb=part.verb, predicate=p.predicate_uid,
                               mention=None, source=p.source, qualifiers=(part.attribute,),
                               basis="remaining" if rest else "restricted", assumption=p.assumption)
            citations = {s.sentence for s in sources} | set(prior) | {p.sentence}
            self.rows.append(Extent(identity, Cardinality.exact(part.value), "remainder" if rest else "subset",
                                    "complete" if rest else "unresolved", "disjoint" if rest else "contained",
                                    "derived", tuple(sorted(citations))))

    def record_convention(self, answer, query):
        """A question-local assumption is visible only after accounting and authorization."""
        if not answer.committed:
            return
        for item in answer.assumptions:
            if item.id not in {"complete-reported-collection", "shared-acquired-collection"}:
                continue
            sources = [r.identity for r in self.rows if r.identity.sentence in item.sentences
                       and r.identity.measure == query.get("measure")
                       and (item.id == "shared-acquired-collection"
                            or any(h.head == query.get("entity") for h in r.identity.holders))]
            if not sources:
                continue
            shared = item.id == "shared-acquired-collection"
            holders = tuple(dict.fromkeys(h for source in sources for h in source.holders))
            identity = replace(sources[-1], source=item.id, qualifiers=(), holders=holders, site=(),
                               basis="acquired" if shared else "current", predicate=None, mention=None,
                               verb=query["verb"])
            self.rows.append(Extent(identity, Cardinality.exact(answer.value),
                                    "subset" if shared else "entire", "unresolved" if shared else "complete",
                                    "contained" if shared else "disjoint" if len(sources) > 1 else "equal",
                                    "confirmed" if item.origin == "confirmed" else "convention",
                                    item.sentences, reason=item.description))

    def pending(self, query):
        from .answer import ClarificationOption, ClarificationRequest, SemanticNode
        for (owner, measure, _), key in self.blocked.items():
            choice = self.choices.get(key)
            if (not choice or choice.origin != "ordinary" or owner.head != query.get("entity")
                    or measure != query.get("measure")):
                continue
            return ClarificationRequest(
                choice.anchor,
                tuple(ClarificationOption(option, label, choice.anchor,
                                          SemanticNode(choice.dimension, (("basis", option),)))
                      for option, label in zip(choice.options, choice.labels)),
                premise_id=key,
            )
        return None


def discrete(measure, reg):
    return not reg.word_in_category(measure.split("[", 1)[0], "divisible_collection_unit")


def signed_pool(rows, reg, log, source):
    """Fold one ledger. Equality of values never identifies a ledger or an occurrence."""
    from .evaluate import evaluate
    from .totals import _sign
    if log.collections and any(q.key() in log.collections.event_only for q in rows):
        return None
    if not rows or len({(q.entity_ref, q.measure, q.time, q.measure_sub_sense, q.measurement_axis,
                          q.content_ref, q.measure_qualifier or None) for q in rows}) != 1:
        return None
    ordered = sorted(rows, key=log.narrative_position)
    if any(q.is_state for q in ordered[1:]):
        return None
    total = 0
    for q in ordered:
        sign = 1 if q.is_state else _sign(q.verb, reg, strict=True, measure=q.measure)
        if sign not in {-1, 1} or q.value < 0:
            return None
        total = evaluate("stock + amount" if sign == 1 else "stock - amount",
                         {"stock": total, "amount": q.value}, log, source=source)
        if total < 0:
            return None
    return total


def _select_basis(field, fact, identity, prior, reg, qualifier, anaphoric, kind):
    """Return the cited operands separately from the ledger the event changes."""
    from .totals import _sign
    start = [q for q in prior if q.is_state]
    additions = [q for q in prior if not q.is_state and _sign(q.verb, reg, strict=True) == 1]
    depleted = len(prior) > len(start) + len(additions)
    if reg.word_in_category(qualifier, "original_stock_attribute"):
        return start, "original", None
    if reg.word_in_category(qualifier, "remnant") or reg.word_in_category(qualifier, "remnant_adj") or reg.word_in_category(
            qualifier, "prenominal_remnant_adj"):
        return prior if depleted else [], "remaining", None
    if depleted and kind == "fraction" and anaphoric and field and len(start) == 1 and not additions:
        choice = field.choose(fact, identity, "collection", "Which quantity is the share based on?",
                              [("original", "The original holding"), ("remaining", "The remaining holding")],
                              operands=prior)
        return (start if choice.selected == "original" else prior), choice.selected or "current", choice
    if depleted:
        if any(q.provenance.source == "synth/fraction" for q in prior):
            return [], "current", None
        return prior, "remaining", None
    if not anaphoric or len(prior) < 2 or field is None:
        return prior, "current", None
    choices = {}
    for q in prior:
        key = f"lot-{q.provenance.sentence}-{q.segment or 0}"
        if key in choices:
            return [], "current", None
        tag = "Original" if q.is_state else "Acquired"
        choices[key] = (f"{tag} · {q.value:g} {q.measure} · sentence {q.provenance.sentence + 1}",
                        [q], tag.lower())
    if start:
        choices["current"] = ("All current holdings", prior, "current")
    choice = field.choose(fact, identity, "collection", "Which collection does the event refer to?",
                          [(key, v[0]) for key, v in choices.items()])
    if not choice.selected:
        return [], "current", choice
    _, operands, basis = choices[choice.selected]
    return operands, basis, choice


def _scope_anaphor(reading, reg):
    return next((u for u in reading.units if u.sense() == "pronoun"
                 and reg.unit_in_category(u, "pool_pronoun")), None)


def _referenced_measure(field, fact, reading, owner, candidates, prior, reg, log, source):
    """A noun reference and a particular lot of that noun are independent decisions."""
    from . import deixis
    winner = deixis.resolve(
        [deixis.Referent(deixis.DISCOURSE, (owner.key(), m), payload=m) for m in sorted(candidates)],
        deixis.Origo(sentence=fact.provenance.sentence), deixis.constant, dimension=deixis.DISCOURSE,
        journal=log.journal, source=source,
    )
    if winner or len(candidates) < 2 or not reading:
        return (winner.payload if winner else ""), None
    identity = _identity(fact, reading, reg, "current")
    options = [(name, f"{name} · " + ", ".join(
        f"sentence {q.provenance.sentence + 1}" for q in prior if q.measure == name))
        for name in sorted(candidates)]
    choice = field.choose(fact, identity, "collection", "Which item does the selection refer to?",
                          options, operands=prior)
    return choice.selected or "", choice


def _opening_resource(store, owner, fact, reg):
    """An amount of a substance must preserve its own measurement unit."""
    from .model import RegionEvidence
    from .totals import _sign
    p = fact.provenance
    stocks = [r for r in store.by_kind(RegionEvidence) if r.entity == owner.head
              and r.provenance.sentence < p.sentence and (p.assumption or not r.provenance.assumption)]
    if len(stocks) != 1 or owner.described or _sign(fact.verb, reg, strict=True) != -1:
        return None
    row = stocks[0]
    if (row.stage == "opening" and row.quantity and not row.shape and not row.dimension
            and not row.source_scope and not discrete(row.unit, reg)):
        return row
    return None


def _project(fact, store, reg, log, kind, amount, measure, qualifier, source, *, evidence=None):
    from ..numeric import subset_counts, whole_partition
    from .evaluate import evaluate
    from .measures import _resolve_measure_against
    from .model import Predication
    from .totals import _sign, _unmeasured_change

    field = log.collections
    p = fact.provenance
    reading = field.readings[p.sentence] if field and 0 <= p.sentence < len(field.readings) else None
    owner = getattr(fact, "entity_ref", None) or flat_reference(fact.entity)
    ref = _scope_anaphor(reading, reg) if reading else None
    anaphoric = (ref is not None and kind != "unmarked") or not measure or reg.word_in_category(measure, "pool_pronoun")
    prior = [q for q in store.by_kind(Quantity)
             if log.narrative_position(q) < log.narrative_position(fact)
             and (p.assumption or not q.provenance.assumption)
             and q.entity_ref == owner and not q.provenance.distributive]
    candidates = {q.measure for q in prior}
    material = None
    choice = None
    if kind == "fraction" and anaphoric and not prior and reading:
        material = _opening_resource(store, owner, fact, reg)
        if material:
            opening = Quantity(replace(material.provenance, source="synth/measured-opening"), material.entity,
                               material.unit, material.value, measure_qualifier=material.material)
            prior, candidates, qualifier = [opening], {material.unit}, material.material
    if anaphoric:
        measure, choice = _referenced_measure(field, fact, reading, owner, candidates, prior, reg, log, source)
    elif measure:
        measure = _resolve_measure_against(measure, candidates, reg, journal=log.journal) or ""
    identity = _identity(fact, reading, reg, "current", measure=measure) if reading else None
    state = reg.word_in_category(fact.verb, "state")
    sign = _sign(fact.verb, reg, strict=True, measure=measure)
    selected = [q for q in prior if q.measure == measure]
    basis = "current"

    def record(count, membership, completeness, relationship="unknown", reason="", operands=()):
        if not field or not identity:
            return
        authority = ("confirmed" if choice and choice.selected else "derived" if operands else "wording")
        row = Extent(replace(identity, basis=basis), count, membership, completeness, relationship,
                     authority, tuple(dict.fromkeys([q.provenance.sentence for q in operands] + [p.sentence])),
                     choice.id if choice else None, reason)
        if row not in field.rows:
            field.rows.append(row)

    def unresolved(reason, count=Cardinality()):
        if field:
            for m in ([measure] if measure else candidates):
                field.blocked[owner, m.split("[", 1)[0], p.sentence] = choice.id if choice else reason
        record(count, "unknown", "unresolved", reason=reason)
        return []

    if p.modal:
        return []
    if choice and not choice.selected:
        return unresolved("Several items could supply the collection")
    if not measure or not owner.resolved:
        return unresolved("No unique collection in this participant's scope")
    if reading:
        heads = [u for u in reading.units if u.sense() == "noun" and u.features.get("lemma") == measure]
        if any(u.features.get("owner") and u.features["owner"] != owner.head for u in heads):
            return unresolved("The possessor is different from the actor")
        if any(u.features.get("number_conflict") for u in heads):
            return unresolved("Conflicting number agreement")
        if identity.site or identity.time or any(u.sense() == "verb" and u.uid != identity.predicate
                                                 for u in reading.units):
            return unresolved("An additional restriction needs a matching event")
        if any((s := field.sources.get(q.key())) and (s.site or s.time) for q in selected):
            return unresolved("Restricted holdings cannot identify an unrestricted collection")
        if not (state and kind in {"bound", "count"}) and any(m == measure and h == owner and i < p.sentence for h, m, i in field.blocked):
            return unresolved("An earlier event has unresolved extent")
    named_class = qualifier and not any(
        reg.word_in_category(qualifier, c) for c in
        ("remnant", "remnant_adj", "prenominal_remnant_adj", "original_stock_attribute")
    )
    if named_class and not selected or any((q.measure_qualifier or "") != (qualifier if named_class else "")
                                           for q in selected):
        return unresolved("The class restriction needs matching evidence")
    if any(pred.provenance.sentence < p.sentence and pred.subject_ref == owner and pred.may_affect(measure)
           and _unmeasured_change(pred, store, reg) for pred in store.by_kind(Predication)):
        return unresolved("A prior quantity change is unmeasured")
    limits = []
    if kind == "bound" or (state and kind == "count"):
        bounds = Cardinality.exact(amount)
        if kind == "bound":
            lower = reg.word_in_category(fact.marker, "superlative_min_quantity_marker")
            bounds = Cardinality(amount, None) if lower else Cardinality(None, amount)
        if state and field:
            for row in field.rows:
                other = row.identity
                if (other.holders == (owner,) and other.measure == measure and other.assumption == p.assumption
                        and other.sentence < p.sentence and reg.word_in_category(other.verb, "state")
                        and not other.qualifiers
                        and not other.site and not other.time):
                    limits.extend(c for c in store.by_kind(CollectionClaim)
                                  if c.provenance.sentence == other.sentence and c.kind in {"count", "bound"})
                    bounds = bounds.intersect(row.count)
                    if bounds is None:
                        return unresolved("Contradictory collection bounds")
        if any(not q.is_state for q in selected):
            return unresolved("A change intervened between the stated limits", bounds)
        if bounds.value is None:
            return unresolved("Only a bound is known", bounds)
        for row in field.rows:
            if (row.identity.holders == (owner,) and row.identity.measure == measure
                    and row.identity.assumption == p.assumption and row.count.kind in {"lower", "upper", "interval"}):
                field.blocked.pop((owner, measure, row.identity.sentence), None)
        kind, amount = "count", bounds.value
    event_only = bool(selected and not state and sign == 1 and kind != "count")
    if kind == "count" and sign == -1 and selected:
        available = signed_pool(selected, reg, log, source)
        if available is None or amount > available:
            return unresolved("The stated removal exceeds the available collection")
    if kind == "count":
        selected = []
    total = signed_pool(selected, reg, log, source)
    if selected and total is None:
        return unresolved("No conserved quantity for this collection")
    operands, basis, lot = _select_basis(field, fact, identity, selected, reg, qualifier, anaphoric, kind)
    choice = lot or choice
    if choice and not choice.selected:
        return unresolved("Several collections could supply the basis")
    base = total if operands == selected else signed_pool(operands, reg, log, source)
    # A definite class can span distinct reports of the same activity
    # only in a project that authorises a reported shared-batch reading.
    shared = ()
    if kind == "fraction" and not anaphoric and not qualifier and not isinstance(fact, CollectionClaim):
        others = [q for q in store.by_kind(Quantity) if q.entity_ref != owner and q.measure == measure
                  and q.provenance.sentence < p.sentence]
        if others:
            lots = [*selected, *others]
            if (not selected or not field or reg.collection_reading != "word-problem"
                    or len({q.verb for q in lots}) != 1
                    or any(q.is_state or q.measure_qualifier or q.time or q.provenance.assumption
                           or not (s := field.sources.get(q.key())) or s.time or s.site
                           or _sign(q.verb, reg, strict=True) != 1 for q in lots)):
                return unresolved("No shared collection is established for these participants")
            operands = lots
            base = evaluate(" + ".join(f"lot{i}" for i in range(len(lots))),
                            {f"lot{i}": q.value for i, q in enumerate(lots)}, log, source)
            total = None
            shared = tuple(q.provenance.sentence for q in lots)
    whole = discrete(measure, reg)
    if kind == "remainder":
        if not any(not q.is_state and _sign(q.verb, reg, strict=True) == -1 for q in selected):
            return unresolved("No reduction establishes a remainder")
        basis, base, operands = "remaining", total, selected
    if kind == "unmarked":
        if not field or base is None:
            return []
        if ref is not None and ref.features.get("nominal_choice"):
            target = next((o.target for o in ref.obligations() if o.need == "refers"), None)
            mentioned = [q for q in selected if (s := field.sources.get(q.key()))
                         and s.mention is not None and field.readings[s.sentence].unit(s.mention) is target]
            if len(mentioned) != 1:
                return unresolved("This reference does not identify a single lot")
            operands = mentioned
            basis = "original" if mentioned[0].is_state else "acquired"
            base = mentioned[0].value
        choice = field.choose(fact, identity, "extent", "How much of the selected collection was affected?",
                              [("complete", "The entire selected collection"), ("partial", "Only part of it")],
                              operands=operands)
        if choice.selected == "partial":
            field.blocked[owner, measure, p.sentence] = "Only part of the selected collection was affected"
            record(Cardinality(0, base), "subset", "partial", "contained", operands=operands)
            return []
        if choice.selected != "complete":
            return unresolved("The extent of the event is unknown")
        kind = "entire"
    pair = kind == "empty-pair" or reg.word_in_category(getattr(fact, "marker", ""), "joint_pair_quantifier")
    if pair and base != 2:
        return unresolved("A pair needs two established members")
    if kind == "exhaustive-count" and base is not None and amount != base:
        return unresolved("The stated total conflicts with the selected collection")
    if kind in ("entire", "exclusion", "remainder"):
        excluded = amount if kind == "exclusion" else 0
        if base is None:
            if (field and sign == -1 and not state and not anaphoric and not selected
                    and kind != "remainder" and identity and identity.mention is not None):
                field.balances[owner, measure] = (p.sentence, excluded)
                record(Cardinality.exact(excluded), "remainder", "complete", "disjoint",
                       "The complement is stated. The original quantity is unknown.")
                return []
            return unresolved("No quantity is established for this basis")
        if excluded < 0 or excluded > base:
            return unresolved("Exceptions exceed the collection")
        value = evaluate("pool - exceptions", {"pool": base, "exceptions": excluded}, log, source)
    elif kind == "fraction":
        if base is None or base <= 0 or not 0 <= amount <= 1 or (whole and not whole_partition(base, amount)):
            return unresolved("The share needs a known basis and cannot split an indivisible member")
        value = evaluate("pool * share", {"pool": base, "share": amount}, log, source)
    elif kind in ("empty", "empty-pair"):
        value = 0
    else:
        value = amount
    if (value is None or value < 0 or (base is not None and value > base)
            or (whole and not subset_counts(base if base is not None else value, value))
            or (sign == -1 and total is not None and value > total)):
        return unresolved("The selected quantity is inconsistent with its collection")
    if kind in {"part", "empty"} and anaphoric and base is None:
        return unresolved("The partitive needs an antecedent")
    if limits:
        operands = limits
    if material:
        identity = replace(identity, measure=material.material, unit=material.unit)
        operands = [material]
    complete = kind == "exhaustive-count" or (base is not None and value == base) or (kind == "count" and state)
    record(Cardinality.exact(value), "entire" if complete else "individual" if value == 1 else "subset",
           "complete" if complete else "partial" if base is not None else "unresolved",
           "equal" if complete else "contained",
           reason="Selection from existing stock does not establish an additional acquisition." if event_only else "",
           operands=operands)
    provenance = replace(p, source=source, predicate_uid=identity.predicate if identity else p.predicate_uid,
                         footprint=tuple(u.uid for u in reading.units) if reading else p.footprint)
    out = [Quantity(provenance, fact.entity, measure, value, fact.verb,
                    occurrence=None if state else p.sentence, entity_ref=owner,
                    measure_qualifier=qualifier if named_class else None)]
    if material:
        out.insert(0, opening)

    if getattr(fact, "recipient", ""):
        out.append(Quantity(provenance, fact.recipient, measure, value, fact.credit,
                            occurrence=p.sentence, entity_ref=fact.recipient_ref))
    for result in out:
        inputs = (material,) if material and result is opening else (*operands, evidence or fact)
        log.record_derivation(result, inputs, result.provenance.source)
        if field:
            field.derivations[result.key()] = inputs
            if event_only:
                field.event_only.add(result.key())
            if shared:
                field.collective_sources[result.key()] = shared
    return out


def _guard_unread_selectors(store, reg, field):
    """A partial fold cannot treat an exception as a debit or ignore the whole noun."""
    from .model import Predication
    from .totals import _sign
    claimed = {c.provenance.sentence for c in store.by_kind(CollectionClaim)}
    for row in store.facts:
        if (row.provenance.source != "fold" or row.provenance.sentence in claimed
                or not isinstance(row, (Quantity, Predication)) or row.provenance.modal
                or _sign(row.verb, reg, strict=True) != -1):
            continue
        i = row.provenance.sentence
        r = field.readings[i]
        if not any(reg.unit_in_category(u, "collection_total_marker") for u in r.units):
            continue
        holder = row.entity_ref if isinstance(row, Quantity) else row.subject_ref
        for noun in r.units:
            if noun.sense() != "noun" or not reg.unit_in_category(noun, "counted_holding_item"):
                continue
            key = holder, noun.features["lemma"], i
            field.blocked[key] = "The exhaustive phrase has an unbound restriction"


def project_selections(store, reg, log):
    """Process events in narrative order so later references can use earlier remainders."""
    from .model import BoundedActivityInquiry, FractionQuantity, RestQuantity, TotalityEvent, Predication
    from .totals import _sign
    _guard_unread_selectors(store, reg, log.collections)
    for fact in sorted(store.facts, key=log.narrative_position):
        evidence = fact
        if isinstance(fact, CollectionClaim):
            args = fact.kind, fact.value, fact.measure, fact.qualifier, "synth/collection"
        elif isinstance(fact, FractionQuantity):
            remnant = reg.word_in_category(fact.measure, "remnant")
            args = ("fraction", fact.fraction, "" if remnant else fact.measure,
                    fact.measure if remnant else fact.pool_qualifier, "synth/fraction")
        elif isinstance(fact, RestQuantity):
            if any(q.provenance.sentence == fact.provenance.sentence and not q.is_state
                   for q in store.by_kind(Quantity)):
                continue
            args = "remainder", None, "", "", "synth/rest"
        elif isinstance(fact, TotalityEvent):
            if store.by_kind(BoundedActivityInquiry) or _sign(fact.verb, reg, strict=True) != -1:
                continue
            args = "entire", None, "", "", "synth/collection"
        elif isinstance(fact, Predication) and fact.polarity and fact.dobj and not fact.provenance.modal:
            reading = log.collections.readings[fact.provenance.sentence]
            ref = _scope_anaphor(reading, reg)
            if (len(reading.units) != 4 or ref is not reading.units[2] or fact.possible_objects
                    or not reg.unit_in_category(ref, "plural_object_pronoun")
                    or _sign(fact.verb, reg, strict=True) != -1):
                continue
            fact = CollectionClaim(fact.provenance, fact.subject, fact.verb, "unmarked",
                                   fact.dobj, entity_ref=fact.subject_ref)
            args = "unmarked", None, fact.measure, "", "synth/collection"
        else:
            continue
        for result in _project(fact, store, reg, log, *args, evidence=evidence):
            store.admit(result)


def _requested_sites(ctx):
    if not ctx.question:
        return []
    return [(unit.features.get("lemma"), reference_from_unit(ob.target))
            for unit in ctx.question.units if unit.sense() == "preposition"
            and ctx.reg.unit_in_category(unit, "spatial_location_preposition")
            for ob in unit.obligations() if ob.need == "object" and hasattr(ob.target, "features")
            and not ctx.reg.unit_in_category(ob.target, "aggregate")]


def supplement_to_group(ctx, owner, measure):
    """A separately labelled supplement can be added even if both counts coincide."""
    if owner is None:
        return False
    groups = [g for g in ctx.store.by_kind(GroupTotal)
              if g.members is None and not g.restricted and g.measure == measure
              and g.scope in (None, owner.head) and g.provenance.source == "synth/distributive-container-total"]
    if len(groups) != 1:
        return False
    states = [q for q in ctx.store.by_kind(Quantity) if q.is_state and q.entity_ref == owner]
    supplements = [q for q in states if q.measure.split("[", 1)[0] == measure]
    if len(supplements) != 1 or not ctx.reg.word_in_category(
            supplements[0].measure_qualifier or "", "supplemental_amount_attribute"):
        return False
    return any(container.measure_qualifier == measure
               and any(rate.entity == container.measure and rate.measure == measure
                       and rate.provenance.distributive for rate in ctx.store.by_kind(Quantity))
               for container in states)


@evidence_selector(Evidence(
    (),
    ("CollectionClaim", "GroupTotal", "Quantity", "RegionEvidence"),
    guards=("qualified-relative", "stock-comparison"),
))
def collection_answer(ctx, measure=None):
    """Prevent an ordinary fold from presenting a partial balance as a total."""
    from .answer import Answer, AnswerProof, ProofStep, SemanticNode
    from .consumers.stated import decline
    field = ctx.log.collections
    verb = ctx.query.get("verb", "")
    measure = measure or ctx.query["measure"]
    owner = ctx.query_reference()
    if not owner:
        return None
    state = ctx.reg.word_in_category(verb, "state")
    if state and any(q.key() in field.event_only and q.entity_ref == owner
                     and q.measure == measure for q in ctx.store.by_kind(Quantity)):
        return decline("Selection from existing stock cannot establish an additional acquisition")
    if state and any(q.key() in field.collective_sources and q.entity_ref == owner
                     and q.measure == measure for q in ctx.store.by_kind(Quantity)):
        return decline("A shared activity does not allocate a loss to any one holder")
    for (holder, item, sentence), reason in field.blocked.items():
        if holder == owner and item == measure and (state or any(
                r.identity.sentence == sentence and r.identity.verb == verb for r in field.rows)):
            if reason in field.choices:
                reason = field.choices[reason].anchor
            return decline(reason)
    if ((field.derivations or field.balances) and _requested_sites(ctx)
            and ((owner, measure) in field.balances or any(
                q.entity_ref == owner and q.measure == measure and q.key() in field.derivations
                for q in ctx.store.by_kind(Quantity)))):
        return decline("No matching location is established for the selection")
    if substance := ctx.query.get("measure_substance"):
        from .model import RegionEvidence
        for q in ctx.store.by_kind(Quantity):
            if (q.entity_ref == owner and q.measure == measure and q.measure_qualifier == substance
                    and (state or q.verb == verb) and q.provenance.source == "synth/fraction"):
                for source in field.derivations.get(q.key(), ()):
                    if isinstance(source, RegionEvidence) and source.unit == measure and source.material == substance:
                        ctx.log.consumed_component_keys.add(source.key())
    if not state or ctx.query.get("measure_qualifier"):
        return None
    balance = field.balances.get((owner, measure))
    if balance:
        sentence, value = balance
        if any(q.entity_ref == owner and q.measure == measure for q in ctx.store.by_kind(Quantity)):
            return decline("The complement has a competing quantity")
        evidence = tuple(c for c in ctx.store.by_kind(CollectionClaim) if c.provenance.sentence == sentence)
        node = SemanticNode("collection-remainder", (("holder", owner.head), ("measure", measure)))
        reason = "The exhaustive exclusion fixes the remainder independently of the opening count."
        return Answer("number", value, reason, AnswerProof(node, (
            ProofStep("inference/collection-complement", node, evidence, reason),)))
    if has_stock_links(ctx.store) or ctx.query.get("time"):
        return None
    states = [row for row in field.rows if row.identity.holders == (owner,)
              and row.identity.measure == measure and ctx.reg.word_in_category(row.identity.verb, "state")
              and row.identity.basis == "restricted"]
    if not states or ctx.query.get("place") or ctx.query.get("place_fallback_entity") or ctx.query.get("evidence_site"):
        return None
    if any(r.identity.site and any(place.head == owner.head for _, place in r.identity.site) for r in states):
        return None
    holdings = [q for q in ctx.store.by_kind(Quantity) if q.is_state and q.entity_ref == owner
                and q.measure.split("[", 1)[0] == measure]
    if any(q.provenance.scope and q.provenance.scope.site for q in holdings):
        # The comparison resolver already retains each operand's precise site.
        return None
    if not holdings or any(not q.measure_qualifier and not any(
            r.identity.sentence == q.provenance.sentence and r.identity.site for r in states)
            for q in holdings):
        return None
    qualifiers = [q.measure_qualifier or q.measure.partition("[")[2].rstrip("]") for q in holdings]
    sites = {row.identity.site for row in states if row.identity.site}
    if sites and ctx.question:
        requested = _requested_sites(ctx)
        if requested:
            if not any(item in site for item in requested for site in sites):
                return decline("The location differs from the requested collection")
            return None
    if len(holdings) > 1:
        if not any(qualifiers) and len({q.provenance.sentence for q in holdings}) == 1:
            return None
        if not disjoint_classes(qualifiers, ctx.reg, measure):
            return decline("The descriptions do not establish disjoint classes")
        if len({row.identity.site for row in states}) > 1:
            return decline("These quantities have different spatial restrictions")
    elif not sites and supplement_to_group(ctx, owner, measure):
        return None
    elif not sites and qualifiers[0] and ctx.reg.word_in_category(qualifiers[0], "noun"):
        # An attributive noun supplies a compound item name. The existing
        # item-class resolver checks competing descriptions independently.
        return None
    elif ctx.reg.collection_reading != "word-problem":
        return decline("The stated class or location does not establish an unrestricted total")
    field.convention = tuple(sorted({q.provenance.sentence for q in holdings}))
    return None


def disjoint_classes(qualifiers, reg, measure):
    """Check the classification axis in the context of the counted noun."""
    if len(qualifiers) < 2 or not all(qualifiers) or len(set(qualifiers)) != len(qualifiers):
        return False
    if reg.share_attribute_family(qualifiers):
        return True
    # A word can describe both appearance and composition. The governing
    # noun may license only one of those readings.
    axes = [{axis for axis, _ in reg.attribute_compatibility_pairs(q, measure)} for q in qualifiers]
    if len(set.intersection(*axes)) == 1:
        return True
    return all(reg.category_terms_disjoint(left, right)
               for i, left in enumerate(qualifiers) for right in qualifiers[i + 1:])


def explain_collection(answer, query, store, log, reg):
    from .answer import AnswerAssumption, AnswerProof, ProofStep, SemanticNode
    field = log.collections
    if not field or not answer.committed or query.get("consumer") not in ("single-entity", "single-entity-elided-measure"):
        return answer
    if field.convention:
        assumption = AnswerAssumption(
            "complete-reported-collection",
            "The reported holdings exhaust the requested collection and the listed classes do not overlap.",
            field.convention, policy="collection_reading" if reg.collection_reading != "ordinary"
            else "assumption_reading",
        )
        answer.assumptions = (*answer.assumptions, assumption)
    for q in store.by_kind(Quantity):
        if q.key() in field.collective_sources and q.entity == query.get("entity") and q.verb == query.get("verb"):
            answer.assumptions = (*answer.assumptions, AnswerAssumption(
                "shared-acquired-collection", "The separate acquisition events supplied a shared collection.",
                field.collective_sources[q.key()], policy="collection_reading"))
    if answer.proof and field.derivations:
        # Retain existing event-selection proof steps and cite the antecedent
        # evidence of every projected quantity actually used by that proof.
        def expand(step):
            evidence = []
            for fact in step.evidence:
                for source in (*field.derivations.get(fact.key(), ()), fact):
                    if source not in evidence:
                        evidence.append(source)
            return replace(step, evidence=tuple(evidence))
        answer.proof = replace(answer.proof, steps=tuple(map(expand, answer.proof.steps)))
    if answer.proof or not query.get("measure") or query.get("start_state") == "true":
        return answer
    state = reg.word_in_category(query.get("verb", ""), "state")
    evidence = []
    for q in store.by_kind(Quantity):
        if (q.entity != query.get("entity") or q.measure != query.get("measure")
                or not state and q.verb != query.get("verb")):
            continue
        if q.provenance.source in {"synth/collection", "synth/fraction", "synth/rest"}:
            evidence.extend(f for f in field.derivations.get(q.key(), ()) if f not in evidence)
        evidence.append(q)
    if not any(isinstance(q, Quantity) and q.provenance.source in
               {"synth/collection", "synth/fraction", "synth/rest"} for q in evidence):
        return answer
    node = SemanticNode("collection-quantity", (("holder", query["entity"]), ("measure", query["measure"]),
                                                ("value", answer.value)))
    answer.proof = AnswerProof(node, (ProofStep("inference/collection-quantity", node, tuple(evidence),
                                                answer.reason),))
    return answer


def has_stock_links(store):
    from .model import BatchEvidence
    return any(row.kind in {"qualified-relative", "stock-comparison"}
               for row in store.by_kind(BatchEvidence))
