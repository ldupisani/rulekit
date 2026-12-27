"""Merged multi-word verb agreement/finiteness and deictically scoped age comparisons.

Verifies two general capabilities and their precision/deictic boundaries:
1. Condensed particle verbs (merge-particle-verb) and perfect verbs (merge-perfect)
   resolve lexical subject-verb agreement and finiteness through their inflected
   head word rather than failing lexicon lookup on the multi-word surface.
2. Population comparison contexts accept calendar/birth-period bases, resolve
   their possessive determiners explicitly to the introduced population, preserve
   embedded comparison temporal perspective separately from the observation verb,
   and enforce population-dimension and forward-antecedent scope.

All examples are invented; no benchmark prose is included.
"""

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_candidate
from rulekit.kernel.engine import analyze, run_document, solve
from rulekit.kernel.model import BatchEvidence, Relation
from rulekit.kernel.patterns import (
    is_finite_verb_form,
    is_singular_finite_form,
)


@pytest.fixture(scope="module")
def curated_project():
    return load_project(Path("projects/curated"))


@pytest.fixture(scope="module")
def curated_reg(curated_project):
    return curated_project.registry


# ---------------------------------------------------------------------------
# 1. Merged particle and perfect verb condensation, finiteness, and agreement
# ---------------------------------------------------------------------------


def test_particle_verb_records_head_fold_and_preserves_perfect_auxiliary(curated_reg):
    r_simple = analyze("They found out that Mira is 3 months older than Nora.", curated_reg)
    verb_simple = next(u for u in r_simple.units if u.surface == "found out")
    assert verb_simple.features.get("particle_head_fold") == "found"
    assert verb_simple.features.get("verb_particle") == "out"
    assert not verb_simple.features.get("perfect_auxiliary")

    r_perfect = analyze("They had found out that Mira is 3 months older than Nora.", curated_reg)
    verb_perfect = next(u for u in r_perfect.units if u.surface == "had found out")
    assert verb_perfect.features.get("perfect_auxiliary") == "had"
    assert verb_perfect.features.get("verb_particle") == "out"
    assert "particle_head_fold" not in verb_perfect.features


def test_finite_and_singular_finite_helpers_inspect_merged_verb_head(curated_reg):
    assert is_finite_verb_form("found out", "find", curated_reg)
    assert is_finite_verb_form("find out", "find", curated_reg)
    assert is_finite_verb_form("finds out", "find", curated_reg)
    assert not is_finite_verb_form("finding out", "find", curated_reg)
    assert not is_finite_verb_form("giving away", "give", curated_reg)
    assert is_finite_verb_form("had found", "find", curated_reg)
    assert not is_finite_verb_form("having found", "find", curated_reg)

    assert is_singular_finite_form("found out", "find", curated_reg)
    assert is_singular_finite_form("finds out", "find", curated_reg)
    assert not is_singular_finite_form("find out", "find", curated_reg)
    assert not is_singular_finite_form("finding out", "find", curated_reg)


@pytest.mark.parametrize(
    ("sentence", "should_match"),
    [
        (
            "They found out that Mira is 3 months older than Nora while Nora is 4 months older than Omar.",
            True,
        ),
        (
            "They find out that Mira is 3 months older than Nora while Nora is 4 months older than Omar.",
            True,
        ),
        (
            "They had found out that Mira is 3 months older than Nora while Nora is 4 months older than Omar.",
            True,
        ),
        (
            "They have found out that Mira is 3 months older than Nora while Nora is 4 months older than Omar.",
            True,
        ),
        (
            "They finds out that Mira is 3 months older than Nora while Nora is 4 months older than Omar.",
            False,
        ),
        (
            "They finding out that Mira is 3 months older than Nora while Nora is 4 months older than Omar.",
            False,
        ),
        (
            "They has found out that Mira is 3 months older than Nora while Nora is 4 months older than Omar.",
            False,
        ),
    ],
)
def test_merged_verb_agreement_and_finiteness_on_reported_chain(
    curated_reg, sentence, should_match
):
    doc = run_document([analyze(sentence, curated_reg)], curated_reg)
    matched_ids = [rr.match.rule.id for rr in doc.rule_results[0]]
    assert ("arithmetic/reported-age-comparison-chain" in matched_ids) is should_match


def test_merged_particle_and_perfect_verb_agreement_in_distinct_domains(curated_reg):
    # Distinct domain 1 (fraction-of-pool event, singular named actor):
    for good in (
        "Priya gave away 1/3 of the notebooks.",
        "Priya gives away 1/3 of the notebooks.",
        "Priya had given away 1/3 of the notebooks.",
        "Priya has given away 1/3 of the notebooks.",
    ):
        doc = run_document([analyze(good, curated_reg)], curated_reg)
        matched_ids = [rr.match.rule.id for rr in doc.rule_results[0]]
        assert "arithmetic/fraction-of-pool" in matched_ids, good

    for bad in (
        "Priya give away 1/3 of the notebooks.",
        "Priya have given away 1/3 of the notebooks.",
        "Priya giving away 1/3 of the notebooks.",
    ):
        doc = run_document([analyze(bad, curated_reg)], curated_reg)
        matched_ids = [rr.match.rule.id for rr in doc.rule_results[0]]
        assert "arithmetic/fraction-of-pool" not in matched_ids, bad

    # Distinct domain 2 (exceptive-loss event, plural common-noun actor):
    for good in (
        "The teachers gave away all the notebooks but 3.",
        "The teachers give away all the notebooks but 3.",
        "The teachers had given away all the notebooks but 3.",
        "The teachers have given away all the notebooks but 3.",
    ):
        doc = run_document([analyze(good, curated_reg)], curated_reg)
        matched_ids = [rr.match.rule.id for rr in doc.rule_results[0]]
        assert any("but" in rid or "except" in rid for rid in matched_ids), (good, matched_ids)

    for bad in (
        "The teachers gives away all the notebooks but 3.",
        "The teachers has given away all the notebooks but 3.",
        "The teachers giving away all the notebooks but 3.",
    ):
        doc = run_document([analyze(bad, curated_reg)], curated_reg)
        matched_ids = [rr.match.rule.id for rr in doc.rule_results[0]]
        assert not any("but" in rid or "except" in rid for rid in matched_ids), (bad, matched_ids)

    # Surface-only past-tense category witnesses the merged particle verb's head form.
    r_past_head = analyze("They found out that Mira is 3 months older than Nora.", curated_reg)
    found_out = next(u for u in r_past_head.units if u.surface == "found out")
    assert curated_reg.unit_in_category(found_out, "past_tense_clause_verb")
    r_pres_head = analyze("They find out that Mira is 3 months older than Nora.", curated_reg)
    find_out = next(u for u in r_pres_head.units if u.surface == "find out")
    assert not curated_reg.unit_in_category(find_out, "past_tense_clause_verb")

    # End-to-end arithmetic verification in the fraction-of-pool domain.
    r_past = solve(
        "Priya has 18 notebooks. Priya gave away 1/3 of the notebooks. "
        "How many notebooks does Priya have left?",
        curated_reg,
    )
    assert r_past.answer.kind == "number"
    assert r_past.answer.value == 12

    r_bad = solve(
        "Priya has 18 notebooks. Priya give away 1/3 of the notebooks. "
        "How many notebooks does Priya have left?",
        curated_reg,
    )
    assert r_bad.answer.kind == "decline"


# ---------------------------------------------------------------------------
# 2. Calendar comparison bases, deictic references, and scoped age differences
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("basis", "report", "unit", "ask_unit", "direction", "ask_a", "ask_b", "expected"),
    [
        ("birth month", "found out", "months", "months", "older", "Mira", "Sato", 5),
        ("birth year", "found out", "years", "years", "older", "Mira", "Sato", 5),
        ("birthday", "discovered", "years", "months", "older", "Mira", "Sato", 60),
        ("birth day", "noticed", "days", "days", "older", "Mira", "Sato", 5),
        ("birth month", "find out", "months", "months", "younger", "Sato", "Mira", 5),
        ("birthday", "realized", "months", "months", "younger", "Sato", "Mira", 5),
    ],
)
def test_unanchored_age_graph_across_calendar_bases_and_report_verbs(
    curated_reg, basis, report, unit, ask_unit, direction, ask_a, ask_b, expected
):
    text = (
        f"Four colleagues were comparing their ages based on their {basis}. "
        f"They {report} that Mira is 3 {unit} older than Nora while Nora is 6 {unit} older than Omar. "
        f"Then, Sato is 4 {unit} older than Omar. "
        f"How much {direction} in {ask_unit} is {ask_a} than {ask_b}?"
    )
    r = solve(text, curated_reg)
    assert r.answer.kind == "number", r.answer
    assert r.answer.value == expected
    assert not r.deficiencies()


def test_population_context_binds_possessives_and_separates_report_perspective(curated_reg):
    text = (
        "Four colleagues were comparing their ages based on their birth month. "
        "They found out that Mira is 3 months older than Nora while Nora is 6 months older than Omar. "
        "Then, Sato is 4 months older than Omar. "
        "How much older in months is Mira than Sato?"
    )
    r = solve(text, curated_reg)
    assert r.answer.kind == "number"
    assert r.answer.value == 5
    assert not r.deficiencies()

    # Both possessives in S0 bind explicitly to the plural population group.
    p0 = r.premises[0]
    group_unit = p0.units[0]
    possessives = [u for u in p0.units if u.surface == "their"]
    assert len(possessives) == 2
    for pron in possessives:
        ref_obs = [ob for ob in pron.obligations() if ob.need == "refers"]
        assert len(ref_obs) == 1
        assert ref_obs[0].met
        assert ref_obs[0].target is group_unit

    # Emitted comparison-population carries resolved entity and basis identities.
    pop = next(
        f for f in r.store.by_kind(BatchEvidence) if f.kind == "comparison-population"
    )
    assert pop.entity == "colleague"
    assert pop.measure == "age"
    assert pop.value == 4
    assert pop.entity_ref.resolved
    assert pop.container_ref is not None
    assert pop.container_ref.resolved
    assert pop.container_ref.head == "month"
    assert pop.container_ref.qualifiers == ("birth",)
    assert pop.container_ref.owner is not None
    assert pop.container_ref.owner.head == "colleague"

    # Embedded age relations keep their present perspective separately from past 'found out'.
    rels = list(r.store.by_kind(Relation))
    assert len(rels) == 3
    assert all(rel.provenance.temporal_perspective == "is" for rel in rels)


@pytest.mark.parametrize(
    ("label", "text"),
    [
        (
            "opposite-direction",
            "Four colleagues were comparing their ages based on their birth month. "
            "They found out that Mira is 3 months older than Nora while Nora is 6 months older than Omar. "
            "Then, Sato is 4 months older than Omar. "
            "How much older in months is Sato than Mira?",
        ),
        (
            "wrong-population-property-height",
            "Four colleagues were comparing their heights based on their birth month. "
            "They found out that Mira is 3 months older than Nora while Nora is 6 months older than Omar. "
            "Then, Sato is 4 months older than Omar. "
            "How much older in months is Mira than Sato?",
        ),
        (
            "wrong-population-property-weight",
            "Four colleagues were comparing their weights based on their birthday. "
            "They found out that Mira is 3 months older than Nora while Nora is 6 months older than Omar. "
            "Then, Sato is 4 months older than Omar. "
            "How much older in months is Mira than Sato?",
        ),
        (
            "population-count-too-high",
            "Five colleagues were comparing their ages based on their birth month. "
            "They found out that Mira is 3 months older than Nora while Nora is 6 months older than Omar. "
            "Then, Sato is 4 months older than Omar. "
            "How much older in months is Mira than Sato?",
        ),
        (
            "population-count-too-low",
            "Three colleagues were comparing their ages based on their birth month. "
            "They found out that Mira is 3 months older than Nora while Nora is 6 months older than Omar. "
            "Then, Sato is 4 months older than Omar. "
            "How much older in months is Mira than Sato?",
        ),
        (
            "cataphoric-group-pronoun-before-population",
            "They found out that Mira is 3 months older than Nora while Nora is 6 months older than Omar. "
            "Four colleagues were comparing their ages based on their birth month. "
            "Then, Sato is 4 months older than Omar. "
            "How much older in months is Mira than Sato?",
        ),
        (
            "missing-population-antecedent-for-they",
            "They found out that Mira is 3 months older than Nora while Nora is 6 months older than Omar. "
            "Then, Sato is 4 months older than Omar. "
            "How much older in months is Mira than Sato?",
        ),
        (
            "ungrammatical-singular-particle-verb",
            "Four colleagues were comparing their ages based on their birth month. "
            "They finds out that Mira is 3 months older than Nora while Nora is 6 months older than Omar. "
            "Then, Sato is 4 months older than Omar. "
            "How much older in months is Mira than Sato?",
        ),
        (
            "nonfinite-particle-verb",
            "Four colleagues were comparing their ages based on their birth month. "
            "They finding out that Mira is 3 months older than Nora while Nora is 6 months older than Omar. "
            "Then, Sato is 4 months older than Omar. "
            "How much older in months is Mira than Sato?",
        ),
        (
            "question-copula-agreement-mismatch",
            "Four colleagues were comparing their ages based on their birth month. "
            "They found out that Mira is 3 months older than Nora while Nora is 6 months older than Omar. "
            "Then, Sato is 4 months older than Omar. "
            "How much older in months are Mira than Sato?",
        ),
        (
            "self-comparison-question",
            "Four colleagues were comparing their ages based on their birth month. "
            "They found out that Mira is 3 months older than Nora while Nora is 6 months older than Omar. "
            "Then, Sato is 4 months older than Omar. "
            "How much older in months is Mira than Mira?",
        ),
    ],
)
def test_age_comparison_deictic_and_scope_declines(curated_reg, label, text):
    r = solve(text, curated_reg)
    assert r.answer.kind == "decline", f"{label} unexpectedly committed: {r.answer}"


@pytest.mark.parametrize(
    "rule_id",
    [
        "arithmetic/population-comparison-context",
        "arithmetic/reported-age-comparison-chain",
        "arithmetic/sequenced-measured-age-comparison",
    ],
)
def test_modified_comparison_rules_generate_cleanly_in_strict_mode(
    curated_project, rule_id
):
    for seed in (1, 2, 7, 19, 42):
        cand = generate_candidate(
            curated_project, rule_id=rule_id, seed=seed, generation_mode="strict"
        )
        assert cand.target_status == "matched", (rule_id, seed, cand.sentence)
        assert not cand.deficiencies, (rule_id, seed, cand.deficiencies, cand.sentence)
