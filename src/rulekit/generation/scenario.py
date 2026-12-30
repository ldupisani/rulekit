"""Generate linked slot assignments, then check them in the ordinary document.

A construction only supplies surface forms. It cannot assert facts or populate
a query. Even a clean, committed reading is rejected if the intended sources
were masked, a requested binding changed, or a step was dispensable.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from itertools import permutations, product
import re

from ..data.schemas import ScenarioPlan, declared_match_tokens
from ..kernel.model import Unit
from ..kernel.patterns import _check_where
from ..kernel.reference_bindings import anaphoric_forms_agree, compatible_mentions, possessor_unit, referent_number
from ..kernel.reference_identity import ReferenceIdentity, reference_from_unit
from .fillers import GenerationError, _expected_indefinite_article, _Filler, _load_fixtures
from .sample import _binding_key, _fact_json


def _with_article(reading, unit, text):
    article = next((u for u in reading.units if u.span[1] + 1 == unit.span[0] and u.sense() == "article"), None)
    return f"{article.written.lower()} {text}" if article else text


def _reviewed_surfaces(plan, joined, rows, reg):
    """Realize the reviewed variables independently of fresh fixture choices."""
    from ..kernel.engine import solve

    values, antecedents = {}, {}
    readings = ()
    if any(mode == "mention" for _, mode in plan.review_bindings.values()):
        readings = solve(" ".join(row["sentence"] for row in rows), reg, tracing=False).premises
        if len(readings) != len(rows):
            raise GenerationError("reviewed document changes sentence boundaries")
    for name, (role, mode) in plan.review_bindings.items():
        raw = joined[role]
        if not isinstance(raw, str):
            raise GenerationError(f"expected a lexical reference for {role}")
        key = raw.casefold()
        if mode == "next_weekday":
            days = {word: attrs["weekday_index"] for word, attrs in reg.attrs.items()
                    if "weekday_index" in attrs and reg.word_in_category(word, "named_weekday")
                    and word not in reg.plural_to_singular}
            cycle = len(set(days.values()))
            following = [d for d in days if key in days and days[d] == (days[key] + 1) % cycle]
            if len(following) != 1 or set(days.values()) != set(range(cycle)):
                raise GenerationError("no unique following calendar day")
            values[name] = following[0].capitalize()
        elif mode == "plural":
            if key not in reg.singular_to_plural:
                raise GenerationError(f"no plural for reviewed {role}")
            values[name] = reg.singular_to_plural[key]
        elif mode == "singular":
            values[name] = reg.plural_to_singular.get(key, key)
        else:
            matches = [(reading, unit) for reading, step in zip(readings, plan.steps, strict=True)
                       if role in step.review_fields for unit in reading.units
                       if unit.sense() in {"name", "noun"} and reference_from_unit(unit).head == key]
            if (not matches or len({reference_from_unit(u) for _, u in matches}) != 1
                    or not reference_from_unit(matches[0][1]).resolved):
                raise GenerationError(f"ambiguous or missing mention for {role}")
            reading, unit = matches[0]
            antecedents[name] = unit
            values[name] = _with_article(reading, unit, unit.written)
    return values, antecedents, readings


def _variant_options(plan, locks, projected, antecedents, readings, joined, reg, rows):
    """Sampling and exhaustive authoring use the same agreement and reference constraints."""
    for variants in plan.variants:
        options = [{**v, **{k: projected[k] for k in v.keys() & projected.keys()}} for v in variants]
        compatible = [variant for variant in options if all(
            variant.get(expr[1:], lock).casefold() == lock.casefold()
            for slot, lock in locks.items() if (expr := plan.question.get(slot, "")).startswith("@")
        )]
        if not compatible:
            raise GenerationError("incompatible locked question roles")
        if joined:
            for name, pronouns in plan.review_pronouns.items():
                if pronouns[0] in variants[0]:
                    compatible = [v for v in compatible if compatible_mentions(
                        antecedents[name], [v[key] for key in pronouns], reg, readings, personal=True)]
                    if not compatible:
                        raise GenerationError(f"no agreeing pronoun forms for {name}")
                    # Agreement only proposes a surface. Keep ambiguous forms
                    # visible to the exhaustive audit. The ordinary document
                    # reader must independently recover the intended identity.
                    target = antecedents[name]
                    ref = reference_from_unit(target)
                    prior = [form for row in rows for form in (row.get("extracted_from") or {}).get(
                        "forms", {}).get(ref.head, [])] if not ref.described else []
                    if prior:
                        preferred = [v for v in compatible if anaphoric_forms_agree(
                            prior + [v[k] for k in pronouns], referent_number(target), reg)]
                        compatible = preferred or compatible
        yield compatible


def _question_variables(plan):
    return {k for expr in plan.question.values() for k in re.findall(r"@(\w+)", expr)}


def reviewed_questions(project, ask, joined, rows):
    """Vary only roles that actually reach this question. Keep correlated choices together."""
    plan = ask.generation.scenario
    reg = project.registry
    projected, antecedents, readings = _reviewed_surfaces(plan, joined, rows, reg)
    used = _question_variables(plan) - projected.keys()
    names = [k for k in plan.names if k in used]
    fields = [k for k in plan.domains if k in used]
    variants = list(_variant_options(plan, {}, projected, antecedents, readings, joined, reg, rows))
    groups = [options for options in variants if used.intersection(options[0])]
    reserved = [projected[n] for n in plan.names if n in projected]
    for people in permutations(_load_fixtures(project.root).names if names else (), len(names)):
        if len({v.casefold() for v in (*people, *reserved)}) != len(people) + len(reserved):
            continue
        for values in product(*(plan.domains[k] for k in fields)):
            for choices in product(*groups):
                assignment = dict(zip(names, people, strict=True))
                assignment.update(zip(fields, map(str, values), strict=True))
                for option in choices:
                    assignment.update(option)
                assignment.update(projected)
                yield question_surface(ask, plan, assignment, reg)[0]


def _assign(plan, fixtures, rng, locks, *, joined=None, reg=None, rows=()):
    projected, antecedents, readings = (_reviewed_surfaces(plan, joined, rows, reg)
                                        if joined else ({}, {}, ()))
    names = [name for name in plan.names if name not in projected]
    if len(fixtures.names) < len(names):
        raise GenerationError("not enough distinct project names for the scenario")
    values = dict(zip(names, rng.sample(fixtures.names, len(names)), strict=True))
    for key, domain in plan.domains.items():
        values[key] = str(rng.choice(domain))
    for compatible in _variant_options(plan, locks, projected, antecedents, readings, joined, reg, rows):
        values.update(rng.choice(compatible))
    values.update(projected)
    # A user lock on a shared role must reach every occurrence.
    for key, value in locks.items():
        expression = plan.question.get(key, "")
        # A quantity may occur within a larger slot such as a duration.
        # Match only the finite domain, never parse arbitrary caller text.
        free = set(re.findall(r"@(\w+)", expression)) & plan.domains.keys()
        if len(free) == 1:
            variable, = free
            options = [str(v) for v in plan.domains[variable]
                       if _fill(expression, {**values, variable: str(v)}).casefold() == value.casefold()]
            if len(options) == 1:
                values[variable] = options[0]
        if re.fullmatch(r"@\w+", expression):
            name = expression[1:]
            if name in projected:
                if projected[name].casefold() != value.casefold():
                    raise GenerationError("locked question conflicts with reviewed evidence")
            elif name in plan.names:
                values[name] = value
            elif name in plan.domains and value in map(str, plan.domains[name]):
                values[name] = value
    if len({values[n].casefold() for n in plan.names}) != len(plan.names):
        raise GenerationError("scenario participants must be distinct")
    return values


def _fill(surface, values):
    return re.sub(r"@(\w+)", lambda m: values[m[1]], surface)


def _tokens(sequence, slots, reg, *, continuation=False, include=()):
    """Follow the registered order, alternatives and optional groups."""
    for index, token in enumerate(sequence):
        if token.opt:
            # A continuation attaches to an existing head, without the
            # standalone context's extra introductory conjunction.
            selected = len(token.opt) == 1 and any(lit in include for lit in token.opt[0].lit_options)
            if selected or any(t.slot in slots for t in token.opt if t.slot) or (
                token.generation_include and not continuation
            ):
                if selected:
                    yield next(lit for lit in token.opt[0].lit_options if lit in include)
                else:
                    yield from _tokens(token.opt, slots, reg, include=include)
        elif token.slot:
            if token.slot not in slots:
                raise GenerationError(f"missing scenario binding for {token.slot}")
            yield slots[token.slot]
        elif token.lit_options:
            literal = token.lit_options[0]
            if (len(token.lit_options) > 1 and reg.word_in_category(literal, "indefinite_article")
                    and index + 1 < len(sequence)):
                following = slots.get(sequence[index + 1].slot)
                if following:
                    article = _expected_indefinite_article(_Filler(following, following.casefold()), reg)
                    if article in token.lit_options:
                        literal = article
            yield literal
        else:
            raise GenerationError("unsupported scenario token")


def _sentence(words, terminal):
    text = re.sub(r" +([.,;:?!])", r"\1", " ".join(words)).rstrip(".?!")
    text = re.sub(r"\s+('s)\b", r"\1", text)
    text = re.sub(r"(?<=\d): +(?=\d)", ":", text)
    return text[:1].upper() + text[1:] + terminal


def _premises(plan, rules, values, rng, reg):
    rows = []
    for step in plan.steps:
        slots = {k: _fill(v, values) for k, v in step.slots.items()}
        if step.subject_forms:
            position = rng.choice(sorted(step.subject_forms))
            subject = rules[step.rule].match["sentence"][0].slot
            slots[subject] = _fill(step.subject_forms[position], values)
            step = step.model_copy(update={"attachment": None if position == "standalone" else position})
        if step.rule:
            words = list(_tokens(rules[step.rule].match["sentence"], slots, reg, continuation=step.continuation, include=step.include))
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
            if step.attachment:
                if rules[step.rule].question_assumption is not True:
                    raise GenerationError("a local step needs an opted-in premise")
                rows[-1]["attachment"] = step.attachment
                rows[-1]["clause"] = words[0][:1] + rows[-1]["sentence"][1:-1]
    return rows


def _possessed_surface(match, reading, head, expected, requested):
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
        # A separately captured determiner has its own slot check. A
        # single possessed slot must still claim the entire phrase.
        if any(match.slots.get(key) is owner and value.casefold() == owner.written.casefold()
               for key, value in requested.items()):
            if expected.casefold() != phrase.casefold():
                raise GenerationError("scenario changed the possessed phrase")
            return phrase
        phrase = f"{owner.written} {phrase}"
    if phrase.casefold() != expected.casefold():
        phrase = _with_article(reading, owner, phrase)
    if phrase.casefold() != expected.casefold():
        raise GenerationError("scenario changed the possessed phrase")
    return phrase


def _bound_surfaces(project, requested, match, reading):
    from .ask_generation import _match_bindings

    actual = _match_bindings(match)
    tokens = declared_match_tokens(match.rule.match)
    for key, expected in requested.items():
        if key in actual and tokens[key].possessed:
            actual[key] = _possessed_surface(match, reading, match.slots[key], expected, requested)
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
                 and fact.provenance.assumption == bool(row.get("attachment"))]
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
            hits = [hit for hit in matches if hit.match.rule.id == rule.id]
            if row.get("validated_review_id"):
                from .explain import _bindings

                hits = [hit for hit in hits if _bindings(hit) == row["target_bindings"]
                        and tuple(hit.match.consumed) == tuple(row["target_units"])]
                if len(hits) != 1:
                    raise GenerationError("reviewed occurrence changed or became ambiguous")
            match = hits[0].match if hits else None
            if not match or not any(f.provenance.source == rule.id for f in facts):
                raise GenerationError(f"missing or masked evidence from {rule.id}")
            emitted = Counter(getattr(f, "kind", None) for f in facts if f.provenance.source == rule.id)
            if Counter(step.requires) - emitted:
                raise GenerationError(f"missing required fact kind from {rule.id}")
            if not _check_where(rule, match.slots, reading, project.registry, predicates=rule.generation_where):
                raise GenerationError(f"incompatible generation roles for {rule.id}")
            if "target_bindings" not in row:
                row["target_bindings"] = _bound_surfaces(project, slots, match, reading)
            bindings.append(match.slots)
        target = sources[0][0].rule or "fold"
        source = project.source_index.rules.get(target)
        row.update(text=row["sentence"], target_rule=target, target_status="matched",
                   target_source=source.to_json() if source else None,
                   actual_rule_ids=sorted({f.provenance.source for f in facts}),
                   facts=[_fact_json(f, project) for f in facts], clean_reading=True,
                   grammar_deficiencies=[], scenario_context=True)
    return bindings


def _check_reviewed_pronouns(plan, match, joined):
    """An agreeing pronoun can still bind to a different participant."""
    for variable, pronouns in plan.review_pronouns.items():
        role, _ = plan.review_bindings[variable]
        expected = joined.get(role + ".reference") or ReferenceIdentity(joined[role].casefold())
        for slot, expression in plan.question.items():
            if not expression.startswith("@") or expression[1:] not in pronouns:
                continue
            actual = match.slots.get(slot)
            if not isinstance(actual, Unit) or reference_from_unit(actual) != expected:
                raise GenerationError(f"question reference {slot} did not resolve to reviewed {role}")


def _unresolved_reason(result):
    """Use the last observed decision for each still-open question mention."""
    question = result.question
    if question is None:
        return None
    missing = {u.span: u.written for u in question.units if any(o.need == "refers" for o in u.unmet())}
    if not missing:
        return None
    journal = result.log.journal
    reasons = {o.origo.span: o.reason for o in journal.observations
               if o.origo.sentence == question.sentence_index and o.origo.span in missing
               and o.source in {"bind-discourse", "bind-reflexive"} and o.reason} if journal else {}
    return ", ".join(f"{word!r} ({reasons.get(span, 'unresolved')})" for span, word in missing.items())


def _check_owner_links(plan, match, question, sources):
    for name, (index, slot) in plan.owner_links.items():
        head = match.slots[name]
        owner = possessor_unit(head, question)
        actor = sources[index].get(slot)
        if (owner is None or not isinstance(actor, Unit)
                or reference_from_unit(head).owner != reference_from_unit(actor)
                or not referent_number(owner) or referent_number(owner) != referent_number(actor)):
            raise GenerationError(f"scenario changed the owner of {name}")


def question_surface(ask, plan, values, reg):
    operands = plan.operands if isinstance(plan, ScenarioPlan) else ()
    requested = {k: _fill(v, values) for k, v in plan.question.items()}
    words = list(_tokens(ask.match["question"], requested, reg, include=plan.include))
    words.extend(_fill(t, values) for t in operands)
    terminal = plan.terminal or ("." if operands or words[-1] == "." else "?")
    return _sentence(words, terminal), requested


def _review_values(step, row):
    """Select fields on the reviewed occurrence only, before any document join."""
    from ..kernel.patterns import _FACT_CLASSES

    if (row.get("target_rule") not in step.review_sources or not row.get("validated_review_id")
            or row.get("target_status") != "matched" or not row.get("clean_reading")
            or not row.get("target_units")
            or row.get("context_before") or row.get("context_after")):
        return None
    facts = [f for f in row["facts"] if f["source"] == row["target_rule"]
             and f["sentence"] == 0 and not (f.get("scope") or {}).get("assumption")]
    if Counter(step.requires) - Counter(f["fields"].get("kind") for f in facts):
        return None
    values = {}
    for role, (kind, field) in step.review_fields.items():
        cls = _FACT_CLASSES.get(kind)
        matches = [f["fields"] for f in facts if field in f["fields"]
                   and (f["fields"].get("kind") == kind or (
                       "kind" not in f["fields"] and cls and cls.__name__ == f["type"]))]
        if len(matches) != 1 or not isinstance(matches[0][field], (str, int, float)) or matches[0][field] == "":
            return None
        value = matches[0][field]
        if identity := matches[0].get(field + "_ref"):
            ref = ReferenceIdentity.from_dict(identity)
            if not ref.resolved or ref.utterance_anchor is not None:
                return None
            values[role + ".reference"] = ref
        values[role] = next((text for text in row["target_bindings"].values()
                             if isinstance(value, str) and text.casefold() == value.casefold()), value)
    return values


def _joined_reviews(plan, pool, reg, budget):
    """Vary candidates within each step while retaining the declared step order."""
    from ..kernel.dimensions import conversion_factor

    by_rule = defaultdict(list)
    for row in pool:
        by_rule[row["target_rule"]].append(row)
    tables = []
    for step in plan.steps:
        candidates = [row for source in step.review_sources for row in by_rule[source]]
        table = [(row, fields) for row in candidates if (fields := _review_values(step, row))]
        if not table:
            reason = "missing replay-valid occurrence"
            if candidates:
                reason = ("reviewed occurrences require surrounding context"
                          if all(r.get("context_before") or r.get("context_after") for r in candidates)
                          else "no independent occurrence satisfies the required evidence fields")
            budget.reject("review join", reason, step.review_sources)
            return
        tables.append(table)

    def agrees(a, b):
        if isinstance(a, str) and isinstance(b, str):
            return a.casefold() == b.casefold() or (
                reg.word_in_category(a, "currency_unit") and reg.word_in_category(b, "currency_unit")
                and conversion_factor(reg, a, b, category="currency_unit") is not None)
        return a == b

    def walk(index, values, rows, used):
        if index == len(tables):
            # Source checks annotate the candidate. A failed combination
            # must leave the shared prefix intact for the next attempt.
            yield values, [dict(row) for row in rows]
            return
        step = plan.steps[index]
        for row, fields in tables[index]:
            rid = row["validated_review_id"]
            if rid in used:
                continue
            differences = sorted({key.removesuffix(".reference") for key in fields.keys() & values.keys()
                                  if not agrees(fields[key], values[key])})
            if differences:
                budget.reject("review join", "incompatible " + ", ".join(differences),
                              [r["target_rule"] for r in (*rows, row)])
                continue
            actual = step.model_copy(update={"rule": row["target_rule"]})
            source = dict(row, sources=[(actual, row["target_bindings"])])
            yield from walk(index + 1, values | fields, [*rows, source], used | {rid})

    yield from walk(0, {}, [], set())


def construct_scenario(project, ask, locks, rng, max_attempts, budget, reference_year, interpretation,
                       *, reviewed_pool=None, diversity=None):
    from .ask_generation import (
        _json_value, _premise_set_is_minimal, _try_solve_text,
    )

    plan = ask.generation.scenario
    fixtures = _load_fixtures(project.root)
    rules = {r.id: r for r in project.registry.rules}
    last = "insufficient budget for a complete plan"
    reviewed = reviewed_pool is not None
    if reviewed:
        # Selecting suppliers must not consume the draws used for the question.
        # Coverage enumerates the same join without sampling.
        from .diversity import ranked

        joins = ranked(_joined_reviews(plan, reviewed_pool, project.registry, budget),
                       lambda pair: pair[1], rng, diversity, max_attempts)
        question_state = rng.getstate()
    cost = 1 if reviewed else max(1, len(plan.steps))
    for attempt in range(1, min(max_attempts, budget.limit // cost) + 1):
        joined = None
        if reviewed:
            pair = next(joins, None)
            if pair is None:
                last = "no further compatible reviewed premises"
                break
            joined, rows = pair
            if diversity:
                diversity.attempt(rows)
            # Retrying a different supplier must not silently shorten the
            # requested horizon or change other sampled question inputs.
            rng.setstate(question_state)
        for _ in range(cost):
            budget.spend()
        stage = "question"
        try:
            if diversity:
                free = (_question_variables(plan) & plan.domains.keys()) - plan.review_bindings.keys()

                def render():
                    assignment = _assign(plan, fixtures, rng, locks, joined=joined, reg=project.registry, rows=rows)
                    text, slots = question_surface(ask, plan, assignment, project.registry)
                    # Vary the requested inputs before changing a reference to the same participant.
                    return text, slots, {k: assignment[k] for k in free} or slots

                question, requested = diversity.choose_question(render)
            else:
                values = _assign(plan, fixtures, rng, locks, joined=joined, reg=project.registry,
                                 rows=rows if reviewed else ())
                question, requested = question_surface(ask, plan, values, project.registry)
            if reviewed and any(requested.get(k, "").casefold() != v.casefold() for k, v in locks.items()):
                raise GenerationError("locked question conflicts with reviewed evidence")
            stage = "realization"
            if not reviewed:
                rows = _premises(plan, rules, values, rng, project.registry)
            else:
                bare = _try_solve_text(project, [], question, reference_year=reference_year)
                if not bare or bare[1].answer.committed:
                    raise GenerationError("the question alone must have a stable uncommitted reading")
            solved = _try_solve_text(project, rows, question, reference_year=reference_year,
                                     interpretation=interpretation)
            if not solved:
                raise GenerationError("no stable reading")
            text, result = solved
            if reason := _unresolved_reason(result):
                stage = "unresolved reference"
                raise GenerationError(f"unresolved question reference {reason}")
            hit = result.matched_ask(project.registry)
            if not hit or (hit[0].id, hit[0].question_form) != (ask.id, ask.question_form):
                stage = "masking" if hit else "unresolved ask"
                raise GenerationError(f"target masked or missing, winner {hit[0].id if hit else None}")
            stage = "alignment"
            if reviewed:
                _check_reviewed_pronouns(plan, hit[2], joined)
            actual = _bound_surfaces(project, requested, hit[2], result.question)
            if any(actual.get(k, "").casefold() != v.casefold()
                   and (not reviewed or _binding_key(actual.get(k, ""), project.registry)
                        != _binding_key(v, project.registry)) for k, v in locks.items()):
                raise GenerationError("scenario conflicts with locked question slots")
            if not _check_where(
                ask, hit[2].slots, result.question, project.registry, predicates=ask.generation.where,
            ):
                raise GenerationError("incompatible question roles")
            stage = "evidence"
            if result.store.collisions or result.store.quarantined:
                raise GenerationError("colliding or quarantined evidence")
            if not result.answer.committed or result.deficiencies():
                raise GenerationError(str(result.deficiencies()[:1] or result.answer.reason))
            stage = "source"
            recorded = [row["facts"] for row in rows] if reviewed else []
            sources = _check_sources(project, rules, rows, result)
            if reviewed:
                from .reviews import _reviewed_facts_match, occurrence_facts

                for index, (row, facts) in enumerate(zip(rows, recorded, strict=True)):
                    try:
                        expected = occurrence_facts(facts, result.premises[index], source=0, destination=index)
                    except ValueError as exc:
                        raise GenerationError(str(exc)) from exc
                    if not _reviewed_facts_match(row["facts"], expected):
                        raise GenerationError("reviewed evidence changed in the joined document")
            _check_owner_links(plan, hit[2], result.question, sources)
            # Remove each source independently, retaining all other attachments.
            # Keep local facts out of the reusable generated-premise pool.
            trials = [{k: v for k, v in row.items() if k != "facts"} for row in rows]
            if not _premise_set_is_minimal(project, trials, question, result=result,
                                           reference_year=reference_year, interpretation=interpretation):
                raise GenerationError("a supporting step was dispensable")
            if any(row.get("attachment") for row in rows):
                from .ask_generation import _compose_scenario_text
                question = _compose_scenario_text([row for row in rows if row.get("attachment")], question)
                rows = [row for row in rows if not row.get("attachment")]
            return question, requested, actual, _json_value(hit[1]), attempt, rows, result, text, budget.used
        except GenerationError as exc:
            last = str(exc)
            if diversity:
                diversity.reject(rows, last)
            budget.reject(stage, last, [r["target_rule"] for r in rows] if reviewed
                          else [step.rule or "fold" for step in plan.steps])
    if reviewed:
        reasons = ", ".join(dict.fromkeys(key[2] for key in budget.failures))
        raise GenerationError(f"{ask.id}: no compatible reviewed evidence after {budget.used} checks. "
                              f"{reasons or last}. Generate a fresh answerable scenario for review.")
    raise GenerationError(f"{ask.id}: no complete scenario after {budget.used} evidence checks. {last}")
