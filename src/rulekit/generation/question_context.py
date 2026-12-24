"""Generate and certify a premise governed by a single complete ask."""

from dataclasses import replace

from ..data.schemas import declared_match_tokens
from ..kernel.engine import solve
from ..kernel.model import Quantity
from ..kernel.patterns import SKIPPABLE_SENSES, _slot_value, match_ask
from .fillers import GenerationError


def _target(rule, doc, reg):
    from .sample import _premise_match_results, review_occurrences

    matches = _premise_match_results(doc.rule_results.get(0, []))
    hits, shadowed = review_occurrences([m for m in matches if m.match.rule.id == rule.id], matches, reg)
    if len(hits) != 1 or shadowed:
        raise GenerationError("question context needs a unique surviving premise")
    hit, = hits
    rows = [f for f in doc.store.by_kind(Quantity)
            if f.provenance.source == rule.id and f.provenance.sentence == 0]
    if (not rows or len(rows) != len(hit.facts) or any(f not in rows for f in hit.facts)
            or len({q.entity_ref for q in rows}) != 1 or len({q.measure for q in rows}) != len(rows)):
        raise GenerationError("question context needs every distinct count on one holder")
    return hit.match, rows


def _links(plan, match, rows):
    links = {slot: _slot_value(match.slots[target], None) for slot, target in plan.identities.items()}
    for slot, rank in plan.measures.items():
        extreme = (max if rank == "largest" else min)(q.value for q in rows)
        selected = [q.measure for q in rows if q.value == extreme]
        if len(selected) != 1:
            raise GenerationError("question context needs a unique ranked measure")
        links[slot] = selected[0]
    return links


def compose_question(project, rule, sentence, doc, rng):
    from .ask_generation import _realize_ask

    plan = rule.generation_context.question
    target, rows = _target(rule, doc, project.registry)
    ask = next(a for a in project.registry.asks if a.id == plan.rule_id)
    # Use the actual premise domain for linked entities. This does not
    # widen the ask's standalone sampling preferences or its reader.
    tokens = declared_match_tokens(rule.match)
    categories = {**ask.generation.slot_categories,
                  **{slot: tokens[name].cat for slot, name in plan.identities.items()}}
    ask = ask.model_copy(update={"generation": ask.generation.model_copy(update={"slot_categories": categories})})
    question, _ = _realize_ask(project, ask, rng, {**plan.bindings, **_links(plan, target, rows)})
    return sentence.removesuffix(".") + ", " + question[:1].lower() + question[1:]


def verify_question(project, rule, sentence):
    """Use the normal splitter, admission and answer path for generation and replay."""
    reg = project.registry
    plan = rule.generation_context.question
    result = solve(sentence, reg)
    if (len(result.premises) != 1 or not result.assumptions or result.question is None
            or not result.answer.committed or result.deficiencies() or not result.store.clean):
        raise GenerationError("question context needs a clean, committed local reading")
    target, rows = _target(rule, result.document, reg)
    ask = match_ask(result.question, reg, store=result.store)
    if not ask or ask[0].id != plan.rule_id or not all(q.provenance.assumption for q in rows):
        raise GenerationError("question context lost the declared ask or assumption scope")
    for reading, match in ((result.premises[0], target), (result.question, ask[2])):
        if any(u.uid not in match.consumed and u.sense() not in SKIPPABLE_SENSES for u in reading.units):
            raise GenerationError("question context omitted meaningful content")
    slots = ask[2].slots
    if any(slot not in slots or _slot_value(slots[slot], None) != value
           for slot, value in _links(plan, target, rows).items()):
        raise GenerationError("question context lost a linked identity")
    if any(slot not in slots or slots[slot].surface.casefold() != value.casefold()
           for slot, value in plan.bindings.items()):
        raise GenerationError("question context changed an ask binding")
    without = replace(reg, rules=tuple(r for r in reg.rules if r.id != rule.id),
                      fingerprint=f"{reg.fingerprint}-without-{rule.id}")
    if (solve(result.question.text, reg, tracing=False).answer.committed
            or solve(sentence, without, tracing=False).answer.committed):
        raise GenerationError("the ask can be answered independently of the target premise")
    return result.premises[0], result.document
