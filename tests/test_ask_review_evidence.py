"""Human-valid asks become compact authoring evidence, never runtime data."""

from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from shutil import copy2

import pytest

import rulekit.generation.ask_generation as ask_generation
from rulekit.data.project import load_project
from rulekit.generation.review_workflow import retest_saved_review
from rulekit.generation import (
    choose_exploration_target,
    generate_ask_scenario,
    generate_candidate,
    list_ask_availability,
    resolve_review,
)
from rulekit.generation.reviews import (
    AskScenarioReviewEvidence,
    PremiseReviewEvidence,
    ReviewRecord,
    ReviewDefect,
    PremiseAttachment,
    append_review,
    ask_review_consumer_counts,
    ask_review_evidence,
    ask_review_target_counts,
    premise_review_evidence,
    read_review_history,
    review_replay,
    _reviewed_facts_match,
    validated_premise_candidates,
    validated_premise_rule_usage_counts,
)
from rulekit.generation.sample import GenerationError, retest_candidate
from rulekit.kernel.engine import solve
from rulekit.validation.inventory import approved
from rulekit.server.api import ServerState, build_router


CURATED = Path("projects/curated")
ARTICLE_REVIEW = "rev-0d70b235f4f6493f"


@pytest.fixture(scope="module")
def curated():
    return load_project(CURATED)


def _review(candidate, *, fingerprint: str, naturalness=None, query=None):
    scenario = AskScenarioReviewEvidence(
        target_ask=candidate.target_ask,
        scenario_mode=candidate.scenario_mode,
        question=candidate.question,
        text=candidate.text,
        consumer=candidate.consumer,
        query=query or candidate.query,
        premises=[premise["sentence"] for premise in candidate.premises],
        premise_rules=[
            premise["target_rule"] for premise in candidate.premises
        ],
        premise_review_ids=(
            [
                premise.get("validated_review_id")
                for premise in candidate.premises
            ]
            if any(
                premise.get("validated_review_id")
                for premise in candidate.premises
            )
            else []
        ),
        answer=candidate.answer,
        answer_shape=candidate.answer_shape,
        minimal=candidate.minimal,
    )
    return ReviewRecord(
        candidate_id=candidate.id,
        review_kind="ask",
        sentence=candidate.question,
        context_before=scenario.premises,
        ask_scenario=scenario,
        seed=candidate.seed,
        registry_fingerprint=fingerprint,
        verdict="valid",
        requested_bindings=candidate.requested_bindings,
        interpretation_judgment="correct",
        result_judgment="correct_decline",
        naturalness=naturalness,
    )


def test_valid_ask_reviews_collapse_into_one_replayed_coverage_group(
    curated, tmp_path: Path
) -> None:
    candidate = generate_ask_scenario(
        curated,
        ask_id="ask/how-old-is",
        seed=731,
        scenario_mode="ask_only",
        locked_bindings={"verb": "is", "who": "Cato"},
    )
    project = replace(curated, root=tmp_path)
    append_review(
        project,
        _review(
            candidate,
            fingerprint=project.registry.fingerprint,
            naturalness="marginal",
        ),
    )
    preferred = append_review(
        project,
        _review(
            candidate,
            fingerprint=project.registry.fingerprint,
            naturalness="preferred",
        ),
    )

    evidence = ask_review_evidence(project)

    assert evidence["summary"] == {
        "review_count": 2,
        "valid_count": 2,
        "clean_valid_count": 2,
        "action_count": 0,
        "group_count": 1,
        "validated_group_count": 1,
        "regressed_group_count": 0,
        "retired_group_count": 0,
        "target_count": 1,
    }
    group = evidence["groups"][0]
    assert group["canonical_review_id"] == preferred["id"]
    assert group["review_count"] == 2
    assert group["replay_status"] == "current"
    assert group["naturalness_counts"] == {
        "preferred": 1,
        "acceptable": 0,
        "marginal": 1,
    }


def test_contextual_ask_replay_rebuilds_its_discourse_group(
    curated, tmp_path: Path
) -> None:
    candidate = generate_ask_scenario(
        curated,
        ask_id="ask/how-many-combined",
        seed=16956212447195,
        scenario_mode="answerable",
    )
    project = replace(curated, root=tmp_path)
    append_review(
        project,
        _review(candidate, fingerprint=project.registry.fingerprint),
    )

    group = ask_review_evidence(project)["groups"][0]

    assert group["target_ask"] == "ask/how-many-combined"
    assert group["replay_status"] == "current"


def test_reviewed_group_total_requires_an_article(curated, curated_review_rows) -> None:
    # Keep the original minimal pair even after the review leaves the live queue.
    scenario = curated_review_rows[ARTICLE_REVIEW]["ask_scenario"]
    assert scenario["target_ask"] == "ask/how-many-combined"
    assert scenario["text"].startswith("Total of ")
    assert not solve(scenario["text"], curated.registry).answer.committed
    repaired = solve(scenario["text"].replace("Total of ", "A total of ", 1), curated.registry)
    assert repaired.value == scenario["answer"]["value"] == 8
    assert not repaired.deficiencies()


def test_reviewed_combined_count_needs_both_premises(curated, curated_review_rows) -> None:
    scenario = curated_review_rows["rev-73b25a898f06401c"]["ask_scenario"]
    assert scenario["target_ask"] == "ask/how-many-combined"
    assert scenario["minimal"]
    first, second = scenario["premises"]
    assert solve(scenario["text"], curated.registry).value == scenario["answer"]["value"] == 8
    for premise in (first, second):
        assert not solve(f"{premise} {scenario['question']}", curated.registry).answer.committed
    changed = scenario["text"].replace("2 books", "3 books", 1)
    assert solve(changed, curated.registry).value == 12


def _check_form_verifications(curated, by_original):
    """A replacement independently verifies the original document under its actual form."""
    from collections import Counter
    from fractions import Fraction

    forms = {}
    merged = {}
    exact_renewals = set()
    for old in by_original.values():
        before = old.get("ask_scenario")
        if not before or before.get("ask_form") is not None or not old.get("replacement_review_id"):
            continue
        fresh = by_original[old["replacement_review_id"]]
        after = fresh["ask_scenario"]
        if fresh.get("origin") != "verification" or not after.get("ask_form"):
            continue
        assert old["review_status"] == "resolved"
        if peer_id := fresh.get("updates_review_id"):
            # An implicit default and its explicit counterpart now share
            # one independent proof. Both sets of controls must survive.
            peer = by_original[peer_id]
            previous = peer["ask_scenario"]
            assert peer_id != old["resolves"]
            assert peer["replacement_review_id"] == old["replacement_review_id"]
            assert previous["ask_form"] == after["ask_form"] == "default"
            assert not previous["answer"].get("proof") and not before["answer"].get("proof")
            for key in ("target_ask", "text", "query", "premise_review_ids", "reference_year", "interpretation"):
                assert previous.get(key) == before.get(key) == after.get(key)
            assert set(previous["verification"]["declines"]) <= set(after["verification"]["declines"])
            expected = previous["verification"]
            exact = expected.get("expected_exact") or str(Fraction(str(expected["expected"])))
            assert exact == after["verification"]["expected_exact"] == after["answer"]["exact_value"]
            assert after["answer"]["proof"]
            assert all(step["facts"] for step in after["answer"]["proof"])
            merged[old["id"]] = after["consumer"]
        if renewal := fresh.get("replacement_review_id"):
            # Preserve the first form verification and replay its exact successor.
            intermediate = after
            assert fresh["review_status"] == "resolved"
            assert intermediate["consumer"] == "installment-balance"
            assert not intermediate["verification"].get("expected_exact")
            exact_renewals.add(fresh["resolves"])
            fresh = by_original[renewal]
            assert fresh["updates_review_id"] == old["replacement_review_id"]
            after = fresh["ask_scenario"]
            for key in ("target_ask", "text", "ask_form", "query", "premise_review_ids", "reference_year", "interpretation"):
                assert intermediate.get(key) == after.get(key)
            assert set(intermediate["verification"]["declines"]) <= set(after["verification"]["declines"])
            assert after["verification"]["expected_exact"] == after["answer"]["exact_value"]
        assert fresh["review_status"] == "open"
        for key in ("target_ask", "text", "premise_review_ids"):
            assert before[key] == after[key]
        query = before["query"]
        if old["resolves"] == "rev-8373a90b420a43d8":
            # Only this archived verification used the surface plural as
            # its unit. Keep the original wording and every other field.
            assert before["target_ask"] == "ask/owned-chemical-amount"
            assert query["unit"] == "moles"
            assert curated.registry.plural_to_singular[query["unit"]] == "mole"
            query = {**query, "unit": "mole"}
        if old["resolves"] == "rev-5f09c993078c4f6c":
            from rulekit.kernel.temporal import factual_perspective

            # This archived passive recorded the normalized tense. The
            # shared grammar records the embedded copula itself.
            assert before["target_ask"] == "ask/logic-embedded-copular-reduced-passive"
            field = "evidence_temporal_perspective"
            assert after["query"][field] == "is"
            assert factual_perspective(after["query"][field], curated.registry) == query[field] == "present"
            query = {**query, field: after["query"][field]}
        assert query == after["query"]
        check = after["verification"]
        assert check["expected"] == before["answer"]["value"] == after["answer"]["value"]
        assert set(before["verification"]["declines"]) <= set(check["declines"])
        if before["target_ask"] == "ask/logic-embedded-copular-reduced-passive":
            # The location-only description remains shared. The agent-bearing
            # contrast in reader-overlaps.yaml separately requires this reader.
            assert check["shared_with"] == before["verification"]["shared_with"] == "ask/logic-embedded-copular"
            alternate, = check["alternatives"]
            assert alternate["reader"] == check["shared_with"]
            assert alternate["status"] == "same_contract" and alternate["value"] == check["expected"]
            assert not alternate["differences"] and not alternate["deficiencies"]
        else:
            assert check["shared_with"] is None and not check["alternatives"]
        if after["consumer"] in {"recurring-goal-shortfall", "installment-balance"}:
            assert after["answer"]["proof"][-1]["sources"]
            assert check["expected_assumptions"] == [a["id"] for a in after["answer"]["assumptions"]]
        if after["premise_review_ids"]:
            assert len(check["removals"]) == len(after["premise_review_ids"])
            assert all(control["value"] is None for control in check["removals"])
        assert review_replay(curated, fresh)["status"] in {"current", "machine_reconfirmed"}
        forms[old["id"]] = after["ask_form"]
    assert len(exact_renewals) == 8
    assert Counter(merged.values()) == {
        "adjusted-unit-rate": 1, "nested-content-share": 2, "quantity-projection": 1,
    }
    assert Counter(form for key, form in forms.items() if key not in merged) == {
        "default": 11, "named-owner": 4, "direct": 1, "possessed": 1, "coordinated": 1,
    }
    return forms


def test_live_curated_valid_ask_contracts_have_no_regressions(curated) -> None:
    evidence = ask_review_evidence(curated)
    history = {r["id"]: r for r in read_review_history(curated, limit=10000)}
    # Resolution retains the original evidence. The archived missing-article
    # example above fails replay after being explicitly resolved, so its group
    # is marked retired rather than regressed while remaining in the archive.
    archived_article, = (
        row for row in history.values()
        if row.get("resolves") == ARTICLE_REVIEW and row["review_status"] == "resolved"
    )
    retired_ask_group, = (
        group for group in evidence["groups"]
        if group["signature"] == "askcov-2f0ac0dad26f8b55"
    )
    assert retired_ask_group["canonical_review_id"] == archived_article["id"]
    assert retired_ask_group["replay_status"] == "retired"
    assert retired_ask_group["replay_detail"] == (
        "the normalized query changed. the answer or decline contract changed"
    )
    assert retired_ask_group["resolution_note"] == archived_article["resolution_note"]
    regressions = [
        {
            "target_ask": group["target_ask"],
            "signature": group["signature"],
            "detail": group["replay_detail"],
        }
        for group in evidence["groups"]
        if group["replay_status"] == "regressed"
    ]

    assert regressions == []
    assert evidence["summary"]["regressed_group_count"] == 0
    # A per-container statement cannot establish an independent balance.
    archived, = (r for r in history.values() if r.get("resolves") == "rev-00960c1a0faf4337")
    scenario = archived["ask_scenario"]
    assert scenario["answer"]["value"] == 18
    current = solve(scenario["text"], curated.registry)
    assert not current.answer.committed and current.answer.clarification
    # The location-population grammar replaces one context holding's generic
    # fold with an explicit rule. Do not silently re-approve the human review:
    # prove the exact semantic contract is unchanged, then leave its new
    # provenance visible for human reconfirmation.
    population_review = "rev-bffaf53e4a534b7f"
    renamed_activity = {"rev-bc10b76aee324ad7", "rev-8564231e79984613"}
    situated_roles = {"rev-41429e3497e141a7", "rev-f8d554b6b8814ae2"}
    measured_actors = {"rev-3f95fa78efea4c56"}
    participant_total = "rev-ed39eaa97a40489e"
    fraction_pool_ref = "rev-5e54d8af687f4808"
    pos_noun_skill = "rev-91795625fc7446d1"
    pos_qualified_span = "rev-2ba43e6a68824696"
    pos_month_object = {"rev-3e841189e82f4563", "rev-a597d3bafa0f4da7"}
    pos_additional_reader = {"rev-bc103960b5ff40b6"}
    changed_evidence = renamed_activity | situated_roles | measured_actors | {
        population_review, participant_total, fraction_pool_ref,
        pos_noun_skill, pos_qualified_span,
    } | pos_month_object | pos_additional_reader
    # Replay old binary products against their exact rational values. Keep
    # the strict comparison for every other value, binding and source.
    corrected_ratios = {
        "rev-bfe6665c5e4c4118": {"value": {0.6000000000000001: 3 / 5}},
        "rev-535baac5d6474e03": {"factor": {1.4285714285714284: 10 / 7}},
        "rev-7c267dd57a524d56": {"fraction": {0.6000000000000001: 3 / 5}},
        "rev-8c2512e030cc4700": {"fraction": {0.6000000000000001: 3 / 5}},
        "rev-89fa5144e72d426f": {"value": {0.7000000000000001: 7 / 10}},
        "rev-fe7428a5f1154bc2": {"factor": {0.30000000000000004: 3 / 10}},
        "rev-78925db491174e9b": {"value": {0.6000000000000001: 3 / 5}},
        "rev-ba8c032892cc43b5": {
            "first_fraction": {0.7142857142857142: 5 / 7},
        },
    }
    corrected_ratios["rev-3f95fa78efea4c56"] = corrected_ratios["rev-bfe6665c5e4c4118"]
    changed_evidence.update(corrected_ratios)
    # The two archived readings first preserved the interval and later
    # the denomination. Both were explicit in the original source slots.
    standard_spans = {
        "rev-a659cfb3ab0e4ff0": ("50 minutes", "minute", 50, 70),
        "rev-7dac4569899842fa": ("20 years", "year", 20, 14),
    }
    standard_spans["rev-5599f9ced7f84365"] = standard_spans["rev-a659cfb3ab0e4ff0"]
    standard_spans["rev-30414df2b3f64079"] = standard_spans["rev-7dac4569899842fa"]
    changed_evidence.update(standard_spans)
    # A new co-reader is observable review drift. Keep the original vote
    # untouched and check the old contract independently of the new evidence.
    additional_readers = {
        "arithmetic/goal-need-comparative-quantity": ["logic/ground-verbal"],
        "arithmetic/named-encounter": ["logic/ground-verbal", "logic/verbal-relation-dobj"],
        "arithmetic/mixture-volume-additivity": ["logic/universal-bare-plural-noun"],
        "arithmetic/explicit-proportion-adoption-owned-scope": ["logic/ground-verbal"],
        "arithmetic/personal-role-at-definite-location-in-area": ["logic/ground-copular-is"],
        "arithmetic/office-role-at-definite-location": ["logic/ground-copular-was"],
        "arithmetic/office-role-at-indefinite-location": ["logic/ground-copular-was"],
        "arithmetic/office-role-at-indefinite-location-in-area": ["logic/ground-copular-was"],
        "arithmetic/equal-division-within-group": ["logic/universal-verbal-every-past"],
    }
    revalidated = {
        "rev-3e2112d812f8413d",
        "rev-b2649715e9ac416b", "rev-c5a06208a36340ce", "rev-be87a73c21844531",
        "rev-767541c3fcae4eab", "rev-d45d24383fda4175", "rev-81e291e490b54807", "rev-28ed9d30ccca4bdc",
    }
    # Linked unlinked core-english plurals/inflections (portraits/rained/pancakes/nachos/classrooms):
    # each archived review keeps its exact rule match and sentence under its canonical lemma.
    lemma_revalidated = {
        "rev-8e58dcccfa444f55", "rev-ac3abe4b54094942", "rev-e2137e3da3ee4e54",
        "rev-6b9c70963b744bef", "rev-8a8ffe55937c4b94", "rev-84d5b83ff0584daf",
        "rev-b50a33043cfc437d",
    }
    changed_evidence.update(revalidated)
    for source in revalidated | lemma_revalidated:
        original, = [r for r in history.values() if r.get("resolves") == source]
        assert original["review_status"] == "resolved"
        fresh, = [r for r in history.values() if r.get("updates_review_id") == source]
        assert fresh["sentence"] == original["sentence"]
        assert fresh["verdict"] == "valid"
        assert all("scope" in row for row in fresh["premise_evidence"]["facts"])
        assert review_replay(curated, fresh)["status"] in {"current", "machine_reconfirmed"}
    checked_evidence = {
        r["id"] for r in history.values() if r.get("resolves") in lemma_revalidated
    }
    for history_id, review in history.items():
        review_id = review.get("resolves") or history_id
        if review_id not in changed_evidence:
            continue
        requested = dict(review["requested_bindings"])
        expected = deepcopy(review["premise_evidence"])
        if review_id in standard_spans:
            surface, unit, amount, offset = standard_spans[review_id]
            assert expected["target_bindings"]["echo_span"] == surface
            assert expected["target_bindings"]["n"] == f"${offset}"
            relation, = expected["facts"]
            assert relation["type"] == "Relation"
            fields = relation["fields"]
            assert fields["offset"] == -offset
            assert fields.setdefault("standard_span", [unit, amount]) == [unit, amount]
            assert fields.setdefault("offset_unit", "dollar") == "dollar"
        if review_id == "rev-ba8c032892cc43b5":
            # The ten students cannot form these subgroups. Keep the exact
            # shares and all source facts, but reject every derived headcount.
            allocations = [f for f in expected["facts"] if f["type"] == "PartitionQuantity"]
            assert [f["fields"]["value"] for f in allocations] == [
                7.142857142857142, 1.4285714285714288, 1.4285714285714288,
            ]
            assert all(f["source"] == "synth/sequential-partition" for f in allocations)
            expected["facts"] = [f for f in expected["facts"] if f not in allocations]
            result = solve(" ".join([*review["context_before"], review["sentence"],
                                     "How many students enroll in rare courses?"]), curated.registry)
            assert not result.answer.committed
        if review_id in corrected_ratios:
            for key, replacements in corrected_ratios[review_id].items():
                seen = set()
                for fact in expected["facts"]:
                    old = fact["fields"].get(key)
                    if old in replacements:
                        seen.add(old)
                        fact["fields"][key] = replacements[old]
                assert seen == set(replacements)
        if review_id == participant_total:
            # The counted group lost a measured amount. The old suffix
            # matcher was shadowed and contributed no facts. Check the
            # entire surviving contract while keeping the vote visible.
            assert expected["actual_rule_ids"] == [
                "arithmetic/group-total-of", "arithmetic/measured-participant-total",
            ]
            expected["actual_rule_ids"] = ["arithmetic/measured-participant-total"]
            assert [f["type"] for f in expected["facts"]] == ["BatchEvidence"]
        if review_id in renamed_activity:
            for bindings in (requested, expected["target_bindings"]):
                bindings["engagement"] = bindings.pop("playing")
            retest = retest_saved_review(curated, history_id)
            assert retest["draft"]["requested_bindings"] == requested
            assert retest["current"]["target_bindings"] == expected["target_bindings"]
            assert retest["draft"]["verdict"] == "unclear"
        if review_id == pos_qualified_span:
            # Adding adjective sense to `past` condenses `past 6 months` into one
            # qualified `span` slot while preserving the exact AccumulationWindow fact.
            assert requested.pop("past") == "past"
            assert requested["span"] == "6 months"
            requested["span"] = "past 6 months"
            assert expected["target_bindings"].pop("past") == "past"
            assert expected["target_bindings"]["span"] == "6 months"
            expected["target_bindings"]["span"] = "past 6 months"
        candidate = retest_candidate(
            curated, rule_id=review["target_rule"], sentence=review["sentence"],
            seed=review["seed"], requested_bindings=requested,
            context_before=tuple(review["context_before"]),
        ).to_json()
        for fact in expected["facts"]:
            if review_id == population_review and fact["type"] == "Quantity" and fact["sentence"] == 0:
                assert fact["source"] == "fold"
                fact["source"] = "arithmetic/location-contains-population"
            if review_id == fraction_pool_ref and fact["type"] == "FractionQuantity":
                # Satisfying `ref: [refers]` stops pool pronoun "it" from
                # mis-binding to animate subject "bira" while keeping the
                # derived synth/fraction quantity identical.
                assert fact["fields"]["measure"] == "bira"
                fact["fields"]["measure"] = "it"
            if review_id in measured_actors and (
                fact["type"] == "RegionEvidence"
                or fact["fields"].get("kind") == "fractional-resource-use"
            ):
                assert fact["fields"]["entity"] in {"mary", "cousin"}
                fact["fields"]["entity_number"] = "singular"
            if review_id == pos_noun_skill and fact["type"] == "BatchEvidence":
                # Resolving `her writing` to noun keeps noun lemma `writing`
                # instead of leaking verb lemma `write`.
                assert fact["fields"]["attribute"] == "write"
                fact["fields"]["attribute"] = "writing"
            if review_id in pos_month_object and fact["type"] == "VerbalRelation":
                # Disambiguating `in May and July` binds `in` directly to `may`
                # instead of skipping ambiguous `May` to bind `july`.
                assert fact["fields"]["obj"] == "july"
                fact["fields"]["obj"] = "may"
            if review_id in situated_roles and fact["type"] == "Atom":
                bindings = expected["target_bindings"]
                fact["fields"].update(
                    role=bindings["role"], site=bindings["place"],
                    area=bindings.get("area", ""), site_relation=bindings["prep"],
                )
        if review_id in revalidated | situated_roles | pos_additional_reader:
            extra = additional_readers[review["target_rule"]]
            assert candidate["actual_rule_ids"] == [*expected["actual_rule_ids"], *extra]
            expected["actual_rule_ids"].extend(extra)
            if review_id == "rev-767541c3fcae4eab":
                projection, = [f for f in candidate["facts"] if f["source"] == "logic/ground-copular-is/intersective"]
                fields = projection["fields"]
                assert (fields["entity"], fields["pred"], fields["polarity"]) == ("john", "carpenter", True)
                candidate["facts"] = [f for f in candidate["facts"] if f != projection]
            if review_id == "rev-3e2112d812f8413d":
                description, = [f for f in candidate["facts"] if f["source"] in extra]
                fields = description["fields"]
                assert (description["type"], fields["entity"], fields["pred"], fields["polarity"]) == (
                    "Atom", "dena", "need 1 fewer packet than john", True,
                )
                candidate["facts"] = [f for f in candidate["facts"] if f != description]
            if review_id == "rev-b2649715e9ac416b":
                additions = [f for f in candidate["facts"] if f["source"] in extra]
                assert [f["source"] for f in additions] == extra
                atom, relation = (f["fields"] for f in additions)
                assert atom["entity"] == relation["entity"] == "aven"
                assert atom["polarity"] and relation["polarity"]
                assert (relation["verb"], relation["obj"]) == ("meet", "fia")
                assert atom["pred"] == "meet fia"
                candidate["facts"] = [f for f in candidate["facts"] if f not in additions]
        assert _reviewed_facts_match(candidate["facts"], expected["facts"]), review_id
        for field in ("target_status", "target_bindings", "actual_rule_ids"):
            assert candidate[field] == expected[field]
        assert set(candidate["deficiencies"]) <= set(expected["deficiencies"])
        assert not candidate["collisions"]
        checked_evidence.add(history_id)
    # Recheck both sides of each tightened reader boundary. Keep the
    # rejected sentences visible in the live audit without changing votes.
    boundaries = {
        "rev-29034feaccd44f12": ("caught 90 oz of meat to produce the bread", "bought 90 oz of flour to make bread"),
        "rev-2d95fed583d04a4b": ("towns", "apples"),
        "rev-f3d29c877fba45af": ("weekdays", "cookies"),
        "rev-b35045e6d5b04b15": ("wanted", "paid"),
        "rev-f3ff2d5a1e544411": ("Area are", "The book is"),
        "rev-b4006649aa0e4131": ("Total of", "A total of"),
        "rev-e8782505a5044110": ("pretzels were both silver and purple", "books were both blue and large"),
        "rev-cde08e348a504d9e": ("of ice", "of water"),
        # Sequence and remainder require independent scope. Keep the
        # original ratios and show that a descriptive class still works.
        "rev-ea4e0dbd8ed740b8": ("next versions", "green versions"),
        "rev-ae233ee6b80c4150": ("remaining plastic beads", "red plastic beads"),
        "rev-778de0cb18a4463a": ("his jay", "their jays"),
        "rev-976b36cedf064db2": ("canteens", "buses"),
        # The original also uses manufactured goods with a cultivation verb.
        # Exercise the multiplier contrast with a legitimate grower and crops.
        "rev-b5147c5358f348b5": ("The house grows triple as many jeans as burgers",
                                 "The farmer grows twice as many apples as pears"),
        "rev-20b0be2ca797492e": ("quadruple as many", "twice as many"),
        "rev-36f270c0d08f410a": ("quadruple as many", "twice as many"),
        "rev-1359ef7e29534dc0": ("less fights than Bira does", "fewer fights than Bira did"),
        "rev-6dd950855ab04bfe": ("must hold 8 piggy banks each and a desk which should",
                                 "can hold 8 piggy banks each and a desk which can"),
    }
    # Archived votes keep the original target. Exercise the same boundary on its successor.
    successors = {
        "rev-36f270c0d08f410a": "arithmetic/times-as-many",
        "rev-1359ef7e29534dc0": "arithmetic/anchored-relation",
    }
    # A resolution retains the original evidence under its own archive ID.
    # Recheck the same boundary before accepting either ID in the audit.
    checked_boundaries = set()
    for review_id, review in history.items():
        source_id = review.get("resolves") or review_id
        if source_id == "rev-12378d96fb2749b5":
            # Both tense combinations need an antecedent. Preserve the
            # original wording and check which report the context licenses.
            original = review["sentence"]
            for text, target in (
                (original, "arithmetic/reported-continuing-classification"),
                (original.replace("are helpful", "were helpful"), review["target_rule"]),
            ):
                for opening in ("", "The babysitter received 50 books. "):
                    result = solve(opening + text, curated.registry)
                    hits = result.document.rule_results.get(int(bool(opening)), ())
                    assert any(m.match.rule.id == target for m in hits) == bool(opening)
            checked_boundaries.add(review_id)
            continue
        if source_id not in boundaries:
            continue
        original = review["sentence"]
        corrected = original.replace(*boundaries[source_id])
        target = successors.get(source_id, review["target_rule"])
        for text, accepted in ((original, False), (corrected, True)):
            result = solve(text, curated.registry)
            matches = result.document.rule_results.get(0, ())
            assert any(m.match.rule.id == target for m in matches) == accepted, text
        checked_boundaries.add(review_id)
    premise_evidence = premise_review_evidence(curated)
    premise_regressions = [
        group
        for group in premise_evidence["groups"]
        if group["replay_status"] == "regressed"
        and group["canonical_review_id"]
        not in {
            # Reconciliation batch 57 intentionally invalidated these old
            # positive exemplars. They remain visible until the reviewer
            # rechecks or tombstones them; any unrelated regression fails.
            "rev-57f5398e360b4656",
            "rev-5f3b17c81bc04dab",
            "rev-6f84911dcdef48a8",
            "rev-7b1aa68ba7a448ab",
            # Batch 5 tightened times-as-many-elided-standard with
            # verb_roles_compatible, intentionally rejecting the old
            # inanimate-subject "The tree taught twice as many areas..." exemplar
            # (original rev-19b2fa5ff2834522, resolved as rev-0107fa5423354a4e).
            "rev-0107fa5423354a4e",
            # Batch 6 tightened acquired-batch-more-discard with
            # past_tense_clause_verb agreement, intentionally rejecting the old
            # tense-mismatched "The worker received 40 more cards but discards..."
            # exemplar (original rev-548b38c13f744b59, resolved as rev-1d5be7bcd5994f99).
            "rev-1d5be7bcd5994f99",
            *checked_evidence,
            *checked_boundaries,
        }
    ]
    assert premise_regressions == []
    changed = {group["canonical_review_id"] for group in premise_evidence["groups"]
               if group["replay_status"] == "regressed"}
    assert not changed
    assert premise_evidence["summary"]["regressed_group_count"] == 0
    # Contribution comparisons no longer scale holdings. The earlier
    # overlapping exhibit total also needs clarification.
    # Three earlier signatures lacked the newly admitted logic fact types.
    # The unsupported possessed-period/apposition combination is archived.
    # The ordinary conjunct still has independently verified examples.
    conjunct = "arithmetic/times-as-many-conjunct"
    archived = {r["resolves"]: r for r in history.values()
                if r.get("target_rule") == conjunct and r["review_status"] == "resolved"}
    for old in ("rev-43ea81f5d55a41ac", "rev-3995803be2444dc3"):
        result = solve(archived[old]["sentence"], curated.registry)
        assert all(m.match.rule.id != conjunct for m in result.document.rule_results[0])
    retired, = (g for g in premise_evidence["groups"]
                if g["canonical_review_id"] == archived["rev-3995803be2444dc3"]["id"])
    assert retired["replay_status"] == "retired"
    assert premise_evidence["targets"][conjunct]["validated_groups"] >= 1
    # The three ungrounded or infeasible ratio-pool examples have been
    # replaced at their original seeds. The old evidence remains inspectable.
    joint_targets = {
        "arithmetic/joint-holder-resource-count",
        "arithmetic/joint-holder-count-total",
        "arithmetic/joint-holder-elided-count",
    }
    retired_totals = {
        group["target_rule"]: history[group["canonical_review_id"]]
        for group in premise_evidence["groups"]
        if group["target_rule"] in joint_targets and group["replay_status"] == "retired"
    }
    assert set(retired_totals) == joint_targets
    for target, old in retired_totals.items():
        assert old["review_status"] == "resolved"
        assert any(f["fields"].get("kind") == "ratio-pool" for f in old["premise_evidence"]["facts"])
        fresh = history[old["replacement_review_id"]]
        assert fresh["target_rule"] == target and fresh["seed"] == old["seed"]
        assert fresh["context_before"] and fresh["verdict"] == "valid"
        total, = [f for f in fresh["premise_evidence"]["facts"] if f["type"] == "GroupTotal"]
        assert total["source"] == target and len(total["fields"]["members"]) == 2
        assert review_replay(curated, fresh)["status"] in {"current", "machine_reconfirmed"}
    # +1 retired group for arithmetic/resource-accumulation-window after
    # `past` gained an adjective sense and condensed into qualified `span`.
    # The former placement contract asserted an unconditional holding.
    # Keep that judgment in the archive. The active reader supplies only an
    # event, with its own participant and destination.
    old_placement, = (r for r in history.values() if r.get("resolves") == "rev-02b027d7cb5b4be9")
    assert old_placement["review_status"] == "resolved" and old_placement["verdict"] == "valid"
    old_fact, = old_placement["premise_evidence"]["facts"]
    assert old_fact["type"] == "Quantity" and old_fact["fields"]["verb"] == "have"
    retired_placement, = (g for g in premise_evidence["groups"]
                          if g["canonical_review_id"] == old_placement["id"])
    assert retired_placement["replay_status"] == "retired"
    assert retired_placement["target_rule"] == "arithmetic/place-counted-in-container"
    event, = solve(old_placement["sentence"], curated.registry).facts()
    assert (event.kind, event.entity, event.site, event.measure, event.value) == (
        "placement", "gardener", "drum", "sweater", 5,
    )
    # Lexical co-readings add Quantity evidence to four kinds of statement
    # and to the three dependent contexts which include these statements.
    shared = {"calculation/" + k for k in (
        "population", "profile", "journey", "magnitude", "selection", "intensity", "seating"
    )}
    retired_sources = [g for g in premise_evidence["groups"]
                       if g["replay_status"] == "retired" and g["target_rule"] in shared]
    assert len(retired_sources) == len(shared)
    assert {g["target_rule"] for g in retired_sources} == shared
    links = {}
    for old in history.values():
        if old.get("target_rule") not in shared or not old.get("resolves"):
            continue
        fresh = history[old["replacement_review_id"]]
        links[old["resolves"]] = fresh["id"]
        for key in ("target_rule", "sentence", "seed", "context_before", "context_after"):
            assert fresh[key] == old[key]
        saved = old["premise_evidence"]
        current = fresh["premise_evidence"]
        assert saved["target_bindings"] == current["target_bindings"]
        assert any(f["type"] == "Quantity" for f in current["facts"])
        declarations = [f for f in current["facts"] if f["type"] == "Declaration"]
        for previous, actual in zip(saved["facts"], declarations, strict=True):
            for field in ("type", "source", "fields", "sentence", "scope"):
                assert previous[field] == actual[field]
            assert actual["source_ref"]["label"] == actual["source"]
            assert "/calculations/rules/" in actual["source_ref"]["path"]
            assert actual["derivation"]["templates"]["kind"] == actual["fields"]["kind"]
        assert review_replay(curated, fresh)["status"] in {"current", "machine_reconfirmed"}
    assert len(links) == 11
    # A later grammatical change may renew a previously renewed contract.
    # A resolved record is keyed by the resolution marker in the history,
    # while the previous replacement link points to the original review ID.
    by_original = {r.get("resolves", r["id"]): r for r in history.values()}
    linked_asks = []
    for old in history.values():
        prior = old.get("ask_scenario") or {}
        ids = prior.get("premise_review_ids", [])
        if not old.get("resolves") or links.keys().isdisjoint(ids):
            continue
        fresh = by_original[old["replacement_review_id"]]
        assert fresh["ask_scenario"] == {
            **prior, "premise_review_ids": [links.get(k, k) for k in ids],
        }
        current = history[fresh["replacement_review_id"]] if fresh.get("resolves") else fresh
        assert review_replay(curated, current)["status"] in {"current", "machine_reconfirmed"}
        linked_asks.append(fresh["id"])
    assert len(set(linked_asks)) == 14
    personal_sources = {
        "calculation/" + k: v for k, v in (
            ("run", "addressee"), ("balance", "speaker"), ("deposit", "speaker"), ("trade", "speaker")
        )
    }
    personal_links = {}
    for old in history.values():
        if not old.get("resolves") or old.get("target_rule") not in personal_sources:
            continue
        fresh = history[old["replacement_review_id"]]
        assert fresh["sentence"] == old["sentence"]
        assert fresh["premise_evidence"]["target_bindings"] == {
            **old["premise_evidence"]["target_bindings"], "actor": personal_sources[old["target_rule"]]
        }
        personal_links[old["resolves"]] = fresh["id"]
        assert review_replay(curated, fresh)["status"] in {"current", "machine_reconfirmed"}
        # Actor is an observed binding. The requested fields and fact types
        # are unchanged, so both readings belong to one coverage group.
        group, = (g for g in premise_evidence["groups"] if old["id"] in g["review_statuses"])
        # A newer variation can represent the group. The explicit replacement
        # must still pass in its own right, including its original operands.
        assert group["review_statuses"][fresh["id"]] in {"current", "machine_reconfirmed"}
        representative = history[group["canonical_review_id"]]
        assert group["review_statuses"][representative["id"]] in {"current", "machine_reconfirmed"}
        assert representative["target_rule"] == fresh["target_rule"]
        assert representative["premise_evidence"]["target_bindings"]["actor"] == personal_sources[old["target_rule"]]
        assert group["review_statuses"][old["id"]] == "retired"
        assert group["replay_status"] in {"current", "machine_reconfirmed"}
    assert len(personal_links) == 4
    assert premise_evidence["summary"]["retired_group_count"] == (
        12 + len(retired_totals) + 1 + len(retired_sources)
    )
    # The previous queries omitted a restriction explicit in the wording.
    # Verify every replacement, including the missing-age decline.
    scoped_fields = {
        "ask/discounted-total-flat": ("currency", "dollar"),
        "ask/how-many-unit-dimension-comparative-than": ("comparative", "taller"),
        "ask/how-old-will-be-projected": ("offset_unit", "year"),
        "ask/scheduled-activity-duration-enclosing-period": ("outer", "month"),
        "ask/owned-exchanged-money-value": ("funds", "money"),
    }
    scoped = [
        group for group in evidence["groups"]
        if group["replay_status"] == "retired" and group["target_ask"] in scoped_fields
    ]
    assert len(scoped) == 7
    assert {group["target_ask"] for group in scoped} == set(scoped_fields)
    for group in scoped:
        old = history[group["canonical_review_id"]]
        fresh = history[old["replacement_review_id"]]
        assert old["review_status"] == "resolved" and fresh["verdict"] == "valid"
        assert fresh["updates_review_id"] == old["resolves"]
        before, after = old["ask_scenario"], fresh["ask_scenario"]
        assert before["text"] == after["text"]
        assert before["target_ask"] == after["target_ask"] == group["target_ask"]
        field, value = scoped_fields[group["target_ask"]]
        assert field not in before["query"] and after["query"][field] == value
        for key in ("committed", "value"):
            assert before["answer"][key] == after["answer"][key]
        assert review_replay(curated, fresh)["status"] in {"current", "machine_reconfirmed"}
    # The pronominal surface changed readers. It needs its own verified
    # contract under the surviving reader, independent of the old verdict.
    retired_exchange, = (g for g in evidence["groups"]
                         if g["target_ask"] == "ask/exchanged-money-value")
    assert retired_exchange["replay_status"] == "retired"
    old = history[retired_exchange["canonical_review_id"]]
    assert old["review_status"] == "resolved" and not old.get("replacement_review_id")
    fresh, = (r for r in history.values()
              if r.get("ask_scenario") and r["review_status"] != "resolved"
              and r["ask_scenario"]["target_ask"] == "ask/owned-exchanged-money-value"
              and r["ask_scenario"]["text"] == old["ask_scenario"]["text"])
    assert fresh["origin"] == "verification" and not fresh.get("updates_review_id")
    assert fresh["ask_scenario"]["query"]["when"] == "now"
    assert fresh["ask_scenario"]["verification"]["shared_with"] is None
    assert fresh["ask_scenario"]["answer"]["value"] == 21.5
    assert review_replay(curated, fresh)["status"] in {"current", "machine_reconfirmed"}
    # Different reader IDs must have independent evidence. No old approval
    # follows the wording over to a different target, even on the same value.
    separated = {
        "ask/equal-itemized-bill-group": "ask/stated-equal-bill-group",
        "ask/equal-itemized-bill-person": "ask/stated-equal-bill-person",
        "ask/equal-itemized-bill-person-modal": "ask/stated-equal-bill-person-modal",
        "ask/named-equal-itemized-bill-person": "ask/stated-equal-bill-person",
        "ask/named-equal-itemized-bill-person-modal": "ask/stated-equal-bill-person-modal",
        "ask/scoped-capacity-after-member-removal": "ask/scoped-capacity-population-difference",
    }
    successors = {
        **separated,
        "ask/how-many-data-units-does-device-hold": "ask/how-many-measure-units-does-entity-verb",
        "ask/stated-equal-bill-group-modal": "ask/stated-equal-bill-group",
        "ask/how-old-is-possessed": "ask/how-old-is-explicitly-possessed",
        "ask/stated-discard-percentage": "ask/stated-event-percentage",
        "ask/how-many-combined-named": "ask/how-many-combined-named-list",
        **{f"ask/{name}-discourse-group": f"ask/{name}" for name in (
            "how-many-combined", "how-many-combined-in-all", "how-many-all-combined",
        )},
    }
    moved = [g for g in evidence["groups"] if g["target_ask"] in successors]
    assert {g["target_ask"] for g in moved} == set(successors)
    # Generated and independently verified copies of the same storage
    # document were separate historical groups.
    storage = [g for g in moved if g["target_ask"] == "ask/how-many-data-units-does-device-hold"]
    assert len(storage) == 2 and {history[g["canonical_review_id"]]["origin"] for g in storage} == {
        "generated", "verification",
    }
    assert len(moved) - len(storage) == 8 + len(separated)
    for group in moved:
        old = history[group["canonical_review_id"]]
        assert group["replay_status"] == "retired" and not old.get("replacement_review_id")
        previous = old["ask_scenario"]
        fresh, = (r for r in history.values()
                  if r.get("ask_scenario") and r["review_status"] != "resolved"
                  and r["ask_scenario"]["target_ask"] == successors[group["target_ask"]]
                  and r["ask_scenario"]["text"] == previous["text"])
        assert fresh["origin"] == "verification" and not fresh.get("updates_review_id")
        assert fresh["ask_scenario"]["verification"]["expected"] == previous["answer"]["value"]
        if group["target_ask"] == "ask/how-many-data-units-does-device-hold":
            assert fresh["ask_scenario"]["ask_form"] == "storage"
            assert fresh["ask_scenario"]["query"] == previous["query"]
        if group["target_ask"] in separated:
            scenario = fresh["ask_scenario"]
            controls = scenario["verification"]["local_sources"]
            assert len(controls) == len(scenario["question_frame"]["clauses"]) > 0
            assert all(control["shortened"] for control in controls)
            assert not {"loss", "equal", "basis"}.intersection(scenario["query"])
        assert review_replay(curated, fresh)["status"] in {"current", "machine_reconfirmed"}
    replacements = [g for g in evidence["groups"] if g["replay_status"] == "retired"
                    and history[g["canonical_review_id"]].get("replacement_review_id")
                    and g["target_ask"] not in scoped_fields]
    # An obligation was incorrectly taken as a factual rate. Preserve that
    # historical judgment and check the independent factual example separately.
    modal, = (g for g in replacements
              if history[g["canonical_review_id"]]["resolves"] == "rev-ded6a2cad4f744bb")
    old = history[modal["canonical_review_id"]]
    original = old["ask_scenario"]
    assert original["answer"]["value"] == 8
    text = original["text"]
    assert not solve(text, curated.registry).answer.committed
    assert solve(text.replace("should buy", "buys"), curated.registry).value == 8
    assert solve(text.replace("does the guardian", "should the guardian"), curated.registry).value == 8
    fresh = history[old["replacement_review_id"]]
    factual = fresh["ask_scenario"]
    assert factual["target_ask"] == original["target_ask"] == "ask/how-many-rate-span"
    assert factual["text"] != text and factual["verification"]["expected"] == 12
    assert review_replay(curated, fresh)["status"] in {"current", "machine_reconfirmed"}

    # The pressure form changed when contact gained a unit and again when
    # the request adopted the shared area category. Follow both archived
    # links to the verified composition and its exact replacement supplier.
    pressure = [history[g["canonical_review_id"]] for g in replacements
                if g["target_ask"] == "ask/calculation-mechanical"]
    by_source = {r["resolves"]: r for r in pressure}
    original = by_source["rev-d0fb3bf5b1bd4d81"]
    intermediate = by_source[original["replacement_review_id"]]
    current = history[intermediate["replacement_review_id"]]
    assert len(pressure) == 2 and current["review_status"] == "open"
    scenarios = [r["ask_scenario"] for r in (original, intermediate, current)]
    assert len({s["text"] for s in scenarios}) == 1
    assert len({s["ask_form"] for s in scenarios}) == 3
    assert all(s["answer"]["value"] == 60 for s in scenarios)
    contact, = (r for r in history.values() if r.get("resolves") == "rev-1dead7cfd65c494a")
    assert scenarios[-1]["premise_review_ids"] == [
        scenarios[0]["premise_review_ids"][0], contact["replacement_review_id"]
    ]
    assert scenarios[-1]["verification"]["expected_exact"] == "60"
    assert review_replay(curated, current)["status"] in {"current", "machine_reconfirmed"}

    # Keep each verified variation and supplier link when a role changes
    # form. The two logical examples have each been renewed twice.
    logic = [g for g in replacements if g["target_ask"] == "ask/calculation-logic"]
    assert len(logic) == 2
    suppliers = set()
    migrated = []
    for old in history.values():
        prior = old.get("ask_scenario") or {}
        if not old.get("replacement_review_id") or not prior.get("target_ask", "").startswith("ask/calculation-"):
            continue
        fresh = by_original[old["replacement_review_id"]]
        after = fresh["ask_scenario"]
        if prior["ask_form"] == after["ask_form"] or prior["target_ask"] == "ask/calculation-mechanical":
            continue
        assert prior["text"] == after["text"]
        assert after["premise_review_ids"] == [personal_links.get(i, i) for i in prior["premise_review_ids"]]
        if prior["target_ask"] == "ask/calculation-logic":
            supplier, = after["premise_review_ids"]
            suppliers.add(supplier)
            assert after["verification"]["expected"] == prior["answer"]["value"] == "no"
            removal, = after["verification"]["removals"]
            assert removal["status"] in {"declined", "lost_reader"}
        if fresh.get("resolves"):
            assert prior["target_ask"] == "ask/calculation-logic"
            continue
        migrated.append(fresh)
        for field in ("expected", "expected_exact", "expected_assumptions", "expected_structured"):
            assert after["verification"][field] == prior["verification"][field]
        assert [c["status"] for c in after["verification"]["removals"]] == [
            c["status"] for c in prior["verification"]["removals"]
        ]
        assert review_replay(curated, fresh)["status"] in {"current", "machine_reconfirmed"}
    assert len(suppliers) == 2
    assert len(migrated) == 17

    checked_forms = _check_form_verifications(curated, by_original)
    renewed = [g for g in replacements if g is not modal and g["canonical_review_id"] not in checked_forms
               and not g["target_ask"].startswith("ask/calculation-")]
    assert len(renewed) == 5
    for group in renewed:
        old = history[group["canonical_review_id"]]
        fresh = history[old["replacement_review_id"]]
        assert fresh["updates_review_id"] == old["resolves"]
        for key in ("target_ask", "text"):
            assert fresh["ask_scenario"][key] == old["ask_scenario"][key]
        assert review_replay(curated, fresh)["status"] in {"current", "machine_reconfirmed"}
    # Linking the unlinked plural `portraits` -> `portrait` normalized the
    # collection lemma in rev-a060a16b70f2455d while keeping its active group
    # and exact answer intact.
    old_portraits, = [r for r in history.values() if r.get("resolves") == "rev-a060a16b70f2455d"]
    fresh_portraits = history[old_portraits["replacement_review_id"]]
    assert old_portraits["review_status"] == "resolved"
    assert fresh_portraits["origin"] == "verification" and not fresh_portraits.get("updates_review_id")
    assert fresh_portraits["ask_scenario"]["text"] == old_portraits["ask_scenario"]["text"]
    assert old_portraits["ask_scenario"]["query"]["collection"] == "portraits"
    assert curated.registry.plural_to_singular["portraits"] == "portrait"
    assert fresh_portraits["ask_scenario"]["query"] == {
        **old_portraits["ask_scenario"]["query"],
        "collection": "portrait",
    }
    assert fresh_portraits["ask_scenario"]["answer"]["value"] == old_portraits["ask_scenario"]["answer"]["value"]
    assert review_replay(curated, fresh_portraits)["status"] in {"current", "machine_reconfirmed"}
    # +1 retired ask group for retired ask/process-part-remainder-how-long-word-index.
    assert evidence["summary"]["retired_group_count"] == 4 + len(scoped) + len(moved) + len(replacements)
    assert "arithmetic/comparison-repeated-predicate-multiple-auxiliary" not in premise_evidence["targets"]


def test_old_positive_is_machine_reconfirmed_and_query_drift_regresses(
    curated, tmp_path: Path
) -> None:
    candidate = generate_ask_scenario(
        curated,
        ask_id="ask/how-old-is",
        seed=732,
        scenario_mode="ask_only",
    )
    project = replace(curated, root=tmp_path)
    append_review(project, _review(candidate, fingerprint="old-fingerprint"))
    assert ask_review_evidence(project)["groups"][0]["replay_status"] == (
        "machine_reconfirmed"
    )

    legacy_project = replace(curated, root=tmp_path / "legacy-policy")
    append_review(
        legacy_project,
        _review(
            candidate,
            fingerprint="old-fingerprint",
            query={
                key: value
                for key, value in candidate.query.items()
                if not key.startswith("evidence_")
            },
        ),
    )
    assert ask_review_evidence(legacy_project)["groups"][0][
        "replay_status"
    ] == "machine_reconfirmed"

    drifted_project = replace(curated, root=tmp_path / "drifted")
    append_review(
        drifted_project,
        _review(
            candidate,
            fingerprint=project.registry.fingerprint,
            query={**candidate.query, "entity": "someone-else"},
        ),
    )
    group = ask_review_evidence(drifted_project)["groups"][0]
    assert group["replay_status"] == "regressed"
    assert group["replay_detail"] == "the normalized query changed"
    assert ask_review_evidence(drifted_project)["summary"]["action_count"] == 1


def test_random_ask_generation_prefers_the_least_human_validated_target(
    curated, monkeypatch
) -> None:
    from rulekit.generation import ask_generation

    counts = {
        item.id: 10 for item in list_ask_availability(curated) if item.supported
    }
    counts["ask/how-old-is"] = 0
    monkeypatch.setattr(
        ask_generation,
        "ask_review_target_counts",
        lambda _project: counts,
    )

    candidate = generate_ask_scenario(
        curated,
        seed=733,
        scenario_mode="ask_only",
    )

    assert candidate.target_ask == "ask/how-old-is"


def test_designer_exposes_attention_archive_and_evidence_routes() -> None:
    router = build_router(ServerState(CURATED))
    routes = {(route.path, frozenset(route.methods)) for route in router.routes}
    assert ("/api/generation/review-evidence", frozenset({"GET"})) in routes

    script = Path("src/rulekit/server/static/app.js").read_text()
    assert '"Needs attention"' in script
    assert '"Validated coverage"' in script
    assert '"Evidence archive"' in script
    assert '"Current regression"' in script
    markup = Path("src/rulekit/server/static/index.html").read_text()
    assert 'value="validated_premises"' in markup
    assert 'value="least_validated_rule"' in markup


def test_history_filters_action_items_and_archive_is_paginated(
    curated, tmp_path: Path
) -> None:
    candidate = generate_ask_scenario(
        curated,
        ask_id="ask/how-old-is",
        seed=734,
        scenario_mode="ask_only",
    )
    project = replace(curated, root=tmp_path)
    append_review(
        project,
        _review(candidate, fingerprint=project.registry.fingerprint),
    )
    invalid = _review(candidate, fingerprint=project.registry.fingerprint)
    append_review(project, invalid.model_copy(update={"verdict": "invalid"}))

    state = ServerState(CURATED)
    state.project = project
    router = build_router(state)
    endpoint = next(
        route.endpoint
        for route in router.routes
        if route.path == "/api/generation/history"
    )

    attention = endpoint(limit=100, offset=0, view="attention")
    assert attention["total"] == 1
    assert attention["reviews"][0]["verdict"] == "invalid"

    first_page = endpoint(limit=1, offset=0, view="archive")
    second_page = endpoint(limit=1, offset=1, view="archive")
    assert first_page["total"] == 2
    assert len(first_page["reviews"]) == len(second_page["reviews"]) == 1
    assert first_page["reviews"][0]["id"] != second_page["reviews"][0]["id"]
    assert first_page["reviews"][0]["source_ref"]["kind"] == "ask"
    assert first_page["reviews"][0]["source_ref"]["label"] == "ask/how-old-is"


def test_valid_verdict_with_a_defect_stays_actionable_and_is_not_evidence(
    curated, tmp_path: Path
) -> None:
    candidate = generate_ask_scenario(
        curated,
        ask_id="ask/how-old-is",
        seed=735,
        scenario_mode="ask_only",
    )
    project = replace(curated, root=tmp_path)
    review = _review(candidate, fingerprint=project.registry.fingerprint)
    appended = append_review(
        project,
        review.model_copy(
            update={
                "defects": [
                    ReviewDefect(
                        kind="sentence_ungrammatical",
                        attachment=PremiseAttachment(kind="sentence"),
                    )
                ]
            }
        ),
    )

    evidence = ask_review_evidence(project)
    assert evidence["summary"]["valid_count"] == 1
    assert evidence["summary"]["clean_valid_count"] == 0
    assert evidence["summary"]["action_count"] == 1
    assert evidence["groups"][0]["canonical_review_id"] is None
    assert evidence["groups"][0]["replay_status"] == "unvalidated"

    state = ServerState(CURATED)
    state.project = project
    endpoint = next(
        route.endpoint
        for route in build_router(state).routes
        if route.path == "/api/generation/history"
    )
    attention = endpoint(limit=100, offset=0, view="attention")
    assert [row["id"] for row in attention["reviews"]] == [appended["id"]]


def _validated_premise_project(curated, tmp_path: Path, *, defects=None):
    copy2(CURATED / "generation.yaml", tmp_path / "generation.yaml")
    project = replace(curated, root=tmp_path)
    candidate = generate_candidate(
        curated,
        rule_id="arithmetic/stated-age",
        seed=123,
        locked_bindings={"n": "2 years"},
    ).to_json()
    evidence = PremiseReviewEvidence(
        target_status=candidate["target_status"],
        target_bindings=candidate["target_bindings"],
        actual_rule_ids=candidate["actual_rule_ids"],
        facts=candidate["facts"],
        collisions=candidate["collisions"],
        deficiencies=candidate["deficiencies"],
    )
    review = append_review(
        project,
        ReviewRecord(
            candidate_id=candidate["id"],
            review_kind="premise",
            sentence=candidate["sentence"],
            target_rule=candidate["target_rule"],
            premise_evidence=evidence,
            seed=candidate["seed"],
            registry_fingerprint=candidate["registry_fingerprint"],
            verdict="valid",
            requested_bindings=candidate["requested_bindings"],
            defects=defects or [],
            interpretation_judgment="correct",
            result_judgment="correct_facts",
            naturalness="preferred",
        ),
    )
    return project, candidate, review


def _append_valid_premise(project, candidate):
    evidence = PremiseReviewEvidence(
        target_status=candidate["target_status"],
        target_bindings=candidate["target_bindings"],
        actual_rule_ids=candidate["actual_rule_ids"],
        facts=candidate["facts"],
        collisions=candidate["collisions"],
        deficiencies=candidate["deficiencies"],
    )
    return append_review(
        project,
        ReviewRecord(
            candidate_id=candidate["id"],
            review_kind="premise",
            sentence=candidate["sentence"],
            target_rule=candidate["target_rule"],
            premise_evidence=evidence,
            seed=candidate["seed"],
            registry_fingerprint=project.registry.fingerprint,
            verdict="valid",
            requested_bindings=candidate["requested_bindings"],
            interpretation_judgment="correct",
            result_judgment="correct_facts",
            naturalness="preferred",
        ),
    )


def test_defective_valid_premise_is_not_replayed_or_reused(
    curated, tmp_path: Path
) -> None:
    project, _candidate, review = _validated_premise_project(
        curated,
        tmp_path,
        defects=[
            ReviewDefect(
                kind="sentence_ungrammatical",
                attachment=PremiseAttachment(kind="sentence"),
            )
        ],
    )

    assert review["verdict"] == "valid"
    evidence = premise_review_evidence(project)
    assert evidence["summary"]["valid_count"] == 1
    assert evidence["summary"]["clean_valid_count"] == 0
    assert evidence["summary"]["action_count"] == 1
    assert evidence["groups"][0]["canonical_review_id"] is None
    assert validated_premise_candidates(project) == []


def test_valid_premise_is_grouped_and_exactly_replayed(
    curated, tmp_path: Path
) -> None:
    project, candidate, review = _validated_premise_project(curated, tmp_path)

    evidence = premise_review_evidence(project)

    assert evidence["summary"] == {
        "review_count": 1,
        "valid_count": 1,
        "clean_valid_count": 1,
        "action_count": 0,
        "group_count": 1,
        "validated_group_count": 1,
        "regressed_group_count": 0,
        "retired_group_count": 0,
        "target_count": 1,
    }
    group = evidence["groups"][0]
    assert group["target_rule"] == "arithmetic/stated-age"
    assert group["canonical_review_id"] == review["id"]
    assert group["replay_status"] == "current"
    replayed = validated_premise_candidates(project)
    assert len(replayed) == 1
    assert replayed[0]["sentence"] == candidate["text"]

    resolve_review(project, review["id"], "confirmed fixed")
    resolved_evidence = premise_review_evidence(project)
    assert resolved_evidence["summary"]["validated_group_count"] == 1
    assert resolved_evidence["summary"]["retired_group_count"] == 0


def test_resolving_regressed_reviews_retires_signature_without_hiding_open_regressions(
    curated, tmp_path: Path
) -> None:
    # Ask lifecycle: regressed -> retired after resolution -> regressed again if a
    # new unresolved failing review arrives on the same signature.
    ask_candidate = generate_ask_scenario(
        curated,
        ask_id="ask/how-old-is",
        seed=732,
        scenario_mode="ask_only",
    )
    ask_project = replace(curated, root=tmp_path / "ask-retired")
    first_ask = append_review(
        ask_project,
        _review(
            ask_candidate,
            fingerprint=ask_project.registry.fingerprint,
            query={**ask_candidate.query, "entity": "someone-else"},
            naturalness="preferred",
        ),
    )
    before_resolve = ask_review_evidence(ask_project)
    assert before_resolve["groups"][0]["replay_status"] == "regressed"
    assert before_resolve["summary"]["regressed_group_count"] == 1
    assert before_resolve["summary"]["retired_group_count"] == 0
    assert before_resolve["summary"]["group_count"] == 1
    assert before_resolve["summary"]["action_count"] == 1

    resolve_review(ask_project, first_ask["id"], "Superseded by updated ask contract.")
    retired_ask = ask_review_evidence(ask_project)
    assert retired_ask["summary"]["regressed_group_count"] == 0
    assert retired_ask["summary"]["retired_group_count"] == 1
    assert retired_ask["summary"]["group_count"] == 0
    assert retired_ask["summary"]["action_count"] == 0
    assert retired_ask["summary"]["target_count"] == 0
    assert retired_ask["targets"] == {}
    retired_group = retired_ask["groups"][0]
    assert retired_group["replay_status"] == "retired"
    assert retired_group["replay_detail"] == "the normalized query changed"
    assert retired_group["resolution_note"] == "Superseded by updated ask contract."
    assert len(read_review_history(ask_project, limit=100)) == 1

    # A fresh unresolved failing review in the same signature must surface as regressed.
    second_ask = append_review(
        ask_project,
        _review(
            ask_candidate,
            fingerprint=ask_project.registry.fingerprint,
            query={**ask_candidate.query, "entity": "another-person"},
            naturalness="acceptable",
        ),
    )
    reopened_ask = ask_review_evidence(ask_project)
    assert reopened_ask["summary"]["regressed_group_count"] == 1
    assert reopened_ask["summary"]["retired_group_count"] == 0
    assert reopened_ask["summary"]["group_count"] == 1
    assert reopened_ask["summary"]["action_count"] == 1
    assert reopened_ask["groups"][0]["replay_status"] == "regressed"
    assert reopened_ask["groups"][0]["canonical_review_id"] == second_ask["id"]

    # Premise lifecycle: regressed -> retired after resolution -> current again once
    # a passing review is recorded on the same signature.
    prem_dir = tmp_path / "premise-retired"
    prem_dir.mkdir()
    copy2(CURATED / "generation.yaml", prem_dir / "generation.yaml")
    prem_project = replace(curated, root=prem_dir)
    candidate = generate_candidate(
        curated,
        rule_id="arithmetic/stated-age",
        seed=123,
        locked_bindings={"n": "2 years"},
    ).to_json()
    drifted_facts = deepcopy(candidate["facts"])
    drifted_facts[0]["fields"] = {**drifted_facts[0]["fields"], "value": 999}
    drifted_premise = append_review(
        prem_project,
        ReviewRecord(
            candidate_id=candidate["id"],
            review_kind="premise",
            sentence=candidate["sentence"],
            target_rule=candidate["target_rule"],
            seed=candidate["seed"],
            generation_mode=candidate["generation_mode"],
            requested_bindings=candidate["requested_bindings"],
            registry_fingerprint=prem_project.registry.fingerprint,
            verdict="valid",
            naturalness="preferred",
            premise_evidence=PremiseReviewEvidence(
                target_status=candidate["target_status"],
                target_bindings=candidate["target_bindings"],
                actual_rule_ids=candidate["actual_rule_ids"],
                facts=drifted_facts,
                collisions=candidate["collisions"],
                deficiencies=candidate["deficiencies"],
            ),
        ),
    )
    assert premise_review_evidence(prem_project)["groups"][0]["replay_status"] == "regressed"
    resolve_review(prem_project, drifted_premise["id"], "Retired after rule contract change.")
    retired_prem = premise_review_evidence(prem_project)
    assert retired_prem["summary"]["regressed_group_count"] == 0
    assert retired_prem["summary"]["retired_group_count"] == 1
    assert retired_prem["summary"]["group_count"] == 0
    assert retired_prem["summary"]["action_count"] == 0
    assert retired_prem["summary"]["target_count"] == 0
    assert retired_prem["groups"][0]["replay_status"] == "retired"
    assert retired_prem["groups"][0]["resolution_note"] == "Retired after rule contract change."
    assert validated_premise_candidates(prem_project) == []
    assert len(read_review_history(prem_project, limit=100)) == 1

    # Recording a fresh passing review on the same signature restores active coverage.
    fresh_premise = append_review(
        prem_project,
        ReviewRecord(
            candidate_id=candidate["id"],
            review_kind="premise",
            sentence=candidate["sentence"],
            target_rule=candidate["target_rule"],
            seed=candidate["seed"],
            generation_mode=candidate["generation_mode"],
            requested_bindings=candidate["requested_bindings"],
            registry_fingerprint=prem_project.registry.fingerprint,
            verdict="valid",
            naturalness="acceptable",
            premise_evidence=PremiseReviewEvidence(
                target_status=candidate["target_status"],
                target_bindings=candidate["target_bindings"],
                actual_rule_ids=candidate["actual_rule_ids"],
                facts=candidate["facts"],
                collisions=candidate["collisions"],
                deficiencies=candidate["deficiencies"],
            ),
        ),
    )
    restored = premise_review_evidence(prem_project)
    assert restored["summary"]["validated_group_count"] == 1
    assert restored["summary"]["retired_group_count"] == 0
    assert restored["summary"]["group_count"] == 1
    assert restored["groups"][0]["replay_status"] == "current"
    assert restored["groups"][0]["canonical_review_id"] == fresh_premise["id"]


def test_validated_premise_mode_generates_an_answered_ask(
    curated, tmp_path: Path
) -> None:
    project, candidate, review = _validated_premise_project(curated, tmp_path)

    scenario = generate_ask_scenario(
        project,
        ask_id="ask/how-old-is",
        seed=1,
        scenario_mode="validated_premises",
        max_search_attempts=20,
    )

    assert scenario.scenario_mode == "validated_premises"
    assert scenario.target_ask == "ask/how-old-is"
    assert scenario.answer["committed"] is True
    assert scenario.answer["value"] == 2.0
    assert scenario.premises[0]["validated_review_id"] == review["id"]
    assert scenario.premises[0]["sentence"] == candidate["text"]


def test_validated_rate_premise_preserves_modal_verb_and_duration(
    curated, tmp_path: Path
) -> None:
    copy2(CURATED / "generation.yaml", tmp_path / "generation.yaml")
    project = replace(curated, root=tmp_path)
    candidate = generate_candidate(
        curated,
        rule_id="arithmetic/periodic-rate-every-span",
        seed=101,
        locked_bindings={
            "who": "the guardian",
            "aux": "should",
            "verb": "buy",
            "item": "8 pears",
            "freq": "every",
            "span": "90 years",
        },
    ).to_json()
    review = _append_valid_premise(project, candidate)

    # A prescriptive premise cannot silently become a past factual question.
    # The ordinary do-support ask has no compatible surface for `should`, so
    # this evidence/ask pairing is unavailable rather than sampling `did`.
    with pytest.raises(GenerationError, match="after 0 deterministic checks"):
        generate_ask_scenario(
            project,
            ask_id="ask/how-many-rate-span",
            seed=2,
            scenario_mode="validated_premises",
        )

    scenario = generate_ask_scenario(
        project,
        ask_id="ask/how-many-rate-span-modal",
        seed=2,
        scenario_mode="validated_premises",
    )

    assert scenario.query["entity"] == "guardian"
    assert scenario.query["measure"] == "pear"
    assert scenario.query["verb"] == "buy"
    assert scenario.query["span_unit"] == "year"
    assert float(scenario.query["span_value"]) == 90
    assert scenario.question == "How many pears should the guardian buy in 90 years?"
    assert scenario.answer["committed"] is True
    assert scenario.answer["value"] == 8
    assert scenario.premises[0]["validated_review_id"] == review["id"]


def test_validated_frontier_counts_targets_consumers_and_premise_families(
    curated, tmp_path: Path
) -> None:
    project, _candidate, _premise_review = _validated_premise_project(
        curated, tmp_path
    )
    scenario = generate_ask_scenario(
        project,
        ask_id="ask/how-old-is",
        seed=1,
        scenario_mode="validated_premises",
    )
    ask_review = _review(scenario, fingerprint=project.registry.fingerprint)
    append_review(project, ask_review)

    assert ask_review_target_counts(
        project, scenario_mode="ask_only"
    ) == {}
    assert ask_review_target_counts(
        project, scenario_mode="validated_premises"
    ) == {"ask/how-old-is": 1}
    assert ask_review_consumer_counts(
        project, scenario_mode="validated_premises"
    ) == {"single-entity": 1}
    assert validated_premise_rule_usage_counts(project) == {
        "arithmetic/stated-age": 1
    }
    assert ask_review.ask_scenario is not None
    assert ask_review.ask_scenario.premise_review_ids == [
        scenario.premises[0]["validated_review_id"]
    ]


def test_validated_premise_mode_prefers_dimension_specific_age_ask(
    curated, tmp_path: Path
) -> None:
    project, candidate, review = _validated_premise_project(curated, tmp_path)

    scenario = generate_ask_scenario(
        project,
        seed=7629922040354526,
        scenario_mode="validated_premises",
        max_search_attempts=48,
    )

    assert scenario.target_ask in {
        "ask/how-old-is",
        "ask/how-many-years-old-is",
    }
    assert " was " in f" {scenario.question.casefold()} "
    assert "own" not in scenario.question.casefold()
    assert scenario.query["consumer"] == "single-entity"
    assert (
        scenario.query["entity"]
        == scenario.premises[0]["facts"][0]["fields"]["entity"]
    )
    assert scenario.query["measure"] == "year"
    assert scenario.query["verb"] == "be"
    assert scenario.answer["committed"] is True
    assert scenario.premises[0]["validated_review_id"] == review["id"]
    assert scenario.premises[0]["sentence"] == candidate["text"]


def test_validated_premise_mode_ranks_relevant_evidence_before_pool_bound(
    curated, tmp_path: Path, monkeypatch
) -> None:
    project, _candidate, review = _validated_premise_project(curated, tmp_path)
    relevant = validated_premise_candidates(project)[0]
    decoys = [
        {
            **relevant,
            "validated_review_id": f"decoy-{index:02d}",
            "sentence": f"Decoy {index}.",
            "text": f"Decoy {index}.",
            "facts": [
                {
                    "kind": "Relation",
                    "fields": {
                        "subject": f"decoy-{index}",
                        "standard": "other",
                        "measure": "year",
                        "verb": "be",
                        "factor": 1.0,
                        "offset": 2.0,
                    },
                }
            ],
        }
        for index in range(24)
    ]
    monkeypatch.setattr(
        ask_generation,
        "validated_premise_candidates",
        lambda _project: [*decoys, relevant],
    )

    scenario = generate_ask_scenario(
        project,
        ask_id="ask/how-old-is",
        seed=1,
        scenario_mode="validated_premises",
        max_search_attempts=1,
    )

    assert scenario.search_attempts == 1
    assert scenario.premises[0]["validated_review_id"] == review["id"]


def test_premise_generation_can_prioritize_the_least_validated_rule(
    curated, tmp_path: Path
) -> None:
    project, _candidate, _review = _validated_premise_project(curated, tmp_path)

    selection = choose_exploration_target(
        project,
        seed=88,
        objective="least_validated_rule",
    )

    assert selection.rule_id != "arithmetic/stated-age"
    assert selection.objective == "least_validated_rule"


def test_premise_contract_drift_stays_visible_beside_healthy_coverage(
    curated, tmp_path: Path
) -> None:
    project, _candidate, review = _validated_premise_project(curated, tmp_path)
    changed = review["premise_evidence"]
    changed["facts"][0]["fields"]["value"] = 999
    # An independent bad snapshot does not supersede the healthy original.
    drifted = append_review(
        project,
        ReviewRecord.model_validate(
            {
                key: value
                for key, value in {**review, "premise_evidence": changed}.items()
                if key not in {"id", "project", "timestamp"}
            }
        ),
    )

    groups = premise_review_evidence(project)["groups"]
    assert groups[0]["canonical_review_id"] == review["id"]
    assert groups[0]["replay_status"] in {"current", "machine_reconfirmed"}
    assert review_replay(project, drifted)["status"] == "regressed"


def test_replay_accepts_only_declared_empty_projections():
    old = {"type": "BatchEvidence", "fields": {"entity": "mira"}}

    def accepts(**fields):
        current = dict(old, fields={**old["fields"], **fields})
        return _reviewed_facts_match([current], [old])

    assert accepts(site="", site_relation="", placement="")
    assert not accepts(site="garden")
    assert not accepts(unknown="")
    assert not accepts(entity="ava")


@pytest.mark.parametrize("ask_id", [
    rid for rid, (kind, _) in approved("logic-generation").items() if kind == "verdict"
])
def test_replay_aligned_logic_premises(tmp_path, ask_id):
    """A replay must use recorded identities, including the intermediate agent."""
    source = load_project(Path("projects/scratch"))
    copy2(source.root / "generation.yaml", tmp_path / "generation.yaml")
    project = replace(source, root=tmp_path)
    example = generate_ask_scenario(project, ask_id=ask_id, seed=29, scenario_mode="answerable")
    recorded = [_append_valid_premise(project, row)["id"] for row in example.premises]
    actual = generate_ask_scenario(project, ask_id=ask_id, seed=47, scenario_mode="validated_premises")
    assert [p["validated_review_id"] for p in actual.premises] == recorded
    assert actual.query == example.query
    assert actual.answer["value"] == example.answer["value"]
    assert actual.minimal


def test_reviewed_class_and_event_cannot_use_different_witnesses(tmp_path):
    source = load_project(Path("projects/scratch"))
    copy2(source.root / "generation.yaml", tmp_path / "generation.yaml")
    project = replace(source, root=tmp_path)
    for rule, name in [("logic/ground-verbal", "Mira"), ("logic/ground-copular-is", "Nora")]:
        row = generate_candidate(project, rule_id=rule, seed=17, locked_bindings={"subj": name})
        _append_valid_premise(project, row.to_json())
    with pytest.raises(GenerationError, match="no complete aligned evidence"):
        generate_ask_scenario(project, ask_id="ask/logic-ambiguous-verbal", interpretation="existential",
                              scenario_mode="validated_premises", seed=17)


@pytest.mark.parametrize("suffix,restrictions", [
    ("indefinite-has", {"pred": "ticket"}),
    ("group-activity", {"action": "carried", "object": "piano", "article": "a"}),
    ("individual-frequency", {"freq": "regularly"}),
    ("plural-verbal", {}), ("plural-frequency-verbal", {"freq": "usually"}),
    ("plural-copular", {}), ("plural-frequency-copular", {"freq": "usually"}),
    ("plural-negative-copular", {}), ("plural-negative-verbal", {}),
    ("plural-location", {"p": "in Lima"}), ("plural-possession", {"p": "tickets"}),
    ("plural-weekday", {"period": "Fridays"}), ("plural-recurring", {"period": "week"}),
    ("verbal", {}), ("frequency", {"freq": "usually"}),
    ("recurring", {"period": "week"}), ("weekday", {"period": "Fridays"}),
    ("frequency-weekday", {"freq": "usually", "period": "Fridays"}),
])
def test_confirmed_readings_replay_independently(tmp_path, suffix, restrictions):
    from rulekit.generation.workbench import build_review_record_from_candidate

    source = load_project(Path("projects/scratch"))
    copy2(source.root / "generation.yaml", tmp_path / "generation.yaml")
    project = replace(source, root=tmp_path)
    target = f"ask/logic-ambiguous-{suffix}"
    bindings = {"cls": "teacher", **restrictions}
    if suffix == "group-activity":
        bindings = restrictions
    elif suffix.startswith("plural-"):
        bindings.update(cls="teachers", p=restrictions.get("p", "friendly"))
        if suffix.endswith("verbal") or "period" in restrictions:
            bindings.update(v="visit", p="museums")
    elif suffix != "indefinite-has":
        bindings.update(v="visits", p="museums")
    rule = next(a for a in source.registry.asks if a.id == target)
    choices = [option.id for option in rule.interpretations]

    def sample(choice, mode):
        return generate_ask_scenario(
            project, ask_id=target, seed=29, scenario_mode=mode, interpretation=choice,
            locked_bindings=bindings,
        )

    for index, reading in enumerate(choices):
        other = choices[index - 1]
        if index:
            # A reviewed witness for the first choice is insufficient for the second.
            with pytest.raises(GenerationError, match="no complete aligned evidence"):
                sample(reading, "validated_premises")
        for mode in ("answerable", "validated_premises", "ask_only", "missing_evidence"):
            candidate = sample(reading, mode)
            if mode == "answerable":
                recorded = [_append_valid_premise(project, row)["id"] for row in candidate.premises]
            if mode == "validated_premises":
                assert [row["validated_review_id"] for row in candidate.premises] == recorded
            record = build_review_record_from_candidate(candidate.to_json(), verdict="valid")
            review = append_review(project, record)
            assert review_replay(project, review)["status"] == "current"
            scenario = retest_saved_review(project, review["id"])["draft"]["ask_scenario"]
            assert scenario["interpretation"] == reading
            assert scenario["query"] == candidate.query
            assert scenario["answer"]["value"] == candidate.answer["value"]
            changed = dict(review, ask_scenario=dict(review["ask_scenario"], interpretation=other))
            assert review_replay(project, changed)["status"] == "regressed"
            with pytest.raises(ValueError, match="confirmed answer"):
                AskScenarioReviewEvidence.model_validate(changed["ask_scenario"])
    assert ask_review_evidence(project)["summary"]["validated_group_count"] == 4 * len(choices)


def test_review_reports_match_and_fact_changes_independently(curated, tmp_path):
    project, candidate, record = _validated_premise_project(curated, tmp_path)
    original = deepcopy(record)
    evidence = original["premise_evidence"]
    evidence["actual_rule_ids"] = []
    replay = review_replay(project, original)
    assert replay["status"] == "regressed"
    assert "Additional matches" in replay["detail"] and "Recorded facts preserved" in replay["detail"]
    prior = evidence["facts"][0]
    prior["scope"]["perspective"] = "future"
    changed = review_replay(project, original)
    assert "New evidence" in changed["detail"] and "Missing evidence" in changed["detail"]
    assert "Additional matches" in changed["detail"] and "preserved" not in changed["detail"]
    assert not _reviewed_facts_match(candidate["facts"], evidence["facts"])
    del prior["scope"]
    assert _reviewed_facts_match(candidate["facts"], evidence["facts"])
    assert not _reviewed_facts_match(candidate["facts"], evidence["facts"] * 2)


def test_reviewed_scenario_joins_by_identity_before_the_solver(curated, tmp_path):
    """Two instances of one reviewed structure can have different owners."""
    from rulekit.generation.sample import promote_reading_candidate

    copy2(CURATED / "generation.yaml", tmp_path / "generation.yaml")
    project = replace(curated, root=tmp_path)

    def record(rule, text):
        candidate = promote_reading_candidate(project, rule_id=rule, sentence=text)
        assert candidate.clean_reading and candidate.target_status == "matched"
        return _append_valid_premise(project, candidate.to_json())["id"]

    target = "ask/minimum-goal-with-carried-shortfall-must"
    goal = record("arithmetic/owned-performance-goal", "Sam's daily goal is 36 situps.")
    observation = "arithmetic/fronted-completed-performance"
    record(observation, "On Tuesday, Alex did 8 situps.")
    options = dict(ask_id=target, seed=17, scenario_mode="validated_premises", max_search_attempts=1)
    with pytest.raises(GenerationError, match="incompatible athlete") as error:
        generate_ask_scenario(project, **options)
    report, = error.value.diagnostics
    assert report["used"] == 0 and not report["exhausted"]
    assert report["failures"][0]["stage"] == "review join"
    actual = record(observation, "On Tuesday, Sam did 8 situps.")
    record(observation, "On Tuesday, Alex did 15 situps.")
    example = generate_ask_scenario(project, **options)
    assert [p["validated_review_id"] for p in example.premises] == [goal, actual]
    assert example.search_attempts == 1 and example.answer["value"] == 64
    assert "Wednesday" in example.question
    assert example.minimal
