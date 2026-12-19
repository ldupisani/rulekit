"""An amount belongs to a participant, item and observation scope."""

import pytest
from pydantic import ValidationError

from rulekit.data.project import load_project
from rulekit.data.schemas import MatchToken
from rulekit.generation import generate_candidate
from rulekit.generation.sample import GenerationError
from rulekit.kernel import deixis
from rulekit.kernel.engine import solve
from rulekit.kernel.model import Quantity, Relation
from rulekit.kernel.patterns import run_rules
from rulekit.server.api import _fact_json


@pytest.mark.parametrize("verb, item, ask", [
    ("sold", "books", "did Mira sell"),
    ("has", "cards", "does Mira have"),
])
@pytest.mark.parametrize("scope, rival", [
    ("in the library", "at the park"),
    ("on Monday", "on Tuesday"),
    ("in March", "in April"),
])
def test_comparison_operands_must_share_the_requested_scope(registry, verb, item, ask, scope, rival):
    def read(base="", modifier="", requested="", trailing=""):
        text = (
            f"Nora {verb} 6 {item}{base}. Mira {verb} 4 more {item}{modifier} than Nora{trailing}. "
            f"How many {item} {ask}{requested}?"
        )
        return solve(text, registry)

    same = " " + scope
    other = " " + rival
    assert read().value == 10
    result = read(same, same, same)
    assert result.value == 10
    relation, = result.store.by_kind(Relation)
    derived, = [q for q in result.store.by_kind(Quantity) if q.entity == "mira"]
    assert derived.provenance.scope == relation.provenance.scope is not None
    for base in ("", other):
        for requested in ("", same, other, " on Wednesday"):
            result = read(base, same, requested)
            assert not result.answer.committed
            assert not any(q.entity == "mira" for q in result.store.by_kind(Quantity))
    assert not read(same, same).answer.committed
    assert not read(same, same, other).answer.committed
    assert not read(trailing=same).answer.committed
    assert not read(requested=same).answer.committed


@pytest.mark.parametrize("scope, dimension", [
    ("on Monday", deixis.TIME), ("in the library", deixis.PLACE),
])
def test_plural_participants_retain_their_observation_scope(registry, scope, dimension):
    premise = f"The teachers sold 6 books {scope}. Mira sold 4 more books {scope} than the teachers. "
    text = premise + f"How many books did Mira sell {scope}?"
    result = solve(text, registry)
    assert result.value == solve(text, registry, tracing=False).value == 10
    assert any(o.source == "comparison/operand" and o.dimension == dimension and o.outcome == "bound"
               for o in result.log.journal.observations)
    missing = premise.replace(" " + scope, "", 1) + "How many books did Mira sell?"
    declined = solve(missing, registry)
    assert not declined.answer.committed
    assert not any(q.entity == "mira" for q in declined.store.by_kind(Quantity))


@pytest.mark.parametrize("phrase, expected", [
    ("as many", 6), ("twice as many", 12), ("half as many", 3),
])
def test_multiplier_keeps_the_site_on_both_operands(registry, phrase, expected):
    text = (f"Nora has 6 cards in the library. Mira has {phrase} cards in the library as Nora. "
            "How many cards does Mira have in the library?")
    assert solve(text, registry).value == expected
    assert not solve(text.replace(" in the library", "", 1), registry).answer.committed
    assert not solve(text.replace("in the library", "at the park", 1), registry).answer.committed
    assert not solve(text.replace(" in the library?", "?"), registry).answer.committed


@pytest.mark.parametrize("repeat", ["", " sold"])
def test_each_operand_keeps_its_own_explicit_date(registry, repeat):
    premise = f"Mira sold 4 more books on Tuesday than Nora{repeat} on Monday. "
    forward = ("Nora sold 6 books on Monday. " + premise
               + "How many books did Mira sell on Tuesday?")
    inverse = ("Mira sold 10 books on Tuesday. " + premise
               + "How many books did Nora sell on Monday?")
    for text, expected, other in [(forward, 10, "Monday"), (inverse, 6, "Tuesday")]:
        result = solve(text, registry)
        assert result.value == expected
        row, = result.store.by_kind(Relation)
        assert row.provenance.scope.time == "tuesday"
        assert row.provenance.standard_scope.time == "monday"
        assert _fact_json(row)["comparison_scope"] == {"time": "tuesday"}
        assert _fact_json(row)["standard_scope"] == {"time": "monday"}
        assert not solve(text.rsplit(" ", 1)[0] + f" {other}?", registry).answer.committed
    assert not solve(forward.replace("Monday", "Friday", 1), registry).answer.committed


@pytest.mark.parametrize("text", [
    "Nora sold 6 books in the library. Mira sold 4 more books than Nora. How many books did Mira sell?",
    "Nora sold 6 books. Mira sold 4 more books about the topic than Nora. How many books did Mira sell?",
    "Nora sold 6 books. Mira sold 4 more books in her library than Nora. How many books did Mira sell?",
    "Mira sold 4 more books on Monday than Nora. How many more books did Mira sell than Nora?",
    "Mira sold 4 more books in the library than Nora. How many more books did Mira sell than Nora?",
    "Nora has 6 cards on Monday. Mira has 4 more. How many cards does Mira have?",
    "Nora has 6 cards. Lana has 10 cards. Mira has 4 more. How many cards does Mira have?",
    "Mira has 4 more. How many cards does Mira have?",
])
def test_restricted_or_ambiguous_counts_cannot_answer_an_unrestricted_ask(registry, text):
    assert not solve(text, registry).answer.committed


def test_a_predicated_standard_can_have_an_independent_event(registry):
    story = "Mira sold twice as many books in the library as Nora did. Nora sold 7 books. "
    assert solve(story + "How many did Mira sell?", registry).value == 14
    assert solve(story + "How many books did Mira sell in the library?", registry).value == 14
    assert not solve(story + "How many books did Mira sell at the park?", registry).answer.committed
    assert not solve(story + "How many books did Mira sell?", registry).answer.committed
    assert not solve(story.replace(" did.", ".") + "How many did Mira sell?", registry).answer.committed
    assert not solve(story + "Mira sold 5 cards. How many did Mira sell?", registry).answer.committed


@pytest.mark.parametrize("container", ["basket", "box"])
def test_holder_relative_inventory_keeps_each_owner(registry, container):
    story = (f"Nora has 6 cards in her {container}. Mira has 2 more cards in her {container}. "
             "How many cards do Nora and Mira have together?")
    result = solve(story, registry)
    assert result.value == 14
    for q in result.store.by_kind(Quantity):
        assert q.provenance.scope.site.owner == q.entity_ref
    mismatch = story.replace("her " + container, "her jar", 1)
    assert not solve(mismatch, registry).answer.committed


def test_a_holder_is_not_an_additional_measure(registry):
    story = "The teacher has 8 pencils. The clerk has 3 more than the teacher."
    result = solve(story, registry)
    assert {(q.entity, q.measure, q.value) for q in result.store.by_kind(Quantity)} == {
        ("teacher", "pencil", 8), ("clerk", "pencil", 11),
    }


def comparisons(text, registry):
    """Inspect every reading, including any shorter candidate hidden by precedence."""
    reading, = solve(text, registry).premises
    return [fact for hit in run_rules(reading, registry, "read")
            for fact in hit.facts if isinstance(fact, Relation)]


@pytest.mark.parametrize("invalid, valid", [
    ("Mira shucked 4 more vampires than Nora shucked.", "Mira shucked 4 more oysters than Nora shucked."),
    ("Mira played 4 more suits than Nora.", "Mira played 4 more games than Nora."),
    ("The heater jumped 2 more dimes than the fan jumped.", "Mira jumped 2 more meters than Nora."),
    ("Mira jumped 2 more dimes than Nora did.", "Mira jumped 2 more meters than Nora did."),
    ("The painter eats 5 more heaters than the chef.", "The painter eats 5 more apples than the chef."),
    ("The pipe places 2 more credentials than the student.", "The basket has 3 more apples than the box."),
    ("The assignment throws 2 more hunts than the guard.", "Mira threw 3 more balls than Nora."),
    ("Mira eaten 3 more apples than Nora.", "Mira ate 3 more apples than Nora."),
    ("Mira plays 3 more games than Nora played.", "Mira played 3 more games than Nora played."),
    ("Mira fed 2 more cats than Nora feeds.", "Mira fed 2 more cats than Nora fed."),
    ("Mira played double as many games as Nora played.", "Mira played twice as many games as Nora played."),
    ("Mira sold 3 more books than Nora does.", "Mira sold 3 more books than Nora did."),
    ("Mira sold twice as many books as Nora does.", "Mira sold twice as many books as Nora did."),
    ("Mira has as many books as Nora did.", "Mira has as many books as Nora does."),
    ("Mira sold 2 more book than Nora.", "Mira sold 1 more book than Nora."),
    ("Mira sold 1 more books than Nora did.", "Mira sold 2 fewer books than Nora did."),
    ("The teacher found 1 fewer apples and 19 more pencils than the student.",
     "The teacher found 1 fewer apple and 19 more pencils than the student."),
    ("Mira sold 2 more books and 1 fewer cards than Nora.", "Mira sold 2 more books and 1 fewer card than Nora."),
])
def test_comparison_contract_applies_before_precedence(registry, invalid, valid):
    assert not comparisons(invalid, registry)
    assert comparisons(valid, registry)


@pytest.mark.parametrize("delta, expected", [
    ("1 more book", 7), ("1 fewer book", 5), ("0 fewer books", 6), ("2 fewer books", 4),
])
def test_count_direction_and_reader_zero(registry, delta, expected):
    text = f"Nora sold 6 books. Mira sold {delta} than Nora. How many books did Mira sell?"
    assert solve(text, registry).value == expected


def test_generation_preferences_are_typed():
    with pytest.raises(ValidationError, match="generation_positive_count"):
        MatchToken(slot="x", type="name", generation_positive_count=True)
    with pytest.raises(ValidationError, match="generation_proper_fraction"):
        MatchToken(slot="x", type="fraction", generation_proper_fraction=True)


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


def test_an_explicit_lock_preserves_reader_roles_and_does_not_mutate_defaults(project):
    def draw(locks=None):
        return generate_candidate(project, rule_id="arithmetic/anchored-relation",
                                  locked_bindings=locks, seed=11, generation_mode="strict")

    initial = draw()
    choice = {"who": "the basket", "verb": "has", "n": "3", "dir": "more",
              "item": "apples", "std": "the box"}
    assert draw(choice).target_status == "matched"
    with pytest.raises(GenerationError):
        draw({**choice, "verb": "eats"})
    assert draw().sentence == initial.sentence


@pytest.mark.parametrize("suffix", [
    "anchored-relation", "anchored-relation-conjoined-measures",
    "anchored-relation-postfix", "anchored-relation-possessive-kinship-standard",
    "anchored-relation-conjoined-anchor", "anchored-relation-elided",
    "anchored-relation-elided-standard", "anchored-relation-fully-elided",
    "as-many", "times-as-many", "fraction-as-many",
    "fraction-of-comparative-count", "affine-times-as-many", "affine-fraction-as-many",
    "as-many-qualified-measures", "times-as-many-qualified-measures",
    "fraction-as-many-qualified-measures", "affine-times-as-many-qualified-measures",
    "affine-fraction-qualified-measures", "comparison-repeated-predicate-fraction",
    "comparison-repeated-predicate-fraction-auxiliary",
    *("comparison-repeated-predicate-" + kind + ending
      for kind in ("difference", "multiple")
      for ending in ("", "-auxiliary", "-content", "-auxiliary-content")),
])
def test_strict_examples_have_semantic_support(project, suffix):
    reg = project.registry
    contextual = "elided" in suffix
    seeds = (11, 22, 44, 53, 88, 101) if suffix == "anchored-relation" else (22, 44)
    for seed in seeds:
        candidate = generate_candidate(
            project, rule_id="arithmetic/" + suffix, seed=seed, generation_mode="strict",
        )
        assert candidate.clean_reading and candidate.target_status == "matched", candidate.sentence
        assert not candidate.grammar_deficiencies and not candidate.lexical_relaxations
        slots = candidate.target_bindings
        assert not {"appos_det", "addition", "get", "pp_det"} & slots.keys()
        if "pp_prep" in slots:
            assert suffix == "affine-times-as-many"
            assert reg.word_in_category(slots["verb"], "delivery_verb")
        if "std_det" in slots:
            assert reg.word_in_category(slots["std_det"], "externally_deictic_possessive_determiner")
        for key in ("dir", "dir2"):
            if key in slots:
                assert reg.word_in_category(slots[key], "count_quantity_delta")
        for key in ("n", "n2"):
            if key in slots:
                assert int(slots[key]) > 0
        assert bool(candidate.context_before) == contextual
        result = solve(" ".join((*candidate.context_before, candidate.sentence)), reg)
        relations = result.store.by_kind(Relation)
        assert relations and not result.deficiencies()
        for row in relations:
            if "dir" in slots:
                assert row.offset != 0
            if "k" in slots:
                assert row.factor > 1
            if {"f", "share", "fraction"} & slots.keys():
                assert 0 < row.factor < 1
            if "topic" in slots:
                assert reg.word_in_category(row.measure, "depiction_noun")
                assert reg.word_in_category(row.measure_qualifier, "stationary_spatial_reference")
            elif "share" in slots:
                assert reg.word_in_category(row.verb, "purchase")
            elif "standard" in slots:
                assert row.measure_qualifier != row.standard_qualifier
                assert reg.word_in_category(row.measure_qualifier, "color_attribute")
                assert reg.word_in_category(row.standard_qualifier, "color_attribute")
            elif suffix == "affine-times-as-many":
                assert reg.word_in_category(row.verb, "physical_stock_comparison_verb")
            elif not contextual and suffix != "anchored-relation-conjoined-anchor":
                assert reg.word_in_category(row.verb, "standalone_count_predicate")
                for family, theme in (
                    ("eating_quantity_verb", "food"),
                    ("play_quantity_verb", "counted_play_object"),
                    ("production_quantity_verb", "standalone_product"),
                    ("transfer_out", "droppable_quantity_object"),
                    ("earning_quantity_verb", "currency_unit"),
                ):
                    if reg.word_in_category(row.verb, family):
                        assert reg.word_in_category(row.measure, theme)
        if contextual or suffix == "anchored-relation-conjoined-anchor":
            counts = result.store.by_kind(Quantity)
            assert len(counts) == 2
            assert all(q.value > 0 and q.value == int(q.value) for q in counts)
            if contextual:
                assert len({q.entity_ref for q in counts}) == 2
                assert len({q.measure for q in counts}) == 1
