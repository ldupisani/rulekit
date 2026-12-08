"""Rule Explorer traces authored routes and checks selected input positions."""

import asyncio
import json
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import pytest

from rulekit.data.project import load_project
from rulekit.data.schemas import MatchToken
from rulekit.generation import generate_candidate
from rulekit.kernel.engine import analyze
from rulekit.kernel.model import Unit, Word
from rulekit.kernel.patterns import match_sequence, trace_pattern_positions
from rulekit.generation.rule_explorer import ExploreIndex, _uses_written_form, generate_use, verify_use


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
members:
  bird: [finch, wren]
  bird_action: [nest, nested, perch, perched]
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
