"""Generate linked slot assignments, then check them in the ordinary document.

A construction only supplies surface forms. It cannot assert facts or populate
a query. Even a clean, committed reading is rejected if the intended sources
were masked, a requested binding changed, or a step was dispensable.
"""
from __future__ import annotations

from collections import Counter
import re

from ..data.schemas import declared_match_tokens
from ..kernel.model import Unit
from ..kernel.patterns import _check_where
from ..kernel.reference_bindings import possessor_unit, referent_number
from ..kernel.reference_identity import reference_from_unit
from .fillers import GenerationError, _load_fixtures
from .sample import _binding_key, _fact_json


def _assign(plan, fixtures, rng, locks):
    if len(fixtures.names) < len(plan.names):
        raise GenerationError("not enough distinct project names for the scenario")
    values = dict(zip(plan.names, rng.sample(fixtures.names, len(plan.names)), strict=True))
    for key, domain in plan.domains.items():
        values[key] = str(rng.choice(domain))
    for variants in plan.variants:
        values.update(rng.choice(variants))
    # A user lock on a shared role must reach every occurrence.
    for key, value in locks.items():
        expression = plan.question.get(key, "")
        if re.fullmatch(r"@\w+", expression):
            name = expression[1:]
            if name in plan.names:
                values[name] = value
            elif name in plan.domains and value in map(str, plan.domains[name]):
                values[name] = value
    if len({values[n].casefold() for n in plan.names}) != len(plan.names):
        raise GenerationError("scenario participants must be distinct")
    return values


def _fill(surface, values):
    return re.sub(r"@(\w+)", lambda m: values[m[1]], surface)


def _tokens(sequence, slots, *, continuation=False, include=()):
    """Follow the registered order, alternatives and optional groups."""
    for token in sequence:
        if token.opt:
            # A continuation attaches to an existing head, without the
            # standalone context's extra introductory conjunction.
            selected = len(token.opt) == 1 and token.opt[0].lit in include
            if selected or any(t.slot in slots for t in token.opt if t.slot) or (
                token.generation_include and not continuation
            ):
                yield from _tokens(token.opt, slots, include=include)
        elif token.slot:
            if token.slot not in slots:
                raise GenerationError(f"missing scenario binding for {token.slot}")
            yield slots[token.slot]
        elif token.lit_options:
            yield token.lit_options[0]
        else:
            raise GenerationError("unsupported scenario token")


def _sentence(words, terminal):
    text = re.sub(r" +([.,;:?!])", r"\1", " ".join(words)).rstrip(".?!")
    return text[:1].upper() + text[1:] + terminal


def _premises(plan, rules, values):
    rows = []
    for step in plan.steps:
        slots = {k: _fill(v, values) for k, v in step.slots.items()}
        if step.rule:
            words = list(_tokens(rules[step.rule].match["sentence"], slots, continuation=step.continuation))
        else:
            words = [_fill(t, values) for t in step.fold]
        if step.continuation:
            previous = rows[-1]
            prefix = previous["sentence"].rstrip(".")
            if prefix.endswith(words[0]):
                words.pop(0)
            previous["sentence"] = _sentence([prefix, *words], ".")
            previous["sources"].append((step, slots))
        else:
            rows.append(dict(sentence=_sentence(words, "."), sources=[(step, slots)]))
    return rows


def _possessed_surface(match, reading, head, expected):
    """Check the whole phrase. Two differently owned nouns can share a lemma."""
    possession = reference_from_unit(head)
    owner = possessor_unit(head, reading)
    if (not possession.resolved or owner is None
            or reference_from_unit(owner) != possession.owner):
        raise GenerationError("missing or conflicting possessive reference")
    phrase = head.written
    if head.features.get("owner_ref_uid") is not None:
        if owner.uid not in match.consumed or owner.span[1] + 1 != head.span[0]:
            raise GenerationError("the possessor was not consumed by this match")
        phrase = f"{owner.written} {phrase}"
    if phrase.casefold() != expected.casefold():
        raise GenerationError("scenario changed the possessed phrase")
    return phrase


def _bound_surfaces(project, requested, match, reading):
    from .ask_generation import _match_bindings

    actual = _match_bindings(match)
    tokens = declared_match_tokens(match.rule.match)
    for key, expected in requested.items():
        if key in actual and tokens[key].possessed:
            actual[key] = _possessed_surface(match, reading, match.slots[key], expected)
            continue
        found = actual.get(key)
        if not found or (
            found.casefold() != expected.casefold()
            and _binding_key(found, project.registry) != _binding_key(expected, project.registry)
        ):
            raise GenerationError(f"scenario changed binding for {key}")
    return actual


def _check_sources(project, rules, rows, result):
    if len(result.premises) != len(rows):
        raise GenerationError("the generated document changed sentence boundaries")
    bindings = []
    for row, reading in zip(rows, result.premises, strict=True):
        facts = [fact for fact in result.facts() if fact.provenance.sentence == reading.sentence_index
                 and not fact.provenance.assumption]
        sources = row.pop("sources")
        for step, slots in sources:
            if not step.rule:
                observed = Counter(type(f).__name__ for f in facts if f.provenance.source == "fold")
                if observed != Counter(step.facts):
                    raise GenerationError(f"expected ordinary fold evidence {step.facts}, got {observed}")
                bindings.append({})
                continue
            rule = rules[step.rule]
            matches = result.document.rule_results.get(reading.sentence_index, ())
            match = next((row.match for row in matches if row.match.rule.id == rule.id), None)
            if not match or not any(f.provenance.source == rule.id for f in facts):
                raise GenerationError(f"missing or masked evidence from {rule.id}")
            if not _check_where(rule, match.slots, reading, project.registry, predicates=rule.generation_where):
                raise GenerationError(f"incompatible generation roles for {rule.id}")
            row.setdefault("target_bindings", _bound_surfaces(project, slots, match, reading))
            bindings.append(match.slots)
        target = sources[0][0].rule or "fold"
        source = project.source_index.rules.get(target)
        row.update(text=row["sentence"], target_rule=target, target_status="matched",
                   target_source=source.to_json() if source else None,
                   actual_rule_ids=sorted({f.provenance.source for f in facts}),
                   facts=[_fact_json(f, project) for f in facts], clean_reading=True,
                   grammar_deficiencies=[], scenario_context=True)
    return bindings


def _check_owner_links(plan, match, question, sources):
    for name, (index, slot) in plan.owner_links.items():
        head = match.slots[name]
        owner = possessor_unit(head, question)
        actor = sources[index].get(slot)
        if (owner is None or not isinstance(actor, Unit)
                or reference_from_unit(head).owner != reference_from_unit(actor)
                or not referent_number(owner) or referent_number(owner) != referent_number(actor)):
            raise GenerationError(f"scenario changed the owner of {name}")


def construct_scenario(project, ask, locks, rng, max_attempts, budget, reference_year, interpretation):
    from .ask_generation import (
        _json_value, _premise_set_is_minimal, _try_solve_text,
    )

    plan = ask.generation.scenario
    fixtures = _load_fixtures(project.root)
    rules = {r.id: r for r in project.registry.rules}
    last = "insufficient budget for a complete plan"
    cost = max(1, len(plan.steps))
    for attempt in range(1, min(max_attempts, budget.limit // cost) + 1):
        for _ in range(cost):
            budget.spend()
        try:
            values = _assign(plan, fixtures, rng, locks)
            requested = {k: _fill(v, values) for k, v in plan.question.items()}
            words = list(_tokens(ask.match["question"], requested, include=plan.include))
            words.extend(_fill(t, values) for t in plan.operands)
            terminal = "." if plan.operands or words[-1] == "." else "?"
            question = _sentence(words, terminal)
            rows = _premises(plan, rules, values)
            solved = _try_solve_text(project, rows, question, reference_year=reference_year,
                                     interpretation=interpretation)
            if not solved:
                raise GenerationError("no stable reading")
            text, result = solved
            hit = result.matched_ask(project.registry)
            if not hit or (hit[0].id, hit[0].question_form) != (ask.id, ask.question_form):
                raise GenerationError(f"target masked or missing, winner {hit[0].id if hit else None}")
            actual = _bound_surfaces(project, requested, hit[2], result.question)
            if any(actual.get(k, "").casefold() != v.casefold() for k, v in locks.items()):
                raise GenerationError("scenario conflicts with locked question slots")
            if not _check_where(
                ask, hit[2].slots, result.question, project.registry, predicates=ask.generation.where,
            ):
                raise GenerationError("incompatible question roles")
            if result.store.collisions or result.store.quarantined:
                raise GenerationError("colliding or quarantined evidence")
            if not result.answer.committed or result.deficiencies():
                raise GenerationError(str(result.deficiencies()[:1] or result.answer.reason))
            sources = _check_sources(project, rules, rows, result)
            _check_owner_links(plan, hit[2], result.question, sources)
            if not _premise_set_is_minimal(project, rows, question, result=result,
                                           reference_year=reference_year, interpretation=interpretation):
                raise GenerationError("a supporting step was dispensable")
            return question, requested, actual, _json_value(hit[1]), attempt, rows, result, text, budget.used
        except GenerationError as exc:
            last = str(exc)
    raise GenerationError(f"{ask.id}: no complete scenario after {budget.used} evidence checks. {last}")
