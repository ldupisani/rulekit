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
from .candidate import RuleAvailability
from .catalogue import Catalogue
from .constraints import _unbound_optional_paths
from .fillers import _FixtureCacheKey, _Fixtures, _leaf_tokens

Rule = PatternRule | AskRule | RuleAvailability
ExploreMode = Literal["category", "word", "rule"]
ExploreRuleKind = Literal["all", "pattern", "ask"]
UseRoute = Literal["literal", "boundary", "category", "type", "qualifier", "span"]
ExploreRoute = Literal[UseRoute, "all", "condition"]
ExploreWordView = Literal["focused", "broad", "conditions", "all"]
GraphEdgeFamily = Literal[
    "membership",
    "taxonomy",
    "semantic_roles",
    "contrast",
    "compatibility",
    "rule_focused",
    "rule_broad",
    "rule_conditions",
    "co_use",
]
PositionKey = tuple[str, str | None, str, tuple[int, ...]]

ALL_EDGE_FAMILIES: tuple[str, ...] = (
    "membership",
    "taxonomy",
    "semantic_roles",
    "contrast",
    "compatibility",
    "rule_focused",
    "rule_broad",
    "rule_conditions",
    "co_use",
)
DEFAULT_EDGE_FAMILIES: tuple[str, ...] = (
    "membership",
    "taxonomy",
    "semantic_roles",
    "contrast",
    "rule_focused",
    "rule_conditions",
)
_EXCLUSION_PREDICATES: frozenset[str] = frozenset({
    "slot_not_category",
    "absent",
    "bound_rejects_category",
})
_COMPATIBILITY_SHORT_LABELS: dict[str, str] = {
    "attribute_compatibility": "attr",
    "measure_holder_compatibility": "holder",
    "partitive_measure_compatibility": "partitive",
    "adverb_verb_compatibility": "adverb",
}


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
        # The present-tense position licenses a specific inflection of its
        # base. Keep that link local to the position. The base category can
        # still be surface-only in every other use.
        self.present_forms: dict[str, dict[str, str]] = defaultdict(dict)
        if reg.notation:
            for role in reg.notation.roles.values():
                if role.kind == "present":
                    base, singular = role.words
                    self.present_forms[singular][role.categories[0]] = base
        self.predicates: dict[tuple[str, str | None], list[dict]] = {}
        self.agreement_peers: dict[PositionKey, tuple[Position, ...]] = {}
        self.confirmed: OrderedDict[tuple, dict] = OrderedDict()
        self._evidence_lock = Lock()
        self._cached_example = lru_cache(maxsize=512)(self._example)
        self._cached_example_blockers = lru_cache(maxsize=128)(self._example_blockers)
        self.literals: set[str] = set()
        self.rule_literals: dict[str, list[str]] = {}
        self.forms_by_lemma: dict[tuple[str, str], set[str]] = defaultdict(set)
        for form in set(reg.lexicon) | set(reg.plural_to_singular):
            for sense, lemma in _lexical_senses(form, reg).items():
                self.forms_by_lemma[(sense, lemma)].add(form)
        self.surfaces = sorted(
            set(reg.lexicon) | set(reg.plural_to_singular) | set(reg.numbers)
            | set(reg.scales) | set(reg.fractions) | set(reg.fraction_plurals)
            | set(reg.multipliers) | set(reg.percents)
        )

        rule_lits: dict[str, set[str]] = defaultdict(set)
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
                    rule_lits[rule.id].update(token.lit_options)
                    if token.syntax and reg.notation:
                        table = reg.notation.requests if scope == "question" else reg.notation.declarations
                        productions = {p for group in table.values() for p in group
                                       if p.key == token.slot}
                        roles = {role for p in productions for role in reg.notation.category_roles(p)}
                        for p in productions:
                            for component in p.components(reg.notation):
                                forms = set()
                                if component["kind"] == "grammar" and not component["categories"]:
                                    marker = reg.notation.roles.get(component["token"])
                                    forms.update(marker.words if marker else component["token"].split("|"))
                                elif component["token"].endswith(":species"):
                                    forms.update(reg.chemical_formulas)
                                elif not component["categories"]:
                                    forms.update(f["surface"] for f in component["forms"]
                                                 if not f["case_sensitive"])
                                self.literals.update(forms)
                                rule_lits[rule.id].update(forms)
                        for slot, cat in sorted(roles):
                            use = CategoryUse(cat, slot, "syntax", self.position_source(rule, position),
                                              position)
                            self.uses[cat].setdefault(rule.id, []).append(use)
                            self.rule_categories[rule.id].add(cat)
                    dependencies = dict(position.categories)
                    if position.token.role:
                        dependencies["role"] = reg.grammatical_roles[position.token.role].categories
                    for field, values in dependencies.items():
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
        self.rule_literals = {rid: sorted(values) for rid, values in rule_lits.items()}
        self.catalogue = Catalogue(reg)
        self.rule_ids = sorted(self.rules)
        self.surfaces = sorted(set(self.surfaces) | self.literals)
        self.categories = sorted(
            set(reg.category_parents) | set(reg.category_parents.values())
            | set(reg.category_members) | set(self.uses)
            | {sense for entry in reg.lexicon.values() for sense in entry.senses}
        )
        self.relationships = self._relationships()
        children: dict[str, list[str]] = defaultdict(list)
        for child, parent in reg.category_parents.items():
            children[parent].append(child)
        self.category_children: dict[str, list[str]] = {
            parent: sorted(items) for parent, items in children.items()
        }
        included_by: dict[str, list[str]] = defaultdict(list)
        self.category_includes: dict[str, list[str]] = {}
        for union, items in reg.category_includes.items():
            unique = sorted(set(items))
            self.category_includes[union] = unique
            for item in unique:
                included_by[item].append(union)
        self.category_included_by: dict[str, list[str]] = {
            item: sorted(unions) for item, unions in included_by.items()
        }
        direct_members: dict[str, list[str]] = defaultdict(list)
        for category, word in project.source_index.category_members:
            direct_members[category].append(word)
        self.category_direct_members: dict[str, list[str]] = {
            cat: sorted(set(words)) for cat, words in direct_members.items()
        }
        all_members: dict[str, list[str]] = defaultdict(list)
        surface_cats = reg._surface_categories
        for word in sorted(self.forms_by_surface):
            for cat in surface_cats.get(word, ()):
                all_members[cat].append(word)
        self.category_members_all: dict[str, list[str]] = dict(all_members)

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
                        participants = [("preposition", frame.preposition_category)]
                        if frame.object_category is not None:
                            participants.append(("object", frame.object_category))
                        if frame.verb_category is not None:
                            participants.append(("verb", frame.verb_category))
                        elif frame.host_category is not None:
                            participants.append(("host", frame.host_category))
                        edge(
                            "adposition_role",
                            participants=participants,
                            source=index.adposition_roles.get(role),
                            role=role,
                        )

        for frame in reg.expenditure_classes:
            participants = [("purpose", "spending_purpose"), ("item", frame.item)]
            if frame.qualifier:
                participants.append(("qualifier", frame.qualifier))
            if frame.preserving_qualifier:
                participants.append(("preserving_qualifier", frame.preserving_qualifier))
            role = frame.purpose if not frame.basis else f"{frame.purpose} ({frame.basis})"
            if frame.effect == "exclude":
                role = f"exclude from {role}"
            edge("expenditure_class", participants=participants, role=role,
                 source=index.expenditure_classes.get(frame))

        for table in _COMPATIBILITY_TABLES:
            sources = getattr(index, table)
            for origin, targets in getattr(reg, table).items():
                for target in targets:
                    edge(table, participants=[("source", origin), ("target", target)],
                         source=sources.get((origin, target)))
        return edges

    @property
    def fingerprint(self) -> str:
        return self.project.registry.fingerprint

    def suggestions(self, query: str, mode: ExploreMode) -> list[str]:
        query = fold_form(query)
        if mode == "category":
            query = query.replace(" ", "_")
            values = self.categories
        elif mode == "rule":
            values = self.rule_ids
        else:
            values = self.surfaces
        matches = (value for value in values if query in value.casefold())
        return sorted(
            matches,
            key=lambda value: (value.casefold() != query, not value.casefold().startswith(query), value),
        )[:16]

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
        direct = list(self.category_direct_members.get(name, ()))
        members = list(self.category_members_all.get(name, ()))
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

    def rule(self, rule_id: str) -> dict:
        identifier = rule_id.strip()
        rule = self.rules.get(identifier)
        if rule is None:
            raise UnknownExplorationTarget("No rule with that id in the loaded project.")
        reg = self.project.registry
        index = self.project.source_index
        details = {}
        if identifier in self.catalogue.calculations or identifier in self.catalogue.declarations:
            from .calculations import ask_availability, premise_availability
            grammar = reg.notation
            if identifier in self.catalogue.calculations:
                availability = next(a for a in ask_availability(self.project) if a.id==identifier)
                key = self.catalogue.calculations[identifier]
                index_table = grammar.requests
            else:
                availability = next(a for a in premise_availability(self.project) if a.id == identifier)
                key = self.catalogue.declarations[identifier]
                index_table = grammar.declarations
            productions = dict.fromkeys(
                ("+ " if p.dependent else "") + " ".join(p.sequence)
                for group in index_table.values() for p in group if p.key == key
            )
            details = {"productions": list(productions), "availability": availability.to_json(),
                       "notation": list(grammar.audit(identifier))}
        positions = []
        for position in self.positions.get(identifier, ()):
            form_rule = self._rule_for_form(identifier, position.ask_form)
            row = {
                "label": _position_label(position),
                "scope": position.scope,
                "path": list(position.path),
                "slot": position.token.slot,
                "optional": position.optional,
                "type": position.token.type,
                "literals": list(position.token.lit_options),
                "categories": position.categories,
                "requirements": position.token.model_dump(
                    exclude_defaults=True, exclude={"slot", "cat", "type", "lit", "opt"},
                ),
                "source": _source(self.position_source(form_rule, position)),
            }
            if position.ask_form:
                row["ask_form"] = position.ask_form
            if position.unbound_guard:
                row["unbound_guard"] = position.unbound_guard.to_json()
            positions.append(row)
        conditions = []
        for pred in self._rule_json(identifier)["conditions"]:
            cats: list[str] = []
            for key in _PREDICATE_CATEGORIES.get(pred["name"], ()):
                for cat in _as_values(pred["arguments"].get(key)):
                    if cat not in cats:
                        cats.append(cat)
            conditions.append({**pred, "categories": cats})
        categories = []
        for cat in sorted(self.rule_categories.get(identifier, ())):
            uses = self.uses.get(cat, {}).get(identifier, ())
            categories.append({
                "category": cat,
                "root_sense": reg.root_sense(cat),
                "roles": sorted({use.role for use in uses}),
                "positions": [use.to_json() for use in uses],
                "direct_member_count": len(self.category_direct_members.get(cat, ())),
                "member_count": len(self.category_members_all.get(cat, ())),
                "rule_count": len(self.uses.get(cat, ())),
                "source": _source(index.categories.get(cat)),
            })
        return {
            "fingerprint": self.fingerprint,
            **self._rule_json(identifier),
            "alternate_forms": sorted(rule.alternate_forms) if isinstance(rule, AskRule) else [],
            "positions": positions,
            "conditions": conditions,
            "categories": categories,
            "literals": list(self.rule_literals.get(identifier, ())),
            **details,
        }

    @property
    def forms_by_surface(self):
        reg = self.project.registry
        return set(reg.lexicon) | set(reg.word_categories) | set(reg.plural_to_singular)

    def _collect_word_matches(
        self, query: str, *, include_forms: bool, kind: ExploreRuleKind,
        route: ExploreRoute = "all", reference_year: int | None = None,
    ):
        reg = self.project.registry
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
        raw_matches: list[tuple[str, list[dict]]] = []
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
            if hits:
                raw_matches.append((identifier, hits))
        return form, senses, words, memberships, raw_matches, counts

    def word(
        self, query: str, *, include_forms: bool, kind: ExploreRuleKind, offset: int, limit: int,
        route: ExploreRoute = "all", view: ExploreWordView = "all",
        reference_year: int | None = None,
    ) -> dict:
        reg = self.project.registry
        index = self.project.source_index
        form, senses, words, memberships, raw_matches, counts = self._collect_word_matches(
            query, include_forms=include_forms, kind=kind, route=route, reference_year=reference_year,
        )
        matches = []
        for identifier, hits in raw_matches:
            selected = hits if view == "all" else [hit for hit in hits if _EVIDENCE_VIEW[hit["evidence"]] == view]
            if selected:
                selected.sort(key=lambda hit: _hit_rank(hit, form))
                priority = _hit_rank(selected[0], form)[:3]
                matches.append((priority, identifier, selected))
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
                 "senses": {_unit_sense_key(unit): unit.features["lemma"] for unit in words[surface]},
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

    def graph(
        self,
        root_kind: ExploreMode,
        root_id: str,
        *,
        depth: int = 1,
        include_forms: bool = False,
        rule_kind: ExploreRuleKind = "all",
        word_view: ExploreWordView = "focused",
        route: ExploreRoute = "all",
        edge_families: list[str] | tuple[str, ...] | None = None,
        reference_year: int | None = None,
        max_nodes: int = 60,
        max_edges: int = 140,
        bucket_limit: int = 12,
        expand_bucket: str | None = None,
        offset: int = 0,
    ) -> dict:
        if depth not in (1, 2):
            raise ValueError("Graph depth must be 1 or 2.")
        if not (10 <= max_nodes <= 200):
            raise ValueError("max_nodes must be between 10 and 200.")
        if not (10 <= max_edges <= 400):
            raise ValueError("max_edges must be between 10 and 400.")
        if not (3 <= bucket_limit <= 50):
            raise ValueError("bucket_limit must be between 3 and 50.")
        if offset < 0:
            raise ValueError("offset must be non-negative.")
        if edge_families is None:
            families = set(DEFAULT_EDGE_FAMILIES)
        else:
            unknown = [family for family in edge_families if family not in ALL_EDGE_FAMILIES]
            if unknown:
                raise ValueError(f"Unknown edge family: {unknown[0]!r}.")
            families = set(edge_families)
        if root_kind == "word":
            if word_view == "broad":
                families.add("rule_broad")
            elif word_view == "conditions":
                families.add("rule_conditions")
        builder = _GraphBuilder(
            self,
            families=families,
            max_nodes=max_nodes,
            max_edges=max_edges,
            bucket_limit=bucket_limit,
        )
        if root_kind == "word":
            return builder.build_word(
                root_id,
                depth=depth,
                include_forms=include_forms,
                rule_kind=rule_kind,
                word_view=word_view,
                route=route,
                reference_year=reference_year,
                expand_bucket=expand_bucket,
                offset=offset,
            )
        if root_kind == "category":
            return builder.build_category(
                root_id,
                depth=depth,
                rule_kind=rule_kind,
                expand_bucket=expand_bucket,
                offset=offset,
            )
        if root_kind == "rule":
            return builder.build_rule(
                root_id,
                depth=depth,
                expand_bucket=expand_bucket,
                offset=offset,
            )
        raise ValueError(f"Unknown root_kind: {root_kind!r}.")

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
                    (p.attribute, p.noun, p.when_declared, p.routes)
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
        matching_subs = sorted({
            sub
            for unit in units
            if _member(unit, category, reg) and (sub := unit.sub_sense()) is not None
        })
        sub_arg = matching_subs[0] if len(matching_subs) == 1 else None
        path = reg.category_membership_path(form, category, sub_sense=sub_arg)
        if not path:
            path = next((candidate for unit in units
                         if _member(unit, category, reg)
                         and (candidate := reg.category_membership_path(
                             unit.features["lemma"], category, sub_sense=unit.sub_sense()
                         ))),
                        (form, category))
        qualified_refs = [
            ref for sub in matching_subs
            if (ref := index.qualified_category_members.get((category, form, sub))) is not None
        ]
        direct = qualified_refs[0] if qualified_refs else index.category_members.get((category, form))
        morphology = None
        if reg.root_sense(category) == "noun":
            lemma = reg.plural_to_singular.get(form)
            if lemma:
                morphology = index.morphology.get((lemma, "plural"))
        if morphology is None:
            morphology = index.morphology.get((form, "verb.lemma"))
        path_direct = (
            index.qualified_category_members.get((path[1], path[0], sub_arg))
            if sub_arg is not None
            else None
        ) or index.category_members.get((path[1], path[0]))
        refs = [direct, *qualified_refs, morphology, path_direct,
                index.lexicon.get(path[0]), *(index.categories.get(cat) for cat in path[1:])]
        result = {
            "category": category, "path": path, "direct": direct is not None,
            "sources": [ref.to_json() for ref in dict.fromkeys(ref for ref in refs if ref)],
        }
        if matching_subs:
            result["sub_senses"] = matching_subs
        return result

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
        if token.syntax:
            if form in self.rule_literals.get(rule.id, ()):
                yield {**base, "route": "literal", "evidence": "specific",
                       "membership": None, "lexical_senses": []}
            for cat, lemma in self.present_forms.get(form, {}).items():
                if cat in memberships:
                    continue
                verbs = sorted({_unit_sense_key(u) for u in units if u.sense() == "verb"})
                if not verbs:
                    continue
                for use in self.uses.get(cat, {}).get(rule.id, ()):
                    if use.position is position and use.label == "present":
                        membership = self._membership(lemma, cat, [])
                        membership.update(direct=False, inflected_from=lemma)
                        yield {**base, "route": "category", "slot": use.label,
                               "category": cat, "evidence": "specific", "membership": membership,
                               "lexical_senses": verbs}
            for cat in sorted(memberships.keys() & self.rule_categories.get(rule.id, set())):
                for use in self.uses[cat][rule.id]:
                    if use.position is position:
                        # A person category may cover several cases. Only
                        # advertise the pronoun forms licensed in this role.
                        reg = self.project.registry
                        if (use.label in ("subject", "possessive") and reg.root_sense(cat) == "pronoun"
                                and not any(r.kind == use.label and form in r.words
                                            for r in reg.notation.roles.values())):
                            continue
                        yield {**base, "route": "category", "slot": use.label,
                               "category": cat,
                               "evidence": "specific", "membership": memberships[cat],
                               "lexical_senses": sorted({_unit_sense_key(u) for u in units
                                                         if _member(u, cat, self.project.registry)})}
            return
        if token.lit is not None:
            condition = token.lookahead or (position.unbound_guard and position.unbound_guard.runtime)
            yield {**base, "route": "boundary" if token.lookahead else "literal",
                   "evidence": "condition" if condition else "specific",
                   "membership": None, "lexical_senses": []}
            return

        accepted = defaultdict(set)
        for unit in units:
            sense = unit.sense()
            sense_key = _unit_sense_key(unit)
            if token.span:
                if token.enumeration_cat and not _member(unit, token.enumeration_cat, self.project.registry):
                    continue
                if any(
                    sense == "verb" if cat == "verb" else _member(unit, cat, self.project.registry)
                    for cat in _as_values(token.span_blocks)
                ):
                    continue
                accepted[("span", token.enumeration_cat)].add(sense_key)
            elif _candidate_slot(unit, token, self.project.registry):
                gate = token.cat or (token.common_noun_cat if sense == "noun" else None)
                accepted[("category" if gate else "type", gate)].add(sense_key)

        if token.qualifier_cat and token.qualifier_cat in memberships:
            accepted[("qualifier", token.qualifier_cat)].update(
                _unit_sense_key(unit) for unit in units if _member(unit, token.qualifier_cat, self.project.registry)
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
            lemma = unit.features["lemma"]
            if name == "slot_not_category" and args["slot"] == slot:
                cat = args["cat"]
                if reg.unit_in_category(unit, cat):
                    return f"{slot} excludes members of {cat}."
            if name == "absent" and unit.sense() not in {"name", "pronoun"}:
                cat = args["cat"]
                if reg.unit_in_category(unit, cat):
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
            sense_key = _unit_sense_key(unit)
            if sense_key in senses:
                for pred in relevant:
                    if detail := blocker(unit, pred):
                        blocked[sense_key] = {**pred, "detail": detail, "status": "excluded"}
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
    if sense == "noun" and form in reg.shared_number_forms:
        return None  # agreement is conditional on the complete sentence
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


def _unit_sense_key(unit: Unit) -> str:
    base = unit.sense() or ""
    sub = unit.sub_sense()
    return f"{base}#{sub}" if base and sub else base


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
    allowed_bases = {s.partition("#")[0] for s in allowed} if allowed is not None else None
    if allowed_bases is not None:
        senses &= allowed_bases
    result = []
    for sense in sorted(senses - {"punct"}):
        entry = reg.lexicon.get(form) or reg.lexicon.get(lexical.get(sense, ""))
        base_features = {**unit.features, "senses": [sense],
                         "lemma": lexical.get(sense, unit.features.get("lemma") or form)}
        base_features.pop("sub_senses", None)
        base_features.pop("sub_sense", None)
        if sense == "noun" and form in reg.shared_number_forms:
            base_features["number"] = None
        elif sense == "noun" and form in reg.plural_to_singular:
            base_features["number"] = "plural"
        elif entry is not None:
            if sense == "verb":
                base_features.pop("number", None)
            if number := entry.number_for_sense(sense):
                base_features["number"] = number
        subs = [
            sub
            for sub in reg.word_sub_senses.get(form, ())
            if (d := reg.word_sub_sense_defs.get((form, sub))) is None or d.base_sense == sense
        ]
        if subs:
            for sub in subs:
                sense_key = f"{sense}#{sub}"
                if allowed is not None and sense not in allowed and sense_key not in allowed:
                    continue
                features = {**base_features, "sub_senses": [sub], "sub_sense": sub}
                result.append(Unit(unit.uid, unit.words, features))
        else:
            if allowed is not None and sense not in allowed:
                continue
            result.append(Unit(unit.uid, unit.words, base_features))
    # Lexical exploration enumerates possibilities. Only check_use on a
    # complete sentence can confirm either grammatical-number reading.
    if form in reg.shared_number_forms:
        return [Unit(u.uid, u.words, {**u.features, "number": number})
                for u in result for number in (
                    u.features["number_options"] if u.sense() == "noun"
                    and u.features.get("number_options")
                    and not reg.unit_in_category(u, "invariant_unit_label")
                    else (u.features.get("number"),)
                )]
    return result


def _member(unit: Unit, category: str, reg: Registry) -> bool:
    if unit.sense() != reg.root_sense(category):
        return False
    return reg.unit_in_category(unit, category)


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
    sense_key = _unit_sense_key(unit)
    if route in {"category", "type"} and senses:
        active_subs = unit.sub_senses()
        sense_matches = (
            sense in senses
            or sense_key in senses
            or any(f"{sense}#{sub}" in senses for sub in active_subs)
            or (not active_subs and any(s.partition("#")[0] == sense for s in senses))
        )
        if not sense_matches:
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
        if matched_position.token.syntax:
            # A complete typed match also contains payloads and formal symbols.
            # Only the actual lexical component may confirm a vocabulary hit.
            for unit in units:
                part = unit.features.get("notation_component")
                if not part or _written_unit(unit) != form:
                    continue
                kind = part.split(":")[-1]
                role = reg.notation.roles.get(part)
                categories = (role.categories if role else (kind[1:],) if kind.startswith(("@", "~"))
                              else reg.notation.term_categories.get(kind, ()))
                if route == "category" and any(
                    reg.word_in_category(form, cat)
                    or reg.word_in_category(reg.plural_to_singular.get(form, form), cat)
                    or (role and role.kind == "present" and form in role.words)
                    for cat in categories
                ):
                    return [unit.written]
                if route == "literal" and (
                    not role and ":" not in part and not part.startswith(("@", "~"))
                    or kind == "species" or kind in reg.notation.terms
                ):
                    return [unit.written]
            return []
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
                if position.token.syntax or ask.question_form == rule.question_form:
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
                    if position.token.syntax or isinstance(family, AskRule) and family.alternate_forms:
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


def _classify_category_use(use: CategoryUse) -> tuple[str, str, str]:
    """Return (edge_kind, edge_family, short_label) for one CategoryUse."""
    if use.position is not None:
        token = use.position.token
        label = token.slot or use.role
        if (use.position.unbound_guard and use.position.unbound_guard.runtime) or use.role in {
            "span_blocks", "blocks_skipped",
        }:
            return "rule_excluded", "rule_conditions", label
        if token.lookahead:
            return "rule_condition", "rule_conditions", label
        return "rule_slot", "rule_focused", label
    pred_name = use.label.split(" · ", 1)[0]
    if pred_name in _EXCLUSION_PREDICATES:
        return "rule_excluded", "rule_conditions", pred_name
    return "rule_condition", "rule_conditions", pred_name


def _classify_word_hit(hit: dict) -> tuple[str, str, str]:
    """Return (edge_kind, edge_family, short_label) for one word position hit."""
    evidence = hit["evidence"]
    route = hit["route"]
    if evidence == "condition":
        constraints = hit.get("constraints") or ()
        guard = hit.get("unbound_guard")
        pred_name = (hit.get("label") or "").split(" · ", 1)[0]
        is_excluded = (
            any(c.get("status") == "excluded" for c in constraints)
            or bool(guard and guard.get("runtime"))
            or (route == "condition" and pred_name in _EXCLUSION_PREDICATES)
        )
        label = (
            constraints[0]["name"] if constraints
            else (hit.get("slot") or pred_name or "condition")
        )
        return ("rule_excluded" if is_excluded else "rule_condition"), "rule_conditions", label
    if evidence == "broad":
        return "rule_broad", "rule_broad", hit.get("slot") or route
    if route in {"literal", "boundary"}:
        return "rule_literal", "rule_focused", "lookahead" if route == "boundary" else "lit"
    return "rule_slot", "rule_focused", hit.get("slot") or route


def _merge_label(existing: str, addition: str) -> str:
    if not addition:
        return existing
    if not existing:
        return addition
    parts = [part.strip() for part in existing.split(", ") if part.strip()]
    if addition in parts:
        return existing
    if len(parts) >= 3:
        if parts[-1].startswith("+"):
            count = int(parts[-1][1:]) + 1
            parts[-1] = f"+{count}"
        else:
            parts.append("+1")
        return ", ".join(parts)
    parts.append(addition)
    return ", ".join(parts)


def _merge_sources(existing: list[dict], additions: list[dict]) -> list[dict]:
    seen = {(src.get("file"), src.get("line"), src.get("label")) for src in existing if isinstance(src, dict)}
    for src in additions:
        if not isinstance(src, dict):
            continue
        key = (src.get("file"), src.get("line"), src.get("label"))
        if key not in seen:
            seen.add(key)
            existing.append(src)
    return existing


class _GraphBuilder:
    """Bounded, deterministic node-link subgraph projector over ExploreIndex."""

    def __init__(
        self,
        index: ExploreIndex,
        *,
        families: set[str],
        max_nodes: int,
        max_edges: int,
        bucket_limit: int,
    ):
        self.index = index
        self.reg = index.project.registry
        self.sources = index.project.source_index
        self.families = families
        self.max_nodes = max_nodes
        self.max_edges = max_edges
        self.bucket_limit = bucket_limit
        self.nodes: dict[str, dict] = {}
        self.edges: dict[tuple[str, str, str], dict] = {}
        self.overflows: list[dict] = []
        self.truncated = False

    def _add_node(self, node: dict) -> bool:
        node_id = node["id"]
        if node_id in self.nodes:
            if node.get("is_root"):
                self.nodes[node_id]["is_root"] = True
            return True
        if len(self.nodes) >= self.max_nodes:
            self.truncated = True
            return False
        self.nodes[node_id] = node
        return True

    def add_word(
        self,
        surface: str,
        *,
        layer: int,
        is_root: bool = False,
        senses: dict[str, str] | None = None,
        direct_categories: int | None = None,
        total_categories: int | None = None,
        known: bool | None = None,
    ) -> str | None:
        form = fold_form(surface)
        node_id = f"word:{form}"
        if node_id in self.nodes:
            if is_root:
                self.nodes[node_id]["is_root"] = True
            return node_id
        reg = self.reg
        if senses is None:
            senses = _lexical_senses(form, reg)
        singular = reg.plural_to_singular.get(form, "")
        source = _source(self.sources.lexicon.get(form) or self.sources.lexicon.get(singular))
        if known is None:
            known = bool(senses or form in self.index.literals or form in reg._surface_categories)
        meta: dict = {
            "senses": senses,
            "known": known,
            "is_literal": form in self.index.literals,
        }
        if direct_categories is not None:
            meta["direct_categories"] = direct_categories
        if total_categories is not None:
            meta["total_categories"] = total_categories
        added = self._add_node({
            "id": node_id,
            "kind": "word",
            "key": form,
            "label": form,
            "layer": layer,
            "is_root": is_root,
            "expandable": True,
            "meta": meta,
            "source": source,
        })
        return node_id if added else None

    def add_category(self, category: str, *, layer: int, is_root: bool = False) -> str | None:
        node_id = f"cat:{category}"
        if node_id in self.nodes:
            if is_root:
                self.nodes[node_id]["is_root"] = True
            return node_id
        added = self._add_node({
            "id": node_id,
            "kind": "category",
            "key": category,
            "label": category,
            "layer": layer,
            "is_root": is_root,
            "expandable": True,
            "meta": {
                "root_sense": self.reg.root_sense(category),
                "direct_members": len(self.index.category_direct_members.get(category, ())),
                "all_members": len(self.index.category_members_all.get(category, ())),
                "rule_count": len(self.index.uses.get(category, ())),
                "child_count": len(self.index.category_children.get(category, ())),
            },
            "source": _source(self.sources.categories.get(category)),
        })
        return node_id if added else None

    def add_rule(self, rule_id: str, *, layer: int, is_root: bool = False) -> str | None:
        node_id = f"rule:{rule_id}"
        if node_id in self.nodes:
            if is_root:
                self.nodes[node_id]["is_root"] = True
            return node_id
        rule = self.index.rules[rule_id]
        pack, _, slug = rule_id.partition("/")
        added = self._add_node({
            "id": node_id,
            "kind": "rule",
            "key": rule_id,
            "label": slug or rule_id,
            "layer": layer,
            "is_root": is_root,
            "expandable": True,
            "meta": {
                "rule_kind": "ask" if isinstance(rule, AskRule) else "pattern",
                "generation": getattr(rule, "generation", None) if isinstance(rule, PatternRule) else None,
                "pack": pack if slug else "",
                "slug": slug or rule_id,
                "description": getattr(rule, "description", None),
                "category_count": len(self.index.rule_categories.get(rule_id, ())),
            },
            "source": _source(self.index.rule_source(rule)),
        })
        return node_id if added else None

    def add_frame(
        self,
        frame_kind: str,
        role: str | None,
        participants: list[tuple[str, str]],
        source: dict | None,
        *,
        layer: int,
    ) -> str | None:
        sig = "|".join(f"{r}={c}" for r, c in participants)
        node_id = f"frame:{frame_kind}:{role or ''}:{sig}"
        if node_id in self.nodes:
            return node_id
        label = role or _COMPATIBILITY_SHORT_LABELS.get(frame_kind, frame_kind.replace("_", " "))
        added = self._add_node({
            "id": node_id,
            "kind": "frame",
            "key": f"{frame_kind}:{role or sig}",
            "label": label,
            "layer": layer,
            "is_root": False,
            "expandable": False,
            "meta": {
                "frame_kind": frame_kind,
                "role": role,
                "participants": [{"role": r, "category": c} for r, c in participants],
            },
            "source": source,
        })
        return node_id if added else None

    def add_edge(
        self,
        source_id: str,
        target_id: str,
        *,
        kind: str,
        family: str,
        directed: bool,
        label: str,
        sources: list[dict] | None = None,
        evidence: str | None = None,
        positions: list[dict] | None = None,
        meta: dict | None = None,
    ) -> bool:
        if family not in self.families:
            return False
        if source_id not in self.nodes or target_id not in self.nodes:
            return False
        if not directed and source_id > target_id:
            source_id, target_id = target_id, source_id
        key = (source_id, target_id, kind)
        clean_sources = [src for src in (sources or []) if isinstance(src, dict)]
        if key in self.edges:
            row = self.edges[key]
            row["label"] = _merge_label(row["label"], label)
            _merge_sources(row["sources"], clean_sources)
            if positions:
                row.setdefault("positions", []).extend(positions)
            if evidence and (
                row.get("evidence") is None
                or _EVIDENCE_ORDER.get(evidence, 9) < _EVIDENCE_ORDER.get(row["evidence"], 9)
            ):
                row["evidence"] = evidence
            if meta:
                row.setdefault("meta", {}).update(meta)
            return True
        if len(self.edges) >= self.max_edges:
            self.truncated = True
            return False
        edge_row: dict = {
            "id": f"e:{source_id}->{target_id}:{kind}",
            "source_id": source_id,
            "target_id": target_id,
            "kind": kind,
            "family": family,
            "directed": directed,
            "label": label,
            "sources": clean_sources,
        }
        if evidence is not None:
            edge_row["evidence"] = evidence
        if positions:
            edge_row["positions"] = list(positions)
        if meta:
            edge_row["meta"] = dict(meta)
        self.edges[key] = edge_row
        return True

    def add_overflow(
        self,
        owner_id: str,
        bucket: str,
        label: str,
        remaining: int,
        next_offset: int,
        layer: int,
        *,
        target_kind: str,
    ) -> None:
        if remaining <= 0 or owner_id not in self.nodes:
            return
        self.truncated = True
        self.overflows.append({
            "id": f"overflow:{owner_id}:{bucket}",
            "owner_id": owner_id,
            "bucket": bucket,
            "label": label,
            "remaining": remaining,
            "next_offset": next_offset,
            "layer": layer,
            "target_kind": target_kind,
        })

    def _add_relationship(
        self,
        rel: dict,
        *,
        existing_only: bool = False,
        default_layer: int = 2,
    ) -> bool:
        kind = rel["kind"]
        participants = rel["participants"]
        source = [rel["source"]] if rel.get("source") else []
        role = rel.get("role")

        if kind == "parent":
            family = "taxonomy"
            if family not in self.families:
                return False
            child, parent = participants[0][1], participants[1][1]
            c_id, p_id = f"cat:{child}", f"cat:{parent}"
            if existing_only and (c_id not in self.nodes or p_id not in self.nodes):
                return False
            if self.add_category(child, layer=default_layer) is None:
                return False
            if self.add_category(parent, layer=default_layer + 1) is None:
                return False
            return self.add_edge(c_id, p_id, kind="parent", family=family, directed=True,
                                 label="parent", sources=source)

        if kind == "includes":
            family = "taxonomy"
            if family not in self.families:
                return False
            union, included = participants[0][1], participants[1][1]
            inc_id, u_id = f"cat:{included}", f"cat:{union}"
            if existing_only and (inc_id not in self.nodes or u_id not in self.nodes):
                return False
            if self.add_category(included, layer=max(1, default_layer - 1)) is None:
                return False
            if self.add_category(union, layer=default_layer) is None:
                return False
            return self.add_edge(
                inc_id, u_id, kind="includes", family=family, directed=True,
                label="included in", sources=source,
                meta={"union": union, "included": included},
            )

        if kind == "selectional_role":
            family = "semantic_roles"
            if family not in self.families:
                return False
            verb, target = participants[0][1], participants[1][1]
            v_id, t_id = f"cat:{verb}", f"cat:{target}"
            if existing_only and (v_id not in self.nodes or t_id not in self.nodes):
                return False
            if self.add_category(verb, layer=default_layer) is None:
                return False
            if self.add_category(target, layer=default_layer + 1) is None:
                return False
            return self.add_edge(
                v_id, t_id, kind="selectional_role", family=family, directed=True,
                label=role or "role", sources=source, meta={"role": role},
            )

        if kind in {"disjoint", "antonym"}:
            family = "contrast"
            if family not in self.families:
                return False
            a, b = participants[0][1], participants[1][1]
            a_id, b_id = f"cat:{a}", f"cat:{b}"
            if existing_only and (a_id not in self.nodes or b_id not in self.nodes):
                return False
            if self.add_category(a, layer=default_layer) is None:
                return False
            if self.add_category(b, layer=default_layer) is None:
                return False
            return self.add_edge(
                a_id, b_id, kind=kind, family=family, directed=False,
                label=kind, sources=source,
            )

        if kind == "adposition_role":
            family = "semantic_roles"
            if family not in self.families:
                return False
            cat_ids = [f"cat:{cat}" for _, cat in participants]
            if existing_only and any(cid not in self.nodes for cid in cat_ids):
                return False
            for _, cat in participants:
                if self.add_category(cat, layer=default_layer) is None:
                    return False
            frame_id = self.add_frame(kind, role, participants, rel.get("source"), layer=default_layer)
            if frame_id is None:
                return False
            added_any = False
            for part_role, cat in participants:
                added_any |= self.add_edge(
                    f"cat:{cat}", frame_id, kind=kind, family=family, directed=False,
                    label=part_role, sources=source, meta={"role": role, "participant": part_role},
                )
            return added_any

        if kind in _COMPATIBILITY_TABLES:
            family = "compatibility"
            if family not in self.families:
                return False
            origin, target = participants[0][1], participants[1][1]
            o_id, t_id = f"cat:{origin}", f"cat:{target}"
            if existing_only and (o_id not in self.nodes or t_id not in self.nodes):
                return False
            if self.add_category(origin, layer=default_layer) is None:
                return False
            if self.add_category(target, layer=default_layer + 1) is None:
                return False
            return self.add_edge(
                o_id, t_id, kind=kind, family=family, directed=True,
                label=_COMPATIBILITY_SHORT_LABELS.get(kind, kind), sources=source,
                meta={"table": kind},
            )
        return False

    def _add_intra_category_relationships(self) -> None:
        visible_cats = sorted(
            node["key"] for node in self.nodes.values() if node["kind"] == "category"
        )
        seen: set[tuple] = set()
        for cat in visible_cats:
            for rel in self.index.relationships.get(cat, ()):
                key = (rel["kind"], tuple(rel["participants"]), rel.get("role"))
                if key in seen:
                    continue
                seen.add(key)
                self._add_relationship(rel, existing_only=True, default_layer=2)

    def _add_membership_path(self, word_id: str, membership: dict) -> str | None:
        path = tuple(membership.get("path") or ())
        target_cat = membership["category"]
        if len(path) < 2:
            return None
        sources = membership.get("sources") or []
        subs = membership.get("sub_senses") or []
        sub_suffix = f" ({', '.join(f'#{s}' for s in subs)})" if subs else ""
        if "taxonomy" not in self.families or len(path) == 2:
            cat_id = self.add_category(target_cat, layer=1)
            if cat_id is None:
                return None
            if "membership" in self.families:
                kind = "direct_member" if membership.get("direct") or len(path) == 2 else "inherited_member"
                base_label = "member" if kind == "direct_member" else "via path"
                meta = {"path": list(path)}
                if subs:
                    meta["sub_senses"] = list(subs)
                self.add_edge(
                    word_id, cat_id, kind=kind, family="membership", directed=True,
                    label=f"{base_label}{sub_suffix}",
                    sources=sources, meta=meta,
                )
            return cat_id

        cats = list(path[1:])
        needed = sum(1 for cat in cats if f"cat:{cat}" not in self.nodes)
        if len(self.nodes) + needed > self.max_nodes:
            # Fallback so the rule edge never hangs unattached when budget is tight.
            cat_id = self.add_category(target_cat, layer=1)
            if cat_id is not None and "membership" in self.families:
                meta = {"path": list(path)}
                if subs:
                    meta["sub_senses"] = list(subs)
                self.add_edge(
                    word_id, cat_id, kind="inherited_member", family="membership",
                    directed=True, label=f"via path{sub_suffix}", sources=sources,
                    meta=meta,
                )
            return cat_id

        first_id = self.add_category(cats[0], layer=1)
        if first_id is None:
            return None
        if "membership" in self.families:
            direct_src = (
                self.sources.qualified_category_members.get((cats[0], path[0], subs[0]))
                if len(subs) == 1
                else None
            ) or self.sources.category_members.get((cats[0], path[0]))
            meta = {"path": [path[0], cats[0]]}
            if subs:
                meta["sub_senses"] = list(subs)
            self.add_edge(
                word_id, first_id, kind="direct_member", family="membership",
                directed=True, label=f"member{sub_suffix}",
                sources=[_source(direct_src)] if direct_src else sources[:2],
                meta=meta,
            )
        prev_id = first_id
        for depth_idx, (child_cat, next_cat) in enumerate(zip(cats, cats[1:]), start=2):
            next_id = self.add_category(next_cat, layer=min(depth_idx, 4))
            if next_id is None:
                return prev_id
            if self.reg.category_parents.get(child_cat) == next_cat:
                src = _source(self.sources.categories.get(child_cat))
                self.add_edge(
                    prev_id, next_id, kind="parent", family="taxonomy",
                    directed=True, label="parent",
                    sources=[src] if src else [],
                )
            else:
                src = _source(self.sources.categories.get(next_cat))
                self.add_edge(
                    prev_id, next_id, kind="includes", family="taxonomy",
                    directed=True, label="included in",
                    sources=[src] if src else [],
                    meta={"union": next_cat, "included": child_cat},
                )
            prev_id = next_id
        return prev_id

    def _finalize(
        self,
        root_id: str,
        root_kind: str,
        root_key: str,
        layout_hint: str,
        extra_summary: dict | None = None,
    ) -> dict:
        nodes = sorted(
            self.nodes.values(),
            key=lambda n: (n["layer"], not n.get("is_root", False), n["kind"], n["id"]),
        )
        edges = sorted(
            self.edges.values(),
            key=lambda e: (e["family"], e["kind"], e["source_id"], e["target_id"]),
        )
        summary = {
            "total_nodes": len(nodes),
            "total_edges": len(edges),
            "overflow_count": len(self.overflows),
            "truncated": self.truncated,
            "active_families": sorted(self.families),
        }
        if extra_summary:
            summary.update(extra_summary)
        return {
            "fingerprint": self.index.fingerprint,
            "root": {"id": root_id, "kind": root_kind, "key": root_key},
            "layout_hint": layout_hint,
            "summary": summary,
            "nodes": nodes,
            "edges": edges,
            "overflows": self.overflows,
        }

    def _assign_word_layers(self) -> None:
        cat_ids = [nid for nid, node in self.nodes.items() if node["kind"] == "category"]
        adj: dict[str, list[str]] = defaultdict(list)
        indeg: dict[str, int] = {cid: 0 for cid in cat_ids}
        for edge in self.edges.values():
            if edge["kind"] in {"parent", "includes"} and edge["source_id"] in indeg and edge["target_id"] in indeg:
                adj[edge["source_id"]].append(edge["target_id"])
                indeg[edge["target_id"]] += 1
        layer: dict[str, int] = {cid: 1 for cid in cat_ids}
        queue = sorted(cid for cid, deg in indeg.items() if deg == 0)
        visited = 0
        while queue:
            curr = queue.pop(0)
            visited += 1
            for nxt in adj[curr]:
                layer[nxt] = max(layer[nxt], min(layer[curr] + 1, 4))
                indeg[nxt] -= 1
                if indeg[nxt] == 0:
                    queue.append(nxt)
        max_cat_layer = max(layer.values(), default=1)
        for cid, col in layer.items():
            self.nodes[cid]["layer"] = col
        for node in self.nodes.values():
            if node["kind"] == "frame":
                node["layer"] = min(max_cat_layer, 2)
            elif node["kind"] == "rule":
                node["layer"] = max_cat_layer + 1
        for ov in self.overflows:
            if ov["target_kind"] == "rule":
                ov["layer"] = max_cat_layer + 1
            elif ov["target_kind"] == "category":
                ov["layer"] = 1

    def build_word(
        self,
        query: str,
        *,
        depth: int,
        include_forms: bool,
        rule_kind: ExploreRuleKind,
        word_view: ExploreWordView,
        route: ExploreRoute,
        reference_year: int | None,
        expand_bucket: str | None,
        offset: int,
    ) -> dict:
        form, senses, words, memberships, raw_matches, counts = self.index._collect_word_matches(
            query, include_forms=include_forms, kind=rule_kind, route=route, reference_year=reference_year,
        )
        root_mems = memberships.get(form, {})
        direct_cats = sorted(cat for cat, info in root_mems.items() if info.get("direct"))
        root_id = self.add_word(
            form,
            layer=0,
            is_root=True,
            senses={_unit_sense_key(unit): unit.features["lemma"] for unit in words.get(form, ())},
            direct_categories=len(direct_cats),
            total_categories=len(root_mems),
            known=bool(senses or words.get(form) or form in self.index.literals),
        )
        assert root_id is not None

        for surface in words:
            if surface == form:
                continue
            surf_mems = memberships.get(surface, {})
            surf_direct = sum(1 for info in surf_mems.values() if info.get("direct"))
            self.add_word(
                surface,
                layer=0,
                senses={_unit_sense_key(unit): unit.features["lemma"] for unit in words[surface]},
                direct_categories=surf_direct,
                total_categories=len(surf_mems),
            )

        def rank_bucket(view_name: str) -> list[tuple[tuple, str, list[dict]]]:
            rows = []
            for identifier, hits in raw_matches:
                selected = [hit for hit in hits if _EVIDENCE_VIEW[hit["evidence"]] == view_name]
                if selected:
                    selected.sort(key=lambda hit: _hit_rank(hit, form))
                    rows.append((_hit_rank(selected[0], form)[:3], identifier, selected))
            rows.sort(key=lambda item: (item[0], item[1]))
            return rows

        focused_list = rank_bucket("focused")
        condition_list = rank_bucket("conditions")
        broad_list = rank_bucket("broad")

        def attach_rule_hits(rows: list[tuple[tuple, str, list[dict]]]) -> None:
            for _, identifier, hits in rows:
                rule_node_id = self.add_rule(identifier, layer=3)
                if rule_node_id is None:
                    break
                for hit in hits:
                    edge_kind, edge_family, edge_label = _classify_word_hit(hit)
                    if edge_family not in self.families:
                        continue
                    w_id = f"word:{hit['form']}"
                    if w_id not in self.nodes:
                        w_id = root_id
                    pos_payload = {
                        key: hit[key]
                        for key in (
                            "label", "form", "spelling", "slot", "scope", "path",
                            "route", "evidence", "lexical_senses", "optional",
                            "ask_form", "constraints", "confirmation",
                            "unbound_guard", "source", "category", "role",
                        )
                        if key in hit and hit[key] is not None
                    }
                    if "path" in pos_payload and isinstance(pos_payload["path"], tuple):
                        pos_payload["path"] = list(pos_payload["path"])
                    hit_sources = [hit["source"]] if hit.get("source") else []
                    membership = hit.get("membership")
                    if membership and hit["route"] not in {"literal", "boundary"}:
                        cat_id = self._add_membership_path(w_id, membership)
                        if cat_id is not None:
                            self.add_edge(
                                cat_id, rule_node_id, kind=edge_kind, family=edge_family,
                                directed=True, label=edge_label, sources=hit_sources,
                                evidence=hit["evidence"], positions=[pos_payload],
                            )
                            continue
                    self.add_edge(
                        w_id, rule_node_id, kind=edge_kind, family=edge_family,
                        directed=True, label=edge_label, sources=hit_sources,
                        evidence=hit["evidence"], positions=[pos_payload],
                    )

        if expand_bucket == "focused_rules":
            sliced = focused_list[offset:offset + self.bucket_limit]
            attach_rule_hits(sliced)
            rem = len(focused_list) - (offset + len(sliced))
            if rem > 0:
                self.add_overflow(
                    root_id, "focused_rules", f"+{rem} focused rules",
                    rem, offset + len(sliced), 3, target_kind="rule",
                )
        elif expand_bucket == "condition_rules":
            sliced = condition_list[offset:offset + self.bucket_limit]
            attach_rule_hits(sliced)
            rem = len(condition_list) - (offset + len(sliced))
            if rem > 0:
                self.add_overflow(
                    root_id, "condition_rules", f"+{rem} condition rules",
                    rem, offset + len(sliced), 3, target_kind="rule",
                )
        elif expand_bucket == "broad_rules":
            self.families.add("rule_broad")
            sliced = broad_list[offset:offset + self.bucket_limit]
            attach_rule_hits(sliced)
            rem = len(broad_list) - (offset + len(sliced))
            if rem > 0:
                self.add_overflow(
                    root_id, "broad_rules", f"+{rem} broad rules",
                    rem, offset + len(sliced), 3, target_kind="rule",
                )
        elif expand_bucket == "more_categories":
            extra_cats = sorted(
                (c for c in root_mems if not root_mems[c].get("direct")),
                key=lambda c: (-len(self.index.uses.get(c, ())), c),
            )
            sliced_cats = extra_cats[offset:offset + self.bucket_limit]
            for cat in sliced_cats:
                self._add_membership_path(root_id, root_mems[cat])
            rem = len(extra_cats) - (offset + len(sliced_cats))
            if rem > 0:
                self.add_overflow(
                    root_id, "more_categories", f"+{rem} categories",
                    rem, offset + len(sliced_cats), 1, target_kind="category",
                )
        else:
            # Attach direct categories first so a word's primary lexical classification is always visible.
            for cat in direct_cats[:self.bucket_limit]:
                self._add_membership_path(root_id, root_mems[cat])

            if "rule_focused" in self.families and word_view in {"focused", "all"}:
                f_slice = focused_list[:self.bucket_limit]
                attach_rule_hits(f_slice)
                f_rem = len(focused_list) - len(f_slice)
                if f_rem > 0:
                    self.add_overflow(
                        root_id, "focused_rules", f"+{f_rem} focused rules",
                        f_rem, len(f_slice), 3, target_kind="rule",
                    )

            if "rule_conditions" in self.families and word_view in {"focused", "conditions", "all"}:
                c_limit = max(4, self.bucket_limit // 2) if word_view == "focused" else self.bucket_limit
                c_slice = condition_list[:c_limit]
                attach_rule_hits(c_slice)
                c_rem = len(condition_list) - len(c_slice)
                if c_rem > 0:
                    self.add_overflow(
                        root_id, "condition_rules", f"+{c_rem} condition rules",
                        c_rem, len(c_slice), 3, target_kind="rule",
                    )

            if "rule_broad" in self.families and word_view in {"focused", "broad", "all"}:
                b_slice = broad_list[:self.bucket_limit]
                attach_rule_hits(b_slice)
                b_rem = len(broad_list) - len(b_slice)
                if b_rem > 0:
                    self.add_overflow(
                        root_id, "broad_rules", f"+{b_rem} broad rules",
                        b_rem, len(b_slice), 3, target_kind="rule",
                    )
            elif broad_list and word_view in {"focused", "all"}:
                self.add_overflow(
                    root_id, "broad_rules", f"+{len(broad_list)} broad rules",
                    len(broad_list), 0, 3, target_kind="rule",
                )

            shown_cats = {n["key"] for n in self.nodes.values() if n["kind"] == "category"}
            unshown_cats = [cat for cat in root_mems if cat not in shown_cats]
            if unshown_cats:
                self.add_overflow(
                    root_id, "more_categories", f"+{len(unshown_cats)} categories",
                    len(unshown_cats), 0, 1, target_kind="category",
                )

        self._add_intra_category_relationships()
        if depth == 2:
            seed_cats = sorted(
                cat for cat in direct_cats[:self.bucket_limit] if f"cat:{cat}" in self.nodes
            )
            added_partners = 0
            for cat in seed_cats:
                for rel in self.index.relationships.get(cat, ()):
                    if added_partners >= self.bucket_limit:
                        break
                    if self._add_relationship(rel, existing_only=False, default_layer=2):
                        added_partners += 1
        self._assign_word_layers()
        return self._finalize(
            root_id, "word", form, "tripartite_word",
            extra_summary={
                "word_counts": counts,
                "known": bool(senses or words.get(form) or form in self.index.literals),
                "forms": list(words),
            },
        )

    def build_category(
        self,
        name: str,
        *,
        depth: int,
        rule_kind: ExploreRuleKind,
        expand_bucket: str | None,
        offset: int,
    ) -> dict:
        cat = fold_form(name).replace(" ", "_")
        if cat not in self.index.categories:
            raise UnknownExplorationTarget("No category with that name in the loaded project.")
        root_id = self.add_category(cat, layer=2, is_root=True)
        assert root_id is not None

        direct_members = self.index.category_direct_members.get(cat, [])
        all_members_count = len(self.index.category_members_all.get(cat, ()))
        children = self.index.category_children.get(cat, [])
        included = self.index.category_includes.get(cat, [])
        ancestry = self.reg.cat_ancestors(cat)[1:]
        included_by = self.index.category_included_by.get(cat, [])
        rels = self.index.relationships.get(cat, [])

        direct_rules = self.index.uses.get(cat, {})
        rule_items: list[tuple[int, str, list[CategoryUse]]] = []
        for identifier, uses in direct_rules.items():
            rule_obj = self.index.rules[identifier]
            r_kind = "ask" if isinstance(rule_obj, AskRule) else "pattern"
            if rule_kind != "all" and rule_kind != r_kind:
                continue
            matching_uses = [u for u in uses if _classify_category_use(u)[1] in self.families]
            if not matching_uses:
                continue
            has_slot = any(_classify_category_use(u)[0] == "rule_slot" for u in matching_uses)
            rule_items.append((0 if has_slot else 1, identifier, matching_uses))
        rule_items.sort(key=lambda item: (item[0], item[1]))

        co_uses: dict[str, int] = defaultdict(int)
        for identifier in direct_rules:
            for other in self.index.rule_categories[identifier] - {cat}:
                co_uses[other] += 1
        co_use_rows = sorted(co_uses.items(), key=lambda item: (-item[1], item[0]))

        def add_members_slice(start: int) -> None:
            if "membership" not in self.families:
                return
            sliced = direct_members[start:start + self.bucket_limit]
            for word in sliced:
                w_id = self.add_word(word, layer=0)
                if w_id is None:
                    break
                qual_subs = sorted(
                    sub for (c, w, sub) in self.sources.qualified_category_members
                    if c == cat and w == word
                )
                src = _source(
                    self.sources.qualified_category_members.get((cat, word, qual_subs[0]))
                    if qual_subs
                    else self.sources.category_members.get((cat, word))
                )
                label = (
                    f"member ({', '.join(f'#{s}' for s in qual_subs)})"
                    if qual_subs
                    else "member"
                )
                self.add_edge(
                    w_id, root_id, kind="direct_member", family="membership",
                    directed=True, label=label, sources=[src] if src else [],
                    meta={"sub_senses": qual_subs} if qual_subs else None,
                )
            rem_direct = len(direct_members) - (start + len(sliced))
            if rem_direct > 0:
                self.add_overflow(
                    root_id, "members", f"+{rem_direct} direct members",
                    rem_direct, start + len(sliced), 0, target_kind="word",
                )
            elif start == 0 and not direct_members and all_members_count > 0:
                self.add_overflow(
                    root_id, "inherited_members", f"{all_members_count} inherited members",
                    all_members_count, 0, 0, target_kind="word",
                )

        def add_children_slice(start: int) -> None:
            if "taxonomy" not in self.families:
                return
            combined = [("includes", c) for c in included] + [("parent", c) for c in children]
            sliced = combined[start:start + self.bucket_limit]
            for rel_kind, sub in sliced:
                sub_id = self.add_category(sub, layer=1)
                if sub_id is None:
                    break
                if rel_kind == "parent":
                    src = _source(self.sources.categories.get(sub))
                    self.add_edge(
                        sub_id, root_id, kind="parent", family="taxonomy",
                        directed=True, label="parent", sources=[src] if src else [],
                    )
                else:
                    src = _source(self.sources.categories.get(cat))
                    self.add_edge(
                        sub_id, root_id, kind="includes", family="taxonomy",
                        directed=True, label="included in", sources=[src] if src else [],
                        meta={"union": cat, "included": sub},
                    )
            rem = len(combined) - (start + len(sliced))
            if rem > 0:
                self.add_overflow(
                    root_id, "children", f"+{rem} subcategories",
                    rem, start + len(sliced), 1, target_kind="category",
                )

        def add_rules_slice(start: int) -> None:
            sliced = rule_items[start:start + self.bucket_limit]
            for _, identifier, uses in sliced:
                r_id = self.add_rule(identifier, layer=4)
                if r_id is None:
                    break
                for use in uses:
                    e_kind, e_family, e_label = _classify_category_use(use)
                    self.add_edge(
                        root_id, r_id, kind=e_kind, family=e_family,
                        directed=True, label=e_label,
                        sources=[_source(use.source)] if use.source else [],
                        positions=[use.to_json()],
                    )
            rem = len(rule_items) - (start + len(sliced))
            if rem > 0:
                self.add_overflow(
                    root_id, "rules", f"+{rem} rules",
                    rem, start + len(sliced), 4, target_kind="rule",
                )

        def add_co_uses_slice(start: int) -> None:
            if "co_use" not in self.families:
                return
            sliced = co_use_rows[start:start + self.bucket_limit]
            for other, count in sliced:
                o_id = self.add_category(other, layer=2)
                if o_id is None:
                    break
                self.add_edge(
                    root_id, o_id, kind="co_use", family="co_use",
                    directed=False, label=f"{count} shared",
                    meta={"shared_rules": count},
                )
            rem = len(co_use_rows) - (start + len(sliced))
            if rem > 0:
                self.add_overflow(
                    root_id, "co_uses", f"+{rem} co-used categories",
                    rem, start + len(sliced), 2, target_kind="category",
                )

        def add_inherited_members_slice(start: int) -> None:
            if "membership" not in self.families:
                return
            all_mems = self.index.category_members_all.get(cat, [])
            sliced = all_mems[start:start + self.bucket_limit]
            for word in sliced:
                w_id = self.add_word(word, layer=0)
                if w_id is None:
                    break
                is_direct = (cat, word) in self.sources.category_members
                src = _source(self.sources.category_members.get((cat, word)))
                self.add_edge(
                    w_id, root_id,
                    kind="direct_member" if is_direct else "inherited_member",
                    family="membership", directed=True,
                    label="member" if is_direct else "inherited",
                    sources=[src] if src else [],
                )
            rem = len(all_mems) - (start + len(sliced))
            if rem > 0:
                self.add_overflow(
                    root_id, "inherited_members", f"+{rem} inherited members",
                    rem, start + len(sliced), 0, target_kind="word",
                )

        def _rel_family(rel_kind: str) -> str | None:
            if rel_kind in {"parent", "includes"}:
                return "taxonomy"
            if rel_kind in {"selectional_role", "adposition_role"}:
                return "semantic_roles"
            if rel_kind in {"disjoint", "antonym"}:
                return "contrast"
            if rel_kind in _COMPATIBILITY_TABLES:
                return "compatibility"
            return None

        active_non_tax_rels = [
            rel for rel in rels
            if rel["kind"] not in {"parent", "includes"} and _rel_family(rel["kind"]) in self.families
        ]

        def add_relations_slice(start: int) -> None:
            sliced = active_non_tax_rels[start:start + self.bucket_limit]
            for rel in sliced:
                default_col = 2 if rel["kind"] in {"disjoint", "antonym"} else 3
                self._add_relationship(rel, existing_only=False, default_layer=default_col)
            rem = len(active_non_tax_rels) - (start + len(sliced))
            if rem > 0:
                self.add_overflow(
                    root_id, "relations", f"+{rem} relations",
                    rem, start + len(sliced), 3, target_kind="category",
                )

        def add_included_by_slice(start: int) -> None:
            if "taxonomy" not in self.families:
                return
            sliced = included_by[start:start + self.bucket_limit]
            for union in sliced:
                u_id = self.add_category(union, layer=3)
                if u_id is None:
                    break
                src = _source(self.sources.categories.get(union))
                self.add_edge(
                    root_id, u_id, kind="includes", family="taxonomy",
                    directed=True, label="included in", sources=[src] if src else [],
                    meta={"union": union, "included": cat},
                )
            rem = len(included_by) - (start + len(sliced))
            if rem > 0:
                self.add_overflow(
                    root_id, "included_by", f"+{rem} parent unions",
                    rem, start + len(sliced), 3, target_kind="category",
                )

        if expand_bucket == "members":
            add_members_slice(offset)
        elif expand_bucket == "inherited_members":
            add_inherited_members_slice(offset)
        elif expand_bucket == "children":
            add_children_slice(offset)
        elif expand_bucket == "included_by":
            add_included_by_slice(offset)
        elif expand_bucket == "relations":
            add_relations_slice(offset)
        elif expand_bucket == "rules":
            add_rules_slice(offset)
        elif expand_bucket == "co_uses":
            self.families.add("co_use")
            add_co_uses_slice(offset)
        else:
            # Ancestry chain (parent links upward) + unions including this category.
            if "taxonomy" in self.families:
                prev_cat, prev_id = cat, root_id
                for ancestor in ancestry:
                    anc_id = self.add_category(ancestor, layer=3)
                    if anc_id is None:
                        break
                    src = _source(self.sources.categories.get(prev_cat))
                    self.add_edge(
                        prev_id, anc_id, kind="parent", family="taxonomy",
                        directed=True, label="parent", sources=[src] if src else [],
                    )
                    prev_cat, prev_id = ancestor, anc_id
                add_included_by_slice(0)

            add_relations_slice(0)
            add_children_slice(0)
            add_members_slice(0)
            add_rules_slice(0)
            add_co_uses_slice(0)

            self._add_intra_category_relationships()
            if depth == 2:
                hop_cats = [
                    node["key"] for node in list(self.nodes.values())
                    if node["kind"] == "category" and node["key"] != cat
                ][:self.bucket_limit]
                for peer in hop_cats:
                    for rel in self.index.relationships.get(peer, ()):
                        if rel["kind"] in {"selectional_role", "disjoint", "antonym"}:
                            self._add_relationship(rel, existing_only=False, default_layer=3)

        return self._finalize(
            root_id, "category", cat, "layered_category",
            extra_summary={
                "ancestry": self.reg.cat_ancestors(cat),
                "direct_members": len(direct_members),
                "all_members": all_members_count,
                "total_rules": len(rule_items),
            },
        )

    def build_rule(
        self,
        rule_id: str,
        *,
        depth: int,
        expand_bucket: str | None,
        offset: int,
    ) -> dict:
        identifier = rule_id.strip()
        if identifier not in self.index.rules:
            raise UnknownExplorationTarget("No rule with that id in the loaded project.")
        root_id = self.add_rule(identifier, layer=2, is_root=True)
        assert root_id is not None

        cats = sorted(self.index.rule_categories.get(identifier, ()))
        literals = self.index.rule_literals.get(identifier, [])

        # Compute sibling co-used rules (most shared categories first).
        shared: dict[str, int] = defaultdict(int)
        for cat in cats:
            for other_rule in self.index.uses.get(cat, ()):
                if other_rule != identifier:
                    shared[other_rule] += 1
        sibling_rules = sorted(
            shared.items(),
            key=lambda item: (-item[1], item[0]),
        )

        def add_literals_slice(start: int) -> None:
            if "rule_focused" not in self.families:
                return
            sliced = literals[start:start + self.bucket_limit]
            for lit in sliced:
                w_id = self.add_word(lit, layer=0)
                if w_id is None:
                    break
                lit_positions = [
                    {
                        "label": _position_label(pos),
                        "scope": pos.scope,
                        "path": list(pos.path),
                        "route": "boundary" if pos.token.lookahead else "literal",
                        "form": lit,
                        "spelling": lit,
                        "lexical_senses": [],
                        "source": _source(self.index.position_source(
                            self.index._rule_for_form(identifier, pos.ask_form), pos
                        )),
                    }
                    for pos in self.index.positions.get(identifier, ())
                    if lit in pos.token.lit_options
                ]
                self.add_edge(
                    w_id, root_id, kind="rule_literal", family="rule_focused",
                    directed=True, label="lit",
                    sources=[p["source"] for p in lit_positions if p.get("source")],
                    positions=lit_positions,
                )
            rem = len(literals) - (start + len(sliced))
            if rem > 0:
                self.add_overflow(
                    root_id, "literals", f"+{rem} literals",
                    rem, start + len(sliced), 0, target_kind="word",
                )

        def add_sample_members(per_cat: int) -> None:
            if "membership" not in self.families:
                return
            for cat in cats:
                c_id = f"cat:{cat}"
                if c_id not in self.nodes:
                    continue
                members = self.index.category_direct_members.get(cat, [])
                for word in members[:per_cat]:
                    w_id = self.add_word(word, layer=0)
                    if w_id is None:
                        return
                    src = _source(self.sources.category_members.get((cat, word)))
                    self.add_edge(
                        w_id, c_id, kind="direct_member", family="membership",
                        directed=True, label="member", sources=[src] if src else [],
                    )

        def add_related_rules_slice(start: int) -> None:
            sliced = sibling_rules[start:start + self.bucket_limit]
            for other_id, count in sliced:
                r_id = self.add_rule(other_id, layer=3)
                if r_id is None:
                    break
                for cat in cats:
                    if other_id in self.index.uses.get(cat, {}) and f"cat:{cat}" in self.nodes:
                        for use in self.index.uses[cat][other_id]:
                            e_kind, e_family, e_label = _classify_category_use(use)
                            self.add_edge(
                                f"cat:{cat}", r_id, kind=e_kind, family=e_family,
                                directed=True, label=e_label,
                                sources=[_source(use.source)] if use.source else [],
                                positions=[use.to_json()],
                            )
            rem = len(sibling_rules) - (start + len(sliced))
            if rem > 0:
                self.add_overflow(
                    root_id, "related_rules", f"+{rem} related rules",
                    rem, start + len(sliced), 3, target_kind="rule",
                )

        # Always attach referenced categories first (avg 6.27, max 32).
        for cat in cats:
            uses = self.index.uses.get(cat, {}).get(identifier, ())
            matching_uses = [u for u in uses if _classify_category_use(u)[1] in self.families]
            if not matching_uses:
                continue
            c_id = self.add_category(cat, layer=1)
            if c_id is None:
                break
            for use in matching_uses:
                e_kind, e_family, e_label = _classify_category_use(use)
                self.add_edge(
                    c_id, root_id, kind=e_kind, family=e_family,
                    directed=True, label=e_label,
                    sources=[_source(use.source)] if use.source else [],
                    positions=[use.to_json()],
                )

        if expand_bucket == "literals":
            add_literals_slice(offset)
        elif expand_bucket == "related_rules":
            add_related_rules_slice(offset)
        elif expand_bucket == "members":
            add_sample_members(per_cat=4)
        else:
            add_literals_slice(0)
            self._add_intra_category_relationships()
            if depth == 2:
                add_sample_members(per_cat=2)
                for cat in cats[:self.bucket_limit]:
                    parent = self.reg.category_parents.get(cat)
                    if parent and "taxonomy" in self.families:
                        p_id = self.add_category(parent, layer=3)
                        if p_id is not None:
                            src = _source(self.sources.categories.get(cat))
                            self.add_edge(
                                f"cat:{cat}", p_id, kind="parent", family="taxonomy",
                                directed=True, label="parent", sources=[src] if src else [],
                            )
                add_related_rules_slice(0)
            elif sibling_rules:
                self.add_overflow(
                    root_id, "related_rules", f"+{len(sibling_rules)} related rules",
                    len(sibling_rules), 0, 3, target_kind="rule",
                )

        return self._finalize(
            root_id, "rule", identifier, "layered_rule",
            extra_summary={
                "category_count": len(cats),
                "literal_count": len(literals),
                "related_rule_count": len(sibling_rules),
            },
        )
