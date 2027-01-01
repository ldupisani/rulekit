"""Source ownership for one question. No cross-document resolution cache."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Clause:
    # Half-open character offsets in Frame.source, independent of proof order.
    start: int
    end: int
    sentence: int
    reader: str
    kind: str
    role: str
    status: str
    connector: str = ""
    fields: tuple = ()
    bindings: tuple = ()
    borrowed: tuple = ()
    units: tuple = ()

    def record(self, source):
        return dict(span=[self.start, self.end], text=source[self.start:self.end],
                    sentence=self.sentence, reader=self.reader, kind=self.kind,
                    role=self.role, status=self.status, connector=self.connector,
                    fields=dict(self.fields), bindings=dict(self.bindings),
                    borrowed=dict(self.borrowed), units=list(self.units))


@dataclass(frozen=True)
class Frame:
    source: str
    sentence: int
    ask: str
    core: str
    query: tuple
    clauses: tuple[Clause, ...]
    failure: str = ""
    original: str = ""
    owners: tuple = ()

    def owns(self, provenance):
        return provenance.assumption and any(p is provenance for p in self.owners)

    def project(self):
        """Compatibility view for flat consumers. Never admit inputs to the store."""
        query = dict(self.query)
        for clause in self.clauses:
            query.update(clause.fields)
        return query

    def record(self):
        return dict(source=self.source, original=self.original, sentence=self.sentence, ask=self.ask,
                    core=self.core, query=dict(self.query), failure=self.failure,
                    clauses=[c.record(self.source) for c in self.clauses])


def _flat(value):
    return value if isinstance(value, tuple) else (value,)


def _bindings(slots, names):
    """Retain written and resolved identity, including controlled arguments."""
    from .models.core import Unit

    for name in names:
        if name not in slots:
            continue
        units = _flat(slots[name])
        targets = [target for u in units for o in u.obligations() if o.need == "refers"
                   for target in _flat(o.target) if isinstance(target, Unit)]
        yield name, {"surface": " ".join(u.written for u in units),
                     "units": [u.uid for u in units],
                     "references": [target.written for target in targets]}


def _inline(spec, question, match, query, offset):
    slots = match.slots
    if spec.when_bound and spec.when_bound not in slots:
        return None
    if spec.dimensions:
        units = [u for u in question.units if "value" in u.features]
        if not units:
            return None  # document-scoped formula with no local inputs
    else:
        units = [u for name in spec.anchors if name in slots for u in _flat(slots[name])]
    if not units:
        raise ValueError("the declared question evidence has no bound source")
    start = min(w.offset for u in units for w in u.words)
    end = max(w.offset + len(w.source or w.surface) for u in units for w in u.words)
    if spec.through_end:
        end = len(question.text.rstrip("?. "))
    connector = ""
    if spec.connector:
        preceding = [u for u in question.units if u.words[0].offset < start
                     and u.surface.casefold() == spec.connector.casefold()]
        if preceding:
            start = preceding[-1].words[0].offset
            connector = preceding[-1].written
    if spec.connector_slot:
        connector = slots[spec.connector_slot].written
    if spec.initial_connector:
        start = question.units[0].words[0].offset
        connector = question.units[0].written
    selected = [u for u in question.units if start <= u.words[0].offset < end]
    names = [k for k, v in slots.items() if any(u in selected for u in _flat(v))]
    return Clause(start + offset, end + offset, question.sentence_index, match.rule.id,
                  spec.kind, spec.role, spec.status, connector,
                  tuple((k, query[k]) for k in spec.fields if k in query),
                  tuple(_bindings(slots, names)), tuple(_bindings(slots, spec.borrow)),
                  tuple(u.uid for u in selected))


def _population_candidates(document, kind, member):
    """Recover admitted plural source occurrences, never a singular member or a co-object."""
    from . import deixis
    from .model import BatchEvidence
    from .reference_identity import constrains, reference_from_unit

    identity = reference_from_unit(member)
    for row in document.store.by_kind(BatchEvidence):
        if (row.kind != kind or row.provenance.assumption or row.value <= 1
                or not row.entity_ref or not constrains(identity, row.entity_ref)):
            continue
        for reading in document.readings:
            if reading.sentence_index != row.provenance.sentence:
                continue
            for unit in reading.units:
                if (unit.span[0] == row.position and unit.features.get("number") == "plural"
                        and reference_from_unit(unit) == row.entity_ref):
                    yield deixis.Referent(deixis.DISCOURSE, (kind, reading.sentence_index, unit.uid),
                                          unit, reading.sentence_index, unit.span)


def bind_controls(question, selected, reg, journal, document):
    """Resolve grammar-controlled references only on the real winning match."""
    from . import deixis
    from .model import Obligation, Unit
    from .reference_bindings import compatible_mentions, personal_form

    rule, _, match = selected
    for spec in rule.local_evidence:
        if spec.when_bound and spec.when_bound not in match.slots:
            continue
        for name in (*spec.links, *spec.population_links):
            population = spec.population_links.get(name)
            target = population[1] if population else spec.links[name]
            unit, host = match.slots.get(name), match.slots.get(target)
            if not isinstance(unit, Unit) or unit.sense() != "pronoun":
                continue
            if not isinstance(host, Unit):
                return False

            def agrees(candidate, _origin):
                if personal_form(unit, reg) and not population and not compatible_mentions(
                        candidate.payload, [unit.surface], reg, (*document.readings, question), personal=True):
                    return False
                return all(o.target is candidate.payload for o in unit.obligations()
                           if o.need == "refers" and o.target is not None)

            candidates = (_population_candidates(document, population[0], host) if population else
                          [deixis.Referent(deixis.DISCOURSE, (target, host.written), host,
                                           question.sentence_index, host.span)])
            winner = deixis.resolve(candidates, deixis.Origo(question.sentence_index, unit.span),
                                    filters=[agrees], source=rule.id, journal=journal)
            if winner is None:
                return False
            host = winner.payload
            updated = [Obligation(o.role, o.need, host, o.optional) if o.need == "refers" else o
                       for o in unit.obligations()]
            question.record("question-reference", unit, {"obligations": updated},
                            f"{name} refers to the governing {target}", rule_id=rule.id)
    return True


def bind_attached_subject(reading, selected, reg, journal=None, *, host=None):
    """Only a declared nominal argument can control an attached subject.

    Called on disposable readings during routing and independently on the
    actual units before admission. The final frame checks the link again.
    """
    from . import deixis
    from .model import Obligation, Unit
    from .reference_identity import reference_from_unit

    if not selected or not selected[0].question_subject or len(reading.units) < 2:
        return
    ask, _, match = selected
    target = match.slots.get(ask.question_subject)
    if not isinstance(target, Unit) or target.sense() != "noun":
        return
    unit, head = reading.units[:2]
    relative = unit.sense() == "complementizer" and unit.surface.casefold() == "that"
    if not relative and not (unit.sense() == "pronoun"
                             and reg.unit_in_category(unit, "nonpersonal_subject_pronoun")):
        return
    if head.sense() != "verb" or not any(o.need == "subject" and o.target in (None, unit)
                                         for o in head.obligations()):
        return
    identity = reference_from_unit(target)
    if (not identity.resolved or target.features.get("number") != "singular"
            or any(o.need == "refers" and o.met and o.target is not target for o in unit.obligations())):
        return
    sentence = host.sentence_index if host else reading.sentence_index
    ref = deixis.Referent(deixis.DISCOURSE, identity.binding_key(), target, sentence, target.span)
    winner = deixis.resolve([ref], deixis.Origo(reading.sentence_index, unit.span),
                            journal=journal, source=ask.id)
    if winner is None:
        return
    updates = {"obligations": [Obligation("pronoun", "refers", winner.payload)]}
    if relative:
        updates.update(senses=["pronoun"], number="singular", relative_subject=True)
    reading.record("question-reference", unit, updates,
                   f"subject refers to the governing {ask.question_subject}", rule_id=ask.id)
    if any(o.need == "subject" and not o.met for o in head.obligations()):
        links = [Obligation(o.role, o.need, unit, o.optional) if o.need == "subject" else o
                 for o in head.obligations()]
        reading.record("bind", head, {"obligations": links}, "attached subject", rule_id=ask.id)


def _operand_inputs(question, ask):
    """Preserve exact character ranges for inline data and formal notation."""
    p = question.calculation
    fields = dict(p.fields)
    status = fields.get("scope", "specified")
    return tuple(
        Clause(
            a,
            b,
            question.sentence_index,
            ask.id,
            p.kind,
            "input" if status == "specified" else "condition",
            status,
            fields=((k, fields[k]),),
        )
        for k, a, b in p.spans
        if k
        not in (
            "target",
            "actor",
            "figure",
            "owner",
            "requested",
            "action",
            "ref",
            "first",
            "second",
            "groupRef",
            "fn",
            "universe",
            "family",
            "variable",
            "display",
        )
    )


def _operand_clause(row):
    local = dict(row.fields)
    link = local.get("link", "conditional")
    role = local.get("controller")
    return Clause(
        row.start, row.end, row.provenance.sentence, row.provenance.source,
        row.kind, "condition" if link == "conditional" else "input",
        "hypothetical" if link == "conditional" else "specified",
        connector=link, fields=row.fields,
        borrowed=((role, local[role]),) if role else (),
    )


def bind_frame(source, question, selected, document):
    """Bind after the final ask selection. Structural matches have no authority."""
    typed = question.calculation if selected else None
    local = [p for p in document.readings if p.assumption]
    ask, query, match = selected if selected else (None, {}, None)
    specs = ask.local_evidence if ask else ()
    if not local and not specs and not typed:
        return None
    core = question.text.rstrip("?. ")
    offset = source.rfind(core)
    clauses = list(_operand_inputs(question, ask)) if typed else []
    failure = ""
    owners = []
    cursor = 0
    for reading in local:
        sentence = reading.sentence_index
        suffix = reading.question_host is question
        if suffix:
            cursor = max(cursor, offset + len(core))
        body = reading.text.rstrip(". ")
        start = (source.lower().find(body.lower(), cursor) if suffix
                 else source.lower().rfind(body.lower(), cursor, offset))
        end = start + len(body)
        if start < 0:
            # Some older coordinated readers restore an elided subject.
            # Do not give restored words a fabricated position.
            start = end = -1
        prefix = source[cursor:start].strip().rstrip(",").split() if start >= 0 else []
        cursor = max(cursor, end)
        hits = [h for h in document.rule_results.get(sentence, ()) if h.facts]
        facts = [f for f in document.store.facts if f.provenance.sentence == sentence
                 and f.provenance.assumption]
        if typed and reading.declaration:
            # Only the admitted assertion of the selected host can license
            # this condition, never a sibling reading of the same words.
            row = reading.declaration
            if row not in facts or reading.question_host is not question:
                failure = "the operand has no compatible governing ask"
                continue
            owners.append(row.provenance)
            clauses.append(_operand_clause(row))
            continue
        owners.extend(f.provenance for f in facts)
        rule = hits[0].match.rule if hits else None
        required = [h for h in hits if h.match.rule.question_consumers]
        retained_hit = next(
            (h for h in hits
             if h.match.rule.question_assumption == "retained"
             and reading.attachment_reader
             and h.match.rule.id == reading.attachment_reader),
            None,
        )
        if retained_hit is not None and any(
            f.provenance.source == retained_hit.match.rule.id for f in facts
        ):
            rule = retained_hit.match.rule
        elif required or reading.attachment_reader:
            if (len(required) != 1 or query.get("consumer") not in required[0].match.rule.question_consumers
                    or reading.attachment_reader and required[0].match.rule.id != reading.attachment_reader
                    or not any(f.provenance.source == required[0].match.rule.id for f in facts)):
                failure = "the scoped condition needs a unique compatible premise and governing ask"
            else:
                rule = required[0].match.rule
        reader = rule.id if rule else (facts[0].provenance.source if facts else "")
        kinds = dict.fromkeys(getattr(f, "kind", "") or type(f).__name__ for f in facts)
        hit = next((h for h in hits if h.match.rule == rule), None)
        bindings = tuple(_bindings(hit.match.slots, hit.match.slots)) if hit else ()
        borrowed = ()
        subject = reading.units[0] if reading.attachment_reader and reading.units else None
        relative = subject and subject.features.get("relative_subject")
        if subject and ask and ask.question_subject and subject.sense() == "pronoun":
            target = match.slots.get(ask.question_subject)
            if target is None or not any(o.need == "refers" and o.target is target
                                         for o in subject.obligations()):
                failure = "the attached subject does not identify the governing referent"
            borrowed = tuple(_bindings(match.slots, [ask.question_subject]))
        clauses.append(Clause(start, end, sentence, reader, "+".join(kinds),
                              rule.question_role if rule else "condition",
                              "specified" if relative else "hypothetical",
                              subject.written if relative else (prefix[-1] if prefix else ""),
                              bindings=bindings, borrowed=borrowed,
                              units=tuple(hit.match.consumed) if hit else ()))
    owned = set()
    for spec in specs:
        try:
            clause = _inline(spec, question, match, query, offset)
        except ValueError as exc:
            failure = str(exc)
            continue
        if clause:
            if owned.intersection(clause.units):
                failure = "two question clauses claim the same evidence"
            owned.update(clause.units)
            clauses.append(clause)
    if typed:
        # Typed arguments already have exact offsets. Retain the complete
        # host for replay, including its formal operator and inline inputs.
        arguments = {name for c in clauses if c.sentence == question.sentence_index
                     for name, _ in c.fields}
        return Frame(source, question.sentence_index, ask.id, question.text,
                     tuple((k, v) for k, v in query.items() if k not in arguments),
                     tuple(sorted(clauses, key=lambda c: c.start)), failure, owners=tuple(owners))
    if not clauses and not failure:
        return None
    fields = {name for c in clauses for name, _ in c.fields}
    ordered = tuple(sorted(clauses, key=lambda c: c.start))
    # Preserve the grammatical host in the Reading for replay and source
    # accounting. The normalized display is never fed back into the parser.
    display = question.text
    for clause in reversed(ordered):
        if clause.sentence == question.sentence_index and clause.role != "input":
            a, b = clause.start - offset, clause.end - offset
            display = display[:a].rstrip(", ") + display[b:].lstrip(", ")
    first = min([offset, *(c.start for c in ordered if c.start >= 0)])
    if first < offset and ordered[0].connector:
        first = len(source[:first].rstrip()) - len(ordered[0].connector)
    return Frame(source, question.sentence_index, ask.id if ask else "", display,
                 tuple((k, v) for k, v in query.items() if k not in fields),
                 ordered, failure, source[max(first, 0):], tuple(owners))
