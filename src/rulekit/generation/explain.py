"""Source-backed evidence and explanation rendering for generated candidates."""

from __future__ import annotations

import hashlib
import random
import re
import secrets
from collections import Counter, OrderedDict
from dataclasses import dataclass, replace
from functools import lru_cache, wraps
from itertools import product
from pathlib import Path
from threading import RLock
from typing import Any, Callable, Literal

from ruamel.yaml import YAML

from ..data.project import Project
from ..data.registry import Registry
from ..data.schemas import (
    AdverbVerbCompatibilityPredicate,
    AttributeCompatibilityPredicate,
    MatchToken,
    PatternRule,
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

from .constraints import _scoped_filler_polarity, _unbound_optional_paths
from .fillers import (
    _Filler,
    _Fixtures,
    _filler_in_category,
    _flat_sentence,
    _leaf_tokens,
    _token_nodes,
)


def _bindings(result: RuleMatchResult) -> dict[str, str]:
    return {
        name: (
            " ".join(unit.surface for unit in value)
            if isinstance(value, tuple)
            else value.surface
        )
        for name, value in sorted(result.match.slots.items())
    }



def _source_json(ref: SourceRef | None) -> dict[str, Any] | None:
    return None if ref is None else ref.to_json()


def _rule_token_source(
    project: Project,
    rule_id: str,
    path: tuple[int, ...],
) -> SourceRef | None:
    """Return the exact source row for a top-level or nested rule token."""

    return (
        project.source_index.rule_token_paths.get((rule_id, path))
        or (
            project.source_index.rule_tokens.get((rule_id, path[0]))
            if len(path) == 1
            else None
        )
    )


def _dedupe_sources(refs: list[SourceRef | None]) -> tuple[dict[str, Any], ...]:
    seen: set[tuple[str, int, str]] = set()
    out: list[dict[str, Any]] = []
    for ref in refs:
        if ref is None:
            continue
        key = (str(ref.path), ref.line, ref.kind)
        if key not in seen:
            seen.add(key)
            out.append(ref.to_json())
    return tuple(out)


def _slot_units(value: Unit | tuple[Unit, ...] | None) -> tuple[Unit, ...]:
    if value is None:
        return ()
    return value if isinstance(value, tuple) else (value,)


def _unit_lemma(unit: Unit, reg: Registry) -> str:
    fold = unit.surface.casefold()
    feature = unit.features.get("lemma")
    if isinstance(feature, str):
        return feature.casefold()
    return reg.plural_to_singular.get(
        fold, reg.verb_lemmas.get(fold, fold)
    )


def _lexical_sources(
    project: Project, unit: Unit
) -> list[SourceRef | None]:
    """Locate the declaration and any morphology that produced this surface."""

    reg = project.registry
    index = project.source_index
    fold = unit.surface.casefold()
    lemma = _unit_lemma(unit, reg)
    refs: list[SourceRef | None] = [
        index.lexicon.get(fold),
        index.lexicon.get(lemma),
    ]
    if fold != lemma:
        refs.extend(
            (
                index.morphology.get((lemma, "plural")),
                index.morphology.get((fold, "verb.lemma")),
                index.morphology.get((lemma, "verb")),
            )
        )
    return refs


def _counted_lexical_sources(
    project: Project, unit: Unit
) -> list[SourceRef | None]:
    """Locate the declared noun pair used by one condensed counted unit."""

    reg = project.registry
    index = project.source_index
    lemma = _unit_lemma(unit, reg)
    refs: list[SourceRef | None] = [index.lexicon.get(lemma)]
    value = unit.features.get("value")
    if (
        isinstance(value, (int, float))
        and float(value) != 1
        and reg.singular_to_plural.get(lemma)
        == unit.words[-1].surface.casefold()
    ):
        refs.append(index.morphology.get((lemma, "plural")))
    return refs


def _possessed_sources(
    project: Project, fixtures: _Fixtures, unit: Unit
) -> list[SourceRef | None]:
    """Locate every declaration used by one possessive-merged noun."""

    reg = project.registry
    index = project.source_index
    lemma = _unit_lemma(unit, reg)
    owner_surface = unit.words[0].surface.casefold() if unit.words else ""
    head_surface = unit.words[-1].surface.casefold() if unit.words else ""
    refs: list[SourceRef | None] = [
        fixtures.sources.get(owner_surface),
        index.contractions.get("'s"),
        index.lexicon.get("'s"),
        index.lexicon.get(lemma),
    ]
    if (
        unit.features.get("number") == "plural"
        and reg.singular_to_plural.get(lemma) == head_surface
    ):
        refs.append(index.morphology.get((lemma, "plural")))
    return refs


def _included_category_sources(project: Project, word: str, category: str) -> list[SourceRef | None]:
    """Source links through a nominal role union, without invented member lines."""
    if category not in project.registry.category_includes:
        return []
    path = project.registry.category_membership_path(word, category)
    if not path:
        return []
    index = project.source_index
    return [index.category_members.get((path[1], path[0])),
            *(index.categories.get(name) for name in path[1:])]


def _category_evidence(
    project: Project, token: MatchToken, unit: Unit
) -> tuple[tuple[str, ...], list[SourceRef | None]]:
    """Explain the word/category ancestry accepted by the ordinary matcher."""

    category_gate = token.cat
    if token.common_noun_cat is not None and unit.sense() == "noun":
        category_gate = token.common_noun_cat
    if category_gate is None and token.type in {"modal", "future_modal"}:
        category_gate = token.type
    if category_gate is None:
        return (), []
    reg = project.registry
    index = project.source_index
    fold = unit.surface.casefold()
    lemma = _unit_lemma(unit, reg)
    for word in dict.fromkeys((fold, lemma)):
        for category in reg.word_categories.get(word, ()):
            ancestry = reg.cat_ancestors(category)
            if category_gate not in ancestry:
                continue
            # Included role memberships have no copied YAML member line.
            # Link the source family as well as the inclusion declaration.
            if any(name in reg.category_includes for name in ancestry):
                path = reg.category_membership_path(word, category_gate)
                refs = [index.category_members.get((path[1], path[0]))]
                refs.extend(index.categories.get(name) for name in path[1:])
                return path, refs
            refs: list[SourceRef | None] = [
                index.category_members.get((category, word)),
                index.category_members.get((category, lemma)),
            ]
            refs.extend(index.categories.get(name) for name in ancestry)
            return (word, *ancestry), refs

    # Root-sense categories are also satisfied directly by lexicon senses.
    entry = reg.lexicon.get(fold) or reg.lexicon.get(lemma)
    if entry is not None and category_gate in entry.senses:
        return (lemma, category_gate), [
            index.categories.get(category_gate)
        ]
    return (lemma, category_gate), [index.categories.get(category_gate)]


def _attribute_compatibility_evidence(
    project: Project,
    predicate: AttributeCompatibilityPredicate,
    slots: dict[str, Unit | tuple[Unit, ...]],
) -> list[SourceRef | None]:
    """Locate the exact category-pair and memberships that licensed a match."""

    attribute_units = _slot_units(slots.get(predicate.attribute))
    noun_units = _slot_units(slots.get(predicate.noun))
    if not attribute_units or not noun_units:
        return []
    reg = project.registry
    index = project.source_index
    attribute = _unit_lemma(attribute_units[0], reg)
    noun = _unit_lemma(noun_units[0], reg)
    refs: list[SourceRef | None] = []
    for attribute_category, noun_category in reg.attribute_compatibility_pairs(
        attribute, noun
    ):
        refs.extend(
            (
                index.attribute_compatibility.get(
                    (attribute_category, noun_category)
                ),
                index.categories.get(attribute_category),
                index.categories.get(noun_category),
            )
        )
        for direct in reg.word_categories.get(attribute, ()):
            if attribute_category in reg.cat_ancestors(direct):
                refs.append(index.category_members.get((direct, attribute)))
        for direct in reg.word_categories.get(noun, ()):
            if noun_category in reg.cat_ancestors(direct):
                refs.append(index.category_members.get((direct, noun)))
    return refs


def _adverb_verb_compatibility_evidence(
    project: Project,
    predicate: AdverbVerbCompatibilityPredicate,
    slots: dict[str, Unit | tuple[Unit, ...]],
) -> list[SourceRef | None]:
    """Locate the category pair and memberships licensing an adverb/verb."""

    adverb_units = _slot_units(slots.get(predicate.adverb))
    verb_units = _slot_units(slots.get(predicate.verb))
    if not adverb_units or not verb_units:
        return []
    reg = project.registry
    index = project.source_index
    adverb = adverb_units[0].surface.casefold()
    verb = verb_units[0].surface.casefold()
    refs: list[SourceRef | None] = []
    for adverb_category, verb_category in (
        reg.adverb_verb_compatibility_pairs(adverb, verb)
    ):
        refs.extend(
            (
                index.adverb_verb_compatibility.get(
                    (adverb_category, verb_category)
                ),
                index.categories.get(adverb_category),
                index.categories.get(verb_category),
            )
        )
        for direct in reg.word_categories.get(adverb, ()):
            if adverb_category in reg.cat_ancestors(direct):
                refs.append(index.category_members.get((direct, adverb)))
        for direct in reg.word_categories.get(verb, ()):
            if verb_category in reg.cat_ancestors(direct):
                refs.append(index.category_members.get((direct, verb)))
    return refs


def _measure_holder_compatibility_evidence(
    project: Project,
    attribute_slot: str | None,
    measure_slot: str,
    holder_slots: tuple[str, ...],
    slots: dict[str, Unit | tuple[Unit, ...]],
) -> list[SourceRef | None]:
    """Locate every pack declaration that licensed measure/holder roles."""

    measure_units = _slot_units(slots.get(measure_slot))
    if not measure_units:
        return []
    reg = project.registry
    index = project.source_index
    measure = _unit_lemma(measure_units[0], reg)
    attribute_units = (
        _slot_units(slots.get(attribute_slot))
        if attribute_slot is not None
        else ()
    )
    attribute = (
        _unit_lemma(attribute_units[0], reg) if attribute_units else None
    )
    refs: list[SourceRef | None] = []
    for holder_slot in holder_slots:
        holder_units = _slot_units(slots.get(holder_slot))
        if not holder_units or _role_is_proper_name(holder_units[0], reg):
            continue
        holder = _unit_lemma(holder_units[0], reg)
        for measure_category, holder_category in (
            reg.measure_holder_compatibility_pairs(
                measure, holder, attribute
            )
        ):
            refs.extend(
                (
                    index.measure_holder_compatibility.get(
                        (measure_category, holder_category)
                    ),
                    index.categories.get(measure_category),
                    index.categories.get(holder_category),
                )
            )
            for direct in reg.word_categories.get(measure, ()):
                if measure_category in reg.cat_ancestors(direct):
                    refs.append(
                        index.category_members.get((direct, measure))
                    )
            for direct in reg.word_categories.get(holder, ()):
                if holder_category in reg.cat_ancestors(direct):
                    refs.append(index.category_members.get((direct, holder)))
            refs.extend(_included_category_sources(project, holder, holder_category))
    return refs


def _numeric_sources(
    project: Project, token: MatchToken, unit: Unit
) -> list[SourceRef | None]:
    slot_type = token.type
    if slot_type == "ratio":
        slot_type = unit.features.get("value_kind")
    fold = unit.surface.casefold()
    index = project.source_index
    reg = project.registry
    if slot_type == "fraction":
        if unit.features.get("fraction_count") is not None and unit.words:
            count_surface = unit.words[0].surface.casefold()
            plural = unit.words[-1].surface.casefold()
            return [
                index.numeric.get(("numbers", count_surface)),
                index.numeric.get(("fractions", plural)),
                index.numeric.get(("fraction_plurals", plural)),
            ]
        return [index.numeric.get(("fractions", fold))]
    if slot_type in {"multiplier", "nonunit_multiplier"}:
        return [index.numeric.get(("multipliers", fold))]
    if slot_type == "counted" or token.counted or token.attributive_counted:
        value = unit.features.get("value")
        if not isinstance(value, (int, float)):
            return []
    elif slot_type in {"number", "percent"}:
        value_text = fold.removesuffix("%")
        try:
            value = float(value_text)
        except ValueError:
            return [index.numeric.get(("numbers", value_text))]
    else:
        return []
    for surface, declared in sorted(reg.numbers.items()):
        if float(declared) == value:
            return [index.numeric.get(("numbers", surface))]
    return []


def _token_expression(token: MatchToken) -> str:
    if token.opt is not None:
        return f"optional group ({len(token.opt)} token(s))"
    if token.lit is not None:
        return "literal " + " | ".join(repr(value) for value in token.lit_options)
    gates = []
    if token.type is not None:
        gates.append(f"type {token.type!r}")
    if token.cat is not None:
        gates.append(f"category {token.cat!r}")
    if token.common_noun_cat is not None:
        gates.append(
            f"common nouns in category {token.common_noun_cat!r}"
        )
    if token.counted:
        gates.append("counted")
    if token.attributive_counted:
        gates.append("numeric hyphen modifier")
    if token.qualifier_cat is not None:
        gates.append(f"qualifier category {token.qualifier_cat!r}")
    if token.possessed:
        gates.append("possessed")
    if token.bare_form:
        gates.append("bare form")
    if token.finite_form:
        gates.append("finite form")
    if token.present_participle:
        gates.append("present participle")
    if token.past_participle:
        gates.append("past participle")
    if token.number is not None:
        gates.append(f"number {token.number!r}")
    if token.standalone:
        gates.append("standalone")
    if token.integer:
        gates.append("integer")
    if token.value_positive:
        gates.append("value > 0")
    if token.value_min is not None:
        gates.append(f"value >= {token.value_min:g}")
    if token.value_max is not None:
        gates.append(f"value <= {token.value_max:g}")
    if token.fraction_within_whole:
        gates.append("within one whole")
    if token.fraction_proper:
        gates.append("proper fraction or 0–100%" if token.allow_percent_endpoints else "strictly proper fraction")
    if token.word_fraction_within_whole:
        gates.append("word fraction within one whole")
    if token.fraction_positive:
        gates.append("positive")
    if token.referential:
        gates.append("referential")
    if token.bare_reference_category is not None:
        gates.append(
            f"bare category {token.bare_reference_category!r}"
        )
    if token.determinerless_category is not None:
        gates.append(
            f"determinerless category {token.determinerless_category!r}"
        )
    return f"{token.slot}: " + ", ".join(gates or ["word"])


def _token_reason(
    token: MatchToken,
    units: tuple[Unit, ...],
    category_path: tuple[str, ...],
) -> str:
    surface = " ".join(unit.surface for unit in units)
    if token.lit is not None:
        return f"{surface!r} satisfied the required literal"
    if token.cat is not None:
        chain = " → ".join(category_path)
        if token.counted and len(units) == 1:
            unit = units[0]
            value = unit.features.get("value")
            agreement = (
                "singular"
                if isinstance(value, (int, float)) and float(value) == 1
                else "declared plural"
            )
            return (
                f"{surface!r} satisfied counted category {token.cat!r} via "
                f"{chain}, count {value!r}, and {agreement} agreement"
            )
        if token.possessed and len(units) == 1:
            unit = units[0]
            return (
                f"{surface!r} satisfied possessed category {token.cat!r} via "
                f"{chain}, owner {unit.features.get('owner')!r}, and noun "
                f"lemma {unit.features.get('lemma')!r}"
            )
        return f"{surface!r} satisfied category {token.cat!r} via {chain}"
    if token.common_noun_cat is not None and len(units) == 1:
        unit = units[0]
        if unit.sense() == "noun":
            chain = " → ".join(category_path)
            return (
                f"{surface!r} satisfied entity type as a common noun in "
                f"category {token.common_noun_cat!r} via {chain}"
            )
        return (
            f"{surface!r} satisfied entity type independently as a "
            f"{unit.sense() or 'referential'} expression; the common-noun "
            "category gate did not apply"
        )
    if token.type == "counted" and len(units) == 1:
        unit = units[0]
        value = unit.features.get("value")
        agreement = (
            "singular" if isinstance(value, (int, float)) and value == 1
            else "declared plural"
        )
        return (
            f"{surface!r} satisfied type 'counted' through count "
            f"{value!r}, noun lemma {unit.features.get('lemma')!r}, and "
            f"{agreement} agreement"
        )
    if token.type == "possessed" and len(units) == 1:
        unit = units[0]
        number = (
            "declared plural"
            if unit.features.get("number") == "plural"
            else "singular"
        )
        return (
            f"{surface!r} satisfied type 'possessed' through owner "
            f"{unit.features.get('owner')!r}, noun lemma "
            f"{unit.features.get('lemma')!r}, and {number} head morphology"
        )
    if (
        token.type == "fraction"
        and len(units) == 1
        and units[0].features.get("fraction_count") is not None
    ):
        unit = units[0]
        boundaries = []
        if token.fraction_positive:
            boundaries.append("strictly positive")
        if token.fraction_within_whole:
            boundaries.append("within the declared whole")
        if token.fraction_proper:
            boundaries.append("proper or 0–100%" if token.allow_percent_endpoints else "strictly proper")
        if token.word_fraction_within_whole:
            boundaries.append("word fraction within one whole")
        boundary = f", {' and '.join(boundaries)}" if boundaries else ""
        return (
            f"{surface!r} satisfied type 'fraction' through explicit count "
            f"{unit.features.get('fraction_count')!r} and declared plural "
            f"fraction lemma {unit.features.get('fraction_lemma')!r}"
            f"{boundary}"
        )
    if token.type == "fraction" and (
        token.fraction_within_whole
        or token.fraction_proper
        or token.word_fraction_within_whole
        or token.fraction_positive
    ):
        value = units[0].features.get("value") if len(units) == 1 else None
        boundaries = []
        if token.fraction_positive:
            boundaries.append("strictly positive")
        if token.fraction_within_whole:
            boundaries.append("within the declared whole")
        if token.fraction_proper:
            boundaries.append("proper or 0–100%" if token.allow_percent_endpoints else "strictly proper")
        if token.word_fraction_within_whole:
            boundaries.append("word fraction within one whole")
        return (
            f"{surface!r} satisfied type 'fraction' with value {value!r} "
            f"that is {' and '.join(boundaries)}"
        )
    senses = sorted({unit.sense() for unit in units if unit.sense()})
    value_kinds = sorted(
        {
            str(unit.features["value_kind"])
            for unit in units
            if unit.features.get("value_kind") is not None
        }
    )
    evidence = (
        f"value kind {', '.join(value_kinds)!r}"
        if value_kinds
        else f"committed sense {', '.join(senses)!r}"
        if senses
        else "the matcher's structural and lexical gates"
    )
    return f"{surface!r} satisfied type {token.type!r} through {evidence}"


_WHERE_FIELDS = (
    "owner_matches",
    "qualifier_matches",
    "same_lemma",
    "same_surface",
    "text_prefix_split",
    "same_number",
    "same_category_membership",
    "number_compatible",
    "bound_requires_type",
    "bound_requires_category",
    "bound_rejects_category",
    "category_requires_bound",
    "unbound_requires_category",
    "distinct_attribute",
    "whole_product",
    "whole_partition",
    "smaller_unit",
    "fits_period",
    "subset_counts",
    "less_than",
    "bound_requires_form",
    "polarity_compatible",
    "proportional_delta_compatible",
    "same_presence",
    "mutually_exclusive",
    "verb_role_compatible",
    "verb_roles_compatible",
    "measure_holder_compatible",
    "partitive_compatible",
    "same_phrase",
    "distinct",
    "category_nonoverlap",
    "category_contains",
    "distinct_owner",
    "distinct_from_owner",
    "attribute_compatible",
    "modifier_host_compatible",
    "adverb_verb_compatible",
    "distinct_measure",
    "name_count",
    "absent",
    "slot_not_category",
    "preceding_verb_category",
    "unbound",
)


def _where_expression(rule: PatternRule, index: int) -> tuple[str, tuple[str, ...]]:
    pred = rule.where[index]
    kind = next(
        name for name in _WHERE_FIELDS if getattr(pred, name) is not None
    )
    value = getattr(pred, kind)
    if isinstance(value, list):
        names = tuple(value)
        rendered = ", ".join(value)
    elif kind == "text_prefix_split":
        names = (value.text, value.prefix)
        rendered = f"{value.text} starts with {value.prefix}.{value.prefix_attr}, layout={value.layout}"
    elif kind == "owner_matches":
        names = (value.owner, value.possessed)
        rendered = f"owner={value.owner!r}, possessed={value.possessed!r}"
    elif kind == "qualifier_matches":
        names = (value.qualifier, value.qualified)
        rendered = f"qualifier={value.qualifier!r}, qualified={value.qualified!r}"
    elif kind == "same_category_membership":
        names = tuple(value.slots)
        rendered = f"slots={value.slots!r}, cat={value.cat!r}"
    elif kind == "distinct_attribute":
        names = tuple(value.slots)
        rendered = f"slots={value.slots!r}, attr={value.attr!r}"
    elif kind == "smaller_unit":
        names = tuple(value)
        rendered = f"smaller={value[0]!r}, larger={value[1]!r}"
    elif kind == "less_than":
        names = tuple(value)
        rendered = f"left={value[0]!r}, right={value[1]!r}"
    elif kind == "unbound_requires_category":
        names = (value.unbound, value.slot)
        rendered = f"unbound={value.unbound!r}, slot={value.slot!r}, cat={value.cat!r}"
    elif kind == "attribute_compatible":
        names = (value.attribute, value.noun)
        rendered = (
            f"attribute={value.attribute!r}, noun={value.noun!r}, when_declared={value.when_declared!r}"
        )
    elif kind == "modifier_host_compatible":
        names = tuple(
            name
            for name in (value.modifier, value.host, value.object)
            if name is not None
        )
        rendered = f"modifier={value.modifier!r}, host={value.host!r}"
        if value.object is not None:
            rendered += f", object={value.object!r}"
        if value.nominal_host is not None:
            names = (*names, value.nominal_host)
            rendered += f", nominal_host={value.nominal_host!r}"
    elif kind == "adverb_verb_compatible":
        names = (value.adverb, value.verb)
        rendered = f"adverb={value.adverb!r}, verb={value.verb!r}"
    elif kind == "partitive_compatible":
        names = (value.measure, value.substance)
        rendered = (
            f"measure={value.measure!r}, substance={value.substance!r}"
        )
        if value.use_qualifier:
            rendered += ", use_qualifier=True"
    elif kind == "bound_requires_type":
        names = (value.bound, value.slot)
        rendered = (
            f"bound={value.bound!r}, slot={value.slot!r}, "
            f"type={value.type!r}"
        )
    elif kind == "bound_requires_category":
        names = (value.bound, value.slot)
        rendered = (
            f"bound={value.bound!r}, slot={value.slot!r}, "
            f"cat={value.cat!r}, "
            f"allow_proper_name={value.allow_proper_name!r}"
        )
        if value.bound_cat is not None:
            rendered += f", bound_cat={value.bound_cat!r}"
    elif kind == "bound_rejects_category":
        names = (value.bound, value.slot)
        rendered = (
            f"bound={value.bound!r}, slot={value.slot!r}, "
            f"cat={value.cat!r}"
        )
    elif kind == "category_requires_bound":
        names = (value.slot, value.bound)
        rendered = (
            f"slot={value.slot!r}, cat={value.cat!r}, "
            f"bound={value.bound!r}"
        )
    elif kind == "bound_requires_form":
        names = (value.bound, value.slot)
        rendered = (
            f"bound={value.bound!r}, slot={value.slot!r}, "
            f"form={value.form!r}"
        )
    elif kind == "polarity_compatible":
        names = tuple(value.slots)
        rendered = ", ".join(
            f"{slot} within {category!r}"
            for slot, category in zip(
                value.slots, value.categories, strict=True
            )
        )
    elif kind == "proportional_delta_compatible":
        names = (value.fraction, value.direction)
        rendered = (
            f"fraction={value.fraction!r}, "
            f"direction={value.direction!r}, "
            f"direction_cat={value.direction_cat!r}"
        )
    elif kind == "verb_role_compatible":
        names = (value.verb, *value.roles)
        role_boundary = (
            f"role_cat={value.role_cat!r}"
            if value.role_cat is not None
            else f"excluded_role_cat={value.excluded_role_cat!r}"
        )
        rendered = (
            f"verb={value.verb!r}, roles={value.roles!r}, "
            f"verb_cat={value.verb_cat!r}, {role_boundary}, "
            f"allow_plural_class={value.allow_plural_class!r}"
        )
    elif kind == "verb_roles_compatible":
        names = (
            value.verb,
            *(
                slot
                for slots in value.roles.values()
                for slot in slots
            ),
        )
        rendered = (
            f"verb={value.verb!r}, roles={value.roles!r}, "
            f"allow_proper_name={value.allow_proper_name!r}, "
            f"allow_plural_class={value.allow_plural_class!r}"
        )
    elif kind == "measure_holder_compatible":
        names = (value.measure, *((value.fallback_measure,) if value.fallback_measure else ()), *value.holders)
        rendered = (
            f"measure={value.measure!r}, holders={value.holders!r}, "
            f"allow_proper_name={value.allow_proper_name!r}, "
            "proper_name_measure_categories="
            f"{value.proper_name_measure_categories!r}, "
            f"when_declared={value.when_declared!r}"
        )
    elif kind == "distinct_from_owner":
        names = (value.entity, value.possessed)
        rendered = (
            f"entity={value.entity!r}, possessed={value.possessed!r}"
        )
    elif isinstance(value, dict):
        slot = value.get("slot")
        names = (slot,) if isinstance(slot, str) else ()
        rendered = ", ".join(f"{key}={item!r}" for key, item in value.items())
    else:  # pragma: no cover - schema keeps the predicate set closed
        names = ()
        rendered = repr(value)
    return f"{kind}({rendered})", names


def _where_reason(
    rule: PatternRule,
    index: int,
    slots: dict[str, Unit | tuple[Unit, ...]],
    reg: Registry,
) -> str:
    pred = rule.where[index]
    if pred.same_presence is not None:
        present = [name for name in pred.same_presence if name in slots]
        if present:
            return "all paired slots were present: " + ", ".join(present)
        return "all paired slots were absent"
    if pred.same_category_membership is not None:
        agreement = pred.same_category_membership
        rendered = []
        for slot_name in agreement.slots:
            units = _slot_units(slots.get(slot_name))
            if not units:
                return f"the target match did not expose slot {slot_name!r}"
            identity = _unit_lemma(units[0], reg)
            membership = _filler_in_category(
                _Filler(surface=units[0].surface, identity=identity),
                agreement.cat,
                reg,
            )
            rendered.append(
                f"{slot_name}={identity!r} was "
                + ("inside" if membership else "outside")
                + f" {agreement.cat!r}"
            )
        return "; ".join(rendered) + "; memberships agreed"
    if pred.distinct_attribute is not None:
        return (
            f"bound slots carried distinct {pred.distinct_attribute.attr!r} "
            f"values across {', '.join(pred.distinct_attribute.slots)}"
        )
    if pred.subset_counts is not None:
        return "the subset fits its source population"
    if pred.fits_period is not None:
        return "the elapsed activity fits the stated reporting period"
    if pred.smaller_unit is not None:
        return (
            f"{pred.smaller_unit[0]!r} converted strictly within "
            f"{pred.smaller_unit[1]!r} via pack unit conversions"
        )
    if pred.whole_partition is not None:
        total, first, second = pred.whole_partition
        return f"{first} of {total} and {second} of the remainder are whole counts"
    if pred.whole_product is not None:
        return f"the product of {pred.whole_product[0]} and {pred.whole_product[1]} is whole"
    if pred.less_than is not None:
        return (
            f"{pred.less_than[0]!r} was strictly less than "
            f"{pred.less_than[1]!r}"
        )
    if pred.unbound_requires_category is not None:
        req = pred.unbound_requires_category
        if req.unbound in slots:
            return f"{req.unbound!r} was bound, so {req.slot!r} was unrestricted"
        return f"{req.unbound!r} was unbound and {req.slot!r} belonged to {req.cat!r}"
    if pred.bound_requires_category is not None:
        requirement = pred.bound_requires_category
        if requirement.bound not in slots:
            return (
                f"{requirement.bound!r} was unbound, so no category "
                f"restriction applied to {requirement.slot!r}"
            )
        if requirement.bound_cat is not None:
            trigger_units = _slot_units(slots.get(requirement.bound))
            if not trigger_units or not reg.word_in_category(trigger_units[0].surface.casefold(), requirement.bound_cat):
                return f"{requirement.bound!r} was outside {requirement.bound_cat!r}, so no category restriction applied"
        units = _slot_units(slots.get(requirement.slot))
        if not units:
            return (
                f"{requirement.bound!r} was bound but "
                f"{requirement.slot!r} was not exposed"
            )
        identity = _unit_lemma(units[0], reg)
        return (
            f"{requirement.bound!r} was bound, so "
            f"{requirement.slot}={identity!r} satisfied category "
            f"{requirement.cat!r}"
            + (
                " or the proper-name alternative"
                if requirement.allow_proper_name
                else ""
            )
        )
    if pred.category_requires_bound is not None:
        requirement = pred.category_requires_bound
        units = _slot_units(slots.get(requirement.slot))
        if not units:
            return f"the target match did not expose slot {requirement.slot!r}"
        identity = _unit_lemma(units[0], reg)
        return (
            f"{requirement.slot}={identity!r} satisfied category "
            f"{requirement.cat!r}, so {requirement.bound!r} was bound"
        )
    if pred.bound_rejects_category is not None:
        requirement = pred.bound_rejects_category
        if requirement.bound not in slots:
            return (
                f"{requirement.bound!r} was unbound, so no category "
                f"exclusion applied to {requirement.slot!r}"
            )
        units = _slot_units(slots.get(requirement.slot))
        if not units:
            return (
                f"{requirement.bound!r} was bound but "
                f"{requirement.slot!r} was not exposed"
            )
        identity = _unit_lemma(units[0], reg)
        return (
            f"{requirement.bound!r} was bound, so "
            f"{requirement.slot}={identity!r} remained outside "
            f"category {requirement.cat!r}"
        )
    if pred.bound_requires_form is not None:
        requirement = pred.bound_requires_form
        if requirement.bound not in slots:
            return (
                f"{requirement.bound!r} was unbound, so no morphology "
                f"restriction applied to {requirement.slot!r}"
            )
        units = _slot_units(slots.get(requirement.slot))
        if not units:
            return (
                f"{requirement.bound!r} was bound but "
                f"{requirement.slot!r} was not exposed"
            )
        return (
            f"{requirement.bound!r} was bound, so "
            f"{requirement.slot}={units[0].surface!r} satisfied "
            f"{requirement.form!r} verb form"
        )
    if pred.polarity_compatible is not None:
        rendered = []
        for slot_name, category in zip(
            pred.polarity_compatible.slots,
            pred.polarity_compatible.categories,
            strict=True,
        ):
            units = _slot_units(slots.get(slot_name))
            if not units:
                rendered.append(f"{slot_name}=unbound")
                continue
            polarity = _scoped_filler_polarity(
                _Filler(
                    surface=units[0].surface,
                    identity=_unit_lemma(units[0], reg),
                ),
                category,
                reg,
            )
            rendered.append(
                f"{slot_name}={units[0].surface!r}"
                + (
                    " was neutral"
                    if polarity is None
                    else f" declared polarity {polarity:+d}"
                )
                + f" within {category!r}"
            )
        return "; ".join(rendered)
    if pred.proportional_delta_compatible is not None:
        compatibility = pred.proportional_delta_compatible
        fraction_units = _slot_units(slots.get(compatibility.fraction))
        direction_units = _slot_units(slots.get(compatibility.direction))
        if not fraction_units or not direction_units:
            return "the target match did not expose both proportional roles"
        value = fraction_units[0].features.get("value")
        direction = direction_units[0]
        polarity = _scoped_filler_polarity(
            _Filler(
                surface=direction.surface,
                identity=_unit_lemma(direction, reg),
            ),
            compatibility.direction_cat,
            reg,
        )
        boundary = "unbounded increase" if polarity == 1 else "at most 1"
        return (
            f"{compatibility.fraction}={value!r}, "
            f"{compatibility.direction}={direction.surface!r} had declared "
            f"polarity {polarity!r}; allowed magnitude was {boundary}"
        )
    if pred.category_nonoverlap is not None:
        rendered = []
        for role_name in pred.category_nonoverlap:
            units = _slot_units(slots.get(role_name))
            if not units:
                rendered.append(f"{role_name}=unbound")
                continue
            rendered.append(
                f"{role_name}={_unit_lemma(units[0], reg)!r}"
            )
        return (
            ", ".join(rendered)
            + " had no unresolved declared category/member containment"
        )
    if pred.category_contains is not None:
        containment = pred.category_contains
        rendered = []
        for role_name in (containment.collection, *containment.members):
            units = _slot_units(slots.get(role_name))
            if not units:
                rendered.append(f"{role_name}=unbound")
                continue
            rendered.append(
                f"{role_name}={_unit_lemma(units[0], reg)!r}"
            )
        return (
            ", ".join(rendered)
            + " had directional declared category/member containment"
        )
    if pred.verb_role_compatible is not None:
        compatibility = pred.verb_role_compatible
        verb_units = _slot_units(slots.get(compatibility.verb))
        if not verb_units:
            return "the target match did not expose the governing verb"
        verb_unit = verb_units[0]
        verb = _unit_lemma(verb_unit, reg)
        if not _filler_in_category(
            _Filler(surface=verb_unit.surface, identity=verb),
            compatibility.verb_cat,
            reg,
        ):
            return (
                f"{compatibility.verb}={verb!r} was outside triggering "
                f"category {compatibility.verb_cat!r}"
            )
        rendered_roles = []
        for role_name in compatibility.roles:
            units = _slot_units(slots.get(role_name))
            if units:
                rendered_roles.append(
                    f"{role_name}={_unit_lemma(units[0], reg)!r}"
                )
        if compatibility.role_cat is not None:
            boundary = (
                f"required {compatibility.role_cat!r} or proper-name roles"
            )
            if compatibility.allow_plural_class:
                boundary += " or a plural comparison class"
        else:
            boundary = (
                f"excluded {compatibility.excluded_role_cat!r} roles"
            )
        return (
            f"{compatibility.verb}={verb!r} {boundary}: "
            + ", ".join(rendered_roles)
        )
    if pred.verb_roles_compatible is not None:
        compatibility = pred.verb_roles_compatible
        verb_units = _slot_units(slots.get(compatibility.verb))
        if not verb_units:
            return "the target match did not expose the governing verb"
        verb = _unit_lemma(verb_units[0], reg)
        frames = reg.selectional_frames(verb_units[0].surface.casefold(), compatibility.frame_categories)
        if not frames:
            if compatibility.require_declared_frame:
                return (
                    f"{compatibility.verb}={verb!r} required a declared "
                    "role frame"
                )
            return (
                f"{compatibility.verb}={verb!r} had no declared role frame; "
                "the compatibility boundary remained open"
            )
        rendered_roles = []
        for semantic_role, role_names in compatibility.roles.items():
            values = []
            for role_name in role_names:
                units = _slot_units(slots.get(role_name))
                if units:
                    values.append(
                        f"{role_name}={_unit_lemma(units[0], reg)!r}"
                    )
            rendered_roles.append(
                f"{semantic_role}({', '.join(values)})"
            )
        frame_names = ", ".join(category for category, _ in frames)
        return (
            f"{compatibility.verb}={verb!r} satisfied category-owned frame "
            f"{frame_names}: " + "; ".join(rendered_roles)
        )
    if pred.measure_holder_compatible is not None:
        compatibility = pred.measure_holder_compatible
        measure_units = _slot_units(slots.get(compatibility.measure_slot(slots)))
        if not measure_units:
            return "the target match did not expose the governing measure"
        measure = _unit_lemma(measure_units[0], reg)
        attribute_units = (
            _slot_units(slots.get(compatibility.attribute))
            if compatibility.attribute is not None
            else ()
        )
        attribute = (
            _unit_lemma(attribute_units[0], reg)
            if attribute_units
            else None
        )
        if (
            compatibility.when_declared
            and not reg.measure_has_holder_boundary(measure)
        ):
            return (
                f"{compatibility.measure}={measure!r} had no declared "
                "holder boundary, so the conditional relation was neutral"
            )
        rendered = []
        for holder_name in compatibility.holders:
            holder_units = _slot_units(slots.get(holder_name))
            if not holder_units:
                rendered.append(f"{holder_name}=unbound")
                continue
            holder = holder_units[0]
            holder_lemma = _unit_lemma(holder, reg)
            if (
                compatibility.allow_proper_name
                and _role_is_proper_name(holder, reg)
            ):
                categories = tuple(
                    compatibility.proper_name_measure_categories
                )
                permitted = not categories or any(
                    (
                        attribute is None
                        and reg.word_in_category(measure, category)
                    )
                    or (
                        attribute is not None
                        and any(
                            reg.category_routes_overlap(
                                route_category, category
                            )
                            for _, route_category in (
                                reg.attribute_compatibility_pairs(
                                    attribute, measure
                                )
                            )
                        )
                    )
                    for category in categories
                )
                rendered.append(
                    f"{holder_name}={holder_lemma!r} (proper name; "
                    + ("permitted" if permitted else "not permitted")
                    + ")"
                )
                continue
            pairs = reg.measure_holder_compatibility_pairs(
                measure, holder_lemma, attribute
            )
            licences = ", ".join(
                f"{measure_category} → {holder_category}"
                for measure_category, holder_category in pairs
            )
            rendered.append(
                f"{holder_name}={holder_lemma!r} via {licences}"
            )
        return f"{compatibility.measure}={measure!r}: " + "; ".join(rendered)
    if pred.attribute_compatible is not None:
        attribute_name = pred.attribute_compatible.attribute
        noun_name = pred.attribute_compatible.noun
        attribute_units = _slot_units(slots.get(attribute_name))
        noun_units = _slot_units(slots.get(noun_name))
        if not attribute_units and not noun_units:
            return "both optional compatibility slots were absent"
        if not attribute_units or not noun_units:
            return "the target match did not expose both compatibility slots"
        attribute = _unit_lemma(attribute_units[0], reg)
        noun = _unit_lemma(noun_units[0], reg)
        pairs = reg.attribute_compatibility_pairs(attribute, noun)
        if not pairs and pred.attribute_compatible.when_declared:
            return f"{attribute_name}={attribute!r} has no declared descriptor boundary"
        rendered = ", ".join(
            f"{attribute_category} → {noun_category}"
            for attribute_category, noun_category in pairs
        )
        return (
            f"{attribute_name}={attribute!r}, {noun_name}={noun!r} matched "
            f"{rendered}"
        )
    if pred.adverb_verb_compatible is not None:
        adverb_name = pred.adverb_verb_compatible.adverb
        verb_name = pred.adverb_verb_compatible.verb
        adverb_units = _slot_units(slots.get(adverb_name))
        verb_units = _slot_units(slots.get(verb_name))
        if not adverb_units:
            return "the optional adverb was absent"
        if not verb_units:
            return "the target match did not expose the modified verb"
        adverb = adverb_units[0].surface.casefold()
        verb = verb_units[0].surface.casefold()
        pairs = reg.adverb_verb_compatibility_pairs(adverb, verb)
        rendered = ", ".join(
            f"{adverb_category} → {verb_category}"
            for adverb_category, verb_category in pairs
        )
        return (
            f"{adverb_name}={adverb!r}, {verb_name}={verb!r} matched "
            f"{rendered}"
        )
    if pred.modifier_host_compatible is not None:
        modifier_name = pred.modifier_host_compatible.modifier
        host_name = pred.modifier_host_compatible.host
        object_name = pred.modifier_host_compatible.object
        modifier_units = _slot_units(slots.get(modifier_name))
        host_units = _slot_units(slots.get(host_name))
        object_units = _slot_units(slots.get(object_name)) if object_name else []
        if not modifier_units:
            return "the optional modifier was absent"
        if not host_units:
            return "the target match did not expose the modifier host"
        modifier = _unit_lemma(modifier_units[0], reg)
        host = _unit_lemma(host_units[0], reg)
        if pred.modifier_host_compatible.host_type == "verb":
            if not object_units:
                return "the target match did not expose the modifier object"
            roles = reg.matching_adposition_roles(modifier, _unit_lemma(object_units[0], reg),
                                                  host_units[0].surface.casefold())
            if roles:
                return f"{modifier_name}/{object_name} licensed by {host_name} as {', '.join(roles)}"
            return f"{modifier_name}/{object_name} licensed by nominal host {pred.modifier_host_compatible.nominal_host!r}"
        pairs = reg.modifier_host_compatibility_pairs(modifier, host)
        rendered = ", ".join(
            f"{modifier_category} → {host_category}"
            for modifier_category, host_category in pairs
        )
        reason = (
            f"{modifier_name}={modifier!r}, {host_name}={host!r} "
            + (f"matched {rendered}" if rendered else "used an open modifier")
        )
        if object_name is not None:
            if not object_units:
                return "the target match did not expose the modifier object"
            object_ = _unit_lemma(object_units[0], reg)
            frames = reg.modifier_attachment_frames(modifier, object_)
            if frames:
                rendered_frames = ", ".join(
                    f"{prep} + {obj} → {host_cat}"
                    for prep, obj, host_cat in frames
                )
                reason += f"; {object_name}={object_!r} activated {rendered_frames}"
        return reason
    if pred.distinct_from_owner is not None:
        entity_name = pred.distinct_from_owner.entity
        possessed_name = pred.distinct_from_owner.possessed
        entity_units = _slot_units(slots.get(entity_name))
        possessed_units = _slot_units(slots.get(possessed_name))
        if not entity_units or not possessed_units:
            return "the target match did not expose both owner roles"
        entity = _unit_lemma(entity_units[0], reg)
        owner = possessed_units[0].features.get("owner")
        return (
            f"{entity_name}={entity!r} differed from "
            f"{possessed_name}.owner={owner!r}"
        )
    if pred.slot_not_category is not None:
        slot_name = pred.slot_not_category.get("slot", "")
        category = pred.slot_not_category.get("cat", "")
        units = _slot_units(slots.get(slot_name))
        if not units:
            return f"the target match did not expose slot {slot_name!r}"
        identity = _unit_lemma(units[0], reg)
        return (
            f"{slot_name}={identity!r} was not in category {category!r}"
        )
    if pred.absent is not None:
        category = pred.absent["cat"]
        return f"no analyzed unit belonged to category {category!r}"
    if pred.unbound is not None:
        rendered = ", ".join(repr(name) for name in pred.unbound)
        noun = "slot" if len(pred.unbound) == 1 else "slots"
        return f"{noun} {rendered} remained unbound"
    if pred.distinct_measure is not None:
        rendered: list[str] = []
        for name in pred.distinct_measure:
            units = _slot_units(slots.get(name))
            if not units:
                return f"the target match did not expose slot {name!r}"
            unit = units[0]
            key = (
                _unit_lemma(unit, reg),
                unit.features.get("label"),
                unit.features.get("qualifier"),
            )
            rendered.append(f"{name}={key!r}")
        return ", ".join(rendered) + " were distinct measure keys"
    if pred.bound_requires_type is not None:
        requirement = pred.bound_requires_type
        if requirement.bound not in slots:
            return (
                f"{requirement.bound!r} remained unbound, so "
                f"{requirement.slot!r} retained its declared type"
            )
        units = _slot_units(slots.get(requirement.slot))
        binding = " ".join(unit.surface for unit in units)
        return (
            f"{requirement.bound!r} was bound, so "
            f"{requirement.slot}={binding!r} satisfied type "
            f"{requirement.type!r}"
        )
    names = (
        pred.distinct
        or pred.distinct_owner
        or pred.same_lemma
        or pred.same_surface
        or pred.same_number
        or pred.number_compatible
    )
    if names is None:
        expression, _ = _where_expression(rule, index)
        return f"the target match confirms {expression} passed"
    if (
        pred.same_number is not None
        or pred.number_compatible is not None
    ):
        values = {}
        for name in names:
            units = _slot_units(slots.get(name))
            if not units:
                values[name] = ""
                continue
            unit = units[0]
            number = unit.features.get("number")
            if unit.features.get("value_kind") == "count":
                value = unit.features.get("value")
                if isinstance(value, (int, float)):
                    number = "singular" if float(value) == 1 else "plural"
            values[name] = str(number or "")
    elif pred.distinct_owner is not None:
        values = {
            name: "/".join(
                str(unit.features.get("owner") or "")
                for unit in _slot_units(slots.get(name))
            )
            for name in names
        }
    elif pred.same_surface is not None:
        values = {
            name: "/".join(
                unit.surface.casefold()
                for unit in _slot_units(slots.get(name))
            )
            for name in names
        }
    else:
        values = {
            name: "/".join(
                _unit_lemma(unit, reg) for unit in _slot_units(slots.get(name))
            )
            for name in names
        }
    relation = (
        "were distinct"
        if pred.distinct is not None
        else "had distinct owners"
        if pred.distinct_owner is not None
        else "shared grammatical number"
        if pred.same_number is not None
        else "had compatible grammatical number"
        if pred.number_compatible is not None
        else "shared a surface form"
        if pred.same_surface is not None
        else "shared a lemma"
    )
    rendered = ", ".join(f"{name}={value!r}" for name, value in values.items())
    return f"{rendered} {relation}"


def _explain_candidate(
    project: Project,
    rule: PatternRule,
    fixtures: _Fixtures,
    reading: Any,
    target: RuleMatchResult | None,
    requested: dict[str, str],
    optional_choices: dict[tuple[int, ...], bool] | None = None,
    lexical_relaxations: tuple[LexicalRelaxation, ...] = (),
) -> tuple[tuple[PremiseSummary, ...], tuple[ConsumedUnitSummary, ...]]:
    seq = _flat_sentence(rule)
    unit_by_uid = {unit.uid: unit for unit in reading.units}
    slots = target.match.slots if target is not None else {}
    target_uids = target.match.consumed if target is not None else ()
    claimed = {
        unit.uid
        for value in slots.values()
        for unit in _slot_units(value)
    }
    remaining_literals = [
        unit_by_uid[uid]
        for uid in target_uids
        if uid in unit_by_uid and uid not in claimed
    ]
    premises: list[PremiseSummary] = []
    relaxations_by_slot = {
        relaxation.slot: relaxation for relaxation in lexical_relaxations
    }

    def relaxation_reason(relaxation: LexicalRelaxation) -> str:
        outcome = (
            "the ordinary matcher nevertheless retained the target rule"
            if target is not None
            else "the ordinary matcher was allowed to reject the target rule"
        )
        return (
            "lexical boundary mode deliberately sampled "
            f"{relaxation.surface!r} from {relaxation.broader_domain}, "
            f"outside the strict {relaxation.requirement}; {outcome}"
        )

    if seq is None:
        premises.append(
            PremiseSummary(
                index=0,
                kind="rule",
                expression="nested or multi-sentence premise pattern",
                binding=None,
                status="passed" if target is not None else "unverified",
                reason=(
                    "the reloaded target matched, but its edited pattern is "
                    "outside the flat token inspector"
                    if target is not None
                    else (
                        "the reloaded target was absent and its edited pattern "
                        "is outside the flat token inspector"
                    )
                ),
                sources=_dedupe_sources(
                    [project.source_index.rules.get(rule.id)]
                ),
            )
        )

    resolved_optional_choices: dict[tuple[int, ...], bool] = {}
    requested_optional_choices = optional_choices or {}
    unbound_optional_paths = _unbound_optional_paths(rule, seq or [])
    reader_omissions = _unbound_optional_paths(rule, seq or [], include_generation=False)

    def optional_group_has_match_evidence(token: MatchToken) -> bool:
        assert token.opt is not None
        for _, child, _ in _leaf_tokens(token.opt):
            if child.slot is not None and child.slot in slots:
                return True
            if child.lit is not None and any(
                unit.surface.casefold()
                in {option.casefold() for option in child.lit_options}
                for unit in remaining_literals
            ):
                return True
        return False

    for token_no, (path, token, optional_ancestors) in enumerate(
        _token_nodes(seq or [])
    ):
        source = _rule_token_source(project, rule.id, path)
        parent_active = all(
            resolved_optional_choices.get(ancestor, False)
            for ancestor in optional_ancestors
        )
        if token.opt is not None:
            if path in unbound_optional_paths:
                state = "omitted"
                included = False
                sentinels = ", ".join(
                    repr(name) for name in unbound_optional_paths[path]
                )
                if path in reader_omissions:
                    reason = (
                        "this negative-lookahead branch was omitted because "
                        f"where requires {sentinels} to remain unbound"
                    )
                else:
                    reason = f"generation_where prefers to leave {sentinels} unbound"
            elif not parent_active:
                state = "inactive"
                included = False
                reason = "an enclosing optional branch was omitted"
            else:
                included = requested_optional_choices.get(
                    path,
                    optional_group_has_match_evidence(token),
                )
                state = "included" if included else "omitted"
                if path in requested_optional_choices:
                    reason = (
                        "the generator included this declared optional branch"
                        if included
                        else "the generator omitted this declared optional branch"
                    )
                else:
                    reason = (
                        "the matcher consumed evidence from this optional branch"
                        if included
                        else "the matcher exposed no consumed evidence from "
                        "this optional branch"
                    )
            resolved_optional_choices[path] = included
            premises.append(
                PremiseSummary(
                    index=token_no,
                    kind="token",
                    expression=_token_expression(token),
                    binding=state,
                    status="passed",
                    reason=reason,
                    slot_type="optional",
                    sources=_dedupe_sources([source]),
                )
            )
            continue

        if not parent_active:
            premises.append(
                PremiseSummary(
                    index=token_no,
                    kind="token",
                    expression=_token_expression(token),
                    binding=None,
                    status="unverified",
                    reason="this token belongs to an omitted optional branch",
                    slot=token.slot,
                    slot_type=token.type or token.cat,
                    sources=_dedupe_sources([source]),
                )
            )
            continue

        if target is None:
            bound = requested.get(token.slot) if token.slot is not None else (
                token.lit_options[0] if token.lit_options else None
            )
            relaxation = (
                relaxations_by_slot.get(token.slot)
                if token.slot is not None
                else None
            )
            absent_sources: list[SourceRef | None] = [source]
            if token.cat is not None:
                absent_sources.append(
                    project.source_index.categories.get(token.cat)
                )
            if relaxation is not None:
                absent_sources.append(
                    project.source_index.lexicon.get(relaxation.identity)
                )
            premises.append(
                PremiseSummary(
                    index=token_no,
                    kind="token",
                    expression=_token_expression(token),
                    binding=bound,
                    status="relaxed" if relaxation is not None else "unverified",
                    reason=(
                        relaxation_reason(relaxation)
                        if relaxation is not None
                        else (
                            "target rule was absent; the matcher exposes no "
                            "partial premise result"
                        )
                    ),
                    slot=token.slot,
                    slot_type=token.type or token.cat,
                    sources=_dedupe_sources(absent_sources),
                )
            )
            continue

        if token.slot is not None:
            units = _slot_units(slots.get(token.slot))
        else:
            options = {option.casefold() for option in token.lit_options}
            literal_no = next(
                (
                    index
                    for index, unit in enumerate(remaining_literals)
                    if unit.surface.casefold() in options
                ),
                None,
            )
            units = (
                (remaining_literals.pop(literal_no),)
                if literal_no is not None
                else ()
            )
        category_path, category_refs = (
            _category_evidence(project, token, units[0])
            if units
            else ((), [])
        )
        sources: list[SourceRef | None] = [
            source
        ]
        for unit in units:
            sources.extend(
                _counted_lexical_sources(project, unit)
                if token.type == "counted" or token.counted
                else _possessed_sources(project, fixtures, unit)
                if token.type == "possessed" or token.possessed
                else _lexical_sources(project, unit)
            )
            sources.extend(_numeric_sources(project, token, unit))
            fixture = fixtures.sources.get(unit.surface.casefold())
            sources.append(fixture)
        sources.extend(category_refs)
        binding = " ".join(unit.surface for unit in units) or None
        relaxation = (
            relaxations_by_slot.get(token.slot)
            if token.slot is not None
            else None
        )
        premises.append(
            PremiseSummary(
                index=token_no,
                kind="token",
                expression=_token_expression(token),
                binding=binding,
                status=(
                    "relaxed"
                    if relaxation is not None
                    else "passed"
                    if units
                    else "unverified"
                ),
                reason=(
                    relaxation_reason(relaxation)
                    if relaxation is not None
                    else f"borrowed {token.context_role} from governing clause"
                    if token.context_role and units
                    else _token_reason(token, units, category_path)
                    if units
                    else "the matcher reported no consumable unit for this token"
                ),
                slot=token.slot,
                slot_type=token.type or token.cat,
                category_path=category_path,
                consumed=() if token.context_role else tuple(unit.uid for unit in units),
                sources=_dedupe_sources(sources),
            )
        )

    actual_bindings = _bindings(target) if target is not None else {}
    for where_no in range(len(rule.where)):
        expression, names = _where_expression(rule, where_no)
        predicate = rule.where[where_no]
        where_sources: list[SourceRef | None] = [
            project.source_index.rule_where.get((rule.id, where_no))
        ]
        if target is not None and predicate.attribute_compatible is not None:
            where_sources.extend(
                _attribute_compatibility_evidence(
                    project, predicate.attribute_compatible, slots
                )
            )
        if (
            target is not None
            and predicate.adverb_verb_compatible is not None
        ):
            where_sources.extend(
                _adverb_verb_compatibility_evidence(
                    project, predicate.adverb_verb_compatible, slots
                )
            )
        if (
            target is not None
            and predicate.modifier_host_compatible is not None
        ):
            modifier_units = _slot_units(
                slots.get(predicate.modifier_host_compatible.modifier)
            )
            host_units = _slot_units(
                slots.get(predicate.modifier_host_compatible.host)
            )
            object_name = predicate.modifier_host_compatible.object
            object_units = (
                _slot_units(slots.get(object_name))
                if object_name is not None
                else ()
            )
            if modifier_units and host_units:
                modifier = _unit_lemma(modifier_units[0], project.registry)
                host = _unit_lemma(host_units[0], project.registry)
                nominal_name = predicate.modifier_host_compatible.nominal_host
                nominal_units = _slot_units(slots.get(nominal_name)) if nominal_name else ()
                if nominal_units:
                    for role in project.registry.nominal_host_role_names(
                        modifier, _unit_lemma(nominal_units[0], project.registry)
                    ):
                        where_sources.append(project.source_index.adposition_roles.get(role))
                for role in project.registry.nominal_host_role_names(
                    modifier, host
                ):
                    where_sources.append(
                        project.source_index.adposition_roles.get(role)
                    )
                if object_units:
                    object_ = _unit_lemma(object_units[0], project.registry)
                    if predicate.modifier_host_compatible.host_type == "verb":
                        for role in project.registry.matching_adposition_roles(
                                modifier, object_, host_units[0].surface.casefold()):
                            where_sources.append(project.source_index.adposition_roles.get(role))
                    for role in project.registry.nominal_attachment_role_names(
                        modifier, object_
                    ):
                        where_sources.append(
                            project.source_index.adposition_roles.get(role)
                        )
        if (
            target is not None
            and predicate.measure_holder_compatible is not None
        ):
            where_sources.extend(
                _measure_holder_compatibility_evidence(
                    project,
                    predicate.measure_holder_compatible.attribute,
                    predicate.measure_holder_compatible.measure_slot(slots),
                    tuple(predicate.measure_holder_compatible.holders),
                    slots,
                )
            )
        if predicate.absent is not None:
            where_sources.append(
                project.source_index.categories.get(predicate.absent["cat"])
            )
        if predicate.bound_requires_category is not None:
            if predicate.bound_requires_category.bound_cat is not None:
                where_sources.append(project.source_index.categories.get(predicate.bound_requires_category.bound_cat))
            where_sources.append(
                project.source_index.categories.get(
                    predicate.bound_requires_category.cat
                )
            )
        if predicate.bound_rejects_category is not None:
            where_sources.append(
                project.source_index.categories.get(
                    predicate.bound_rejects_category.cat
                )
            )
        if predicate.category_requires_bound is not None:
            where_sources.append(
                project.source_index.categories.get(
                    predicate.category_requires_bound.cat
                )
            )
        if predicate.same_category_membership is not None:
            where_sources.append(
                project.source_index.categories.get(
                    predicate.same_category_membership.cat
                )
            )
        if predicate.polarity_compatible is not None:
            where_sources.extend(
                project.source_index.categories.get(category)
                for category in predicate.polarity_compatible.categories
            )
        if predicate.proportional_delta_compatible is not None:
            where_sources.append(
                project.source_index.categories.get(
                    predicate.proportional_delta_compatible.direction_cat
                )
            )
        if predicate.category_nonoverlap is not None and target is not None:
            for role_name in predicate.category_nonoverlap:
                role_units = _slot_units(slots.get(role_name))
                if role_units:
                    where_sources.append(
                        project.source_index.categories.get(
                            _unit_lemma(role_units[0], project.registry)
                        )
                    )
        if predicate.category_contains is not None and target is not None:
            containment = predicate.category_contains
            for role_name in (containment.collection, *containment.members):
                role_units = _slot_units(slots.get(role_name))
                if role_units:
                    where_sources.append(
                        project.source_index.categories.get(
                            _unit_lemma(role_units[0], project.registry)
                        )
                    )
        if predicate.verb_role_compatible is not None:
            role_category = (
                predicate.verb_role_compatible.role_cat
                or predicate.verb_role_compatible.excluded_role_cat
            )
            where_sources.extend(
                (
                    project.source_index.categories.get(
                        predicate.verb_role_compatible.verb_cat
                    ),
                    project.source_index.categories.get(
                        role_category
                    ),
                )
            )
        if predicate.verb_roles_compatible is not None and target is not None:
            verb_units = _slot_units(
                slots.get(predicate.verb_roles_compatible.verb)
            )
            if verb_units:
                for category, frame in project.registry.selectional_frames(
                    verb_units[0].surface.casefold(), predicate.verb_roles_compatible.frame_categories
                ):
                    where_sources.append(
                        project.source_index.categories.get(category)
                    )
                    where_sources.extend(
                        project.source_index.categories.get(target_category)
                        for target_category in frame.values()
                    )
                    for role, target_category in frame.items():
                        for slot_name in predicate.verb_roles_compatible.roles.get(role, ()):
                            units = _slot_units(slots.get(slot_name))
                            if len(units) == 1:
                                where_sources.extend(_included_category_sources(
                                    project, _unit_lemma(units[0], project.registry), target_category))
        premises.append(
            PremiseSummary(
                index=where_no,
                kind="where",
                expression=expression,
                binding=(
                    ", ".join(f"{name}=unbound" for name in names)
                    if predicate.unbound is not None
                    else ", ".join(
                        f"{name}="
                        f"{actual_bindings.get(name, requested.get(name, ''))}"
                        for name in names
                    )
                ),
                status="passed" if target is not None else "unverified",
                reason=(
                    _where_reason(rule, where_no, slots, project.registry)
                    if target is not None
                    else (
                        "target rule was absent; the matcher exposes no "
                        "partial predicate result"
                    )
                ),
                sources=_dedupe_sources(where_sources),
            )
        )

    consumed = tuple(
        ConsumedUnitSummary(
            uid=uid,
            surface=unit_by_uid[uid].surface,
            sense=unit_by_uid[uid].sense(),
            lemma=_unit_lemma(unit_by_uid[uid], project.registry),
        )
        for uid in target_uids
        if uid in unit_by_uid
    )
    return tuple(premises), consumed


