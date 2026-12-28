"""Rule Explorer traces authored routes and checks selected input positions."""

import asyncio
import json
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import pytest

from rulekit.data.project import load_project
from rulekit.data.schemas import MatchToken
from rulekit.generation import generate_candidate
from rulekit.generation.fillers import _Filler
from rulekit.generation.modifier_frames import ModifierBudget, ModifierFrames
from rulekit.kernel.engine import analyze
from rulekit.kernel.model import Unit, Word
from rulekit.kernel.patterns import match_sequence, trace_pattern_positions
from rulekit.generation.rule_explorer import (
    ExploreIndex, ExploreUseInput, _uses_written_form, generate_use, verify_use,
)


@pytest.fixture
def project_root(tmp_path):
    pack = tmp_path / "packs" / "fixture"
    pack.mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("format: rulekit/project@1\nname: fixture\npacks: [fixture]\n")
    (pack / "pack.yaml").write_text("format: rulekit/pack@1\nname: fixture\n")
    (pack / "lexicon.yaml").write_text("""\
format: rulekit/lexicon@1
entries:
  vessel: {senses: [noun, verb], plural: vessels}
  urn: {senses: [noun], plural: urns}
  still: {senses: [adverb]}
  rests: {senses: [verb]}
  remain: {senses: [verb]}
  inspect: {senses: [verb]}
""")
    (pack / "categories.yaml").write_text("""\
format: rulekit/categories@1
categories:
  container_form: {parent: noun, disjoint_with: [person_kind]}
  portable_form: {parent: noun, includes: [container_form]}
  person_kind: {parent: noun}
  vessel_verb: {parent: verb}
  pause_adverb: {parent: adverb}
members:
  container_form: [vessel, urn]
  vessel_verb: [vessel]
  pause_adverb: [still]
""")
    (pack / "rules.yaml").write_text("""\
format: rulekit/rules@1
templates:
  rest:
    parameters:
      tail: {lit: [rests, remain]}
    rule:
      generation: reader-only
      match:
        sentence:
          - {slot: item, cat: portable_form, number: plural}
          - opt:
            - {slot: pause, cat: pause_adverb}
          - {parameter: tail}
          - {slot: other, cat: container_form, number: singular}
      emits:
        - {fact: quantity, entity: '{item}', measure: '{other}', value: '1'}
variants:
  - id: fixture/rest
    template: rest
rules:
  - id: fixture/bounded
    generation: reader-only
    match:
      sentence:
        - {slot: item, cat: portable_form, counted: true, value_min: 7}
        - {lit: remain}
    consumes: [item]
    emits:
      - {fact: quantity, entity: '{item}', measure: '{item}', value: '{item.value}'}
  - id: fixture/guarded
    generation: reader-only
    match:
      sentence:
        - {slot: item, type: noun}
        - {lit: rests}
    where:
      - slot_not_category: {slot: item, cat: portable_form}
    emits:
      - {fact: quantity, entity: '{item}', measure: '{item}', value: '1'}
  - id: fixture/verb
    generation: reader-only
    match:
      sentence:
        - {slot: item, cat: vessel_verb}
        - {lit: remain}
    emits:
      - {fact: quantity, entity: '{item}', measure: '{item}', value: '1'}
  - id: fixture/broad
    match:
      sentence:
        - {slot: item, type: noun}
        - {lit: inspect}
    emits:
      - {fact: quantity, entity: '{item}', measure: '{item}', value: '1'}
asks:
  - id: fixture/inspect
    match:
      question:
        - {lit: inspect}
        - {slot: item, cat: portable_form}
    resolves: {consumer: single-entity, entity: '{item}', measure: '{item}'}
""")
    return tmp_path


@pytest.fixture
def catalog(project_root):
    return ExploreIndex(load_project(project_root))


def lookup(catalog, word, rule_id, route, path, *, scope="sentence"):
    selected = catalog.selected_use(rule_id, scope, path, word, route)
    assert selected is not None
    return selected


def test_category_neighborhood_preserves_relationship_meaning_and_positions(catalog):
    category = catalog.category("portable_form", related="pause_adverb", offset=0, limit=20)
    assert category["ancestry"] == ["portable_form", "noun"]
    assert category["direct_members"] == []
    assert category["members"] == ["urn", "urns", "vessel", "vessels"]
    assert {edge["kind"] for edge in category["relationships"]} == {"parent", "includes"}
    assert category["co_uses"] == [("container_form", 1), ("pause_adverb", 1)]
    assert category["total"] == 1
    [rule] = category["rules"]
    [position] = rule["related_positions"]
    assert position["label"] == "pause · sentence 2.1"
    assert position["source"]["label"] == "fixture/rest token 2.1"
    container = catalog.category("container_form", related=None, offset=0, limit=20)
    assert any(edge["kind"] == "disjoint" for edge in container["relationships"])


def test_word_forms_absence_guards_and_specific_routes(catalog):
    exact = catalog.word("vessels", include_forms=False, kind="all", offset=0, limit=20)
    assert exact["forms"][0]["senses"] == {"noun": "vessel"}
    rules = {rule["id"]: rule for rule in exact["rules"]}
    assert "fixture/verb" not in rules
    [route] = rules["fixture/rest"]["positions"]
    assert route["path"] == (0,)
    assert route["membership"]["path"] == ("vessel", "container_form", "portable_form")
    assert {hit["route"] for hit in rules["fixture/guarded"]["positions"]} == {"type", "condition"}
    assert rules["fixture/inspect"]["kind"] == "ask"
    [bounded] = rules["fixture/bounded"]["positions"]
    assert bounded["requirements"]["value_min"] == 7

    related = catalog.word("vessels", include_forms=True, kind="all", offset=0, limit=20)
    assert {item["word"] for item in related["forms"]} == {"vessel", "vessels"}
    # Starting with the noun-only plural cannot smuggle a homographic verb in.
    assert "fixture/verb" not in {rule["id"] for rule in related["rules"]}
    singular = catalog.word("vessel", include_forms=True, kind="all", offset=0, limit=20)
    verb = next(rule for rule in singular["rules"] if rule["id"] == "fixture/verb")
    assert [hit["form"] for hit in verb["positions"]] == ["vessel"]


def test_broad_trace_is_promoted_even_when_exact_example_generation_is_unavailable(catalog):
    options = dict(include_forms=False, kind="pattern", offset=0, limit=20)
    broad = catalog.word("urns", **options, view="broad", reference_year=2026)
    [rule] = broad["rules"]
    assert rule["id"] == "fixture/broad"
    [position] = rule["positions"]
    assert position["evidence"] == "broad"
    assert position["example"]["status"] == "unavailable"
    assert "'urns'" in position["example"]["detail"]
    selector = ExploreUseInput(
        fingerprint=broad["fingerprint"], rule_id=rule["id"], scope=position["scope"],
        path=position["path"], word=position["spelling"], route=position["route"],
        senses=position["lexical_senses"], reference_year=2026,
    )
    result = catalog.check_use(selector)
    assert result["detail"] == position["example"]["detail"]
    verified = catalog.check_use(selector.model_copy(update={"text": "Urns inspect."}))
    assert verified["status"] == "confirmed"
    focused = catalog.word("urns", **options, view="focused", reference_year=2026)
    assert focused["rules"][0]["id"] == "fixture/broad"
    [confirmed] = focused["rules"][0]["positions"]
    assert confirmed["evidence"] == "confirmed"
    assert confirmed["confirmation"] == {"text": "Urns inspect.", "bindings": ["Urns"]}
    assert focused["counts"]["broad"] == broad["counts"]["broad"] - 1
    assert catalog.word("urns", **options, view="broad", reference_year=2025)["total"] == broad["total"]


def test_category_exclusion_only_appears_under_rule_conditions(catalog):
    options = dict(include_forms=False, kind="pattern", offset=0, limit=20)
    broad = catalog.word("vessels", **options, view="broad")
    assert "fixture/guarded" not in {rule["id"] for rule in broad["rules"]}
    conditions = catalog.word("vessels", **options, view="conditions")
    rule = next(rule for rule in conditions["rules"] if rule["id"] == "fixture/guarded")
    excluded = next(hit for hit in rule["positions"] if hit["route"] == "type")
    [reason] = excluded["constraints"]
    assert excluded["evidence"] == "condition"
    assert (reason["name"], reason["status"]) == ("slot_not_category", "excluded")
    assert reason["source"]["kind"] == "rule-where"


def test_verification_tracks_exact_form_through_optional_and_literal_positions(catalog):
    target = lookup(catalog, "vessels", "fixture/rest", "category", (0,))
    assert verify_use(catalog, *target, "Vessels still remain urn.", None)["status"] == "confirmed"
    assert verify_use(catalog, *target, "Urns still remain vessel.", None)["status"] == "no_match"

    bounded = lookup(catalog, "vessels", "fixture/bounded", "category", (0,))
    assert verify_use(catalog, *bounded, "7 vessels remain.", None)["status"] == "confirmed"
    assert verify_use(catalog, *bounded, "2 vessels remain.", None)["status"] == "no_match"

    literal = lookup(catalog, "rests", "fixture/rest", "literal", (2,))
    assert verify_use(catalog, *literal, "Vessels rests urn.", None)["status"] == "confirmed"
    assert verify_use(catalog, *literal, "Vessels remain urn. It rests.", None)["status"] == "no_match"
    optional = lookup(catalog, "still", "fixture/rest", "category", (1, 0))
    assert verify_use(catalog, *optional, "Vessels remain urn.", None)["status"] == "no_match"

    ask = lookup(catalog, "vessels", "fixture/inspect", "category", (1,), scope="question")
    assert verify_use(catalog, *ask, "Inspect vessels?", None)["status"] == "confirmed"
    assert generate_use(catalog, *target, 42, None)["status"] == "unavailable"


@pytest.fixture
def agreement_catalog(project_root):
    pack = project_root / "packs" / "fixture"
    with (pack / "lexicon.yaml").open("a") as lexicon:
        lexicon.write("""\
  nest: {senses: [verb], number: plural}
  nested: {senses: [verb], verb: {lemma: nest}}
  perch: {senses: [verb], number: plural}
  perched: {senses: [verb], verb: {lemma: perch}}
  finch: {senses: [noun], plural: finches}
  wren: {senses: [noun], plural: wrens}
  beside: {senses: [preposition]}
""")
    (pack / "agreement-categories.yaml").write_text("""\
format: rulekit/categories@1
categories:
  bird: {parent: noun}
  bird_action: {parent: verb}
  resting_action: {parent: bird_action}
  wren_kind: {parent: bird}
  perch_marker: {parent: preposition}
members:
  bird: [finch, wren]
  bird_action: [nest, nested, perch, perched]
  resting_action: [perch, perched]
  wren_kind: [wren]
  perch_marker: [beside]
attribute_compatibility:
  perch_marker: [wren_kind]
adposition_roles:
  nominal-perch:
    preposition_category: perch_marker
    object_category: wren_kind
    host_category: container_form
""")
    (pack / "agreement-rules.yaml").write_text("""\
format: rulekit/rules@1
rules:
  - id: fixture/agreement
    match:
      sentence:
        - {slot: subject, type: entity, common_noun_cat: bird}
        - {slot: action, cat: bird_action, finite_form: true}
        - {lit: beside}
        - {slot: peer, type: entity, common_noun_cat: bird}
        - {slot: echo, cat: bird_action, finite_form: true}
    where:
      - same_lemma: [action, echo]
      - number_compatible: [subject, action]
      - number_compatible: [peer, echo]
      - distinct: [subject, peer]
    emits:
      - {fact: quantity, entity: '{subject}', measure: '{action}', value: '1'}
  - id: fixture/fixed-agreement
    generation: reader-only
    match:
      sentence:
        - {slot: subject, cat: bird, number: singular}
        - {slot: action, cat: bird_action, finite_form: true}
        - {lit: beside}
        - {slot: echo, cat: resting_action, finite_form: true}
    where:
      - number_compatible: [subject, action]
      - same_lemma: [action, echo]
    emits:
      - {fact: quantity, entity: '{subject}', measure: '{action}', value: '1'}
""")
    return ExploreIndex(load_project(project_root))


@pytest.mark.parametrize("path", [(1,), (4,)])
def test_generate_exact_plural_verb_with_agreeing_entity(agreement_catalog, path):
    target = lookup(agreement_catalog, "nest", "fixture/agreement", "category", path)
    generated = generate_use(agreement_catalog, *target, 42, None)
    assert generated["status"] == "confirmed", generated
    assert generated["bindings"] == ["nest"]
    assert "perch" not in generated["text"]
    clauses = generated["text"].casefold().split(" beside ")
    clause = clauses[0 if path == (1,) else 1]
    assert clause.split()[0] in {"finches", "wrens"}

    bad_agreement = "Finch nest beside wrens nest." if path == (1,) else "Finches nest beside wren nest."
    assert verify_use(agreement_catalog, *target, bad_agreement, None)["status"] == "no_match"


def test_generate_exact_plural_entity_from_explorer(agreement_catalog):
    target = lookup(agreement_catalog, "wrens", "fixture/agreement", "category", (0,))
    generated = generate_use(agreement_catalog, *target, 42, None)
    assert generated["status"] == "confirmed", generated
    assert [word.casefold() for word in generated["bindings"]] == ["wrens"]


@pytest.mark.parametrize(("word", "predicate"), [("nest", "number_compatible"), ("nested", "same_lemma")])
def test_fixed_agreement_excludes_incompatible_forms(agreement_catalog, word, predicate):
    result = agreement_catalog.word(word, include_forms=False, kind="pattern", offset=0, limit=20)
    rule = next(rule for rule in result["rules"] if rule["id"] == "fixture/fixed-agreement")
    [position] = rule["positions"]
    assert position["evidence"] == "condition"
    assert [reason["name"] for reason in position["constraints"]] == [predicate]
    assert result["rules"][0]["id"] == "fixture/agreement"


def test_modifier_predicates_must_use_the_same_object(agreement_catalog):
    reg = agreement_catalog.project.registry
    assert reg.modifier_frame_compatible("beside", "finch", "finch")
    assert reg.attribute_applies_to("beside", "wren")
    frames = ModifierFrames(
        "prep", [("prep", "host", "object", "noun", None)], [("prep", "object", False, ())],
    )
    known = {"prep": _Filler("beside", "beside"), "host": _Filler("finch", "finch")}

    def domain(slot):
        return (_Filler("finch", "finch"), _Filler("wren", "wren"))

    assert frames.supports(reg, known, domain) is False
    assert frames.supports(reg, {**known, "host": _Filler("urn", "urn")}, domain) is True


def test_modifier_budget_distinguishes_unknown_from_incompatibility(agreement_catalog):
    reg = agreement_catalog.project.registry
    budget = ModifierBudget(1)
    frames = ModifierFrames("prep", [("prep", "host", "object", "noun", None)], [], budget)
    known = {
        "prep": _Filler("beside", "beside"),
        "host": _Filler("urn", "urn"),
        "object": _Filler("finch", "finch"),
    }
    assert frames.supports(reg, known, lambda slot: ()) is None
    assert budget.remaining == 0
    assert frames.supports(reg, known, lambda slot: ()) is None


def test_identity_lock_leaves_grammatical_number_open(agreement_catalog):
    candidate = generate_candidate(
        agreement_catalog.project, rule_id="fixture/agreement", seed=42,
        locked_bindings={"peer": "wren"}, identity_bindings={"echo": "nest"},
    )
    assert candidate.target_status == "matched"
    assert candidate.target_bindings["echo"] == "nested"


def test_generate_arrange_at_each_affine_verb_position():
    project = load_project(Path(__file__).resolve().parents[1] / "projects" / "curated")
    catalog = ExploreIndex(project)
    rule_id = "arithmetic/affine-frame-relation"
    positions = {position.token.slot: position.path for position in catalog.positions[rule_id]}
    for slot, seed in (("verb", 42), ("echo_verb", 42), ("echo_verb", 1)):
        target = lookup(catalog, "arrange", rule_id, "type", positions[slot])
        generated = generate_use(catalog, *target, seed, None)
        assert generated["status"] == "confirmed", generated
        assert generated["bindings"] == ["arrange"]
        assert "the number of " in generated["text"]


def test_preflight_uses_branch_agreement_and_determiner_domains():
    project = load_project(Path(__file__).resolve().parents[1] / "projects" / "curated")
    catalog = ExploreIndex(project)
    rule_id = "arithmetic/comparison-repeated-predicate-difference"
    tail = next(pos.path for pos in catalog.positions[rule_id] if pos.token.slot == "tail")
    rule, position, hit = lookup(catalog, "arrange", rule_id, "type", tail)
    result = generate_use(catalog, rule, position, hit, 17, None)
    assert result["status"] == "unavailable"
    assert "number compatible across std, tail" in result["detail"]

    rule_id = "arithmetic/account-activity-duration"
    target = lookup(catalog, "brother", rule_id, "category", (0,))
    result = generate_use(catalog, *target, 42, None)
    assert result["status"] == "confirmed", result
    assert result["text"].casefold().startswith("the brother ")


def test_generated_asks_agree_and_choose_words_for_their_roles():
    project = load_project(Path(__file__).resolve().parents[1] / "projects" / "curated")
    catalog = ExploreIndex(project)
    ask_id = "ask/acquired-batch-bare-have-left-after-removal"
    target = lookup(catalog, "apples", ask_id, "category", (2,), scope="question")
    result = generate_use(catalog, *target, 17, None)
    assert result["status"] == "confirmed", result
    assert result["text"].startswith(("How many apples does ", "How many apples did "))
    assert any(
        f"{adj} apples" in result["text"]
        for adj in project.registry.lexicon
        if project.registry.word_in_category(adj, "item_defect_or_spoilage_attribute")
    )
    assert "deleting" not in result["text"]

    ask_id = "ask/combined-schedule-attendance-duration"
    target = lookup(catalog, "minutes", ask_id, "category", (2,), scope="question")
    result = generate_use(catalog, *target, 42, None)
    assert result["status"] == "confirmed", result
    assert " spend " in result["text"]


def test_affine_modifier_preflight_distinguishes_reader_and_generation_constraints():
    project = load_project(Path(__file__).resolve().parents[1] / "projects" / "curated")
    catalog = ExploreIndex(project)
    identifier = "arithmetic/affine-times-as-many"
    path = next(position.path for position in catalog.positions[identifier] if position.token.slot == "pp_prep")
    for word, view in (("with", "conditions"), ("of", "broad"), ("in", "broad"), ("into", "broad")):
        page = catalog.word(word, include_forms=False, kind="pattern", offset=0, limit=50, view=view)
        rule = next(rule for rule in page["rules"] if rule["id"] == identifier)
        hit = next(hit for hit in rule["positions"] if hit["path"] == path)
        if word == "with":
            assert hit["constraints"][0]["name"] == "slot_not_category"
        elif word in {"of", "in"}:
            assert hit["example"]["status"] == "unavailable"
            assert f"category requirements exclude '{word}' at pp_prep" in hit["example"]["detail"]
            assert generate_use(catalog, *lookup(catalog, word, identifier, "category", path), 42, None) == {
                "status": "unavailable", "detail": hit["example"]["detail"],
            }
        else:
            assert hit["example"]["status"] == "can_try"
            generated = generate_use(catalog, *lookup(catalog, word, identifier, "category", path), 7, None)
            assert generated["status"] == "confirmed", generated
            assert generated["bindings"] == [word]


def test_trace_positions_follow_span_backtracking_and_lookahead(catalog):
    reg = catalog.project.registry
    reading = analyze("Vessels still remain urn.", reg)
    tokens = [
        MatchToken(slot="prefix", span=True),
        MatchToken(opt=[MatchToken(lit="still"), MatchToken(lit="urn")]),
        MatchToken(lit="remain"),
        MatchToken(slot="vessel", type="noun"),
        MatchToken(lit=".", lookahead=True, consume_skipped=True),
    ]
    ordinary = match_sequence(reading, tokens, reg)
    with trace_pattern_positions():
        traced = match_sequence(reading, tokens, reg)
    assert traced == ordinary
    assert ordinary.token_units is None
    assert [(path, tuple(unit.surface for unit in units))
            for path, units in sorted(traced.token_units.items())] == [
        ((0,), ("Vessels", "still")),
        ((2,), ("remain",)),
        ((3,), ("urn",)),
        ((4,), (".",)),
    ]
    assert traced.token_units[(4,)][0].uid not in traced.consumed


def test_qualifier_verification_does_not_confirm_another_role_with_same_lemma(catalog):
    reg = catalog.project.registry
    features = {"senses": ["noun"], "lemma": "vessel", "qualifier": "urn"}
    words = (Word("urns", 0), Word("urn", 1), Word("vessel", 2))
    ambiguous = Unit(1, words, features)
    unambiguous = Unit(2, words[1:], features)
    assert not _uses_written_form(ambiguous, "qualifier", "urns", {"noun"}, reg)
    assert _uses_written_form(unambiguous, "qualifier", "urn", {"noun"}, reg)


async def request(app, method, url, body=None):
    target = urlsplit(url)
    messages = []
    sent_body = False

    async def receive():
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": json.dumps(body).encode() if body else b""}
        await asyncio.Event().wait()

    async def send(message):
        messages.append(message)

    await app({
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1", "method": method, "scheme": "http",
        "path": target.path, "raw_path": target.path.encode(),
        "query_string": target.query.encode(), "root_path": "",
        "headers": [(b"content-type", b"application/json")],
        "client": ("127.0.0.1", 1), "server": ("localhost", 80),
    }, receive, send)
    data = b"".join(message.get("body", b"") for message in messages)
    return messages[0]["status"], json.loads(data)


def test_explore_refreshes_after_validated_save_and_rejects_stale_positions(project_root):
    pytest.importorskip("fastapi")
    pytest.importorskip("markdown_it")
    from rulekit.server.app import create_app

    app = create_app(project_root)
    path = project_root / "packs" / "fixture" / "categories.yaml"
    original = path.read_text()

    async def check():
        code, word = await request(app, "GET", "/api/explore/word?" + urlencode({"word": "vessels"}))
        assert code == 200
        body = {
            "fingerprint": word["fingerprint"], "rule_id": "fixture/rest",
            "scope": "sentence", "path": [0], "word": "vessels",
            "route": "category", "text": "Vessels remain urn.",
        }
        assert (await request(app, "POST", "/api/explore/verify", body))[1]["status"] == "confirmed"
        _, rejected = await request(app, "PUT", "/api/doc", {"path": str(path), "content": "invalid"})
        assert rejected["ok"] is False
        assert (await request(app, "POST", "/api/explore/verify", body))[0] == 200

        _, saved = await request(app, "PUT", "/api/doc", {
            "path": str(path), "content": original.replace("includes: [container_form]", "includes: []"),
        })
        assert saved["ok"] is True
        assert (await request(app, "POST", "/api/explore/verify", body))[0] == 409
        _, category = await request(app, "GET", "/api/explore/category?name=portable_form")
        assert category["members"] == []
        assert category["fingerprint"] != word["fingerprint"]

    asyncio.run(check())


def test_rule_detail_and_suggestions_cover_patterns_and_asks(catalog):
    assert "fixture/rest" in catalog.suggestions("rest", "rule")
    assert "fixture/inspect" in catalog.suggestions("inspect", "rule")

    detail = catalog.rule("fixture/rest")
    assert detail["kind"] == "pattern"
    assert detail["generation"] == "reader-only"
    assert detail["literals"] == ["remain", "rests"]
    assert {cat["category"] for cat in detail["categories"]} == {
        "container_form", "pause_adverb", "portable_form",
    }
    assert any(pos["slot"] == "pause" and pos["optional"] for pos in detail["positions"])

    ask = catalog.rule("fixture/inspect")
    assert ask["kind"] == "ask"
    assert [cat["category"] for cat in ask["categories"]] == ["portable_form"]


def test_word_graph_preserves_membership_dag_exclusions_and_confirmed_status(catalog):
    graph = catalog.graph("word", "vessels", word_view="focused")
    assert graph["root"] == {"id": "word:vessels", "kind": "word", "key": "vessels"}
    node_ids = {node["id"] for node in graph["nodes"]}
    assert {"word:vessels", "cat:container_form", "cat:portable_form", "rule:fixture/rest"} <= node_ids
    edges_by_key = {(e["source_id"], e["target_id"], e["kind"]): e for e in graph["edges"]}
    assert ("word:vessels", "cat:container_form", "direct_member") in edges_by_key
    assert ("cat:container_form", "cat:portable_form", "includes") in edges_by_key
    assert ("cat:portable_form", "rule:fixture/rest", "rule_slot") in edges_by_key
    # Guarded rule exclusion is surfaced distinctly via rule_excluded.
    assert ("word:vessels", "rule:fixture/guarded", "rule_excluded") in edges_by_key or (
        "cat:portable_form", "rule:fixture/guarded", "rule_excluded"
    ) in edges_by_key
    # Broad rule is omitted by default in focused view, with an explicit overflow pill.
    assert "rule:fixture/broad" not in node_ids
    assert any(ov["bucket"] == "broad_rules" and ov["remaining"] >= 1 for ov in graph["overflows"])

    # Expanding broad_rules reveals fixture/broad cleanly.
    expanded = catalog.graph("word", "vessels", expand_bucket="broad_rules", offset=0)
    assert "rule:fixture/broad" in {node["id"] for node in expanded["nodes"]}

    # Session verification promotes the edge evidence to confirmed.
    selector = ExploreUseInput(
        fingerprint=graph["fingerprint"], rule_id="fixture/rest", scope="sentence",
        path=[0], word="vessels", route="category", text="Vessels remain urn.",
    )
    assert catalog.check_use(selector)["status"] == "confirmed"
    after = catalog.graph("word", "vessels", word_view="focused")
    confirmed_edge = next(
        e for e in after["edges"]
        if e["source_id"] == "cat:portable_form" and e["target_id"] == "rule:fixture/rest"
    )
    assert confirmed_edge["evidence"] == "confirmed"


def test_category_and_rule_graphs_handle_ternary_frames_contrast_and_overflows(agreement_catalog):
    # Category root with contrast & semantic_roles enabled surfaces ternary frame node cleanly.
    cat_graph = agreement_catalog.graph(
        "category", "container_form",
        edge_families=["membership", "taxonomy", "contrast", "semantic_roles", "rule_focused"],
    )
    nodes = {n["id"]: n for n in cat_graph["nodes"]}
    assert "cat:person_kind" in nodes
    assert any(e["kind"] == "disjoint" for e in cat_graph["edges"])
    frames = [n for n in cat_graph["nodes"] if n["kind"] == "frame"]
    assert len(frames) == 1
    assert frames[0]["meta"]["frame_kind"] == "adposition_role"
    assert frames[0]["meta"]["role"] == "nominal-perch"
    frame_spokes = [e for e in cat_graph["edges"] if e["target_id"] == frames[0]["id"] or e["source_id"] == frames[0]["id"]]
    assert {e["label"] for e in frame_spokes} == {"preposition", "object", "host"}

    # Rule root merges multiple slots of the same category cleanly without duplicate edges.
    rule_graph = agreement_catalog.graph("rule", "fixture/agreement", depth=2)
    assert rule_graph["root"] == {"id": "rule:fixture/agreement", "kind": "rule", "key": "fixture/agreement"}
    node_ids = {n["id"] for n in rule_graph["nodes"]}
    assert {"cat:bird", "cat:bird_action", "word:beside"} <= node_ids
    bird_edges = [e for e in rule_graph["edges"] if e["source_id"] == "cat:bird" and e["target_id"] == "rule:fixture/agreement"]
    assert len(bird_edges) == 1
    assert set(bird_edges[0]["label"].split(", ")) == {"subject", "peer"}
    assert len(bird_edges[0]["positions"]) == 2

    # Tight bucket_limit emits deterministic overflow and pages cleanly.
    small = agreement_catalog.graph("category", "bird_action", bucket_limit=3)
    assert any(ov["bucket"] == "members" and ov["remaining"] == 1 for ov in small["overflows"])
    page2 = agreement_catalog.graph("category", "bird_action", bucket_limit=3, expand_bucket="members", offset=3)
    assert len([n for n in page2["nodes"] if n["kind"] == "word"]) == 1


def test_explore_rule_and_graph_http_endpoints(project_root):
    pytest.importorskip("fastapi")
    pytest.importorskip("markdown_it")
    from rulekit.server.app import create_app

    app = create_app(project_root)

    async def check():
        code, search = await request(app, "GET", "/api/explore/search?mode=rule&q=fixture")
        assert code == 200
        assert "fixture/rest" in search["suggestions"]

        code, rule = await request(app, "GET", "/api/explore/rule?" + urlencode({"id": "fixture/rest"}))
        assert code == 200
        assert rule["id"] == "fixture/rest"
        assert rule["literals"] == ["remain", "rests"]

        code, _ = await request(app, "GET", "/api/explore/rule?id=does/not-exist")
        assert code == 404

        code, graph = await request(
            app, "GET",
            "/api/explore/graph?" + urlencode({
                "root_kind": "category",
                "root_id": "portable_form",
                "edge_families": "membership,taxonomy,rule_focused",
            }),
        )
        assert code == 200
        assert graph["root"]["id"] == "cat:portable_form"
        assert "cat:container_form" in {n["id"] for n in graph["nodes"]}

        code, _ = await request(
            app, "GET",
            "/api/explore/graph?" + urlencode({
                "root_kind": "word", "root_id": "vessels", "edge_families": "bogus_family",
            }),
        )
        assert code == 422

        code, _ = await request(app, "GET", "/api/explore/graph?root_kind=category&root_id=unknown_cat")
        assert code == 404

    asyncio.run(check())
