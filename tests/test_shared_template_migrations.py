"""Shared grammar preserves public identities, variant-specific gates and evidence."""

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario
from rulekit.kernel.engine import solve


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
        "ask/how-many-mass-units-does-entity-weigh",
    }
    asks = {a.id: a for a in project.registry.asks}
    for rid in targets - {"ask/how-many-mass-units-does-entity-weigh"}:
        assert asks[rid].resolves["evidence_temporal_perspective"] == "{aux.surface}"
    assert "evidence_temporal_perspective" not in asks["ask/how-many-mass-units-does-entity-weigh"].resolves
    assert asks["ask/how-many-power-units-does-entity-use"].satisfies == {"verb": ["subject", "dobj"]}
    assert asks["ask/how-many-duration-units-did-structure-endure"].satisfies == {"verb": ["subject"]}
    storage = asks["ask/how-many-measure-units-does-entity-verb"].alternate_forms["storage"]
    assert storage.question[2].cat == "data_storage_unit"
    assert storage.satisfies == {"verb": ["subject", "dobj"]}


@pytest.mark.parametrize("target", [
    "ask/how-many-mass-units-does-entity-weigh",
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


@pytest.mark.parametrize("template, multiplier, fraction, standard", [
    ("age-ratio", "times-as-old-as", "fraction-as-old-as", "{std}"),
    ("possessive-age-ratio", "times-as-old-as-possessive-standard", "fraction-of-possessive-age", "{std.owner}"),
])
def test_plain_age_ratios_keep_their_own_standard_and_fraction_boundary(
    project, template, multiplier, fraction, standard,
):
    targets = family(project, "arithmetic/templates/age-ratios.yaml", template)
    assert targets == {"arithmetic/" + multiplier, "arithmetic/" + fraction}
    rules = {r.id: r for r in project.registry.rules}
    times, part = (rules["arithmetic/" + name] for name in (multiplier, fraction))
    assert times.emits == part.emits
    assert part.emits[0].fields["standard"] == standard
    assert part.emits[0].temporal_perspective == "{verb.surface}"
    assert part.consumes == ["k"] and not times.consumes
    assert part.match["sentence"][-1].lit == "." and times.match["sentence"][-1].slot == "std"
    assert part.where[-1].absent == {"cat": "temporal_marker"}


def test_age_difference_preserves_direction_for_both_unit_positions(project):
    targets = family(project, "arithmetic/templates/age-ratios.yaml", "directed-age-difference")
    assert targets == {"ask/stated-age-offset", "ask/directed-age-difference-in-unit"}
    premise = "Nora is 4 years older than Mira. "
    for question in ("How many years older is Nora than Mira?", "How much older in years is Nora than Mira?"):
        assert solve(premise + question, project.registry).answer.value == 4


def test_forward_rate_spans_share_evidence_but_keep_single_unit_duration(project):
    targets = family(project, "arithmetic/templates/rate-spans.yaml", "forward-rate-span")
    assert targets == {
        "ask/how-many-rate-span", "ask/how-many-rate-span-modal", "ask/how-many-output-rate-span-one",
    }
    asks = {a.id: a for a in project.registry.asks}
    ordinary = asks["ask/how-many-rate-span"].resolves
    assert ordinary == asks["ask/how-many-rate-span-modal"].resolves
    assert ordinary["span_value"] == "{span.value}"
    assert asks["ask/how-many-output-rate-span-one"].resolves == {**ordinary, "span_value": "1"}
    for span in ("a year", "in a year"):
        text = f"Dena writes a 25-page book every week. How many pages does she write {span}?"
        assert solve(text, project.registry).answer.value == 1300


def test_finite_measurement_preserves_subject_binding_and_tense(project):
    targets = family(project, "arithmetic/templates/measured-properties.yaml", "finite-measurement")
    assert targets == {
        "arithmetic/stated-data-storage-capacity", "arithmetic/finite-event-duration",
        "arithmetic/finite-motion-duration", "arithmetic/finite-structure-duration",
        "arithmetic/stated-power-consumption",
    }
    rules = {r.id: r for r in project.registry.rules}
    for rid in targets:
        rule = rules[rid]
        action = rule.match["sentence"][1]
        amount = next(token for token in rule.match["sentence"] if token.slot == "amount")
        assert action.finite_form and amount.counted and amount.value_positive
        assert rule.emits[0].temporal_perspective == "{" + action.slot + ".surface}"
        assert rule.emits[0].fields["value"] == "amount"
    assert rules["arithmetic/finite-event-duration"].bindings["act"]["dobj"] == "amount"
    assert rules["arithmetic/finite-motion-duration"].bindings == {"act": {"subject": "who"}}
    assert rules["arithmetic/stated-power-consumption"].satisfies == {"verb": ["subject", "dobj"]}


def test_capacity_preserves_scope_time_and_question_local_count(project):
    library = "arithmetic/templates/capacity.yaml"
    rules = {r.id: r for r in project.registry.rules}
    premises = family(project, library, "stated-capacity")
    assert len(premises) == 4
    for rid in premises:
        rule = rules[rid]
        emit, = rule.emits
        assert emit.fields["kind"] == "container-capacity"
        assert emit.fields["marker"] == ("distributive" if "distributive" in rid else "definite")
        assert emit.temporal_perspective == ("{verb.surface}" if "venue" in rid else None)
        assert bool(rule.satisfies) == ("distributive" in rid)
    targets = family(project, library, "capacity-question")
    assert len(targets) == 4
    for ask in project.registry.asks:
        if ask.id in targets:
            assert ("per_container" in ask.resolves) == (ask.id == "ask/how-many-each-container-can-hold")
            assert ("verb" in ask.resolves) == ("venue" in ask.id)
            assert ("requested_count" in ask.resolves) == bool(ask.local_evidence) == ("counted" in ask.id)


@pytest.mark.parametrize("text, expected", [
    ("Each room houses 4 guests. How many guests can 5 rooms house?", 20),
    ("Each box can hold 6 apples. How many apples can each box hold?", 6),
])
def test_capacity_uses_the_requested_number_of_holders(project, text, expected):
    assert solve(text, project.registry).answer.value == expected


def test_all_copular_preserves_location_boundary_and_class_keys(project):
    targets = family(project, "logic/templates/quantified-predications.yaml", "universal-all-copular")
    assert targets == {"logic/all-location", "logic/universal-copular-all-are", "logic/universal-copular-all-is"}
    rules = {r.id: r for r in project.registry.rules}
    location = rules["logic/all-location"]
    plural = rules["logic/universal-copular-all-are"]
    mass = rules["logic/universal-copular-all-is"]
    assert location.match["sentence"][-1].span_location == "whole"
    assert plural.match["sentence"][-1].span_location == "exclude_whole"
    assert location.emits[0].temporal_perspective == "present"
    assert plural.emits[0].temporal_perspective is None
    assert plural.emits[0].fields["pred"] == "{pred.singular}"
    assert mass.emits[0].fields["pred"] == "{pred}"
    text = "All teachers are in Oslo. Mira is a teacher. Is it true that Mira is in Oslo?"
    assert solve(text, project.registry).answer.value == "yes"


def test_progressive_wrappers_keep_bare_plural_eligibility_and_forms(project):
    targets = family(project, "logic/templates/truth-wrapper.yaml", "impersonal-existential-progressive-ask")
    assert targets == {
        "ask/logic-indefinite-progressive", "ask/logic-bare-progressive", "ask/logic-bare-past-progressive",
    }
    for ask in project.registry.asks:
        if ask.id not in targets:
            continue
        assert ask.resolves["aspect"] == "progressive"
        assert ask.resolves["evidence_temporal_perspective"] == ("past" if "past" in ask.id else "present")
        if "bare" in ask.id:
            assert set(ask.alternate_forms) == {"direct", "explicit"}
            assert ask.where[0].bound_requires_category.cat == "individual_event_verb"
            assert all(form.where == ask.where for form in ask.question_forms())
        else:
            assert not ask.alternate_forms and not ask.where


def test_elided_comparisons_only_infer_the_missing_operand(project):
    library = "arithmetic/templates/elided-comparisons.yaml"
    measures = family(project, library, "elided-measure-comparison")
    standards = family(project, library, "elided-standard-comparison")
    assert len(measures) == 5 and len(standards) == 4
    rules = {r.id: r for r in project.registry.rules}
    for rid in measures | standards:
        rule = rules[rid]
        fields = rule.emits[0].fields
        if rid in measures:
            assert fields["measure"] is None and fields["standard"] == "{std}"
        else:
            assert fields["measure"] == "{item}" and fields["standard"] == "$elided:standard$"
            assert any(g.unbound == ["std_seen"] for g in rule.where)
        assert ("subject_label" in fields) == ("-many-" in rid)
        if "/fraction-" in rid:
            assert fields["factor"] == "f" and rule.consumes == ["f"]
    affine = rules["arithmetic/affine-times-as-much-elided"]
    assert affine.emits[0].fields["offset"] == "n * sign(dir)"
    assert affine.consumes == ["n"] and affine.satisfies == {"n": ["quantifies"]}


@pytest.mark.parametrize("claim, expected", [
    ("Ruth has twice as many as Oscar.", 20),
    ("Ruth has half as many marbles.", 5),
    ("Mira has 8 marbles. Ruth has twice as many marbles.", None),
])
def test_elided_count_declines_ambiguous_standard(project, claim, expected):
    text = f"Oscar has 10 marbles. {claim} How many marbles does Ruth have?"
    answer = solve(text, project.registry).answer
    assert answer.value == expected
    assert answer.committed == (expected is not None)


def test_shared_variants_keep_editable_token_and_guard_locations(project):
    templates = {
        "age-ratio", "possessive-age-ratio", "directed-age-difference", "forward-rate-span",
        "finite-measurement", "stated-capacity", "capacity-question", "universal-all-copular",
        "impersonal-existential-progressive-ask", "elided-measure-comparison", "elided-standard-comparison",
    }
    index = project.source_index
    sources = {}
    for rule in (*project.registry.rules, *project.registry.asks):
        template = index.rule_templates.get(rule.id)
        if not template or template.label not in templates:
            continue
        assert template.path.parent.name == "templates"
        sequence = "question" if rule.id in index.asks else "sentence"
        for entries, refs in ((rule.match[sequence], index.rule_tokens), (rule.where, index.rule_where)):
            for number in range(len(entries)):
                source = refs[rule.id, number]
                if source.path not in sources:
                    sources[source.path] = source.path.read_text().splitlines()
                line = sources[source.path][source.line - 1]
                assert source.line > 1 and "parameter:" not in line, (rule.id, line)


def test_payment_observation_separates_day_subtotal_and_credit(project):
    ids = family(project, "arithmetic/templates/payments.yaml", "payment-observation")
    asks = {a.id: a for a in project.registry.asks}
    assert len(ids) == 6 and "ask/credit-used" not in ids
    for action in ("payment", "repayment"):
        subtotal = asks[f"ask/total-{action}s"]
        assert subtotal.id in ids and subtotal.resolves["role"] == "subtotal"
        assert "day" not in subtotal.resolves and "unit" not in subtotal.resolves
        for suffix, unit in (("", ""), ("-unit", "{unit}")):
            dated = asks[f"ask/stated-dated-{action}{suffix}"]
            assert dated.id in ids and dated.resolves["unit"] == unit
            assert dated.resolves["day"] == "{day}" and dated.resolves["role"] == "payment"
            for ask in (subtotal, dated):
                assert next(t.cat for t in ask.match["question"] if t.slot == "action") == action + "_verb"


def test_named_verdict_keeps_progressive_time_and_passive_complements(project):
    library = "logic/templates/truth-wrapper.yaml"
    ids = family(project, library, "named-verdict")
    assert len(ids) == 6
    asks = {a.id: a for a in project.registry.asks}
    for form, time, polarity in (("progressive", "present", "true"),
                                 ("progressive-negative", "present", "false"),
                                 ("past-progressive", "past", "true")):
        ask = asks[f"ask/logic-activity-{form}"]
        assert ask.id in ids
        assert ask.resolves == dict(consumer="logic-verdict", entity="{subj}", pred="{v} {p}",
                                   aspect="progressive", evidence_temporal_perspective=time, polarity=polarity)
        assert ask.generation.evidence_plans
    for suffix in ("", "-not", "-reduced-passive"):
        ask = asks["ask/logic-embedded-copular" + suffix]
        assert ask.id in ids and "aspect" not in ask.resolves
        assert ask.resolves["evidence_temporal_perspective"] == "{copula.surface}"
    assert ask.resolves["pred"] == "{cls.surface} {v} {rest}"


def test_named_verdict_does_not_accept_an_unrelated_verbal_head(project):
    from rulekit.data.rule_templates import match_rule_against_template

    pack = next(p for p in project.packs if p.name == "logic")
    template = pack.templates[(pack.root / "templates/truth-wrapper.yaml").resolve()].templates["named-verdict"]
    denial = next(a for doc in pack.rules for a in doc.asks if a.id == "ask/logic-activity-past-denial")
    assert match_rule_against_template(denial, template) is None


def test_nested_share_projects_the_same_conditional_evidence(project):
    assert family(project, "arithmetic/templates/population-shares.yaml", "nested-attribute-share") == {
        "ask/conditional-attribute-percentage", "ask/stated-nested-share",
    }
    premise = "One third of apricots were oversized, and one fifth of oversized apricots were yellow. "
    for form, value in (("percentage of the", 20), ("fraction of", .2)):
        question = f"What {form} oversized apricots were yellow?"
        assert solve(premise + question, project.registry).answer.value == value


def test_postfix_comparison_consumes_the_difference_and_requires_a_standard(project):
    ids = family(project, "arithmetic/templates/comparisons.yaml", "postfix-comparison")
    assert ids == {"arithmetic/" + ident for ident in (
        "anchored-relation-postfix", "anchored-relation-postfix-age",
        "anchored-relation-postfix-dimension", "motion-distance-comparative",
    )}
    rules = {r.id: r for r in project.registry.rules}
    for rid in ids:
        rule = rules[rid]
        assert rule.consumes == ["item"]
        assert rule.match["sentence"][-1].slot == "std"
        assert rule.emits[0].fields["offset"] == "item * sign(dir)"
        assert rule.emits[0].fields["standard"] == "{std}"
    distance = rules["arithmetic/motion-distance-comparative"]
    assert distance.match["sentence"][2].value_positive and distance.disambiguates == ["dir"]
    assert rules["arithmetic/dangling-motion-distance-comparative"].emits == []


def test_anaphoric_comparison_keeps_price_and_motion_distinct(project):
    ids = family(project, "arithmetic/templates/comparisons.yaml", "anaphoric-comparison")
    rules = {r.id: r for r in project.registry.rules if r.id in ids}
    assert len(rules) == 3
    for rid, rule in rules.items():
        kind = "price" if "price" in rid else "quantity"
        assert rule.emits[0].fields["standard"] == f"$anaphor:{kind}$"
        assert rule.match["sentence"][3].role == "demonstrative_or_definite"
        assert rule.match["sentence"][4].cat == kind + "_anaphor"
        if rid.endswith("motion-distance"):
            assert rule.emits[0].fields["anaphor_measure_category"] == "length_measure"
            assert rule.where[-1].unbound == ["direct_std_seen"]
        else:
            assert "anaphor_measure_category" not in rule.emits[0].fields


@pytest.mark.parametrize("question,expected", [
    ("What percentage of her students received a grade of C and above?", 75),
    ("How many of her students received a grade of C and above?", 30),
    ("How many of her students received a grade above C?", None),
    ("What percentage of her students received a grade of B and above?", None),
])
def test_population_threshold_declines_unsupported_boundaries(project, question, expected):
    ids = family(project, "arithmetic/templates/population-shares.yaml", "population-threshold")
    assert len(ids) == 5
    for ask in project.registry.asks:
        if ask.id in ids:
            assert ("boundary_value" in ask.resolves) == ask.id.endswith("-numeric")
            assert ("boundary_label" in ask.resolves) != ask.id.endswith("-numeric")
            assert ask.resolves["inclusive"] == ("false" if "strict" in ask.id else "true")
    premise = "Nora has 40 students. 25% of her students received a grade below C. "
    answer = solve(premise + question, project.registry).answer
    assert answer.committed == (expected is not None)
    assert answer.value == expected


def test_recurring_activities_bind_the_calendar_and_keep_quantifier_scope(project):
    ids = family(project, "logic/templates/quantified-predications.yaml", "recurring-activity")
    assert len(ids) == 8
    rules = {r.id: r for r in project.registry.rules}
    for subject in ("activity-every", "activity-all", "activity-no", "bare"):
        for time, category, recurrence in (("recurring", "practice_period", "every {period}"),
                                            ("weekday", "named_weekday", "on {period}")):
            rid = f"logic/{subject}-{time}"
            assert rid in ids
            rule = rules[rid]
            assert rule.match["sentence"][-2].cat == category
            emit, = rule.emits
            assert emit.fact == "quantified" and emit.temporal_perspective == "present"
            assert emit.fields["recurrence"] == recurrence
            assert emit.fields["polarity"] == (subject != "activity-no")
            assert emit.bare_class == ("practice" if subject == "bare" else None)
            assert emit.fields["cls"] == ("{cls.singular}" if subject in ("activity-all", "activity-no") else "{cls}")
