"""Commit defeasible inferences only for the current question and its evidence."""

from dataclasses import replace
from hashlib import sha256
import json

from ..data.schemas import AssumptionSource, InferenceScope
from .answer import (
    Answer, AnswerAssumption, AnswerProof, ClarificationOption, ClarificationRequest, ProofStep, SemanticNode,
)


def opening_assumption(events):
    accounts = dict.fromkeys((q.entity, q.measure) for q in events)
    names = ", ".join(f"{holder} ({measure})" for holder, measure in accounts)
    return AnswerAssumption(
        "zero-opening-balance", f"The starting balance for {names} was zero before the stated events.",
        tuple(sorted({q.provenance.sentence for q in events})),
    )


def assumption_source(row, log):
    def first(*names):
        for name in names:
            value = getattr(row, name, None)
            if isinstance(value, str) and value:
                return value
        return None

    ref = getattr(row, "entity_ref", None)
    provenance = row.provenance
    event = provenance.attribution
    if not ref and event:
        ref = event.actor or event.subject
    period = event.period.display() if event and event.period else first("time", "period", "day")
    times = log.event_times.get(row.key(), ())
    if len(times) == 1:
        period = times[0].marker
    if not period and provenance.temporal:
        period = provenance.temporal.label
    site = event.site.display() if event and event.site else first("site", "place", "destination")
    sites = log.account_sites.get(provenance.sentence, ())
    if not site and len(sites) == 1:
        site = sites[0].display()
    kind = first("kind") or type(row).__name__
    if kind == "per-person-consumption":
        period = row.marker
    if kind == "census-count" and row.container:
        site = f"{row.attribute} {row.container}"
    members = getattr(row, "scope", None)
    details = tuple(m for m in members if isinstance(m, str)) if isinstance(members, tuple) else ()
    value = getattr(row, "value", None)
    position = getattr(row, "position", getattr(row, "event_position", None))
    if isinstance(position, tuple) and len(position) == 2:
        position = position[1]
    return AssumptionSource(
        sentence=provenance.sentence, source=provenance.source,
        kind=kind, details=details,
        position=position if isinstance(position, int) else None,
        participant=ref.display() if ref else first("entity", "subject", "actor"),
        recipient=event.recipient.display() if event and event.recipient else None,
        action=first("verb", "predicate") or (event.predicate if event else None)
        or provenance.temporal_perspective or None,
        item=first("item", "member", "container", "resource", "material"),
        measure=first("measure", "unit"),
        amount=value if isinstance(value, (int, float)) else None,
        period=period, site=site,
        conditional=bool(provenance.assumption),
    )


def _scope(item, rows, ask, question, log):
    if item.scope is not None:
        return item.scope
    sources = []
    for index in item.sentences:
        matches = [row for row in rows if row.provenance.sentence == index]
        sources.extend(assumption_source(row, log) for row in matches)
        if not matches:
            # A frame or a question can supply a restriction without emitting a fact.
            role = "question" if index == question.sentence_index else "frame"
            sources.append(AssumptionSource(sentence=index, source=role, kind=role))
    return InferenceScope(ask=ask[0].id, question=question.sentence_index,
                          activity=ask[1]["consumer"], sources=tuple(sources))


def _proof(answer, items, rows, ask):
    if answer.proof and answer.proof.query.kind != "projection":
        return answer.proof
    target = SemanticNode("projection", (("ask", ask[0].id), ("value", answer.value)))
    steps = []
    for item in items:
        evidence = tuple(row for row in rows if row.provenance.sentence in item.sentences)
        node = SemanticNode("interpretation", (("id", item.id), ("origin", item.origin)))
        steps.append(ProofStep("interpretation/" + item.id, node, evidence, item.description))
    if answer.proof:
        # Preserve the actual arithmetic and its sources when adding the
        # interpretation chosen by the current reading.
        return replace(answer.proof, steps=(*steps, *answer.proof.steps))
    steps.append(ProofStep(ask[1]["consumer"], target, (), answer.reason))
    return AnswerProof(target, tuple(steps))


_PREFIX = "confirm-assumptions/"


def alternatives(ctx, prompt, candidates):
    """Bind each choice to its question, evidence, project and alternative set."""
    payload = [ctx.reg.choice_fingerprint, ctx.log.reading_context,
               [r.text for r in (*ctx.premises, ctx.question)], prompt, candidates]
    identity = sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    options = tuple(ClarificationOption(
        f"{key}/{identity}", label, description,
        SemanticNode("interpretation", (("choice", key),)),
    ) for key, label, description in candidates)
    selected = next((o.id for o in options if o.id == ctx.interpretation), None)
    return ClarificationRequest(prompt, options, selected=selected)


def prior_selection(choice):
    """Repeat an earlier, independent disambiguation when confirming its assumptions."""
    if choice and choice.startswith(_PREFIX):
        return choice[len(_PREFIX):].partition("/")[2] or None
    return choice


def apply_policy(answer, ask, premises, question, store, reg, choice, log):
    """Run after accounting guards. A confirmation cannot turn a failed reading into a fact."""
    confirming = bool(choice and choice.startswith(_PREFIX))
    if not answer.committed:
        return answer
    if not answer.assumptions:
        return Answer("decline", None, "the selected assumption no longer applies") if confirming else answer

    items = []
    for item in answer.assumptions:
        scope = _scope(item, store.facts, ask, question, log)
        selected = answer.clarification and answer.clarification.selected == item.id
        items.append(replace(item, scope=scope, origin="confirmed" if selected else item.origin))

    # Preserve the purchase and retention readers' independent decisions.
    pending = [a for a in items if a.policy not in ("purchase_reading", "retention_reading", "collection_reading")
               and a.origin != "confirmed"]
    if pending and (reg.assumption_reading == "ordinary" or confirming or choice == "review-assumptions"):
        prior = prior_selection(choice)
        if prior == "review-assumptions":
            prior = None
        payload = [reg.choice_fingerprint, log.reading_context, [r.text for r in (*premises, question)], prior,
                   [(a.id, a.description, a.scope.model_dump(mode="json")) for a in pending]]
        identity = sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        key = _PREFIX + identity + ("/" + prior if prior else "")
        detail = " ".join(a.description for a in pending)
        prompt = "Can this calculation use the following assumptions for this question?"
        option = ClarificationOption(key, "Confirm for this question", detail,
                                     SemanticNode("interpretation", (("ask", ask[0].id),)))
        request = ClarificationRequest(prompt, (option,), selected=key if choice == key else None)
        if not request.selected:
            return Answer("decline", None, prompt, clarification=request)
        items = [replace(item, origin="confirmed") if item in pending else item for item in items]
        answer = replace(answer, clarification=request)
    elif confirming:
        return Answer("decline", None, "the selected assumption no longer applies")
    return replace(answer, assumptions=tuple(items), proof=_proof(answer, items, store.facts, ask))
