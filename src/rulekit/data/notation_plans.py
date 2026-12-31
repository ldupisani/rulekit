"""Resolve typed generation contracts against the actual reading grammar."""

from __future__ import annotations

import re
from collections import Counter
from functools import cached_property
from dataclasses import dataclass, replace

from .notation import Production
from .schemas import MathematicalProperty

VARIABLE = re.compile(r"@(\w+)(?::(\w+))?")


@dataclass(frozen=True)
class Bound:
    production: Production
    fields: dict[str, str]
    select: tuple[str, ...] = ()

    @property
    def kind(self):
        return self.production.key


@dataclass(frozen=True)
class Plan:
    question: Bound
    steps: tuple[Bound, ...]
    locals: tuple[Bound, ...]
    missing: int | None
    clarification: bool
    relations: tuple = ()
    contrasts: tuple = ()
    expected_operation: str | None = None
    math_property: MathematicalProperty | None = None

    @property
    def local(self):
        return self.locals[0] if self.locals else None

    @cached_property
    def shared_variables(self):
        by_field = Counter(
            name
            for part in (*self.steps, self.question, *self.locals)
            if part
            for template in part.fields.values()
            for name in {v for v, _ in VARIABLE.findall(template)}
        )
        return frozenset(name for name, count in by_field.items() if count > 1)

    @property
    def form(self):
        result = self.question.production.identity(self.question.fields)
        return result + "." + self.local.fields.get("link", "conditional") if self.local else result

    @property
    def modes(self):
        if self.clarification:
            return ("ask_only",)
        modes = ["answerable"]
        if not self.question.production.dependent or self.local:
            modes.append("ask_only")
        if self.steps:
            modes.append("validated_premises")
        if self.missing is not None:
            modes.append("missing_evidence")
        return tuple(modes)

    @property
    def scope(self):
        if self.local:
            return self.local.fields.get("link", "conditional")
        return self.question.fields.get("scope", "declared" if self.steps else "inline")

    @property
    def generation_path(self):
        """Within a form, pin the projection and evidence placement, never a list index."""
        if self.expected_operation:
            return f"{self.expected_operation}.{self.scope}"
        return None


def _bind(grammar, table, kind, supplied, *, contextual=False, select=(), local=False):
    matches = []
    for productions in table.values():
        for production in productions:
            if production.key != kind:
                continue
            literals = dict(p.split("=", 1) for p in production.sequence if "=" in p and p != "=")
            slots = production.slots
            if not slots.keys() <= supplied.keys() <= slots.keys() | literals.keys():
                continue
            if any(supplied[k] != v for k, v in literals.items() if k in supplied):
                continue
            if any(
                t in grammar.terms and supplied[k] not in grammar.terms[t].values()
                for k, t in slots.items()
            ):
                continue
            options = {
                word
                for part in production.surface
                if ":" not in part and "=" not in part
                for word in part.split("|")
            }
            if "native" not in literals and set(select) <= options:
                matches.append(Bound(production, {**literals, **supplied}, tuple(select)))
    if matches:
        return min(
            matches,
            key=lambda part: (
                part.production.dependent != contextual,
                len(part.fields) - len(supplied),
                sum(t.startswith("@") for t in part.production.slots.values()),
                # Prefer a bare declaration inside a condition when available.
                len(part.production.sequence) if local else 0,
                part.production.priority,
            ),
        )
    raise ValueError(f"No generation production for {kind} {supplied}")


def compile_plans(grammar, declarations):
    from ..kernel.calculations.capabilities import (
        CAPABILITIES, MATH_READERS, SPECIALIZATIONS, value_operation,
    )

    def statement(entry, *, local=False):
        if len(entry) != 1:
            raise ValueError("A generation step needs exactly one declaration")
        key, fields = next(iter(entry.items()))
        return _bind(grammar, grammar.declarations, key, fields, local=local)

    for family, specs in declarations.items():
        plans = []
        for spec in specs:
            q = _bind(
                grammar,
                grammar.requests,
                family,
                spec.question,
                select=spec.select,
                contextual=bool(spec.steps or spec.local)
                and not (len(spec.steps) == 1 and spec.missing == 0),
            )
            steps = tuple(map(statement, spec.steps))
            if isinstance(spec.local, list):
                clauses = tuple(map(statement, spec.local))
                if tuple(c.kind for c in clauses) not in grammar.coordinations or any(
                    c.production.dependent or "controller" in c.fields or "link" in c.fields
                    for c in clauses
                ):
                    raise ValueError(f"Invalid generation coordination for {family}")
            else:
                clauses = (statement(spec.local, local=family in MATH_READERS),) if spec.local is not None else ()
            local = clauses[0] if clauses else None
            relations = []
            for condition in spec.relations:
                roles = []
                for ref in (condition.left, condition.right):
                    index, _, field = ref.partition(".")
                    if (
                        not index.isdecimal()
                        or int(index) >= len(steps)
                        or field not in steps[int(index)].fields
                    ):
                        raise ValueError(f"Unknown operand role {ref} in {family}")
                    roles.append((int(index), field))
                relations.append((condition.relation, *roles))
            expected = spec.expected_operation
            if family in MATH_READERS:
                action = q.fields.get("action")
                if expected is None:
                    expected = action
                if expected not in CAPABILITIES or SPECIALIZATIONS.get(expected, expected) != action:
                    raise ValueError(f"Invalid mathematical operation {expected} for {action}")
                if action == "value" and expected != value_operation({
                    part.fields.get("object", part.kind) for part in (*steps, *clauses)
                }):
                    raise ValueError("Value plan has incompatible mathematical evidence")
            elif expected is not None:
                raise ValueError(f"Unexpected mathematical operation for {family}")
            prop = spec.math_property
            if prop:
                allowed = {
                    "polynomial": {"second", "degree", "integral", "critical", "limit", "derivative", "value"},
                    "removable_limit": {"limit"},
                    "elementary_series": {"taylor"},
                    "parametric_linear": {"rearrange"},
                }
                if expected not in allowed[prop.kind] or len(steps) + len(clauses) > 1:
                    raise ValueError(f"Invalid property {prop.kind} for {expected}")
            plan = Plan(q, steps, clauses, spec.missing, spec.clarification, tuple(relations),
                        expected_operation=expected, math_property=prop)
            kinds = set()
            variables = {}
            for part in (*steps, *clauses, q):
                for value in part.fields.values():
                    for name, domain in VARIABLE.findall(value):
                        domain = domain or name
                        if (
                            not grammar.domains.get(domain)
                            or variables.setdefault(name, domain) != domain
                        ):
                            raise ValueError(f"Invalid operand domain {name} in {family}")
                if part is q:
                    break
                parent = grammar.antecedents.get(part.kind)
                if parent and parent not in kinds:
                    raise ValueError(f"Missing antecedent {parent} for {part.kind}")
                if part.production.dependent and part is not local:
                    raise ValueError(f"Wrong declaration scope for {part.kind}")
                kinds.add(part.kind)
            if not any(kinds <= group for group in grammar.contexts[family]):
                raise ValueError(f"Invalid generation context for {family}")
            if (
                local
                and "controller" in local.fields
                and local.fields["controller"] not in q.fields
            ):
                raise ValueError(f"Missing host for {family}")
            if q.production.dependent and not kinds:
                raise ValueError(f"Missing generation context for {family}")
            if spec.missing is not None and (
                spec.missing >= len(steps)
                or (len(steps) == 1 and q.production.dependent and not local)
            ):
                raise ValueError(f"Invalid removal for {family}")
            choice = grammar.clarifications.get(family)
            needs_choice = bool(
                choice
                and q.fields.get("action") in choice.actions
                and not any(choice.missing in part.fields for part in (*steps, q))
                and not any(choice.missing in c.fields for c in clauses)
            )
            if needs_choice:
                required = set(choice.prerequisites.get(q.fields["action"], ()))
                if choice.borrow:
                    required.add(choice.borrow)
                if not required <= (q.fields.keys() | {k for c in clauses for k in c.fields}):
                    raise ValueError(f"Missing clarification inputs for {family}")
            if spec.clarification != needs_choice or (spec.clarification and kinds):
                raise ValueError(f"Invalid clarification for {family}")
            if "@" in plan.form:
                raise ValueError(f"Operation cannot vary by seed for {family}")
            contrasts = []
            for label, overrides in spec.contrasts.items():
                if not label.strip() or not overrides:
                    raise ValueError(f"Empty contrast in {family}")
                changed = [{key: dict(fields) for key, fields in step.items()} for step in spec.steps]
                for role, value in overrides.items():
                    i, _, name = role.partition(".")
                    if not i.isdecimal() or int(i) >= len(changed):
                        raise ValueError(f"Unknown contrast role {role} in {family}")
                    fields = next(iter(changed[int(i)].values()))
                    if not VARIABLE.search(fields.get(name, "")) or not VARIABLE.search(value):
                        raise ValueError(f"Contrast needs a sampled operand at {role}")
                    # A variable still shared elsewhere may have disappeared
                    # from this particular role, or swapped with another one.
                    def linked(template):
                        return [v for v, _ in VARIABLE.findall(template) if v in plan.shared_variables]

                    if linked(fields[name]) != linked(value):
                        raise ValueError(f"Contrast changes linked roles at {role} in {family}")
                    fields[name] = value
                # Compile the variant through the same domain, context and relation checks.
                variant = spec.model_copy(update={"steps": changed, "contrasts": {}})
                other, = dict(compile_plans(grammar, {family: [variant]}))[family]
                if (other.form != plan.form or not plan.shared_variables <= other.shared_variables
                        or any(a.production != b.production for a, b in zip(steps, other.steps, strict=True))):
                    raise ValueError(f"Contrast changes production or linked roles in {family}")
                contrasts.append((label, other.steps))
            if plan.generation_path and any(
                p.form == plan.form and p.generation_path == plan.generation_path for p in plans
            ):
                raise ValueError(f"Duplicate mathematical path {plan.form} {plan.generation_path}")
            plans.append(replace(plan, contrasts=tuple(contrasts)))
        yield family, tuple(plans)
