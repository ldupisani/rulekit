"""Source-backed category and lexical exploration for one loaded project."""

from __future__ import annotations

import secrets
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..data.project import Project
from ..data.registry import Registry
from ..data.schemas import AskRule, MatchToken, PatternRule
from ..data.sources import SourceRef
from ..kernel.condense import condense_lexical_phrases
from ..kernel.engine import analyze
from ..kernel.model import Obligation, PATTERN, Unit
from ..kernel.numbers import annotate_numbers
from ..kernel.patterns import _slot_ok
from ..kernel.senses import annotate_senses, noun_form_senses
from ..kernel.tokenize import tokenize
from .constraints import _unbound_optional_paths
from .fillers import _leaf_tokens

Rule = PatternRule | AskRule
ExploreMode = Literal["category", "word"]
ExploreRuleKind = Literal["all", "pattern", "ask"]
UseRoute = Literal["literal", "boundary", "category", "type", "qualifier", "span"]
ExploreRoute = Literal[UseRoute, "all", "condition"]


class UnknownExplorationTarget(ValueError):
    """A category or word-use position did not appear in the loaded project."""


class StaleExploration(ValueError):
    """The requested position came from a different registry revision."""


class ExploreUseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fingerprint: str = Field(description="Copy the full fingerprint from the word results.")
    rule_id: str = Field(min_length=1, max_length=256, description="ID of the candidate rule or ask.")
    scope: Literal["sentence", "question"] = Field(description="Copy the scope from the candidate position.")
    path: list[int] = Field(
        min_length=1, max_length=64,
        description="Copy the zero-based token path from the candidate position, including optional groups.",
    )
    word: str = Field(
        min_length=1, max_length=256,
        description="Copy spelling from the candidate position to check that exact written form.",
    )
    route: UseRoute = Field(description="Copy the route from the candidate position.")
    senses: list[str] = Field(
        default_factory=list, max_length=16,
        description="Copy lexical_senses from the candidate position to preserve any sense restriction.",
    )
    text: str | None = Field(
        default=None, min_length=1, max_length=4000,
        description="A sentence or question with any supporting context. Omit to generate an example.",
    )
    reference_year: int | None = Field(default=None, ge=1, le=9999)
    seed: int | None = Field(default=None, description="Reproducible seed when generating an example.")


# Fields with category semantics. Slot names and other strings are deliberately
# absent even when their spellings coincide with category names.
_PREDICATE_CATEGORIES = {
    "absent": ("cat",),
    "slot_not_category": ("cat",),
    "preceding_verb_category": ("cat",),
    "same_category_membership": ("cat",),
    "bound_requires_category": ("cat", "bound_cat"),
    "bound_rejects_category": ("cat",),
    "category_requires_bound": ("cat",),
    "unbound_requires_category": ("cat",),
    "polarity_compatible": ("categories",),
    "proportional_delta_compatible": ("direction_cat",),
    "verb_role_compatible": ("verb_cat", "role_cat", "excluded_role_cat"),
    "verb_roles_compatible": ("frame_categories",),
    "measure_holder_compatible": ("proper_name_measure_categories",),
}
_COMPATIBILITY_TABLES = (
    "attribute_compatibility",
    "modifier_host_compatibility",
    "adverb_verb_compatibility",
    "measure_holder_compatibility",
    "partitive_measure_compatibility",
)


def _source(ref: SourceRef | None) -> dict | None:
    return ref.to_json() if ref else None


def fold_form(word: str) -> str:
    return " ".join(word.casefold().replace("’", "'").split())


@dataclass(frozen=True)
class UnboundGuard:
    slots: tuple[str, ...]
    runtime: bool
    sources: tuple[SourceRef, ...]

    @property
    def detail(self) -> str:
        scope = "The rule" if self.runtime else "Example generation"
        slots = ", ".join(repr(name) for name in self.slots)
        return f"{scope} requires {slots} to remain unbound, so this branch must be omitted."

    def to_json(self) -> dict:
        return {
            "slots": self.slots,
            "runtime": self.runtime,
            "detail": self.detail,
            "sources": [source.to_json() for source in self.sources],
        }


@dataclass(frozen=True)
class Position:
    scope: str
    path: tuple[int, ...]
    token: MatchToken
    optional: bool
    unbound_guard: UnboundGuard | None = None

    @property
    def categories(self) -> dict[str, str | list[str]]:
        return {
            name: value
            for name in (
                "cat", "common_noun_cat", "enumeration_cat", "qualifier_cat",
                "bare_reference_category", "determinerless_category",
                "span_blocks", "blocks_skipped",
            )
            if (value := getattr(self.token, name)) is not None and value is not False
        }


@dataclass(frozen=True)
class CategoryUse:
    category: str
    label: str
    role: str
    source: SourceRef | None
    position: Position | None = None

    def to_json(self) -> dict:
        result = {
            "category": self.category, "label": self.label, "role": self.role,
            "source": _source(self.source),
        }
        if self.position and self.position.unbound_guard:
            result["unbound_guard"] = self.position.unbound_guard.to_json()
        return result


def _position_label(position: Position) -> str:
    location = ".".join(str(part + 1) for part in position.path)
    return f"{position.token.slot or 'literal'} · {position.scope} {location}"


def _as_values(value: str | list[str] | None) -> list[str]:
    return [value] if isinstance(value, str) else value or []


class ExploreIndex:
    def __init__(self, project: Project):
        self.project = project
        reg = project.registry
        self.rules = {rule.id: rule for rule in (*reg.rules, *reg.asks)}
        self.positions: dict[str, list[Position]] = {}
        self.uses: dict[str, dict[str, list[CategoryUse]]] = defaultdict(dict)
        self.rule_categories: dict[str, set[str]] = defaultdict(set)
        self.predicates: dict[str, list[dict]] = {}
        self.literals: set[str] = set()
        self.forms_by_lemma: dict[tuple[str, str], set[str]] = defaultdict(set)
        for form in set(reg.lexicon) | set(reg.plural_to_singular):
            for sense, lemma in _lexical_senses(form, reg).items():
                self.forms_by_lemma[(sense, lemma)].add(form)
        self.surfaces = sorted(
            set(reg.lexicon) | set(reg.plural_to_singular) | set(reg.numbers)
            | set(reg.scales) | set(reg.fractions) | set(reg.fraction_plurals)
            | set(reg.multipliers) | set(reg.percents)
        )

        for rule in self.rules.values():
            positions = []
            for scope, tokens in rule.match.items():
                runtime_omissions = _unbound_optional_paths(rule, tokens, include_generation=False)
                generation_omissions = (
                    _unbound_optional_paths(rule, tokens)
                    if isinstance(rule, PatternRule) and rule.generation_where
                    else runtime_omissions
                )
                for path, token, parents in _leaf_tokens(tokens):
                    guard = self._unbound_guard(rule, parents, runtime_omissions, generation_omissions)
                    position = Position(scope, path, token, bool(parents), guard)
                    positions.append(position)
                    self.literals.update(token.lit_options)
                    for field, values in position.categories.items():
                        for cat in _as_values(values):
                            use = CategoryUse(cat, _position_label(position), field,
                                              self.position_source(rule, position), position)
                            self.uses[cat].setdefault(rule.id, []).append(use)
                            self.rule_categories[rule.id].add(cat)
            self.positions[rule.id] = positions
            predicates = []
            for number, predicate in enumerate(rule.where):
                data = predicate.model_dump(exclude_none=True)
                name, body = next(iter(data.items()))
                source = project.source_index.rule_where.get((rule.id, number))
                predicates.append({"name": name, "arguments": body, "source": _source(source)})
                for key in _PREDICATE_CATEGORIES.get(name, ()):
                    for cat in _as_values(body.get(key)):
                        use = CategoryUse(cat, f"{name} · where {number + 1}", key, source)
                        self.uses[cat].setdefault(rule.id, []).append(use)
                        self.rule_categories[rule.id].add(cat)
            self.predicates[rule.id] = predicates
        self.surfaces = sorted(set(self.surfaces) | self.literals)
        self.categories = sorted(
            set(reg.category_parents) | set(reg.category_parents.values())
            | set(reg.category_members) | set(self.uses)
            | {sense for entry in reg.lexicon.values() for sense in entry.senses}
        )
        self.relationships = self._relationships()

    def _unbound_guard(
        self, rule: Rule, parents: tuple[tuple[int, ...], ...],
        runtime_omissions: dict[tuple[int, ...], tuple[str, ...]],
        generation_omissions: dict[tuple[int, ...], tuple[str, ...]],
    ) -> UnboundGuard | None:
        runtime_slots = tuple(dict.fromkeys(
            slot for parent in parents for slot in runtime_omissions.get(parent, ())
        ))
        if runtime_slots:
            refs = (
                self.project.source_index.rule_where.get((rule.id, number))
                for number, predicate in enumerate(rule.where)
                if any(slot in runtime_slots for slot in (predicate.unbound or ()))
            )
            return UnboundGuard(runtime_slots, True, tuple(dict.fromkeys(ref for ref in refs if ref)))

        generation_slots = tuple(dict.fromkeys(
            slot for parent in parents for slot in generation_omissions.get(parent, ())
        ))
        if generation_slots:
            source = self.rule_source(rule)
            return UnboundGuard(generation_slots, False, (source,) if source else ())
        return None

    def position_source(self, rule: Rule, position: Position) -> SourceRef | None:
        sources = self.project.source_index
        paths = (sources.pattern_question_paths if isinstance(rule, PatternRule)
                 and position.scope == "question" else sources.rule_token_paths)
        return paths.get((rule.id, position.path)) or self.rule_source(rule)

    def rule_source(self, rule: Rule) -> SourceRef | None:
        sources = self.project.source_index
        return (sources.asks if isinstance(rule, AskRule) else sources.rules).get(rule.id)

    def _rule_json(self, identifier: str) -> dict:
        rule = self.rules[identifier]
        return {
            "id": identifier,
            "kind": "ask" if isinstance(rule, AskRule) else "pattern",
            "description": getattr(rule, "description", None),
            "generation": getattr(rule, "generation", None) if isinstance(rule, PatternRule) else None,
            "source": _source(self.rule_source(rule)),
            "conditions": self.predicates[identifier],
        }

    def _relationships(self) -> dict[str, list[dict]]:
        index = self.project.source_index
        reg = self.project.registry
        edges: dict[str, list[dict]] = defaultdict(list)
        seen: set[tuple] = set()

        def edge(kind, *, participants, source, role=None):
            key = kind, tuple(participants), role
            if key in seen:
                return
            seen.add(key)
            row = {"kind": kind, "participants": participants, "role": role, "source": _source(source)}
            for category in dict.fromkeys(category for _, category in participants):
                edges[category].append(row)

        for pack in self.project.packs:
            for doc in pack.categories:
                for name, definition in doc.categories.items():
                    ref = index.categories.get(name)
                    edge("parent", participants=[("child", name), ("parent", definition.parent)], source=ref)
                    for included in definition.includes:
                        edge("includes", participants=[("union", name), ("included", included)], source=ref)
                    for other in definition.disjoint_with:
                        edge("disjoint", participants=[("category", cat) for cat in sorted((name, other))],
                             source=ref)
                    if definition.antonym:
                        edge("antonym", participants=[("category", cat) for cat in sorted((name, definition.antonym))],
                             source=ref)
                    for role, target in definition.selectional_roles.items():
                        edge("selectional_role", participants=[("verb", name), ("target", target)],
                             source=ref, role=role)
                for role, frames in doc.adposition_roles.items():
                    for frame in frames if isinstance(frames, list) else [frames]:
                        edge("adposition_role", participants=[
                            ("preposition", frame.preposition_category), ("object", frame.object_category),
                            ("verb", frame.verb_category)], source=index.adposition_roles.get(role), role=role)

        for table in _COMPATIBILITY_TABLES:
            sources = getattr(index, table)
            for origin, targets in getattr(reg, table).items():
                for target in targets:
                    edge(table, participants=[("source", origin), ("target", target)],
                         source=sources.get((origin, target)))
        for marker, object_, host in reg.modifier_attachment_compatibility:
            edge("modifier_attachment_compatibility", participants=[
                ("preposition", marker), ("object", object_), ("host", host)],
                source=index.modifier_attachment_compatibility.get((marker, object_, host)))
        return edges

    @property
    def fingerprint(self) -> str:
        return self.project.registry.fingerprint

    def suggestions(self, query: str, mode: ExploreMode) -> list[str]:
        query = fold_form(query)
        if mode == "category":
            query = query.replace(" ", "_")
        values = self.categories if mode == "category" else self.surfaces
        matches = (value for value in values if query in value)
        return sorted(matches, key=lambda value: (value != query, not value.startswith(query), value))[:16]

    def category(self, name: str, *, related: str | None, offset: int, limit: int) -> dict:
        name = fold_form(name).replace(" ", "_")
        if name not in self.categories:
            raise UnknownExplorationTarget("No category with that name in the loaded project.")
        if related is not None:
            related = fold_form(related).replace(" ", "_")
        reg = self.project.registry
        index = self.project.source_index
        direct_rules = self.uses.get(name, {})
        co_uses: dict[str, int] = defaultdict(int)
        for identifier in direct_rules:
            for other in self.rule_categories[identifier] - {name}:
                co_uses[other] += 1
        identifiers = [
            identifier for identifier in sorted(direct_rules)
            if related is None or identifier in self.uses.get(related, {})
        ]
        direct = sorted(word for category, word in index.category_members if category == name)
        members = sorted(
            word for word in self.forms_by_surface
            if reg.word_in_category(word, name)
        )
        inherited_roles = []
        own_roles = {row["role"] for row in self.relationships.get(name, ())
                     if row["kind"] == "selectional_role" and row["participants"][0][1] == name}
        for role, target in sorted(reg.selectional_roles.get(name, {}).items()):
            if role in own_roles:
                continue
            for ancestor in reg.cat_ancestors(name)[1:]:
                if any(row["kind"] == "selectional_role" and row["role"] == role
                       and row["participants"] == [("verb", ancestor), ("target", target)]
                       for row in self.relationships.get(ancestor, ())):
                    inherited_roles.append({
                        "role": role, "category": target, "from": ancestor,
                        "source": _source(index.categories.get(ancestor)),
                    })
                    break
        return {
            "fingerprint": self.fingerprint,
            "category": name, "source": _source(index.categories.get(name)),
            "ancestry": reg.cat_ancestors(name), "relationships": self.relationships.get(name, []),
            "inherited_roles": inherited_roles,
            "members": members, "direct_members": direct,
            "co_uses": sorted(co_uses.items(), key=lambda item: (-item[1], item[0])),
            "total": len(identifiers),
            "rules": [
                {**self._rule_json(identifier),
                 "positions": [use.to_json() for use in direct_rules[identifier]],
                 "related_positions": [
                     use.to_json() for use in self.uses.get(related, {}).get(identifier, [])
                 ]}
                for identifier in identifiers[offset:offset + limit]
            ],
        }

    @property
    def forms_by_surface(self):
        reg = self.project.registry
        return set(reg.lexicon) | set(reg.word_categories) | set(reg.plural_to_singular)

    def word(
        self, query: str, *, include_forms: bool, kind: ExploreRuleKind, offset: int, limit: int,
        route: ExploreRoute = "all",
    ) -> dict:
        reg = self.project.registry
        index = self.project.source_index
        form = fold_form(query)
        if not form:
            raise ValueError("Enter a word or lexical phrase.")
        senses = _lexical_senses(form, reg)
        permitted: dict[str, set[str]] = defaultdict(set)
        for sense, lemma in senses.items():
            for surface in self.forms_by_lemma[(sense, lemma)]:
                if surface != form and include_forms:
                    permitted[surface].add(sense)
        permitted[form].update(senses)
        words = {surface: _word_units(query if surface == form else surface, reg,
                                     allowed if surface != form else None)
                 for surface, allowed in permitted.items()}
        memberships = {surface: self._memberships(surface, units) for surface, units in words.items()}
        matches = []
        for identifier, positions in self.positions.items():
            rule = self.rules[identifier]
            rule_kind = "ask" if isinstance(rule, AskRule) else "pattern"
            if kind != "all" and kind != rule_kind:
                continue
            hits = []
            for position in positions:
                for surface, units in words.items():
                    for hit in self._position_hits(rule, position, surface, units, memberships[surface]):
                        hits.append({**hit, "spelling": query.strip() if surface == form else surface})
            for surface, paths in memberships.items():
                for cat in sorted(paths.keys() & self.rule_categories.get(identifier, set())):
                    for use in self.uses.get(cat, {}).get(identifier, ()):
                        if use.position is None:
                            hits.append({
                                **use.to_json(), "form": surface, "route": "condition",
                                "membership": paths[cat], "lexical_senses": [],
                            })
            if route != "all":
                hits = [hit for hit in hits if hit["route"] == route]
            if hits:
                priority = min(_ROUTE_ORDER[hit["route"]] for hit in hits)
                matches.append((priority, identifier, hits))
        matches.sort(key=lambda item: (item[0], item[1]))
        return {
            "fingerprint": self.fingerprint,
            "word": form, "known": bool(senses or words[form] or form in self.literals),
            "forms": [
                {"word": surface,
                 "senses": {unit.sense(): unit.features["lemma"] for unit in words[surface]},
                 "source": _source(index.lexicon.get(surface) or index.lexicon.get(
                     reg.plural_to_singular.get(surface, ""))),
                 "memberships": list(memberships[surface].values())}
                for surface in words
            ],
            "total": len(matches),
            "rules": [
                {**self._rule_json(identifier), "positions": sorted(
                    hits, key=lambda hit: (_ROUTE_ORDER[hit["route"]], hit["form"], hit["label"])
                )}
                for _, identifier, hits in matches[offset:offset + limit]
            ],
        }

    def selected_use(
        self, identifier: str, scope: str, path: list[int] | tuple[int, ...],
        query: str, route: str, senses: list[str] | None = None,
    ) -> tuple[Rule, Position, dict] | None:
        position = next((pos for pos in self.positions.get(identifier, ())
                         if (pos.scope, pos.path) == (scope, tuple(path))), None)
        if position is None:
            return None
        rule = self.rules[identifier]
        reg = self.project.registry
        form = fold_form(query)
        units = _word_units(query, reg, set(senses) if senses else None)
        memberships = self._memberships(form, units)
        hit = next((hit for hit in self._position_hits(rule, position, form, units, memberships)
                    if hit["route"] == route), None)
        return (rule, position, hit) if hit is not None else None

    def check_use(self, body: ExploreUseInput) -> dict:
        if body.fingerprint != self.fingerprint:
            raise StaleExploration("The project changed. Refresh the word results and try again.")
        selected = self.selected_use(
            body.rule_id, body.scope, body.path, body.word, body.route, body.senses,
        )
        if selected is None:
            raise UnknownExplorationTarget("This word use does not exist in the loaded project.")
        if body.text is None:
            seed = secrets.randbits(53) if body.seed is None else body.seed
            result = generate_use(self, *selected, seed, body.reference_year)
        else:
            if not body.text.strip():
                raise ValueError("Enter a sentence or question to verify.")
            result = verify_use(self, *selected, body.text, body.reference_year)
        return {**result, "fingerprint": self.fingerprint}

    def _memberships(self, form: str, units: list[Unit]) -> dict[str, dict]:
        reg = self.project.registry
        return {
            category: self._membership(form, category, units)
            for category in self.categories
            if any(_member(unit, category, reg) for unit in units)
        }

    def _membership(self, form: str, category: str, units: list[Unit]) -> dict:
        index = self.project.source_index
        reg = self.project.registry
        path = reg.category_membership_path(form, category)
        if not path:
            path = next((candidate for unit in units
                         if _member(unit, category, reg)
                         and (candidate := reg.category_membership_path(unit.features["lemma"], category))),
                        (form, category))
        direct = index.category_members.get((category, form))
        morphology = None
        if reg.root_sense(category) == "noun":
            lemma = reg.plural_to_singular.get(form)
            if lemma:
                morphology = index.morphology.get((lemma, "plural"))
        if morphology is None:
            morphology = index.morphology.get((form, "verb.lemma"))
        refs = [direct, morphology, index.category_members.get((path[1], path[0])),
                index.lexicon.get(path[0]), *(index.categories.get(cat) for cat in path[1:])]
        return {
            "category": category, "path": path, "direct": direct is not None,
            "sources": [ref.to_json() for ref in dict.fromkeys(ref for ref in refs if ref)],
        }

    def _position_hits(
        self, rule: Rule, position: Position, form: str,
        units: list[Unit], memberships: dict[str, dict],
    ) -> Iterator[dict]:
        token = position.token
        if token.lit is not None and form not in token.lit_options:
            return
        base = {
            "label": _position_label(position), "form": form, "slot": token.slot,
            "scope": position.scope, "path": position.path, "optional": position.optional,
            "type": token.type, "source": _source(self.position_source(rule, position)),
            "requirements": token.model_dump(exclude_defaults=True, exclude={
                "slot", "cat", "type", "lit", "opt",
            }),
        }
        if position.unbound_guard:
            base["unbound_guard"] = position.unbound_guard.to_json()
        if token.lit is not None:
            if form in token.lit_options:
                yield {**base, "route": "boundary" if token.lookahead else "literal",
                       "membership": None, "lexical_senses": []}
            return

        accepted = defaultdict(set)
        for unit in units:
            sense = unit.sense()
            if token.span:
                if token.enumeration_cat and not _member(unit, token.enumeration_cat, self.project.registry):
                    continue
                if any(
                    sense == "verb" if cat == "verb" else _member(unit, cat, self.project.registry)
                    for cat in _as_values(token.span_blocks)
                ):
                    continue
                accepted[("span", token.enumeration_cat)].add(sense)
            elif _candidate_slot(unit, token, self.project.registry):
                gate = token.cat or (token.common_noun_cat if sense == "noun" else None)
                accepted[("category" if gate else "type", gate)].add(sense)

        if token.qualifier_cat and token.qualifier_cat in memberships:
            accepted[("qualifier", token.qualifier_cat)].update(
                unit.sense() for unit in units if _member(unit, token.qualifier_cat, self.project.registry)
            )
        for (route, gate), senses in accepted.items():
            yield {**base, "route": route, "membership": memberships.get(gate),
                   "lexical_senses": sorted(sense for sense in senses if sense)}

_ROUTE_ORDER = {"literal": 0, "category": 1, "qualifier": 2, "boundary": 3,
                "type": 4, "span": 5, "condition": 6}


def _lexical_senses(form: str, reg: Registry) -> dict[str, str]:
    singular = reg.plural_to_singular.get(form, form)
    entry = reg.lexicon.get(form)
    inherited = entry is None and singular != form
    if inherited:
        entry = reg.lexicon.get(singular)
    if entry is None:
        return {}
    return {
        sense: singular if sense == "noun" else reg.verb_lemmas.get(form, form) if sense == "verb" else form
        for sense in noun_form_senses(reg, form, entry, inherited=inherited)
    }


def _word_units(query: str, reg: Registry, allowed: set[str] | None) -> list[Unit]:
    form = fold_form(query)
    reading = tokenize(query.strip(), contractions=reg.contractions, currency_symbols=tuple(reg.currencies),
                       initialisms=reg.category_members.get("dotted_initialism", ()), tracing=False)
    annotate_numbers(reading, reg)
    annotate_senses(reading, reg)
    condense_lexical_phrases(reading, reg)
    lexical = _lexical_senses(form, reg)
    # Read a numeric/date/formula construction through the normal pipeline.
    if not lexical or len(reading.units) != 1:
        reading = analyze(query.strip(), reg, tracing=False)
    if len(reading.units) != 1:
        return []
    unit = reading.units[0]
    senses = set(unit.senses()) | set(lexical)
    if allowed is not None:
        senses &= allowed
    result = []
    for sense in sorted(senses - {"punct"}):
        entry = reg.lexicon.get(form) or reg.lexicon.get(lexical.get(sense, ""))
        features = {**unit.features, "senses": [sense],
                    "lemma": lexical.get(sense, unit.features.get("lemma") or form)}
        if sense == "noun" and form in reg.plural_to_singular:
            features["number"] = "plural"
        elif entry is not None:
            if sense == "verb":
                features.pop("number", None)
            if number := entry.number_for_sense(sense):
                features["number"] = number
        result.append(Unit(unit.uid, unit.words, features))
    return result


def _member(unit: Unit, category: str, reg: Registry) -> bool:
    if unit.sense() != reg.root_sense(category):
        return False
    return any(reg.word_in_category(form, category) for form in (
        unit.features["lemma"], unit.features.get("fold", ""),
    ))


def _candidate_slot(unit: Unit, token: MatchToken, reg: Registry) -> bool:
    if token.cat and not _member(unit, token.cat, reg):
        return False
    sense = unit.sense()
    # Test the actual matcher for lexical conditions, with only the surrounding
    # structure left open. These probes never supply evidence for verification.
    probe = token
    if token.qualified or token.qualifier_cat or token.attributive_counted:
        probe = token.model_copy(update={
            "type": "noun" if token.type == "qualified" else token.type,
            "qualified": False, "qualifier_cat": None, "all_qualifiers": False,
            "attributive_counted": False,
        })
    if _slot_ok(unit, probe, reg):
        return True
    features = dict(unit.features)
    if sense == "noun":
        if probe.counted or probe.type in {"counted", "number"}:
            features.update(value_kind="count", value=2 if features.get("number") == "plural" else 1)
            # The requested noun supplies the head. The separate number in
            # a complete example is responsible for the declared bounds.
            if probe.value_min is not None or probe.value_max is not None:
                probe = probe.model_copy(update={"value_min": None, "value_max": None})
        if probe.possessed or probe.type == "possessed":
            features["owner"] = True
    if sense == "pronoun" and probe.type in {"name", "entity"}:
        features["obligations"] = [Obligation("pronoun", "refers", target=PATTERN)]
    return features != unit.features and _slot_ok(Unit(unit.uid, unit.words, features), probe, reg)


def _written_forms(unit: Unit) -> Iterator[tuple[str, str]]:
    """Surface and parser spelling of contiguous source words in a unit."""
    for start, first in enumerate(unit.words):
        written, parsed = first.source or first.surface, first.surface
        yield fold_form(written), fold_form(parsed)
        for word in unit.words[start + 1:]:
            written += word.before + (word.source or word.surface)
            parsed += " " + word.surface
            if len(written) > 256 and len(parsed) > 256:
                break
            yield fold_form(written), fold_form(parsed)


def _written_unit(unit: Unit) -> str:
    return fold_form("".join(
        (word.before if number else "") + (word.source or word.surface)
        for number, word in enumerate(unit.words)
    ))


def _uses_written_form(unit: Unit, route: str, form: str, senses: set[str], reg: Registry) -> bool:
    if route in {"literal", "boundary"}:
        return _written_unit(unit) == form
    sense = unit.sense()
    if route in {"category", "type"} and senses and sense not in senses:
        return False
    if route != "qualifier" and _written_unit(unit) == form:
        return True
    if route == "span":
        return any(written == form for written, _ in _written_forms(unit))

    feature = "qualifier" if route == "qualifier" else "lemma"
    key = unit.features.get(feature)
    if not isinstance(key, str):
        return False
    # Prefer the atomic dictionary spelling when one exists. A condensed
    # unit can contain that spelling in a different role, such as its owner.
    candidates = []
    for written, parsed in _written_forms(unit):
        lemma = _lexical_senses(written, reg)
        canonical = lemma.get(sense) if route != "qualifier" else None
        if key in (written, parsed, canonical) or (
            route == "qualifier" and key in lemma.values()
        ):
            candidates.append(written)
    if route == "qualifier":
        # Condensation retains the canonical qualifier. If an owner or head
        # shares it, the written source may contain competing inflections.
        return set(candidates) == {form}
    if unit.features.get("nominal_attribute") or unit.features.get("label"):
        return len(candidates) == 1 and candidates[0] == form
    return bool(candidates) and candidates[-1] == form


def verify_use(
    catalog: ExploreIndex, rule: Rule, position: Position, hit: dict, text: str,
    reference_year: int | None,
) -> dict:
    if position.unbound_guard and position.unbound_guard.runtime:
        return {"status": "unavailable", "detail": position.unbound_guard.detail}
    from ..kernel.engine import solve
    from ..kernel.patterns import match_ask, subsumes, trace_pattern_positions

    reg = catalog.project.registry
    form, route = hit["form"], hit["route"]
    senses = set(hit["lexical_senses"])

    def evidence(match):
        units = (match.token_units or {}).get(position.path, ())
        evidence_route = "category" if position.token.enumeration_cat and route == "span" else route
        return [
            unit.written.strip() for unit in units
            if _uses_written_form(unit, evidence_route, form, senses, reg)
        ]

    with trace_pattern_positions():
        result = solve(text, reg, tracing=False, reference_year=reference_year)
        if isinstance(rule, AskRule):
            if result.question is None:
                return {"status": "needs_context", "detail": "Enter a complete question."}
            selected = match_ask(result.question, reg, store=result.store)
            if selected is not None and selected[0].id == rule.id:
                if written := evidence(selected[2]):
                    return {"status": "confirmed", "bindings": written}
            else:
                target = match_ask(result.question, reg, store=result.store, target_id=rule.id)
                if selected is not None and target is not None and evidence(target[2]):
                    return {"status": "shadowed", "detail": f"Selected {selected[0].id}."}
                target = match_ask(result.question, reg, target_id=rule.id)
                if target is not None and evidence(target[2]):
                    return {"status": "needs_context", "detail": "The ask shape matched. Its consumer needs supporting facts."}
        elif position.scope == "sentence" and result.document is not None:
            shadowed = False
            for results in result.document.rule_results.values():
                for item in results:
                    if item.match.rule.id != rule.id or not (written := evidence(item.match)):
                        continue
                    if any(other is not item and other.match.rule.generation != "safety"
                           and subsumes(other.match, item.match, reg) for other in results):
                        shadowed = True
                    else:
                        status = "safety_match" if rule.generation == "safety" else "confirmed"
                        return {"status": status, "bindings": written}
            if shadowed:
                return {"status": "shadowed", "detail": "A more specific premise match took precedence."}
        elif position.scope != "sentence":
            return {"status": "unavailable", "detail": "The ordinary Designer trace does not report this pattern scope."}
    return {"status": "no_match", "detail": "The trace did not show this form in the selected rule position."}


def generate_use(
    catalog: ExploreIndex, rule: Rule, position: Position, hit: dict,
    seed: int, reference_year: int | None,
) -> dict:
    if position.unbound_guard:
        return {"status": "unavailable", "detail": position.unbound_guard.detail}
    from .ask_generation import generate_ask_scenario, list_ask_availability
    from .fillers import _domain, _load_fixtures, _token_nodes
    from .sample import GenerationError, generate_candidate, list_rule_availability

    project = catalog.project
    route, form = hit["route"], hit["form"]
    is_ask = isinstance(rule, AskRule)
    if (route not in {"literal", "category", "type"} or (is_ask and route == "literal")
            or (not is_ask and position.scope != "sentence")):
        return {"status": "unavailable", "detail": "Try a sentence or question for this position."}
    availability = list_ask_availability(project) if is_ask else list_rule_availability(project)
    target = next(item for item in availability if item.id == rule.id)
    supported = target.supports("ask_only") if is_ask else target.supported
    if not supported:
        return {"status": "unavailable", "detail": "Example generation is unavailable for this rule. Try your own text."}

    locks = {}
    structure = None
    if route == "literal":
        nodes = list(_token_nodes(rule.match["sentence"]))
        number = next(number for number, (path, _, _) in enumerate(nodes) if path == position.path)
        _, token, ancestors = nodes[number]
        if len(token.lit_options) > 1:
            structure = f"literal:{number}:{form}"
        elif ancestors:
            parent = next(number for number, (path, _, _) in enumerate(nodes) if path == ancestors[-1])
            structure = f"optional:{parent}:included"
    else:
        token = position.token
        domain = _domain(
            token, project.registry, _load_fixtures(project.root), include_entity_plurals=not is_ask,
        )
        lemmas = set(_lexical_senses(form, project.registry).values())
        compatible = sorted({
            filler.surface for filler in domain
            if fold_form(filler.surface) == form or (
                filler.identity in lemmas
                and fold_form(filler.surface).endswith(" " + form)
            )
        }, key=lambda surface: (fold_form(surface) != form, len(surface), surface))
        if not compatible:
            return {"status": "unavailable", "detail": "The generator has no filler for this exact form at this position."}
        locks = {token.slot: compatible[seed % min(len(compatible), 4)]}

    try:
        if is_ask:
            candidate = generate_ask_scenario(
                project, ask_id=rule.id, seed=seed, locked_bindings=locks,
                reference_year=reference_year, max_attempts=12,
            )
            text = candidate.text
        else:
            candidate = generate_candidate(
                project, rule_id=rule.id, seed=seed, locked_bindings=locks,
                structural_target=structure,
            )
            text = " ".join((*candidate.context_before, candidate.sentence, *candidate.context_after))
    except GenerationError as exc:
        return {"status": "search_exhausted", "detail": str(exc), "seed": seed}
    verification = verify_use(catalog, rule, position, hit, text, reference_year)
    if verification["status"] == "no_match":
        verification["status"] = "search_exhausted"
    return {**verification, "text": text, "seed": seed}
