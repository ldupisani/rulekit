"""Synthetic contracts for the PMB SBN adapter and licensed builder."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.harness.projection import (
    ProjectionEdge,
    ProjectionGraph,
    ProjectionNode,
    _align_projection_refs,
    parse_pmb_sbn,
    project_result,
)
from rulekit.kernel.engine import solve
from rulekit.kernel.model import SemanticGraphEdge, SemanticGraphNode


def _load_builder():
    path = Path("projects/pmb/build_corpus.py").resolve()
    spec = importlib.util.spec_from_file_location("pmb_build_corpus", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_pmb_adapter_resolves_roles_by_synset_offset() -> None:
    graph = parse_pmb_sbn(
        "navigator.n.01 shimmer.v.01 Agent -1 Theme +1 "
        "artifact.n.01 transfer.v.01 Agent -3 Theme -1 Recipient +1 "
        "curator.n.01",
        document_id="synthetic/p0001",
    )
    assert ("event", "p1", "", "shimmer") in graph.edge_keys()
    assert ("role", "p1", "p0", "agent") in graph.edge_keys()
    assert ("role", "p1", "p2", "theme") in graph.edge_keys()
    assert ("role", "p3", "p4", "recipient") in graph.edge_keys()
    assert all(
        edge.evidence_source.startswith("pmb:synthetic/p0001:")
        for edge in graph.edges
    )


def test_pmb_adapter_normalizes_named_entities_and_adjectival_types() -> None:
    graph = parse_pmb_sbn(
        'person.n.01 Name "Neris Vale" gleam.v.01 Agent -1 '
        "relic.n.01 radiant.a.01 AttributeOf -1"
    )
    assert ("const:neris vale", "entity") in graph.node_keys()
    assert ("type", "const:neris vale", "", "person") in graph.edge_keys()
    assert ("role", "p1", "const:neris vale", "agent") in graph.edge_keys()
    assert ("type", "p2", "", "radiant") in graph.edge_keys()


def test_pmb_adapter_maps_nominal_of_as_owned_to_owner_attachment() -> None:
    graph = parse_pmb_sbn(
        "person.n.01 EQU speaker person.n.01 Role +1 "
        "zephyrkin.n.01 Of -2 luminous.a.01 AttributeOf -1",
        document_id="synthetic/p0002",
    )
    assert ("modifier", "p2", "p0", "of") in graph.edge_keys()
    modifier = next(edge for edge in graph.edges if edge.kind == "modifier")
    assert modifier.evidence_source == "pmb:synthetic/p0002:synset:2:role:0"


def test_pmb_adapter_ignores_unsupported_roles_and_operators() -> None:
    graph = parse_pmb_sbn(
        "device.n.01 time.n.08 EQU now rotate.v.01 Theme -2 "
        "Time -1 Manner +1 swiftly.r.01 person.n.01 "
        "artifact.n.01 Owner -1"
    )
    assert ("role", "p2", "p0", "theme") in graph.edge_keys()
    assert not any(
        edge.kind == "role" and edge.label in {"time", "manner"}
        for edge in graph.edges
    )
    assert not any(edge.kind == "modifier" for edge in graph.edges)


def test_pmb_adapter_treats_escaping_offsets_as_constants() -> None:
    graph = parse_pmb_sbn("glow.v.01 Agent +4 object.n.01")
    assert not any(edge.kind == "role" for edge in graph.edges)


def test_pmb_adapter_leaves_unclosed_name_uncollapsed() -> None:
    graph = parse_pmb_sbn('person.n.01 Name "Neris glow.v.01 Agent -1')
    assert ("p0", "entity") in graph.node_keys()
    assert not any(node.ref.startswith("const:") for node in graph.nodes)


def test_pmb_possessive_role_attachment_projects_complete_graph() -> None:
    text = "My zephyrkin is luminous."
    project = load_project(Path("projects/pmb"))
    result = solve(text, project.registry, tracing=False)
    graph = project_result(
        result, text, project.registry, allow_legacy_bridge=False
    )
    assert graph.node_keys() == {
        ("x0", "entity"),
        ("x1", "entity"),
        ("x98", "entity"),
        ("x99", "entity"),
    }
    assert graph.edge_keys() == {
        ("type", "x0", "", "person"),
        ("type", "x1", "", "zephyrkin"),
        ("type", "x98", "", "person"),
        ("type", "x98", "", "luminous"),
        ("type", "x99", "", "time"),
        ("modifier", "x1", "x0", "of"),
    }
    assert {edge.evidence_source for edge in graph.edges} == {
        "semantic/possessive-role-synthetic-contract"
    }


@pytest.mark.parametrize(
    "text",
    [
        "Your zephyrkin is luminous.",
        "Neris's zephyrkin is luminous.",
        "Zephyrkin is luminous.",
        "The zephyrkin is luminous.",
        "A zephyrkin is luminous.",
        "My zephyrkin was luminous.",
        "My zephyrkin is not luminous.",
        "My zephyrkin is more luminous.",
        "My zephyrkin is luminous to Neris.",
        "My zephyrkin and my relic are luminous.",
        "Is my zephyrkin luminous?",
        "My zephyrkin is radiant.",
        "My relic is luminous.",
    ],
)
def test_pmb_possessive_role_attachment_rejects_neighbours(text: str) -> None:
    project = load_project(Path("projects/pmb"))
    result = solve(text, project.registry, tracing=False)
    facts = (
        list(result.store.by_kind(SemanticGraphNode))
        + list(result.store.by_kind(SemanticGraphEdge))
    )
    assert not any(
        fact.provenance.source.startswith("semantic/possessive-role-")
        for fact in facts
    )


def test_pmb_possessive_role_attachment_is_dormant_in_cogs() -> None:
    text = "My zephyrkin is luminous."
    project = load_project(Path("projects/cogs"))
    result = solve(text, project.registry, tracing=False)
    assert project_result(result, text, project.registry).empty


@pytest.mark.parametrize(
    ("text", "subject_ref", "subject_type", "source"),
    [
        (
            "He glimmered.",
            "x0",
            "male",
            "semantic/intransitive-male-pronoun-finite-agent",
        ),
        (
            "She glimmered.",
            "x0",
            "female",
            "semantic/intransitive-female-pronoun-finite-agent",
        ),
        (
            "We glimmered.",
            "x0",
            "person",
            "semantic/intransitive-person-pronoun-finite-agent",
        ),
        (
            "Everyone glimmered.",
            "x0",
            "person",
            "semantic/intransitive-person-quantified-finite-agent",
        ),
        (
            "Neris glimmered.",
            "const:neris",
            "male",
            "semantic/intransitive-male-name-finite-agent",
        ),
        (
            "Alice glimmered.",
            "const:alice",
            "female",
            "semantic/intransitive-female-name-finite-agent",
        ),
    ],
)
def test_pmb_typed_finite_agent_projects_complete_graph(
    text: str,
    subject_ref: str,
    subject_type: str,
    source: str,
) -> None:
    project = load_project(Path("projects/pmb"))
    result = solve(text, project.registry, tracing=False)
    graph = project_result(
        result, text, project.registry, allow_legacy_bridge=False
    )
    assert graph.node_keys() == {
        (subject_ref, "entity"),
        ("x1", "event"),
        ("x99", "entity"),
    }
    assert graph.edge_keys() == {
        ("type", subject_ref, "", subject_type),
        ("event", "x1", "", "glimmer"),
        ("type", "x99", "", "time"),
        ("role", "x1", subject_ref, "agent"),
    }
    assert {edge.evidence_source for edge in graph.edges} == {source}


@pytest.mark.parametrize(
    "text",
    [
        "A zephyrkin glimmered.",
        "The zephyrkin glimmered.",
        "You glimmered.",
        "He stopped.",
        "He glimmered a relic.",
        "He glimmered at Alice.",
        "He was glimmered.",
        "He might glimmer.",
        "He did not glimmer.",
        "He glimmered brightly.",
        "He glimmered and smiled.",
        "Did he glimmer?",
        "Alice said he glimmered.",
    ],
)
def test_pmb_typed_finite_agent_rejects_neighbours(text: str) -> None:
    project = load_project(Path("projects/pmb"))
    result = solve(text, project.registry, tracing=False)
    facts = (
        list(result.store.by_kind(SemanticGraphNode))
        + list(result.store.by_kind(SemanticGraphEdge))
    )
    finite_sources = {
        "semantic/intransitive-male-pronoun-finite-agent",
        "semantic/intransitive-female-pronoun-finite-agent",
        "semantic/intransitive-person-pronoun-finite-agent",
        "semantic/intransitive-person-quantified-finite-agent",
        "semantic/intransitive-male-name-finite-agent",
        "semantic/intransitive-female-name-finite-agent",
    }
    assert not any(fact.provenance.source in finite_sources for fact in facts)


def test_pmb_typed_finite_agent_categories_are_dormant_in_cogs() -> None:
    text = "He glimmered."
    project = load_project(Path("projects/cogs"))
    result = solve(text, project.registry, tracing=False)
    assert project_result(result, text, project.registry).empty


@pytest.mark.parametrize(
    ("text", "subject_ref", "subject_type", "source"),
    [
        ("It waned.", "x0", "entity",
         "semantic/intransitive-entity-pronoun-finite-theme"),
        ("Nobody waned.", "x0", "person",
         "semantic/intransitive-person-pronoun-finite-theme"),
        ("Some waned.", "x0", "person",
         "semantic/intransitive-person-quantifier-finite-theme"),
        ("Zephyrkin waned.", "x0", "zephyrkin",
         "semantic/intransitive-common-noun-finite-theme"),
        ("Neris waned.", "const:neris", "male",
         "semantic/intransitive-male-name-finite-theme"),
    ],
)
def test_pmb_typed_finite_theme_projects_complete_graph(
    text: str,
    subject_ref: str,
    subject_type: str,
    source: str,
) -> None:
    project = load_project(Path("projects/pmb"))
    result = solve(text, project.registry, tracing=False)
    graph = project_result(
        result, text, project.registry, allow_legacy_bridge=False
    )
    assert graph.node_keys() == {
        (subject_ref, "entity"),
        ("x1", "event"),
        ("x99", "entity"),
    }
    assert graph.edge_keys() == {
        ("type", subject_ref, "", subject_type),
        ("event", "x1", "", "wane"),
        ("type", "x99", "", "time"),
        ("role", "x1", subject_ref, "theme"),
    }
    assert {edge.evidence_source for edge in graph.edges} == {source}


def test_pmb_danced_remains_theme_only_at_the_role_boundary() -> None:
    text = "Neris danced."
    project = load_project(Path("projects/pmb"))
    result = solve(text, project.registry, tracing=False)
    graph = project_result(
        result, text, project.registry, allow_legacy_bridge=False
    )
    assert ("role", "x1", "const:neris", "theme") in graph.edge_keys()
    assert not any(edge.label == "agent" for edge in graph.edges)


@pytest.mark.parametrize(
    "text",
    [
        "He waned.",
        "A zephyrkin waned.",
        "The zephyrkin waned.",
        "Zephyrkin stopped.",
        "Zephyrkin waned a relic.",
        "Zephyrkin waned at Neris.",
        "Zephyrkin was waned.",
        "Zephyrkin might wane.",
        "Zephyrkin did not wane.",
        "Zephyrkin waned brightly.",
        "Zephyrkin waned and stopped.",
        "Did zephyrkin wane?",
        "Neris said zephyrkin waned.",
    ],
)
def test_pmb_typed_finite_theme_rejects_neighbours(text: str) -> None:
    project = load_project(Path("projects/pmb"))
    result = solve(text, project.registry, tracing=False)
    facts = (
        list(result.store.by_kind(SemanticGraphNode))
        + list(result.store.by_kind(SemanticGraphEdge))
    )
    assert not any(
        fact.provenance.source.startswith("semantic/intransitive-")
        and fact.provenance.source.endswith("-finite-theme")
        for fact in facts
    )


def test_pmb_typed_finite_theme_categories_are_dormant_in_cogs() -> None:
    text = "It waned."
    project = load_project(Path("projects/cogs"))
    result = solve(text, project.registry, tracing=False)
    assert project_result(result, text, project.registry).empty


def test_pmb_typed_agent_adverb_projects_complete_graph() -> None:
    text = "Neris zephyred serenely."
    project = load_project(Path("projects/pmb"))
    result = solve(text, project.registry, tracing=False)
    graph = project_result(
        result, text, project.registry, allow_legacy_bridge=False
    )
    assert graph.node_keys() == {
        ("const:neris", "entity"),
        ("x1", "event"),
        ("x99", "entity"),
    }
    assert graph.edge_keys() == {
        ("type", "const:neris", "", "male"),
        ("event", "x1", "", "zephyr"),
        ("type", "x99", "", "time"),
        ("role", "x1", "const:neris", "agent"),
    }
    assert {edge.evidence_source for edge in graph.edges} == {
        "semantic/intransitive-male-name-agent-adverb"
    }


@pytest.mark.parametrize(
    "text",
    [
        "He zephyred serenely.",
        "Alice zephyred serenely.",
        "Neris zephyred.",
        "Neris zephyred loudly.",
        "Neris waned serenely.",
        "Neris zephyred serenely again.",
        "Neris was zephyred serenely.",
        "Neris might zephyr serenely.",
        "Neris did not zephyr serenely.",
        "Neris zephyred a relic serenely.",
        "Neris zephyred serenely and smiled.",
        "Did Neris zephyr serenely?",
        "Alice said Neris zephyred serenely.",
    ],
)
def test_pmb_typed_agent_adverb_rejects_neighbours(text: str) -> None:
    project = load_project(Path("projects/pmb"))
    result = solve(text, project.registry, tracing=False)
    facts = (
        list(result.store.by_kind(SemanticGraphNode))
        + list(result.store.by_kind(SemanticGraphEdge))
    )
    assert not any(
        fact.provenance.source
        == "semantic/intransitive-male-name-agent-adverb"
        for fact in facts
    )


def test_pmb_typed_agent_adverb_categories_are_dormant_in_cogs() -> None:
    text = "Neris zephyred serenely."
    project = load_project(Path("projects/cogs"))
    result = solve(text, project.registry, tracing=False)
    assert project_result(result, text, project.registry).empty


def test_pmb_alignment_treats_local_variable_names_as_nonsemantic() -> None:
    expected = parse_pmb_sbn(
        'person.n.01 Name "Neris" polish.v.01 Agent -1 '
        "artifact.n.01 polish.v.01 Theme -1"
    )
    got = ProjectionGraph(
        nodes=(
            ProjectionNode("const:neris", "entity"),
            ProjectionNode("x1", "event"),
            ProjectionNode("x2", "entity"),
        ),
        edges=(
            ProjectionEdge("event", "x1", label="polish"),
            ProjectionEdge("role", "x1", "const:neris", "agent"),
            ProjectionEdge("type", "x2", label="artifact"),
        ),
    )
    aligned = _align_projection_refs(got, expected)
    assert not aligned.node_keys() - expected.node_keys()
    assert not aligned.edge_keys() - expected.edge_keys()


def test_pmb_builder_parses_strict_four_line_records() -> None:
    builder = _load_builder()
    records = builder.parse_split(
        "p01/d0001\nSynthetic sentence.\n"
        "object.n.01 glow.v.01 Theme -1\n\n"
    )
    assert [(record.item_id, record.text) for record in records] == [
        ("p01/d0001", "Synthetic sentence."),
    ]
    with pytest.raises(ValueError, match="four-line"):
        builder.parse_split("p01/d0001\nSynthetic sentence.\n")


def test_pmb_project_declares_protected_test() -> None:
    project = load_project(Path("projects/pmb"))
    assert project.doc.projection is not None
    assert project.doc.projection.adapter == "pmb"
    assert not project.doc.projection.legacy_bridge
    assert project.projection_slice_inspectable("train")
    assert project.projection_slice_inspectable("development")
    assert not project.projection_slice_inspectable("test")


def test_pmb_training_items_disable_the_legacy_bridge(corpus_inputs) -> None:
    project = load_project(Path("projects/pmb"))
    training, = corpus_inputs
    assert training.split == "train"
    items = project.projection_items(training.split)
    assert items and all(not item.legacy_bridge for item in items)


@pytest.mark.parametrize(
    "text",
    [
        "Somebody giggled.",
        "Nobody snoozed.",
        "Everybody smirked.",
        "Someone sneezed.",
    ],
)
def test_indefinite_pronouns_are_not_promoted_to_sentence_initial_names(
    text: str,
) -> None:
    project = load_project(Path("projects/pmb"))
    result = solve(text, project.registry, tracing=False)
    assert project_result(
        result, text, project.registry, allow_legacy_bridge=False
    ).empty


@pytest.mark.parametrize(
    "text",
    [
        "Neris saw a zephyrstone.",
    ],
)
def test_pmb_role_quarantine_declines_disputed_verb_roles(text: str) -> None:
    project = load_project(Path("projects/pmb"))
    result = solve(text, project.registry, tracing=False)
    assert project_result(
        result, text, project.registry, allow_legacy_bridge=False
    ).empty


@pytest.mark.parametrize(
    "text",
    [
        "Neris saw a zephyrstone.",
    ],
)
def test_pmb_role_quarantine_does_not_change_cogs_projection(text: str) -> None:
    project = load_project(Path("projects/cogs"))
    result = solve(text, project.registry, tracing=False)
    assert not project_result(result, text, project.registry).empty


def test_pmb_indefinite_common_agent_projects_complete_graph() -> None:
    text = "A zephyrstone buzzes."
    project = load_project(Path("projects/pmb"))
    result = solve(text, project.registry, tracing=False)
    graph = project_result(
        result, text, project.registry, allow_legacy_bridge=False
    )
    assert graph.node_keys() == {
        ("x1", "entity"),
        ("x2", "event"),
    }
    assert graph.edge_keys() == {
        ("type", "x1", "", "zephyrstone"),
        ("event", "x2", "", "buzz"),
        ("role", "x2", "x1", "agent"),
    }
    assert {edge.evidence_source for edge in graph.edges} == {
        "semantic/intransitive-indefinite-common-agent"
    }


@pytest.mark.parametrize(
    "text",
    [
        "The zephyrstone buzzes.",
        "Zephyrstones buzzes.",
        "Neris buzzes.",
        "Someone buzzes.",
        "Zephyrstone buzzes.",
        "A zephyrstone might buzzes.",
        "A zephyrstone is buzzes.",
        "A zephyrstone does not buzzes.",
        "A zephyrstone buzzes loudly.",
        "A zephyrstone buzzes near Neris.",
        "A zephyrstone buzzes a bell.",
        "A zephyrstone buzzes and smiles.",
    ],
)
def test_pmb_indefinite_common_agent_rejects_neighbouring_shapes(
    text: str,
) -> None:
    project = load_project(Path("projects/pmb"))
    result = solve(text, project.registry, tracing=False)
    assert project_result(
        result, text, project.registry, allow_legacy_bridge=False
    ).empty


def test_pmb_indefinite_common_agent_membership_is_dormant_in_cogs() -> None:
    text = "A zephyrstone buzzes."
    project = load_project(Path("projects/cogs"))
    result = solve(text, project.registry, tracing=False)
    assert project_result(result, text, project.registry).empty


@pytest.mark.parametrize(
    ("text", "gender"),
    [
        ("Neris smiled.", "male"),
        ("Alice sneezed.", "female"),
    ],
)
def test_pmb_typed_name_simple_past_agent_projects_complete_graph(
    text: str,
    gender: str,
) -> None:
    project = load_project(Path("projects/pmb"))
    result = solve(text, project.registry, tracing=False)
    graph = project_result(
        result, text, project.registry, allow_legacy_bridge=False
    )
    name = text.split()[0].casefold()
    event = text.split()[1].removesuffix(".")
    event = project.registry.verb_lemmas[event]
    assert graph.node_keys() == {
        (f"const:{name}", "entity"),
        ("x0", "entity"),
        ("x1", "event"),
    }
    assert graph.edge_keys() == {
        ("type", f"const:{name}", "", gender),
        ("type", "x0", "", "time"),
        ("event", "x1", "", event),
        ("role", "x1", f"const:{name}", "agent"),
    }
    expected_source = f"semantic/intransitive-{gender}-name-simple-past-agent"
    assert {edge.evidence_source for edge in graph.edges} == {expected_source}


@pytest.mark.parametrize(
    "text",
    [
        "He smiled.",
        "Everybody smiled.",
        "A zephyrstone smiled.",
        "The zephyrstone smiled.",
        "Neris danced.",
        "Neris smiles.",
        "Neris was smiling.",
        "Neris might smile.",
        "Neris did not smile.",
        "Neris smiled loudly.",
        "Neris smiled near Alice.",
        "Neris smiled a smile.",
        "Neris smiled and sneezed.",
        "Did Neris smile?",
        "Alice said Neris smiled.",
        "Orin smiled.",
        "Neris laughed.",
    ],
)
def test_pmb_typed_name_simple_past_agent_rules_reject_neighbours(
    text: str,
) -> None:
    project = load_project(Path("projects/pmb"))
    result = solve(text, project.registry, tracing=False)
    facts = (
        list(result.store.by_kind(SemanticGraphNode))
        + list(result.store.by_kind(SemanticGraphEdge))
    )
    assert not any(
        fact.provenance.source
        in {
            "semantic/intransitive-male-name-simple-past-agent",
            "semantic/intransitive-female-name-simple-past-agent",
        }
        for fact in facts
    )


def test_pmb_typed_name_rules_are_dormant_in_cogs() -> None:
    text = "Neris smiled."
    project = load_project(Path("projects/cogs"))
    result = solve(text, project.registry, tracing=False)
    graph = project_result(result, text, project.registry)
    assert ("event", "x1", "", "smile") in graph.edge_keys()
    assert not any(
        edge.kind == "type" and edge.label in {"male", "female", "time"}
        for edge in graph.edges
    )


@pytest.mark.parametrize(
    ("text", "subject_ref", "subject_type", "source"),
    [
        (
            "Neris reserved a zephyrstone.",
            "const:neris",
            "male",
            "semantic/transitive-male-name-simple-past-indefinite-theme",
        ),
        (
            "He reserved a zephyrstone.",
            "x0",
            "male",
            "semantic/transitive-male-pronoun-simple-past-indefinite-theme",
        ),
        (
            "She reserved a zephyrstone.",
            "x0",
            "female",
            "semantic/transitive-female-pronoun-simple-past-indefinite-theme",
        ),
        (
            "We reserved a zephyrstone.",
            "x0",
            "person",
            "semantic/transitive-person-pronoun-simple-past-indefinite-theme",
        ),
    ],
)
def test_pmb_typed_subject_past_transitive_projects_complete_graph(
    text: str,
    subject_ref: str,
    subject_type: str,
    source: str,
) -> None:
    project = load_project(Path("projects/pmb"))
    result = solve(text, project.registry, tracing=False)
    graph = project_result(
        result, text, project.registry, allow_legacy_bridge=False
    )
    assert graph.node_keys() == {
        (subject_ref, "entity"),
        ("x1", "event"),
        ("x3", "entity"),
        ("x99", "entity"),
    }
    assert graph.edge_keys() == {
        ("type", subject_ref, "", subject_type),
        ("event", "x1", "", "reserve"),
        ("type", "x3", "", "zephyrstone"),
        ("type", "x99", "", "time"),
        ("role", "x1", subject_ref, "agent"),
        ("role", "x1", "x3", "theme"),
    }
    assert {edge.evidence_source for edge in graph.edges} == {source}


@pytest.mark.parametrize(
    "text",
    [
        "A zephyrstone reserved a chair.",
        "Everybody reserved a chair.",
        "Orin reserved a chair.",
        "Neris reserved the chair.",
        "Neris reserved chairs.",
        "Neris reserved Alice.",
        "Neris reserved a wooden chair.",
        "Neris danced a chair.",
        "Neris reserves a chair.",
        "Neris was reserving a chair.",
        "Neris might reserve a chair.",
        "Neris did not reserve a chair.",
        "Neris reserved a chair for Alice.",
        "Neris reserved a chair quickly.",
        "Neris reserved a chair and smiled.",
        "Did Neris reserve a chair?",
        "Alice said Neris reserved a chair.",
    ],
)
def test_pmb_typed_subject_past_transitive_rejects_neighbours(
    text: str,
) -> None:
    project = load_project(Path("projects/pmb"))
    result = solve(text, project.registry, tracing=False)
    facts = (
        list(result.store.by_kind(SemanticGraphNode))
        + list(result.store.by_kind(SemanticGraphEdge))
    )
    assert not any(
        fact.provenance.source.startswith("semantic/transitive-")
        and fact.provenance.source.endswith("-simple-past-indefinite-theme")
        for fact in facts
    )


def test_pmb_past_transitive_categories_are_dormant_in_cogs() -> None:
    text = "Neris reserved a zephyrstone."
    project = load_project(Path("projects/cogs"))
    result = solve(text, project.registry, tracing=False)
    facts = (
        list(result.store.by_kind(SemanticGraphNode))
        + list(result.store.by_kind(SemanticGraphEdge))
    )
    assert not any(
        fact.provenance.source.startswith("semantic/transitive-")
        and fact.provenance.source.endswith("-simple-past-indefinite-theme")
        for fact in facts
    )


@pytest.mark.parametrize(
    "category",
    [
        "semantic_pmb_recipient_at_verb",
        "semantic_pmb_recipient_to_verb",
        "semantic_indefinite_common_agent_verb",
        "semantic_pmb_finite_theme_common_noun_verb",
        "semantic_pmb_agent_adverb_verb",
    ],
)
def test_pmb_exact_verb_forms_are_local_to_pmb(category: str) -> None:
    pmb = load_project(Path("projects/pmb")).registry
    cogs = load_project(Path("projects/cogs")).registry
    assert category in pmb.surface_only_categories
    assert pmb.category_members[category]
    assert pmb.cat_members_deep(category) == sorted(pmb.category_members[category])
    assert not cogs.cat_members_deep(category)


def _recipient_pp_cases():
    for verb, event in [
        ("smiled", "smile"), ("snickered", "snicker"),
        ("waved", "wave"), ("yelled", "yell"),
    ]:
        yield (f"Neris {verb} at Alice.", event, "const:neris", "const:alice",
               "male", "female", "male-name-at-female-name")
        yield (f"He {verb} at her.", event, "x0", "x3",
               "male", "female", "male-pronoun-at-female-pronoun")
        yield (f"She {verb} at me.", event, "x0", "x3",
               "female", "person", "female-pronoun-at-person-pronoun")
        yield (f"Everyone {verb} at me.", event, "x0", "x3",
               "person", "person", "person-quantifier-at-person-pronoun")
    for verb, event in [("apologized", "apologize"), ("nodded", "nod")]:
        yield (f"Neris {verb} to her.", event, "const:neris", "x3",
               "male", "female", "male-name-to-female-pronoun")
        yield (f"Neris {verb} to me.", event, "const:neris", "x3",
               "male", "person", "male-name-to-person-pronoun")
        yield (f"He {verb} to me.", event, "x0", "x3",
               "male", "person", "male-pronoun-to-person-pronoun")


@pytest.mark.parametrize(
    ("text", "event", "agent_ref", "recipient_ref", "agent_type", "recipient_type", "reader"),
    list(_recipient_pp_cases()),
)
def test_pmb_recipient_pp_projects_complete_graph(
    text: str,
    event: str,
    agent_ref: str,
    recipient_ref: str,
    agent_type: str,
    recipient_type: str,
    reader: str,
) -> None:
    project = load_project(Path("projects/pmb"))
    result = solve(text, project.registry, tracing=False)
    graph = project_result(
        result, text, project.registry, allow_legacy_bridge=False
    )
    assert graph.node_keys() == {
        (agent_ref, "entity"),
        ("x1", "event"),
        (recipient_ref, "entity"),
        ("x99", "entity"),
    }
    assert graph.edge_keys() == {
        ("type", agent_ref, "", agent_type),
        ("event", "x1", "", event),
        ("type", recipient_ref, "", recipient_type),
        ("type", "x99", "", "time"),
        ("role", "x1", agent_ref, "agent"),
        ("role", "x1", recipient_ref, "recipient"),
    }
    assert {edge.evidence_source for edge in graph.edges} == {
        f"semantic/recipient-pp-{reader}"
    }


def test_pmb_recipient_roles_do_not_supply_missing_antecedents() -> None:
    registry = load_project(Path("projects/pmb")).registry
    result = solve("He smiled at her.", registry, tracing=False)
    assert {(gap.surface, gap.need) for gap in result.premises[0].deficiency_details()} == {
        ("He", "refers"), ("her", "refers"),
    }


@pytest.mark.parametrize(
    "text",
    [
        "A zephyrstone waved at Alice.",
        "Orin waved at Alice.",
        "Neris waved at a zephyrstone.",
        "Neris waved Alice.",
        "Neris waved to Alice.",
        "Neris nodded at Alice.",
        "He smiled to me.",
        "Neris danced at Alice.",
        "Neris wave at Alice.",
        "Neris waves at Alice.",
        "He smile at her.",
        "He smiles at her.",
        "Everyone waves at me.",
        "Neris nods to me.",
        "He apologize to me.",
        "Neris was waving at Alice.",
        "She has smiled at me.",
        "Neris had nodded to her.",
        "He will apologize to me.",
        "Neris did not wave at Alice.",
        "Neris did not nod to her.",
        "Neris waved at Alice yesterday.",
        "Today Neris nodded to me.",
        "He smiled at her before she waved at me.",
        "Neris nodded to me every morning.",
        "Neris waved at Alice from a chair.",
        "Neris waved at Alice and smiled.",
        "Did Neris wave at Alice?",
        "Mary said Neris waved at Alice.",
    ],
)
def test_pmb_recipient_pp_rules_reject_neighbours(text: str) -> None:
    project = load_project(Path("projects/pmb"))
    result = solve(text, project.registry, tracing=False)
    facts = (
        list(result.store.by_kind(SemanticGraphNode))
        + list(result.store.by_kind(SemanticGraphEdge))
    )
    assert not any(
        fact.provenance.source.startswith("semantic/recipient-pp-")
        for fact in facts
    )
