"""Source-backed category and lexical exploration for one loaded project."""

from __future__ import annotations

import secrets
from collections import OrderedDict, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from threading import Lock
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
from .fillers import _FixtureCacheKey, _Fixtures, _leaf_tokens

Rule = PatternRule | AskRule
ExploreMode = Literal["category", "word"]
ExploreRuleKind = Literal["all", "pattern", "ask"]
UseRoute = Literal["literal", "boundary", "category", "type", "qualifier", "span"]
ExploreRoute = Literal[UseRoute, "all", "condition"]
ExploreWordView = Literal["focused", "broad", "conditions", "all"]
PositionKey = tuple[str, str | None, str, tuple[int, ...]]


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
    ask_form: str | None = Field(
        default=None, min_length=1, max_length=256,
        description="Copy ask_form from a form-specific question position, when present.",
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
    ask_form: str | None = None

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
        if self.position and self.position.ask_form:
            result["ask_form"] = self.position.ask_form
        return result


@dataclass(frozen=True)
class ExamplePlan:
    detail: str | None = None
    surfaces: tuple[str, ...] = ()
    structure: str | None = None
    ask_form: str | None = None

    def status_json(self) -> dict:
        if self.detail:
            return {"status": "unavailable", "detail": self.detail}
        return {"status": "can_try", **({"ask_form": self.ask_form} if self.ask_form else {})}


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
        self.ask_forms = {
            (ask.id, ask.question_form): ask for ask in reg.ask_forms if ask.question_form != "default"
        }
        self.positions: dict[str, list[Position]] = {}
        self.form_positions: dict[PositionKey, Position] = {}
        self.uses: dict[str, dict[str, list[CategoryUse]]] = defaultdict(dict)
        self.rule_categories: dict[str, set[str]] = defaultdict(set)
        self.predicates: dict[tuple[str, str | None], list[dict]] = {}
        self.agreement_peers: dict[PositionKey, tuple[Position, ...]] = {}
        self.confirmed: OrderedDict[tuple, dict] = OrderedDict()
        self._evidence_lock = Lock()
        self._cached_example = lru_cache(maxsize=512)(self._example)
        self._cached_example_blockers = lru_cache(maxsize=128)(self._example_blockers)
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

        for rule in (*reg.rules, *reg.ask_forms):
            ask_form = rule.question_form if isinstance(rule, AskRule) and rule.question_form != "default" else None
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
                    position = Position(scope, path, token, bool(parents), guard, ask_form)
                    positions.append(position)
                    self.form_positions[rule.id, ask_form, scope, path] = position
                    self.literals.update(token.lit_options)
                    for field, values in position.categories.items():
                        for cat in _as_values(values):
                            use = CategoryUse(cat, _position_label(position), field,
                                              self.position_source(rule, position), position)
                            self.uses[cat].setdefault(rule.id, []).append(use)
                            self.rule_categories[rule.id].add(cat)
            self.positions.setdefault(rule.id, []).extend(positions)
            for position in positions:
                self.agreement_peers[rule.id, ask_form, position.scope, position.path] = tuple(
                    peer for peer in positions if peer.token.slot and peer.scope == position.scope
                    and (not peer.optional or position.path[:len(peer.path) - 1] == peer.path[:-1])
                )
            predicates = []
            for number, predicate in enumerate(rule.where):
                data = predicate.model_dump(exclude_none=True)
                name, body = next(iter(data.items()))
                source = self._predicate_source(rule, number)
                info = {"name": name, "arguments": body, "source": _source(source)}
                if ask_form:
                    info["ask_form"] = ask_form
                predicates.append(info)
                for key in _PREDICATE_CATEGORIES.get(name, ()):
                    for cat in _as_values(body.get(key)):
                        use = CategoryUse(cat, f"{name} · where {number + 1}", key, source)
                        self.uses[cat].setdefault(rule.id, []).append(use)
                        self.rule_categories[rule.id].add(cat)
            self.predicates[rule.id, ask_form] = predicates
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
                self._predicate_source(rule, number)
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
        if position.ask_form:
            return sources.ask_form_tokens.get((rule.id, position.ask_form, position.path)) or self.rule_source(rule)
        paths = (sources.pattern_question_paths if isinstance(rule, PatternRule)
                 and position.scope == "question" else sources.rule_token_paths)
        return paths.get((rule.id, position.path)) or self.rule_source(rule)

    def rule_source(self, rule: Rule) -> SourceRef | None:
        sources = self.project.source_index
        if isinstance(rule, AskRule):
            return sources.ask_forms.get((rule.id, rule.question_form)) or sources.asks.get(rule.id)
        return sources.rules.get(rule.id)

    def _predicate_source(self, rule: Rule, number: int) -> SourceRef | None:
        sources = self.project.source_index
        if isinstance(rule, AskRule) and rule.question_form != "default":
            return sources.ask_form_where.get((rule.id, rule.question_form, number))
        return sources.rule_where.get((rule.id, number))

    def _rule_for_form(self, identifier: str, ask_form: str | None) -> Rule:
        if ask_form is None or ask_form == "default":
            return self.rules[identifier]
        return self.ask_forms[identifier, ask_form]

    def _rule_json(self, identifier: str) -> dict:
        rule = self.rules[identifier]
        return {
            "id": identifier,
            "kind": "ask" if isinstance(rule, AskRule) else "pattern",
            "description": getattr(rule, "description", None),
            "generation": getattr(rule, "generation", None) if isinstance(rule, PatternRule) else None,
            "source": _source(self.rule_source(rule)),
            "conditions": self.predicates[identifier, None] + (
                [predicate for name in rule.alternate_forms for predicate in self.predicates[identifier, name]]
                if isinstance(rule, AskRule) else []
            ),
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
        route: ExploreRoute = "all", view: ExploreWordView = "all",
        reference_year: int | None = None,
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
        counts = dict.fromkeys(("focused", "broad", "conditions"), 0)
        with self._evidence_lock:
            confirmed = dict(self.confirmed)
        for identifier, positions in self.positions.items():
            rule = self.rules[identifier]
            rule_kind = "ask" if isinstance(rule, AskRule) else "pattern"
            if kind != "all" and kind != rule_kind:
                continue
            hits = []
            primary = set()
            for position in positions:
                form_rule = self._rule_for_form(identifier, position.ask_form)
                for surface, units in words.items():
                    for hit in self._position_hits(form_rule, position, surface, units, memberships[surface]):
                        if isinstance(rule, AskRule) and rule.alternate_forms and hit["evidence"] != "condition":
                            key = (position.scope, position.path, hit["slot"], surface,
                                   hit["route"], tuple(hit["lexical_senses"]))
                            if not position.ask_form:
                                primary.add(key)
                            elif key in primary:
                                continue
                        hits.append({**hit, "spelling": query.strip() if surface == form else surface})
            for surface, paths in memberships.items():
                for cat in sorted(paths.keys() & self.rule_categories.get(identifier, set())):
                    for use in self.uses.get(cat, {}).get(identifier, ()):
                        if use.position is None:
                            hits.append({
                                **use.to_json(), "form": surface, "route": "condition",
                                "membership": paths[cat], "lexical_senses": [], "evidence": "condition",
                            })
            if route != "all":
                hits = [hit for hit in hits if hit["route"] == route]
            for hit in hits:
                if hit["evidence"] == "condition":
                    continue
                key = self._evidence_key(identifier, hit, hit["spelling"], reference_year)
                if example := confirmed.get(key):
                    hit.update(evidence="confirmed", confirmation=example)
            for group in {_EVIDENCE_VIEW[hit["evidence"]] for hit in hits}:
                counts[group] += 1
            if view != "all":
                hits = [hit for hit in hits if _EVIDENCE_VIEW[hit["evidence"]] == view]
            if hits:
                hits.sort(key=lambda hit: _hit_rank(hit, form))
                priority = _hit_rank(hits[0], form)[:3]
                matches.append((priority, identifier, hits))
        matches.sort(key=lambda item: (item[0], item[1]))
        page = matches[offset:offset + limit]
        if any(hit["evidence"] != "condition" for _, _, hits in page for hit in hits):
            from .fillers import _load_fixtures

            fixtures = _load_fixtures(self.project.root)
            for _, identifier, hits in page:
                for hit in hits:
                    if hit["evidence"] != "condition":
                        hit["example"] = self._example_for(identifier, hit, fixtures).status_json()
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
            "view": view, "counts": counts,
            "total": len(matches),
            "rules": [
                {**self._rule_json(identifier), "positions": hits}
                for _, identifier, hits in page
            ],
        }

    def selected_use(
        self, identifier: str, scope: str, path: list[int] | tuple[int, ...],
        query: str, route: str, senses: list[str] | None = None, ask_form: str | None = None,
    ) -> tuple[Rule, Position, dict] | None:
        rule = self.rules.get(identifier)
        if rule is None or (ask_form is not None and not isinstance(rule, AskRule)):
            return None
        if ask_form is not None:
            names = (None if ask_form == "default" else ask_form,)
        elif isinstance(rule, AskRule):
            names = (None, *rule.alternate_forms)
        else:
            names = (None,)
        positions = [
            position for name in names
            if (position := self.form_positions.get((identifier, name, scope, tuple(path)))) is not None
        ]
        if not positions:
            return None
        reg = self.project.registry
        form = fold_form(query)
        units = _word_units(query, reg, set(senses) if senses else None)
        memberships = self._memberships(form, units)
        condition = None
        for position in positions:
            form_rule = self._rule_for_form(identifier, position.ask_form)
            for hit in self._position_hits(form_rule, position, form, units, memberships):
                if hit["route"] != route:
                    continue
                if ask_form is not None:
                    hit["ask_form"] = ask_form
                if hit["evidence"] != "condition":
                    return form_rule, position, hit
                if condition is None:
                    condition = (form_rule, position, hit)
        return condition

    def check_use(self, body: ExploreUseInput) -> dict:
        if body.fingerprint != self.fingerprint:
            raise StaleExploration("The project changed. Refresh the word results and try again.")
        selected = self.selected_use(
            body.rule_id, body.scope, body.path, body.word, body.route, body.senses, body.ask_form,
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
        if result["status"] == "confirmed":
            hit = selected[2]
            key = self._evidence_key(body.rule_id, hit, body.word, body.reference_year)
            confirmation = {"text": result.get("text") or body.text, "bindings": result["bindings"]}
            if "ask_form" in result:
                confirmation["ask_form"] = result["ask_form"]
            with self._evidence_lock:
                self.confirmed[key] = confirmation
                self.confirmed.move_to_end(key)
                if len(self.confirmed) > 512:
                    self.confirmed.popitem(last=False)
        return {**result, "fingerprint": self.fingerprint}

    @staticmethod
    def _evidence_key(identifier: str, hit: dict, spelling: str, reference_year: int | None) -> tuple:
        return (
            identifier, hit.get("ask_form"), hit["scope"], hit["path"], hit["route"], tuple(hit["lexical_senses"]),
            " ".join(spelling.replace("’", "'").split()), reference_year,
        )

    def _example_for(self, identifier: str, hit: dict, fixtures: _Fixtures) -> ExamplePlan:
        if hit["evidence"] == "condition":
            return ExamplePlan(_condition_detail(hit))
        scope, path, route, form = (hit[key] for key in ("scope", "path", "route", "form"))
        senses = tuple(hit["lexical_senses"])

        def plan(name: str | None) -> ExamplePlan:
            return self._cached_example(identifier, name, scope, path, route, form, senses, fixtures.cache_key)

        if name := hit.get("ask_form"):
            return plan(None if name == "default" else name)
        rule = self.rules[identifier]
        if not isinstance(rule, AskRule) or not rule.alternate_forms:
            return plan(None)
        for name, alternate in rule.alternate_forms.items():
            if alternate.prefer_for_generation and self._shares_ask_use(identifier, name, hit):
                if not (example := plan(name)).detail:
                    return example
        primary = plan(None)
        if primary.detail:
            for name, alternate in rule.alternate_forms.items():
                if not alternate.prefer_for_generation and self._shares_ask_use(identifier, name, hit):
                    if not (example := plan(name)).detail:
                        return example
        return primary

    def _shares_ask_use(self, identifier: str, name: str, hit: dict) -> bool:
        position = self.form_positions.get((identifier, name, hit["scope"], hit["path"]))
        if position is None or position.token.slot != hit["slot"]:
            return False
        selected = self.selected_use(
            identifier, hit["scope"], hit["path"], hit["form"], hit["route"], hit["lexical_senses"], name,
        )
        return selected is not None and selected[2]["evidence"] != "condition"

    def _example_blockers(
        self, identifier: str, ask_form: str | None, fixture_key: _FixtureCacheKey,
    ) -> tuple[str, ...]:
        from .ask_generation import _ask_mode_blockers
        from .constraints import _rule_blockers

        rule = self._rule_for_form(identifier, ask_form)
        if isinstance(rule, AskRule):
            return _ask_mode_blockers(self.project, rule, "ask_only")
        fixtures = _Fixtures(fixture_key[0], {}, fixture_key[1])
        return _rule_blockers(rule, self.project.registry, fixtures)

    def _example(
        self, identifier: str, ask_form: str | None, scope: str, path: tuple[int, ...], route: UseRoute,
        form: str, senses: tuple[str, ...], fixture_key: _FixtureCacheKey,
    ) -> ExamplePlan:
        from .ask_generation import _ask_token_domain
        from .constraints import (
            _absent_categories,
            _agreement_domain,
            _known_category_requirements_allow,
            _locked_agreement_conflict,
            _outside_categories,
            _outside_slot_categories,
            _reference_form_allowed,
            _slot_category_exclusions,
        )
        from .fillers import _domain, _generation_predicates, _locked_number_fillers, _token_nodes
        from .modifier_frames import ModifierBudget, ModifierFrames

        rule = self._rule_for_form(identifier, ask_form)
        position = self.form_positions[identifier, ask_form, scope, path]
        if position.unbound_guard:
            return ExamplePlan(position.unbound_guard.detail)
        is_ask = isinstance(rule, AskRule)
        if (route not in {"literal", "category", "type"} or is_ask and route == "literal"
                or not is_ask and scope != "sentence"):
            return ExamplePlan("Example generation does not target this kind of position.")
        if isinstance(rule, PatternRule) and rule.generation in {"safety", "reader-only"}:
            return ExamplePlan(f"The rule is marked {rule.generation!r} for generation.")

        reg = self.project.registry
        token = position.token
        fixtures = _Fixtures(fixture_key[0], {}, fixture_key[1])
        predicates = _generation_predicates(rule)
        category_predicates = tuple(
            p for p in predicates if p.bound_requires_category or p.bound_rejects_category
        )
        if is_ask:
            domain = _ask_token_domain(self.project, rule, token)
            absent = tuple(p.absent["cat"] for p in predicates if p.absent)
            exclusions = tuple((p.slot_not_category["slot"], p.slot_not_category["cat"])
                               for p in predicates if p.slot_not_category)
        else:
            domain = _agreement_domain(
                token, _domain(token, reg, fixtures, include_entity_plurals=True), reg,
                (set(predicate.same_number) for predicate in predicates if predicate.same_number),
            )
            domain = [*domain, *_locked_number_fillers(token, form, reg)]
            absent = _absent_categories(rule)
            exclusions = _slot_category_exclusions(rule)
        compatible = []
        if route != "literal":
            lexical = _lexical_senses(form, reg)
            lemmas = {lemma for sense, lemma in lexical.items() if sense in senses}
            compatible = [
                filler for filler in domain
                if (fold_form(filler.surface) == form or (
                    filler.identity in lemmas and fold_form(filler.surface).endswith(" " + form)
                )) and (filler.kind not in lexical or filler.kind in senses)
            ]
            if not compatible:
                return ExamplePlan(
                    f"The generator has no filler for {form!r} with this position’s form requirements."
                )
            compatible = [
                filler for filler in compatible
                if _outside_categories(filler, absent, reg)
                and _outside_slot_categories(filler, token.slot, exclusions, reg)
            ]
            if not compatible:
                return ExamplePlan(f"The generator’s category restrictions exclude {form!r} at {token.slot}.")

        if token.slot and compatible:
            guarded = {
                p.path for p in self.positions[identifier]
                if p.scope == scope and p.ask_form == ask_form and p.unbound_guard
            }
            leaves = [
                (leaf_path, leaf, parents)
                for leaf_path, leaf, parents in _leaf_tokens(rule.match[scope])
                if leaf_path not in guarded
                and (not is_ask or leaf.slot not in rule.generation.omit_slots)
            ]
            forced = next((parents for leaf_path, _, parents in leaves if leaf_path == path), None)
            if forced is None:
                return ExamplePlan(f"Example generation omits {token.slot}.")
            required = {
                leaf.slot: leaf for _, leaf, parents in leaves
                if leaf.slot and all(parent in forced for parent in parents)
            }
            active = set(required)
            compatible = [
                filler for filler in compatible
                if _known_category_requirements_allow(filler, token.slot, active, {}, category_predicates, reg)
            ]
            if not compatible:
                return ExamplePlan(f"The branch’s category requirements exclude {form!r} at {token.slot}.")
            if token.determinerless_category or any(filler.reference_form for filler in compatible):
                preceding = set()
                for leaf_path, prev, parents in reversed(leaves):
                    if leaf_path >= path:
                        continue
                    candidates = _ask_token_domain(self.project, rule, prev) if is_ask else _domain(prev, reg, fixtures)
                    preceding.update(reg.word_in_category(filler.identity, "possessive_determiner")
                                     for filler in candidates)
                    if all(parent in forced for parent in parents):
                        break
                else:
                    preceding.add(False)
                compatible = [
                    filler for filler in compatible
                    if any(_reference_form_allowed(token, filler, reg, possessive=possessive)
                           for possessive in preceding or {False})
                ]
                if not compatible:
                    return ExamplePlan(f"{form!r} has no rendering with the determiner required for {token.slot}.")

            @lru_cache(maxsize=None)
            def agreement_domain(slot: str):
                peer = required[slot]
                fillers = (_ask_token_domain(self.project, rule, peer) if is_ask else
                           _agreement_domain(
                               peer, _domain(peer, reg, fixtures, include_entity_plurals=True), reg,
                               (set(p.same_number) for p in predicates if p.same_number),
                           ))
                return tuple(filler for filler in fillers
                             if _outside_categories(filler, absent, reg)
                             and _outside_slot_categories(filler, slot, exclusions, reg)
                             and _known_category_requirements_allow(filler, slot, active, {}, category_predicates, reg))

            viable = []
            conflict = None
            for filler in compatible:
                if reason := _locked_agreement_conflict(
                    predicates, token.slot, filler, active, agreement_domain, reg,
                ):
                    conflict = reason
                else:
                    viable.append(filler)
            if not viable:
                return ExamplePlan(conflict)
            compatible = viable

        if isinstance(rule, PatternRule) and token.slot and compatible:
            frames = [
                (p.modifier, p.host, p.object, p.host_type, p.nominal_host)
                for predicate in predicates
                if (p := predicate.modifier_host_compatible) is not None and p.modifier == token.slot
            ]
            if frames:
                attributes = [
                    (p.attribute, p.noun, p.when_declared)
                    for predicate in predicates
                    if (p := predicate.attribute_compatible) is not None
                ]
                join = ModifierFrames(token.slot, frames, attributes, ModifierBudget(8_192))

                @lru_cache(maxsize=None)
                def peer_domain(slot: str, modifier):
                    return join.distinct_domain(slot, (
                        filler for peer in self.positions[identifier]
                        if peer.scope == scope and peer.token.slot == slot and peer.unbound_guard is None
                        for filler in _domain(peer.token, reg, fixtures, include_entity_plurals=True)
                        if _outside_categories(filler, absent, reg)
                        and _outside_slot_categories(filler, slot, exclusions, reg)
                        and _known_category_requirements_allow(
                            filler, slot, active, {token.slot: modifier}, category_predicates, reg,
                        )
                    ))

                compatible = [
                    filler for filler in compatible
                    if join.supports(
                        reg, {token.slot: filler}, lambda slot: peer_domain(slot, filler),
                    ) is not False
                ]
                if not compatible:
                    related = ", ".join(join.slots[1:])
                    return ExamplePlan(
                        f"The generator found no combination of {related} that satisfies "
                        f"the modifier conditions for {form!r}."
                    )

        if blockers := self._cached_example_blockers(identifier, ask_form, fixture_key):
            return ExamplePlan("Example generation is unavailable. " + ". ".join(blockers[:2]) + ".")
        structure = None
        if route == "literal":
            nodes = list(_token_nodes(rule.match["sentence"]))
            number = next(number for number, (node_path, _, _) in enumerate(nodes) if node_path == path)
            _, token, ancestors = nodes[number]
            if len(token.lit_options) > 1:
                structure = f"literal:{number}:{form}"
            elif ancestors:
                parent = next(number for number, (node_path, _, _) in enumerate(nodes) if node_path == ancestors[-1])
                structure = f"optional:{parent}:included"
        surfaces = tuple(sorted(
            {filler.surface for filler in compatible},
            key=lambda surface: (fold_form(surface) != form, len(surface), surface),
        ))
        family = self.rules[identifier]
        selected_form = rule.question_form if is_ask and isinstance(family, AskRule) and family.alternate_forms else None
        return ExamplePlan(surfaces=surfaces, structure=structure, ask_form=selected_form)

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
        if position.ask_form:
            base["ask_form"] = position.ask_form
        if position.unbound_guard:
            base["unbound_guard"] = position.unbound_guard.to_json()
        if token.lit is not None:
            condition = token.lookahead or (position.unbound_guard and position.unbound_guard.runtime)
            yield {**base, "route": "boundary" if token.lookahead else "literal",
                   "evidence": "condition" if condition else "specific",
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
            viable, blocked = self._screen_senses(rule, position, route, units, senses)
            context = self._context_conditions(rule, position)
            common = {**base, "route": route, "membership": memberships.get(gate)}
            if viable:
                condition = token.lookahead or (position.unbound_guard and position.unbound_guard.runtime)
                narrow = gate and gate != self.project.registry.root_sense(gate)
                yield {**common, "lexical_senses": sorted(viable), "constraints": context,
                       "evidence": "condition" if condition else "specific" if narrow else "broad"}
            if blocked:
                yield {**common, "lexical_senses": sorted(blocked), "evidence": "condition",
                       "constraints": list({(item["name"], item["detail"]): item
                                            for item in blocked.values()}.values())}

    def _screen_senses(
        self, rule: Rule, position: Position, route: str, units: list[Unit], senses: set[str],
    ) -> tuple[set[str], dict[str, dict]]:
        # The word can appear inside a span or as a qualifier without becoming
        # the lemma of the bound unit. Leave those checks to a complete trace.
        if (route in {"span", "qualifier"} or position.token.context_role
                or position.unbound_guard and position.unbound_guard.runtime):
            return senses, {}
        reg = self.project.registry
        token = position.token
        slot = token.slot
        relevant = [
            pred for pred in self.predicates[rule.id, position.ask_form]
            if pred["name"] in {"absent", "slot_not_category", "same_number", "number_compatible", "same_lemma"}
        ]
        if not relevant:
            return senses, {}
        peers = self.agreement_peers[rule.id, position.ask_form, position.scope, position.path]

        def blocker(unit: Unit, pred: dict) -> str | None:
            name, args = pred["name"], pred["arguments"]
            lemma, fold = unit.features["lemma"], unit.features.get("fold", "")
            if name == "slot_not_category" and args["slot"] == slot:
                cat = args["cat"]
                if reg.word_in_category(lemma, cat) or (
                    token.bare and reg.word_in_category(fold, cat)
                ):
                    return f"{slot} excludes members of {cat}."
            if name == "absent" and unit.sense() not in {"name", "pronoun"}:
                cat = args["cat"]
                if reg.word_in_category(lemma, cat):
                    return f"The rule excludes {cat} from this reading."
            if name in {"same_number", "number_compatible"} and slot in args:
                number = _overt_number(unit, reg)
                if number and slot not in rule.disambiguates:
                    for peer in peers:
                        other = peer.token
                        expected = other.number or (
                            "plural" if other.type in {"plural", "bare_plural", "generic_plural"} else None
                        )
                        if other.slot != slot and other.slot in args and expected and number != expected:
                            return f"{slot} is {number} and {other.slot} requires {expected} agreement."
            if name == "same_lemma" and slot in args and unit.sense() not in {"name", "pronoun"}:
                for peer in peers:
                    other = peer.token
                    if other.slot == slot or other.slot not in args or not other.cat:
                        continue
                    forms = self.forms_by_lemma.get((reg.root_sense(other.cat), lemma), ())
                    if not any(reg.word_in_category(form, other.cat) for form in (*forms, lemma)):
                        return f"{lemma!r} has no form in {other.cat} with the same lemma for {other.slot}."
            return None

        blocked = {}
        for unit in units:
            if unit.sense() in senses:
                for pred in relevant:
                    if detail := blocker(unit, pred):
                        blocked[unit.sense()] = {**pred, "detail": detail, "status": "excluded"}
                        break
        return senses - blocked.keys(), blocked

    def _context_conditions(self, rule: Rule, position: Position) -> list[dict]:
        slot = position.token.slot
        context: dict[str, dict] = {}
        for pred in self.predicates[rule.id, position.ask_form]:
            name, args = pred["name"], pred["arguments"]
            if name == "modifier_host_compatible" and slot in (
                args["modifier"], args["host"], args.get("object"), args.get("nominal_host"),
            ):
                parts = f"{args['modifier']} must fit {args['host']}"
                if obj := args.get("object"):
                    parts += f" with the same object in {obj}"
                if nominal := args.get("nominal_host"):
                    parts += f" (with {nominal} as a possible nominal host)"
                detail = parts + "."
            elif name == "attribute_compatible" and slot in (args["attribute"], args["noun"]):
                detail = f"{args['attribute']} must be compatible with {args['noun']} when both bind."
            elif name in {"same_lemma", "same_surface", "same_number", "number_compatible"} and slot in args:
                detail = f"{name.replace('_', ' ').capitalize()} applies to {', '.join(args)}."
            else:
                continue
            note = context.setdefault(detail, {**pred, "detail": detail, "status": "needs_context", "sources": []})
            if pred["source"] and pred["source"] not in note["sources"]:
                note["sources"].append(pred["source"])
        return list(context.values())

_ROUTE_ORDER = {"literal": 0, "category": 1, "qualifier": 2, "type": 3,
                "span": 4, "boundary": 5, "condition": 6}
_EVIDENCE_ORDER = {"confirmed": 0, "specific": 1, "broad": 2, "condition": 3}
_EVIDENCE_VIEW = {"confirmed": "focused", "specific": "focused", "broad": "broad",
                  "condition": "conditions"}


def _hit_rank(hit: dict, queried_form: str) -> tuple:
    return (_EVIDENCE_ORDER[hit["evidence"]], hit["form"] != queried_form,
            _ROUTE_ORDER[hit["route"]], hit["form"], hit["label"])


def _condition_detail(hit: dict) -> str:
    if guard := hit.get("unbound_guard"):
        return guard["detail"]
    if constraints := hit.get("constraints"):
        return constraints[0]["detail"]
    return "This position checks a boundary in the rule."


def _overt_number(unit: Unit, reg: Registry) -> str | None:
    if unit.features.get("value_kind") == "count":
        return "singular" if unit.features.get("value") == 1 else "plural"
    form = unit.features.get("fold", "")
    sense = unit.sense()
    if sense == "noun" and form in reg.plural_to_singular:
        return "plural"
    entry = reg.lexicon.get(form)
    if entry and sense == "noun":
        return entry.number or "singular"
    if entry and sense in {"verb", "auxiliary", "modal", "pronoun", "determiner"}:
        return entry.number_for_sense(sense)
    return None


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
    sense = unit.sense()
    if token.cat and not _member(unit, token.cat, reg):
        # A capitalized name can realize a noun category's licensed bare
        # reference. The matcher still checks the slot's actual category.
        if not (
            sense == "name" and reg.root_sense(token.cat) == "noun"
            and token.bare_reference_category
            and reg.word_in_category(unit.features["lemma"], token.bare_reference_category)
        ):
            return False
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
    if hit["evidence"] == "condition":
        return {"status": "unavailable", "detail": _condition_detail(hit)}
    from ..kernel.engine import solve
    from ..kernel.patterns import match_ask, subsumes, trace_pattern_positions

    reg = catalog.project.registry
    form, route = hit["form"], hit["route"]
    senses = set(hit["lexical_senses"])

    def evidence(match, matched_position=position):
        units = (match.token_units or {}).get(matched_position.path, ())
        evidence_route = "category" if matched_position.token.enumeration_cat and route == "span" else route
        return [
            unit.written.strip() for unit in units
            if _uses_written_form(unit, evidence_route, form, senses, reg)
        ]

    with trace_pattern_positions():
        result = solve(text, reg, tracing=False, reference_year=reference_year)
        if isinstance(rule, AskRule):
            if result.question is None:
                return {"status": "needs_context", "detail": "Enter a complete question."}
            requested_form = hit.get("ask_form")
            family = catalog.rules[rule.id]

            def ask_evidence(match_result):
                ask, _, matched = match_result
                if ask.question_form == rule.question_form:
                    return evidence(matched)
                if requested_form is None and catalog._shares_ask_use(ask.id, ask.question_form, hit):
                    matched_position = catalog.form_positions[ask.id, ask.question_form, position.scope, position.path]
                    return evidence(matched, matched_position)
                return []

            selected = match_ask(result.question, reg, store=result.store)
            if selected is not None and selected[0].id == rule.id and (
                requested_form is None or selected[0].question_form == requested_form
            ):
                if written := ask_evidence(selected):
                    confirmed = {"status": "confirmed", "bindings": written}
                    if isinstance(family, AskRule) and family.alternate_forms:
                        confirmed["ask_form"] = selected[0].question_form
                    return confirmed
            else:
                target = match_ask(result.question, reg, store=result.store,
                                   target_id=rule.id, target_form=requested_form)
                if selected is not None and target is not None and ask_evidence(target):
                    winner = selected[0]
                    detail = winner.id if winner.id != rule.id else f"{winner.id} ({winner.question_form})"
                    return {"status": "shadowed", "detail": f"Selected {detail}."}
                target = match_ask(result.question, reg, target_id=rule.id, target_form=requested_form)
                if target is not None and ask_evidence(target):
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
    from .ask_generation import generate_ask_scenario
    from .fillers import _load_fixtures
    from .modifier_frames import ModifierBudget, ModifierSearchLimit
    from .sample import GenerationError, generate_candidate

    project = catalog.project
    plan = catalog._example_for(rule.id, hit, _load_fixtures(project.root))
    if plan.detail:
        return {"status": "unavailable", "detail": plan.detail}
    is_ask = isinstance(rule, AskRule)
    # An exact word can have several valid counted or referential renderings.
    # The seed picks the starting rendering and they share one retry budget.
    surfaces = plan.surfaces[:4] or (None,)
    start = seed % len(surfaces)
    surfaces = surfaces[start:] + surfaces[:start]
    attempts, extra = divmod(12 if is_ask else 64, len(surfaces))
    modifier_budget = ModifierBudget()
    failure = {}
    for index, surface in enumerate(surfaces):
        locks = {position.token.slot: surface} if surface is not None else {}
        max_attempts = attempts + (index < extra)
        try:
            if is_ask:
                candidate = generate_ask_scenario(
                    project, ask_id=rule.id, ask_form=plan.ask_form, seed=seed, locked_bindings=locks,
                    reference_year=reference_year, max_attempts=max_attempts,
                )
                text = candidate.text
            else:
                candidate = generate_candidate(
                    project, rule_id=rule.id, seed=seed, locked_bindings=locks,
                    structural_target=plan.structure, max_attempts=max_attempts,
                    modifier_budget=modifier_budget,
                )
                text = " ".join((*candidate.context_before, candidate.sentence, *candidate.context_after))
        except ModifierSearchLimit as exc:
            return {"status": "search_exhausted", "reason": "modifier_work_budget",
                    "detail": str(exc), "seed": seed}
        except GenerationError as exc:
            if not failure:
                failure = {"status": "search_exhausted", "detail": str(exc)}
            continue
        verification = verify_use(catalog, rule, position, hit, text, reference_year)
        if verification["status"] == "confirmed":
            return {**verification, "text": text, "seed": seed}
        if verification["status"] == "no_match":
            verification["status"] = "search_exhausted"
        if not failure or "text" not in failure:
            failure = {**verification, "text": text}
    return {**failure, "seed": seed}
