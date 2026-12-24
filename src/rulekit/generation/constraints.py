"""Rule availability blockers, constraint groups, and allowed-filler filtering."""

from __future__ import annotations

from .catalog_cache import with_catalogue
from .. import cache as disk_cache

import hashlib
import random
import re
import secrets
from collections import Counter, OrderedDict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache, wraps
from pathlib import Path
from threading import RLock
from typing import Any, Callable, Literal

from ruamel.yaml import YAML

from ..data.project import Project
from ..numeric import subset_counts, whole_partition, whole_product
from ..data.registry import Registry
from ..data.schemas import (
    AdverbVerbCompatibilityPredicate,
    AskRule,
    AttributeCompatibilityPredicate,
    MatchToken,
    PatternRule,
    MeasureHolderCompatibilityPredicate,
    VerbRolesCompatibilityPredicate,
    WherePredicate,
)
from ..data.sources import SourceRef
from ..kernel.document import run_document
from ..kernel.engine import analyze
from ..kernel.model import Unit, _jsonable
from ..kernel.patterns import (
    RuleMatchResult,
    SKIPPABLE_SENSES,
    _role_is_proper_name,
    is_bare_verb_form,
    is_finite_verb_form,
    is_past_participle_form,
    proportional_delta_is_compatible,
    subsumes,
)
from .candidate import (
    ConsumedUnitSummary,
    GenerationCandidate,
    GenerationMode,
    LexicalRelaxation,
    MatchSummary,
    PremiseSummary,
    RuleAvailability,
    reading_context_requirements,
    reading_grammar_deficiencies,
)

from .fillers import (
    GenerationError,
    _AVAILABILITY_CACHE,
    _CACHE_LOCK,
    _Filler,
    _Fixtures,
    _MAX_AVAILABILITY_CACHE_ENTRIES,
    _can_stream,
    _domain,
    _eligible_fillers,
    _filler_categories_overlap,
    _filler_category_term_contains,
    _filler_in_category,
    _filler_satisfies_selectional_role,
    _flat_sentence,
    _generation_predicates,
    _leaf_tokens,
    _load_fixtures,
    _selectional_assignment_compatible,
    _token_blockers,
    _where_blocker,
)

def _absent_categories(rule: PatternRule) -> tuple[str, ...]:
    """Return the sentence-wide category exclusions declared by one rule."""

    return tuple(
        dict.fromkeys(
            pred.absent["cat"]
            for pred in _generation_predicates(rule)
            if pred.absent is not None
        )
    )


def _outside_categories(
    filler: _Filler,
    categories: tuple[str, ...],
    reg: Registry,
) -> bool:
    """Mirror the reader's sentence-wide check, including folded modifiers."""

    return all(
        not reg.word_in_category(part, category)
        for category in categories
        for part in (filler.identity, filler.qualifier) if part
    )


def _slot_category_exclusions(
    rule: PatternRule,
) -> tuple[tuple[str, str], ...]:
    """Return the per-slot category refusals declared by one rule."""

    exclusions: list[tuple[str, str]] = []
    for pred in _generation_predicates(rule):
        if pred.slot_not_category is None:
            continue
        slot = pred.slot_not_category.get("slot")
        category = pred.slot_not_category.get("cat")
        if slot is not None and category is not None:
            exclusions.append((slot, category))
    return tuple(exclusions)


def _entity_owner_distinctions(
    rule: PatternRule,
) -> tuple[tuple[str, str], ...]:
    """Return ordinary-entity/possessed-owner inequality constraints."""

    return tuple(
        (
            pred.distinct_from_owner.entity,
            pred.distinct_from_owner.possessed,
        )
        for pred in _generation_predicates(rule)
        if pred.distinct_from_owner is not None
    )


def _outside_slot_categories(
    filler: _Filler,
    slot: str | None,
    exclusions: tuple[tuple[str, str], ...] | list[tuple[str, str]],
    reg: Registry,
) -> bool:
    """Apply the matcher's slot-local category refusals to one filler."""

    return all(
        slot != excluded_slot
        or (
            not reg.word_in_category(filler.surface.casefold(), category)
            and not reg.word_in_category(filler.identity, category)
        )
        for excluded_slot, category in exclusions
    )


def _unbound_optional_paths(
    rule: PatternRule | AskRule,
    tokens: list[MatchToken],
    *,
    include_generation: bool = True,
) -> dict[tuple[int, ...], tuple[str, ...]]:
    """Map each forced-omitted optional branch to its sentinel slots."""

    predicates = (
        _generation_predicates(rule)
        if include_generation and isinstance(rule, PatternRule)
        else rule.where
    )
    names = {
        name
        for pred in predicates
        for name in (pred.unbound or ())
    }
    if not names:
        return {}
    grouped: dict[tuple[int, ...], list[str]] = {}
    for _, token, optional_ancestors in _leaf_tokens(tokens):
        if token.slot not in names or not optional_ancestors:
            continue
        nearest = optional_ancestors[-1]
        grouped.setdefault(nearest, []).append(token.slot)
    return {
        path: tuple(dict.fromkeys(path_names))
        for path, path_names in grouped.items()
    }


def _measure_key(
    filler: _Filler,
) -> tuple[str, str | None, str | None]:
    """Return the matcher's exact distinct-measure comparison key."""

    return filler.identity, filler.label, filler.qualifier


def _proper_name_measure_allowed(
    measure: _Filler,
    *,
    attribute: _Filler | None = None,
    allow_proper_name: bool,
    measure_categories: tuple[str, ...],
    reg: Registry,
) -> bool:
    """Whether a declared measure permits the proper-name holder shortcut."""

    if not allow_proper_name or not measure_categories:
        return allow_proper_name
    if attribute is None:
        return any(
            _filler_in_category(measure, category, reg)
            for category in measure_categories
        )
    route_categories = {
        noun_category
        for _, noun_category in reg.attribute_compatibility_pairs(
            attribute.identity, measure.identity
        )
    }
    return any(
        reg.category_routes_overlap(route_category, permitted_category)
        for route_category in route_categories
        for permitted_category in measure_categories
    )


def _measure_holder_assignment_compatible(
    measure, holder, attribute, *, allow_proper_name,
    proper_name_measure_categories, when_declared, reg, memo,
):
    """Memoize lexical compatibility independently of sampled numeric values."""
    key = (measure.identity, holder.identity, holder.kind,
           attribute.identity if attribute is not None else None,
           allow_proper_name, proper_name_measure_categories, when_declared,
           measure.surface if holder.kind == "name" else None)
    if key not in memo:
        memo[key] = bool(
            when_declared and not reg.measure_has_holder_boundary(measure.identity)
            or holder.kind == "name" and _proper_name_measure_allowed(
                measure, attribute=attribute, allow_proper_name=allow_proper_name,
                measure_categories=proper_name_measure_categories, reg=reg)
            or reg.measure_applies_to_holder(
                measure.identity, holder.identity,
                attribute.identity if attribute is not None else None)
        )
    return memo[key]


def _scoped_filler_polarity(
    filler: _Filler, scope: str, reg: Registry
) -> int | None:
    """Declared filler polarity below one category scope, if any."""

    best_depth, best = -1, None
    for word in {filler.identity, filler.surface.casefold()}:
        for tag in reg.word_categories.get(word, ()):
            chain = reg.cat_ancestors(tag)
            if scope not in chain:
                continue
            for depth, category in enumerate(reversed(chain)):
                if (
                    category in reg.category_polarity
                    and depth > best_depth
                ):
                    best_depth = depth
                    best = reg.category_polarity[category]
    return best


def _proportional_delta_requirements(
    rule: PatternRule,
) -> tuple[tuple[str, str, str], ...]:
    """Return fraction/direction/category triples declared by one rule."""

    return tuple(
        (
            pred.proportional_delta_compatible.fraction,
            pred.proportional_delta_compatible.direction,
            pred.proportional_delta_compatible.direction_cat,
        )
        for pred in _generation_predicates(rule)
        if pred.proportional_delta_compatible is not None
    )


def _distinct_measure_groups(rule: PatternRule) -> tuple[tuple[str, ...], ...]:
    return tuple(
        tuple(pred.distinct_measure)
        for pred in _generation_predicates(rule)
        if pred.distinct_measure is not None
    )


def _category_membership_requirements(
    rule: PatternRule,
) -> tuple[tuple[tuple[str, ...], str], ...]:
    """Return slot groups that must agree on one category membership."""

    return tuple(
        (tuple(pred.same_category_membership.slots),
         pred.same_category_membership.cat)
        for pred in _generation_predicates(rule)
        if pred.same_category_membership is not None
    )


def _category_membership_assignment_exists(
    requirements: tuple[tuple[tuple[str, ...], str], ...],
    domains: dict[str, list[_Filler]],
    reg: Registry,
) -> bool:
    """Whether each agreement group has at least one shared truth value."""

    return all(
        bool(
            set.intersection(
                *(
                    {
                        _filler_in_category(filler, category, reg)
                        for filler in domains.get(slot_name, ())
                    }
                    for slot_name in slots
                )
            )
        )
        for slots, category in requirements
    )


def _measure_assignment_exists(
    groups: tuple[tuple[str, ...], ...],
    domains: dict[str, list[_Filler]],
    fixed: dict[str, _Filler] | None = None,
) -> bool:
    """Find one assignment whose measure keys differ within every group."""

    fixed = fixed or {}
    involved = {
        name for group in groups for name in group
    }
    if any(len(group) != len(set(group)) for group in groups):
        return False
    key_domains = {
        name: (
            (_measure_key(fixed[name]),)
            if name in fixed
            else tuple(
                dict.fromkeys(
                    _measure_key(filler) for filler in domains[name]
                )
            )
        )
        for name in involved
        if name in domains
    }
    if set(key_domains) != involved or any(
        not values for values in key_domains.values()
    ):
        return False
    return _measure_key_assignment_exists(
        groups,
        key_domains,
        {name: _measure_key(filler) for name, filler in fixed.items()},
    )


def _measure_key_assignment_exists(
    groups: tuple[tuple[str, ...], ...],
    key_domains: dict[
        str, tuple[tuple[str, str | None, str | None], ...]
    ],
    fixed: dict[str, tuple[str, str | None, str | None]] | None = None,
) -> bool:
    """Check distinct-measure feasibility over already deduplicated keys."""

    fixed = fixed or {}
    effective_domains = {
        name: (fixed[name],) if name in fixed else values
        for name, values in key_domains.items()
    }
    ordered = sorted(
        effective_domains,
        key=lambda name: (len(effective_domains[name]), name),
    )
    chosen: dict[str, tuple[str, str | None, str | None]] = {}

    def assign(index: int) -> bool:
        if index == len(ordered):
            return True
        name = ordered[index]
        for key in effective_domains[name]:
            if any(
                key in {
                    chosen[other]
                    for other in group
                    if other != name and other in chosen
                }
                for group in groups
                if name in group
            ):
                continue
            chosen[name] = key
            if assign(index + 1):
                return True
            chosen.pop(name)
        return False

    return assign(0)


def _agreement_domain(
    token: MatchToken, domain: list[_Filler], reg: Registry, groups: Iterable[set[str]],
) -> list[_Filler]:
    if token.cat is None or token.number == "singular" or reg.root_sense(token.cat) != "noun" or not any(
        token.slot in group for group in groups
    ):
        return domain
    existing = {(filler.surface, filler.identity) for filler in domain}
    return [
        *domain,
        *(
            _Filler(plural, filler.identity, number="plural", kind=filler.kind)
            for filler in domain
            if (plural := reg.singular_to_plural.get(filler.identity)) is not None
            and (plural, filler.identity) not in existing
        ),
    ]


def _reference_form_allowed(
    token: MatchToken, filler: _Filler, reg: Registry, *, possessive: bool,
) -> bool:
    """Whether the preceding realization licenses the filler’s determiner."""
    if possessive and token.determinerless_category and (
        _filler_in_category(filler, token.determinerless_category, reg)
        or filler.qualifier and reg.word_in_category(filler.qualifier, token.determinerless_category)
    ):
        return False
    if filler.reference_form == "definite":
        return not possessive and not token.generation_bare_reference
    if filler.reference_form == "bare":
        return bool(
            possessive or token.generation_bare_reference
            or token.blocks_skipped == "article" and filler.number == "plural"
            or token.blocks_skipped == "definite_article"
            and filler.value is not None
            and filler.surface[:1].isdigit()
            or not token.generation_referential and token.bare_reference_category and any(
                reg.word_in_category(form, token.bare_reference_category)
                for form in (filler.identity, filler.qualifier) if form
            )
        )
    return True


def _known_category_requirements_allow(
    filler: _Filler, slot: str, active: set[str], known: dict[str, _Filler],
    predicates: Iterable[WherePredicate], reg: Registry,
) -> bool:
    """Evaluate slot category guards whose triggers bind in this branch."""
    for predicate in predicates:
        if (spec := predicate.bound_requires_category) and spec.slot == slot and spec.bound in active:
            trigger = filler if spec.bound == slot else known.get(spec.bound)
            if spec.bound_cat is None or trigger and _filler_in_category(trigger, spec.bound_cat, reg):
                if not (spec.allow_proper_name and filler.kind == "name"
                        or _filler_in_category(filler, spec.cat, reg)):
                    return False
        if (exclusion := predicate.bound_rejects_category) and exclusion.slot == slot:
            if exclusion.bound in active and _filler_in_category(filler, exclusion.cat, reg):
                return False
    return True


def _locked_agreement_conflict(
    predicates: Iterable[WherePredicate], slot: str, filler: _Filler,
    required: set[str], domain_for: Callable[[str], Iterable[_Filler]],
    reg: Registry,
) -> str | None:
    """Propagate a surface lock through the equality groups it can constrain."""
    constraints = []
    for pred in predicates:
        for field, feature, neutral in (
            ("same_phrase", "identity", False),
            ("same_lemma", "identity", False), ("same_surface", "surface", False),
            ("same_number", "number", False), ("number_compatible", "number", True),
        ):
            if group := getattr(pred, field):
                peers = tuple(name for name in group if name in required)
                if len(peers) > 1:
                    constraints.append((field, feature, neutral, peers))
    linked = {slot}
    groups = []
    while any(linked.intersection(group[-1]) for group in constraints):
        for group in constraints[:]:
            if linked.intersection(group[-1]):
                linked.update(group[-1])
                constraints.remove(group)
                groups.append(group)
    if not groups:
        return None
    domains = {name: tuple(domain_for(name)) for name in linked - {slot}}
    domains[slot] = (filler,)
    # An empty raw peer domain may reflect a structural realizer outside the
    # lexical inventory. Availability and the branch realizer diagnose it.
    groups = [group for group in groups if all(domains[name] for name in group[-1])]
    changed = True
    while changed:
        changed = False
        for field, feature, neutral, peers in groups:
            def value(candidate: _Filler):
                result = getattr(candidate, feature)
                return result.casefold() if feature == "surface" else result

            values = [{value(candidate) for candidate in domains[name]} for name in peers]
            restricted = [options - {None} for options in values if not neutral or None not in options]
            if not restricted:
                continue
            common = set.intersection(*restricted)
            if not common:
                return f"{filler.surface!r} cannot satisfy {field.replace('_', ' ')} across {', '.join(peers)}."
            if neutral:
                common.add(None)
            for name in peers:
                remaining = tuple(candidate for candidate in domains[name] if value(candidate) in common)
                changed |= len(remaining) != len(domains[name])
                domains[name] = remaining
    return None


def _resolve_locked_fillers(
    tokens: list[MatchToken],
    reg: Registry,
    fixtures: _Fixtures,
    locked_bindings: dict[str, str],
    identity_bindings: dict[str, str],
) -> dict[str, _Filler]:
    """Resolve surface/identity locks to realization filler metadata."""

    resolved: dict[str, _Filler] = {}
    for slot_name in locked_bindings.keys() | identity_bindings.keys():
        surface = locked_bindings.get(slot_name)
        identity = identity_bindings.get(slot_name)
        matches = [
            filler
            for _, token, _ in _leaf_tokens(tokens)
            if token.slot == slot_name
            for filler in _domain(token, reg, fixtures, include_entity_plurals=True)
            if (
                surface is None
                or filler.surface.casefold() == surface.casefold()
            )
            if (
                identity is None
                or filler.identity.casefold() == identity.casefold()
            )
        ]
        if not matches:
            continue
        keys = {_measure_key(filler) for filler in matches}
        if len(keys) != 1:
            # An identity-only link may intentionally leave count, qualifier,
            # owner, or label open for this realization. The ordinary domain
            # filter below will still enforce the identity when the slot is
            # chosen; it simply cannot be treated as one pre-resolved filler.
            if surface is None and identity is not None:
                continue
            raise GenerationError(
                f"locked binding {slot_name!r}={surface!r} has ambiguous "
                "measure metadata"
            )
        resolved[slot_name] = matches[0]
    return resolved


class _Candidates:
    """Replayable prefix of one slot in one rule. Each join starts at zero."""

    def __init__(self, source: Iterable[_Filler]):
        self._source = iter(source)
        self._prefix: list[_Filler] = []

    def __iter__(self):
        index = 0
        while True:
            if index == len(self._prefix):
                item = next(self._source, None)
                if item is None:
                    return
                self._prefix.append(item)
            yield self._prefix[index]
            index += 1

    def __bool__(self):
        return next(iter(self), None) is not None


def _assignments(*domains):
    """Same order as product, without materializing all slots before the first tuple."""
    if not domains:
        yield ()
        return
    for first in domains[0]:
        for rest in _assignments(*domains[1:]):
            yield (first, *rest)


def _rule_blockers(
    rule: PatternRule, reg: Registry, fixtures: _Fixtures
) -> tuple[str, ...]:
    blockers: list[str] = []
    if rule.generation == "safety":
        blockers.append("declared non-generative safety consumer")
    elif rule.generation == "reader-only":
        blockers.append("declared non-generative reader-only rule")
    if rule.phase != "read":
        blockers.append("only phase: read rules are currently supported")
    seq = _flat_sentence(rule)
    if seq is None:
        blockers.append(
            "only flat single-sentence premise patterns are currently supported"
        )
    else:
        absent_categories = _absent_categories(rule)
        slot_category_exclusions = _slot_category_exclusions(rule)
        safe_domains: dict[int, Iterable[_Filler]] = {}

        def safe_domain(token: MatchToken) -> Iterable[_Filler]:
            key = id(token)
            if key in safe_domains:
                return safe_domains[key]
            exclusions = tuple(pair for pair in slot_category_exclusions if pair[0] == token.slot)
            stream = _can_stream(token)
            source = (_eligible_fillers(token, reg, fixtures) if stream
                      else _domain(token, reg, fixtures))
            if absent_categories or exclusions:
                source = (
                    filler for filler in source
                    if (not absent_categories or _outside_categories(filler, absent_categories, reg))
                    and (not exclusions or _outside_slot_categories(filler, token.slot, exclusions, reg))
                )
            if stream:
                domain = _Candidates(source)
            elif absent_categories or exclusions:
                domain = list(source)
            else:
                domain = source
            safe_domains[key] = domain
            return domain

        # The sampler always omits these negative lookaheads. A phrase
        # tested only to reject a longer reading needs no surface filler.
        omitted = _unbound_optional_paths(rule, seq)
        for _, token, ancestors in _leaf_tokens(seq):
            if any(path in omitted for path in ancestors):
                continue
            # A linked contextual role is realized once, in its host.
            linked = token.context_role and rule.generation_context and rule.generation_context.host
            token_blockers = [] if linked else _token_blockers(token, reg)
            blockers.extend(token_blockers)
            try:
                domain = _domain(token, reg, fixtures, witness_only=True)
            except GenerationError as exc:
                return (*blockers, f"{token.slot}: {exc}")
            if not token_blockers and not domain:
                label = token.slot or repr(token.lit)
                blockers.append(f"no project-backed filler exists for {label}")
            elif (
                not token_blockers
                and absent_categories
                and not safe_domain(token)
            ):
                label = token.slot or repr(token.lit)
                rendered = ", ".join(repr(cat) for cat in absent_categories)
                blockers.append(
                    f"no project-backed filler remains for {label} outside "
                    f"absent categories {rendered}"
                )
        tokens_by_slot = {
            token.slot: token
            for _, token, _ in _leaf_tokens(seq)
            if token.slot is not None
        }
        for token in tokens_by_slot.values():
            spec = token.generation_enumeration
            if spec and spec.count_slot:
                count = tokens_by_slot[spec.count_slot]
                if not any(f.value == spec.size for f in safe_domain(count)):
                    blockers.append(f"{spec.count_slot!r} cannot count {spec.size} list members")
        slot_occurrences: dict[
            str,
            list[tuple[tuple[int, ...], tuple[tuple[int, ...], ...]]],
        ] = {}
        for path, token, optional_ancestors in _leaf_tokens(seq):
            if token.slot is not None:
                slot_occurrences.setdefault(token.slot, []).append(
                    (path, optional_ancestors)
                )
        for pred in _generation_predicates(rule):
            if pred.unbound is None:
                continue
            for slot_name in pred.unbound:
                occurrences = slot_occurrences.get(slot_name, ())
                if not occurrences:
                    blockers.append(
                        f"unbound slot {slot_name!r} is not declared by the pattern"
                    )
                elif any(not ancestors for _, ancestors in occurrences):
                    blockers.append(
                        f"unbound slot {slot_name!r} is not confined to "
                        "optional structure"
                    )
        distinct_measure_groups = _distinct_measure_groups(rule)
        if distinct_measure_groups:
            measure_slots = {
                name for group in distinct_measure_groups for name in group
            }
            missing = sorted(measure_slots - set(tokens_by_slot))
            if missing:
                blockers.append(
                    "distinct_measure slots are not declared by the pattern: "
                    + ", ".join(repr(name) for name in missing)
                )
            elif not _measure_assignment_exists(
                distinct_measure_groups,
                {
                    name: safe_domain(tokens_by_slot[name])
                    for name in measure_slots
                },
            ):
                rendered = "; ".join(
                    "/".join(group) for group in distinct_measure_groups
                )
                blockers.append(
                    "no project-backed distinct measure assignment exists "
                    f"for {rendered}"
                )
        category_membership_requirements = (
            _category_membership_requirements(rule)
        )
        if category_membership_requirements:
            membership_slots = {
                name
                for group, _ in category_membership_requirements
                for name in group
            }
            missing = sorted(membership_slots - set(tokens_by_slot))
            if missing:
                blockers.append(
                    "category-membership agreement slots are not declared "
                    "by the pattern: "
                    + ", ".join(repr(name) for name in missing)
                )
            elif not _category_membership_assignment_exists(
                category_membership_requirements,
                {
                    name: safe_domain(tokens_by_slot[name])
                    for name in membership_slots
                },
                reg,
            ):
                rendered = "; ".join(
                    f"{'/'.join(group)} in {category!r}"
                    for group, category in category_membership_requirements
                )
                blockers.append(
                    "no project-backed category-membership assignment "
                    f"exists for {rendered}"
                )
        for pred in _generation_predicates(rule):
            if pred.category_contains is None:
                continue
            containment = pred.category_contains
            role_names = (containment.collection, *containment.members)
            role_tokens = [tokens_by_slot.get(name) for name in role_names]
            if any(token is None for token in role_tokens):
                blockers.append(
                    "category-containment slots are not declared by the pattern: "
                    + ", ".join(repr(name) for name in role_names)
                )
                continue
            role_domains = [
                safe_domain(token)
                for token in role_tokens
                if token is not None
            ]
            if not any(
                all(
                    _filler_category_term_contains(
                        assignment[0], member, reg
                    )
                    for member in assignment[1:]
                )
                for assignment in _assignments(*role_domains)
            ):
                blockers.append(
                    "no project-backed category/member assignment exists "
                    f"for {'/'.join(role_names)}"
                )
        for pred in _generation_predicates(rule):
            if pred.attribute_compatible is None:
                continue
            attribute_name = pred.attribute_compatible.attribute
            noun_name = pred.attribute_compatible.noun
            attribute_token = tokens_by_slot.get(attribute_name)
            noun_token = tokens_by_slot.get(noun_name)
            if (
                attribute_token is None
                or noun_token is None
                or not any(
                    reg.attribute_applies_to(attribute.identity, noun.identity,
                                             routes=pred.attribute_compatible.routes,
                                             when_declared=pred.attribute_compatible.when_declared)
                    for attribute in safe_domain(attribute_token)
                    for noun in safe_domain(noun_token)
                )
            ):
                blockers.append(
                    "no project-backed adjective/noun compatibility exists "
                    f"for {attribute_name}/{noun_name}"
                )
        for pred in _generation_predicates(rule):
            if pred.modifier_host_compatible is None:
                continue
            modifier_name = pred.modifier_host_compatible.modifier
            host_name = pred.modifier_host_compatible.host
            object_name = pred.modifier_host_compatible.object
            modifier_token = tokens_by_slot.get(modifier_name)
            host_token = tokens_by_slot.get(host_name)
            object_token = (
                tokens_by_slot.get(object_name)
                if object_name is not None
                else None
            )
            if (
                modifier_token is None
                or host_token is None
                or (object_name is not None and object_token is None)
            ):
                blockers.append(
                    "modifier-host compatibility names undeclared pattern "
                    f"slots {modifier_name}/{host_name}"
                    + (f"/{object_name}" if object_name is not None else "")
                )
                continue
            modifier_domain = safe_domain(modifier_token)
            host_domain = safe_domain(host_token)
            object_domain = (
                safe_domain(object_token) if object_token is not None else [None]
            )
            nominal_name = pred.modifier_host_compatible.nominal_host
            nominal_alternative = nominal_name is not None and any(
                reg.modifier_frame_compatible(
                    modifier.identity, nominal.identity,
                    object_.identity if object_ is not None else None)
                for modifier in modifier_domain
                if reg.modifier_has_host_boundary(modifier.identity)
                for nominal in safe_domain(tokens_by_slot[nominal_name])
                if reg.modifier_applies_to_host(modifier.identity, nominal.identity)
                for object_ in object_domain
            )

            def primary_has_object(modifier: _Filler, host: _Filler) -> bool:
                if pred.modifier_host_compatible.host_type == "verb":
                    return any(
                        reg.word_in_category(object_.identity, category)
                        for _, category, _ in reg.adposition_object_frames(modifier.identity, host.identity)
                        for object_ in object_domain if object_ is not None
                    )
                if (reg.modifier_has_host_boundary(modifier.identity)
                        and not reg.modifier_applies_to_host(modifier.identity, host.identity)):
                    return False
                return any(reg.modifier_frame_compatible(
                    modifier.identity, host.identity,
                    object_.identity if object_ is not None else None,
                ) for object_ in object_domain)

            if not nominal_alternative and not any(
                primary_has_object(modifier, host)
                for modifier in modifier_domain for host in host_domain
            ):
                blockers.append(
                    "no project-backed modifier/host compatibility exists "
                    f"for {modifier_name}/{host_name}"
                )
        for pred in _generation_predicates(rule):
            if pred.adverb_verb_compatible is None:
                continue
            adverb_name = pred.adverb_verb_compatible.adverb
            verb_name = pred.adverb_verb_compatible.verb
            adverb_token = tokens_by_slot.get(adverb_name)
            verb_token = tokens_by_slot.get(verb_name)
            if (
                adverb_token is None
                or verb_token is None
                or not any(
                    reg.adverb_applies_to_verb(
                        adverb.surface.casefold(), verb.surface.casefold()
                    )
                    for adverb in safe_domain(adverb_token)
                    for verb in safe_domain(verb_token)
                )
            ):
                blockers.append(
                    "no project-backed adverb/verb compatibility exists "
                    f"for {adverb_name}/{verb_name}"
                )
        for pred in _generation_predicates(rule):
            if pred.polarity_compatible is None:
                continue
            pairs = tuple(
                zip(
                    pred.polarity_compatible.slots,
                    pred.polarity_compatible.categories,
                    strict=True,
                )
            )
            pair_tokens = [
                tokens_by_slot.get(slot_name)
                for slot_name, _ in pairs
            ]
            has_omittable_slot = any(
                all(ancestors for _, ancestors in slot_occurrences[slot_name])
                for slot_name, _ in pairs
            )
            if (
                any(token is None for token in pair_tokens)
                or (
                    not has_omittable_slot
                    and not any(
                        len(
                            {
                                polarity
                                for filler, (_, category) in zip(
                                    fillers, pairs, strict=True
                                )
                                if (
                                    polarity := _scoped_filler_polarity(
                                        filler, category, reg
                                    )
                                )
                                is not None
                            }
                        )
                        <= 1
                        for fillers in _assignments(
                            *(
                                safe_domain(token)
                                for token in pair_tokens
                                if token is not None
                            )
                        )
                    )
                )
            ):
                blockers.append(
                    "no project-backed scoped polarity assignment exists "
                    f"for {'/'.join(slot for slot, _ in pairs)}"
                )
        for pred in _generation_predicates(rule):
            if pred.proportional_delta_compatible is None:
                continue
            compatibility = pred.proportional_delta_compatible
            fraction_token = tokens_by_slot.get(compatibility.fraction)
            direction_token = tokens_by_slot.get(compatibility.direction)

            def delta_ok(fraction: _Filler, direction: _Filler) -> bool:
                polarity = _scoped_filler_polarity(
                    direction, compatibility.direction_cat, reg
                )
                return proportional_delta_is_compatible(
                    fraction.value, polarity
                )

            if (
                fraction_token is None
                or direction_token is None
                or not any(
                    delta_ok(fraction, direction)
                    for fraction in safe_domain(fraction_token)
                    for direction in safe_domain(direction_token)
                )
            ):
                blockers.append(
                    "no project-backed proportional delta assignment exists "
                    f"for {compatibility.fraction}/"
                    f"{compatibility.direction}"
                )
        for pred in _generation_predicates(rule):
            if pred.verb_role_compatible is None:
                continue
            compatibility = pred.verb_role_compatible
            verb_token = tokens_by_slot.get(compatibility.verb)
            role_tokens = [
                tokens_by_slot.get(role)
                for role in compatibility.roles
            ]

            def role_ok(verb: _Filler, role: _Filler) -> bool:
                if not _filler_in_category(
                    verb, compatibility.verb_cat, reg
                ):
                    return True
                if compatibility.role_cat is not None:
                    return (
                        role.kind == "name"
                        or (
                            compatibility.allow_plural_class
                            and role.number == "plural"
                        )
                        or _filler_in_category(
                            role, compatibility.role_cat, reg
                        )
                    )
                assert compatibility.excluded_role_cat is not None
                return not _filler_in_category(
                    role, compatibility.excluded_role_cat, reg
                )

            if (
                verb_token is None
                or any(token is None for token in role_tokens)
                or not any(
                    all(
                        any(
                            role_ok(verb, role)
                            for role in safe_domain(role_token)
                        )
                        for role_token in role_tokens
                        if role_token is not None
                    )
                    for verb in safe_domain(verb_token)
                )
            ):
                blockers.append(
                    "no project-backed verb/role compatibility exists for "
                    f"{compatibility.verb}/"
                    f"{'/'.join(compatibility.roles)}"
                )
        for pred in _generation_predicates(rule):
            if pred.verb_roles_compatible is None:
                continue
            compatibility = pred.verb_roles_compatible
            verb_token = tokens_by_slot.get(compatibility.verb)
            role_tokens = {
                slot: tokens_by_slot.get(slot)
                for slots in compatibility.roles.values()
                for slot in slots
            }

            def verb_has_possible_frame(verb: _Filler) -> bool:
                frames = reg.selectional_frames(verb.surface.casefold(), compatibility.frame_categories)
                if not frames:
                    return not compatibility.require_declared_frame
                for frame_category, frame in frames:
                    if not set(compatibility.roles) <= set(frame):
                        continue
                    if all(
                        token is not None
                        and any(
                            _filler_satisfies_selectional_role(
                                role,
                                frame[semantic_role],
                                reg.selectional_role_number(
                                    frame_category, semantic_role
                                ),
                                slot,
                                compatibility,
                                reg,
                            )
                            for role in safe_domain(token)
                        )
                        for semantic_role, slots in compatibility.roles.items()
                        for slot in slots
                        for token in (role_tokens[slot],)
                    ):
                        return True
                return False

            if (
                verb_token is None
                or any(token is None for token in role_tokens.values())
                or not any(
                    verb_has_possible_frame(verb)
                    for verb in safe_domain(verb_token)
                )
            ):
                blockers.append(
                    "no project-backed category-owned verb role frame exists "
                    f"for {compatibility.verb}/"
                    f"{'/'.join(role_tokens)}"
                )
        for pred in _generation_predicates(rule):
            if pred.measure_holder_compatible is None:
                continue
            compatibility = pred.measure_holder_compatible
            measure_token = tokens_by_slot.get(compatibility.measure_slot(tokens_by_slot))
            attribute_token = (
                tokens_by_slot.get(compatibility.attribute)
                if compatibility.attribute is not None
                else None
            )
            holder_tokens = [
                tokens_by_slot.get(holder)
                for holder in compatibility.holders
            ]
            memo: dict[tuple, bool] = {}
            proper_name_categories = tuple(compatibility.proper_name_measure_categories)

            def holder_ok(
                measure: _Filler,
                holder: _Filler,
                attribute: _Filler | None,
            ) -> bool:
                return _measure_holder_assignment_compatible(
                    measure, holder, attribute,
                    allow_proper_name=compatibility.allow_proper_name,
                    proper_name_measure_categories=proper_name_categories,
                    when_declared=compatibility.when_declared,
                    reg=reg,
                    memo=memo,
                )

            if (
                measure_token is None
                or (
                    compatibility.attribute is not None
                    and attribute_token is None
                )
                or any(token is None for token in holder_tokens)
                or not any(
                    all(
                        any(
                            holder_ok(measure, holder, attribute)
                            for holder in safe_domain(holder_token)
                        )
                        for holder_token in holder_tokens
                        if holder_token is not None
                    )
                    for measure in safe_domain(measure_token)
                    for attribute in (
                        safe_domain(attribute_token)
                        if attribute_token is not None
                        else [None]
                    )
                )
            ):
                blockers.append(
                    "no project-backed measure/holder compatibility exists "
                    f"for {compatibility.measure}/"
                    f"{'/'.join(compatibility.holders)}"
                )
        for pred in _generation_predicates(rule):
            if pred.distinct_from_owner is None:
                continue
            entity_name = pred.distinct_from_owner.entity
            possessed_name = pred.distinct_from_owner.possessed
            entity_token = tokens_by_slot.get(entity_name)
            possessed_token = tokens_by_slot.get(possessed_name)
            if (
                entity_token is None
                or possessed_token is None
                or not any(
                    entity.identity != possessed.owner
                    for entity in safe_domain(entity_token)
                    for possessed in safe_domain(possessed_token)
                )
            ):
                blockers.append(
                    "no project-backed distinct entity/owner assignment "
                    f"exists for {entity_name}/{possessed_name}"
                )
        for pred in _generation_predicates(rule):
            if pred.slot_not_category is None:
                continue
            slot_name = pred.slot_not_category.get("slot")
            category = pred.slot_not_category.get("cat")
            token = tokens_by_slot.get(slot_name or "")
            if (
                token is None
                or category is None
                or not any(
                    not reg.word_in_category(filler.surface.casefold(), category)
                    and not reg.word_in_category(filler.identity, category)
                    for filler in safe_domain(token)
                )
            ):
                blockers.append(
                    "no project-backed filler remains for "
                    f"{slot_name!r} outside category {category!r}"
                )
    blockers.extend(_where_blocker(rule))
    if rule.generation_context is not None:
        host = rule.generation_context.host
        if host:
            for required in (host.rule_id, *host.members):
                if required and not any(r.id == required and r.phase == "read" for r in reg.rules):
                    blockers.append(f"missing host premise {required!r}")
        for position, contexts in (
            ("host", [host] if host else []),
            ("before", rule.generation_context.before),
            ("after", rule.generation_context.after),
        ):
            for index, context in enumerate(contexts):
                contextual_rule = PatternRule(
                    id=f"{rule.id}#context-{position}-{index}",
                    match={"sentence": context.sentence},
                    where=context.where,
                )
                blockers.extend(
                    f"context {position} {index}: {blocker}"
                    for blocker in _rule_blockers(
                        contextual_rule, reg, fixtures
                    )
                )
    return tuple(dict.fromkeys(blockers))


@with_catalogue
def list_rule_availability(project: Project) -> list[RuleAvailability]:
    """List every premise rule, including every unsupported one."""

    fixtures = _load_fixtures(project.root)
    key = (project.registry.fingerprint, fixtures.cache_key)
    with _CACHE_LOCK:
        cached = _AVAILABILITY_CACHE.get(key)
        if cached is not None:
            _AVAILABILITY_CACHE.move_to_end(key)
            return list(cached)
    persist = getattr(project.registry, "_disk_revision", None)
    rows = disk_cache.get("availability", key) if persist else None
    if rows is not None:
        availability = tuple(RuleAvailability(i, desc, ok, tuple(why), mode)
                             for i, desc, ok, why, mode in rows)
    else:
        availability = tuple(
            RuleAvailability(
                id=rule.id,
                description=rule.description,
                supported=not (blockers := _rule_blockers(rule, project.registry, fixtures)),
                blockers=blockers,
                generation=rule.generation,
            )
            for rule in project.registry.rules
        )
        if persist:
            disk_cache.put("availability", key, [list(vars(item).values()) for item in availability])
    with _CACHE_LOCK:
        _AVAILABILITY_CACHE[key] = availability
        _AVAILABILITY_CACHE.move_to_end(key)
        while len(_AVAILABILITY_CACHE) > _MAX_AVAILABILITY_CACHE_ENTRIES:
            _AVAILABILITY_CACHE.popitem(last=False)
    return list(availability)


def _constraint_groups(
    rule: PatternRule,
) -> tuple[
    list[set[str]],
    list[set[str]],
    list[set[str]],
    list[set[str]],
    list[tuple[tuple[str, str], ...]],
    list[set[str]],
    list[set[str]],
    list[tuple[str, str, str]],
    list[tuple[str, str, str, bool, str | None]],
    list[tuple[str, str, str]],
    list[set[str]],
    tuple[tuple[str, ...], ...],
    list[tuple[str, str, str | None, str, str | None]],
    list[tuple[str, str]],
    list[
        tuple[
            str,
            tuple[str, ...],
            str,
            str | None,
            str | None,
            bool,
            bool,
        ]
    ],
    list[VerbRolesCompatibilityPredicate],
    list[MeasureHolderCompatibilityPredicate],
    list[tuple[str, str]],
    tuple[str, ...],
]:
    same: list[set[str]] = []
    same_surface: list[set[str]] = []
    same_number: list[set[str]] = []
    number_compatible: list[set[str]] = []
    polarity_compatible: list[tuple[tuple[str, str], ...]] = []
    distinct: list[set[str]] = []
    category_nonoverlap: list[set[str]] = []
    category_containment: list[tuple[str, tuple[str, ...]]] = []
    distinct_owner: list[set[str]] = []
    bound_type_requirements: list[tuple[str, str, str]] = []
    bound_category_requirements: list[tuple[str, str, str, bool, str | None]] = []
    bound_category_exclusions: list[tuple[str, str, str]] = []
    category_bound_requirements: list[tuple[str, str, str]] = []
    bound_form_requirements: list[tuple[str, str, str]] = []
    same_presence: list[set[str]] = []
    attribute_pairs: list[tuple[str, str, bool, tuple[str, ...]]] = []
    adverb_verb_pairs: list[tuple[str, str]] = []
    modifier_host_pairs: list[tuple[str, str, str | None, str, str | None]] = []
    verb_role_requirements: list[
        tuple[
            str,
            tuple[str, ...],
            str,
            str | None,
            str | None,
            bool,
            bool,
        ]
    ] = []
    verb_selectional_requirements: list[
        VerbRolesCompatibilityPredicate
    ] = []
    measure_holder_requirements: list[MeasureHolderCompatibilityPredicate] = []
    slot_category_exclusions = list(_slot_category_exclusions(rule))
    for pred in _generation_predicates(rule):
        if pred.same_lemma is not None:
            same.append(set(pred.same_lemma))
        if pred.same_phrase is not None:
            # Phrase filler identity is the same complete canonical span
            # used by the reader, including all retained modifiers.
            same.append(set(pred.same_phrase))
        # Prefer an exact echo even where a family alternation is readable.
        if pred.same_category_membership and pred.same_category_membership.same_lemma_outside:
            same.append(set(pred.same_category_membership.slots))
        if pred.same_surface is not None:
            same_surface.append(set(pred.same_surface))
        if pred.same_number is not None:
            same_number.append(set(pred.same_number))
        if pred.number_compatible is not None:
            number_compatible.append(set(pred.number_compatible))
        if pred.polarity_compatible is not None:
            polarity_compatible.append(
                tuple(
                    zip(
                        pred.polarity_compatible.slots,
                        pred.polarity_compatible.categories,
                        strict=True,
                    )
                )
            )
        if pred.distinct is not None:
            distinct.append(set(pred.distinct))
        if pred.category_nonoverlap is not None:
            category_nonoverlap.append(set(pred.category_nonoverlap))
        if pred.category_contains is not None:
            category_containment.append(
                (
                    pred.category_contains.collection,
                    tuple(pred.category_contains.members),
                )
            )
        if pred.distinct_owner is not None:
            distinct_owner.append(set(pred.distinct_owner))
        if pred.bound_requires_type is not None:
            bound_type_requirements.append(
                (
                    pred.bound_requires_type.bound,
                    pred.bound_requires_type.slot,
                    pred.bound_requires_type.type,
                )
            )
        if pred.bound_requires_category is not None:
            bound_category_requirements.append(
                (
                    pred.bound_requires_category.bound,
                    pred.bound_requires_category.slot,
                    pred.bound_requires_category.cat,
                    pred.bound_requires_category.allow_proper_name,
                    pred.bound_requires_category.bound_cat,
                )
            )
        if pred.category_requires_bound is not None:
            category_bound_requirements.append(
                (
                    pred.category_requires_bound.slot,
                    pred.category_requires_bound.cat,
                    pred.category_requires_bound.bound,
                )
            )
        if pred.bound_rejects_category is not None:
            bound_category_exclusions.append(
                (
                    pred.bound_rejects_category.bound,
                    pred.bound_rejects_category.slot,
                    pred.bound_rejects_category.cat,
                )
            )
        if pred.bound_requires_form is not None:
            bound_form_requirements.append(
                (
                    pred.bound_requires_form.bound,
                    pred.bound_requires_form.slot,
                    pred.bound_requires_form.form,
                )
            )
        if pred.same_presence is not None:
            same_presence.append(set(pred.same_presence))
        if pred.attribute_compatible is not None:
            attribute_pairs.append(
                (
                    pred.attribute_compatible.attribute,
                    pred.attribute_compatible.noun,
                    pred.attribute_compatible.when_declared,
                    pred.attribute_compatible.routes,
                )
            )
        if pred.adverb_verb_compatible is not None:
            adverb_verb_pairs.append(
                (
                    pred.adverb_verb_compatible.adverb,
                    pred.adverb_verb_compatible.verb,
                )
            )
        if pred.modifier_host_compatible is not None:
            modifier_host_pairs.append(
                (
                    pred.modifier_host_compatible.modifier,
                    pred.modifier_host_compatible.host,
                    pred.modifier_host_compatible.object,
                    pred.modifier_host_compatible.host_type,
                    pred.modifier_host_compatible.nominal_host,
                )
            )
        if pred.verb_role_compatible is not None:
            verb_role_requirements.append(
                (
                    pred.verb_role_compatible.verb,
                    tuple(pred.verb_role_compatible.roles),
                    pred.verb_role_compatible.verb_cat,
                    pred.verb_role_compatible.role_cat,
                    pred.verb_role_compatible.excluded_role_cat,
                    pred.verb_role_compatible.allow_plural_class,
                    pred.verb_role_compatible.allow_unbound_trigger,
                )
            )
        if pred.verb_roles_compatible is not None:
            verb_selectional_requirements.append(
                pred.verb_roles_compatible
            )
        if pred.measure_holder_compatible is not None:
            measure_holder_requirements.append(pred.measure_holder_compatible)
    return (
        same,
        same_surface,
        same_number,
        number_compatible,
        polarity_compatible,
        distinct,
        category_nonoverlap,
        category_containment,
        distinct_owner,
        bound_type_requirements,
        bound_category_requirements,
        bound_category_exclusions,
        category_bound_requirements,
        bound_form_requirements,
        same_presence,
        _distinct_measure_groups(rule),
        attribute_pairs,
        adverb_verb_pairs,
        modifier_host_pairs,
        verb_role_requirements,
        verb_selectional_requirements,
        measure_holder_requirements,
        slot_category_exclusions,
        _absent_categories(rule),
    )


def _allowed_fillers(
    token: MatchToken,
    domain: list[_Filler],
    chosen: dict[str, _Filler],
    reg: Registry,
    fixtures: _Fixtures,
    locked_bindings: dict[str, str],
    identity_bindings: dict[str, str],
    locked_fillers: dict[str, _Filler],
    same_groups: list[set[str]],
    same_number_groups: list[set[str]],
    distinct_groups: list[set[str]],
    category_nonoverlap_groups: list[set[str]],
    distinct_owner_groups: list[set[str]],
    distinct_measure_groups: tuple[tuple[str, ...], ...],
    attribute_pairs: list[tuple[str, str, bool, tuple[str, ...]]],
    adverb_verb_pairs: list[tuple[str, str]],
    tokens_by_slot: dict[str, MatchToken],
    active_slots: set[str],
    slot_category_exclusions: list[tuple[str, str]],
    absent_categories: tuple[str, ...],
    modifier_host_pairs: (
        list[tuple[str, str, str | None, str, str | None]]
        | list[tuple[str, str, str | None]]
        | tuple[tuple[str, str, str | None, str, str | None] | tuple[str, str, str | None], ...]
    ) = (),
    proportional_delta_requirements: tuple[tuple[str, str, str], ...] = (),
    number_compatible_groups: list[set[str]] | tuple[set[str], ...] = (),
    polarity_compatible_groups: (
        list[tuple[tuple[str, str], ...]]
        | tuple[tuple[tuple[str, str], ...], ...]
    ) = (),
    bound_type_requirements: (
        list[tuple[str, str, str]] | tuple[tuple[str, str, str], ...]
    ) = (),
    bound_category_requirements: (
        list[tuple[str, str, str, bool, str | None]]
        | list[tuple[str, str, str, bool]]
        | tuple[tuple[str, str, str, bool, str | None] | tuple[str, str, str, bool], ...]
    ) = (),
    bound_category_exclusions: (
        list[tuple[str, str, str]] | tuple[tuple[str, str, str], ...]
    ) = (),
    category_bound_requirements: (
        list[tuple[str, str, str]] | tuple[tuple[str, str, str], ...]
    ) = (),
    bound_form_requirements: (
        list[tuple[str, str, str]] | tuple[tuple[str, str, str], ...]
    ) = (),
    verb_role_requirements: (
        list[
            tuple[
                str,
                tuple[str, ...],
                str,
                str | None,
                str | None,
                bool,
                bool,
            ]
        ]
        | tuple[
            tuple[
                str,
                tuple[str, ...],
                str,
                str | None,
                str | None,
                bool,
                bool,
            ],
            ...,
        ]
    ) = (),
    verb_selectional_requirements: (
        list[VerbRolesCompatibilityPredicate]
        | tuple[VerbRolesCompatibilityPredicate, ...]
    ) = (),
    measure_holder_requirements: Sequence[MeasureHolderCompatibilityPredicate] = (),
    category_membership_requirements: (
        tuple[tuple[tuple[str, ...], str], ...]
        | list[tuple[tuple[str, ...], str]]
    ) = (),
    entity_owner_distinctions: tuple[tuple[str, str], ...] = (),
    domain_for: Callable[[MatchToken], list[_Filler]] | None = None,
    same_surface_groups: (
        list[set[str]] | tuple[set[str], ...]
    ) = (),
    category_containment_requirements: (
        list[tuple[str, tuple[str, ...]]]
        | tuple[tuple[str, tuple[str, ...]], ...]
    ) = (),
    owner_match_requirements: tuple[tuple[str, str], ...] = (),
    qualifier_match_requirements: tuple[tuple[str, str], ...] = (),
    reference_bindings: tuple[tuple[str, str], ...] = (),
    partitive_pairs: tuple[tuple[str, str, bool], ...] = (),
    distinct_attribute_requirements: tuple[tuple[tuple[str, ...], str], ...] = (),
    smaller_unit_pairs: tuple[tuple[str, str], ...] = (),
    subsets: tuple[list[str], ...] = (),
    whole_partitions: tuple[tuple[str, str, str], ...] = (),
    whole_products: tuple[tuple[str, str], ...] = (),
    less_than_pairs: tuple[tuple[str, str], ...] = (),
    unbound_category_requirements: tuple[tuple[str, str, str], ...] = (),
    preceding_is_possessive: bool = False,
) -> list[_Filler]:
    candidate_domain = domain_for or (
        lambda candidate: _domain(candidate, reg, fixtures)
    )
    domain = [
        filler
        for filler in domain
        if _outside_categories(filler, absent_categories, reg)
    ]
    if token.slot is None:
        return domain
    if token.slot in chosen:
        return [chosen[token.slot]]
    domain = _agreement_domain(token, domain, reg, same_number_groups)

    # Exact locks are known even when their token follows this one. Reuse the
    # lock's lemma and agreement features while leaving linked surfaces free.
    known_bindings = locked_fillers | chosen if locked_fillers else chosen
    required_identities = {
        known_bindings[name].identity
        for group in same_groups
        if token.slot in group
        for name in group
        if name != token.slot and name in known_bindings
    }
    required_surfaces = {
        chosen[name].surface.casefold()
        for group in same_surface_groups
        if token.slot in group
        for name in group
        if name in chosen
    }
    forbidden_identities = {
        chosen[name].identity
        for group in distinct_groups
        if token.slot in group
        for name in group
        if name in chosen
    }
    # An identity-only lock can still choose any of the lemma's inflections.
    number_bindings = chosen
    if locked_bindings:
        number_bindings = {
            name: locked_fillers[name] for name in locked_bindings.keys() & locked_fillers.keys()
        } | chosen
    required_numbers = {
        number_bindings[name].number
        for group in same_number_groups
        if token.slot in group
        for name in group
        if name != token.slot and name in number_bindings and number_bindings[name].number is not None
    }
    needs_number = any(
        token.slot in group for group in same_number_groups
    )
    compatible_numbers = {
        number_bindings[name].number
        for group in number_compatible_groups
        if token.slot in group
        for name in group
        if name != token.slot and name in number_bindings and number_bindings[name].number is not None
    }
    # The determiner is already realized by its own slot. Preserve the
    # required owner's identity while rendering just the owned noun head.
    # Otherwise a matched-owner filler would produce "her Aven's noun".
    if preceding_is_possessive and token.possessed:
        owners = {chosen[owner].identity for owner, possessed in owner_match_requirements
                  if possessed == token.slot and owner in chosen}
        matched_domain = [
            replace(filler, surface=(
                reg.singular_to_plural.get(filler.identity, filler.identity)
                if filler.number == "plural" else filler.identity
            ))
            for filler in domain
            if filler.owner in owners
        ] if owners else []
        if matched_domain:
            domain = matched_domain
        else:
            seen_heads: set[tuple[str, str | None, str]] = set()
            stripped = []
            for filler in domain:
                head_surface = (
                    reg.singular_to_plural.get(filler.identity, filler.identity)
                    if filler.number == "plural" else filler.identity
                )
                key = (filler.identity, filler.number, head_surface)
                if key not in seen_heads:
                    seen_heads.add(key)
                    stripped.append(replace(filler, surface=head_surface, owner=None))
            domain = stripped
    forbidden_owners = {
        chosen[name].owner
        for group in distinct_owner_groups
        if token.slot in group
        for name in group
        if name in chosen
    }
    forbidden_measure_keys = {
        _measure_key(known)
        for group in distinct_measure_groups
        if token.slot in group
        for name in group
        if name != token.slot
        if (known := chosen.get(name) or locked_fillers.get(name)) is not None
    }

    def owner_matches(filler):
        if not owner_match_requirements:
            return True
        def value(name):
            return filler if name == token.slot else chosen.get(name)
        return all(
            value(owner) is None
            or value(possessed) is None
            or value(possessed).owner == value(owner).identity
            or (
                value(possessed).owner is None
                and _filler_in_category(value(owner), "possessive_determiner", reg)
            )
            for owner, possessed in owner_match_requirements
        )

    def qualifier_matches(filler):
        if not qualifier_match_requirements:
            return True
        def value(name):
            return filler if name == token.slot else chosen.get(name)
        return all(
            value(qual) is None
            or value(qualified) is None
            or value(qualified).qualifier == value(qual).identity
            for qual, qualified in qualifier_match_requirements
        )

    def references_match(filler):
        if not reference_bindings:
            return True
        from ..kernel.reference_bindings import (
            _noun_allowed_paradigms,
            anaphoric_forms_agree,
        )
        def value(name):
            return filler if name == token.slot else chosen.get(name)
        for target_name in {target for _, target in reference_bindings}:
            target = value(target_name.removesuffix(".owner"))
            if target is None:
                continue
            if target_name.endswith(".owner"):
                if not target.owner:
                    return False
                target = _Filler(surface=target.owner, identity=target.owner, kind="name")
            target_form = getattr(
                reg.lexicon.get(target.surface.casefold()),
                "anaphoric_form",
                None,
            )
            forms = [target.surface] if target_form is not None else []
            for source, target_slot in reference_bindings:
                if target_slot != target_name or (known := value(source)) is None:
                    continue
                if known.kind == "name":
                    if known.identity != target.identity:
                        return False
                else:
                    forms.append(known.surface)
            if target.kind == "name":
                candidate_numbers: tuple[str | None, ...] = ("singular",)
            elif target.number is not None:
                candidate_numbers = (target.number,)
            elif target_form is not None:
                candidate_numbers = tuple(target_form.referent_numbers)
            else:
                candidate_numbers = (None,)
            allowed_paradigms = (
                None
                if target.kind == "name" or target_form is not None
                else _noun_allowed_paradigms(target.identity, reg)
            )
            if forms and not any(
                anaphoric_forms_agree(
                    forms, num, reg, allowed_paradigms=allowed_paradigms
                )
                for num in candidate_numbers
            ):
                return False
            if token.slot == target_name and (
                target_form is not None or allowed_paradigms is not None
            ):
                for source, target_slot in reference_bindings:
                    if target_slot != target_name or value(source) is not None:
                        continue
                    source_token = tokens_by_slot.get(source)
                    if source not in active_slots or source_token is None:
                        continue
                    if not any(
                        any(
                            anaphoric_forms_agree(
                                [*forms, candidate.surface],
                                num,
                                reg,
                                allowed_paradigms=allowed_paradigms,
                            )
                            for num in candidate_numbers
                        )
                        for candidate in candidate_domain(source_token)
                        if _outside_categories(candidate, absent_categories, reg)
                        and _outside_slot_categories(
                            candidate,
                            source,
                            slot_category_exclusions,
                            reg,
                        )
                    ):
                        return False
        return True

    def satisfies_required_type(
        filler: _Filler, required_type: str
    ) -> bool:
        # The reader also accepts a resolved pronoun in a name slot.
        # Only replay with the supporting sentences can prove resolution.
        if required_type == "name" and filler.kind == "pronoun":
            return True
        if required_type in {"name", "proper_name"}:
            return filler.kind == "name"
        if required_type in {"noun", "common_noun"}:
            return filler.kind == "noun"
        if required_type in {"multiplier", "nonunit_multiplier"}:
            value = reg.multipliers.get(filler.identity)
            return value is not None and (
                required_type == "multiplier" or float(value) != 1.0
            )
        return True

    required_types = {
        required_type
        for bound_slot, target_slot, required_type
        in bound_type_requirements
        if token.slot == target_slot and (bound_slot in chosen or bound_slot == token.slot)
    }

    identity_domains: dict[str, set[str]] = {}
    # Scope the index to this choice of branch, profile and locked arguments.
    # Counts, order and RNG draws remain in the original realization domain.
    partners: dict[tuple[str, bool, bool], set[str]] = {}

    @lru_cache(maxsize=4096)
    def attribute_allowed(attribute, noun, when_declared, routes):
        return reg.attribute_applies_to(attribute, noun, when_declared=when_declared, routes=routes)

    verbal_object_frames: dict[tuple[str, str], tuple[tuple[str, str, bool], ...]] = {}

    holder_compatibility_memo = {}
    lexical_holder_domains = {}

    def lexical_holder_domain(
        name, *, measure_categories=(), require_holder_boundary=False
    ):
        # These existential checks use lexical identities and name eligibility,
        # never amounts, owners or modifiers. Keep the full realization domain
        # elsewhere; repeated counts must not multiply this compatibility join.
        key = (name, measure_categories, require_holder_boundary)
        if key not in lexical_holder_domains:
            unique = {}
            for candidate in candidate_domain(tokens_by_slot[name]):
                if (not _outside_categories(candidate, absent_categories, reg)
                        or not _outside_slot_categories(candidate, name, slot_category_exclusions, reg)):
                    continue
                signature = (candidate.identity, candidate.kind,
                             tuple(_filler_in_category(candidate, category, reg)
                                   for category in measure_categories))
                unique.setdefault(signature, candidate)
            candidates = list(unique.values())
            if require_holder_boundary:
                # A strict lexical holder needs a measure with a declared
                # relationship. Eliminate impossible measures once per slot.
                candidates = [candidate for candidate in candidates
                              if reg.measure_has_holder_boundary(candidate.identity)]
            lexical_holder_domains[key] = candidates
        return lexical_holder_domains[key]

    def compatible(filler: _Filler) -> bool:
        def known_filler(name: str) -> _Filler | None:
            return chosen.get(name) or locked_fillers.get(name)

        def known_identity(name: str) -> str | None:
            known = known_filler(name)
            if known is not None:
                return known.identity
            identity = identity_bindings.get(name)
            if identity is not None:
                return identity.casefold()
            surface = locked_bindings.get(name)
            if surface is None:
                return None
            fold = surface.casefold()
            return reg.plural_to_singular.get(
                fold, reg.verb_lemmas.get(fold, fold)
            )

        def possible_identities(name: str) -> set[str]:
            if name in identity_domains:
                return identity_domains[name]
            known = known_identity(name)
            if known is not None:
                return {known}
            other = tokens_by_slot.get(name)
            if other is None or name not in active_slots:
                return set()
            identities = {
                candidate.identity
                for candidate in candidate_domain(other)
                if _outside_categories(candidate, absent_categories, reg)
                and _outside_slot_categories(
                    candidate,
                    name,
                    slot_category_exclusions,
                    reg,
                )
            }
            identity_domains[name] = identities
            return identities

        def has_partner(word: str, slot: str, *, measure: bool, qualified: bool = False) -> bool:
            key = slot, measure, qualified
            if key not in partners:
                if qualified:
                    candidates = {f.qualifier for f in candidate_domain(tokens_by_slot[slot]) if f.qualifier}
                else:
                    candidates = possible_identities(slot)
                partners[key] = {
                    category for candidate in candidates
                    for category in reg.partitive_categories(candidate, measure=not measure)
                }
            return not partners[key].isdisjoint(reg.partitive_categories(word, measure=measure))

        # Surface agreement must be feasible in every still-unfilled sibling
        # domain, not merely checked after an earlier random choice. Without
        # this forward check, a possessive slot could repeatedly select a form
        # that has no corresponding object-pronoun surface and waste the whole
        # deterministic attempt.
        for group in same_surface_groups:
            if token.slot not in group:
                continue
            desired = filler.surface.casefold()
            for other_name in group - {token.slot}:
                other = known_filler(other_name)
                if other is not None:
                    if other.surface.casefold() != desired:
                        return False
                    continue
                other_token = tokens_by_slot.get(other_name)
                if other_name not in active_slots or other_token is None:
                    return False
                if not any(
                    candidate.surface.casefold() == desired
                    for candidate in candidate_domain(other_token)
                    if _outside_categories(
                        candidate, absent_categories, reg
                    )
                    and _outside_slot_categories(
                        candidate,
                        other_name,
                        slot_category_exclusions,
                        reg,
                    )
                ):
                    return False

        for entity_name, possessed_name in entity_owner_distinctions:
            if token.slot == entity_name:
                possessed = known_filler(possessed_name)
                if (
                    possessed is not None
                    and possessed.owner == filler.identity
                ):
                    return False
            if token.slot == possessed_name:
                entity = known_filler(entity_name)
                if (
                    entity is not None
                    and filler.owner == entity.identity
                ):
                    return False

        for source_slot, category, required_slot in (
            category_bound_requirements
        ):
            if (
                token.slot == source_slot
                and required_slot not in active_slots
                and _filler_in_category(filler, category, reg)
            ):
                return False

        for unbound_slot, target_slot, category in (
            unbound_category_requirements
        ):
            if (
                token.slot == target_slot
                and unbound_slot not in active_slots
                and not reg.word_in_category(
                    filler.surface.casefold(), category
                )
            ):
                return False

        for group, attr in distinct_attribute_requirements:
            if token.slot not in group:
                continue
            attr_val = reg.attribute_value(filler.identity, attr)
            if attr_val is None:
                continue
            for other_name in group:
                if other_name == token.slot:
                    continue
                other = known_filler(other_name)
                if other is not None:
                    other_val = reg.attribute_value(other.identity, attr)
                    if other_val is not None and other_val == attr_val:
                        return False

        for smaller_slot, larger_slot in smaller_unit_pairs:
            if token.slot == smaller_slot:
                other = known_filler(larger_slot)
                if other is not None:
                    factor = reg.unit_conversion_factor(
                        other.identity, filler.identity, allow_cadence=True
                    )
                    if factor is None or factor <= 1.0:
                        return False
                    if filler.value is not None and filler.value > factor:
                        return False
                elif (larger_token := tokens_by_slot.get(larger_slot)) is not None:
                    larger_domain = candidate_domain(larger_token)
                    if larger_domain and not any(
                        (
                            f := reg.unit_conversion_factor(
                                cand.identity, filler.identity, allow_cadence=True
                            )
                        )
                        is not None
                        and f > 1.0
                        and (filler.value is None or filler.value <= f)
                        for cand in larger_domain
                    ):
                        return False
            elif token.slot == larger_slot:
                other = known_filler(smaller_slot)
                if other is not None:
                    factor = reg.unit_conversion_factor(
                        filler.identity, other.identity, allow_cadence=True
                    )
                    if factor is None or factor <= 1.0:
                        return False
                    if other.value is not None and other.value > factor:
                        return False

        for subset in subsets:
            if token.slot in subset:
                terms = [filler if name == token.slot else known_filler(name) for name in subset]
                if all(terms) and not subset_counts(*(term.value for term in terms)):
                    return False
        for partition in whole_partitions:
            if token.slot in partition:
                values = []
                for name in partition:
                    part = filler if name == token.slot else known_filler(name)
                    if part is None:
                        break
                    values.append(part.value)
                if values and not whole_partition(*values):
                    return False
        for pair in whole_products:
            if token.slot in pair:
                other_slot = pair[1] if token.slot == pair[0] else pair[0]
                other = known_filler(other_slot)
                if other is not None and not whole_product(filler.value, other.value):
                    return False
        if less_than_pairs:
            def _filler_order_value(item: _Filler) -> float | None:
                if item.value is not None:
                    return float(item.value)
                for key in (item.qualifier, item.identity, item.surface.casefold()):
                    if key:
                        idx = reg.attrs.get(key, {}).get("ordinal_index")
                        if isinstance(idx, (int, float)):
                            return float(idx)
                return None

            for left_slot, right_slot in less_than_pairs:
                if token.slot == left_slot:
                    left_val = _filler_order_value(filler)
                    if left_val is None:
                        return False
                    other = known_filler(right_slot)
                    if other is not None:
                        right_val = _filler_order_value(other)
                        if right_val is None or not (left_val < right_val):
                            return False
                    elif (right_token := tokens_by_slot.get(right_slot)) is not None:
                        right_vals = [
                            v for cand in candidate_domain(right_token)
                            if (v := _filler_order_value(cand)) is not None
                        ]
                        if right_vals and not any(left_val < v for v in right_vals):
                            return False
                elif token.slot == right_slot:
                    right_val = _filler_order_value(filler)
                    if right_val is None:
                        return False
                    other = known_filler(left_slot)
                    if other is not None:
                        left_val = _filler_order_value(other)
                        if left_val is None or not (left_val < right_val):
                            return False
                    elif (left_token := tokens_by_slot.get(left_slot)) is not None:
                        left_vals = [
                            v for cand in candidate_domain(left_token)
                            if (v := _filler_order_value(cand)) is not None
                        ]
                        if left_vals and not any(v < right_val for v in left_vals):
                            return False

        for group in category_nonoverlap_groups:
            if token.slot not in group:
                continue
            for other_name in group - {token.slot}:
                other = known_filler(other_name)
                if (
                    other is not None
                    and _filler_categories_overlap(filler, other, reg)
                ):
                    return False

        for collection_name, member_names in category_containment_requirements:
            if token.slot not in {collection_name, *member_names}:
                continue
            if token.slot == collection_name:
                for member_name in member_names:
                    member = known_filler(member_name)
                    if member is not None:
                        if not _filler_category_term_contains(
                            filler, member, reg
                        ):
                            return False
                        continue
                    if member_name not in active_slots:
                        return False
                    member_token = tokens_by_slot.get(member_name)
                    if member_token is None or not any(
                        _filler_category_term_contains(filler, candidate, reg)
                        for candidate in candidate_domain(member_token)
                        if _outside_categories(
                            candidate, absent_categories, reg
                        )
                        and _outside_slot_categories(
                            candidate,
                            member_name,
                            slot_category_exclusions,
                            reg,
                        )
                    ):
                        return False
                continue
            collection = known_filler(collection_name)
            if collection is not None:
                if not _filler_category_term_contains(collection, filler, reg):
                    return False
                continue
            if collection_name not in active_slots:
                return False
            collection_token = tokens_by_slot.get(collection_name)
            if collection_token is None or not any(
                _filler_category_term_contains(candidate, filler, reg)
                for candidate in candidate_domain(collection_token)
                if _outside_categories(candidate, absent_categories, reg)
                and _outside_slot_categories(
                    candidate,
                    collection_name,
                    slot_category_exclusions,
                    reg,
                )
            ):
                return False

        for group, category in category_membership_requirements:
            if token.slot not in group:
                continue
            desired = _filler_in_category(filler, category, reg)
            for other_name in group:
                if other_name == token.slot:
                    continue
                other = known_filler(other_name)
                if other is not None:
                    if _filler_in_category(other, category, reg) != desired:
                        return False
                    continue
                # The reader compares the members actually present in this branch.
                if other_name not in active_slots:
                    continue
                other_token = tokens_by_slot.get(other_name)
                if other_token is None or not any(
                    _filler_in_category(candidate, category, reg) == desired
                    for candidate in candidate_domain(other_token)
                    if _outside_categories(
                        candidate, absent_categories, reg
                    )
                    and _outside_slot_categories(
                        candidate,
                        other_name,
                        slot_category_exclusions,
                        reg,
                    )
                ):
                    return False

        for attribute_name, noun_name, when_declared, routes in attribute_pairs:
            noun = known_identity(noun_name)
            attribute = known_identity(attribute_name)
            if token.slot == attribute_name and noun is not None:
                if not attribute_allowed(
                    filler.identity, noun, when_declared=when_declared, routes=routes
                ):
                    return False
            if (
                token.slot == attribute_name
                and noun is None
                and noun_name in active_slots
                and not any(
                    attribute_allowed(filler.identity, candidate, when_declared=when_declared, routes=routes)
                    for candidate in possible_identities(noun_name)
                )
            ):
                return False
            if token.slot == noun_name and attribute is not None:
                if not attribute_allowed(
                    attribute, filler.identity, when_declared=when_declared, routes=routes
                ):
                    return False
            if (
                token.slot == noun_name
                and attribute is None
                and attribute_name in active_slots
                and not any(
                    attribute_allowed(candidate, filler.identity, when_declared=when_declared, routes=routes)
                    for candidate in possible_identities(attribute_name)
                )
            ):
                return False
        for measure_name, substance_name, use_qualifier in partitive_pairs:
            if token.slot not in (measure_name, substance_name):
                continue
            head = known_filler(measure_name)
            measure = (head.qualifier if head else None) if use_qualifier else known_identity(measure_name)
            unit = (filler.qualifier or "") if use_qualifier else filler.identity
            substance = known_identity(substance_name)
            if token.slot == measure_name and substance is not None:
                if not reg.partitive_applies_to(unit, substance):
                    return False
            if (
                token.slot == measure_name
                and substance is None
                and substance_name in active_slots
                and not has_partner(unit, substance_name, measure=True)
            ):
                return False
            if token.slot == substance_name and measure is not None:
                if not reg.partitive_applies_to(measure, filler.identity):
                    return False
            if (
                token.slot == substance_name
                and measure is None
                and measure_name in active_slots
                and not has_partner(filler.identity, measure_name, measure=False, qualified=use_qualifier)
            ):
                return False
        for adverb_name, verb_name in adverb_verb_pairs:
            adverb = known_filler(adverb_name)
            verb = known_filler(verb_name)
            if token.slot == adverb_name and verb is not None:
                if not reg.adverb_applies_to_verb(
                    filler.surface.casefold(), verb.surface.casefold()
                ):
                    return False
            if (
                token.slot == adverb_name
                and verb is None
                and verb_name in active_slots
                and not any(
                    reg.adverb_applies_to_verb(
                        filler.surface.casefold(), candidate.surface.casefold()
                    )
                    for candidate in candidate_domain(tokens_by_slot[verb_name])
                )
            ):
                return False
            if token.slot == verb_name and adverb is not None:
                if not reg.adverb_applies_to_verb(
                    adverb.surface.casefold(), filler.surface.casefold()
                ):
                    return False
            if (
                token.slot == verb_name
                and adverb is None
                and adverb_name in active_slots
                and not any(
                    reg.adverb_applies_to_verb(
                        candidate.surface.casefold(), filler.surface.casefold()
                    )
                    for candidate in candidate_domain(tokens_by_slot[adverb_name])
                )
            ):
                return False
        for modifier_name, host_name, object_name, *host_types in modifier_host_pairs:
            host_type = host_types[0] if host_types else "noun"
            nominal_name = host_types[1] if len(host_types) > 1 else None
            modifier = known_identity(modifier_name)
            host = known_identity(host_name)
            object_ = known_identity(object_name) if object_name is not None else None

            def modifier_host_ok(
                modifier_identity: str,
                host_identity: str,
                object_identity: str | None,
            ) -> bool:
                objects = [object_identity]
                if host_type == "verb" and object_identity is None:
                    if object_name not in active_slots:
                        return False
                    objects = possible_identities(object_name)
                if host_type == "verb":
                    frame_key = (modifier_identity, host_identity)
                    if frame_key not in verbal_object_frames:
                        verbal_object_frames[frame_key] = reg.adposition_object_frames(*frame_key)
                    if any(
                        reg.word_in_category(obj, category)
                        for _, category, _ in verbal_object_frames[frame_key]
                        for obj in objects if obj is not None
                    ):
                        return True
                elif any(reg.modifier_frame_compatible(
                    modifier_identity, host_identity, obj, host_type=host_type
                ) for obj in objects):
                    return True
                if (nominal_name is None or nominal_name not in active_slots
                        or not reg.modifier_has_host_boundary(modifier_identity)):
                    return False
                nominal = filler.identity if token.slot == nominal_name else known_identity(nominal_name)
                nominals = [nominal] if nominal is not None else possible_identities(nominal_name)
                return any(
                    reg.modifier_frame_compatible(modifier_identity, noun, obj)
                    for noun in nominals
                    if reg.modifier_applies_to_host(modifier_identity, noun)
                    for obj in objects
                )

            if (
                token.slot == modifier_name
                and host is not None
                and (host_type == "verb" or object_name is None or object_ is not None)
            ):
                if not modifier_host_ok(filler.identity, host, object_):
                    return False
            if (
                token.slot == modifier_name
                and host is None
                and host_name in active_slots
                and not any(
                    modifier_host_ok(filler.identity, candidate, object_)
                    for candidate in possible_identities(host_name)
                )
            ):
                return False
            if (
                token.slot == host_name
                and modifier is not None
                and (host_type == "verb" or object_name is None or object_ is not None)
            ):
                if not modifier_host_ok(modifier, filler.identity, object_):
                    return False
            if (
                token.slot == host_name
                and modifier is None
                and modifier_name in active_slots
                and not any(
                    modifier_host_ok(candidate, filler.identity, object_)
                    for candidate in possible_identities(modifier_name)
                )
            ):
                return False
            if (
                object_name is not None
                and token.slot == object_name
                and modifier is not None
                and host is not None
                and not modifier_host_ok(modifier, host, filler.identity)
            ):
                return False
            if (
                token.slot == nominal_name
                and modifier is not None and host is not None
                and not modifier_host_ok(modifier, host, object_)
            ):
                return False
        for fraction_name, direction_name, direction_category in (
            proportional_delta_requirements
        ):
            def delta_ok(
                fraction: _Filler, direction: _Filler
            ) -> bool:
                polarity = _scoped_filler_polarity(
                    direction, direction_category, reg
                )
                return proportional_delta_is_compatible(
                    fraction.value, polarity
                )

            if token.slot == fraction_name:
                direction = known_filler(direction_name)
                if direction is not None and not delta_ok(filler, direction):
                    return False
                if (
                    direction is None
                    and direction_name in active_slots
                    and not any(
                        delta_ok(filler, candidate)
                        for candidate in candidate_domain(
                            tokens_by_slot[direction_name]
                        )
                        if _outside_categories(
                            candidate, absent_categories, reg
                        )
                        and _outside_slot_categories(
                            candidate,
                            direction_name,
                            slot_category_exclusions,
                            reg,
                        )
                    )
                ):
                    return False
            if token.slot == direction_name:
                fraction = known_filler(fraction_name)
                if fraction is not None and not delta_ok(fraction, filler):
                    return False
        for (
            verb_name,
            role_names,
            verb_category,
            role_category,
            excluded_role_category,
            allow_plural_class,
            _allow_unbound_trigger,
        ) in verb_role_requirements:
            def role_ok(verb: _Filler, role: _Filler) -> bool:
                if not _filler_in_category(verb, verb_category, reg):
                    return True
                if role_category is not None:
                    return (
                        role.kind == "name"
                        or (
                            allow_plural_class
                            and role.number == "plural"
                        )
                        or _filler_in_category(
                            role, role_category, reg
                        )
                    )
                assert excluded_role_category is not None
                return not _filler_in_category(
                    role, excluded_role_category, reg
                )

            if token.slot == verb_name:
                for role_name in role_names:
                    role = known_filler(role_name)
                    if role is not None and not role_ok(filler, role):
                        return False
                    if (
                        role is None
                        and role_name in active_slots
                        and not any(
                            role_ok(filler, candidate)
                            for candidate in candidate_domain(
                                tokens_by_slot[role_name]
                            )
                            if _outside_categories(
                                candidate, absent_categories, reg
                            )
                            and _outside_slot_categories(
                                candidate,
                                role_name,
                                slot_category_exclusions,
                                reg,
                            )
                        )
                    ):
                        return False
            if token.slot in role_names:
                verb = known_filler(verb_name)
                if verb is not None and not role_ok(verb, filler):
                    return False
        for compatibility in verb_selectional_requirements:
            mapped_slots = {
                slot
                for slots in compatibility.roles.values()
                for slot in slots
            }
            if token.slot != compatibility.verb and token.slot not in mapped_slots:
                continue
            assignments = {
                role_slot: known
                for role_slot in mapped_slots
                if (
                    known := (
                        filler
                        if token.slot == role_slot
                        else known_filler(role_slot)
                    )
                )
                is not None
            }
            if token.slot == compatibility.verb:
                if not _selectional_assignment_compatible(
                    filler, assignments, compatibility, reg
                ):
                    return False
                continue
            verb = known_filler(compatibility.verb)
            if verb is not None:
                if not _selectional_assignment_compatible(
                    verb, assignments, compatibility, reg
                ):
                    return False
                continue
            verb_token = tokens_by_slot.get(compatibility.verb)
            if verb_token is None or not any(
                _selectional_assignment_compatible(
                    candidate, assignments, compatibility, reg
                )
                for candidate in candidate_domain(verb_token)
                if _outside_categories(candidate, absent_categories, reg)
                and _outside_slot_categories(
                    candidate,
                    compatibility.verb,
                    slot_category_exclusions,
                    reg,
                )
            ):
                return False
        for compatibility in measure_holder_requirements:
            measure_name = compatibility.measure_slot(active_slots)
            attribute_name = compatibility.attribute
            holder_names = compatibility.holders
            allow_proper_name = compatibility.allow_proper_name
            proper_name_measure_categories = tuple(compatibility.proper_name_measure_categories)
            when_declared = compatibility.when_declared

            def holder_ok(
                measure: _Filler,
                holder: _Filler,
                attribute: _Filler | None,
            ) -> bool:
                return _measure_holder_assignment_compatible(
                    measure, holder, attribute, allow_proper_name=allow_proper_name,
                    proper_name_measure_categories=proper_name_measure_categories,
                    when_declared=when_declared, reg=reg, memo=holder_compatibility_memo,
                )

            def possible_attributes(
                current: _Filler | None = None,
            ) -> list[_Filler | None]:
                if attribute_name is None:
                    return [None]
                if token.slot == attribute_name and current is not None:
                    return [current]
                known = known_filler(attribute_name)
                if known is not None:
                    return [known]
                if attribute_name not in active_slots:
                    return []
                return [
                    candidate
                    for candidate in candidate_domain(
                        tokens_by_slot[attribute_name]
                    )
                    if _outside_categories(
                        candidate, absent_categories, reg
                    )
                    and _outside_slot_categories(
                        candidate,
                        attribute_name,
                        slot_category_exclusions,
                        reg,
                    )
                ]

            def compatible_with_any_attribute(
                measure: _Filler,
                holder: _Filler,
                current: _Filler | None = None,
            ) -> bool:
                return any(
                    holder_ok(measure, holder, attribute)
                    for attribute in possible_attributes(current)
                )

            if token.slot == measure_name:
                for holder_name in holder_names:
                    holder = known_filler(holder_name)
                    if holder is not None and not compatible_with_any_attribute(
                        filler, holder
                    ):
                        return False
                    if (
                        holder is None
                        and holder_name in active_slots
                        and not any(
                            compatible_with_any_attribute(filler, candidate)
                            for candidate in lexical_holder_domain(holder_name)
                            if _outside_categories(
                                candidate, absent_categories, reg
                            )
                            and _outside_slot_categories(
                                candidate,
                                holder_name,
                                slot_category_exclusions,
                                reg,
                            )
                        )
                    ):
                        return False
            if token.slot in holder_names:
                measure = known_filler(measure_name)
                if measure is not None and not compatible_with_any_attribute(
                    measure, filler
                ):
                    return False
                if (
                    measure is None
                    and measure_name in active_slots
                    and not any(
                        compatible_with_any_attribute(candidate, filler)
                        for candidate in lexical_holder_domain(
                            measure_name,
                            measure_categories=proper_name_measure_categories,
                            require_holder_boundary=not when_declared and not (
                                allow_proper_name and filler.kind == "name"
                            ),
                        )
                    )
                ):
                    return False
            if token.slot == attribute_name:
                measures = (
                    [known_filler(measure_name)]
                    if known_filler(measure_name) is not None
                    else [
                        candidate
                        for candidate in lexical_holder_domain(
                            measure_name, measure_categories=proper_name_measure_categories)
                        if _outside_categories(
                            candidate, absent_categories, reg
                        )
                        and _outside_slot_categories(
                            candidate,
                            measure_name,
                            slot_category_exclusions,
                            reg,
                        )
                    ]
                )
                for holder_name in holder_names:
                    holder = known_filler(holder_name)
                    holders = (
                        [holder]
                        if holder is not None
                        else [
                            candidate
                            for candidate in lexical_holder_domain(holder_name)
                            if _outside_categories(
                                candidate, absent_categories, reg
                            )
                            and _outside_slot_categories(
                                candidate,
                                holder_name,
                                slot_category_exclusions,
                                reg,
                            )
                        ]
                    )
                    if not any(
                        holder_ok(measure, holder, filler)
                        for measure in measures
                        if measure is not None
                        for holder in holders
                    ):
                        return False
        return True

    def satisfies_conditional_categories(filler: _Filler) -> bool:
        def in_category(
            candidate: _Filler,
            category: str,
            allow_proper_name: bool,
        ) -> bool:
            return (allow_proper_name and candidate.kind == "name") or (
                reg.word_in_category(candidate.surface.casefold(), category)
                or reg.word_in_category(candidate.identity, category)
            )

        for bound_slot, target_slot, category, allow_proper_name, *trigger_categories in bound_category_requirements:
            trigger_category = trigger_categories[0] if trigger_categories else None
            def triggered(candidate: _Filler) -> bool:
                return trigger_category is None or in_category(candidate, trigger_category, False)

            if token.slot == target_slot and bound_slot in active_slots and not in_category(filler, category, allow_proper_name):
                trigger = chosen.get(bound_slot) or locked_fillers.get(bound_slot)
                if bound_slot == token.slot:
                    trigger = filler
                if trigger is not None:
                    if triggered(trigger):
                        return False
                elif trigger_category is None or not any(
                    not triggered(candidate)
                    for candidate in candidate_domain(tokens_by_slot[bound_slot])
                ):
                    return False
            if token.slot == bound_slot and triggered(filler):
                target = chosen.get(target_slot) or locked_fillers.get(target_slot)
                if target is not None and not in_category(target, category, allow_proper_name):
                    return False
        for bound_slot, target_slot, category in bound_category_exclusions:
            if (
                token.slot == target_slot
                and bound_slot in active_slots
                and in_category(filler, category, False)
            ):
                return False
            if token.slot == bound_slot:
                target = chosen.get(target_slot) or locked_fillers.get(
                    target_slot
                )
                if target is not None and in_category(
                    target, category, False
                ):
                    return False
        return True

    def satisfies_conditional_forms(filler: _Filler) -> bool:
        def has_form(candidate: _Filler, form: str) -> bool:
            if form == "bare":
                return is_bare_verb_form(
                    candidate.surface.casefold(), candidate.identity
                )
            return is_finite_verb_form(
                candidate.surface.casefold(), candidate.identity, reg
            )

        for bound_slot, target_slot, form in bound_form_requirements:
            if (
                token.slot == target_slot
                and bound_slot in active_slots
                and not has_form(filler, form)
            ):
                return False
            if token.slot == bound_slot:
                target = chosen.get(target_slot) or locked_fillers.get(
                    target_slot
                )
                if target is not None and not has_form(target, form):
                    return False
                if (
                    target is None
                    and target_slot in active_slots
                    and not any(
                        has_form(candidate, form)
                        for candidate in candidate_domain(
                            tokens_by_slot[target_slot]
                        )
                        if _outside_categories(
                            candidate, absent_categories, reg
                        )
                        and _outside_slot_categories(
                            candidate,
                            target_slot,
                            slot_category_exclusions,
                            reg,
                        )
                    )
                ):
                    return False
        return True

    def satisfies_scoped_polarity(filler: _Filler) -> bool:
        for requirement in polarity_compatible_groups:
            scopes = dict(requirement)
            if token.slot not in scopes:
                continue
            polarities = {
                polarity
                for slot_name, category in requirement
                if (
                    candidate := (
                        filler
                        if slot_name == token.slot
                        else chosen.get(slot_name)
                        or locked_fillers.get(slot_name)
                    )
                )
                is not None
                if (
                    polarity := _scoped_filler_polarity(
                        candidate, category, reg
                    )
                )
                is not None
            }
            if len(polarities) > 1:
                return False
        return True

    return [
        filler
        for filler in domain
        if (
            not required_identities
            or (len(required_identities) == 1 and filler.identity in required_identities)
        )
        and (
            not required_surfaces
            or filler.surface.casefold() in required_surfaces
        )
        and filler.identity not in forbidden_identities
        and (not needs_number or filler.number is not None)
        and (not required_numbers or (len(required_numbers) == 1 and filler.number in required_numbers))
        and (
            filler.number is None
            or not compatible_numbers
            or (len(compatible_numbers) == 1 and filler.number in compatible_numbers)
        )
        and _reference_form_allowed(token, filler, reg, possessive=preceding_is_possessive)
        and filler.owner not in forbidden_owners
        and owner_matches(filler)
        and qualifier_matches(filler)
        and references_match(filler)
        and _measure_key(filler) not in forbidden_measure_keys
        and all(
            satisfies_required_type(filler, required_type)
            for required_type in required_types
        )
        and compatible(filler)
        and satisfies_conditional_categories(filler)
        and satisfies_conditional_forms(filler)
        and satisfies_scoped_polarity(filler)
        and _outside_slot_categories(
            filler,
            token.slot,
            slot_category_exclusions,
            reg,
        )
    ]


