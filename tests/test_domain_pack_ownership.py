"""Shared domain capabilities survive project isolation and vocabulary quarantine."""
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import list_rule_availability, list_ask_availability
from rulekit.harness.bench import run_suite
from rulekit.validation.generation_coverage import inspect_target
from rulekit.lint.checks import lint_checks

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def full_registry():
    return load_project(REPO / "projects/curated").registry


def test_compiles_with_substance(full_registry):
    assert len(full_registry.lexicon) > 2000
    assert full_registry.conversions[("hour", "minute")] == 60
    assert full_registry.conversions[("minute", "hour")] == pytest.approx(1 / 60)


def test_enriched_registry_guards_nonfinite_main_verbs(full_registry):
    # A category can gain participles even when today's other constraints
    # happen to narrow a particular rule to finite verbs.
    assert not [f for f in lint_checks(full_registry) if f.code == "nonfinite-main-verb"]


def test_quarantine_is_not_vocabulary(full_registry):
    assert full_registry.quarantine.keys().isdisjoint(full_registry.lexicon)
    assert full_registry.quarantine.keys().isdisjoint(full_registry.plural_to_singular)


def test_noun_lemma_unifies_number_forms(full_registry):
    # 'coins' had its own difg entry; the lemma must still be 'coin'
    from rulekit.kernel.engine import analyze

    reading = analyze("Tom lost 2 coins.", full_registry)
    coins = next(u for u in reading.units if "coins" in u.features.get("fold", ""))
    assert coins.features["lemma"] == "coin"


def test_domain_ownership_and_isolation():
    curated = load_project(REPO / "projects/curated")
    assert not (REPO / "packs/difg-mined").exists()
    assert all(result.outcome == "correct"
               for result in run_suite(curated.suite_items(), curated.registry).results)
    for name in ("cogs", "pmb"):
        names = {pack.name for pack in load_project(REPO / "projects" / name).packs}
        assert "logic" in names and "arithmetic" not in names
    assert "logic" not in {pack.name for pack in load_project(REPO / "projects/folio").packs}


def test_projection_manifests_share_pronouns_but_keep_independent_verb_licences():
    for name, expected in (("cogs", set()), ("pmb", {"i", "they", "we"})):
        reg = load_project(REPO / "projects" / name).registry
        rules = {rule.id: rule.match["sentence"] for rule in reg.rules}
        transitive = rules["semantic/transitive-person-pronoun-simple-past-indefinite-theme"]
        finite = rules["semantic/intransitive-person-pronoun-finite-agent"]
        assert transitive[0].cat == finite[0].cat == "semantic_pmb_person_pronoun"
        assert {w for w in reg.lexicon if reg.word_in_category(w, finite[0].cat)} == expected
        assert transitive[1].cat != finite[1].cat


def test_transferred_domain_readers_remain_independently_reachable():
    """An imperative hidden behind a sibling must not pass on availability alone."""
    project = load_project(REPO / "projects/curated")
    targets = {
        "arithmetic/anaphoric-multiplier-standard-motion-distance",
        "arithmetic/motion-distance-comparative",
        "ask/affine-convert",
        "ask/arith-divide",
        "ask/arith-minus",
        "ask/arith-percent-change",
        "ask/arith-percent-of",
        "ask/arith-plus",
        "ask/arith-power",
        "ask/arith-sqrt",
        "ask/arith-times",
        "ask/calendar-day-of-year",
        "ask/calendar-span-between",
        "ask/coord-distance-between",
        "ask/coord-distance-from",
        "ask/coord-slope-between",
        "ask/discounted-total-flat",
        "ask/discounted-total-per-unit",
        "ask/geometry-hypotenuse",
        "ask/list-statistic",
        "ask/list-statistic-average",
        "ask/number-theory-choose",
        "ask/number-theory-factorial-postfix",
        "ask/number-theory-of",
        "ask/physics-eponymic-quantity",
        "ask/physics-qualified-quantity-past",
        "ask/physics-quantity-change",
        "ask/physics-quantity-imperative",
        "ask/rate-cost-converted",
        "ask/trig-cosine",
        "ask/trig-sine",
        "ask/trig-tangent",
        "ask/unit-convert-how-many-in",
        "ask/unit-convert-how-many-is",
        "ask/unit-convert-imperative",
        "ask/vector-dot",
        "ask/vector-magnitude",
    }
    availability = {row.id: row for row in (*list_rule_availability(project), *list_ask_availability(project))}
    assert availability["arithmetic/dangling-motion-distance-comparative"].generation == "safety"
    for rule in (*project.registry.rules, *project.registry.asks):
        if rule.id in targets:
            row = inspect_target(project, rule, availability[rule.id])
            assert row["status"] == "clean" and row["samples"] == 3, row
            targets.remove(rule.id)
    assert not targets
