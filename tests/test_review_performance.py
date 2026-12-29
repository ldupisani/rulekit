"""Optimization boundaries for exact review replay and generation catalogues."""
from dataclasses import replace
import json
import sys

import pytest

from rulekit.data.project import load_project
from rulekit.execution import exhaustive


@pytest.fixture(scope="module")
def curated():
    return load_project("projects/curated")


def test_filtered_views_share_lexicon_but_keep_reader_sets_separate(curated):
    reg = curated.registry
    target = next(a.id for a in reg.asks if a.alternate_forms)
    other = reg.without_ask(target)
    removed = reg.without_rule(reg.rules[0].id)
    assert other._surface_categories is reg._surface_categories
    assert removed._sense_categories is reg._sense_categories
    assert removed.ask_forms is reg.ask_forms
    assert removed.rules == reg.rules[1:]
    assert other.rules is reg.rules
    assert other.ask_forms == tuple(a for a in reg.ask_forms if a.id != target)
    assert all(k[0] != target for k in other.structural_question_pronouns)
    assert len({reg.fingerprint, removed.fingerprint, other.fingerprint}) == 3
    assert reg.choice_fingerprint == removed.choice_fingerprint == other.choice_fingerprint
    assert not hasattr(other, "_disk_revision")
    token = exhaustive.set(True)
    try:
        reference = reg.without_ask(target)
        assert reference.ask_forms == other.ask_forms
        assert reference.structural_question_pronouns == other.structural_question_pronouns
        assert reference._surface_categories is not reg._surface_categories
    finally:
        exhaustive.reset(token)


def test_literal_prefilter_keeps_alternates_optionals_and_unanchored_forms(curated):
    from rulekit.data.schemas import AskRule
    from rulekit.kernel.engine import analyze
    from rulekit.kernel.patterns import match_ask

    ask = AskRule(id="ask/test", resolves={"consumer": "c"}, match={"question": [
        {"lit": ["how", "which"]}, {"opt": [{"lit": "many"}]}, {"lit": "books"},
    ]}, alternate_forms={"other": {"question": [{"lit": "where"}]}})
    generic = AskRule(id="ask/generic", resolves={"consumer": "c"},
                      match={"question": [{"slot": "thing", "type": "noun"}]})
    reg = replace(curated.registry, asks=(ask, generic))
    assert list(reg.candidate_asks({"books"})) == [generic]
    assert list(reg.candidate_asks({"which", "books"})) == [ask, generic]
    assert list(reg.candidate_asks({"where"})) == [reg.ask_forms[1], generic]
    reduced = reg.without_ask(ask.id)
    assert list(reduced.candidate_asks({"how", "books", "where"})) == [generic]
    for question in ("How many books?", "Which books?", "Where?", "The books?"):
        reading = analyze(question, reg)
        fast = match_ask(reading, reg)
        token = exhaustive.set(True)
        try:
            assert match_ask(reading, reg) == fast
        finally:
            exhaustive.reset(token)


def test_ask_catalog_cache_preserves_choices_and_invalidates(tmp_path, monkeypatch, curated):
    from rulekit.generation import ask_generation as generation
    from rulekit.generation.candidate import AskAvailability

    monkeypatch.setenv("RULEKIT_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("RULEKIT_TEST_CACHE", "1")
    monkeypatch.setattr(generation, "_ASK_AVAILABILITY_CACHE", generation.OrderedDict())
    reg = replace(curated.registry, fingerprint="catalog")
    reg.__dict__["_disk_revision"] = reg.fingerprint
    project = replace(curated, registry=reg, root=tmp_path)
    calls = []

    def build(p):
        calls.append(p.registry.fingerprint)
        return [AskAvailability("q", None, False, ("context",), ("missing_evidence",),
                                ({"id": "a", "supported_modes": ["answerable"]},),
                                evidence_strategy="linked premises",
                                forms=({"id":"mean","contexts":[["list"]]},))]

    monkeypatch.setattr(generation, "_build_ask_availability", build)
    read = generation.list_ask_availability
    row, = read(project)
    row.interpretations[0]["supported_modes"].clear()
    row.forms[0]["contexts"][0].clear()
    original = read(project)
    assert original[0].interpretations[0]["supported_modes"] == ["answerable"]
    assert original[0].forms[0]["contexts"] == [["list"]]
    generation._ASK_AVAILABILITY_CACHE.clear()
    assert read(project) == original
    assert calls == ["catalog"]
    (tmp_path / "generation.yaml").write_text("format: rulekit/generation@1\nnames: [Mira]\n")
    read(project)
    read(replace(project, registry=replace(reg)))  # in-memory view with the same fingerprint
    monkeypatch.setenv("RULEKIT_TEST_CACHE", "0")
    read(project)
    assert calls == ["catalog"] * 4


def test_holder_index_preserves_every_pair_in_generation_order(curated):
    from rulekit.generation.fillers import _lexical_fillers, _measure_holder_pairs

    registry = curated.registry
    nouns = _lexical_fillers(registry, sense="noun")
    pairs = _measure_holder_pairs(nouns, registry)
    assert pairs
    token = exhaustive.set(True)
    try:
        assert pairs == _measure_holder_pairs(nouns, registry)
    finally:
        exhaustive.reset(token)


def test_availability_witness_cannot_poison_full_generation(curated, monkeypatch):
    from rulekit.data.schemas import MatchToken
    from rulekit.generation import fillers

    registry = curated.registry
    fixtures = fillers._load_fixtures(curated.root)
    monkeypatch.setattr(fillers, "_DOMAIN_CACHE", fillers.OrderedDict())
    monkeypatch.setattr(fillers, "_FILLER_CACHE", fillers.OrderedDict())
    token = MatchToken(slot="item", type="counted", value_min=2)
    witness = fillers._domain(token, registry, fixtures, witness_only=True)
    assert len(witness) == 1 and witness[0].value >= 2
    full = fillers._domain(token, registry, fixtures)
    assert len(full) > 64 and full[:1] == witness
    assert fillers._domain(token, registry, fixtures, witness_only=True) == witness
    impossible = token.model_copy(update={"value_min": 10**10})
    assert not fillers._domain(impossible, registry, fixtures, witness_only=True)


def test_bound_ask_does_not_survive_changes_to_reading_store_or_registry(curated, monkeypatch):
    from rulekit.kernel import patterns
    from rulekit.kernel.engine import solve

    reg = curated.registry
    result = solve("Mira is 8 years old. How old is Mira?", reg, tracing=False)
    assert result.value == 8
    question, store = result.question, result.store
    saved = patterns.BoundAsk.bind(question, reg, store)
    assert saved.selected is not None
    calls = []
    original = patterns.match_ask

    def count(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(patterns, "match_ask", count)
    assert patterns.bound_selection(question, reg, store, saved) is saved.selected
    assert not calls
    reduced = reg.without_ask(saved.selected[0].id)
    alternate = patterns.bound_selection(question, reduced, store, saved)
    assert alternate is None or alternate[0].id != saved.selected[0].id
    fact = store.facts.pop()
    patterns.bound_selection(question, reg, store, saved)
    store.facts.append(fact)
    question.record("test", question.units[0], {"pattern_consumed": True}, "accounting")
    patterns.bound_selection(question, reg, store, saved)
    assert len(calls) == 3


def test_shared_selection_matches_full_solve_for_each_discourse(curated, monkeypatch):
    from rulekit.kernel import patterns
    from rulekit.kernel.engine import solve

    calls = []
    original = patterns.match_ask

    def count(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(patterns, "match_ask", count)
    for text in (
        "Mira is 8 years old. How old is Mira?",
        "Mira has 8 books. How many books does she have?",
        "Mira has 8 books. Anna has 5 books. How many books does she have?",
        "How many books does she have?",
    ):
        calls.clear()
        optimized = solve(text, curated.registry)
        fast = len(calls)
        calls.clear()
        token = exhaustive.set(True)
        try:
            ordinary = solve(text, curated.registry)
        finally:
            exhaustive.reset(token)
        assert optimized.answer == ordinary.answer
        assert optimized.veto == ordinary.veto
        assert optimized.deficiencies() == ordinary.deficiencies()
        assert fast <= len(calls)
        if optimized.answer.committed:
            assert fast < len(calls)


def test_saved_review_reuses_only_its_own_bound_ask(curated, monkeypatch):
    from rulekit.kernel import patterns
    from rulekit.kernel.engine import solve

    calls = []
    original = patterns.match_ask

    def count(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(patterns, "match_ask", count)
    reg = curated.registry
    result = solve("Mira is 8 years old. How old is Mira?", reg, retain_ask=True)
    calls.clear()
    selected = result.matched_ask(reg)
    assert selected and not calls
    other = result.matched_ask(reg.without_ask(selected[0].id))
    assert other is None or other[0].id != selected[0].id
    assert len(calls) == 1


def test_control_metrics_count_real_scope_and_removal_solves(curated):
    pytest.importorskip("fastapi")
    from rulekit.generation.ask_verification import AskVerification, verified_ask_review
    from rulekit.server.review_refresh import _timed_check

    question = "How many pages does Fia read on day three?"
    text = "On day three Fia reads 5 pages. " + question
    check = AskVerification(
        source="Indexed completion", kind="recall", expected=5,
        premise_rule="arithmetic/indexed-completion-amount-label", evidence="proof",
        declines=[question, text.replace("on day three?", "on day two?")],
    )
    draft = verified_ask_review(curated, "ask/stated-indexed-completion", text, question, check)
    row = dict(draft.model_dump(), id="example", verdict="valid")
    _, result, _, _, controls = _timed_check(curated, row)
    assert result["status"] == "current"
    assert controls == {"scope": 2, "scope_without_ask": 2, "without_ask": 1, "without_premise": 1}
    row["ask_scenario"]["verification"]["declines"] = [text]
    _, result, _, _, controls = _timed_check(curated, row)
    assert result["status"] == "regressed"
    assert controls == {"scope": 1, "without_premise": 1}


@pytest.mark.parametrize("changed", ["registry", "coverage_sha256", "controls"])
def test_benchmark_detects_a_difference_even_with_equal_totals(monkeypatch, changed):
    from rulekit.validation import review_benchmark

    def run(command, *, text, env):
        phase = command[-1]
        assert env["RULEKIT_TEST_CACHE"] == ("0" if phase == "reference" else "1")
        row = {"registry": "a", "coverage_sha256": "b",
               "controls": {} if phase == "warm" else {"scope": 2, "without_ask": 1}}
        if phase == "reference":
            row[changed] = {"scope": 1, "without_ask": 2} if changed == "controls" else "c"
        return json.dumps(row)

    monkeypatch.setattr(sys, "argv", ["review_benchmark", "--verify"])
    monkeypatch.setattr(review_benchmark.subprocess, "check_output", run)
    with pytest.raises(SystemExit, match="reference .* differ"):
        review_benchmark.main()


def test_premise_index_keeps_order_question_fallback_and_removal(curated):
    from rulekit.data.match_index import scan_premises
    from rulekit.data.schemas import PatternRule

    rules = (
        PatternRule(id="test/either", match={"sentence": [
            {"lit": ["books", "pens"]}, {"opt": [{"lit": "here"}]}, {"lit": "arrive"},
        ]}),
        PatternRule(id="test/unanchored", match={"sentence": [{"slot": "thing", "type": "noun"}]}),
        PatternRule(id="test/late", phase="post-saturation", match={
            "sentence": [{"lit": "here"}], "question": [{"lit": "where"}],
        }),
    )
    reg = replace(curated.registry, rules=rules)
    for view in (reg, reg.without_rule(rules[0].id), reg.without_ask(reg.asks[0].id)):
        for question in (True, False):
            for phase in ("read", "post-saturation"):
                for words in ("books pens arrive", "pens arrive", "here", "arrive", "where", ""):
                    args = phase, question, set(words.split())
                    assert list(view.candidate_premises(*args)) == list(scan_premises(view.rules, *args))


def test_compiled_starts_preserve_optional_overlapping_and_anchored_matches(curated):
    from rulekit.data.schemas import PatternRule
    from rulekit.kernel.engine import analyze
    from rulekit.kernel.patterns import match_all

    rules = tuple(PatternRule(id=f"test/r{index}", match={"sentence": seq})
                  for index, seq in enumerate((
                      [{"lit": ["books", "pens"], "at_start": True}],
                      [{"lit": "books"}, {"lit": "and"}, {"lit": "books"}],
                      [{"opt": [{"lit": "and"}]}, {"lit": "books"}],
                      [{"lit": "the", "consume_skipped": True}, {"lit": "books"}],
                      [{"lit": "books"}, {"lit": "and", "lookahead": True}],
                  )))
    reg = replace(curated.registry, rules=rules)
    assert id(rules[0].match["sentence"]) in reg.match_limits
    assert id(rules[-1].match["sentence"]) not in reg.match_limits
    for text in ("The books and books and books.", "Pens.", "Mira has the books.", "Books"):
        reading = analyze(text, reg)
        for rule in rules:
            for overlap in (False, True):
                seq = rule.match["sentence"]
                found = match_all(reading, seq, reg, overlapping=overlap)
                token = exhaustive.set(True)
                try:
                    assert found == match_all(reading, seq, reg, overlapping=overlap)
                finally:
                    exhaustive.reset(token)


def test_phrase_and_formula_indexes_preserve_units_and_decisions(curated):
    from rulekit.kernel.engine import analyze

    from rulekit.kernel.model import _jsonable

    def units(reading):
        return [(u.uid, u.surface, _jsonable(u.features)) for u in reading.units]

    reg = curated.registry
    assert reg.without_rule(reg.rules[0].id).lexical_phrases is reg.lexical_phrases
    for text in ("How many books are in front of the box?", "Cato has twenty-one books.",
                 "Fia visits amusement parks.", "H2SO4 and H2O.", "He is in the park.", "NaCl, then CO2."):
        fast = analyze(text, reg)
        token = exhaustive.set(True)
        try:
            reference = analyze(text, reg)
        finally:
            exhaustive.reset(token)
        assert units(fast) == units(reference)
        assert [d.to_json() for d in fast.decisions] == [d.to_json() for d in reference.decisions]


def test_compatibility_checks_replay_an_incremental_prefix():
    from itertools import product
    from rulekit.generation.constraints import _Candidates, _assignments

    seen = []

    def source():
        for n in range(5):
            seen.append(n)
            yield n

    candidates = _Candidates(source())
    assert candidates and seen == [0]
    pairs = _assignments(candidates, candidates)
    assert next(pairs) == (0, 0)
    assert next(pairs) == (0, 1)
    assert seen == [0, 1]
    assert list(pairs) == list(product(range(5), repeat=2))[2:]
    assert list(candidates) == seen == list(range(5))
    assert not _Candidates([])


def test_catalogue_cache_bounds_lifetime_and_registry_identity(curated):
    from rulekit.generation.catalog_cache import CatalogueCache, catalogue_for, with_catalogue

    cache = CatalogueCache(curated.registry, max_entries=2, max_candidates=3)
    cache.put("full", [1, 2])
    cache.put("empty", [])
    assert cache.get("full") == [1, 2]
    cache.put("another", [3])
    assert cache.get("empty") is None
    cache.put("another", [3, 4])
    assert cache.get("full") is None
    cache.put("oversize", list(range(4)))
    assert cache.get("oversize") is None

    @with_catalogue
    def nested(project):
        return catalogue_for(project.registry)

    @with_catalogue
    def outer(project):
        scope = catalogue_for(project.registry)
        assert nested(project) is scope
        other = replace(project, registry=replace(project.registry))
        assert catalogue_for(other.registry) is None
        assert nested(other) is not scope
        assert nested(project) is scope
        raise ValueError("leave the scope")

    with pytest.raises(ValueError, match="leave the scope"):
        outer(curated)
    assert catalogue_for(curated.registry) is None


def test_review_worker_limit_preserves_interactive_capacity(monkeypatch):
    pytest.importorskip("fastapi")
    from rulekit.server import review_refresh as refresh

    monkeypatch.setattr(refresh.os, "process_cpu_count", lambda: 10, raising=False)
    monkeypatch.delenv("RULEKIT_REVIEW_WORKERS", raising=False)
    assert refresh._worker_count() == 6
    for requested, expected in (("2", 2), ("200", 9), ("0", 1), ("bad", 6)):
        monkeypatch.setenv("RULEKIT_REVIEW_WORKERS", requested)
        assert refresh._worker_count() == expected
    monkeypatch.setattr(refresh.os, "process_cpu_count", lambda: 1)
    assert refresh._worker_count() == 1


def test_narrow_measure_domains_preserve_licensed_order_and_inflections(curated):
    from rulekit.generation.catalog_cache import with_catalogue
    from rulekit.generation.fillers import _attributive_counted_fillers, _lexical_fillers

    @with_catalogue
    def domains(project):
        reg = project.registry
        nouns = _lexical_fillers(reg, sense="noun", category="duration_measure")
        pairs = _attributive_counted_fillers(
            reg, head_category="duration_measure", modifier_category="duration_measure",
        )
        return nouns, pairs

    nouns, pairs = domains(curated)
    assert nouns and pairs
    token = exhaustive.set(True)
    try:
        reg = curated.registry
        expected = _lexical_fillers(reg, sense="noun", category="duration_measure")
        assert expected == nouns
        assert pairs == [
            row for row in _attributive_counted_fillers(reg, stream=True)
            if reg.word_in_category(row.identity, "duration_measure")
            and reg.word_in_category(row.qualifier, "duration_measure")
        ]
    finally:
        exhaustive.reset(token)
