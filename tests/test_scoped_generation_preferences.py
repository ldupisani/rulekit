"""Invented contrasts for stated quantities, sampled scales and event-local sites."""
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import ValidationError

from rulekit.data.project import load_project
from rulekit.data.registry import CompileError
from rulekit.data.schemas import GenerationQuantity, MatchToken
from rulekit.generation import generate_candidate
from rulekit.kernel.engine import analyze, solve
from rulekit.kernel.model import BatchEvidence, Expenditure, SpecificationEvidence
from rulekit.server.field import field_evidence


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/curated"))


def generate(project, name, seed, **locks):
    result = generate_candidate(project, rule_id="arithmetic/" + name, seed=seed,
                                generation_mode="strict", locked_bindings=locks)
    assert result.target_status == "matched" and result.clean_reading, result.sentence
    assert not result.grammar_deficiencies
    return result


PLAN = ("Mira is making clay for a project. "
        "She knows a machine produces an 8-kilogram box of clay and uses 1 kilogram of water. "
        "She uses the same ratio for the project. "
        "The project has 12 workers and each of them needs a 6-kilogram box of clay. "
        "How many kilograms of water does Mira need?")


@pytest.mark.parametrize("reference,target,amount", [
    ("an 8-kilogram box", "a 6-kilogram box", 9),
    ("two 8-kilogram boxes", "a 6-kilogram box", 4.5),
    ("two 8-kilogram boxes", "3 6-kilogram boxes", 13.5),
    ("two 2-kilogram boxes", "a 6-kilogram box", 18),
    ("an 8-kilogram box", "two 6000-gram boxes", 18),
])
def test_observed_basis_is_separate_from_population_and_adoption(project, reference, target, amount):
    text = PLAN.replace("an 8-kilogram box", reference).replace("a 6-kilogram box", target)
    result = solve(text, project.registry)
    assert result.value == amount, result.answer
    roles = {f.kind: f for f in result.store.by_kind(SpecificationEvidence)}
    source, demand = roles["reference"], roles["target"]
    assert (source.entity, source.actor, source.activity) == ("mira", "machine", "produce")
    assert (source.output_container, source.output_item, source.input_item) == ("box", "clay", "water")
    assert (source.output_count, source.output_number) == (
        (2, "plural") if reference.startswith("two") else (None, "singular"))
    assert (demand.population, demand.population_item, demand.scope) == (12, "worker", "project")
    assert roles["reuse"].entity == "mira"


@pytest.mark.parametrize("before,after", [
    ("an 8-kilogram box", "the 8-kilogram boxes"),
    ("a 6-kilogram box", "the 6-kilogram boxes"),
    ("an 8-kilogram box", "zero 8-kilogram boxes"),
    ("a 6-kilogram box", "2.5 6-kilogram boxes"),
    ("an 8-kilogram box", "two 8-kilogram box"),
    ("She uses the same ratio for the project. ", ""),
    ("same ratio for the project", "same ratio for the job"),
    ("She knows", "Nora knows"),
    ("does Mira need", "does the machine need"),
    ("clay", "playlists"),
    ("1 kilogram of water", "1 kilogram of playlists"),
    ("12 workers", "0 workers"),
    ("a 6-kilogram box of clay", "a 6-kilogram box of metal"),
])
def test_no_unlicensed_basis_actor_or_reuse(project, before, after):
    assert solve(PLAN.replace(before, after), project.registry).answer.kind == "decline"


@pytest.mark.parametrize("output", [
    "a 12-kilogram mug of playlists", "an 8-liter box of cake",
    "a 10-gram plate of fuel", "a 10-gram basket of ethanol",
    "a 10-gram house of clay", "a 10-gram bottle of clay", "a 10-gram sheet of juice",
])
def test_size_and_holder_must_both_fit_the_resource(project, output):
    for text in (f"The worker makes {output} and uses 2 grams of water.",
                 f"{output.capitalize()} requires 2 grams of water.",
                 f"The team has 4 people and each of them wants {output}."):
        assert not list(solve(text, project.registry).store.by_kind(SpecificationEvidence)), text


def test_licensed_size_selects_a_holder_without_stealing_a_modal(project):
    result = solve("An 8-ounce can of soup requires 1 gram of salt.", project.registry)
    fact, = result.store.by_kind(SpecificationEvidence)
    assert (fact.output_container, fact.output_measure, fact.output_value) == ("can", "ounce", 8)
    reading = analyze("Three coins can fit in the jar.", project.registry)
    assert next(u for u in reading.units if u.surface == "can").sense() == "modal"


def test_unusual_process_and_plural_description_remain_readable(project):
    for text, number in [("The worker makes a 100-gram cup of clay and needs 2 grams of water.", "singular"),
                         ("12-quart vessels of oil use 20 litres of milk.", "plural")]:
        fact, = solve(text, project.registry).store.by_kind(SpecificationEvidence)
        assert fact.output_number == number and fact.output_count is None
    bad = "The worker drinks a 10-gram cup of clay and needs 2 grams of sugar."
    assert not list(solve(bad, project.registry).store.by_kind(SpecificationEvidence))
    good = "A 3-pound basket of bread requires 1 pound of flour."
    assert list(solve(good, project.registry).store.by_kind(SpecificationEvidence))


@pytest.mark.parametrize("options", [{}, {"values": []}, {"min": 3, "max": 2}, {"values": [2], "min": 1}])
def test_invalid_quantity_preferences_fail_at_load(options):
    with pytest.raises(ValidationError):
        GenerationQuantity(slot="amount", **options)


@pytest.mark.parametrize("preference,reason", [
    ("generation_quantities: [{slot: amount, values: [10]}]", "no generatable quantity"),
    ("generation_quantities: [{slot: amount, min: 3}]", "no generatable quantity"),
    ("generation_quantities: [{slot: amount, min: 1, when: {later: noun}}]", "earlier slot"),
    ("generation_profiles: [{slots: {missing: noun}}]", "unknown generation profile"),
])
def test_unsatisfiable_sampling_is_an_authoring_error(tmp_path, preference, reason):
    pack = tmp_path / "pack"
    pack.mkdir()
    (tmp_path / "project.yaml").write_text("format: rulekit/project@1\nname: sample\npacks: [./pack]\n")
    (pack / "pack.yaml").write_text("format: rulekit/pack@1\nname: sample\nversion: 0.1.0\n")
    (pack / "numbers.yaml").write_text("format: rulekit/numbers@1\nnumbers: {two: 2}\n")
    (pack / "rules.yaml").write_text(f"""format: rulekit/rules@1
rules:
  - id: sample/amount
    phase: read
    {preference}
    match:
      sentence:
        - {{slot: amount, type: number}}
    emits:
      - {{fact: quantity, entity: sample, measure: sample, value: amount}}
""")
    with pytest.raises(CompileError, match=reason):
        load_project(tmp_path)


def test_size_and_explicit_count_are_an_opt_in():
    with pytest.raises(ValidationError, match="allow_head_count"):
        MatchToken(slot="item", cat="noun", allow_head_count=True)


@pytest.mark.parametrize("rule", ["event-capacity-matching-membership", "event-seating-capacity"])
def test_seating_scale_depends_on_the_furniture(project, rule):
    seen = set()
    for seed in range(12):
        c = generate(project, rule, seed)
        fact, = [f["fields"] for f in c.facts if f["type"] == "BatchEvidence"]
        seen.add(fact["container"])
        rate = fact["per_member"]
        if fact["container"] in {"chair", "seat"}:
            assert rate == 1
        else:
            assert fact["container"] in {"sofa", "bench"}
            assert 2 <= rate <= (5 if fact["container"] == "sofa" else 6)
    assert seen & {"chair", "seat"} and seen & {"sofa", "bench"}


def test_unusual_capacity_is_readable_and_lockable_but_does_not_assert_attendance(project):
    c = generate(project, "event-seating-capacity", 3, units="20 chairs", rate="16 persons")
    assert c.target_bindings["rate"] == "16 persons"
    assert c.target_bindings["units"] == "20 chairs"
    text = "20 chairs with a capacity of 16 people each were arranged for the meeting."
    result = solve(text + " How many members attended the meeting?", project.registry)
    fact, = result.store.by_kind(BatchEvidence)
    assert fact.per_member == 16 and result.answer.kind == "decline"


@pytest.mark.parametrize("suffix", ["", "-singular"])
def test_separate_ratings_for_each_kind_of_fitting(project, suffix):
    for seed in range(5):
        c = generate(project, "per-unit-capacity-from-contained-fittings" + suffix, seed)
        f, = [row["fields"] for row in c.facts if row["type"] == "BatchEvidence"]
        assert 2 <= f["per_member"] <= 4
        for name, rate in [(f["container"], f["value"]), (f["acquisition"], f["subtotal"])]:
            low, high = (1, 3) if name == "bed" else (2, 5)
            assert low <= rate <= high


@pytest.mark.parametrize("name", ["observed-input-output-ratio", "measured-output-input-requirement"])
def test_material_profiles_preserve_process_resources(project, name):
    pairs = {"sugar": {"tea", "coffee", "lemonade"}, "salt": {"dough", "bread", "soup"},
             "fuel": {"copper", "metal"}, "water": {"clay", "corn", "wheat", "rice"}}
    seen = set()
    for seed in range(16):
        c = generate(project, name, seed)
        fact, = [f["fields"] for f in c.facts if f["type"] == "SpecificationEvidence"]
        assert fact["output_item"] in pairs[fact["input_item"]]
        assert fact["output_number"] == "singular" and fact["value"] > 0
        seen.add(fact["input_item"])
    assert seen == pairs.keys()


@pytest.mark.parametrize("name", [
    "observed-input-output-ratio", "measured-output-input-requirement",
    "population-output-demand", "population-output-demand-owned-scope",
    "activity-itemized-account-population", "occasion-itemized-account-population",
])
def test_every_profile_can_succeed_without_retrying_a_different_family(project, name):
    # Keep the real reader and its competitors. Limit just the generator's
    # alternative choices, leaving the shared registry fixture untouched.
    reg = project.registry
    original = next(rule for rule in reg.rules if rule.id == "arithmetic/" + name)
    assert original.generation_profiles
    for profile in original.generation_profiles:
        sampling = original.model_copy(update={"generation_profiles": [profile]})
        rules = tuple(sampling if rule is original else rule for rule in reg.rules)
        single_profile = replace(project, registry=replace(reg, rules=rules))
        # Force the optional phrase, leaving the activity and place free.
        locks = {"prep": "at"} if "site" in profile.slots else {}
        c = generate(single_profile, name, 7, **locks)
        if locks:
            assert reg.word_in_category(c.target_bindings["site"], profile.slots["site"])
        else:
            f, = [row["fields"] for row in c.facts if row["type"] == "SpecificationEvidence"]
            assert reg.word_in_category(f["output_item"], profile.slots["output_item"])
            assert reg.word_in_category(f["output_container"], profile.slots["output"])
            assert reg.word_in_category(f["output_measure"], profile.qualifiers["output"])
            if "input_item" in profile.slots:
                assert reg.word_in_category(f["input_item"], profile.slots["input_item"])


COSTS = (" 4 books that cost $2 each; and 2 pencils that cost $4 each. "
         "They share the cost equally. How much does each friend pay?")


@pytest.mark.parametrize("activity,order,verb,site", [
    ("work at the office", "buy", "work", "office"),
    ("shop at the store", "buy", "shop", "store"),
    ("shopped at a studio", "bought", "shop", "studio"),
    ("take a tour at the museum", "buy", "take", "museum"),
    ("have lunch at the cafe", "buy", "have", "cafe"),
    ("shop", "buy", "shop", ""),
])
def test_only_the_introductory_activity_has_a_site(project, activity, order, verb, site):
    text = f"Four friends {activity} and {order} the following:" + COSTS
    result = solve(text, project.registry)
    assert result.value == 4 and not result.deficiencies()
    group, = [f for f in result.store.by_kind(BatchEvidence) if f.kind == "bill-population"]
    assert (group.entity, group.value, group.verb, group.site) == ("friend", 4, verb, site)
    assert group.provenance.attribution.actor.head == "friend"
    quotes = list(result.store.by_kind(Expenditure))
    assert len(quotes) == 2
    for f in quotes:
        assert not (f.provenance.attribution and f.provenance.attribution.site)
        assert not (f.provenance.scope and f.provenance.scope.site)
    loci = field_evidence(result)["loci"]
    if site:
        loc, = loci
        assert (loc["subject"], loc["relation"], loc["object"]) == ("friend", verb + " at", site)
        assert loc["event"] and loc["position"] == group.provenance.attribution.position
    else:
        assert not loci


def test_named_party_and_occasion_remain_together(project):
    result = solve("Mira and Nora had dinner at the cafe.", project.registry)
    loc, = field_evidence(result)["loci"]
    assert (loc["participants"], loc["occasion"], loc["object"]) == (["mira", "nora"], "dinner", "cafe")


def test_unlicensed_purchase_site_and_empty_party(project):
    opening = "Four friends work at the office and buy the following:"
    assert solve(opening.replace("Four", "0") + COSTS, project.registry).value is None
    text = (opening + COSTS.split(" They")[0] + " Where did the friends buy the books?")
    assert solve(text, project.registry).answer.kind == "decline"


@pytest.mark.parametrize("rule", ["activity-itemized-account-population", "occasion-itemized-account-population"])
def test_generated_activity_sites_and_tenses_remain_local(project, rule):
    reg = project.registry
    assert reg.word_in_category("shopped", "past_tense_clause_verb")
    observed = set()
    for seed in range(12):
        c = generate(project, rule, seed)
        target = c.target_bindings
        verb = target.get("activity", target.get("act"))
        assert reg.word_in_category(verb, "past_tense_clause_verb") == reg.word_in_category(
            target["order"], "past_tense_clause_verb")
        assert int(target["group"].split()[0]) > 0
        observed.add("site" in target)
        if "site" in target:
            profiles = next(r.generation_profiles for r in reg.rules if r.id == c.target_rule)
            assert any(all(reg.word_in_category(target[slot], cat) for slot, cat in profile.slots.items()
                           if slot != "group") for profile in profiles), c.sentence
    assert observed == {False, True}


def test_explicit_activity_locks_preserve_an_unusual_setting(project):
    c = generate(project, "activity-itemized-account-population", 5,
                 activity="shopped", site="the studio")
    assert "shopped at the studio" in c.sentence
    assert project.registry.word_in_category(c.target_bindings["order"], "past_tense_clause_verb")
