"""Context-dependent readers remain honest, reviewable generation targets."""

from pathlib import Path

import pytest

from rulekit.validation import inventory

from rulekit.data.project import load_project
from rulekit.generation import (
    ReviewRecord,
    generate_candidate,
    retest_candidate,
)
from rulekit.server.api import ServerState, build_router


ROOT = Path(__file__).resolve().parents[1]
CURATED = ROOT / "projects" / "curated"
CONTEXTUAL_RULES = {
    "arithmetic/sequential-percent-remainder-partition-anaphoric",
    "arithmetic/sequential-percent-remainder-partition-initial-share",
    "arithmetic/sequential-percent-remainder-partition-remaining-share",
    "arithmetic/sequential-percent-remainder-partition-prefix",
    "arithmetic/sequential-percent-remainder-partition-completion",
}
SAFETY_RULES = {
    "arithmetic/capacity-progress-anaphoric-multiplier-safety",
    "arithmetic/dangling-comparative-safety",
    "arithmetic/dangling-motion-distance-comparative",
    "arithmetic/partition-membership-of-mass-measure-safety",
    "arithmetic/realized-progress-anaphoric-multiplier-safety",
    "arithmetic/realized-progress-deictic-anaphoric-multiplier-safety",
    "arithmetic/ratio-split-of-to-possession-safety",
    "logic-arithmetic/universal-all-have-incompatible-item-safety",
    "logic-arithmetic/universal-all-have-quantity-pp-incompatible-item-safety",
}


@pytest.fixture(scope="module")
def project():
    return load_project(CURATED)


@pytest.mark.parametrize("seed", [0, 1, 3, 4])
def test_implicit_amount_generates_its_own_comparison_standard(project, seed):
    candidate = generate_candidate(
        project, rule_id="arithmetic/anaphoric-multiplier-standard-as-much",
        seed=seed, generation_mode="strict",
    )
    assert candidate.target_status == "matched" and candidate.clean_reading
    assert len(candidate.context_before) == 1
    assert not candidate.collisions and not candidate.deficiencies
    earlier, derived = [f["fields"] for f in candidate.facts if f["type"] == "Quantity"]
    relation, = [f["fields"] for f in candidate.facts if f["type"] == "Relation"]
    assert derived["entity"] == relation["subject"] != earlier["entity"]
    assert derived["verb"] == relation["verb"] == earlier["verb"]
    assert derived["measure"] == earlier["measure"]
    assert derived["value"] == relation["factor"] * earlier["value"]


def test_reported_partition_generates_an_observer_for_the_same_population(project):
    candidate = generate_candidate(
        project, rule_id="arithmetic/reported-visibility-partition", seed=13,
        generation_mode="strict", locked_bindings={"report": "verified"},
    )
    assert candidate.target_status == "matched"
    assert candidate.clean_reading and not candidate.deficiencies
    assert len(candidate.context_before) == 1
    evidence = [f["fields"] for f in candidate.facts if f["type"] == "BatchEvidence"]
    assert [f["kind"] for f in evidence] == ["census-context", "visibility-partition"]
    context, partition = evidence
    assert context["entity"] == partition["entity"]
    assert context["measure"] == partition["measure"]


def test_curated_premise_generation_inventory(curated_availability) -> None:
    rows = curated_availability.values()
    inventory.check("curated-supported", {item.id for item in rows if item.supported})
    blocked = {item.id for item in rows if not item.supported}
    assert all(not item.blockers or item.id in blocked for item in rows)
    assert blocked == SAFETY_RULES | {
        "arithmetic/with-inventory-bare",
        "arithmetic/with-inventory-located",
        "arithmetic/before-named-encounter",
        "arithmetic/before-named-encounter-with-role",
        "arithmetic/budget-purpose-remainder",
        "arithmetic/purchase-site",
        "arithmetic/relative-purchase-target",
        "arithmetic/coordinated-relative-price-item",
        "arithmetic/coordinated-relative-price-item-total",
        "arithmetic/itemized-participial-price-serving-single",
        "arithmetic/itemized-participial-price-serving-unit",
        "arithmetic/itemized-participial-price-serving-total",
        "arithmetic/itemized-marked-price-serving-single",
        "arithmetic/itemized-marked-price-serving-unit",
        "arithmetic/itemized-marked-price-serving-total",
        "arithmetic/itemized-sale-offer-price-serving-single",
        "arithmetic/itemized-sale-offer-price-serving-unit",
        "arithmetic/itemized-sale-offer-price-serving-total",
        "arithmetic/itemized-participial-price-item-unit",
        "arithmetic/itemized-participial-price-item-total",
        "arithmetic/itemized-marked-price-item-unit",
        "arithmetic/itemized-marked-price-item-total",
        "arithmetic/itemized-sale-offer-price-item-unit",
        "arithmetic/itemized-sale-offer-price-item-total",
        "arithmetic/itemized-relative-price-serving-single",
        "arithmetic/itemized-relative-price-serving-unit",
        "arithmetic/itemized-relative-price-serving-total",
        "arithmetic/itemized-relative-price-item-unit",
        "arithmetic/itemized-relative-price-item-total",
        "arithmetic/account-coordinated-payment",
        "arithmetic/account-coordinated-payment-amount",
        "arithmetic/account-coordinated-repayment",
        "arithmetic/account-coordinated-repayment-amount",
        "arithmetic/account-relative-full-settlement",
        "arithmetic/fractional-resource-elided-use-continuation",
        "arithmetic/fractional-resource-named-use-continuation",
        "arithmetic/fractional-resource-remainder-use-continuation",
        "arithmetic/fractional-resource-residual-use-continuation",
        "arithmetic/fractional-resource-use-continuation",
        "arithmetic/group-total-trailing",
        "arithmetic/nested-content-generic-remainder",
        "arithmetic/indexed-completion-amount-label",
        "arithmetic/material-container-service-capacity",
        "arithmetic/measured-content-resulting-total-gapped",
        "arithmetic/population-average-rate-rest",
        "arithmetic/population-rate-attribution",
        "arithmetic/relative-priced-item-continuation",
        "arithmetic/relative-priced-pair-continuation",
        "arithmetic/fronted-resource-budget",
        "arithmetic/resource-budget-opening",
        "arithmetic/single-work-activity",
        "arithmetic/two-part-personal-name",
    }


def test_contextual_generation_declares_its_required_evidence(project, curated_availability) -> None:
    assert all(
        curated_availability[rule_id].generation == "contextual"
        and curated_availability[rule_id].supported
        for rule_id in CONTEXTUAL_RULES
    )
    declared = {
        rule.id: rule.generation_context
        for rule in project.registry.rules
        if rule.id in CONTEXTUAL_RULES
    }
    assert all(context is not None for context in declared.values())
    assert all(
        context.required_fact_counts == {"partition_quantity": 3}
        for context in declared.values()
        if context is not None
    )
    assert curated_availability[
        "arithmetic/affine-frame-relation-as-standard"
    ].supported


@pytest.mark.parametrize("rule_id", sorted(CONTEXTUAL_RULES))
def test_contextual_target_round_trips_inside_complete_discourse(
    rule_id: str, project
) -> None:
    candidate = generate_candidate(project, rule_id=rule_id, seed=8701)

    assert candidate.target_status == "matched"
    assert candidate.context_before or candidate.context_after
    assert candidate.target_sentence_index == len(candidate.context_before)
    assert candidate.to_json()["text"] == " ".join(
        (*candidate.context_before, candidate.sentence, *candidate.context_after)
    )
    assert "the the rest" not in candidate.to_json()["text"].casefold()
    assert "enrolling" not in candidate.sentence.casefold()
    assert any(fact["type"] == "PartitionQuantity" for fact in candidate.facts)


def test_contextual_retest_preserves_the_pinned_discourse(project) -> None:
    before = generate_candidate(
        project,
        rule_id=(
            "arithmetic/sequential-percent-remainder-partition-remaining-share"
        ),
        seed=8702,
    )
    after = retest_candidate(
        project,
        rule_id=before.target_rule or "",
        sentence=before.sentence,
        seed=before.seed,
        requested_bindings=before.requested_bindings,
        attempts=before.attempts,
        context_before=before.context_before,
        context_after=before.context_after,
    )

    assert after.target_status == "matched"
    assert after.to_json()["text"] == before.to_json()["text"]
    assert after.id == before.id


def test_generation_api_separates_safety_consumers_from_targets(curated_availability) -> None:
    router = build_router(ServerState(CURATED))
    endpoint = next(
        route.endpoint
        for route in router.routes
        if route.path == "/api/generation/rules" and "GET" in route.methods
    )

    payload = endpoint()

    assert payload["supported"] == sum(rule.supported for rule in curated_availability.values())
    assert payload["total"] == len(curated_availability) - len(SAFETY_RULES)
    assert payload["safety_total"] == len(SAFETY_RULES)
    assert {rule["id"] for rule in payload["safety_rules"]} == SAFETY_RULES
    assert not ({rule["id"] for rule in payload["rules"]} & SAFETY_RULES)


@pytest.mark.parametrize("rule_id", sorted(SAFETY_RULES))
def test_negative_boundary_mode_round_trips_safety_without_facts(
    rule_id: str, project
) -> None:
    candidate = generate_candidate(
        project,
        rule_id=rule_id,
        seed=8801,
        generation_mode="safety_boundary",
    )

    assert candidate.target_status == "matched"
    assert candidate.facts == ()
    assert rule_id in candidate.to_json()["safety_rule_ids"]
    assert candidate.to_json()["actual_rule_ids"] == []


def test_review_record_can_preserve_contextual_evidence(project) -> None:
    candidate = generate_candidate(
        project,
        rule_id="arithmetic/sequential-percent-remainder-partition-prefix",
        seed=8703,
    )
    review = ReviewRecord(
        candidate_id=candidate.id,
        sentence=candidate.sentence,
        context_before=list(candidate.context_before),
        context_after=list(candidate.context_after),
        target_rule=candidate.target_rule,
        seed=candidate.seed,
        registry_fingerprint=candidate.registry_fingerprint,
        verdict="valid",
        requested_bindings=candidate.requested_bindings,
    )

    assert review.context_before == list(candidate.context_before)
    assert review.context_after == list(candidate.context_after)


def test_designer_highlights_context_and_reads_the_complete_text() -> None:
    javascript = (ROOT / "src/rulekit/server/static/app.js").read_text()

    assert 'rule.generation === "contextual"' in javascript
    assert '"generation-target-sentence contextual"' in javascript
    assert "state.candidate.text || state.candidate.sentence" in javascript
    assert "safety consumers available as negative boundaries" in javascript
    assert 'mode === "safety_boundary"' in javascript


@pytest.mark.parametrize("suffix", [
    "initial-share", "remaining-share", "prefix", "completion", "anaphoric",
])
@pytest.mark.parametrize("seed", [2, 141020272])
def test_generated_remainder_shares_fit_their_supporting_population(project, suffix, seed):
    candidate = generate_candidate(
        project, rule_id=f"arithmetic/sequential-percent-remainder-partition-{suffix}",
        seed=seed, generation_mode="strict",
    )
    assert candidate.target_status == "matched" and candidate.clean_reading
    parts = [f["fields"]["value"] for f in candidate.facts if f["type"] == "PartitionQuantity"]
    assert len(parts) == 3 and all(v > 0 and float(v).is_integer() for v in parts)
    total, = [f["fields"]["value"] for f in candidate.facts if f["type"] == "Quantity"]
    assert sum(parts) == total


@pytest.mark.parametrize("suffix", ["", "-singular"])
def test_generated_capacity_interjections_are_paired(project, suffix):
    candidate = generate_candidate(
        project, rule_id=f"arithmetic/per-unit-capacity-from-contained-fittings{suffix}",
        seed=181820306, generation_mode="strict",
    )
    assert candidate.target_status == "matched" and candidate.clean_reading
    assert candidate.sentence.count(", which") == 2
    assert "each, and" in candidate.sentence
    capacities, = [f["fields"] for f in candidate.facts if f["type"] == "BatchEvidence"]
    assert capacities["value"] > 0 and capacities["subtotal"] > 0


def test_repeated_review_targets_pin_only_the_surviving_occurrence(project):
    rule = "arithmetic/budget-purpose-fraction-continuation"

    def review(text, units=()):
        return retest_candidate(
            project, rule_id=rule, sentence=text, seed=1, origin="reading",
            target_units=units, context_before=("Iris has a budget of $600.",),
        )

    single = review("Iris spends 20% on food, 10% on rent, and the rest on books.")
    assert single.target_status == "matched"
    assert single.target_bindings["purpose"] == "rent"
    multiple = "Iris spends 20% on food, 10% on rent, 5% on books."
    ambiguous = review(multiple)
    assert ambiguous.target_status == "ambiguous"
    assert not ambiguous.target_bindings
    pinned = review(multiple, single.target_units)
    assert pinned.target_status == "matched"
    assert pinned.target_bindings == single.target_bindings
    assert review(multiple, (999,)).target_status == "absent"

    from rulekit.generation.workbench import build_review_record_from_candidate
    from rulekit.generation.reviews import replay_premise_review

    with pytest.raises(ValueError, match="specific premise occurrence"):
        build_review_record_from_candidate(ambiguous.to_json(), verdict="valid")
    record = build_review_record_from_candidate(pinned.to_json(), verdict="valid")
    assert record.premise_evidence.target_units == list(single.target_units)
    assert replay_premise_review(project, record.model_dump())["status"] != "regressed"


@pytest.mark.parametrize("seed", [0, 1, 7])
def test_generated_indices_are_separate_from_the_stated_quantity(project, seed):
    partial = generate_candidate(project, rule_id="arithmetic/partial-indexed-section-unmarked", seed=seed)
    fields = partial.facts[0]["fields"]
    assert float(fields["marker"]) == int(partial.target_bindings["ordinal"][:-2])
    assert fields["value"] == int(partial.target_bindings["extent"].split()[0])
    assert fields["measure"] == "page"

    graded = generate_candidate(project, rule_id="arithmetic/threshold-share", seed=seed)
    fields = graded.facts[0]["fields"]
    assert fields["boundary_label"] == graded.target_bindings["label"]
    assert fields["operator"] == graded.target_bindings["bound"]
    assert fields["scope"] == graded.target_bindings["cohort"].replace(" ", ":")
    assert fields["value"] == int(graded.target_bindings["share"][:-1]) / 100
    missing = graded.sentence.replace("a grade ", "")
    assert retest_candidate(project, rule_id=graded.target_rule, sentence=missing,
                            seed=seed).target_status == "absent"


def test_generation_reuses_the_same_ordered_participants(project):
    for seed in (0, 1, 7):
        result = generate_candidate(project, rule_id="arithmetic/named-portion-consumption", seed=seed)
        people = result.target_bindings["people"]
        assert result.context_before[0].startswith(people + " ")
        source, share = [fact["fields"] for fact in result.facts if fact["fields"].get("members")]
        assert source["members"] == share["members"]
        assert len(set(source["members"])) == 2


def test_generated_shared_measures_keep_equal_values_at_distinct_positions(project):
    from rulekit.generation import GenerationError

    rule = "arithmetic/counted-companions-measurements"
    result = generate_candidate(project, rule_id=rule, seed=0,
                                locked_bindings={"observations": "7, 7 and 11 years"})
    ages = [f["fields"] for f in result.facts if f["fields"].get("kind") == "group-member-measurement"]
    assert [a["value"] for a in ages] == [7, 7, 11]
    assert len({a["position"] for a in ages}) == 3
    assert all((a["entity"], a["measure"]) == ("child", "year") for a in ages)
    assert result.target_bindings["members"] == "three children"
    with pytest.raises(GenerationError):
        generate_candidate(project, rule_id=rule, seed=0, max_attempts=2,
                           locked_bindings={"members": "two children"})


def test_continuation_requires_its_own_governing_event(project):
    rule = "arithmetic/budget-purpose-fraction-continuation"
    result = generate_candidate(project, rule_id=rule, seed=0)
    facts = [f for f in result.facts if f["source"] == rule]
    assert len(facts) == 1 and facts[0]["sentence"] == result.target_sentence_index
    assert facts[0]["fields"]["measure"] == result.target_bindings["purpose"]
    for altered in (result.sentence.split(", ")[1], "Mira reads 7 pages, " + result.sentence.split(", ")[1]):
        assert retest_candidate(
            project, rule_id=rule, sentence=altered, seed=0, requested_bindings=result.requested_bindings,
            context_before=result.context_before,
        ).target_status == "absent"


@pytest.mark.parametrize("kind,bad", [("ordinal", "2th"), ("ordinal", "0th"), ("scale_label", "bb")])
def test_invalid_index_fixtures_are_rejected(tmp_path, kind, bad):
    from rulekit.generation import GenerationError
    from rulekit.generation.fillers import _load_fixtures

    (tmp_path / "generation.yaml").write_text(
        f"format: rulekit/generation@1\nnames: [Mira]\nstructural_values:\n  {kind}: [{bad}]\n"
    )
    with pytest.raises(GenerationError, match="ordinals|assessment labels"):
        _load_fixtures(tmp_path)


@pytest.mark.parametrize("suffix", ["", "-in-squared-units"])
def test_scaled_area_generates_and_locks_both_structural_forms(project, suffix):
    from rulekit.lint.checks import _generation_drift

    target = "arithmetic/owned-scaled-area-difference" + suffix
    rule = next(r for r in project.registry.rules if r.id == target)
    assert not _generation_drift(rule, project.registry)
    for seed in (0, 2, 7):
        candidate = generate_candidate(project, rule_id=target, seed=seed)
        selected = candidate.requested_bindings
        assert selected["site"].split()[0] != selected["other"].split()[0]
        assert candidate.target_status == "matched" and candidate.clean_reading
        locked = generate_candidate(project, rule_id=target, seed=29, locked_bindings=selected)
        assert locked.target_bindings == candidate.target_bindings
