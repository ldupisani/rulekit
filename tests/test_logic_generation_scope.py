"""Local reference and enumeration controls for the optional logic pack."""
from dataclasses import replace
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.data.schemas import MatchToken
from rulekit.generation import (
    GenerationError, generate_ask_scenario, generate_candidate, list_ask_availability,
)
from rulekit.generation.ask_generation import _json_value
from rulekit.generation.constraints import _rule_blockers
from rulekit.generation.fillers import _load_fixtures
from rulekit.kernel.engine import solve
from rulekit.kernel.patterns import match_ask
from rulekit.validation.generation_coverage import SEEDS, inspect_target
from rulekit.validation.inventory import approved
from rulekit.kernel.model import EnumeratedDisjunction, Quantified


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/scratch"))


@pytest.mark.parametrize("group,local,expected", [
    ("them", "it", "yes"), ("them", "her", None), ("them", "him", None),
    ("them", "them", None), ("him", "it", None), ("it", "it", None),
])
def test_venue_identity_is_required_on_both_sides(project, group, local, expected):
    result = solve(
        "Rex Velodrome is the largest hall. Rex is either closed or still being used. "
        f"Velodromes that are still being used have games held at {group}. "
        f"Rex does not have games held at {local}. Is it true that Rex is closed?",
        replace(project.registry, bare_plural_reading="formal"), tracing=False,
    )
    assert (result.value if result.answer.committed else None) == expected


@pytest.mark.parametrize("count,options,exhaustive", [
    ("two", "dogs, cats", True),
    ("three", "dogs, dogs, cats", False),
    ("three", "dogs, dog, cats", False),
    ("three", "dogs, cats", False),
    ("2.5", "dogs, cats", False),
])
def test_only_exact_distinct_lists_license_elimination(project, count, options, exhaustive):
    result = solve(
        f"There are {count} types of pets: {options}. Rex is a pet. "
        "Rex is not a dog. Is it true that Rex is a cat?", project.registry, tracing=False,
    )
    assert bool(list(result.store.by_kind(EnumeratedDisjunction))) is exhaustive
    assert result.value == ("yes" if exhaustive else "undetermined")
    assert {"dog", "cat"} <= {f.cls for f in result.store.by_kind(Quantified) if f.pred == "pet"}


def test_every_logic_target_has_a_contract(project):
    root = next(p.root.resolve() for p in project.packs if p.name == "logic")
    assert set(approved("logic-generation")) == {
        rid for sources in (project.source_index.rules, project.source_index.asks)
        for rid, source in sources.items() if source.path.resolve().is_relative_to(root)
    }


@pytest.mark.parametrize("rule_id,contract", approved("logic-generation").items())
@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("project_name", ["scratch", "curated"])
def test_logic_generation_contract(project_name, rule_id, contract, seed):
    project = load_project(Path("projects") / project_name)
    kind, expected = contract
    if rule_id.startswith("ask/"):
        modes = ["ask_only"] if kind == "clarification" else [
            "ask_only", "missing_evidence", "answerable",
        ]
        for mode in modes:
            example = generate_ask_scenario(project, ask_id=rule_id, scenario_mode=mode, seed=seed)
            result = solve(example.text, project.registry, tracing=False)
            hit = match_ask(result.question, project.registry, store=result.store)
            assert hit and hit[0].id == rule_id and _json_value(hit[1]) == example.query
            assert not result.question.deficiencies()
            if kind == "clarification":
                assert not example.premises and not result.answer.committed
                choice = result.answer.clarification
                assert choice and choice.selected is None
                readings = list(clarification_contract(rule_id.removeprefix("ask/logic-ambiguous-")))
                assert [o.id for o in choice.options] == readings
                continue
            assert result.answer.kind == kind
            if mode == "answerable":
                assert len(example.premises) == expected and example.minimal
                assert result.value in {"yes", "no"}
                for index in range(expected):
                    reduced = " ".join([p["sentence"] for i, p in enumerate(example.premises)
                                        if i != index] + [example.question])
                    assert not solve(reduced, project.registry, tracing=False).answer.committed
            else:
                assert result.value == "undetermined" and not example.premises
        return
    c = generate_candidate(project, rule_id=rule_id, seed=seed, generation_mode="strict")
    assert c.target_status == "matched" and c.clean_reading and not c.grammar_deficiencies, c.sentence
    # One event may project both an atomic predicate and a structured object.
    # A relative clause also preserves its head membership and full description.
    projections = {
        "logic/ground-named-has-indefinite": {"fold"},
        "logic/ground-verbal": {"logic/verbal-relation-dobj"},
        "logic/verbal-relation-dobj": {"logic/ground-verbal"},
        "logic/relative-verbal-pp": {"logic/ground-copular-is", "logic/ground-copular-is/intersective"},
    }
    assert {f["source"] for f in c.facts} - {rule_id} == projections.get(rule_id, set())
    if rule_id == "logic/ground-named-has-indefinite":
        possession, = [f for f in c.facts if f["source"] == "fold"]
        assert possession["type"] == "Predication"
        assert possession["fields"]["verb"] == "have"
    facts = [f["fields"] for f in c.facts if f["source"] == rule_id and f["type"] == kind]
    assert len(facts) == expected, (c.sentence, facts)
    if kind == "EnumeratedDisjunction":
        options = facts[0]["options"]
        assert len(set(options)) == len(options) == int(c.target_bindings["n"].split()[0])
    if kind in {"Disjunction", "QuantifiedDisjunction", "Equivalence", "DisjunctiveConditional"}:
        assert facts[0]["left"] != facts[0]["right"]
    if kind in {"Disjunction", "QuantifiedDisjunction"}:
        assert facts[0]["exclusive"] == rule_id.endswith("-either")
    if kind in {"Conditional", "Quantified", "Existential"}:
        assert facts[0]["cls"] and facts[0]["pred"] and facts[0]["cls"] != facts[0]["pred"]
    if kind == "Conditional":
        assert facts[0]["then_pred"] != facts[0]["pred"]
    for slot in ("cls", "l", "r"):
        if slot + "2" in c.target_bindings:
            assert c.target_bindings[slot] == c.target_bindings[slot + "2"]
    if "conj-subjects" in rule_id or "asyndetic-subjects" in rule_id:
        assert len({fact["entity"] for fact in facts}) == expected


def test_agent_cannot_borrow_a_role_or_time(project):
    question = "Is it true that Orion was built by a teacher?"
    for story, verdict in [
        ("Mira built Orion. Mira was a teacher.", "yes"),
        ("Mira built Orion. Iris was a teacher.", "undetermined"),
        ("Mira built Vega. Mira was a teacher.", "undetermined"),
        ("Mira built Orion. Mira is a teacher.", "undetermined"),
    ]:
        assert solve(f"{story} {question}", project.registry, tracing=False).value == verdict


def test_generation_preserves_modal_and_local_reference(project):
    story = "Nova can be spotted near the garden, and it is blue."
    for claim, verdict in [
        ("Nova is blue", "yes"), ("Nova is near the garden", "undetermined"),
        ("Vega is blue", "undetermined"), ("Nova was blue", "undetermined"),
    ]:
        actual = solve(f"{story} Is it true that {claim}?", project.registry, tracing=False)
        assert actual.value == verdict


def test_unsupported_span_fails_closed_when_phrase_is_removed(project):
    rule = next(r for r in project.registry.rules if r.id == "logic/ground-copular-is")
    seq = [t.model_copy(update={"generation_phrase": None}) for t in rule.match["sentence"]]
    bare = rule.model_copy(update={"match": {"sentence": seq}})
    assert any("span" in reason for reason in _rule_blockers(
        bare, project.registry, _load_fixtures(project.root),
    ))


def test_typed_fixtures_are_sampling_only(project, tmp_path):
    data = (project.root / "generation.yaml").read_text()
    (tmp_path / "generation.yaml").write_text(data.replace("person: *people", "person: [Neri]"))
    limited = replace(project, root=tmp_path)
    candidate = generate_candidate(limited, rule_id="logic/ground-copular-is", seed=17)
    assert candidate.sentence.startswith("Neri ")
    # A name absent from the fixture and a qualified role remain readable.
    actual = solve("Rex was a British architect. Is it true that Rex was a British architect?",
                   limited.registry, tracing=False)
    assert actual.value == "yes"


@pytest.mark.parametrize("domain", [
    {"parts": [{"cat": "noun"}]},
    {"parts": [{"forms": ["doctor", "manager", "teacher", "farmer"]}] * 5},
])
def test_oversized_phrase_blocks_only_its_rule(project, domain):
    rule = next(r for r in project.registry.rules if r.id == "logic/ground-copular-is")
    large = MatchToken(slot="pred", span=True, generation_phrase=domain)
    seq = [large if t.slot == "pred" else t for t in rule.match["sentence"]]
    modified = rule.model_copy(update={"match": {"sentence": seq}})
    reasons = _rule_blockers(modified, project.registry, _load_fixtures(project.root))
    assert any("512" in reason for reason in reasons)


def test_missing_agent_domain_blocks_only_evidence_generation(project, tmp_path):
    (tmp_path / "generation.yaml").write_text(
        "format: rulekit/generation@1\nnames: [Mira]\nname_groups: {object: [Nova]}\n"
    )
    limited = replace(project, root=tmp_path)
    target = "ask/logic-passive-agent"
    assert generate_ask_scenario(limited, ask_id=target, seed=29).question
    with pytest.raises(GenerationError, match="no complete generatable evidence plan"):
        generate_ask_scenario(limited, ask_id=target, scenario_mode="answerable", seed=29)


@pytest.mark.parametrize("copula", ["was", "is"])
def test_locked_evidence_uses_requested_perspective(project, copula):
    example = generate_ask_scenario(
        project, ask_id="ask/logic-passive-agent", scenario_mode="answerable",
        locked_bindings={"copula": copula, "cls": "doctor"}, seed=17, max_search_attempts=1,
    )
    assert f" {copula} a doctor." in example.premises[1]["sentence"]
    assert solve(example.text, project.registry, tracing=False).value == "yes"


def test_agreement_uses_the_entire_locked_phrase(project):
    rule_id = "logic/conditional-indefinite-is-repeated-definite-is"
    candidate = generate_candidate(project, rule_id=rule_id, seed=17, max_attempts=1,
                                   locked_bindings={"cls2": "red box"})
    assert candidate.target_bindings["cls"] == candidate.target_bindings["cls2"] == "red box"
    with pytest.raises(GenerationError):
        generate_candidate(project, rule_id=rule_id, seed=17, max_attempts=1,
                           locked_bindings={"cls": "blue box", "cls2": "red box"})


def clarification_contract(suffix):
    # A named witness takes two sentences. A stated law or generic takes one.
    if suffix == "group-activity":
        return {mode: [1] * len(SEEDS) for mode in ("collective", "distributive")}
    evidence = {}
    if suffix in {"plural-weekday", "plural-recurring", "plural-location"}:
        evidence["existential"] = [1] * len(SEEDS)
    elif not suffix.startswith("plural-") or suffix == "plural-possession":
        evidence["existential"] = [2] * len(SEEDS)
    if suffix == "verbal":
        evidence["habitual"] = [2] * len(SEEDS)
    evidence["class-wide"] = [1] * len(SEEDS)
    if suffix in {"verbal", "frequency"} or suffix.startswith("plural-"):
        evidence["generic"] = [1] * len(SEEDS)
    return evidence


@pytest.mark.parametrize("suffix", [
    rule_id.removeprefix("ask/logic-ambiguous-")
    for rule_id, (kind, _) in approved("logic-generation").items() if kind == "clarification"
])
def test_clarification_is_a_complete_surface_with_no_automatic_evidence(project, suffix):
    target = f"ask/logic-ambiguous-{suffix}"
    expected = clarification_contract(suffix)
    item = next(x for x in list_ask_availability(project) if x.id == target)
    assert item.supported_modes == ("ask_only",)
    rule = next(x for x in project.registry.asks if x.id == target)
    assert {choice["id"]: set(choice["supported_modes"]) for choice in item.interpretations} == {
        k: {"ask_only", "answerable", "validated_premises", "missing_evidence"}
        for k in expected
    }
    audit = inspect_target(project, rule, item)
    assert audit["status"] == "clarification"
    assert audit["confirmed_evidence"] == expected
    for mode in ("answerable", "validated_premises", "missing_evidence"):
        with pytest.raises(GenerationError, match="clarification"):
            generate_ask_scenario(project, ask_id=target, scenario_mode=mode, seed=17)


def test_logic_alternate_forms_use_the_confirmed_query(project):
    """Exercise inversion and explicit subjects even when the wrapper is preferred."""
    for rule in project.registry.asks:
        if not rule.id.startswith("ask/logic-"):
            continue
        for form in rule.alternate_forms:
            for choice in [o.id for o in rule.interpretations] or [None]:
                example = generate_ask_scenario(
                    project, ask_id=rule.id, ask_form=form, interpretation=choice,
                    seed=SEEDS[0], scenario_mode="answerable",
                )
                result = solve(example.text, project.registry, interpretation=choice)
                hit = match_ask(result.question, project.registry, store=result.store)
                assert hit and (hit[0].id, hit[0].question_form) == (rule.id, form), example.text
                assert result.answer.committed and example.minimal, example.text
                assert not result.question.deficiencies(), example.text
                assert not solve(example.question, project.registry, interpretation=choice).answer.committed
