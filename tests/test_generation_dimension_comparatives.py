"""Core ownership of generic dimension comparatives."""

from dataclasses import fields, replace
from pathlib import Path

import pytest

from rulekit.data.project import compile_project_registry, load_project
from rulekit.data.schemas import CategoriesDoc
from rulekit.generation import generate_candidate


ROOT = Path(__file__).resolve().parents[1]
CURATED = ROOT / "projects" / "curated"
GSM8K = ROOT / "projects" / "gsm8k"

MORE = {"heavier", "higher", "larger", "longer", "taller", "wider"}
LESS = {"lighter", "shorter", "smaller"}
MOVED_WORDS = MORE | LESS
MOVED_MEMBERS = {
    "dimension_more": sorted(MORE),
    "dimension_less": sorted(LESS),
    "linear_dimension_comparative": sorted(
        {"higher", "larger", "longer", "taller", "wider", "shorter", "smaller"}
    ),
    "mass_dimension_comparative": ["heavier", "lighter"],
    "duration_dimension_comparative": ["longer", "shorter"],
    "motion_distance_comparative": ["longer", "shorter"],
    "measured_comparative": sorted(MOVED_WORDS),
}
CORE_MEMBERSHIPS = {
    word: tuple(
        sorted(category for category, words in MOVED_MEMBERS.items() if word in words)
    )
    for word in MOVED_WORDS
}
CORE_MEMBERSHIPS["larger"] = tuple(sorted(
    (*CORE_MEMBERSHIPS["larger"], "area_excess_comparative", "sequence_growth_descriptor")
))
for word in ("longer", "shorter"):
    CORE_MEMBERSHIPS[word] = tuple(sorted(
        (*CORE_MEMBERSHIPS[word], "text_length_comparative", "duration_delta_comparative")
    ))
CORE_MEMBERSHIPS["longer"] = tuple(sorted(
    (*CORE_MEMBERSHIPS["longer"], "activity_continuation_marker", "ceased_state_comparative", "duration_extent_comparative")
))
for word in ("taller", "shorter"):
    CORE_MEMBERSHIPS[word] = tuple(sorted((*CORE_MEMBERSHIPS[word], "stature_comparative")))
for word in MOVED_WORDS - {"wider"}:
    CORE_MEMBERSHIPS[word] = tuple(sorted(
        (*CORE_MEMBERSHIPS[word], "higher" if word in MORE else "lower")
    ))


def _without_moved_members(doc: CategoriesDoc) -> CategoriesDoc:
    members = {
        category: [
            word
            for word in words
            if word not in MOVED_MEMBERS.get(category, ())
        ]
        for category, words in doc.members.items()
    }
    return doc.model_copy(update={"members": members})


def test_dimension_comparatives_and_signed_memberships_share_ownership() -> None:
    project = load_project(CURATED)
    core = next(pack for pack in project.packs if pack.name == "core-english")
    expected_source = (
        ROOT / "packs/core-english/lexicon/core.yaml"
    ).resolve()

    assert MOVED_WORDS <= set(core.lexicon)
    assert {
        project.source_index.lexicon[word].path.resolve()
        for word in MOVED_WORDS
    } == {expected_source}
    assert all(
        project.registry.word_categories[word] == CORE_MEMBERSHIPS[word]
        for word in MOVED_WORDS
    )
    assert project.registry.category_polarity["dimension_more"] == 1
    assert project.registry.category_polarity["dimension_less"] == -1


def test_combined_pack_semantics_are_identical_to_legacy_ownership() -> None:
    project = load_project(GSM8K)
    core, arithmetic, physics, chemistry = project.packs
    legacy_core = replace(
        core,
        lexicon={
            word: entry
            for word, entry in core.lexicon.items()
            if word not in MOVED_WORDS
        },
        lexicon_sources={
            word: path
            for word, path in core.lexicon_sources.items()
            if word not in MOVED_WORDS
        },
        categories=[
            _without_moved_members(doc) for doc in core.categories
        ],
    )
    legacy_arithmetic = replace(
        arithmetic,
        lexicon={
            **arithmetic.lexicon,
            **{word: core.lexicon[word] for word in MOVED_WORDS},
        },
        lexicon_sources={
            **arithmetic.lexicon_sources,
            **{
                word: core.lexicon_sources[word]
                for word in MOVED_WORDS
            },
        },
        categories=[
            *arithmetic.categories,
            CategoriesDoc.model_validate(
                {
                    "format": "rulekit/categories@1",
                    "members": MOVED_MEMBERS,
                }
            ),
        ],
    )
    legacy = compile_project_registry(
        project.doc,
        [legacy_core, legacy_arithmetic, physics, chemistry]
    )
    compared_fields = {
        field.name
        for field in fields(project.registry)
        if field.name != "fingerprint"
    }

    assert {
        name
        for name in compared_fields
        if getattr(project.registry, name) != getattr(legacy, name)
    } == set()
    for word in MORE - {"wider"}:
        assert set(project.registry.word_categories[word]) == {
            *CORE_MEMBERSHIPS[word],
            "higher",
        }
    assert project.registry.word_categories["wider"] == CORE_MEMBERSHIPS["wider"]
    for word in LESS:
        assert set(project.registry.word_categories[word]) == {
            *CORE_MEMBERSHIPS[word],
            "lower",
        }


def test_dimension_comparatives_rule_availability(curated_availability) -> None:
    assert curated_availability[
        "arithmetic/anchored-relation-postfix-dimension"
    ].supported
    assert curated_availability[
        "arithmetic/anchored-relation-conjoined-anchor"
    ].supported


@pytest.mark.parametrize("comparative", sorted(MOVED_WORDS))
def test_every_dimension_comparative_generates_a_matcher_confirmed_specimen(
    comparative: str,
) -> None:
    candidate = generate_candidate(
        load_project(CURATED),
        rule_id="arithmetic/anchored-relation-postfix-dimension",
        seed=0,
        locked_bindings={"dir": comparative},
    )
    premise = next(row for row in candidate.premises if row.slot == "dir")
    direct = "dimension_more" if comparative in MORE else "dimension_less"

    assert candidate.generator_version == "g7-structural-context"
    assert candidate.target_status == "matched"
    assert premise.binding == comparative
    assert premise.status == "passed"
    assert premise.category_path == (
        comparative,
        direct,
        "dimension_comparative",
        "comparative",
    )
    assert {
        "rule-token",
        "lexicon",
        "category-member",
        "category",
    } <= {source["kind"] for source in premise.sources}


def test_exploration_exposes_comparatives_for_postfix_dimensions(curated_fillers) -> None:
    for comparative in MOVED_WORDS:
        placements = {
            (placement["rule_id"], placement["slot"])
            for placement in curated_fillers[comparative]["placements"]
        }
        assert (
            "arithmetic/anchored-relation-postfix-dimension",
            "dir",
        ) in placements
