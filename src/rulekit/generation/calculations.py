"""Realize finite productions and certify them through the ordinary solver."""

from __future__ import annotations

from dataclasses import replace
import hashlib
from itertools import product
import random
import re

from ..data.notation_plans import VARIABLE
from ..kernel.operands import Declaration, bind_antecedents
from ..kernel.engine import solve
from .candidate import (
    AskAvailability,
    AskScenarioCandidate,
    ConsumedUnitSummary,
    GenerationCandidate,
    RuleAvailability,
)
from .catalogue import Catalogue
from .diversity import ranked, source_ids
from . import math_properties
from .proof_checks import proof_record
from .sample import GENERATOR_VERSION, GenerationError, _fact_json, _match_summaries


def ask_availability(project):
    grammar = project.registry.notation
    for target, family in Catalogue(project.registry).calculations.items():
        forms = {}
        for plan in grammar.generation.get(family, ()):
            row = forms.setdefault(
                plan.form,
                {
                    "id": plan.form,
                    "operation": plan.question.production.operation(plan.question.fields),
                    "scope": plan.scope,
                    "clarification": plan.clarification,
                    "supported_modes": [],
                    "contexts": [],
                },
            )
            if plan.expected_operation:
                from ..kernel.calculations.capabilities import CAPABILITIES

                row["capability"] = CAPABILITIES[row["operation"]].public()
                row.setdefault("paths", []).append(dict(
                    generation_path=plan.generation_path,
                    operation=plan.expected_operation, scope=plan.scope,
                    capability=CAPABILITIES[plan.expected_operation].public(),
                    supported_modes=list(plan.modes),
                    contexts=[[s.production.rule_id for s in plan.steps]] if plan.steps else [],
                    math_property=plan.math_property.model_dump() if plan.math_property else None,
                ))
            row["supported_modes"] = sorted(set(row["supported_modes"]).union(plan.modes))
            context = [step.production.rule_id for step in plan.steps]
            if context and context not in row["contexts"]:
                row["contexts"].append(context)
            if plan.local:
                row["local_sources"] = [c.production.rule_id for c in plan.locals]
                if len(plan.locals) == 1:
                    row["local_source"] = plan.local.production.rule_id
        modes = tuple(sorted({m for f in forms.values() for m in f["supported_modes"]}))
        standalone = "ask_only" in modes
        blockers = (
            () if standalone else ("Requires typed premises." if modes else "No generation plan.",)
        )
        yield AskAvailability(
            target,
            "calculation",
            standalone,
            blockers,
            modes,
            evidence_strategy="typed",
            forms=tuple(forms.values()),
        )


def _declarations(grammar):
    for plans in grammar.generation.values():
        for plan in plans:
            for i, step in enumerate(plan.steps):
                # Pronouns and dependent instructions retain their antecedent chain.
                required = grammar.antecedents.get(step.kind)
                start = i
                chain = [step]
                while required:
                    start = next(
                        k for k in range(start - 1, -1, -1) if plan.steps[k].kind == required
                    )
                    chain.append(plan.steps[start])
                    required = grammar.antecedents.get(required)
                yield step.kind, tuple(reversed(chain))


def premise_availability(project):
    grammar = project.registry.notation
    supported = {name for name, _ in _declarations(grammar)}
    for target, name in Catalogue(project.registry).declarations.items():
        yield RuleAvailability(
            target,
            name,
            name in supported,
            () if name in supported else ("No declaration plan.",),
            "contextual" if name in grammar.antecedents else "premise",
        )


def _term(grammar, category, value):
    if category == "ordinal":
        return grammar.ordinal(value)
    if category == "relation":
        return grammar.models[value].definition.equation
    if category == "quoted":
        return '"' + value + '"'
    if category not in grammar.terms:
        return value
    for words, role in grammar.terms[category].items():
        if role == value:
            spellings = grammar.symbols.get((category, words))
            if category in grammar.formal_terms and spellings:
                return "".join(min(spellings))
            return " ".join(min(spellings) if spellings else words)
    raise GenerationError(f"Unknown {category} role {value!r}")


def _unit_label(grammar, category, value):
    """Prefer a declared plural name when describing an axis without a count."""
    unit = grammar.units.get(grammar.unit_symbols[category].get(value))
    if unit:
        for name in reversed(unit.names):
            if grammar.terms[category].get(tuple(name.split())) == value:
                return name
    return _term(grammar, category, value)


def _measurement(unit, scalar, style):
    """Select a spelling only after fixing the magnitude, scale and dimension."""
    symbol = unit.symbols[0]
    if style == "latex":
        if symbol.startswith("°"):
            suffix = r"^{\circ}\mathrm{" + symbol[1:] + "}"
        else:
            suffix = r"\,\mathrm{" + symbol + "}"
        if unit.power != 1:
            suffix += "^{" + str(unit.power) + "}"
        return "$" + scalar + suffix + "$"
    if style == "words" and unit.names and scalar != "1":
        return scalar + " " + unit.names[-1]
    if unit.power != 1:
        symbol += str(unit.power).translate(str.maketrans("23", "²³"))
    return scalar + " " + symbol


def _realize_person(grammar, kind, identity):
    for (role, word), key in grammar.participants.items():
        if kind == role and identity == key:
            return grammar.spelling.get(word, word)
    prefix, _, head = identity.partition(":")
    if prefix == "name" and head.isalpha() and len(head) > 1:
        noun = head.capitalize()
    elif prefix == "role" and head.isalpha():
        noun = grammar.definite + " " + head
    else:
        raise GenerationError("Expected a single named or anchored actor")
    return noun + grammar.possessive if kind == "possessive" else noun


def _render(reg, part, rng, bindings):
    grammar = reg.notation

    def sample(match):
        key, domain = match.groups()
        if key not in bindings:
            bindings[key] = rng.choice(grammar.domains[domain or key])
        return bindings[key]

    tokens = []
    indefinite = []
    sequence = part.production.sequence
    style = None
    for i, token in enumerate(sequence):
        if token in grammar.roles:
            role = grammar.roles[token]
            if role.personal:
                identity = bindings.setdefault(
                    ":actor", grammar.participants[role.kind, role.words[0]]
                )
                tokens.append(_realize_person(grammar, role.kind, identity))
            elif role.kind == "present":
                from ..kernel.notation_participants import singular_verb

                tokens.append(role.words[singular_verb(bindings[":actor"], reg)])
            else:
                word = next((w for w in role.words if w in part.select), role.words[0])
                if role.kind in ("indefinite", "description") and word != grammar.definite:
                    indefinite.append(len(tokens))
                tokens.append(word)
        elif token.startswith("~"):
            options = grammar.surfaces[token]
            word = next((w for w in options if w in part.select), options[0])
            tokens.append(grammar.spelling.get(word, word))
        elif token.startswith("@"):
            tokens.append(grammar.gate_examples[token])
        elif ":" in token:
            slot, category = token.split(":", 1)
            value = VARIABLE.sub(sample, part.fields[slot])
            if category.startswith("unit.") and i and sequence[i - 1].endswith(":scalar"):
                style = style or rng.choice(("words", "unicode", "latex"))
                tokens[-1] = _measurement(grammar.units[value], tokens[-1], style)
            elif (
                category in grammar.unit_symbols
                and i
                and not sequence[i - 1].endswith((":num", ":integer", ":unsigned", ":scalar"))
            ):
                tokens.append(_unit_label(grammar, category, value))
            elif category.startswith("unit.") and slot == "output" and grammar.units[value].names:
                tokens.append(grammar.units[value].names[-1])
            else:
                tokens.append(_term(grammar, category, value))
        elif token == "=" or "=" not in token:
            options = token.split("|")
            literal = next((word for word in options if word in part.select), options[0])
            tokens.append(grammar.spelling.get(literal, literal))
    if indefinite:
        from .fillers import indefinite_article_for_surface

        for index in indefinite:
            following = (
                "".join(tokens[index + 1 : index + 3])
                if tokens[index + 1] == "$"
                else tokens[index + 1]
            )
            tokens[index] = indefinite_article_for_surface(following, reg) or tokens[index]
    line = " ".join(tokens)
    line = re.sub(r" ([,%)])", r"\1", line)
    line = line.replace("( ", "(") if style == "latex" else re.sub(r"([$(]) ", r"\1", line)
    line = line.replace(" ^ ", "^").replace(" - ", "-").replace(" / ", "/")
    first = part.production.sequence[0]
    if ":" not in first or first.partition(":")[2] in grammar.term_categories:
        line = line[:1].upper() + line[1:]
    return line


def _digest(*parts):
    return hashlib.sha256(repr(parts).encode()).hexdigest()[:20]


def _facts(result):
    return [f for f in result.facts() if isinstance(f, Declaration)]


def retest(
    project, rule_id, before, sentence, after, seed, requested, origin, attempts, target_units=()
):
    source = project.source_index.rules.get(rule_id)

    def terminated(line):
        return line if line.endswith(".") else line + "."

    before, after = tuple(map(terminated, before)), tuple(map(terminated, after))
    sentence = terminated(sentence)
    text = " ".join((*before, sentence, *after))
    result = solve(text, project.registry)
    index = len(before)
    records = _facts(result)
    if (
        result.question
        or len(records) != len(before) + 1 + len(after)
        or any(f.provenance.assumption or f.provenance.sentence != i for i, f in enumerate(records))
    ):
        raise GenerationError("Expected a closed sequence of typed declarations")
    record = records[index]
    try:
        bind_antecedents(project.registry.notation, records)
    except ValueError as exc:
        raise GenerationError(f"Missing or ambiguous antecedent: {exc}") from exc
    reading = result.premises[index]
    units = tuple(ConsumedUnitSummary(u.uid, u.surface, None, None) for u in reading.iter_units())
    ids = tuple(u.uid for u in units)
    bindings = dict(record.fields)
    results = result.document.rule_results.get(index, ())
    matches = tuple(
        replace(hit, bindings=bindings) if hit.rule_id == record.provenance.source else hit
        for hit in _match_summaries(results, project, reading)
    )
    matched = (
        record.provenance.source == rule_id
        and (not target_units or ids == target_units)
        and any(
            hit.rule_id == rule_id and not hit.shadowed and hit.consumed == ids for hit in matches
        )
    )
    facts = tuple(_fact_json(f, project) for f in result.facts())
    return GenerationCandidate(
        id="gen-" + _digest(project.registry.fingerprint, rule_id, seed, text),
        project=project.doc.name,
        registry_fingerprint=project.registry.fingerprint,
        generator_version=GENERATOR_VERSION,
        origin=origin,
        generation_mode="strict",
        seed=seed,
        target_rule=rule_id,
        target_description=record.kind,
        sentence=sentence,
        requested_bindings=requested or {},
        target_bindings=bindings if matched else {},
        target_status="matched" if matched else "missed",
        target_specificity=None,
        target_source=source.to_json() if source else None,
        premises=(),
        consumed_units=units,
        actual_matches=matches,
        safety_interceptions=(),
        facts=facts,
        collisions=tuple(str(c) for c in result.store.collisions),
        deficiencies=tuple(result.deficiencies()),
        attempts=attempts,
        context_before=before,
        context_after=after,
        target_sentence_index=index,
        target_units=ids,
    )


def _locked(grammar, part, locks):
    """Restrict domain draws before rendering, never inject arbitrary text into an atom."""
    bindings = {}
    for slot, value in locks.items():
        if slot == "actor" and any(
            t in grammar.roles and grammar.roles[t].personal for t in part.production.sequence
        ):
            bindings[":actor"] = value
            continue
        template = part.fields.get(slot)
        if template is None:
            return None
        variable = VARIABLE.fullmatch(template)
        if variable:
            name, domain = variable.groups()
            if (
                value not in grammar.domains[domain or name]
                or bindings.setdefault(name, value) != value
            ):
                return None
    return bindings


def premise(project, rule_id, seed, locks, max_attempts):
    grammar = project.registry.notation
    rng = random.Random(seed)
    options = [
        parts for name, parts in _declarations(grammar) if grammar.suppliers.get(name) == rule_id
    ]
    rng.shuffle(options)
    for attempt, parts in enumerate(options[:max_attempts], 1):
        bindings = _locked(grammar, parts[-1], locks)
        if bindings is None:
            continue
        *context, sentence = [
            _render(project.registry, part, rng, bindings) + "." for part in parts
        ]
        candidate = retest(
            project, rule_id, tuple(context), sentence, (), seed, locks, "generated", attempt
        )
        if candidate.clean_reading and all(
            candidate.target_bindings.get(k) == v for k, v in locks.items()
        ):
            return candidate
    raise GenerationError(f"No compatible declaration plan for {rule_id}")


def _question(reg, plan, rng, bindings):
    grammar = reg.notation
    question = _render(reg, plan.question, rng, bindings)
    if plan.local:
        clauses = [_render(reg, part, rng, bindings) for part in plan.locals]
        clause = clauses[0]
        if len(clauses) > 1:
            join = _term(grammar, "join", "and")
            clause = ", ".join(
                [
                    clause,
                    *(c[:1].lower() + c[1:] for c in clauses[1:-1]),
                    join + " " + clauses[-1][:1].lower() + clauses[-1][1:],
                ]
            )
        marker = _term(grammar, "condition", plan.scope)
        leading = grammar.roles.get(plan.local.production.sequence[0])
        if not (
            leading
            and leading.personal
            and (bindings[":actor"].startswith("name:") or bindings[":actor"] == "speaker")
        ):
            clause = clause[:1].lower() + clause[1:]
        question += " " + marker + " " + clause
    return question + "?"


def _reviewed(project, plans):
    from .reviews import validated_premise_candidates

    sources = frozenset(step.production.rule_id for plan in plans for step in plan.steps)
    pool = validated_premise_candidates(
        project, preserve_bindings_for=sources, only_named_sources=True
    )
    return _by_source(sources, pool)


def _by_source(sources, pool):
    by_source = {source: [] for source in sources}
    for row in pool:
        if (
            row["target_rule"] in sources
            and row.get("validated_review_id")
            and not row.get("context_after")
        ):
            by_source[row["target_rule"]].append(row)
    return by_source


def _bind_operand(template, value, bindings, shared):
    """A standalone slot can be a span. Embedded variables bind individual atoms."""
    if variable := VARIABLE.fullmatch(template):
        return bindings.setdefault(variable[1], value) == value
    if not VARIABLE.search(template):
        return template == value
    # A self-contained payload can vary freely. Only embedded names used
    # outside this field need to be recovered for a join.
    if not any(name in shared for name, _ in VARIABLE.findall(template)):
        return True
    # Compare actual grammar tokens. A colon can delimit two placeholders
    # even though the tokenizer also admits a complete clock token.
    from ..data.notation import TOKEN

    def tokens(text):
        return TOKEN.findall(text.replace(":", " : "))

    variables = iter(VARIABLE.finditer(template))
    pattern = tokens(VARIABLE.sub(" @ ", template))
    actual = tokens(value)
    if len(actual) != len(pattern):
        return False
    for t, atom in zip(pattern, actual, strict=True):
        if t == "@":
            variable = next(variables, None)
            if variable is None or bindings.setdefault(variable[1], atom) != atom:
                return False
        elif t != atom:
            return False
    return True


def _relation_error(plan, rows):
    from fractions import Fraction
    from ..kernel.calculations.finite import parse_set

    for op, left, right in plan.relations:
        a, b = (rows[i]["target_bindings"][field] for i, field in (left, right))
        try:
            if op == "less":
                ok = Fraction(a) < Fraction(b)
            elif op == "at_most":
                ok = Fraction(a) <= Fraction(b)
            elif op == "subset":
                ok = parse_set(a) <= parse_set(b)
            else:
                ok = (a == b) if op == "same" else (a != b)
        except (ValueError, ZeroDivisionError):
            ok = False
        if not ok:
            return f"{left[0]}.{left[1]} ({a}) must satisfy {op} with {right[0]}.{right[1]} ({b})"
    return None


def _unify(registry, step, row, bindings, shared):
    actual = row["target_bindings"]
    if any(
        t in registry.notation.roles and registry.notation.roles[t].personal
        for t in step.production.sequence
    ):
        actual = dict(actual)
        actor = actual.pop("actor", None)
        if (
            not actor
            or actor.startswith("reference:")
            or bindings.setdefault(":actor", actor) != actor
        ):
            return False
    if step.fields.keys() != actual.keys():
        return False
    for key, template in step.fields.items():
        if step.production.slots.get(key, "").startswith("@"):
            # Compare lexical identities in the same coordinates as the reader.
            template = registry.plural_to_singular.get(template.casefold(), template.casefold())
        if not _bind_operand(template, actual[key], bindings, shared):
            return False
    return True


def _suppliers(registry, plan, step, pool):
    rows = []
    for row in pool[step.production.rule_id]:
        bindings = {}
        if not _unify(registry, step, row, bindings, plan.shared_variables):
            continue
        if plan.math_property or plan.expected_operation == "solve":
            question = {
                key: VARIABLE.sub(lambda m: bindings.get(m[1], m[0]), value)
                for key, value in plan.question.fields.items()
            }
            if not math_properties.accepts(registry, plan.math_property, question, row["target_bindings"],
                                           operation=plan.expected_operation):
                continue
        rows.append(row)
    return rows


def _joins(registry, plan, pool, conflicts=None):
    # Filter by role before spending the bounded cross-product search.
    for rows in product(*(_suppliers(registry, plan, step, pool) for step in plan.steps)):

        def reject(stage, reason):
            if conflicts is not None:
                conflicts.append(
                    dict(
                        stage=stage,
                        reason=reason,
                        rules=[r["target_rule"] for r in rows],
                        sources=[r["validated_review_id"] for r in rows],
                    )
                )

        if len({row["validated_review_id"] for row in rows}) != len(rows):
            reject("distinct", "Each role requires its own reviewed occurrence")
            yield None
        elif reason := _relation_error(plan, rows):
            reject("relation", reason)
            yield None
        else:
            yield _reviewed_parts(registry, plan, rows, reject)


def reviewed_sources(catalogue, candidates, attempts):
    """Rank complete paths, preserving distinct occurrences for repeated roles."""
    from itertools import islice

    pool = _by_source(catalogue.declarations, candidates)
    if not any(pool.values()):
        return {}
    reg = catalogue.registry
    available = {}
    for target, family in catalogue.calculations.items():
        for plan in reg.notation.generation.get(family, ()):
            if "validated_premises" not in plan.modes:
                continue
            if any(
                option is not None for option in islice(_joins(reg, plan, pool), max(0, attempts))
            ):
                available.setdefault(target, set()).update(
                    step.production.rule_id for step in plan.steps
                )
    return available


def _reviewed_questions(registry, plan, bindings):
    """Enumerate free question and local operands once, preserving shared values."""
    domains = {}
    for part in (plan.question, *plan.locals):
        for value in part.fields.values():
            for name, domain in VARIABLE.findall(value):
                if name not in bindings:
                    domains.setdefault(name, registry.notation.domains[domain or name])
    for choice in product(*domains.values()):
        drawn = {**bindings, **dict(zip(domains, choice, strict=True))}
        # All inputs are bound. Use one deterministic spelling for measurement styles.
        yield _question(registry, plan, random.Random(0), drawn)


def composition_rows(project, target, *, exhaustive=False):
    """On-demand preview. Never inferred from source counts alone."""
    from itertools import islice

    reg = project.registry
    family = Catalogue(reg).calculations[target]
    plans = [p for p in reg.notation.generation.get(family, ()) if "validated_premises" in p.modes]
    pool = _reviewed(project, plans)
    # One trial is pinned to a form. Its alternative paths must be counted
    # separately, without combining the steps of different contexts.
    reports = {}
    for plan in plans:
        report = reports.setdefault(
            (plan.form, plan.generation_path),
            dict(
                ask=target,
                form=plan.form,
                generation_path=plan.generation_path,
                operation=plan.expected_operation,
                steps=[],
                contexts=[],
                eligible_sources=[],
                paths=[],
                combinations=0,
                truncated=False,
                conflicts=[],
            ),
        )
        # A plan with no sampled roles cannot gain another input from
        # different seeds. Multiple contexts can still provide variation.
        report["fixed_inputs"] = not report["paths"] and not any(
            any(VARIABLE.search(v) for v in part.fields.values())
            or any(t in reg.notation.roles and reg.notation.roles[t].personal
                   for t in part.production.sequence)
            for part in (*plan.steps, *plan.locals, plan.question)
        )
        steps = []
        for step in plan.steps:
            source = step.production.rule_id
            rows = pool[source]
            steps.append(
                dict(
                    rule=source,
                    alternatives=[],
                    fields=step.production.slots,
                    required=step.fields,
                    antecedent=reg.notation.antecedents.get(step.kind),
                    validated=len(rows),
                    contextual=sum(bool(r["context_before"]) for r in rows),
                    reusable=[r["validated_review_id"] for r in _suppliers(reg, plan, step, pool)],
                )
            )
        conflicts = []
        joins = _joins(reg, plan, pool, conflicts)
        options = list(joins if exhaustive else islice(joins, 65))
        limited = not exhaustive and len(options) > 64
        if limited:
            options.pop()
        compatible = sum(option is not None for option in options)
        for s in steps:
            if not s["reusable"]:
                conflicts.append(
                    dict(
                        stage="variation" if s["validated"] else "source",
                        reason="No reviewed occurrence fits " + str(s["required"])
                        if s["validated"]
                        else "No replay-valid review for this role",
                        rules=[s["rule"]],
                    )
                )
        dependencies = {}
        for option in options:
            if option is None:
                continue
            parts, bindings = option
            if exhaustive:
                from .composition_audit import collect_questions

                collect_questions(report, parts, _reviewed_questions(reg, plan, bindings))
            report["eligible_sources"].append(source_ids(parts))
            for i, part in enumerate(parts):
                before = part.get("context_before")
                if before:
                    chain = parts[i - len(before) : i]
                    parent = reg.notation.antecedents.get(plan.steps[i].kind)
                    ids = tuple(p["validated_review_id"] for p in chain)
                    link = part["validated_review_id"]
                    dependencies[(link, ids)] = dict(
                        dependent=link,
                        context=ids,
                        text=before,
                        antecedent=next(
                            (
                                p["validated_review_id"]
                                for p in chain
                                if parent and p["target_rule"] == reg.notation.suppliers[parent]
                            ),
                            None,
                        ),
                    )
        report["paths"].append(
            dict(
                combinations=compatible,
                truncated=limited,
                conflicts=conflicts,
                dependencies=list(dependencies.values()),
            )
        )
        report["contexts"].append(steps)
        report["steps"].extend(steps)
        report["combinations"] += compatible
        report["truncated"] |= limited
        report["conflicts"].extend(conflicts)
    yield from reports.values()


def _reviewed_parts(registry, plan, rows, reject):
    """Keep reviewed text verbatim, including the exact context of dependent steps."""
    bindings = {}
    parts = []
    for step, row in zip(plan.steps, rows, strict=True):
        before = row.get("context_before") or ()
        required = registry.notation.antecedents.get(step.kind)
        if required and (
            not before
            or sum(
                p["target_rule"] == registry.notation.suppliers[required]
                for p in parts[-len(before) :]
            )
            != 1
        ):
            reject("context", f"{row['target_rule']} needs a unique reviewed {required}")
            return None
        if before and list(before) != [p["sentence"] for p in parts[-len(before) :]]:
            reject(
                "context", f"{row['target_rule']} requires the preceding text " + " ".join(before)
            )
            return None
        sentence = row["sentence"].removeprefix(" ".join((*before, "")))
        if not _unify(registry, step, row, bindings, plan.shared_variables):
            reject("binding", f"Conflicting roles for {row['target_rule']} with {bindings}")
            return None
        parts.append(dict(row, sentence=sentence, text=sentence))
    return parts, bindings


def _options(plans, pool, registry, rng, mode, locks):
    grammar = registry.notation
    for plan in plans:
        if pool is not None:
            for option in _joins(registry, plan, pool):
                yield plan, option
        else:
            bindings = _locked(grammar, plan.question, locks)
            if bindings is None:
                continue
            parts = []
            if mode != "ask_only":
                for step in plan.steps:
                    line = _render(registry, step, rng, bindings) + "."
                    parts.append({"sentence": line, "target_rule": step.production.rule_id})
            yield plan, (parts, bindings)


def _read(project, parts, question, year):
    text = " ".join([*(p["sentence"] for p in parts), question])
    result = solve(text, project.registry, retain_ask=True, reference_year=year)
    return text, result


def _verified(project, target, plan, parts, result):
    hit = result.matched_ask(project.registry)
    if not hit or (hit[0].id, hit[0].question_form) != (target, plan.form):
        return None
    expected = [(row["target_rule"], False) for row in parts]
    expected.extend((part.production.rule_id, True) for part in plan.locals)
    facts = _facts(result)
    if [(f.provenance.source, f.provenance.assumption) for f in facts] != expected:
        return None
    # A matching reader alone cannot license a new owner or a newly
    # resolved operand. Keep the reviewed occurrence at its asserted step.
    for index, row in enumerate(parts):
        if row.get("validated_review_id") and (
            facts[index].provenance.sentence != index
            or dict(facts[index].fields) != row["target_bindings"]
        ):
            return None
    if result.answer.committed:
        if plan.expected_operation and result.answer.calculation_operation != plan.expected_operation:
            return None
        if plan.math_property:
            question = dict(result.question.calculation.fields)
            source = dict(facts[0].fields) if facts else question
            if not math_properties.accepts(project.registry, plan.math_property, question, source):
                return None
        proof = result.answer.proof
        if not proof or not all(any(f in s.evidence for s in proof.steps) for f in facts):
            return None
    return hit[1]


def scenario(project, target, form, mode, seed, year, locks, attempts, budget, *,
             path=None, diversity=None, contrast=None, generation_path=None):
    from .ask_generation import ASK_GENERATOR_VERSION, _answer_json, _commitment, _json_value

    reg = project.registry
    grammar = reg.notation
    rng = random.Random(seed)
    family = Catalogue(reg).calculations[target]
    plans = [
        p for p in grammar.generation.get(family, ()) if mode in p.modes and form in (None, p.form)
        and generation_path in (None, p.generation_path)
    ]
    if not plans:
        raise GenerationError(f"{target} has no {mode} plan for {form or 'this family'}")
    selected = plans[path] if path is not None else None
    rng.shuffle(plans)
    if selected is not None:
        plans = [selected]
    if contrast is not None:
        if selected is None or mode != "answerable" or contrast not in dict(selected.contrasts):
            raise GenerationError("A contrast requires its original fresh generation path")
        plans = [replace(selected, steps=dict(selected.contrasts)[contrast])]
    pool = _reviewed(project, plans) if mode == "validated_premises" else None

    def read(parts, question):
        if mode != "ask_only":
            budget.spend()
        return _read(project, parts, question, year)

    options = _options(plans, pool, reg, rng, mode, locks)
    if pool is not None:
        from itertools import islice

        options = ranked((pair for pair in islice(options, attempts) if pair[1] is not None),
                         lambda pair: pair[1][0], rng, diversity, attempts)
        question_state = rng.getstate()
    for attempt, (plan, option) in enumerate(options, 1):
        if attempt > attempts:
            break
        if option is None:
            continue
        parts, bindings = option
        if pool is not None:
            rng.setstate(question_state)
        if diversity:
            diversity.attempt(parts)

            def render():
                drawn = bindings.copy()
                question = _question(reg, plan, rng, drawn)
                return question, None, {k: v for k, v in drawn.items() if k not in bindings}

            question, _ = diversity.choose_question(render)
        else:
            question = _question(reg, plan, rng, bindings)
        text, result = read(parts, question)
        query = _verified(project, target, plan, parts, result)
        if plan.relations and mode != "ask_only" and query is not None:
            if _relation_error(
                plan, [dict(target_bindings=dict(f.fields)) for f in _facts(result)]
            ):
                continue
        if query is None or any(query.get(k) != v for k, v in locks.items()):
            if diversity:
                diversity.reject(parts, "reader, provenance or requested bindings changed")
            continue
        if bool(result.answer.clarification) != plan.clarification:
            if diversity:
                diversity.reject(parts, "clarification requirements changed")
            continue
        if mode != "ask_only":
            if not result.answer.committed:
                if diversity:
                    diversity.reject(parts, result.answer.reason)
                continue
            # Only a decline by the same reader on the same question is
            # evidence of a missing operand. A lost antecedent is not enough.
            if mode == "missing_evidence":
                parts = parts.copy()
                parts.pop(plan.missing)
                text, result = read(parts, question)
                if (
                    result.answer.committed
                    or result.answer.clarification
                    or _verified(project, target, plan, parts, result) != query
                ):
                    continue
            else:
                contract = _commitment(project, result)
                if any(
                    _commitment(project, read(parts[:i] + parts[i + 1 :], question)[1]) == contract
                    for i in range(len(parts))
                ):
                    if diversity:
                        diversity.reject(parts, "a supporting step was dispensable")
                    continue
        if mode == "answerable":
            for i, row in enumerate(parts):
                before = (
                    tuple(r["sentence"] for r in parts[:i])
                    if plan.steps[i].kind in grammar.antecedents
                    else ()
                )
                candidate = retest(
                    project,
                    row["target_rule"],
                    before,
                    row["sentence"],
                    (),
                    seed,
                    {},
                    "generated",
                    1,
                )
                if not candidate.clean_reading:
                    raise GenerationError("Generated statement did not replay in its own context")
                row.update(candidate.to_json(), text=row["sentence"])
        elif mode == "missing_evidence":
            for row, fact in zip(parts, _facts(result), strict=True):
                row.update(
                    target_bindings=dict(fact.fields),
                    facts=[_fact_json(fact, project)],
                    scenario_context=True,
                )
        answer, shape = _answer_json(result.answer)
        if result.answer.proof:
            answer["proof"] = proof_record(result.answer)
        source = project.source_index.asks.get(target)
        return AskScenarioCandidate(
            id="askgen-" + _digest(reg.fingerprint, seed, year, mode, target, plan.form, text),
            project=project.doc.name,
            registry_fingerprint=reg.fingerprint,
            generator_version=ASK_GENERATOR_VERSION,
            scenario_mode=mode,
            seed=seed,
            reference_year=year,
            target_ask=target,
            ask_form=plan.form,
            consumer=query["consumer"],
            question=question,
            text=text,
            requested_bindings=locks,
            target_bindings=dict(result.question.calculation.fields),
            query=query,
            target_source=source.to_json() if source else None,
            premises=tuple(parts),
            answer=answer,
            answer_shape=shape,
            minimal=mode in ("answerable", "validated_premises"),
            attempts=attempt,
            search_attempts=budget.used,
            question_frame=_json_value(result.question_frame.record())
            if result.question_frame
            else None,
            question_status=result.question_status(),
        )
    reason = (
        "compatible replay-valid premise reviews" if pool is not None else "verified realization"
    )
    raise GenerationError(f"{target} has no {reason} for {form or mode}")
