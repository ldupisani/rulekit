"""Designer-only generation observations and exploration status.

Successful fresh realizations and failed fresh attempts use separate
append-only ledgers. Neither contains human judgments, and runtime reading,
matching, inference, and benchmarks never import them.
"""

from __future__ import annotations

from .. import cache as disk_cache

import json
import random
import uuid
from collections import Counter, OrderedDict, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..data.project import Project
from .candidate import GenerationCandidate, GenerationObjective
from .catalog_cache import catalogue_items, catalogue_progress, catalogue_stage
from .constraints import _reference_form_allowed, _selectional_assignment_compatible
from .reviews import SourceLocation, premise_review_target_counts, read_reviews
from .sample import (
    GenerationError,
    _Filler,
    _FixtureCacheKey,
    _absent_categories,
    _category_membership_requirements,
    _distinct_measure_groups,
    _domain,
    _flat_sentence,
    _filler_in_category,
    _leaf_tokens,
    _load_fixtures,
    _measure_key,
    _measure_key_assignment_exists,
    _outside_categories,
    _outside_slot_categories,
    _slot_category_exclusions,
    _token_nodes,
    _unbound_optional_paths,
    list_rule_availability,
)


_PROBE_CACHE_LOCK = RLock()
_PROBE_CACHE: OrderedDict[
    tuple[str, _FixtureCacheKey], tuple["ProbePlacement", ...]
] = OrderedDict()
_MAX_PROBE_CACHE_ENTRIES = 16


class ExplorationFiller(BaseModel):
    """One lexicon-backed filler used by a successful realization."""

    model_config = ConfigDict(extra="forbid")

    slot: str = Field(min_length=1, max_length=128)
    token_index: int = Field(ge=0, le=1024)
    identity: str = Field(min_length=1, max_length=256)
    surface: str = Field(min_length=1, max_length=512)
    source: SourceLocation


class ExplorationEvent(BaseModel):
    """The bounded durable shape of one fresh generation observation."""

    model_config = ConfigDict(extra="forbid")

    candidate_id: str = Field(min_length=1, max_length=128)
    rule_id: str = Field(min_length=1, max_length=256)
    seed: int
    registry_fingerprint: str = Field(min_length=8, max_length=128)
    fillers: list[ExplorationFiller] = Field(default_factory=list, max_length=64)
    objective: GenerationObjective = "least_attempted_rule"
    filters: list[str] = Field(default_factory=list, max_length=64)
    target_signature: str | None = Field(default=None, max_length=512)
    structural_signatures: list[str] = Field(default_factory=list, max_length=128)
    phenomena: list[str] = Field(default_factory=list, max_length=64)


class DurableExplorationEvent(ExplorationEvent):
    """An observation after server-owned identity and time are attached."""

    id: str = Field(pattern=r"^exp-[0-9a-f]{16}$")
    project: str = Field(min_length=1, max_length=256)
    timestamp: str = Field(min_length=20, max_length=64)


class ExplorationFailure(BaseModel):
    """The bounded durable input for one unsuccessful fresh attempt."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(min_length=1, max_length=256)
    seed: int
    registry_fingerprint: str = Field(min_length=8, max_length=128)
    probe: ExplorationFiller | None = None
    error: str = Field(min_length=1, max_length=4000)
    objective: GenerationObjective = "least_attempted_rule"
    filters: list[str] = Field(default_factory=list, max_length=64)
    target_signature: str | None = Field(default=None, max_length=512)


class DurableExplorationFailure(ExplorationFailure):
    """A failed attempt after server-owned identity and time are attached."""

    id: str = Field(pattern=r"^fail-[0-9a-f]{16}$")
    project: str = Field(min_length=1, max_length=256)
    timestamp: str = Field(min_length=20, max_length=64)


@dataclass(frozen=True)
class ProbePlacement:
    """One rule slot through which a lexicon identity can be realized."""

    rule_id: str
    slot: str
    token_index: int
    identity: str
    surfaces: tuple[str, ...]


@dataclass(frozen=True)
class ExplorationSelection:
    """A deterministic least-explored rule and optional lexical probe."""

    rule_id: str
    locked_bindings: dict[str, str]
    probe: dict[str, Any] | None
    objective: GenerationObjective = "least_attempted_rule"
    filters: tuple[str, ...] = ()
    target_signature: str | None = None


_NUMERIC_SLOT_TYPES = frozenset(
    {
        "counted",
        "fraction",
        "multiplier",
        "nonunit_multiplier",
        "number",
        "percent",
        "ratio",
    }
)
_GENERATION_OBJECTIVES = frozenset(
    {
        "least_attempted_rule",
        "least_generated_rule",
        "least_reviewed_rule",
        "least_validated_rule",
        "least_covered_structure",
        "review_attention",
        "random",
    }
)


def _declaration_profile():
    from dataclasses import fields
    from ..kernel.operands import Declaration

    names = sorted(f.name for f in fields(Declaration) if f.name != "provenance")
    return {"phenomena": ["notation"], "categories": [], "slot_types": [],
            "fact_types": [Declaration.__name__],
            "structural_signatures": [f"fact:declaration({','.join(names)})"]}


def _rule_profile(project: Project, rule: Any) -> dict[str, list[str]]:
    """Return vocabulary-free structural tags and atomic coverage targets."""

    seq = _flat_sentence(rule) or []
    if any(t.syntax for t in seq):
        return _declaration_profile()
    tokens = list(_token_nodes(seq))
    categories: set[str] = set()
    slot_types: set[str] = set()
    phenomena: set[str] = set()
    signatures: set[str] = set()

    for token_no, (_, token, _) in enumerate(tokens):
        if token.opt is not None:
            phenomena.add("optional_branches")
            signatures.update(
                {
                    f"optional:{token_no}:included",
                    f"optional:{token_no}:omitted",
                }
            )
            continue
        if len(token.lit_options) > 1:
            phenomena.add("literal_alternatives")
            signatures.update(
                f"literal:{token_no}:{option.casefold()}"
                for option in token.lit_options
            )
        if token.type is not None:
            slot_types.add(token.type)
        for category in (
            token.cat,
            token.common_noun_cat,
            token.bare_reference_category,
        ):
            if category is not None:
                categories.update(project.registry.cat_ancestors(category))

    declared_categories = set(project.registry.category_parents) | set(
        project.registry.category_members
    )

    def collect_declared_categories(value: Any) -> None:
        if isinstance(value, str) and value in declared_categories:
            categories.update(project.registry.cat_ancestors(value))
        elif isinstance(value, dict):
            for child in value.values():
                collect_declared_categories(child)
        elif isinstance(value, list):
            for child in value:
                collect_declared_categories(child)

    for predicate in rule.where:
        dumped = predicate.model_dump(exclude_none=True)
        collect_declared_categories(dumped)
        if set(dumped) & {"absent", "slot_not_category", "unbound"}:
            phenomena.add("negative_constraints")

    roots = {
        project.registry.root_sense(category)
        for category in categories
    } | slot_types
    if "pronoun" in roots:
        phenomena.add("pronouns")
    if roots & {"adjective", "adverb", "comparative"}:
        phenomena.add("modifiers")
    if roots & {"preposition", "adposition"}:
        phenomena.add("prepositions")
    if "modal" in roots or "modal" in categories:
        phenomena.add("modals")
    if roots & {"time", "temporal"} or "temporal" in categories:
        phenomena.add("temporal")
    if roots & {"conjunction", "coordination"} or "span" in slot_types:
        phenomena.add("coordination_or_spans")
    if slot_types & _NUMERIC_SLOT_TYPES:
        phenomena.add("numeric")
    if "sentences" in rule.match:
        phenomena.add("multi_sentence")
    if rule.question_assumption:
        phenomena.add("question_assumption")

    fact_types = {emit.fact for emit in rule.emits}
    signatures.update(
        f"fact:{emit.fact}({','.join(sorted(emit.fields))})"
        for emit in rule.emits
    )
    if not signatures:
        signatures.add("surface:base")
    return {
        "phenomena": sorted(phenomena),
        "categories": sorted(categories),
        "slot_types": sorted(slot_types),
        "fact_types": sorted(fact_types),
        "structural_signatures": sorted(signatures),
    }


def _candidate_structural_signatures(
    candidate: GenerationCandidate,
) -> tuple[str, ...]:
    """Project one successful round trip onto atomic structural outcomes."""

    signatures: set[str] = set()
    for premise in candidate.premises:
        if premise.slot_type == "optional" and premise.binding in {
            "included",
            "omitted",
        }:
            signatures.add(
                f"optional:{premise.index}:{premise.binding}"
            )
        elif (
            premise.kind == "token"
            and premise.expression.startswith("literal ")
            and " | " in premise.expression
            and premise.binding
        ):
            signatures.add(
                f"literal:{premise.index}:{premise.binding.casefold()}"
            )
    for match in candidate.actual_matches:
        if match.rule_id != candidate.target_rule:
            continue
        for fact in match.emitted_facts:
            fact_type = str(fact.get("type", ""))
            snake = "".join(
                ("_" + char.lower()) if char.isupper() else char
                for char in fact_type
            ).lstrip("_")
            if snake:
                derivation = fact.get("derivation", {})
                templates = (
                    derivation.get("templates", {})
                    if isinstance(derivation, dict)
                    else {}
                )
                fields = templates or fact.get("fields", {})
                field_names = (
                    sorted(fields) if isinstance(fields, dict) else []
                )
                signatures.add(
                    f"fact:{snake}({','.join(field_names)})"
                )
    if not signatures and candidate.target_status in {"matched", "shadowed"}:
        signatures.add("surface:base")
    return tuple(sorted(signatures))


def _filter_tags(profile: dict[str, list[str]]) -> set[str]:
    return {
        *(f"phenomenon:{value}" for value in profile["phenomena"]),
        *(f"category:{value}" for value in profile["categories"]),
        *(f"fact:{value}" for value in profile["fact_types"]),
        *(f"slot_type:{value}" for value in profile["slot_types"]),
    }


def exploration_path(project: Project) -> Path:
    """The one durable event path; callers cannot supply another."""

    return project.root / "generation" / "exploration.jsonl"


def exploration_failure_path(project: Project) -> Path:
    """The fixed failed-attempt path; callers cannot supply another."""

    return project.root / "generation" / "failures.jsonl"


def _probe_catalog(project: Project) -> tuple[ProbePlacement, ...]:
    fixtures = _load_fixtures(project.root)
    cache_key = (project.registry.fingerprint, fixtures.cache_key)
    with _PROBE_CACHE_LOCK:
        cached = _PROBE_CACHE.get(cache_key)
        if cached is not None:
            _PROBE_CACHE.move_to_end(cache_key)
            return cached
    persist = getattr(project.registry, "_disk_revision", None)
    catalogue_stage("cache")
    rows = disk_cache.get("probes", cache_key) if persist else None
    if rows is not None:
        catalog = tuple(ProbePlacement(rule, slot, index, identity, tuple(forms))
                        for rule, slot, index, identity, forms in rows)
    else:
        catalog = _build_probe_catalog(project, fixtures)
        if persist:
            catalogue_stage("saving")
            disk_cache.put("probes", cache_key, [list(vars(entry).values()) for entry in catalog])
    with _PROBE_CACHE_LOCK:
        _PROBE_CACHE[cache_key] = catalog
        _PROBE_CACHE.move_to_end(cache_key)
        while len(_PROBE_CACHE) > _MAX_PROBE_CACHE_ENTRIES:
            _PROBE_CACHE.popitem(last=False)
    return catalog


def _probe_candidates(domain, rule_id, slot, completed, total):
    """Keep slow slot checks visible without publishing on every candidate."""
    report = catalogue_progress.get()
    if report is None:
        return domain

    def checked():
        for index, filler in enumerate(domain):
            if index % 32 == 0:
                report(dict(stage="compatibility", completed=completed, total=total,
                            rule=rule_id, slot=slot, checked=index, candidates=len(domain)))
            yield filler

    return checked()


def _build_probe_catalog(project, fixtures):
    supported = {
        item.id for item in list_rule_availability(project) if item.supported
    }
    catalog_entries: list[ProbePlacement] = []
    grouped_domains: dict[int, tuple[list[_Filler], dict[str, tuple[str, ...]]]] = {}

    def group_surfaces(fillers: Iterable[_Filler]) -> dict[str, tuple[str, ...]]:
        grouped: dict[str, set[str]] = defaultdict(set)
        for filler in fillers:
            if (
                filler.identity in project.registry.lexicon
                and filler.identity in project.source_index.lexicon
            ):
                grouped[filler.identity].add(filler.surface)
        return {
            identity: tuple(sorted(values, key=str.casefold))
            for identity, values in grouped.items()
        }
    rules = [rule for rule in project.registry.rules if rule.id in supported]
    for completed, rule in enumerate(catalogue_items("compatibility", rules)):
        absent_categories = _absent_categories(rule)
        slot_category_exclusions = _slot_category_exclusions(rule)
        seq = _flat_sentence(rule) or []
        unbound_optional_paths = _unbound_optional_paths(rule, seq)
        distinct_measure_groups = _distinct_measure_groups(rule)
        tokens_by_slot = {
            token.slot: token
            for _, token, _ in _leaf_tokens(seq)
            if token.slot is not None
        }
        measure_slots = {
            name for group in distinct_measure_groups for name in group
        }
        measure_domains = {
            name: [
                filler
                for filler in _domain(
                    tokens_by_slot[name], project.registry, fixtures
                )
                if _outside_categories(
                    filler, absent_categories, project.registry
                )
                and _outside_slot_categories(
                    filler,
                    name,
                    slot_category_exclusions,
                    project.registry,
                )
            ]
            for name in measure_slots
            if name in tokens_by_slot
        }
        measure_key_domains = {
            name: tuple(
                dict.fromkeys(_measure_key(filler) for filler in domain)
            )
            for name, domain in measure_domains.items()
        }
        measure_extension_cache: dict[
            tuple[str, tuple[str, str | None, str | None]], bool
        ] = {}

        def measure_assignment_extends(
            slot_name: str,
            filler: Any,
        ) -> bool:
            cache_key = (slot_name, _measure_key(filler))
            if cache_key not in measure_extension_cache:
                measure_extension_cache[cache_key] = (
                    _measure_key_assignment_exists(
                        distinct_measure_groups,
                        measure_key_domains,
                        {slot_name: cache_key[1]},
                    )
                )
            return measure_extension_cache[cache_key]
        category_membership_requirements = (
            _category_membership_requirements(rule)
        )
        membership_slots = {
            name
            for group, _ in category_membership_requirements
            for name in group
        }
        membership_domains = {
            name: [
                filler
                for filler in _domain(
                    tokens_by_slot[name], project.registry, fixtures
                )
                if _outside_categories(
                    filler, absent_categories, project.registry
                )
                and _outside_slot_categories(
                    filler,
                    name,
                    slot_category_exclusions,
                    project.registry,
                )
            ]
            for name in membership_slots
            if name in tokens_by_slot
        }

        def category_membership_assignment_extends(
            slot_name: str,
            filler: Any,
        ) -> bool:
            return all(
                all(
                    other_name == slot_name
                    or any(
                        _filler_in_category(
                            candidate, category, project.registry
                        )
                        == _filler_in_category(
                            filler, category, project.registry
                        )
                        for candidate in membership_domains.get(
                            other_name, ()
                        )
                    )
                    for other_name in group
                )
                for group, category in category_membership_requirements
                if slot_name in group
            )
        leaves = list(_leaf_tokens(seq))
        verb_selectional_requirements = tuple(
            pred.verb_roles_compatible
            for pred in rule.where
            if pred.verb_roles_compatible is not None
        )
        selectional_verb_domains = {
            compat.verb: [
                cand
                for cand in _domain(
                    tokens_by_slot[compat.verb], project.registry, fixtures
                )
                if _outside_categories(
                    cand, absent_categories, project.registry
                )
                and _outside_slot_categories(
                    cand,
                    compat.verb,
                    slot_category_exclusions,
                    project.registry,
                )
            ]
            for compat in verb_selectional_requirements
            if compat.verb in tokens_by_slot
        }

        def selectional_assignment_extends(slot_name: str, filler: Any) -> bool:
            for compat in verb_selectional_requirements:
                mapped_slots = {
                    slot
                    for slots in compat.roles.values()
                    for slot in slots
                }
                if slot_name == compat.verb:
                    if not _selectional_assignment_compatible(
                        filler, {}, compat, project.registry
                    ):
                        return False
                elif slot_name in mapped_slots:
                    verb_dom = selectional_verb_domains.get(compat.verb, ())
                    if not any(
                        _selectional_assignment_compatible(
                            verb_cand, {slot_name: filler}, compat, project.registry
                        )
                        for verb_cand in verb_dom
                    ):
                        return False
            return True

        required_slots = {
            token.slot
            for _, token, optional_ancestors in leaves
            if token.slot is not None and not optional_ancestors
        }
        slot_optional_ancestors = {
            token.slot: set(optional_ancestors)
            for _, token, optional_ancestors in leaves
            if token.slot is not None
        }

        def _partner_active(slot_name: str, partner_name: str) -> bool:
            if partner_name in required_slots:
                return True
            partner_anc = slot_optional_ancestors.get(partner_name)
            slot_anc = slot_optional_ancestors.get(slot_name)
            return bool(partner_anc and slot_anc and partner_anc <= slot_anc)

        reg = project.registry
        attr_compat_keys = set(reg.attribute_compatibility)

        def _word_ancestors(identity: str) -> set[str]:
            return {
                cat
                for direct in reg.word_categories.get(identity, ())
                for cat in reg.cat_ancestors(direct)
            }

        attribute_requirements = tuple(
            pred.attribute_compatible
            for pred in rule.where
            if pred.attribute_compatible is not None
        )
        attribute_slots = {
            slot
            for compat in attribute_requirements
            for slot in (compat.attribute, compat.noun)
        }
        attribute_identity_domains = {
            name: tuple(
                dict.fromkeys(
                    cand.identity
                    for cand in _domain(tokens_by_slot[name], reg, fixtures)
                    if _outside_categories(cand, absent_categories, reg)
                    and _outside_slot_categories(
                        cand, name, slot_category_exclusions, reg
                    )
                )
            )
            for name in attribute_slots
            if name in tokens_by_slot
        }
        attribute_domain_ancestors = {
            name: {
                cat
                for identity in ids
                for direct in reg.word_categories.get(identity, ())
                for cat in reg.cat_ancestors(direct)
            }
            for name, ids in attribute_identity_domains.items()
        }
        attribute_has_undeclared = {
            name: any(
                not (_word_ancestors(identity) & attr_compat_keys)
                for identity in ids
            )
            for name, ids in attribute_identity_domains.items()
        }
        attr_allowed_noun_cats = [
            {
                nc
                for ac in (
                    attribute_domain_ancestors.get(compat.attribute, set())
                    & attr_compat_keys
                )
                for nc in reg.attribute_compatibility[ac]
            }
            for compat in attribute_requirements
        ]
        attr_allowed_attr_cats = [
            {
                ac
                for ac, ncs in reg.attribute_compatibility.items()
                if any(
                    nc in attribute_domain_ancestors.get(compat.noun, set())
                    for nc in ncs
                )
            }
            for compat in attribute_requirements
        ]

        def attribute_assignment_extends(slot_name: str, filler: Any) -> bool:
            ancs = _word_ancestors(filler.identity)
            for idx, compat in enumerate(attribute_requirements):
                if (
                    slot_name == compat.attribute
                    and _partner_active(slot_name, compat.noun)
                    and compat.noun in attribute_domain_ancestors
                ):
                    if compat.when_declared and not (ancs & attr_compat_keys):
                        continue
                    if not (ancs & attr_allowed_attr_cats[idx]):
                        return False
                elif (
                    slot_name == compat.noun
                    and _partner_active(slot_name, compat.attribute)
                    and compat.attribute in attribute_domain_ancestors
                ):
                    if compat.when_declared and attribute_has_undeclared.get(
                        compat.attribute, False
                    ):
                        continue
                    if not (ancs & attr_allowed_noun_cats[idx]):
                        return False
            return True

        modifier_host_requirements = tuple(
            pred.modifier_host_compatible
            for pred in rule.where
            if pred.modifier_host_compatible is not None
            and pred.modifier_host_compatible.host_type == "noun"
            and pred.modifier_host_compatible.nominal_host is None
        )
        modifier_host_slots = {
            compat.modifier for compat in modifier_host_requirements
        }
        modifier_host_ancestors = {
            compat.host: {
                cat
                for cand in _domain(tokens_by_slot[compat.host], reg, fixtures)
                if _outside_categories(cand, absent_categories, reg)
                and _outside_slot_categories(
                    cand, compat.host, slot_category_exclusions, reg
                )
                for direct in reg.word_categories.get(cand.identity, ())
                for cat in reg.cat_ancestors(direct)
            }
            for compat in modifier_host_requirements
            if compat.host in tokens_by_slot
        }
        mod_allowed_cats = [
            {
                mc
                for mc, hcs in reg.nominal_host_boundaries.items()
                if any(
                    hc in modifier_host_ancestors.get(compat.host, set())
                    for hc in hcs
                )
            }
            for compat in modifier_host_requirements
        ]

        def modifier_host_extends(slot_name: str, filler: Any) -> bool:
            ancs = _word_ancestors(filler.identity)
            for idx, compat in enumerate(modifier_host_requirements):
                if (
                    slot_name == compat.modifier
                    and _partner_active(slot_name, compat.host)
                    and compat.host in modifier_host_ancestors
                ):
                    if not (ancs & mod_allowed_cats[idx]):
                        return False
            return True
        partitive_requirements = tuple(
            pred.partitive_compatible
            for pred in rule.where
            if pred.partitive_compatible is not None
        )
        partitive_slots = {
            slot
            for compat in partitive_requirements
            for slot in (compat.measure, compat.substance)
        }
        partitive_qualifier_domains = {
            compat.measure: {f.qualifier for f in _domain(tokens_by_slot[compat.measure], project.registry, fixtures)
                             if f.qualifier}
            for compat in partitive_requirements if compat.use_qualifier
        }
        partitive_identity_domains = {
            name: tuple(
                dict.fromkeys(
                    cand.identity
                    for cand in _domain(
                        tokens_by_slot[name], project.registry, fixtures
                    )
                    if _outside_categories(
                        cand, absent_categories, project.registry
                    )
                    and _outside_slot_categories(
                        cand,
                        name,
                        slot_category_exclusions,
                        project.registry,
                    )
                )
            )
            for name in partitive_slots
            if name in tokens_by_slot
        }

        def partitive_assignment_extends(slot_name: str, filler: Any) -> bool:
            for compat in partitive_requirements:
                if (
                    slot_name == compat.measure
                    and compat.substance in required_slots
                    and compat.substance in partitive_identity_domains
                ):
                    if not any(
                        project.registry.partitive_applies_to(
                            (filler.qualifier or "") if compat.use_qualifier else filler.identity, substance_id
                        )
                        for substance_id in partitive_identity_domains[
                            compat.substance
                        ]
                    ):
                        return False
                elif (
                    slot_name == compat.substance
                    and compat.measure in required_slots
                    and compat.measure in partitive_identity_domains
                ):
                    if not any(
                        project.registry.partitive_applies_to(
                            measure_id, filler.identity
                        )
                        for measure_id in (partitive_qualifier_domains[compat.measure]
                                           if compat.use_qualifier else partitive_identity_domains[compat.measure])
                    ):
                        return False
            return True

        bound_cat_reqs_list = [
            (pred.bound_requires_category.slot, pred.bound_requires_category.cat)
            for pred in rule.where
            if pred.bound_requires_category is not None
            and pred.bound_requires_category.bound_cat is None
            and (
                pred.bound_requires_category.bound == pred.bound_requires_category.slot
                or pred.bound_requires_category.bound in required_slots
            )
        ]
        # A required slot's generation_where category still constrains an
        # unpinned partner when a same_lemma_outside slot is pinned as a probe.
        gen_required_cats = [
            (pred.bound_requires_category.slot, pred.bound_requires_category.cat)
            for pred in rule.generation_where
            if pred.bound_requires_category is not None
            and pred.bound_requires_category.bound_cat is None
            and not pred.bound_requires_category.allow_proper_name
            and pred.bound_requires_category.slot in required_slots
        ]
        for pred in rule.where:
            if (
                pred.same_category_membership is not None
                and pred.same_category_membership.same_lemma_outside
            ):
                group = tuple(pred.same_category_membership.slots)
                outer_cat = pred.same_category_membership.cat
                for req_slot, req_cat in (*bound_cat_reqs_list, *gen_required_cats):
                    if req_slot in group and req_cat != outer_cat:
                        for other in group:
                            if other != req_slot:
                                bound_cat_reqs_list.append((other, req_cat))
        bound_cat_reqs = tuple(dict.fromkeys(bound_cat_reqs_list))
        bound_cat_rejects = tuple(
            (pred.bound_rejects_category.slot, pred.bound_rejects_category.cat)
            for pred in rule.where
            if pred.bound_rejects_category is not None
            and (
                pred.bound_rejects_category.bound == pred.bound_rejects_category.slot
                or pred.bound_rejects_category.bound in required_slots
            )
        )
        bound_cat_slots = {
            slot for slot, _ in (*bound_cat_reqs, *bound_cat_rejects)
        }

        def bound_category_ok(slot_name: str, filler: Any) -> bool:
            for req_slot, cat in bound_cat_reqs:
                if req_slot == slot_name and not _filler_in_category(
                    filler, cat, project.registry
                ):
                    return False
            for rej_slot, cat in bound_cat_rejects:
                if rej_slot == slot_name and _filler_in_category(
                    filler, cat, project.registry
                ):
                    return False
            return True

        number_compatible_groups = tuple(
            tuple(pred.number_compatible)
            for pred in rule.where
            if pred.number_compatible
        )
        same_number_groups = tuple(
            tuple(pred.same_number)
            for pred in rule.where
            if pred.same_number
        )
        number_slots = {
            name
            for group in (*number_compatible_groups, *same_number_groups)
            for name in group
        }
        required_slot_numbers = {
            name: {
                cand.number
                for cand in _domain(tokens_by_slot[name], project.registry, fixtures)
                if _outside_categories(cand, absent_categories, project.registry)
                and _outside_slot_categories(
                    cand, name, slot_category_exclusions, project.registry
                )
                and bound_category_ok(name, cand)
            }
            for name in number_slots
            if name in required_slots and name in tokens_by_slot
        }

        def number_assignment_extends(slot_name: str, filler: Any) -> bool:
            for group in number_compatible_groups:
                if slot_name not in group or filler.number is None:
                    continue
                for other in group:
                    if other == slot_name or other not in required_slot_numbers:
                        continue
                    other_nums = required_slot_numbers[other]
                    if filler.number not in other_nums and None not in other_nums:
                        return False
            for group in same_number_groups:
                if slot_name not in group:
                    continue
                if filler.number is None:
                    return False
                for other in group:
                    if other == slot_name or other not in required_slot_numbers:
                        continue
                    if filler.number not in required_slot_numbers[other]:
                        return False
            return True

        same_lemma_groups = tuple(
            tuple(pred.same_lemma)
            for pred in rule.where
            if pred.same_lemma
        )
        same_lemma_slots = {
            name for group in same_lemma_groups for name in group
        }
        same_lemma_identities = {
            name: {
                cand.identity
                for cand in _domain(tokens_by_slot[name], project.registry, fixtures)
                if _outside_categories(cand, absent_categories, project.registry)
                and _outside_slot_categories(
                    cand, name, slot_category_exclusions, project.registry
                )
                and bound_category_ok(name, cand)
                and selectional_assignment_extends(name, cand)
            }
            for name in same_lemma_slots
            if name in tokens_by_slot
        }
        same_lemma_allowed: dict[str, set[str]] = {}
        for group in same_lemma_groups:
            req_members = [
                name
                for name in group
                if name in required_slots and name in same_lemma_identities
            ]
            if not req_members:
                continue
            for name in group:
                if name not in same_lemma_identities:
                    continue
                others = [other for other in req_members if other != name]
                if not others:
                    continue
                target = set.intersection(
                    *(same_lemma_identities[other] for other in others)
                )
                if target & same_lemma_identities[name]:
                    if name in same_lemma_allowed:
                        same_lemma_allowed[name] &= target
                    else:
                        same_lemma_allowed[name] = set(target)

        def same_lemma_extends(slot_name: str, filler: Any) -> bool:
            allowed = same_lemma_allowed.get(slot_name)
            return allowed is None or filler.identity in allowed

        less_than_pairs = tuple(
            (pred.less_than[0], pred.less_than[1])
            for pred in rule.where
            if pred.less_than is not None
        )
        less_than_slots = {
            name for pair in less_than_pairs for name in pair
        }

        def _probe_order_value(item: Any) -> float | None:
            if item.value is not None:
                return float(item.value)
            for key in (item.qualifier, item.identity, item.surface.casefold()):
                if key:
                    idx = project.registry.attrs.get(key, {}).get("ordinal_index")
                    if isinstance(idx, (int, float)):
                        return float(idx)
            return None

        less_than_bounds: dict[str, tuple[float | None, float | None]] = {}
        for left_slot, right_slot in less_than_pairs:
            if left_slot in required_slots and right_slot in required_slots:
                left_vals = [
                    v for cand in _domain(tokens_by_slot[left_slot], project.registry, fixtures)
                    if (v := _probe_order_value(cand)) is not None
                ] if left_slot in tokens_by_slot else []
                right_vals = [
                    v for cand in _domain(tokens_by_slot[right_slot], project.registry, fixtures)
                    if (v := _probe_order_value(cand)) is not None
                ] if right_slot in tokens_by_slot else []
                if right_vals:
                    lo, hi = less_than_bounds.get(left_slot, (None, None))
                    max_r = max(right_vals)
                    less_than_bounds[left_slot] = (lo, max_r if hi is None else min(hi, max_r))
                if left_vals:
                    lo, hi = less_than_bounds.get(right_slot, (None, None))
                    min_l = min(left_vals)
                    less_than_bounds[right_slot] = (min_l if lo is None else max(lo, min_l), hi)

        def less_than_extends(slot_name: str, filler: Any) -> bool:
            bounds = less_than_bounds.get(slot_name)
            if bounds is None:
                return True
            val = _probe_order_value(filler)
            if val is None:
                return False
            lo, hi = bounds
            if lo is not None and not (val > lo):
                return False
            if hi is not None and not (val < hi):
                return False
            return True

        def preceding_possessive_state(idx: int) -> tuple[bool, bool]:
            if idx <= 0:
                return False, False
            can_poss = False
            must_poss = False
            blocked_branches: set[tuple[int, ...]] = set()
            for prev_idx in range(idx - 1, -1, -1):
                _, prev_tok, prev_anc = leaves[prev_idx]
                if not any(anc in blocked_branches for anc in prev_anc):
                    is_poss = prev_tok.cat is not None and (
                        prev_tok.cat == "possessive_determiner"
                        or any(
                            project.registry.word_in_category(w, "possessive_determiner")
                            for w in project.registry.category_members.get(prev_tok.cat, ())
                        )
                    )
                    if is_poss:
                        can_poss = True
                        if prev_idx == idx - 1 and not prev_anc:
                            must_poss = True
                if not prev_anc:
                    break
                blocked_branches.add(prev_anc[-1])
            return can_poss, must_poss

        def reference_form_reachable(token, filler, can_be_poss, must_be_poss):
            return (
                not must_be_poss and _reference_form_allowed(token, filler, project.registry, possessive=False)
                or can_be_poss and _reference_form_allowed(token, filler, project.registry, possessive=True)
            )

        for token_index, (_, token, optional_ancestors) in enumerate(leaves):
            if (
                token.slot is None
                or any(
                    ancestor in unbound_optional_paths
                    for ancestor in optional_ancestors
                )
            ):
                continue
            domain = _domain(token, project.registry, fixtures)
            exclusions = tuple(
                pair for pair in slot_category_exclusions if pair[0] == token.slot
            )
            measure = token.slot in measure_slots
            membership = token.slot in membership_slots
            selectional = any(
                token.slot == compat.verb
                or any(token.slot in slots for slots in compat.roles.values())
                for compat in verb_selectional_requirements
            )
            partitive = token.slot in partitive_slots
            attr_compat = token.slot in attribute_slots
            mod_host = token.slot in modifier_host_slots
            bound_cat = token.slot in bound_cat_slots
            num_compat = token.slot in number_slots
            same_lem = token.slot in same_lemma_slots
            lt_compat = token.slot in less_than_slots
            needs_ref_filter = bool(token.referential)
            can_be_poss, must_be_poss = (
                preceding_possessive_state(token_index)
                if (needs_ref_filter or token.possessed)
                else (False, False)
            )
            if token.possessed and must_be_poss:
                # Mirror constraints.py: when a possessive determiner unconditionally
                # precedes a possessed noun slot, only the bare head surface is realized.
                domain = tuple(
                    replace(
                        filler,
                        surface=(
                            project.registry.singular_to_plural.get(
                                filler.identity, filler.identity
                            )
                            if filler.number == "plural"
                            else filler.identity
                        ),
                    )
                    for filler in domain
                )
            if not (absent_categories or exclusions or measure or membership or selectional or partitive or attr_compat or mod_host or bound_cat or num_compat or same_lem or lt_compat or needs_ref_filter):
                # Hold the domain alongside its grouping so an evicted list's
                # identity cannot be reused during this build.
                key = id(domain)
                if key not in grouped_domains:
                    grouped_domains[key] = domain, group_surfaces(domain)
                grouped = grouped_domains[key][1]
            else:
                candidates = _probe_candidates(domain, rule.id, token.slot, completed, len(rules))
                grouped = group_surfaces(
                    filler for filler in candidates
                    if (not absent_categories or _outside_categories(
                        filler, absent_categories, project.registry
                    ))
                    and (not exclusions or _outside_slot_categories(
                        filler, token.slot, exclusions, project.registry
                    ))
                    and (not measure or measure_assignment_extends(token.slot, filler))
                    and (not membership or category_membership_assignment_extends(token.slot, filler))
                    and (not selectional or selectional_assignment_extends(token.slot, filler))
                    and (not partitive or partitive_assignment_extends(token.slot, filler))
                    and (not attr_compat or attribute_assignment_extends(token.slot, filler))
                    and (not mod_host or modifier_host_extends(token.slot, filler))
                    and (not bound_cat or bound_category_ok(token.slot, filler))
                    and (not num_compat or number_assignment_extends(token.slot, filler))
                    and (not same_lem or same_lemma_extends(token.slot, filler))
                    and (not lt_compat or less_than_extends(token.slot, filler))
                    and (not needs_ref_filter or reference_form_reachable(token, filler, can_be_poss, must_be_poss))
                )
            catalog_entries.extend(
                ProbePlacement(rule.id, token.slot, token_index, identity, surfaces)
                for identity, surfaces in grouped.items()
            )
    catalogue_stage("sorting")
    return tuple(sorted(
        catalog_entries,
        key=lambda entry: (entry.rule_id, entry.slot, entry.token_index, entry.identity),
    ))


def _candidate_fillers(
    project: Project, candidate: GenerationCandidate
) -> list[ExplorationFiller]:
    fixtures = _load_fixtures(project.root)
    rule = next(
        (
            item
            for item in project.registry.rules
            if item.id == candidate.target_rule
        ),
        None,
    )
    if rule is None:
        return []
    fillers: list[ExplorationFiller] = []
    seen: set[tuple[str, int, str, str]] = set()
    for token_index, (_, token, _) in enumerate(
        _leaf_tokens(_flat_sentence(rule) or [])
    ):
        if token.slot is None:
            continue
        surface = candidate.requested_bindings.get(token.slot)
        if surface is None:
            continue
        match = next(
            (
                filler
                for filler in _domain(token, project.registry, fixtures)
                if filler.surface.casefold() == surface.casefold()
            ),
            None,
        )
        if match is None or match.identity not in project.registry.lexicon:
            continue
        source = project.source_index.lexicon.get(match.identity)
        if source is None:
            continue
        key = (token.slot, token_index, match.identity, match.surface.casefold())
        if key in seen:
            continue
        seen.add(key)
        fillers.append(
            ExplorationFiller(
                slot=token.slot,
                token_index=token_index,
                identity=match.identity,
                surface=match.surface,
                source=SourceLocation.model_validate(source.to_json()),
            )
        )
    return fillers


def append_exploration(
    project: Project,
    candidate: GenerationCandidate,
    selection: ExplorationSelection | None = None,
) -> dict[str, Any]:
    """Append one successful fresh realization and return the durable row."""

    rule = next((item for item in project.registry.rules if item.id == candidate.target_rule), None)
    profile = _rule_profile(project, rule) if rule else _declaration_profile()
    event = ExplorationEvent(
        candidate_id=candidate.id,
        rule_id=candidate.target_rule,
        seed=candidate.seed,
        registry_fingerprint=candidate.registry_fingerprint,
        fillers=_candidate_fillers(project, candidate),
        objective=(
            selection.objective
            if selection is not None
            else "least_attempted_rule"
        ),
        filters=list(selection.filters) if selection is not None else [],
        target_signature=(
            selection.target_signature if selection is not None else None
        ),
        structural_signatures=list(
            _candidate_structural_signatures(candidate)
        ),
        phenomena=profile["phenomena"],
    )
    record = DurableExplorationEvent(
        **event.model_dump(),
        id="exp-" + uuid.uuid4().hex[:16],
        project=project.doc.name,
        timestamp=datetime.now(timezone.utc).isoformat(),
    ).model_dump()
    path = exploration_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, sort_keys=True) + "\n")
    return record


def append_exploration_failure(
    project: Project,
    selection: ExplorationSelection,
    *,
    seed: int,
    error: str,
) -> dict[str, Any]:
    """Append one failed fresh attempt without claiming a generation."""

    raw_probe = selection.probe
    probe = (
        ExplorationFiller.model_validate(
            {
                key: raw_probe[key]
                for key in (
                    "slot",
                    "token_index",
                    "identity",
                    "surface",
                    "source",
                )
            }
        )
        if raw_probe is not None
        else None
    )
    failure = ExplorationFailure(
        rule_id=selection.rule_id,
        seed=seed,
        registry_fingerprint=project.registry.fingerprint,
        probe=probe,
        error=error,
        objective=selection.objective,
        filters=list(selection.filters),
        target_signature=selection.target_signature,
    )
    record = DurableExplorationFailure(
        **failure.model_dump(),
        id="fail-" + uuid.uuid4().hex[:16],
        project=project.doc.name,
        timestamp=datetime.now(timezone.utc).isoformat(),
    ).model_dump()
    path = exploration_failure_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, sort_keys=True) + "\n")
    return record


def _read_exploration_ledger(
    path: Path, model: type[BaseModel], kind: str,
) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line_no, line in enumerate(path.read_bytes().splitlines(keepends=True), start=1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
            checked = model.model_validate(raw)
        except ValueError as exc:
            # A concurrent writer may still be appending the last row.
            if isinstance(exc, (UnicodeDecodeError, json.JSONDecodeError)) and not line.endswith(b"\n"):
                break
            raise GenerationError(f"{path}:{line_no}: invalid exploration {kind}: {exc}") from exc
        rows.append({**raw, **checked.model_dump()})
    return rows


def read_exploration_events(project: Project) -> list[dict[str, Any]]:
    """Read and schema-check every generation observation in write order."""

    return _read_exploration_ledger(exploration_path(project), DurableExplorationEvent, "event")


def read_exploration_failures(project: Project) -> list[dict[str, Any]]:
    """Read and schema-check every failed attempt in write order."""

    return _read_exploration_ledger(
        exploration_failure_path(project), DurableExplorationFailure, "failure",
    )


def _status(
    generated_count: int,
    reviewed_count: int,
    *,
    failed_count: int = 0,
    supported: bool = True,
) -> str:
    if not supported:
        return "blocked"
    if reviewed_count:
        return "reviewed"
    if generated_count:
        return "generated_unreviewed"
    if failed_count:
        return "attempted_failed"
    return "never_generated"


def _failure_cause(error: str) -> str:
    """Collapse a bounded-attempt wrapper to the actionable last cause."""

    marker = "deterministic attempts: "
    cause = error.rsplit(marker, 1)[-1] if marker in error else error
    cause = cause.split("; failure profile:", 1)[0]
    return cause[:512]


def exploration_status(
    project: Project,
    *,
    include_placements: bool = True,
) -> dict[str, Any]:
    """Fold current availability, observations, and live human reviews."""

    events = read_exploration_events(project)
    failures = [
        failure
        for failure in read_exploration_failures(project)
        if failure["registry_fingerprint"] == project.registry.fingerprint
    ]
    reviews = read_reviews(project, limit=100_000)
    availability = {
        item.id: item for item in list_rule_availability(project)
    }
    profiles = {
        rule.id: _rule_profile(project, rule)
        for rule in project.registry.rules
    }
    current_events = [
        event
        for event in events
        if event["registry_fingerprint"] == project.registry.fingerprint
    ]
    current_structural_events = [
        event for event in current_events if event["structural_signatures"]
    ]
    signature_counts: dict[str, Counter[str]] = defaultdict(Counter)
    for event in current_events:
        signature_counts[event["rule_id"]].update(
            event.get("structural_signatures", ())
        )

    rule_generated = Counter(event["rule_id"] for event in events)
    rule_failed = Counter(failure["rule_id"] for failure in failures)
    rule_validated = Counter(premise_review_target_counts(project))
    rule_reviews = [
        review for review in reviews if review.get("target_rule") is not None
    ]
    rule_reviewed = Counter(review["target_rule"] for review in rule_reviews)
    rule_verdicts: dict[str, Counter[str]] = defaultdict(Counter)
    for review in rule_reviews:
        rule_verdicts[review["target_rule"]][review["verdict"]] += 1

    rule_last_generated: dict[str, str] = {}
    for event in events:
        timestamp = event.get("timestamp")
        if isinstance(timestamp, str):
            rule_last_generated[event["rule_id"]] = max(
                timestamp, rule_last_generated.get(event["rule_id"], timestamp)
            )
    rule_last_failed: dict[str, str] = {}
    for failure in failures:
        timestamp = failure.get("timestamp")
        if isinstance(timestamp, str):
            rule_last_failed[failure["rule_id"]] = max(
                timestamp,
                rule_last_failed.get(failure["rule_id"], timestamp),
            )
    rule_last_reviewed: dict[str, str] = {}
    for review in rule_reviews:
        timestamp = review.get("timestamp")
        if isinstance(timestamp, str):
            rule_last_reviewed[review["target_rule"]] = max(
                timestamp,
                rule_last_reviewed.get(review["target_rule"], timestamp),
            )

    rules = []
    for rule in availability.values():
        current = rule
        source = project.source_index.rules.get(rule.id)
        generated_count = rule_generated[rule.id]
        failed_count = rule_failed[rule.id]
        reviewed_count = rule_reviewed[rule.id]
        profile = profiles.get(rule.id) or _declaration_profile()
        declared_signatures = profile["structural_signatures"]
        covered_signatures = sorted(
            signature
            for signature in declared_signatures
            if signature_counts[rule.id][signature]
        )
        rules.append(
            {
                **current.to_json(),
                "status": _status(
                    generated_count,
                    reviewed_count,
                    failed_count=failed_count,
                    supported=current.supported,
                ),
                "generated_count": generated_count,
                "failed_count": failed_count,
                "attempt_count": generated_count + failed_count,
                "reviewed_count": reviewed_count,
                "validated_count": rule_validated[rule.id],
                "verdict_counts": {
                    verdict: rule_verdicts[rule.id][verdict]
                    for verdict in ("valid", "invalid", "unclear")
                },
                "last_generated_at": rule_last_generated.get(rule.id),
                "last_failed_at": rule_last_failed.get(rule.id),
                "last_reviewed_at": rule_last_reviewed.get(rule.id),
                "source": source.to_json() if source is not None else None,
                "profile": profile,
                "structural_covered": len(covered_signatures),
                "structural_total": len(declared_signatures),
                "covered_signatures": covered_signatures,
                "signature_counts": {
                    signature: signature_counts[rule.id][signature]
                    for signature in declared_signatures
                },
                "uncovered_signatures": [
                    signature
                    for signature in declared_signatures
                    if signature not in covered_signatures
                ],
            }
        )

    candidate_fillers: dict[str, set[str]] = defaultdict(set)
    filler_generated: Counter[str] = Counter()
    filler_failed: Counter[str] = Counter()
    filler_last_generated: dict[str, str] = {}
    filler_last_failed: dict[str, str] = {}
    for event in events:
        identities = {filler["identity"] for filler in event["fillers"]}
        candidate_fillers[event["candidate_id"]].update(identities)
        for identity in identities:
            filler_generated[identity] += 1
            timestamp = event.get("timestamp")
            if isinstance(timestamp, str):
                filler_last_generated[identity] = max(
                    timestamp, filler_last_generated.get(identity, timestamp)
                )
    for failure in failures:
        probe = failure.get("probe")
        if not isinstance(probe, dict):
            continue
        identity = probe["identity"]
        filler_failed[identity] += 1
        timestamp = failure.get("timestamp")
        if isinstance(timestamp, str):
            filler_last_failed[identity] = max(
                timestamp, filler_last_failed.get(identity, timestamp)
            )

    filler_reviewed: Counter[str] = Counter()
    filler_last_reviewed: dict[str, str] = {}
    for review in rule_reviews:
        for identity in candidate_fillers.get(review["candidate_id"], ()):
            filler_reviewed[identity] += 1
            timestamp = review.get("timestamp")
            if isinstance(timestamp, str):
                filler_last_reviewed[identity] = max(
                    timestamp,
                    filler_last_reviewed.get(identity, timestamp),
                )

    placements_by_identity: dict[str, list[ProbePlacement]] = defaultdict(list)
    catalog = _probe_catalog(project)
    catalogue_stage("grouping")
    for placement in catalog:
        placements_by_identity[placement.identity].append(placement)

    fillers = []
    for identity, placements in catalogue_items("entries", sorted(placements_by_identity.items())):
        source = project.source_index.lexicon[identity]
        generated_count = filler_generated[identity]
        failed_count = filler_failed[identity]
        reviewed_count = filler_reviewed[identity]
        item = {
            "identity": identity,
            "status": _status(
                generated_count,
                reviewed_count,
                failed_count=failed_count,
            ),
            "generated_count": generated_count,
            "failed_count": failed_count,
            "attempt_count": generated_count + failed_count,
            "reviewed_count": reviewed_count,
            "last_generated_at": filler_last_generated.get(identity),
            "last_failed_at": filler_last_failed.get(identity),
            "last_reviewed_at": filler_last_reviewed.get(identity),
            "source": source.to_json(),
            "compatible_rules": sorted(
                {placement.rule_id for placement in placements}
            ),
        }
        if include_placements:
            item.update(
                {
                    "surfaces": sorted(
                        {
                            surface
                            for placement in placements
                            for surface in placement.surfaces
                        },
                        key=lambda value: value.casefold(),
                    ),
                    "placements": [
                        {
                            "rule_id": placement.rule_id,
                            "slot": placement.slot,
                            "token_index": placement.token_index,
                            "surfaces": list(placement.surfaces),
                        }
                        for placement in placements
                    ],
                }
            )
        fillers.append(item)

    supported_rules = [item for item in rules if item["supported"]]
    structural_total = sum(
        item["structural_total"] for item in supported_rules
    )
    structural_covered = sum(
        item["structural_covered"] for item in supported_rules
    )
    filter_options = {
        "phenomena": sorted(
            {
                value
                for item in supported_rules
                for value in item["profile"]["phenomena"]
            }
        ),
        "categories": sorted(
            {
                value
                for item in supported_rules
                for value in item["profile"]["categories"]
            }
        ),
        "fact_types": sorted(
            {
                value
                for item in supported_rules
                for value in item["profile"]["fact_types"]
            }
        ),
        "slot_types": sorted(
            {
                value
                for item in supported_rules
                for value in item["profile"]["slot_types"]
            }
        ),
    }
    failure_groups: dict[str, dict[str, Any]] = {}
    for failure in failures:
        cause = _failure_cause(failure["error"])
        group = failure_groups.setdefault(
            cause,
            {"cause": cause, "count": 0, "rules": set()},
        )
        group["count"] += 1
        group["rules"].add(failure["rule_id"])
    top_failures = [
        {
            "cause": item["cause"],
            "count": item["count"],
            "rules": sorted(item["rules"]),
        }
        for item in sorted(
            failure_groups.values(),
            key=lambda item: (-item["count"], item["cause"]),
        )[:5]
    ]

    return {
        "rules": rules,
        "fillers": fillers,
        "filter_options": filter_options,
        "health": {
            "supported_rules": len(supported_rules),
            "blocked_rules": len(rules) - len(supported_rules),
            "structural_covered": structural_covered,
            "structural_total": structural_total,
            "structural_coverage": (
                structural_covered / structural_total
                if structural_total
                else 1.0
            ),
            "current_structural_events": len(current_structural_events),
            "successful_events": len(current_events),
            "historical_successful_events": len(events),
            "failed_attempts": len(failures),
            "failure_rate": (
                len(failures) / (len(current_events) + len(failures))
                if current_events or failures
                else 0.0
            ),
            "top_failures": top_failures,
        },
        "summary": {
            "rules": dict(Counter(item["status"] for item in rules)),
            "fillers": dict(Counter(item["status"] for item in fillers)),
            "events": len(events),
            "failures": len(failures),
            "live_reviews": len(reviews),
        },
    }


def choose_exploration_target(
    project: Project,
    *,
    seed: int,
    rule_id: str | None = None,
    filler_identity: str | None = None,
    objective: GenerationObjective = "least_attempted_rule",
    filters: tuple[str, ...] = (),
) -> ExplorationSelection:
    """Choose a filtered rule, optional structure, and lexical probe."""

    status = exploration_status(project, include_placements=False)
    rules = {item["id"]: item for item in status["rules"]}
    fillers = {item["identity"]: item for item in status["fillers"]}
    rng = random.Random(seed)
    filters = tuple(sorted(set(filters)))
    if objective not in _GENERATION_OBJECTIVES:
        raise GenerationError(f"unknown generation objective {objective!r}")
    known_filters = {
        tag
        for item in status["rules"]
        if item["supported"]
        for tag in _filter_tags(item["profile"])
    }
    unknown_filters = sorted(set(filters) - known_filters)
    if unknown_filters:
        raise GenerationError(
            "unknown or currently unreachable structural filter(s): "
            + ", ".join(unknown_filters)
        )

    identity = filler_identity.casefold() if filler_identity else None
    if identity is not None and identity not in fillers:
        raise GenerationError(
            f"lexicon entry {filler_identity!r} is not reachable through a "
            "currently supported premise-rule slot"
        )

    if rule_id is not None:
        rule = rules.get(rule_id)
        if rule is None:
            raise GenerationError(f"unknown premise rule {rule_id!r}")
        if not rule["supported"]:
            raise GenerationError(
                f"{rule_id} is blocked: {'; '.join(rule['blockers'])}"
            )
        missing_filters = sorted(
            set(filters) - _filter_tags(rule["profile"])
        )
        if missing_filters:
            raise GenerationError(
                f"{rule_id} does not satisfy the selected structural "
                f"filter(s): {', '.join(missing_filters)}"
            )
        if (
            identity is not None
            and rule_id not in fillers[identity]["compatible_rules"]
        ):
            raise GenerationError(
                f"lexicon entry {identity!r} cannot fill a supported slot in "
                f"{rule_id}"
            )
        chosen_rule = rule_id
    else:
        eligible = [
            item
            for item in status["rules"]
            if item["supported"]
            and set(filters).issubset(_filter_tags(item["profile"]))
            and (
                identity is None
                or item["id"] in fillers[identity]["compatible_rules"]
            )
        ]
        if not eligible:
            detail = (
                " for filters " + ", ".join(filters)
                if filters
                else ""
            )
            raise GenerationError(
                "this project has no supported premise rules" + detail
            )
        if objective == "random":
            tied = sorted(item["id"] for item in eligible)
        elif objective == "least_generated_rule":
            least = min(item["generated_count"] for item in eligible)
            tied = sorted(
                item["id"]
                for item in eligible
                if item["generated_count"] == least
            )
        elif objective == "least_reviewed_rule":
            least = min(item["reviewed_count"] for item in eligible)
            tied = sorted(
                item["id"]
                for item in eligible
                if item["reviewed_count"] == least
            )
        elif objective == "least_validated_rule":
            least = min(item["validated_count"] for item in eligible)
            tied = sorted(
                item["id"]
                for item in eligible
                if item["validated_count"] == least
            )
        elif objective == "review_attention":
            needing_attention = [
                item
                for item in eligible
                if item["verdict_counts"]["invalid"]
                or item["verdict_counts"]["unclear"]
            ]
            if not needing_attention:
                raise GenerationError(
                    "no filtered rule has a live invalid or unclear review"
                )
            most = max(
                item["verdict_counts"]["invalid"]
                + item["verdict_counts"]["unclear"]
                for item in needing_attention
            )
            tied = sorted(
                item["id"]
                for item in needing_attention
                if item["verdict_counts"]["invalid"]
                + item["verdict_counts"]["unclear"]
                == most
            )
        elif objective == "least_covered_structure":
            least = min(
                (
                    item["structural_covered"] / item["structural_total"]
                    if item["structural_total"]
                    else 1.0
                )
                for item in eligible
            )
            tied = sorted(
                item["id"]
                for item in eligible
                if (
                    item["structural_covered"] / item["structural_total"]
                    if item["structural_total"]
                    else 1.0
                )
                == least
            )
        else:
            least = min(item["attempt_count"] for item in eligible)
            tied = sorted(
                item["id"]
                for item in eligible
                if item["attempt_count"] == least
            )
        chosen_rule = tied[rng.randrange(len(tied))]

    chosen_status = rules[chosen_rule]
    target_signature = None
    if objective == "least_covered_structure":
        counts = chosen_status["signature_counts"]
        least = min(counts.values())
        tied_signatures = sorted(
            signature for signature, count in counts.items() if count == least
        )
        target_signature = tied_signatures[
            rng.randrange(len(tied_signatures))
        ]

    # Structural targeting and automatic lexical targeting are independent
    # objectives. Locking the least-attempted filler can make an otherwise
    # reachable optional branch impossible, so only combine them when the
    # reviewer explicitly selected a filler.
    if (objective == "least_covered_structure" and identity is None) or "notation" in chosen_status["profile"]["phenomena"]:
        return ExplorationSelection(
            rule_id=chosen_rule,
            locked_bindings={},
            probe=None,
            objective=objective,
            filters=filters,
            target_signature=target_signature,
        )

    placements = [
        placement
        for placement in _probe_catalog(project)
        if placement.rule_id == chosen_rule
        and (identity is None or placement.identity == identity)
    ]
    if not placements:
        return ExplorationSelection(
            rule_id=chosen_rule,
            locked_bindings={},
            probe=None,
            objective=objective,
            filters=filters,
            target_signature=target_signature,
        )

    if identity is None:
        least = min(
            fillers[placement.identity]["attempt_count"]
            for placement in placements
        )
        identities = sorted(
            {
                placement.identity
                for placement in placements
                if fillers[placement.identity]["attempt_count"] == least
            }
        )
        identity = identities[rng.randrange(len(identities))]
        placements = [
            placement
            for placement in placements
            if placement.identity == identity
        ]

    placements.sort(key=lambda item: (item.token_index, item.slot))
    placement = placements[rng.randrange(len(placements))]
    surface = placement.surfaces[rng.randrange(len(placement.surfaces))]
    source = project.source_index.lexicon[placement.identity]
    return ExplorationSelection(
        rule_id=chosen_rule,
        locked_bindings={placement.slot: surface},
        probe={
            "identity": placement.identity,
            "surface": surface,
            "rule_id": placement.rule_id,
            "slot": placement.slot,
            "token_index": placement.token_index,
            "source": source.to_json(),
        },
        objective=objective,
        filters=filters,
        target_signature=target_signature,
    )
