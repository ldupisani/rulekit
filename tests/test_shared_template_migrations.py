"""Shared grammar preserves public identities, variant-specific gates and evidence."""

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


def family(project, library, template):
    path = (Path("packs") / library).resolve()
    return {
        rid for rid, ref in project.source_index.rule_templates.items()
        if ref.path == path and ref.label == template
    }


def test_measured_property_preserves_tense_roles_and_storage_form(project):
    targets = family(project, "arithmetic/templates/measured-properties.yaml", "measured-property")
    assert targets == {
        "ask/how-many-measure-units-does-entity-verb",
        "ask/how-many-duration-units-did-event-last",
        "ask/how-many-frequency-units-does-entity-run-at",
        "ask/how-many-power-units-does-entity-use",
        "ask/how-many-duration-units-did-structure-endure",
    }
    asks = {a.id: a for a in project.registry.asks}
    for rid in targets:
        assert asks[rid].resolves["evidence_temporal_perspective"] == "{aux.surface}"
    assert "evidence_temporal_perspective" not in asks["ask/how-many-mass-units-does-entity-weigh"].resolves
    assert asks["ask/how-many-power-units-does-entity-use"].satisfies == {"verb": ["subject", "dobj"]}
    assert asks["ask/how-many-duration-units-did-structure-endure"].satisfies == {"verb": ["subject"]}
    storage = asks["ask/how-many-measure-units-does-entity-verb"].alternate_forms["storage"]
    assert storage.question[2].cat == "data_storage_unit"
    assert storage.satisfies == {"verb": ["subject", "dobj"]}


@pytest.mark.parametrize("target", [
    "ask/how-many-power-units-does-entity-use",
    "ask/how-many-duration-units-did-structure-endure",
])
def test_measured_property_scenarios_still_use_their_declared_evidence(project, target):
    candidate = generate_ask_scenario(project, ask_id=target, seed=17, scenario_mode="answerable")
    assert candidate.target_ask == target
    assert candidate.answer["committed"]
    assert candidate.target_source == project.source_index.asks[target].to_json()


@pytest.mark.parametrize("tense, offset", [("future", "n"), ("past", "-n")])
def test_shared_age_ratios_keep_offsets_and_variant_boundaries(project, tense, offset):
    targets = family(project, "arithmetic/templates/age-ratios.yaml", "offset-age-ratio")
    assert len(targets) == 13
    rules = {r.id: r for r in project.registry.rules}
    multiplier = rules[f"arithmetic/temporal-offset-times-as-old-as-{tense}"]
    fraction = rules[f"arithmetic/temporal-offset-fraction-as-old-as-{tense}"]
    for rule in (multiplier, fraction):
        assert rule.id in targets
        fields = rule.emits[0].fields
        assert fields["subject_offset"] == fields["standard_offset"] == offset
        assert rule.where[-1].absent == {"cat": "temporal_marker"}
    assert multiplier.match["sentence"][-1].slot == "std"
    assert fraction.match["sentence"][-1].lit == "."
    assert not multiplier.generation_quantities
    assert fraction.generation_quantities[0].slot == "n"
    assert multiplier.consumes == ["n"] and fraction.consumes == ["n", "k"]
    pinned = rules["arithmetic/temporal-offset-times-as-old-as-future-std-now"]
    assert pinned.id not in targets
    assert pinned.emits[0].fields["standard_offset"] == 0


@pytest.mark.parametrize("kind, quantifier, size, direct", [
    ("existential", "some", 6, 4),
    ("universal", "every", 4, 1),
    ("universal", "all", 5, 4),
    ("universal", "no", 7, 1),
])
def test_truth_wrappers_keep_verdict_and_direct_form_contracts(project, kind, quantifier, size, direct):
    targets = family(project, "logic/templates/truth-wrapper.yaml", f"impersonal-{kind}-{quantifier}-ask")
    assert len(targets) == size
    assert {project.source_index.asks[rid].path.name for rid in targets} == {"logic.yaml", "activities.yaml"}
    asks = [a for a in project.registry.asks if a.id in targets]
    assert sum("direct" in a.alternate_forms for a in asks) == direct
    for ask in asks:
        assert ask.match["question"][4].lit == quantifier
        assert ask.resolves["consumer"] == f"{kind}-verdict"
        assert ask.resolves["polarity"] == ("false" if quantifier == "no" else "true")
        assert ask.resolves["evidence_temporal_perspective"] == (
            "past" if ask.id.endswith("-past") else "present"
        )
        assert ask.satisfies == {"wrapper": ["subject"], "expletive": ["refers"]}
        assert ask.generation.evidence_plans


@pytest.mark.parametrize("target", ["ask/logic-activity-no", "ask/logic-existential-some-verbal"])
def test_direct_questions_use_the_same_evidence_as_the_wrapper(project, target):
    def generate(form):
        return generate_ask_scenario(
            project, ask_id=target, ask_form=form, seed=17, scenario_mode="answerable",
        )

    wrapped, direct = generate("default"), generate("direct")
    assert wrapped.question != direct.question
    assert wrapped.target_ask == direct.target_ask == target
    assert wrapped.query == direct.query
    assert wrapped.answer["committed"] and direct.answer["committed"]
    assert wrapped.answer["value"] == direct.answer["value"]


def test_quantified_premises_keep_their_fact_keys_and_polarity(project):
    library = "logic/templates/quantified-predications.yaml"
    positive = family(project, library, "some-predication")
    negative = family(project, library, "verbal-no")
    assert positive == {
        "logic/activity-some-past", "logic/activity-some-singular", "logic/some-location",
        "logic/existential-some-are", "logic/existential-some-verbal", "logic/existential-some-intransitive",
    }
    assert negative == {
        "logic/activity-no-past", "logic/activity-no-singular", "logic/universal-no-verbal-plural",
    }
    predicates = {
        "logic/existential-some-are": "{pred.singular}",
        "logic/existential-some-intransitive": "{v}",
        "logic/some-location": "{p}",
        "logic/universal-no-verbal-plural": "{v} {pred}",
    }
    rules = {r.id: r for r in project.registry.rules}
    for rid in positive | negative:
        rule = rules[rid]
        quantifier = rule.match["sentence"][0]
        assert quantifier.at_start and quantifier.lit == ("some" if rid in positive else "no")
        emit, = rule.emits
        assert emit.fact == ("existential" if rid in positive else "quantified")
        assert emit.fields["polarity"] is (rid in positive)
        assert emit.temporal_perspective == ("past" if rid.endswith("-past") else "present")
        unfolded = rid.startswith("logic/activity-") or rid == "logic/some-location"
        assert emit.fields["cls"] == ("{cls}" if unfolded else "{cls.singular}")
        assert emit.fields["pred"] == predicates.get(rid, "{v} {p}")


def test_some_predications_keep_distinct_predicate_boundaries(project):
    rules = {r.id: r for r in project.registry.rules}
    assert rules["logic/some-location"].match["sentence"][-1].span_location == "whole"
    assert rules["logic/existential-some-are"].match["sentence"][-1].span_location == "exclude_whole"
    ending = rules["logic/existential-some-intransitive"].match["sentence"][-1]
    assert ending.lit == "." and ending.consume_skipped
