"""Deterministic sampling for supported premise-pattern rules."""

from __future__ import annotations

import hashlib
import random
import re
import secrets
from collections import Counter
from dataclasses import replace
from functools import lru_cache
from math import isclose
from typing import Any, Literal

from ..data.project import Project
from ..data.registry import Registry
from ..numeric import ExactNumber, whole_partition, whole_product
from ..data.schemas import (
    declared_match_tokens,
    GenerationProfile,
    MatchToken,
    PatternRule,
)
from ..kernel.document import run_document
from ..kernel.engine import analyze
from ..kernel.event_evidence import event_id
from ..kernel.joint_totals import compatible_holding, ordered_share
from ..kernel.model import AllocationRatio, GroupTotal, Quantity, Unit, VerbalRelation, _jsonable
from ..kernel.source_coverage import quantity_source_units
from ..kernel.patterns import (
    RuleMatchResult,
    SKIPPABLE_SENSES,
    _slot_value,
    subsumes,
)
from .question_context import compose_question, verify_question
from .candidate import (
    ConsumedUnitSummary,
    GenerationCandidate,
    GenerationMode,
    LexicalRelaxation,
    MatchSummary,
    PremiseSummary,
    reading_context_requirements,
    reading_grammar_deficiencies,
)
from .modifier_frames import ModifierBudget, ModifierFrames, ModifierSearchLimit


from .fillers import (  # noqa: F401
    GENERATOR_VERSION,
    _SUPPORTED_SLOT_TYPES,
    _SUPPORTED_CATEGORY_ROOTS,
    _PUNCTUATION,
    _yaml,
    _CACHE_LOCK,
    _StructuralValues,
    _FixtureCacheKey,
    _DOMAIN_CACHE,
    _BOUNDARY_DOMAIN_CACHE,
    _AVAILABILITY_CACHE,
    _MAX_DOMAIN_CACHE_ENTRIES,
    _FILLER_CACHE,
    _MAX_FILLER_CACHE_ENTRIES,
    _SELECTIONAL_FRAME_CACHE,
    _MAX_AVAILABILITY_CACHE_ENTRIES,
    GenerationError,
    _Filler,
    _filler_in_category,
    _filler_satisfies_selectional_role,
    _selectional_assignment_compatible,
    _filler_categories_overlap,
    _filler_category_term_contains,
    _Fixtures,
    _load_fixtures,
    _load_fixtures_revision,
    _flat_sentence,
    _token_nodes,
    _leaf_tokens,
    _token_blockers,
    _generation_predicates,
    _where_blocker,
    _is_atomic_noun_surface,
    _cache_filler_domain,
    _lexical_fillers,
    _number_fillers,
    _fraction_fillers,
    _counted_fillers,
    _elapsed_time_fillers,
    _possessed_fillers,
    _qualified_fillers,
    _counted_qualified_fillers,
    _attributive_counted_fillers,
    _raw_domain,
    _expected_indefinite_article,
    _qualify_domain,
    _domain,
    _locked_number_fillers,
    _broader_lexical_domain,
)
from .constraints import (  # noqa: F401
    _absent_categories,
    _outside_categories,
    _known_category_requirements_allow,
    _slot_category_exclusions,
    _entity_owner_distinctions,
    _outside_slot_categories,
    _unbound_optional_paths,
    _measure_key,
    _proper_name_measure_allowed,
    _measure_holder_assignment_compatible,
    _scoped_filler_polarity,
    _proportional_delta_requirements,
    _distinct_measure_groups,
    _category_membership_requirements,
    _category_membership_assignment_exists,
    _measure_assignment_exists,
    _measure_key_assignment_exists,
    _resolve_locked_fillers,
    _rule_blockers,
    list_rule_availability,
    _constraint_groups,
    _allowed_fillers,
)
from .explain import (  # noqa: F401
    _bindings,
    _source_json,
    _rule_token_source,
    _dedupe_sources,
    _slot_units,
    _unit_lemma,
    _lexical_sources,
    _counted_lexical_sources,
    _possessed_sources,
    _included_category_sources,
    _category_evidence,
    _attribute_compatibility_evidence,
    _adverb_verb_compatibility_evidence,
    _measure_holder_compatibility_evidence,
    _numeric_sources,
    _token_expression,
    _token_reason,
    _WHERE_FIELDS,
    _where_expression,
    _where_reason,
    _explain_candidate,
)


class _OptionalBindingConflict(GenerationError):
    """Requested structure contradicts an omitted branch before sampling."""


def _author_preferences(rule: PatternRule, locks: dict[str, str]) -> PatternRule:
    """A supplied surface is not a random choice. Keep all reader constraints."""
    predicates = []
    for pred in rule.generation_where:
        gate = pred.bound_requires_category
        if gate and gate.slot in locks:
            continue
        if pred.unbound:
            remaining = [name for name in pred.unbound if name not in locks]
            if not remaining:
                continue
            pred = pred.model_copy(update={"unbound": remaining})
        predicates.append(pred)

    def surface(token):
        if token.opt:
            return token.model_copy(update={"opt": [surface(t) for t in token.opt]})
        if token.slot in locks and token.generation_forms:
            # A declared compound may depend on the sampled morphology.
            # Only widen the domain for a different lock.
            if locks[token.slot].casefold() in {form.casefold() for form in token.generation_forms}:
                return token
            token = token.model_copy(update={"generation_forms": None})
        if token.slot in locks and token.generation_currency_symbol:
            token = token.model_copy(update={"generation_currency_symbol": False})
        if token.slot in locks and token.generation_word_count:
            token = token.model_copy(update={"generation_word_count": False})
        if (token.slot in locks and token.generation_referential and not token.referential
                and " " not in locks[token.slot]):
            # An exact bare head overrides a sampled article only where
            # the reader already admits an undetermined head.
            token = token.model_copy(update={
                "generation_referential": False, "generation_indefinite": False,
            })
        if token.slot in locks and (token.generation_number or token.generation_positive_count):
            token = token.model_copy(update={"generation_number": None, "generation_positive_count": False})
        if token.slot not in locks or not (token.fraction_positive or token.type == "ratio") or not token.generation_proper_fraction:
            return token
        # A reader may accept a positive ratio above one, or a bare
        # denominator. Its own fraction bounds and morphology still apply.
        return token.model_copy(update={
            "generation_proper_fraction": False,
            "generation_explicit_unit_fraction": (
                token.generation_explicit_unit_fraction and " " in locks[token.slot]
            ),
        })

    return rule.model_copy(update={
        "generation_where": predicates,
        "match": {"sentence": [surface(t) for t in rule.match["sentence"]]},
    })


def _realize(
    rule: PatternRule,
    reg: Registry,
    fixtures: _Fixtures,
    rng: random.Random,
    *,
    locked_bindings: dict[str, str] | None = None,
    identity_bindings: dict[str, str] | None = None,
    excluded_bindings: dict[str, str] | None = None,
    category_membership_bindings: dict[str, list[tuple[str, bool]]] | None = None,
    integral_shares: dict[str, float] | None = None,
    qualifier_bindings: dict[str, str] | None = None,
    generation_mode: GenerationMode = "strict",
    structural_target: str | None = None,
    optional_choices_required: dict[tuple[int, ...], bool] | None = None,
    modifier_search: dict[str, ModifierFrames] | None = None,
    modifier_budget: ModifierBudget | None = None,
) -> tuple[
    str,
    dict[str, str],
    dict[tuple[int, ...], bool],
    tuple[LexicalRelaxation, ...],
]:
    seq = _flat_sentence(rule)
    assert seq is not None
    locked_bindings = locked_bindings or {}
    identity_bindings = identity_bindings or {}
    excluded_bindings = excluded_bindings or {}
    category_membership_bindings = category_membership_bindings or {}
    (
        same_groups,
        same_surface_groups,
        same_number_groups,
        number_compatible_groups,
        polarity_compatible_groups,
        distinct_groups,
        category_nonoverlap_groups,
        category_containment_requirements,
        distinct_owner_groups,
        bound_type_requirements,
        bound_category_requirements,
        bound_category_exclusions,
        category_bound_requirements,
        bound_form_requirements,
        same_presence_groups,
        distinct_measure_groups,
        attribute_pairs,
        adverb_verb_pairs,
        modifier_host_pairs,
        verb_role_requirements,
        verb_selectional_requirements,
        measure_holder_requirements,
        slot_category_exclusions,
        absent_categories,
    ) = _constraint_groups(rule)
    owner_match_requirements = tuple(
        (p.owner_matches.owner, p.owner_matches.possessed)
        for p in _generation_predicates(rule) if p.owner_matches is not None
    )
    qualifier_match_requirements = tuple(
        (p.qualifier_matches.qualifier, p.qualifier_matches.qualified)
        for p in _generation_predicates(rule) if p.qualifier_matches is not None
    )
    partitive_pairs = tuple(
        (p.partitive_compatible.measure, p.partitive_compatible.substance, p.partitive_compatible.use_qualifier)
        for p in _generation_predicates(rule) if p.partitive_compatible is not None
    )
    distinct_attribute_requirements = tuple(
        (tuple(p.distinct_attribute.slots), p.distinct_attribute.attr)
        for p in _generation_predicates(rule) if p.distinct_attribute is not None
    )
    smaller_unit_pairs = tuple(
        (p.smaller_unit[0], p.smaller_unit[1])
        for p in _generation_predicates(rule) if p.smaller_unit is not None
    )
    subsets = tuple(p.subset_counts for p in _generation_predicates(rule) if p.subset_counts)
    whole_partitions = tuple(p.whole_partition for p in _generation_predicates(rule)
                             if p.whole_partition is not None)
    whole_products = tuple(p.whole_product for p in _generation_predicates(rule)
                           if p.whole_product is not None)
    less_than_pairs = tuple(
        (p.less_than[0], p.less_than[1])
        for p in _generation_predicates(rule) if p.less_than is not None
    )
    unbound_category_requirements = tuple(
        (
            p.unbound_requires_category.unbound,
            p.unbound_requires_category.slot,
            p.unbound_requires_category.cat,
        )
        for p in _generation_predicates(rule)
        if p.unbound_requires_category is not None
    )
    unbound_optional_paths = _unbound_optional_paths(rule, seq)
    proportional_delta_requirements = _proportional_delta_requirements(rule)
    category_membership_requirements = (
        _category_membership_requirements(rule)
    )
    locked_fillers = _resolve_locked_fillers(
        seq, reg, fixtures, locked_bindings, identity_bindings
    )
    # A locked plural verb can leave another use of the same lemma with only
    # plural fillers after tense constraints apply. Keep plural subjects
    # available for both verbs and let their agreement checks choose the form.
    plural_locks = {
        name for name, filler in locked_fillers.items()
        if name in locked_bindings and filler.number == "plural"
    }
    linked_slots = {name for name in plural_locks if locked_fillers[name].kind == "verb"}
    lexical_links = (*same_groups, *same_surface_groups)
    while linked := {
        name for group in lexical_links if group & linked_slots for name in group
    } - linked_slots:
        linked_slots.update(linked)
    plural_entity_slots = set(locked_bindings) | set(identity_bindings)
    agreement_seeds = plural_locks | linked_slots
    for group in (*same_number_groups, *number_compatible_groups):
        if group & agreement_seeds:
            plural_entity_slots.update(group)
    entity_owner_distinctions = _entity_owner_distinctions(rule)
    chosen: dict[str, _Filler] = {}
    surfaces: list[str] = []
    realized: list[tuple[MatchToken, _Filler]] = []
    optional_choices: dict[tuple[int, ...], bool] = {}
    token_nodes = list(_token_nodes(seq))
    structural_optional_path: tuple[int, ...] | None = None
    structural_optional_value: bool | None = None
    structural_literal_path: tuple[int, ...] | None = None
    structural_literal_surface: str | None = None
    forced_structural_ancestors: set[tuple[int, ...]] = set()
    if structural_target is not None:
        parts = structural_target.split(":", 2)
        if parts[0] in {"optional", "literal"}:
            if len(parts) != 3 or not parts[1].isdigit():
                raise GenerationError(
                    f"invalid structural target {structural_target!r}"
                )
            token_no = int(parts[1])
            if token_no >= len(token_nodes):
                raise GenerationError(
                    f"structural target {structural_target!r} names no token"
                )
            path, target_token, target_ancestors = token_nodes[token_no]
            if parts[0] == "optional":
                if target_token.opt is None or parts[2] not in {
                    "included",
                    "omitted",
                }:
                    raise GenerationError(
                        f"structural target {structural_target!r} is not an "
                        "optional-branch outcome"
                    )
                structural_optional_path = path
                structural_optional_value = parts[2] == "included"
                forced_structural_ancestors = set(target_ancestors)
            else:
                if (
                    len(target_token.lit_options) < 2
                    or parts[2].casefold()
                    not in {
                        option.casefold() for option in target_token.lit_options
                    }
                ):
                    raise GenerationError(
                        f"structural target {structural_target!r} is not a "
                        "declared literal alternative"
                    )
                structural_literal_path = path
                structural_literal_surface = parts[2].casefold()
                forced_structural_ancestors = set(target_ancestors)
        elif parts[0] not in {"fact", "surface"}:
            raise GenerationError(
                f"unknown structural target {structural_target!r}"
            )
    tokens_by_slot = {
        token.slot: token
        for _, token, _ in _leaf_tokens(seq)
        if token.slot is not None
    }
    optional_path_by_slot = {
        token.slot: (ancestors[-1] if ancestors else None)
        for _, token, ancestors in _leaf_tokens(seq)
        if token.slot is not None
    }
    presence_path_groups = [
        {
            path
            for slot in group
            if (path := optional_path_by_slot.get(slot)) is not None
        }
        for group in same_presence_groups
    ]
    forced_slots = (
        set(locked_bindings) | set(identity_bindings) | set(excluded_bindings)
    )
    forced_optional_paths = {
        ancestor
        for _, token, ancestors in _leaf_tokens(seq)
        if token.slot in forced_slots
        for ancestor in ancestors
    } | forced_structural_ancestors
    forced_omitted_paths = set(unbound_optional_paths)
    # Validation can exercise a complete structural combination. Use the
    # ordinary conflict, same-presence and exclusion logic for those choices.
    for path, include in (optional_choices_required or {}).items():
        (forced_optional_paths if include else forced_omitted_paths).add(path)
    if structural_optional_path is not None:
        if structural_optional_value:
            forced_optional_paths.add(structural_optional_path)
        else:
            forced_omitted_paths.add(structural_optional_path)
    for paths in presence_path_groups:
        if paths & forced_optional_paths:
            forced_optional_paths.update(paths)
        if paths & forced_omitted_paths:
            forced_omitted_paths.update(paths)
    # Sibling alternatives share one draw, including the option to omit
    # them all. An explicit choice takes precedence over random sampling.
    for predicate in _generation_predicates(rule):
        if not predicate.mutually_exclusive:
            continue
        alternatives = [optional_path_by_slot.get(s) for s in predicate.mutually_exclusive]
        if (None in alternatives or len(set(alternatives)) != len(alternatives)
                or len({p[:-1] for p in alternatives}) != 1
                or any(set(alternatives) & group for group in presence_path_groups)):
            continue
        required = forced_optional_paths.intersection(alternatives)
        if len(required) > 1:
            raise _OptionalBindingConflict("mutually exclusive branches were requested together")
        available = [path for path in alternatives if path not in forced_omitted_paths]
        if not available:
            continue
        # Author bindings and structural probes take precedence. Among
        # unforced alternatives honour the same defaults as a single group.
        def branch(path):
            children = seq
            for index in path:
                node = children[index]
                children = node.opt
            return node

        choices = [p for p in available if not branch(p).generation_omit]
        preferred = [p for p in choices if branch(p).generation_include]
        selected_path = next(iter(required)) if required else rng.choice(preferred or [None, *choices])
        forced_omitted_paths.update(path for path in available if path != selected_path)
        if selected_path is not None:
            forced_optional_paths.add(selected_path)
    conflicting_paths = forced_optional_paths & forced_omitted_paths
    if conflicting_paths:
        path = min(conflicting_paths)
        names = ", ".join(repr(name) for name in unbound_optional_paths.get(path, ()))
        reason = (
            f"where requires {names} to remain unbound"
            if names else "the generation constraints require the branch to be omitted"
        )
        raise _OptionalBindingConflict(f"requested binding requires optional branch {path}, but {reason}")

    path_presence_group = {
        path: group_no
        for group_no, paths in enumerate(presence_path_groups)
        for path in paths
    }
    presence_choices: dict[int, bool] = {}

    def decide_optionals(
        tokens: list[MatchToken],
        parent_path: tuple[int, ...] = (),
    ) -> None:
        for token_no, token in enumerate(tokens):
            path = (*parent_path, token_no)
            if token.opt is None:
                continue
            group_no = path_presence_group.get(path)
            if path in forced_omitted_paths:
                include = False
            elif path in forced_optional_paths:
                include = True
            elif group_no is not None and group_no in presence_choices:
                include = presence_choices[group_no]
            elif token.generation_omit:
                include = False
            else:
                include = token.generation_include or bool(rng.randrange(2))
            if group_no is not None:
                presence_choices[group_no] = include
            optional_choices[path] = include
            if include:
                decide_optionals(token.opt, path)

    decide_optionals(seq)
    active_slots = {
        token.slot
        for _, token, ancestors in _leaf_tokens(seq)
        if token.slot is not None
        and all(optional_choices.get(path, False) for path in ancestors)
    }
    active_leaf_tokens = [
        token
        for _, token, ancestors in _leaf_tokens(seq)
        if all(optional_choices.get(path, False) for path in ancestors)
    ]
    name_required_before_count = {
        current.slot
        for current, following in zip(
            active_leaf_tokens,
            active_leaf_tokens[1:],
            strict=False,
        )
        if current.slot is not None
        and current.type == "entity"
        and (following.type == "counted" or following.counted)
    }

    boundary_domains: dict[
        str, tuple[list[_Filler], str, str]
    ] = {}
    if generation_mode == "lexical_boundary":
        active_tokens_by_slot: dict[str, list[MatchToken]] = {}
        for _, token, ancestors in _leaf_tokens(seq):
            if (
                token.slot is not None
                and token.slot in active_slots
                and all(optional_choices.get(path, False) for path in ancestors)
            ):
                active_tokens_by_slot.setdefault(token.slot, []).append(token)
        for slot_name, slot_tokens in active_tokens_by_slot.items():
            widened = [
                _broader_lexical_domain(token, reg, fixtures)
                for token in slot_tokens
            ]
            if any(domain is None for domain in widened):
                continue
            complete = [domain for domain in widened if domain is not None]
            shared = set(complete[0][0])
            for domain, _, _ in complete[1:]:
                shared.intersection_update(domain)
            if shared:
                boundary_domains[slot_name] = (
                    [filler for filler in complete[0][0] if filler in shared],
                    complete[0][1],
                    complete[0][2],
                )
    boundary_slot = (
        sorted(boundary_domains)[rng.randrange(len(boundary_domains))]
        if boundary_domains
        else None
    )
    relaxations: dict[str, LexicalRelaxation] = {}

    # Select linked roles together. A profile has no power to introduce an
    # optional phrase, override a lock or enlarge a reader-licensed domain.
    def in_profile(profile: GenerationProfile, name: str, filler: _Filler) -> bool:
        category = profile.slots.get(name)
        qualifier = profile.qualifiers.get(name)
        return ((not category or _filler_in_category(filler, category, reg))
                and (not qualifier or reg.word_in_category(filler.qualifier or "", qualifier)))

    same_lemma_partners: dict[str, set[str]] = {}
    for pred in rule.where:
        if pred.same_lemma:
            for member in pred.same_lemma:
                same_lemma_partners.setdefault(member, set()).update(pred.same_lemma)

    def lock_fits_profile(profile: GenerationProfile, name: str, filler: _Filler) -> bool:
        if not in_profile(profile, name, filler):
            return False
        for partner in same_lemma_partners.get(name, ()):
            if partner == name:
                continue
            category = profile.slots.get(partner)
            if category and not _filler_in_category(filler, category, reg):
                return False
        return True

    profiles = [profile for profile in rule.generation_profiles if all(
        lock_fits_profile(profile, name, filler) for name, filler in locked_fillers.items()
    )]
    profile = rng.choice(profiles) if len(profiles) > 1 else next(iter(profiles), None)
    quantities = [*rule.generation_quantities, *(profile.quantities if profile else ())]

    # The ordinary options_from emission already declares which count
    # describes which list. Pick the list first so the count cannot drift.
    count_domains = {}
    for token in tokens_by_slot.values():
        spec = token.generation_enumeration
        if spec and spec.count_slot:
            count_domains[spec.count_slot] = [
                f for f in _domain(tokens_by_slot[spec.count_slot], reg, fixtures)
                if f.value == spec.size
            ]
    for emit in rule.emits:
        if not emit.options_from:
            continue
        items = next((t for t in seq if t.slot == emit.options_from), None)
        if items is None or not items.generation_phrase or not items.generation_phrase.list_sizes:
            continue
        options = _domain(items, reg, fixtures)
        options = [o for o in options
                   if o.surface.casefold() == locked_bindings.get(items.slot, o.surface).casefold()
                   and o.identity == identity_bindings.get(items.slot, o.identity).casefold()
                   and o.surface.casefold() != excluded_bindings.get(items.slot, "").casefold()]
        count_token = next((t for t in seq if t.slot and
                            emit.fields.get("count") == "{" + t.slot + ".value}"), None)
        if not options or count_token is None:
            raise GenerationError("enumeration needs a realizable list and its declared count")
        group = rng.choice(options)
        count_domains[items.slot] = [group]
        count_domains[count_token.slot] = [
            _Filler(f"{int(group.value)} {reg.singular_to_plural[x.identity]}", x.identity,
                    number="plural", value=group.value)
            for x in _domain(count_token, reg, fixtures)
            if x.identity in reg.singular_to_plural
        ]

    def domain_for(token: MatchToken) -> list[_Filler]:
        if token.slot in count_domains:
            return count_domains[token.slot]
        if boundary_slot is not None and token.slot == boundary_slot:
            domain = boundary_domains[boundary_slot][0]
        else:
            domain = _domain(
                token, reg, fixtures, include_entity_plurals=token.slot in plural_entity_slots,
            )
        # Exact numeric locks are structural values, not lexicon entries. Add
        # the requested scalar to the ordinary bounded domain and let the same
        # token qualifier enforce integer/range/fraction constraints. This is
        # needed for replaying a caller-supplied calendar reference year; it
        # does not widen unlocked random generation beyond declared values.
        if numeric := _locked_number_fillers(token, locked_bindings.get(token.slot or ""), reg):
            domain = [*domain, *numeric]
        if token.slot not in locked_bindings:
            if profile and (token.slot in profile.slots or token.slot in profile.qualifiers):
                domain = [f for f in domain if in_profile(profile, token.slot, f)]
            for pref in quantities:
                if pref.slot != token.slot or not all(
                    name in chosen and _filler_in_category(chosen[name], category, reg)
                    for name, category in pref.when.items()
                ):
                    continue
                domain = [f for f in domain if pref.accepts(f.value) or (
                    pref.unit and not reg.word_in_category(f.qualifier or "", pref.unit)
                )]
        if qualifier_bindings and token.slot in qualifier_bindings:
            domain = [f for f in domain if f.qualifier == qualifier_bindings[token.slot]]
        if integral_shares and token.slot in integral_shares:
            share = integral_shares[token.slot]
            domain = [
                f for f in domain if f.value is not None
                and whole_product(f.value, share)
            ]
        if token.slot in name_required_before_count:
            return [filler for filler in domain if filler.kind == "name"]
        return domain

    # An exact modifier lock is known before its host is sampled. Require a
    # common object across its frames as each related role is chosen.
    locked_modifiers = {
        marker for marker, *_ in modifier_host_pairs
        if marker in locked_bindings and marker in locked_fillers
        and generation_mode == "strict"
    }
    if modifier_search is None:
        modifier_search = {}
    for marker in sorted(locked_modifiers):
        if marker not in modifier_search:
            modifier_search[marker] = ModifierFrames(marker, modifier_host_pairs, attribute_pairs, modifier_budget)
    modifier_joins = {marker: modifier_search[marker] for marker in sorted(locked_modifiers)}
    other_modifier_pairs = [pair for pair in modifier_host_pairs if pair[0] not in locked_modifiers]
    category_predicates = tuple(
        p for p in _generation_predicates(rule) if p.bound_requires_category or p.bound_rejects_category
    )
    exact_filler_locks = {name: locked_fillers[name] for name in locked_bindings.keys() & locked_fillers.keys()}

    @lru_cache(maxsize=None)
    def modifier_domain(marker: str, slot: str) -> tuple[_Filler, ...]:
        if slot not in active_slots:
            return ()
        return modifier_joins[marker].distinct_domain(slot, (
            filler for filler in domain_for(tokens_by_slot[slot])
            if _outside_categories(filler, absent_categories, reg)
            and _outside_slot_categories(filler, slot, slot_category_exclusions, reg)
            and _known_category_requirements_allow(
                filler, slot, active_slots, exact_filler_locks, category_predicates, reg,
            )
        ))

    def realize_tokens(
        tokens: list[MatchToken],
        parent_path: tuple[int, ...] = (),
    ) -> None:
        for token_no, token in enumerate(tokens):
            path = (*parent_path, token_no)
            if token.opt is not None:
                if optional_choices.get(path, False):
                    realize_tokens(token.opt, path)
                continue

            domain = _allowed_fillers(
                token,
                domain_for(token),
                chosen,
                reg,
                fixtures,
                locked_bindings,
                identity_bindings,
                locked_fillers,
                same_groups,
                same_number_groups,
                distinct_groups,
                category_nonoverlap_groups,
                distinct_owner_groups,
                distinct_measure_groups,
                attribute_pairs,
                adverb_verb_pairs,
                tokens_by_slot,
                active_slots,
                slot_category_exclusions,
                absent_categories,
                other_modifier_pairs,
                proportional_delta_requirements,
                number_compatible_groups,
                polarity_compatible_groups,
                bound_type_requirements,
                bound_category_requirements,
                bound_category_exclusions,
                category_bound_requirements,
                bound_form_requirements,
                verb_role_requirements,
                verb_selectional_requirements,
                measure_holder_requirements,
                category_containment_requirements=(
                    category_containment_requirements
                ),
                category_membership_requirements=(
                    category_membership_requirements
                ),
                entity_owner_distinctions=entity_owner_distinctions,
                domain_for=domain_for,
                same_surface_groups=same_surface_groups,
                owner_match_requirements=owner_match_requirements,
                qualifier_match_requirements=qualifier_match_requirements,
                reference_bindings=tuple(rule.references.items()),
                partitive_pairs=partitive_pairs,
                distinct_attribute_requirements=distinct_attribute_requirements,
                smaller_unit_pairs=smaller_unit_pairs,
                subsets=subsets,
                whole_products=whole_products,
                whole_partitions=whole_partitions,
                less_than_pairs=less_than_pairs,
                unbound_category_requirements=unbound_category_requirements,
                preceding_is_possessive=bool(realized) and reg.word_in_category(
                    realized[-1][1].identity, "possessive_determiner",
                ),
            )
            if (
                not parent_path and token_no == len(tokens) - 1
                and token.lit and path != structural_literal_path
                and set(token.lit_options) == {".", ","}
            ):
                # Prefer a complete statement over an optional continuation.
                domain = [f for f in domain if f.surface == "."]
            if (token.generation_literal and path != structural_literal_path
                    and token.slot not in locked_bindings):
                domain = [f for f in domain if f.surface == token.generation_literal]
            if path == structural_literal_path:
                domain = [
                    filler
                    for filler in domain
                    if filler.surface.casefold() == structural_literal_surface
                ]
            if token.generation_name_tail:
                split = next(p.text_prefix_split for p in rule.where
                             if p.text_prefix_split and p.text_prefix_split.text == token.slot)
                owner = chosen.get(split.prefix)
                domain = [f for f in domain if owner and f.owner == owner.owner]
            if token.slot in locked_bindings:
                locked = locked_bindings[token.slot].casefold()
                domain = [
                    filler
                    for filler in domain
                    if filler.surface.casefold() == locked
                ]
            if token.slot in identity_bindings:
                identity = identity_bindings[token.slot].casefold()
                domain = [
                    filler
                    for filler in domain
                    if filler.identity.casefold() == identity
                ]
            if token.slot in excluded_bindings:
                excluded = excluded_bindings[token.slot].casefold()
                domain = [
                    filler
                    for filler in domain
                    if filler.surface.casefold() != excluded
                ]
            if token.slot in category_membership_bindings:
                for cat, desired in category_membership_bindings[token.slot]:
                    domain = [
                        filler
                        for filler in domain
                        if _filler_in_category(filler, cat, reg) == desired
                    ]
            for marker, join in modifier_joins.items():
                if token.slot in join.slots:
                    known = exact_filler_locks | chosen
                    supported = []
                    for filler in domain:
                        fits = join.supports(
                            reg, {**known, token.slot: filler},
                            lambda slot: modifier_domain(marker, slot),
                        )
                        if fits is None:
                            raise ModifierSearchLimit("Modifier compatibility search reached its work budget.")
                        if fits:
                            supported.append(filler)
                    domain = supported
            if not domain:
                label = token.slot or repr(token.lit)
                raise GenerationError(
                    f"constraints left no filler for {label}"
                )
            filler = domain[rng.randrange(len(domain))]
            if token.slot is not None:
                chosen[token.slot] = filler
                if boundary_slot is not None and token.slot == boundary_slot:
                    _, requirement, broader_domain = boundary_domains[
                        boundary_slot
                    ]
                    relaxations[token.slot] = LexicalRelaxation(
                        slot=token.slot,
                        surface=filler.surface,
                        identity=filler.identity,
                        requirement=requirement,
                        broader_domain=broader_domain,
                    )
            if token.context_role:
                # Keep the requested binding for agreement and exact host
                # links. The matcher borrows this slot without consuming it.
                continue
            if token.generation_phrase and realized:
                previous, article = realized[-1]
                if (previous.lit and not previous.slot
                        and reg.word_in_category(article.surface, "indefinite_article")):
                    expected = _expected_indefinite_article(filler, reg)
                    if expected in previous.lit_options:
                        surfaces[-1] = expected
                        realized[-1] = (previous, replace(article, surface=expected))
            entry = reg.lexicon.get(filler.surface.casefold())
            if surfaces and entry is not None and entry.senses == ["possessive"]:
                surfaces[-1] += filler.surface
            else:
                surfaces.append(filler.surface)
            if token.generation_comma_after or (rule.generation_context and token.slot in rule.generation_context.target_commas_after):
                # Punctuation follows the chosen occurrence, even when two
                # different slots realize the same head in this sentence.
                surfaces[-1] += ","
            realized.append((token, filler))

    realize_tokens(seq)

    for (token, article), (_, following) in zip(
        realized,
        realized[1:],
        strict=False,
    ):
        if token.lit is None or not reg.word_in_category(article.surface.casefold(), "indefinite_article"):
            continue
        expected = _expected_indefinite_article(following, reg)
        if expected is not None and article.surface.casefold() != expected:
            raise GenerationError(
                f"indefinite article {article.surface!r} is incompatible "
                f"with following surface {following.surface!r}"
            )

    sentence = " ".join(surfaces)
    sentence = re.sub(r"\s+([,.;:!?])", r"\1", sentence)
    if sentence and sentence[-1] not in _PUNCTUATION:
        sentence += "."
    if sentence:
        sentence = sentence[0].upper() + sentence[1:]
    return (
        sentence,
        {name: filler.surface for name, filler in chosen.items()},
        optional_choices,
        tuple(relaxations[name] for name in sorted(relaxations)),
    )


def _fact_kind_type_name(kind: str) -> str:
    """Return the runtime dataclass spelling for a declarative fact kind."""

    return "".join(part.capitalize() for part in kind.split("_"))


def _realize_context(
    rule: PatternRule,
    reg: Registry,
    fixtures: _Fixtures,
    rng: random.Random,
    *,
    locked_bindings: dict[str, str] | None = None,
    identity_bindings: dict[str, str] | None = None,
    target_bindings: dict[str, str] | None = None,
) -> tuple[tuple[str, ...], tuple[str, ...], str]:
    """Realize pack-declared adjacent discourse without linguistic literals."""

    context = rule.generation_context
    if context is None:
        return (), (), ""

    contextual_identities = dict(identity_bindings or {})
    target_bindings = target_bindings or {}
    context_locks = dict(locked_bindings or {})
    target_tokens = declared_match_tokens(rule.match)
    context_tokens = declared_match_tokens({
        i: sentence.sentence for i, sentence in enumerate([*context.before, *context.after, *([context.host] if context.host else [])])
    })
    qualifiers = {}
    for name, target in context.target_owner_links.items():
        units = analyze(target_bindings.get(target, ""), reg, tracing=False).units
        owner = units[0].features.get("owner_antecedent") if len(units) == 1 else None
        if not owner or context_locks.setdefault(name, owner.surface) != owner.surface:
            raise GenerationError(f"missing or incompatible owner of {target!r} for {name!r}")
    for name, target in context.target_surface_links.items():
        surface = target_bindings.get(target)
        if not surface or name not in context_tokens or context_locks.setdefault(name, surface) != surface:
            raise GenerationError(f"missing or incompatible context link {name!r} to {target!r}")
    for context_slot, target_slot in context.target_identity_links.items():
        surface = target_bindings.get(target_slot)
        if surface is None:
            raise GenerationError(
                f"context identity link {context_slot!r} needs target slot "
                f"{target_slot!r}"
            )
        key = _binding_key(surface, reg)
        if not key:
            raise GenerationError(
                f"context identity link could not resolve {surface!r}"
            )
        identity = key[-1]
        existing = contextual_identities.get(context_slot)
        if existing is not None and existing.casefold() != identity:
            raise GenerationError(
                f"context identity link for {context_slot!r} conflicts with "
                f"requested identity {existing!r}"
            )
        contextual_identities[context_slot] = identity
        # A stock class can require the same modifier. Successive periods
        # share a head but deliberately have different ordinal modifiers.
        if context_slot in context.preserve_qualifiers:
            qualifier = next((f.qualifier for f in _domain(target_tokens[target_slot], reg, fixtures)
                              if f.surface.casefold() == surface.casefold()), None)
            if qualifier is None:
                raise GenerationError(f"context link needs a qualified class for {target_slot!r}")
            qualifiers[context_slot] = qualifier
        # Repeat an entity with its number intact. Other links (e.g.
        # counted things and predicates) deliberately allow inflection.
        if context_tokens[context_slot].type == target_tokens[target_slot].type == "entity":
            if context_locks.setdefault(context_slot, surface).casefold() != surface.casefold():
                raise GenerationError(f"conflicting context entity for {context_slot!r}")

    integral_shares = {}
    for whole, share in context.target_integral_share_links.items():
        surface = target_bindings.get(share)
        value = next((f.value for f in _domain(target_tokens[share], reg, fixtures)
                      if f.surface == surface), None)
        if value is None and surface in reg.multipliers:
            value = float(reg.multipliers[surface])
        if value is None:
            raise GenerationError(f"integral share link needs a numeric fraction for {share!r}")
        integral_shares[whole] = value

    contextual_memberships: dict[str, list[tuple[str, bool]]] = {}
    for link in context.target_category_membership_links:
        surface = target_bindings.get(link.target_slot)
        if surface is None:
            continue
        desired = reg.word_in_category(surface.casefold(), link.cat)
        contextual_memberships.setdefault(link.context_slot, []).append(
            (link.cat, desired)
        )

    # Select the supporting population from the actual two shares, even
    # when one or both occur in different sentences from the target.
    if context.whole_partition:
        whole, *shares = context.whole_partition
        tokens = {**context_tokens, **target_tokens}
        population = _domain(tokens[whole], reg, fixtures)
        counts = {f.value for f in population if f.value is not None and f.value > 0}
        values = []
        for slot in shares:
            surface = target_bindings.get(slot, context_locks.get(slot))
            choices = [f for f in _domain(tokens[slot], reg, fixtures)
                       if f.value is not None and 0 < f.value < 1
                       and (surface is None or surface.casefold() == f.surface.casefold())]
            rng.shuffle(choices)
            for choice in choices:
                feasible = {n for n in counts if whole_partition(n, *values, choice.value)}
                if feasible:
                    counts = feasible
                    values.append(choice.value)
                    if slot in context_tokens:
                        context_locks[slot] = choice.surface
                    break
            else:
                raise GenerationError("no whole population fits the staged shares")
        eligible = [f for f in population if f.value in counts and (
            whole not in context_locks or f.surface.casefold() == context_locks[whole].casefold()
        )]
        if not eligible:
            raise GenerationError("the requested population cannot supply whole subgroups")
        context_locks[whole] = rng.choice(eligible).surface

    def realize_all(position: str, sentences: list[Any]) -> tuple[str, ...]:
        realized: list[str] = []
        for index, sentence in enumerate(sentences):
            contextual_rule = PatternRule(
                id=f"{rule.id}#context-{position}-{index}",
                match={"sentence": sentence.sentence},
                where=sentence.where,
            )
            surface, bindings, _, _ = _realize(
                contextual_rule,
                reg,
                fixtures,
                rng,
                locked_bindings=context_locks,
                identity_bindings=contextual_identities,
                category_membership_bindings=contextual_memberships,
                integral_shares=integral_shares,
                qualifier_bindings=qualifiers,
            )
            if position == "host":
                for name in context.host.repeat:
                    context_locks[name] = bindings[name]
            realized.append(surface)
        return tuple(realized)

    prefix = realize_all("host", [context.host])[0].removesuffix(".") if context.host else ""
    return realize_all("before", context.before), realize_all("after", context.after), prefix


def _fact_derivation(
    fact: Any,
    project: Project,
    bindings: dict[str, str] | None,
) -> dict[str, Any] | None:
    """Expose the declarative emit template behind one matched fact.

    Runtime facts intentionally retain only their resolved fields and compact
    provenance. The Designer has the loaded registry and exact match bindings,
    so it can reconstruct the authoring explanation without changing kernel
    fact identity or serialization.
    """

    rule = next(
        (
            candidate
            for candidate in project.registry.rules
            if candidate.id == fact.provenance.source
        ),
        None,
    )
    if rule is None:
        return None
    emits = [
        emit
        for emit in rule.emits
        if _fact_kind_type_name(emit.fact) == type(fact).__name__
    ]
    if len(emits) != 1:
        # Several same-kind emits need per-emission provenance before they can
        # be explained honestly. Do not guess which template produced a fact.
        return None
    return {
        "templates": {
            key: _jsonable(value)
            for key, value in sorted(emits[0].fields.items())
        },
        "bindings": dict(sorted((bindings or {}).items())),
    }


def _fact_json(
    fact: Any,
    project: Project | None = None,
    *,
    bindings: dict[str, str] | None = None,
) -> dict[str, Any]:
    payload = {
        "type": type(fact).__name__,
        "fields": {
            key: _jsonable(value)
            for key, value in fact.__dict__.items()
            if key != "provenance" and value is not None
        },
        "source": fact.provenance.source,
        "sentence": fact.provenance.sentence,
        "scope": {
            "perspective": fact.provenance.temporal_perspective,
            "modal": fact.provenance.modal,
            "assumption": fact.provenance.assumption,
        },
    }
    attribution = fact.provenance.attribution
    payload.update(fact.comparison_evidence())
    if attribution and attribution.elapsed_time:
        payload["attribution"] = attribution.to_dict()
    if project is not None:
        source = project.source_index.rules.get(fact.provenance.source)
        if source is not None:
            payload["source_ref"] = source.to_json()
        derivation = _fact_derivation(fact, project, bindings)
        if derivation is not None:
            payload["derivation"] = derivation
    return payload



def _binding_key(surface: str, reg: Registry, sense: str | None = None) -> tuple[str, ...]:
    """Canonical content units for one requested or matched slot surface.

    Generated fillers may include an article that the ordinary matcher skips,
    sentence-initial capitalization, possessive spacing, or a hyphenated
    fraction that normalization condenses. Re-analyzing the isolated surface
    compares those ordinary structural forms without letting a partial head
    match stand in for a longer requested filler.
    """

    reading = analyze(surface, reg, tracing=False)
    def content(unit):
        if unit.sense() not in SKIPPABLE_SENSES:
            return True
        entry = reg.lexicon.get(unit.features.get("fold", ""))
        # An isolated demonstrative can prefer its determiner sense. The
        # matched slot supplies its grammatical role; retain that licensed
        # content sense rather than dropping a correctly bound pronoun.
        return bool(sense and sense not in SKIPPABLE_SENSES and entry
                    and sense in entry.senses)
    def lemma(unit):
        # A complete source construction supplies a selected sense that an
        # isolated homograph cannot establish. Preserve that declared lexical
        # reading rather than comparing a noun's head with a verb's inflection.
        fold = unit.features.get("fold", "")
        entry = reg.lexicon.get(fold)
        if entry is not None and sense in entry.senses and unit.sense() != sense:
            if sense == "verb":
                return reg.verb_lemmas.get(fold, fold)
            if sense == "noun":
                return reg.plural_to_singular.get(fold, fold)
        return _unit_lemma(unit, reg)

    return tuple(lemma(unit).casefold() for unit in reading.units if content(unit))


def _folded_host_matches(host, result, reading, reg, facts, ordered):
    """Require one exact event, with no uncovered modifier or unrelated fact."""
    tail = set(result.match.consumed).intersection(ordered)
    prefix = ordered[:len(ordered) - len(tail)]
    if not tail or len(prefix) != 3 or tail.intersection(prefix):
        return False
    by_uid = {unit.uid: unit for unit in reading.units}
    subject, predicate, complement = (by_uid[uid] for uid in prefix)
    if not any(o.need == "subject" and o.target is subject for o in predicate.obligations()):
        return False
    if host.relation == "quantity":
        sources = [f for f in facts if isinstance(f, Quantity)
                   and quantity_source_units(reading, f, reg) == tuple(prefix)]
        if len(sources) != 1:
            return False
    if not host.attachment_role:
        return bool(result.facts)

    # Some targets only establish bindings. Check the actual preposition,
    # event and object in the fold, never just a count of facts of that type.
    obj = result.match.slots[host.object_slot]
    candidates = [complement] if host.relation == "preposition" else [by_uid[i] for i in tail]
    attached = [u for u in candidates
                if any(o.need == "anchor" and o.target is predicate for o in u.obligations())
                and any(o.need == "object" and o.target is obj for o in u.obligations())]
    if len(attached) != 1 or not isinstance(obj, Unit):
        return False
    return sum(
        isinstance(f, VerbalRelation) and f.provenance.source == "fold"
        and f.provenance.sentence == reading.sentence_index and f.polarity
        and f.event == event_id(reading.sentence_index, predicate.uid)
        and f.role == host.attachment_role and f.obj == _unit_lemma(obj, reg)
        and f.prep == _unit_lemma(attached[0], reg) and f.entity == _unit_lemma(subject, reg)
        for f in facts
    ) == 1


def _valid_counts(rule: PatternRule, facts, reg: Registry) -> bool:
    context = rule.generation_context
    if not rule.generation_minimum_counts and not (context and context.positive_integral_quantities):
        return True
    counts = [fact.value for fact in facts if isinstance(fact, Quantity)]
    if context and context.positive_integral_quantities:
        ratios = [f for f in facts if isinstance(f, AllocationRatio)]
        if ratios:
            totals = [f for f in facts if isinstance(f, GroupTotal)]
            if len(ratios) != 1 or len(totals) != 1:
                return False
            ratio, total = ratios[0], totals[0]
            if (not compatible_holding(total, ratio, reg)
                    or not total.identifies_pair(ratio.first, ratio.second)
                    or min(ratio.numerator, ratio.denominator) <= 0):
                return False
            counts.extend(ordered_share(total, ratio, who) for who in total.members)
    return len(counts) >= rule.generation_minimum_counts and all(
        value > 0 and (value.is_integer() if isinstance(value, ExactNumber)
                       else isclose(value, round(value), rel_tol=0, abs_tol=1e-9))
        for value in counts
    )


def _strict_round_trip_result(
    result: RuleMatchResult,
    requested_bindings: dict[str, str],
    reading: Any,
    reg: Registry,
    results: list[RuleMatchResult] | None = None,
    facts=(),
) -> bool:
    """Whether TARGET preserved every generated role and all content units."""

    # Compare the bound content units themselves. Unit.surface is a display
    # join of input words and deliberately does not retain punctuation such
    # as the internal hyphen of an atomic dictionary word. Re-reading that
    # display string can split a correctly bound lexeme into different units.
    actual = {
        slot: tuple(
            _unit_lemma(unit, reg).casefold()
            for unit in _slot_units(value)
            if unit.sense() not in SKIPPABLE_SENSES
        )
        for slot, value in result.match.slots.items()
    }
    def _unit_parts_with_qualifier(unit: Unit) -> tuple[str, ...]:
        q = unit.features.get("qualifier")
        lemma = _unit_lemma(unit, reg).casefold()
        return (q.casefold(), lemma) if isinstance(q, str) and q else (lemma,)

    actual_with_qualifiers = {
        slot: tuple(
            part
            for unit in _slot_units(value)
            if unit.sense() not in SKIPPABLE_SENSES
            for part in _unit_parts_with_qualifier(unit)
        )
        for slot, value in result.match.slots.items()
    }
    literal_slots = {p.text_prefix_split.text for p in result.match.rule.where if p.text_prefix_split}
    for slot, surface in requested_bindings.items():
        if slot not in actual:
            return False
        bound = result.match.slots[slot]
        if slot in literal_slots:
            if _slot_value(bound, "written") != surface:
                return False
            continue
        if (isinstance(bound, Unit) and bound.features.get("qualifier")
                and bound.features.get("value") is not None
                and surface.casefold() == bound.surface.casefold()):
            # A complete counted compound can remain separate in isolation.
            continue
        bk = _binding_key(
            surface,
            reg,
            result.match.slots[slot].sense()
            if isinstance(result.match.slots[slot], Unit) else None,
        )
        if bk != actual[slot] and bk != actual_with_qualifiers[slot]:
            return False
    meaningful = {
        unit.uid
        for unit in reading.units
        if unit.sense() not in SKIPPABLE_SENSES
    }
    context = result.match.rule.generation_context
    if context and context.positive_integral_quantities and (
        context.missing_fact_counts(facts) or not _valid_counts(result.match.rule, facts, reg)
    ):
        return False
    if not context or not context.host:
        return meaningful.issubset(result.match.consumed)
    # A continuation may only share coverage with its own independently
    # admitted governing prefix. Never union arbitrary sentence matches.
    premises = _premise_match_results(results or [])
    host = context.host
    if context.missing_fact_counts(facts) or review_occurrences([result], premises, reg)[1]:
        return False

    def admitted(occurrence):
        return any(f.provenance.source == occurrence.match.rule.id
                   and f.provenance.sentence == reading.sentence_index
                   and f in occurrence.facts for f in facts)

    # A binding-only attachment supplies evidence through the fold. Every
    # direct claim must also have survived admission to the document store.
    if (result.facts or not host.attachment_role) and not admitted(result):
        return False
    ordered = [u.uid for u in reading.units if u.uid in meaningful]
    if not host.rule_id:
        return _folded_host_matches(host, result, reading, reg, facts, ordered)
    # Each declared occurrence must own the next complete interval. Even
    # identical lines are distinct, and the target cannot license itself.
    remaining = ordered[::-1] if host.relation == "report" else ordered
    for index, rule_id in enumerate((host.rule_id, *host.members)):
        candidates = [r for r in premises if r is not result and r.match.rule.id == rule_id]
        choices, shadowed = review_occurrences(candidates, premises, reg)
        if shadowed or (index == 0 and len(choices) != 1):
            return False
        eligible = []
        for occurrence in choices:
            part = meaningful.intersection(occurrence.match.consumed)
            if part and part == set(remaining[:len(part)]) and admitted(occurrence):
                eligible.append((occurrence, part))
        if len(eligible) != 1:
            return False
        occurrence, interval = eligible[0]
        if index:
            # Recheck the actual units on replay, independently of the
            # sampling links. The quantities themselves can differ.
            for slot in host.shared_member_units:
                left = occurrence.match.slots.get(slot)
                right = result.match.slots.get(slot)
                if not isinstance(left, Unit) or not isinstance(right, Unit):
                    return False
                if (left.features.get("value_kind") != "count"
                        or right.features.get("value_kind") != "count"
                        or _unit_parts_with_qualifier(left) != _unit_parts_with_qualifier(right)):
                    return False
        remaining = remaining[len(interval):]
    return bool(remaining and set(remaining) == meaningful.intersection(result.match.consumed))


def _match_summaries(
    results: list[RuleMatchResult], project: Project, reading: Any
) -> tuple[MatchSummary, ...]:
    reg = project.registry
    units = {unit.uid: unit for unit in reading.units}
    return tuple(
        MatchSummary(
            rule_id=result.match.rule.id,
            bindings=_bindings(result),
            consumed=result.match.consumed,
            consumed_surfaces=tuple(
                units[uid].surface for uid in result.match.consumed if uid in units
            ),
            shadowed=any(
                other is not result
                and subsumes(other.match, result.match, reg)
                for other in results
            ),
            emitted_facts=tuple(
                _fact_json(
                    fact,
                    project,
                    bindings=_bindings(result),
                )
                for fact in result.facts
            ),
        )
        for result in results
    )


def _premise_match_results(
    results: list[RuleMatchResult],
) -> list[RuleMatchResult]:
    """Ordinary reviewable matches, excluding defensive safety consumers."""

    return [
        result
        for result in results
        if result.match.rule.generation != "safety"
    ]


def _safety_interception_results(
    results: list[RuleMatchResult], reg: Registry
) -> list[RuleMatchResult]:
    """Safety consumers that remain necessary after ordinary subsumption.

    A broad fact-free guard often co-fires with the valid premise that already
    consumes the same units. That redundant guard is implementation detail,
    not a safety event worth presenting to the reviewer. It becomes an
    interception only when no ordinary, more-specific match subsumes it.
    """

    ordinary = _premise_match_results(results)
    return [
        result
        for result in results
        if result.match.rule.generation == "safety"
        and not any(
            subsumes(other.match, result.match, reg)
            for other in ordinary
        )
    ]


def _matched_fact_bindings(
    fact: Any,
    results: list[RuleMatchResult],
) -> dict[str, str] | None:
    """Return bindings only when one ordinary match owns FACT unambiguously."""

    owners = [
        _bindings(result)
        for result in results
        if any(
            emitted is fact or emitted == fact
            for emitted in result.facts
        )
    ]
    if not owners:
        return None
    first = owners[0]
    return first if all(owner == first for owner in owners[1:]) else None


def _collision_json(collision: Any) -> dict[str, Any]:
    return {
        "key": _jsonable(collision.key),
        "a_source": collision.a_source,
        "b_source": collision.b_source,
        "a_value": _jsonable(collision.a_value),
        "b_value": _jsonable(collision.b_value),
    }


def review_occurrences(targets, results, registry):
    """Use fact admission's precedence. Repeated equal values at different positions stay distinct."""
    surviving = [
        r for r in targets
        if not any(other is not r and subsumes(other.match, r.match, registry) for other in results)
    ]
    return surviving or targets, bool(targets and not surviving)


def _candidate_from_reading(
    project: Project,
    *,
    rule: PatternRule | None,
    target_rule_id: str,
    target_units: tuple[int, ...] = (),
    sentence: str,
    seed: int,
    requested_bindings: dict[str, str],
    attempts: int,
    fixtures: _Fixtures,
    reading: Any,
    document: Any,
    results: list[RuleMatchResult],
    origin: Literal["generated", "reading"] = "generated",
    generation_mode: GenerationMode = "strict",
    optional_choices: dict[tuple[int, ...], bool] | None = None,
    lexical_relaxations: tuple[LexicalRelaxation, ...] = (),
    context_before: tuple[str, ...] = (),
    context_after: tuple[str, ...] = (),
) -> GenerationCandidate:
    """Project one ordinary reader result into the authoring candidate record."""

    premise_results = _premise_match_results(results)
    safety_results = _safety_interception_results(
        results, project.registry
    )
    target_pool = (
        safety_results
        if generation_mode == "safety_boundary"
        else premise_results
    )
    target_results = [
        result
        for result in target_pool
        if result.match.rule.id == target_rule_id
    ]
    if origin == "generated" and generation_mode in {
        "strict",
        "safety_boundary",
    }:
        target_results = [
            result
            for result in target_results
            if _strict_round_trip_result(
                result, requested_bindings, reading, project.registry, premise_results, document.store.facts
            )
        ]
    eligible, shadowed = review_occurrences(target_results, premise_results, project.registry)
    if target_units:
        eligible = [r for r in eligible if tuple(r.match.consumed) == tuple(target_units)]
    target_result = eligible[0] if len(eligible) == 1 else None
    if target_result is None:
        status = "ambiguous" if eligible else "absent"
        target_bindings: dict[str, str] = {}
    else:
        status = "shadowed" if shadowed and generation_mode != "safety_boundary" else "matched"
        target_bindings = _bindings(target_result)
    selected_units = tuple(target_result.match.consumed) if target_result else ()
    effective_bindings = (
        target_bindings
        if origin == "reading" and target_result is not None
        else requested_bindings
    )

    if rule is None:
        premises = (
            PremiseSummary(
                index=0,
                kind="rule",
                expression=target_rule_id,
                binding=None,
                status="unverified",
                reason="the target rule is no longer declared in the reloaded project",
            ),
        )
        consumed_units: tuple[ConsumedUnitSummary, ...] = ()
    else:
        premises, consumed_units = _explain_candidate(
            project,
            rule,
            fixtures,
            reading,
            target_result,
            effective_bindings,
            optional_choices,
            lexical_relaxations,
        )

    digest = hashlib.sha256(
        (
            f"{project.registry.fingerprint}\0{origin}\0{generation_mode}\0"
            f"{selected_units}\0"
            f"{seed}\0{target_rule_id}\0"
            f"{' '.join((*context_before, sentence, *context_after))}"
        ).encode()
    ).hexdigest()[:20]
    return GenerationCandidate(
        id=f"gen-{digest}",
        project=project.doc.name,
        registry_fingerprint=project.registry.fingerprint,
        generator_version=GENERATOR_VERSION,
        origin=origin,
        generation_mode=generation_mode,
        seed=seed,
        target_rule=target_rule_id,
        target_description=rule.description if rule is not None else None,
        sentence=sentence,
        requested_bindings=effective_bindings,
        target_bindings=target_bindings,
        target_status=status,
        target_units=selected_units,
        target_specificity=(
            target_result.match.specificity if target_result is not None else None
        ),
        target_source=(
            _source_json(project.source_index.rules.get(rule.id))
            if rule is not None
            else None
        ),
        premises=premises,
        consumed_units=consumed_units,
        actual_matches=_match_summaries(
            premise_results, project, reading
        ),
        safety_interceptions=_match_summaries(
            safety_results, project, reading
        ),
        facts=tuple(
            _fact_json(
                fact,
                project,
                bindings=_matched_fact_bindings(fact, results),
            )
            for fact in document.store.facts
        ),
        collisions=tuple(
            _collision_json(collision)
            for collision in document.store.collisions
        ),
        deficiencies=tuple(reading.deficiencies()),
        context_requirements=reading_context_requirements(reading),
        grammar_deficiencies=reading_grammar_deficiencies(reading),
        attempts=attempts,
        lexical_relaxations=lexical_relaxations,
        context_before=context_before,
        context_after=context_after,
        target_sentence_index=len(context_before),
    )


def retest_candidate(
    project: Project,
    *,
    rule_id: str,
    target_units: tuple[int, ...] = (),
    sentence: str,
    seed: int,
    requested_bindings: dict[str, str] | None = None,
    attempts: int = 1,
    origin: Literal["generated", "reading"] = "generated",
    generation_mode: GenerationMode = "strict",
    lexical_relaxations: tuple[LexicalRelaxation, ...] = (),
    context_before: tuple[str, ...] = (),
    context_after: tuple[str, ...] = (),
) -> GenerationCandidate:
    """Re-evaluate an identical pinned sentence against the current project."""

    if not sentence.strip():
        raise GenerationError("the pinned sentence must not be empty")
    from .catalogue import Catalogue
    if rule_id in Catalogue(project.registry).declarations:
        from .calculations import retest
        if generation_mode != "strict" or lexical_relaxations:
            raise GenerationError("Typed declarations require strict generation")
        return retest(project, rule_id, context_before, sentence, context_after,
                      seed, requested_bindings, origin, attempts, target_units)
    fixtures = _load_fixtures(project.root)
    rule = next(
        (candidate for candidate in project.registry.rules if candidate.id == rule_id),
        None,
    )
    if (
        rule is not None
        and rule.generation == "safety"
        and generation_mode != "safety_boundary"
    ):
        raise GenerationError(
            "a safety consumer is not a premise review target; "
            "review the sentence meaning instead"
        )
    rejected_frame = False
    try:
        governed = (rule and rule.generation_context and rule.generation_context.question
                    and (origin == "generated" or sentence.endswith("?")))
        if governed:
            try:
                if context_before or context_after:
                    raise GenerationError("unexpected discourse for a local question")
                reading, document = verify_question(project, rule, sentence)
            except GenerationError:
                rejected_frame = True
        if not governed or rejected_frame:
            readings = [
                analyze(surface, project.registry, sentence_index=index, tracing=True)
                for index, surface in enumerate((*context_before, sentence, *context_after))
            ]
            reading = readings[len(context_before)]
            document = run_document(readings, project.registry)
    except Exception as exc:  # noqa: BLE001 - authoring API surfaces the defect
        raise GenerationError(
            f"could not retest the pinned sentence: {type(exc).__name__}: {exc}"
        ) from exc
    results = [] if rejected_frame else document.rule_results.get(reading.sentence_index, [])
    return _candidate_from_reading(
        project,
        rule=rule,
        target_rule_id=rule_id,
        target_units=target_units,
        sentence=sentence,
        seed=seed,
        requested_bindings=dict(requested_bindings or {}),
        attempts=attempts,
        fixtures=fixtures,
        reading=reading,
        document=document,
        results=results,
        origin=origin,
        generation_mode=generation_mode,
        lexical_relaxations=lexical_relaxations,
        context_before=context_before,
        context_after=context_after,
    )


def promote_reading_candidate(
    project: Project,
    *,
    rule_id: str,
    target_units: tuple[int, ...] = (),
    sentence: str,
    context_before: tuple[str, ...] = (),
    context_after: tuple[str, ...] = (),
) -> GenerationCandidate:
    """Promote one Reading sentence into the ordinary review workbench.

    The sentence is never realized or rewritten. Its stable seed exists only
    to keep candidate identity and later pinned retests reproducible.
    """

    if not sentence.strip():
        raise GenerationError("the Reading sentence must not be empty")
    seed = int.from_bytes(
        hashlib.sha256(
            (
                f"reading\0{project.registry.fingerprint}\0{rule_id}\0"
                f"{sentence}"
            ).encode()
        ).digest()[:8],
        "big",
    ) & ((1 << 53) - 1)
    return retest_candidate(
        project,
        rule_id=rule_id,
        target_units=target_units,
        sentence=sentence,
        seed=seed,
        context_before=context_before, context_after=context_after,
        origin="reading",
    )


def promote_sentence_review_candidate(
    project: Project,
    *,
    sentence: str,
    seed: int | None = None,
    context_before: tuple[str, ...] = (),
    context_after: tuple[str, ...] = (),
) -> GenerationCandidate:
    """Promote Reading evidence without claiming that a rule consumed it.

    This is the sentence-interpretation sibling of
    :func:`promote_reading_candidate`. It runs the ordinary analyzer and
    document matcher, preserves any incidental matches and facts for
    inspection, but deliberately leaves the target rule unset. The review can
    therefore describe an intended meaning or missing rule without polluting
    premise-rule coverage.
    """

    if not sentence.strip():
        raise GenerationError("the Reading sentence must not be empty")
    seed = seed if seed is not None else int.from_bytes(
        hashlib.sha256(
            (
                f"sentence-review\0{project.registry.fingerprint}\0"
                f"{sentence}"
            ).encode()
        ).digest()[:8],
        "big",
    ) & ((1 << 53) - 1)
    try:
        readings = [
            analyze(surface, project.registry, sentence_index=index, tracing=True)
            for index, surface in enumerate((*context_before, sentence, *context_after))
        ]
        reading = readings[len(context_before)]
        document = run_document(readings, project.registry)
    except Exception as exc:  # noqa: BLE001 - authoring API surfaces the defect
        raise GenerationError(
            "could not inspect the Reading sentence: "
            f"{type(exc).__name__}: {exc}"
        ) from exc
    results = document.rule_results.get(reading.sentence_index, [])
    premise_results = _premise_match_results(results)
    safety_results = _safety_interception_results(
        results, project.registry
    )
    digest = hashlib.sha256(
        (
            f"{project.registry.fingerprint}\0reading\0{seed}\0"
            f"sentence-review\0{sentence}\0{context_before}\0{context_after}"
        ).encode()
    ).hexdigest()[:20]
    return GenerationCandidate(
        id=f"gen-{digest}",
        project=project.doc.name,
        registry_fingerprint=project.registry.fingerprint,
        generator_version=GENERATOR_VERSION,
        origin="reading",
        generation_mode="strict",
        seed=seed,
        target_rule=None,
        target_description=(
            "No premise rule matched this sentence."
            if not premise_results
            else "No premise rule was selected for this sentence-level review."
        ),
        sentence=sentence,
        requested_bindings={},
        target_bindings={},
        target_status=(
            "unmatched" if not premise_results else "unassigned"
        ),
        target_specificity=None,
        target_source=None,
        premises=(),
        consumed_units=(),
        actual_matches=_match_summaries(
            premise_results, project, reading
        ),
        safety_interceptions=_match_summaries(
            safety_results, project, reading
        ),
        facts=tuple(
            _fact_json(
                fact,
                project,
                bindings=_matched_fact_bindings(fact, results),
            )
            for fact in document.store.facts
        ),
        collisions=tuple(
            _collision_json(collision)
            for collision in document.store.collisions
        ),
        deficiencies=tuple(reading.deficiencies()),
        context_requirements=reading_context_requirements(reading),
        grammar_deficiencies=reading_grammar_deficiencies(reading),
        attempts=1,
        lexical_relaxations=(),
        context_before=context_before,
        context_after=context_after,
        target_sentence_index=len(context_before),
    )


def generate_candidate(
    project: Project,
    *,
    rule_id: str | None = None,
    seed: int | None = None,
    max_attempts: int = 64,
    locked_bindings: dict[str, str] | None = None,
    identity_bindings: dict[str, str] | None = None,
    excluded_bindings: dict[str, str] | None = None,
    generation_mode: GenerationMode = "strict",
    structural_target: str | None = None,
    _optional_choices: dict[tuple[int, ...], bool] | None = None,
    modifier_budget: ModifierBudget | None = None,
) -> GenerationCandidate:
    """Generate and round-trip one supported rule with a reproducible seed."""

    if generation_mode not in {
        "strict",
        "lexical_boundary",
        "safety_boundary",
    }:
        raise GenerationError(f"unknown generation mode {generation_mode!r}")
    seed = secrets.randbits(63) if seed is None else seed
    rng = random.Random(seed)
    fixtures = _load_fixtures(project.root)
    from .catalogue import Catalogue
    if rule_id in Catalogue(project.registry).declarations:
        from .calculations import premise
        if generation_mode != "strict" or identity_bindings or excluded_bindings or max_attempts < 1:
            raise GenerationError("Typed declarations require strict generation without lexical probes")
        return premise(project, rule_id, seed, locked_bindings or {}, max_attempts)
    rules = {rule.id: rule for rule in project.registry.rules}
    if rule_id is None:
        supported = [
            rules[item.id]
            for item in list_rule_availability(project)
            if item.id in rules and (
                item.generation == "safety"
                if generation_mode == "safety_boundary"
                else item.supported
            )
        ]
        if not supported:
            raise GenerationError("this project has no supported premise rules")
        rule = supported[rng.randrange(len(supported))]
    else:
        rule = rules.get(rule_id)
        if rule is None:
            raise GenerationError(f"unknown premise rule {rule_id!r}")
        if (blockers := _rule_blockers(rule, project.registry, fixtures)) and not (
            generation_mode == "safety_boundary"
            and rule.generation == "safety"
        ):
            raise GenerationError(
                f"{rule.id} is blocked: {'; '.join(blockers)}"
            )

    if locked_bindings:
        rule = _author_preferences(rule, locked_bindings)
    last_sentence = ""
    pending_diagnostic = False
    last_bindings: dict[str, str] = {}
    last_results: list[RuleMatchResult] = []
    last_doc = None
    last_reading = None
    last_optional_choices: dict[tuple[int, ...], bool] = {}
    last_lexical_relaxations: tuple[LexicalRelaxation, ...] = ()
    last_context_before: tuple[str, ...] = ()
    last_context_after: tuple[str, ...] = ()
    last_realization_error: GenerationError | None = None
    failure_causes: Counter[str] = Counter()
    modifier_search: dict[str, ModifierFrames] = {}
    if modifier_budget is None:
        modifier_budget = ModifierBudget()
    for attempt in range(1, max_attempts + 1):
        try:
            (
                sentence,
                requested,
                optional_choices,
                lexical_relaxations,
            ) = _realize(
                rule,
                project.registry,
                fixtures,
                rng,
                locked_bindings=locked_bindings,
                identity_bindings=identity_bindings,
                excluded_bindings=excluded_bindings,
                generation_mode=generation_mode,
                structural_target=structural_target,
                optional_choices_required=_optional_choices,
                modifier_search=modifier_search,
                modifier_budget=modifier_budget,
            )
        except (_OptionalBindingConflict, ModifierSearchLimit):
            raise
        except GenerationError as exc:
            last_realization_error = exc
            failure_causes[str(exc)] += 1
            continue
        try:
            context_before, context_after, prefix = _realize_context(
                rule,
                project.registry,
                fixtures,
                rng,
                locked_bindings=locked_bindings,
                identity_bindings=identity_bindings,
                target_bindings=requested,
            )
        except GenerationError as exc:
            last_realization_error = exc
            failure_causes[str(exc)] += 1
            continue
        if prefix:
            if rule.generation_context.host.relation == "report":
                sentence, prefix = prefix + ".", sentence.removesuffix(".")
            connector = "" if sentence.startswith((",", ";", ":")) else " "
            sentence = prefix + connector + sentence[:1].lower() + sentence[1:]
        readings = [
            analyze(
                surface,
                project.registry,
                sentence_index=index,
                tracing=True,
            )
            for index, surface in enumerate(
                (*context_before, sentence, *context_after)
            )
        ]
        reading = readings[len(context_before)]
        try:
            doc = run_document(readings, project.registry)
            if rule.generation_context and rule.generation_context.question:
                sentence = compose_question(project, rule, sentence, doc, rng)
                reading, doc = verify_question(project, rule, sentence)
        except GenerationError as exc:
            last_realization_error = exc
            failure_causes[str(exc)] += 1
            continue
        except ArithmeticError as exc:
            last_realization_error = GenerationError(
                "ordinary round trip rejected generated numeric values: "
                f"{type(exc).__name__}: {exc}"
            )
            failure_causes[str(last_realization_error)] += 1
            continue
        if not _valid_counts(rule, doc.store.facts, project.registry):
            last_realization_error = GenerationError("context needs positive whole counts")
            failure_causes[str(last_realization_error)] += 1
            continue
        if rule.generation_context is not None:
            missing_context = rule.generation_context.missing_fact_counts(doc.store.facts)
            if missing_context:
                last_realization_error = GenerationError(
                    "context did not realize required facts: "
                    + ", ".join(
                        f"{kind} missing {count}"
                        for kind, count in sorted(missing_context.items())
                    )
                )
                failure_causes[str(last_realization_error)] += 1
                continue
        results = doc.rule_results.get(reading.sentence_index, [])
        target_results = [
            result for result in results if result.match.rule.id == rule.id
        ]
        safety_boundary_is_clean = (
            generation_mode != "safety_boundary"
            or (
                not _premise_match_results(results)
                and not any(f.provenance.sentence == reading.sentence_index for f in doc.store.facts)
            )
        )
        if not safety_boundary_is_clean:
            last_realization_error = GenerationError(
                "safety boundary admitted a premise or a fact in the target sentence"
            )
            failure_causes[str(last_realization_error)] += 1
        target_structure_realized = True
        if structural_target is not None:
            kind, _, value = structural_target.partition(":")
            if kind == "fact":
                fact_kind = value.split("(", 1)[0]
                target_structure_realized = any(
                    type(fact).__name__ == _fact_kind_type_name(fact_kind)
                    for result in target_results
                    for fact in result.facts
                )
            elif kind == "surface":
                target_structure_realized = bool(target_results)
        matched = safety_boundary_is_clean and target_structure_realized and (
            generation_mode == "lexical_boundary" or any(
                result.match.rule.id == rule.id
                and _strict_round_trip_result(
                    result, requested, reading, project.registry, results, doc.store.facts
                )
                for result in results
            )
        )
        # A successful match may still leave a required complement or
        # reference unresolved. Keep the first diagnostic for inspection
        # if no clean realization exists, including when bindings are pinned.
        # Some readers deliberately leave a comparison standard open.
        # Retrying those cannot supply the missing discourse context.
        unresolved = matched and generation_mode == "strict" and any(
            ob.need in {"refers", "object", "dobj"} and not ob.met and not ob.optional
            for unit in reading.units for ob in unit.obligations()
        )
        if pending_diagnostic and (not matched or unresolved):
            continue
        last_sentence = sentence
        last_bindings = requested
        last_results = results
        last_doc = doc
        last_reading = reading
        last_optional_choices = optional_choices
        last_lexical_relaxations = lexical_relaxations
        last_context_before = context_before
        last_context_after = context_after
        if matched and not unresolved:
            break
        pending_diagnostic = unresolved
    if last_doc is None or last_reading is None:
        profile = "; ".join(
            f"{count}× {cause}"
            for cause, count in sorted(
                failure_causes.items(),
                key=lambda item: (-item[1], item[0]),
            )[:3]
        )
        raise GenerationError(
            f"{rule.id} could not realize a sentence after {max_attempts} "
            f"deterministic attempts: {last_realization_error}"
            + (f"; failure profile: {profile}" if profile else "")
        )
    return _candidate_from_reading(
        project,
        rule=rule,
        target_rule_id=rule.id,
        sentence=last_sentence,
        seed=seed,
        requested_bindings=last_bindings,
        attempts=attempt,
        fixtures=fixtures,
        reading=last_reading,
        document=last_doc,
        results=last_results,
        generation_mode=generation_mode,
        optional_choices=last_optional_choices,
        lexical_relaxations=last_lexical_relaxations,
        context_before=last_context_before,
        context_after=last_context_after,
    )


def generate_minimal_pair(
    project: Project,
    *,
    rule_id: str,
    base_seed: int,
    original_bindings: dict[str, str],
    reroll_slot: str,
    max_attempts: int = 64,
) -> GenerationCandidate:
    """Reroll one slot while locking every other realized binding."""

    rule = next(
        (candidate for candidate in project.registry.rules if candidate.id == rule_id),
        None,
    )
    if rule is None:
        raise GenerationError(f"unknown premise rule {rule_id!r}")
    seq = _flat_sentence(rule)
    if seq is None:
        raise GenerationError(
            f"{rule_id} has no flat sentence pattern for a single-slot reroll"
        )
    slots = {
        token.slot
        for _, token, _ in _leaf_tokens(seq)
        if token.slot is not None
    }
    if reroll_slot not in slots:
        raise GenerationError(
            f"{reroll_slot!r} is not a realizable slot in {rule_id}"
        )
    original = original_bindings.get(reroll_slot)
    if original is None:
        raise GenerationError(
            f"the pinned candidate has no binding for slot {reroll_slot!r}"
        )

    fixtures = _load_fixtures(project.root)
    slot_tokens = [
        token
        for _, token, _ in _leaf_tokens(seq)
        if token.slot == reroll_slot
    ]
    if not any(
        filler.surface.casefold() != original.casefold()
        for token in slot_tokens
        for filler in _domain(token, project.registry, fixtures)
    ):
        raise GenerationError(
            f"slot {reroll_slot!r} has no project-backed alternative to {original!r}"
        )

    locked = {
        slot: surface
        for slot, surface in original_bindings.items()
        if slot in slots and slot != reroll_slot
    }
    seed_material = "\0".join(
        (
            project.registry.fingerprint,
            str(base_seed),
            rule_id,
            reroll_slot,
            repr(sorted(original_bindings.items())),
        )
    )
    pair_seed = int.from_bytes(
        hashlib.sha256(seed_material.encode()).digest()[:8], "big"
    ) & ((1 << 63) - 1)
    return generate_candidate(
        project,
        rule_id=rule_id,
        seed=pair_seed,
        max_attempts=max_attempts,
        locked_bindings=locked,
        excluded_bindings={reroll_slot: original},
    )
