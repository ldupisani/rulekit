"""Calculation generation is authoring evidence, never a solver input."""

from collections import Counter
from dataclasses import replace
import json
from pathlib import Path
from shutil import copy2

import pytest

from rulekit.data.project import load_project
from rulekit.generation import (
    GenerationError,
    generate_ask_scenario,
    generate_candidate,
    list_ask_availability,
    list_rule_availability,
)
from rulekit.generation.calculations import ask_availability
from rulekit.generation.review_coverage import review_evidence
from rulekit.generation.reviews import (
    append_review,
    ask_review_signature,
    replay_ask_review,
    replay_premise_review,
)
from rulekit.generation.rule_explorer import ExploreIndex
from rulekit.generation.workbench import build_review_record_from_candidate
from rulekit.kernel.engine import solve
from rulekit.server.api import AskGenerationBody, ServerState, build_router


@pytest.fixture(scope="module")
def curated():
    return load_project(Path("projects/curated"))


@pytest.fixture
def project(curated, tmp_path):
    copy2(curated.root / "generation.yaml", tmp_path / "generation.yaml")
    return replace(curated, root=tmp_path)


def form(project, family, operation, scope):
    row = next(a for a in ask_availability(project) if a.id == "ask/calculation-" + family)
    (selected,) = [f for f in row.forms if (f["operation"], f["scope"]) == (operation, scope)]
    return dict(ask_id=row.id, ask_form=selected["id"])


def generate(project, family, operation, scope="declared", seed=11, mode="answerable", **options):
    return generate_ask_scenario(
        project, **form(project, family, operation, scope), scenario_mode=mode, seed=seed, **options
    )


def approved(project, row):
    record = build_review_record_from_candidate(json.loads(json.dumps(row)), verdict="valid")
    return append_review(project, record)


def test_all_declaration_types_are_replayable_with_their_own_context(curated):
    kinds = set().union(*curated.registry.notation.sources.values())
    rows = [r for r in list_rule_availability(curated) if r.id.startswith("calculation/")]
    assert len(rows) == len(kinds) == 99
    for row in rows:
        assert row.supported
        for seed in [4, 81]:
            case = generate_candidate(curated, rule_id=row.id, seed=seed)
            assert case.clean_reading and case.target_source, row.id
            assert bool(case.context_before) == (row.generation == "contextual")
            owned = [fact for fact in case.facts if fact["source"] == row.id]
            assert len(owned) == 1 and not owned[0]["scope"]["assumption"]
            assert owned[0]["sentence"] == len(case.context_before)
            assert any(hit.rule_id == row.id and not hit.shadowed for hit in case.actual_matches)


BATCHES = [
    "text statistics relative integer expression radix rational arrange",
    "geometry conversion coordinates civil clock pace",
    "mechanical chemical profile physicalState",
    "invoice scale measured finance",
    "sets overlap probability logic frequency",
    "algebra calculus groups topology",
    "mathematics",
]


@pytest.mark.parametrize("batch", BATCHES)
def test_scoped_round_trips(curated, batch):
    rows = {a.id: a for a in list_ask_availability(curated)}
    reg = curated.registry
    assert set(" ".join(BATCHES).split()) == set(reg.notation.readers)
    for family in batch.split():
        reader = reg.notation.readers[family]
        row = rows[reader.id]
        assert row.forms and row.supports("answerable")
        for surface in row.forms:
            for seed in [4, 81]:
                for mode in surface["supported_modes"]:
                    if mode == "validated_premises":
                        continue
                    sample = generate_ask_scenario(
                        curated,
                        ask_id=row.id,
                        ask_form=surface["id"],
                        scenario_mode=mode,
                        seed=seed,
                    )
                    actual = solve(sample.text, reg, retain_ask=True)
                    hit = actual.matched_ask(reg)
                    assert hit and (hit[0].id, hit[0].question_form) == (reader.id, surface["id"])
                    assert sample.target_source and sample.query == hit[1]
                    assert (
                        json.loads(json.dumps(sample.to_json()))["answer"].get("structured")
                        == actual.answer.structured
                    )
                    assert sample.answer.get("exact_value") == actual.answer.exact_value
                    assert sample.search_attempts <= 48
                    if mode == "answerable":
                        assert actual.answer.committed and actual.answer.proof and sample.minimal
                        assert all(r["target_status"] == "matched" for r in sample.premises)
                        assert not any(r.get("validated_review_id") for r in sample.premises)
                    elif mode == "missing_evidence":
                        assert not actual.answer.committed and not actual.answer.clarification
                    else:
                        assert not sample.premises and sample.text == sample.question
                        if surface["clarification"]:
                            assert (
                                not actual.answer.committed
                                and actual.answer.clarification.selected is None
                            )


def test_owned_condition_is_not_a_reusable_assertion(curated):
    c = generate(curated, "geometry", "perimeter", "conditional")
    assert not c.premises and c.question_frame
    result = solve(c.text, curated.registry)
    (source,) = result.answer.proof.steps[-1].evidence
    assert source.provenance.assumption
    host = result.question_frame.core
    assert host and host != c.text.rstrip("?")
    assert not solve(host + "?", curated.registry).answer.committed
    assert not solve(
        c.text, curated.registry.without_rule("calculation/dimensions")
    ).answer.committed
    assert not solve(c.text, curated.registry.without_ask(c.target_ask)).answer.committed
    with pytest.raises(GenerationError):
        generate(curated, "geometry", "perimeter", "conditional", mode="validated_premises")
    with pytest.raises(GenerationError):
        generate(curated, "profile", "max", "inline")


def test_pinned_form_review_is_not_sibling_approval(project):
    cases = [generate(project, "statistics", op) for op in ("mean", "median", "mode")]
    rows = [approved(project, c.to_json()) for c in cases[:1]]
    review = rows[0]
    assert replay_ask_review(project, review)["status"] == "current"
    key = ask_review_signature(review)
    signatures = [
        ask_review_signature(
            build_review_record_from_candidate(c.to_json(), verdict="valid").model_dump()
        )
        for c in cases
    ]
    assert signatures[0] == key and len(set(signatures)) == 3
    other = generate(project, "statistics", "mean", seed=78)
    assert (
        ask_review_signature(
            build_review_record_from_candidate(other.to_json(), verdict="valid").model_dump()
        )
        == key
    )
    stale = dict(review, ask_scenario=dict(review["ask_scenario"], ask_form=cases[1].ask_form))
    assert replay_ask_review(project, stale)["status"] == "regressed"
    coverage = review_evidence(project)["ask_coverage"]
    row = next(r for r in coverage["rules"] if r["id"] == cases[0].target_ask)
    assert row["status"] == "partially_validated"
    assert [f["id"] for f in row["forms"] if f["validated_reviews"]] == [cases[0].ask_form]


def test_reviewed_sources_require_compatible_replayed_context(project):
    option = dict(family="mechanical", operation="force")
    mode = "validated_premises"
    with pytest.raises(GenerationError, match="replay-valid"):
        generate(project, **option, mode=mode)
    case = generate(project, **option)
    body, motion = case.premises
    second = approved(project, motion)
    assert replay_premise_review(project, second)["status"] == "current"
    # A reviewed dependent clause cannot supply a separate approval of its host.
    different = next(
        row
        for n in range(10)
        if (row := generate(project, **option, seed=n).premises[0])["sentence"] != body["sentence"]
    )
    approved(project, different)
    with pytest.raises(GenerationError, match="replay-valid"):
        generate(project, **option, mode=mode)
    first = approved(project, body)
    result = generate(project, **option, mode=mode)
    assert result.text == case.text
    assert [p["validated_review_id"] for p in result.premises] == [first["id"], second["id"]]
    assert result.text.count(body["sentence"]) == 1
    from rulekit.generation.composition import composition_coverage

    report = next(
        r for r in composition_coverage(project, case.target_ask) if r["form"] == case.ask_form
    )
    assert report["combinations"] == 1
    assert report["conflicts"]
    assert report["trials"][0]["answered"]
    assert report["trials"][0]["sources"] == [first["id"], second["id"]]


def test_structured_answer_replay_and_stale_form(project):
    case = generate(project, "coordinates", "midpoint", "inline")
    row = approved(project, case.to_json())
    assert replay_ask_review(project, row)["status"] == "current"
    assert row["ask_scenario"]["answer"]["structured"]
    row["ask_scenario"]["answer"]["structured"] = {}
    assert replay_ask_review(project, row)["status"] == "regressed"
    with pytest.raises(GenerationError):
        generate_ask_scenario(project, ask_id=case.target_ask, ask_form="missing", seed=1)
    with pytest.raises(GenerationError, match="budget"):
        generate(project, "statistics", "mean", max_search_attempts=1)


def test_ordinary_routes_and_explore(curated):
    endpoints = {r.path: r.endpoint for r in build_router(ServerState(curated.root)).routes}
    req = AskGenerationBody(
        **form(curated, "statistics", "mode", "declared"), scenario_mode="answerable", seed=12
    )
    drafts = endpoints["/api/generation/evidence-worklist"](ask_id=req.ask_id)
    assert len(drafts["drafts"]) == 8
    assert all(d["form_count"] == 5 for d in drafts["drafts"])
    assert all(path["ask"] == req.ask_id for path in drafts["paths"])
    coverage = endpoints["/api/generation/composition"](ask_id=req.ask_id)
    assert coverage["summary"]["trials"] == 15
    assert "verification" not in coverage["summary"]
    exhaustive = endpoints["/api/generation/composition"](ask_id=req.ask_id, exhaustive=True)
    assert exhaustive["summary"]["verification"]["documents"] > 0
    assert all("verification" in row for row in exhaustive["forms"])
    assert all([t["seed"] for t in r["trials"]] == [17, 29, 43] for r in coverage["forms"])
    row = endpoints["/api/generation/ask"](req)
    assert row["ask_form"] == req.ask_form and row["answer"]["committed"]
    assert row == endpoints["/api/generation/ask"](req)
    index = ExploreIndex(curated)
    for name in [row["target_ask"], row["premises"][0]["target_rule"]]:
        assert name in index.suggestions(name, "rule")
        payload = index.rule(name)
        assert payload["source"] and payload["productions"]
    assert sum(a.id == row["target_ask"] for a in curated.registry.asks) == 1
    assert Counter(a.id for a in list_ask_availability(curated))[req.ask_id] == 1


def test_paired_inventory_only_certifies_operations(curated):
    from rulekit.generation.ask_coverage import AskCoverage

    # Inventory strings are used only here. A different syntactic variant
    # may express the same operation on its own generated declarations.
    grammar = curated.registry.notation
    for family, case in AskCoverage.read(curated.root).calculations.items():
        generated = {
            plan.question.production.operation(plan.question.fields)
            for plan in grammar.generation[family]
            if plan.steps
        }
        for story, primary, reuse in case.examples():
            for question in (primary, reuse):
                result = solve(story + " " + question, curated.registry, retain_ask=True)
                ask = result.matched_ask(curated.registry)[0]
                assert ask.id == grammar.readers[family].id
                assert ask.question_form.partition(".")[0] in generated


def test_all_reviewable_forms_can_reuse_their_verified_suppliers(curated, tmp_path):
    # One isolated ledger per form and mathematical projection. Neither existing judgments nor a
    # substitute generated example can satisfy the test.
    count = 0
    for row in ask_availability(curated):
        for surface in (dict(f, **path) for f in row.forms for path in f.get("paths", [{}])):
            if "validated_premises" not in surface["supported_modes"]:
                continue
            count += 1
            root = tmp_path / str(count)
            root.mkdir()
            project = replace(curated, root=root)
            copy2(curated.root / "generation.yaml", root / "generation.yaml")
            args = dict(ask_id=row.id, ask_form=surface["id"], seed=23,
                        generation_path=surface.get("generation_path"))
            case = generate_ask_scenario(project, scenario_mode="answerable", **args)
            assert case.premises
            originals = {approved(project, r)["id"]: r["sentence"] for r in case.premises}
            reviewed = generate_ask_scenario(project, scenario_mode="validated_premises", **args)
            assert reviewed.answer["committed"] and reviewed.minimal
            assert {r["validated_review_id"]: r["sentence"] for r in reviewed.premises} == originals
            if surface.get("generation_path"):
                assert reviewed.answer["operation"] == case.answer["operation"] == surface["operation"]
    assert count == 177


def test_mechanics_reviews_keep_scalar_motion_and_reuse_one_height_law(project):
    row = next(a for a in ask_availability(project) if a.id == "ask/calculation-mechanical")
    forms = [f for f in row.forms if f["operation"] in {"crossing", "speed", "kinetic_energy"}]
    assert Counter(f["operation"] for f in forms) == {
        "crossing": 3,
        "speed": 1,
        "kinetic_energy": 1,
    }
    sources = {}
    laws = set()
    for surface in forms:
        args = dict(ask_id=row.id, ask_form=surface["id"], seed=17)
        draft = generate_ask_scenario(project, scenario_mode="answerable", **args)
        for premise in draft.premises:
            if premise["text"] not in sources:
                sources[premise["text"]] = approved(project, premise)["id"]
        sample = generate_ask_scenario(project, scenario_mode="validated_premises", **args)
        assert sample.answer["committed"] and sample.minimal
        assert [p["validated_review_id"] for p in sample.premises] == [
            sources[p["text"]] for p in draft.premises
        ]
        if surface["operation"] == "crossing":
            (law,) = sample.premises
            assert "in meters after t seconds" in law["sentence"]
            assert "·t²" in law["sentence"]
            laws.add(law["validated_review_id"])
        elif surface["operation"] == "kinetic_energy":
            body, motion = sample.premises
            assert list(motion["context_before"]) == [body["sentence"]]
            assert set(motion["target_bindings"]) == {"speed", "speedUnit"}
    assert len(laws) == 1


def test_analyze_extraction_and_retest_respect_scope(project):
    from rulekit.generation.composition import extract_premises
    from rulekit.generation.review_workflow import retest_saved_review
    from rulekit.server.api import trace_project, TraceBody

    for family, op, scope in [
        ("geometry", "perimeter", "conditional"),
        ("expression", "sum", "declared"),
        ("mechanical", "force", "declared"),
    ]:
        case = generate(project, family, op, scope)
        review = approved(project, case.to_json())
        assert not retest_saved_review(project, review["id"])["validation_blockers"]
        trace = trace_project(project, TraceBody(text=case.text))
        assert trace["ask"]["ask_form"] == case.ask_form
        first = trace["sentences"][0]
        assert first["machine_matches"][0]["emitted_fact_ids"]
        drafts = extract_premises(project, review["id"])
        if scope == "conditional":
            assert not first["review_targets"]
            assert all("candidate" not in row for row in drafts)
        else:
            assert first["review_targets"][0]["rule_id"] == case.premises[0]["target_rule"]
            assert drafts[0]["candidate"]["target_rule"] == case.premises[0]["target_rule"]
            # A pronoun bound to the body must not be promoted in isolation.
            assert ("candidate" in drafts[1]) == (family == "expression")


def test_locks_are_scoped_to_declared_operand_domains(curated):
    for seed in [11, 47]:
        row = generate_candidate(
            curated,
            rule_id="calculation/string",
            seed=seed,
            locked_bindings={"text": "misty hills"},
        )
        assert row.target_bindings["text"] == "misty hills"
        case = generate(curated, "expression", "sum", seed=seed, locked_bindings={"left": "r"})
        assert case.query["left"] == "r" == case.premises[0]["target_bindings"]["label"]
        assert case.premises[1]["target_bindings"]["label"] != "r"
    with pytest.raises(GenerationError):
        generate(curated, "expression", "sum", locked_bindings={"left": "r. Let s = 0"})


def test_invalid_plans_fail_at_compile_time(curated):
    from rulekit.data.notation_plans import compile_plans
    from rulekit.data.schemas import NotationPlan

    grammar = curated.registry.notation
    for family, plan in [
        (
            "mechanical",
            dict(
                question={"action": "force", "requires": "body"},
                steps=[{"motion": {"acceleration": 3, "accelUnit": "SI"}}],
            ),
        ),
        ("text", dict(question={"action": "reverse", "text": "@undeclared"})),
        ("text", dict(question={"action": "reverse", "text": "@words"}, select=["absent"])),
        (
            "statistics",
            dict(
                question={"action": "mode"},
                steps=[{"sequence": {"sequence": "@small, @high"}}],
                missing=0,
            ),
        ),
        ("profile", dict(question={"action": "max", "age": "@age", "ageUnit": "years"})),
        (
            "sets",
            dict(question={"action": "size", "ref": "A"}, steps=[{"string": {"text": "@words"}}]),
        ),
    ]:
        with pytest.raises(ValueError):
            dict(compile_plans(grammar, {family: [NotationPlan.model_validate(plan)]}))


def test_composition_trials_do_not_duplicate_a_form_with_distinct_owners(project):
    from rulekit.generation.composition import composition_coverage

    case = generate(project, "geometry", "volume")
    before = composition_coverage(project, case.target_ask)
    assert all(r["awaiting_sources"] and not r["trials"][0]["answered"] for r in before)
    source = approved(project, case.premises[0])
    (row,) = [
        r for r in composition_coverage(project, case.target_ask) if r["form"] == case.ask_form
    ]
    assert not row["awaiting_sources"]
    assert len(row["contexts"]) == 2
    assert sorted(len(steps[0]["reusable"]) for steps in row["contexts"]) == [0, 1]
    assert row["combinations"] == 1
    (trial,) = row["trials"]
    assert trial["sources"] == [source["id"]]
    assert trial["text"] == case.text


def test_pack_audit_uses_the_ordinary_reader_for_each_calculation_mode(curated):
    from rulekit.validation.generation_coverage import inspect_target

    items = {item.id: item for item in ask_availability(curated)}
    for key in ["ask/calculation-expression", "ask/calculation-profile"]:
        item = items[key]
        record = inspect_target(curated, None, item, seeds=[17])
        assert record["status"] == "clean"
        assert record["samples"] == sum(
            len(set(f["supported_modes"]) - {"validated_premises"}) for f in item.forms
        )


def test_typed_plans_share_the_automatic_answerable_frontier(curated):
    from rulekit.generation.ask_generation import _answerable_frontier
    from rulekit.generation.catalogue import Catalogue

    typed = curated.registry.notation.readers["statistics"]
    unplanned = [
        a
        for a in curated.registry.asks
        if a.id not in Catalogue(curated.registry).calculations
        and not (
            a.generation.scenario or a.generation.evidence_plans or a.generation.evidence_rules
        )
    ]
    frontier = _answerable_frontier(
        [*unplanned, typed], planned_ids=Catalogue(curated.registry).calculations
    )
    assert frontier[:2] == [unplanned[0], typed]


def test_automatic_reviewed_selection_requires_distinct_typed_occurrences(project):
    case = generate(project, "expression", "sum")
    left, right = case.premises
    first = approved(project, left)
    mode = dict(scenario_mode="validated_premises", seed=1)
    with pytest.raises(GenerationError):
        generate_ask_scenario(project, **mode)
    second = approved(project, right)
    automatic = generate_ask_scenario(project, **mode)
    assert automatic.target_ask == case.target_ask
    assert automatic.answer["committed"] and automatic.minimal
    assert {p["validated_review_id"] for p in automatic.premises} == {first["id"], second["id"]}


def test_evidence_drafts_preserve_variants_and_do_not_write_reviews(project):
    from rulekit.generation.evidence_worklist import evidence_worklist
    from rulekit.generation.reviews import review_path

    work = evidence_worklist(project)
    assert not review_path(project).exists() and not work["reviewed"]
    assert len(work["paths"]) == 585
    assert Counter(r["seed"] for r in work["paths"]) == {17: 195, 29: 195, 43: 195}
    assert len({(r["ask"], r["form"], r["path"]) for r in work["paths"]}) == 178
    assert len({(r["ask"], r["form"]) for r in work["paths"]}) == 174
    assert {r["operation"] for r in work["paths"] if r["form"].startswith("value.")
            and r["ask"] == "ask/calculation-calculus"} == {"value", "term", "initialValue"}
    assert Counter(r["contrast"] for r in work["paths"] if r["contrast"]) == {
        "odd-repeated-low": 15, "descending-repeated-high": 15,
        "year-boundary": 6, "leap-boundary": 6, "excluded-middle": 3,
        "unchanged": 3, "decrease": 3,
    }
    assert Counter(r["batch"] for r in work["drafts"]) == {1: 178, 2: 54, 3: 32, 4: 49, 5: 26}
    assert sum(bool(d.get("dependencies")) for d in work["drafts"]) == 44
    ids = {r["candidate"]["id"] for r in work["drafts"]}
    assert len(ids) == 339
    for row in work["paths"]:
        assert set(row["occurrences"]) <= ids
    for d in work["drafts"]:
        assert "verdict" not in d["candidate"]
        if d.get("dependencies"):
            assert sum(s["antecedent"] for s in d["dependencies"]) == 1
            assert all(s["draft_id"] in ids for s in d["dependencies"])
    # Multiple bodies and motion predicates are possible. Follow the reviewed
    # occurrence's dependency edge, independent of worklist order.
    dependent = next(
        d for d in work["drafts"] if d["candidate"]["target_rule"] == "calculation/motion"
    )
    dependency = next(s for s in dependent["dependencies"] if s["antecedent"])
    first = next(d for d in work["drafts"] if d["candidate"]["id"] == dependency["draft_id"])
    assert first["candidate"]["target_rule"] == "calculation/body" and first["batch"] == 1
    parent = approved(project, first["candidate"])
    replay = evidence_worklist(project, "ask/calculation-mechanical")
    assert replay["reviewed"] == 1
    motion = next(
        r for r in replay["drafts"] if r["candidate"]["id"] == dependent["candidate"]["id"]
    )
    assert motion["dependencies"][0]["review_id"] == parent["id"]
    assert motion["candidate"]["text"] == parent["sentence"] + " " + motion["candidate"]["sentence"]


def test_repeated_roles_cannot_manufacture_occurrences(project):
    from rulekit.generation.composition import composition_coverage

    sample = generate(project, "expression", "difference")
    first, second = sample.premises
    approved(project, first)
    rows = composition_coverage(project, sample.target_ask)
    assert all(
        r["awaiting_sources"] and r["readiness"] == "missing_distinct_occurrence" for r in rows
    )
    approved(project, second)
    assert all(
        r["readiness"] == "answerable" for r in composition_coverage(project, sample.target_ask)
    )


def test_semantic_conflicts_are_pruned_before_spending_checks(project):
    from rulekit.generation.composition import composition_coverage

    case = generate(project, "relative", "gain")
    approved(project, case.premises[0])
    row = next(
        r for r in composition_coverage(project, case.target_ask) if r["form"].startswith("loss.")
    )
    assert not row["combinations"] and row["readiness"] == "incompatible_context"
    assert row["conflicts"][0]["stage"] == "relation"
    with pytest.raises(GenerationError, match="compatible"):
        generate(project, "relative", "loss", mode="validated_premises", max_search_attempts=0)
    # A differently owned magnitude is not an angle.
    approved(project, generate(project, "conversion", "recall").premises[0])
    trig = next(
        r
        for r in composition_coverage(project, "ask/calculation-conversion")
        if r["form"].startswith("sin.")
    )
    assert trig["readiness"] == "missing_variation"
    assert trig["steps"][0]["required"]["measure"] == "angle"


def test_embedded_variables_and_universe_are_local_to_the_join(project):
    from rulekit.generation.composition import composition_coverage
    from rulekit.generation.calculations import retest

    def source(name, sentence):
        approved(
            project,
            retest(
                project, "calculation/" + name, (), sentence, (), 2, {}, "generated", 1
            ).to_json(),
        )

    source("set", "Let X = {2, 7}.")
    source("topology", "Let T = {∅, {2}, {2, 7}} be the topology on X.")
    source("set", "Let B = {8}.")
    assert all(
        not r["combinations"] for r in composition_coverage(project, "ask/calculation-topology")
    )
    source("set", "Let B = {7}.")
    assert all(
        r["combinations"] == 1 for r in composition_coverage(project, "ask/calculation-topology")
    )
    source("logical", "The formula is (u and v).")
    source("valuation", "j is true.")
    source("valuation", "v is false.")
    with pytest.raises(GenerationError):
        generate(project, "logic", "evaluate", mode="validated_premises")
    source("valuation", "u is true.")
    assert generate(project, "logic", "evaluate", mode="validated_premises").answer["value"] == "no"


def test_clarification_requires_every_other_operand_and_split_preserves_scope(curated):
    reg = curated.registry
    missing = solve(
        "Filling the cube costs $12 per cubic meter. How much does it cost to fill the cube?", reg
    )
    assert not missing.answer.committed and missing.answer.clarification is None
    pending = solve("How much to fill a cube with a side of 3 at $12 per cubic meter?", reg)
    assert pending.answer.clarification and not pending.answer.committed
    implicit = solve(
        "A dinner bill is $105. Add a 20% tip and split it among 7 people. How much each?", reg
    )
    explicit = solve(
        "A dinner bill is $105. A 20% tip applies to the bill. 7 people split the total equally. How much each?",
        reg,
    )
    assert implicit.value == explicit.value == 18
    assert [a.id for a in implicit.answer.assumptions] == ["equal-share"]
    assert not explicit.answer.assumptions


def test_operation_review_discriminates_equal_results(curated):
    prefix = "The numbers are 2, 3, 3, 9, 11, 18. "
    for op, value in [("mean", 46 / 6), ("median", 6), ("mode", 3)]:
        read = solve(
            prefix + f"What is the {op} of the numbers?", curated.registry, retain_ask=True
        )
        assert read.value == pytest.approx(value)
        assert read.matched_ask(curated.registry)[0].question_form.startswith(op + ".")


def test_verified_composition_replays_links_and_occurrence_controls(project):
    from rulekit.generation.ask_verification import AskVerification, verified_composition_review
    from rulekit.generation.composition import composition_coverage
    from rulekit.generation.review_workflow import retest_saved_review
    from rulekit.generation.reviews import delete_review, review_replay

    case = generate(project, "mechanical", "force", seed=17)
    expected = AskVerification(
        kind="synthetic",
        source="6 kg accelerated at 12 m/s²",
        expected=72,
        expected_exact="72",
        expected_assumptions=[],
    )
    with pytest.raises(ValueError, match="occurrences"):
        verified_composition_review(project, case, expected)
    ids = [approved(project, part)["id"] for part in case.premises]
    sample = generate(project, "mechanical", "force", seed=17, mode="validated_premises")
    assert sample.text == case.text
    for field, value, reason in [
        ("expected_exact", None, "independent exact"),
        ("expected_exact", "73", "exact value"),
        ("expected_assumptions", ["unstated"], "different assumptions"),
    ]:
        with pytest.raises(ValueError, match=reason):
            verified_composition_review(project, sample, expected.model_copy(update={field: value}))
    draft = verified_composition_review(project, sample, expected)
    assert draft.verdict == "unclear" and draft.origin == "verification"
    assert draft.ask_scenario.premise_review_ids == ids
    assert len(draft.ask_scenario.verification.removals) == 2
    saved = append_review(project, draft.model_copy(update={"verdict": "valid"}))
    assert review_replay(project, saved)["status"] == "current"
    retest = retest_saved_review(project, saved["id"])
    assert not retest["validation_blockers"]
    assert retest["draft"]["ask_scenario"]["premise_review_ids"] == ids
    coverage = next(
        r for r in composition_coverage(project, case.target_ask) if r["form"] == case.ask_form
    )
    assert coverage["readiness"] == "verified"
    from rulekit.generation.evidence_worklist import evidence_worklist

    work = evidence_worklist(project, case.target_ask)
    path = next(p for p in work["paths"] if p["text"] == sample.text)
    assert path["verified_review"] == saved["id"] and path["sources"] == ids
    assert path["controls"] == saved["ask_scenario"]["verification"]["removals"]
    assert coverage["paths"][0]["dependencies"][0]["antecedent"] == ids[0]
    stale = json.loads(json.dumps(saved))
    stale["ask_scenario"]["verification"]["removals"][0]["status"] = "unchanged"
    assert review_replay(project, stale)["status"] == "regressed"
    delete_review(project, ids[0])
    assert review_replay(project, saved)["status"] == "regressed"
    assert retest_saved_review(project, saved["id"])["validation_blockers"]


def test_removal_can_change_assumptions_without_changing_the_number(project):
    import math
    from rulekit.generation.ask_verification import AskVerification, verified_composition_review

    case = generate(project, "chemical", "ph", seed=17)
    for part in case.premises:
        approved(project, part)
    sample = generate(project, "chemical", "ph", seed=17, mode="validated_premises")
    check = AskVerification(
        kind="synthetic",
        source="An explicitly ideal solution",
        expected=-math.log10(0.4),
        expected_assumptions=[],
    )
    draft = verified_composition_review(project, sample, check)
    without_ideal = draft.ask_scenario.verification.removals[1]
    assert without_ideal.status == "changed_assumptions"
    assert without_ideal.value == pytest.approx(check.expected)
    assert [r["id"] for r in without_ideal.assumptions] == ["ideal-solution"]


@pytest.mark.parametrize("ref", ["0.absent", "1.y", "bad.x", "-1.x"])
def test_generation_relations_must_name_existing_asserted_roles(curated, ref):
    from rulekit.data.notation_plans import compile_plans
    from rulekit.data.schemas import NotationPlan

    spec = NotationPlan(
        question={"action": "gain"},
        steps=[{"change": {"x": "@high", "y": "@amount"}}],
        relations=[{"left": ref, "relation": "less", "right": "0.y"}],
    )
    with pytest.raises(ValueError, match="Unknown operand role"):
        dict(compile_plans(curated.registry.notation, {"relative": [spec]}))


def test_typed_sources_have_one_registry_identity_and_category_provenance(curated):
    from rulekit.generation.catalogue import Catalogue

    reg = curated.registry
    catalogue = Catalogue(reg)
    assert set(catalogue.declarations) == {
        rule.id for rule in reg.rules if any(t.syntax for t in rule.match.get("sentence", ()))
    }
    assert set(catalogue.calculations) == {
        ask.id for ask in reg.asks if ask.match["question"][0].syntax
    }
    for key, rule_id in reg.notation.suppliers.items():
        assert curated.source_index.rules[rule_id]
        assert rule_id not in Catalogue(reg.without_rule(rule_id)).declarations
    for key, ask in reg.notation.readers.items():
        assert curated.source_index.asks[ask.id]
        assert ask.id not in Catalogue(reg.without_ask(ask.id)).calculations
    index = ExploreIndex(curated)
    for identifier in ("calculation/body", "ask/calculation-mechanical"):
        assert "vehicle" in {row["category"] for row in index.rule(identifier)["categories"]}


def test_operand_grammar_rejects_disguised_duplicate_and_missing_category():
    from rulekit.data.notation import compile_notation
    from rulekit.data.schemas import AskRule, NotationDoc, PatternRule

    def rule(name, pattern):
        return PatternRule(
            id=f"test/{name}",
            match={"sentence": [{"slot": name, "span": True, "syntax": [pattern]}]},
            consumes=[name],
            emits=[{"fact": "declaration", "kind": name}],
        )

    doc = NotationDoc(format="rulekit/notation@1", sources={"lookup": ["one", "two"]})
    ask = AskRule(
        id="ask/test-lookup",
        match={"question": [{"slot": "lookup", "span": True, "syntax": ["+ what is x:symbol"]}]},
        resolves={"consumer": "calculation", "operation": "lookup"},
    )
    first = rule("one", "x:symbol = n:num")
    second = rule("two", "y:symbol = value:num role=second")
    with pytest.raises(ValueError, match="duplicate operand syntax"):
        compile_notation([doc], [first, second], [ask], {})
    with pytest.raises(ValueError, match="unknown operand category"):
        compile_notation([doc], [first, rule("two", "subject:@missing")], [ask], {})


def test_reviewed_choices_are_scoped_and_replay_their_own_draw(project):
    from rulekit.generation.composition import composition_coverage
    from rulekit.generation.diversity import replay_trial

    # Multiple questions can share the evidence. Vary the ordered pair
    # independently of the fresh question inputs.
    first = generate(project, "expression", "difference", seed=17)
    for part in first.premises:
        approved(project, part)
    rows = composition_coverage(project, first.target_ask, seeds=(17, 17, 17))
    row, = (r for r in rows if r["form"] == first.ask_form)
    assert row["distinct_documents"] == row["distinct_source_sets"] == 2
    assert row["distinct_answers"] == row["distinct_bindings"] == 2
    assert row["distinct_quantities"] == 2 and row["diversity_status"] == "varied_evidence"
    assert row["untried_combinations"] == 0
    assert row["trials"][0]["sources"] == row["trials"][1]["sources"][::-1]
    for trial in row["trials"]:
        case = replay_trial(project, row, trial)
        assert case.text == trial["text"]
        assert [p["validated_review_id"] for p in case.premises] == trial["sources"]
        assert not trial["verified_review"]

    date = generate(project, "civil", "shift", seed=17)
    approved(project, date.premises[0])
    row, = [r for r in composition_coverage(project, date.target_ask, seeds=(29, 29, 29))
            if r["form"] == date.ask_form]
    assert row["distinct_source_sets"] == 1 and row["distinct_question_inputs"] == 3
    assert row["diversity_status"] == "varied_question_only"
    with pytest.raises(ValueError, match="outside the generation budget"):
        replay_trial(project, row, dict(row["trials"][0], question_draw=-1))
    with pytest.raises(GenerationError):
        replay_trial(project, row, dict(row["trials"][0], sources=["missing"]))
    for trial in row["trials"]:
        assert replay_trial(project, row, trial).text == trial["text"]


def test_scoped_replay_rejects_changed_declaration_roles(project):
    from rulekit.generation.calculations import _verified
    from rulekit.generation.catalogue import Catalogue

    case = generate(project, "mechanical", "force")
    for part in case.premises:
        approved(project, part)
    example = generate(project, "mechanical", "force", mode="validated_premises")
    target = example.target_ask
    family = Catalogue(project.registry).calculations[target]
    plan, = [p for p in project.registry.notation.generation[family] if p.form == example.ask_form]
    result = solve(example.text, project.registry, retain_ask=True)
    assert _verified(project, target, plan, example.premises, result)
    body, dependent = example.premises
    other = dict(body, target_bindings=dict(body["target_bindings"], mass="999"))
    assert not _verified(project, target, plan, [other, dependent], result)
    competing = "An object has a mass of 7 kg. " + example.text
    assert not solve(competing, project.registry).answer.committed


def test_contrasts_must_preserve_each_link_and_its_scope(curated):
    from rulekit.data.notation_plans import compile_plans
    from rulekit.data.schemas import NotationPlan

    for role, template, error in (
        ("3.label", "@first", "Unknown contrast role"),
        ("1.truth", "@first", "sampled operand"),
        ("0.proposition", "fixed", "sampled operand"),
        ("0.proposition", "@second and @first", "changes linked roles"),
        ("0.proposition", "@first and @second and @unknown", "Invalid operand domain"),
    ):
        plan = NotationPlan(
            question={"action": "evaluate"},
            steps=[
                {"logical": {"proposition": "@first and @second"}},
                {"valuation": {"label": "@first", "truth": "yes"}},
                {"valuation": {"label": "@second", "truth": "no"}},
            ],
            contrasts={"boundary": {role: template}},
        )
        with pytest.raises(ValueError, match=error):
            dict(compile_plans(curated.registry.notation, {"logic": [plan]}))


def test_diversity_distinguishes_a_fixed_plan_from_a_missing_review(project):
    from rulekit.generation.composition import composition_coverage

    family = "ask/calculation-probability"
    case = generate(project, "probability", "one")
    for part in case.premises:
        approved(project, part)
    rows = composition_coverage(project, family, seeds=iter((17, 29, 43)))
    fixed, = (r for r in rows if r["form"] == case.ask_form)
    assert fixed["diversity_status"] == "fixed_plan"
    assert fixed["distinct_documents"] == fixed["distinct_combined_inputs"] == 1
    assert all(len(r["trials"]) == 3 for r in rows)
    assert all(r["diversity_status"] == "no_answerable_sample"
               for r in rows if r["awaiting_sources"])
    with pytest.raises(ValueError, match="at least one seed"):
        composition_coverage(project, family, seeds=[])


def test_exhaustive_shift_visits_all_question_inputs_without_approving_siblings(project):
    from datetime import date, timedelta

    from rulekit.generation.ask_verification import AskVerification, verified_composition_review
    from rulekit.generation.composition import composition_coverage

    sample = generate(project, "civil", "shift")
    approved(project, sample.premises[0])
    case = generate(project, "civil", "shift", mode="validated_premises")
    start = date.fromisoformat(case.premises[0]["target_bindings"]["start"])
    expected = str(start + timedelta(days=int(case.query["amount"])))
    review = verified_composition_review(project, case, AskVerification(
        source="Calendar addition from the sole date", kind="synthetic", expected=expected,
        expected_assumptions=[]))
    append_review(project, review.model_copy(update={"verdict": "valid"}))
    for seed in (11, 29):
        row, = [r for r in composition_coverage(project, case.target_ask, seeds=(seed,), exhaustive=True)
                if r["form"] == case.ask_form]
        group, = row["verification"]["groups"]
        assert row["distinct_documents"] == 1
        assert group["status"] == "unexplored_inputs"
        assert {d["text"] for d in group["documents"]} == {
            f"The date is {start}. What date is {n} days after the date?" for n in (3, 4, 5, 6)}
        assert [d["text"] for d in group["documents"] if d["status"] == "verified"] == [case.text]


@pytest.mark.parametrize("family,text,changed,expected", [
    ("measured", "How much to fill a cube with a side of 4 at $3 per cubic meter?",
     "How much to fill a cube with a side of 5 at $3 per cubic meter?", 4**3 * 3),
    ("profile", "What is the maximum heart rate for a person who is 40 years old?",
     "What is the maximum heart rate for a person who is 41 years old?", 220 - 40),
])
def test_verified_choice_replays_only_on_the_reviewed_calculation(project, family, text, changed, expected):
    from rulekit.generation.ask_verification import AskVerification, verified_ask_review
    from rulekit.generation.review_workflow import retest_saved_review

    target = "ask/calculation-" + family
    pending = solve(text, project.registry).answer
    assert not pending.committed
    option, = pending.clarification.options
    check = AskVerification(
        source=option.label, kind="synthetic", expected=expected, expected_exact=str(expected),
        expected_assumptions=[option.id], declines=[changed],
    )
    with pytest.raises(ValueError):
        verified_ask_review(project, target, text, text, check)
    with pytest.raises(ValueError):
        verified_ask_review(project, target, changed, changed, check, interpretation=option.id)
    draft = verified_ask_review(project, target, text, text, check, interpretation=option.id)
    assert draft.verdict == "unclear"
    saved = append_review(project, draft.model_copy(update={"verdict": "valid"}))
    scenario = saved["ask_scenario"]
    assert scenario["answer"]["proof"]
    assert scenario["interpretation"] == scenario["answer"]["clarification"]["selected"] == option.id
    assert replay_ask_review(project, saved)["status"] == "current"
    assert not retest_saved_review(project, saved["id"])["validation_blockers"]
    revised = replace(project, registry=replace(project.registry, fingerprint="revised"))
    assert replay_ask_review(revised, saved)["status"] == "machine_reconfirmed"
    assert not solve(text, revised.registry, interpretation=option.id).answer.committed
    assert replay_ask_review(revised, dict(saved, registry_fingerprint="another"))["status"] == "regressed"
    scenario.update(text=changed, question=changed)
    assert replay_ask_review(revised, saved)["status"] == "regressed"
    assert replay_ask_review(project, saved)["status"] == "regressed"
    assert not solve(text, project.registry).answer.committed
