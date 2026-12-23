"""A comparative conjunct has its own item, observation and standard."""

from dataclasses import replace

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_candidate
from rulekit.generation.sample import GenerationError
from rulekit.kernel.engine import solve
from rulekit.kernel.model import Quantity, Relation


FULL = "arithmetic/times-as-many-conjunct"
ELIDED_STANDARD = FULL + "-elided-standard"
ELIDED_ITEM = FULL + "-elided-item"
ANAPHOR = "arithmetic/anaphoric-multiplier-conjunct-many"


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


def matches(project, text):
    result = solve(text, project.registry)
    return {m.match.rule.id for m in result.document.rule_results[0]}


@pytest.mark.parametrize("ending", [
    "could", "could sell", "would sell", "will", "did not", "did yesterday",
    "did on Tuesday", "did in the library", "bought", "does", "and Cato",
])
def test_incomplete_standard_preserves_only_the_independent_count(project, ending):
    story = f"Nora sold 5 books. Mira sold 3 pens and twice as many books as Nora {ending}. "
    result = solve(story + "How many books did Mira sell?", project.registry)
    assert not result.answer.committed
    assert not any(q.entity == "mira" and q.measure == "book" for q in result.store.by_kind(Quantity))
    assert ELIDED_STANDARD not in {m.match.rule.id for m in result.document.rule_results[1]}
    assert solve(story + "How many pens did Mira sell?", project.registry).value == 3
    assert not solve(story + "How many did Mira sell?", project.registry).answer.committed


@pytest.mark.parametrize("ending", ["", " did", " sold"])
def test_explicit_standard_needs_its_own_actual_event(project, ending):
    story = f"Mira sold 3 pens and twice as many books as Nora{ending}. How many books did Mira sell?"
    assert solve("Nora sold 5 books. " + story, project.registry).value == 10
    for other in ("", "Nora has 5 books. ", "Nora could sell 5 books. ", "Nora sold 5 books on Tuesday. "):
        assert not solve(other + story, project.registry).answer.committed


def test_repeated_predicate_names_its_own_qualified_measure(project):
    story = "Mira has 3 pens and twice as many books as Nora has green pencils. "
    ask = "How many books does Mira have?"
    result = solve("Nora has 5 books. Nora has 2 green pencils. " + story + ask, project.registry)
    assert result.value == 4
    rel, = result.store.by_kind(Relation)
    assert (rel.measure, rel.standard_measure, rel.standard_qualifier) == ("book", "pencil", "green")
    for other in ("Nora has 5 books.", "Nora has 5 pencils.", "Nora has 5 blue pencils."):
        assert not solve(other + " " + story + ask, project.registry).answer.committed
    plain = story.replace("green ", "")
    assert solve("Mira has 8 books. " + plain + "How many pencils does Nora have?", project.registry).value == 4
    assert not solve("Mira has 8 books. Nora has 3 pencils. " + plain + ask, project.registry).answer.committed


@pytest.mark.parametrize("verb,query", [("has", "does Mira have"), ("sold", "did Mira sell")])
def test_combined_standard_needs_every_independent_member(project, verb, query):
    story = f"Mira {verb} 3 pens and twice as many books as Nora and Cato combined. How many books {query}?"
    first = f"Nora {verb} 5 books. "
    both = first + f"Cato {verb} 2 books. "
    result = solve(both + story, project.registry)
    assert result.value == 14
    rel, = result.store.by_kind(Relation)
    assert rel.standard_members == ("cato", "nora")
    assert not any(q.entity == rel.standard for q in result.store.by_kind(Quantity))
    for context in (first, first + f"Cato {verb} 2 pens. ", first + f"Cato {verb} 2 books on Monday. ",
                    both + f"Mira {verb} 9 books. "):
        assert not solve(context + story, project.registry).answer.committed


@pytest.mark.parametrize("verb,ask,scope,rival", [
    ("sold", "did Mira sell", "on Monday", "on Tuesday"),
    ("has", "does Mira have", "in the library", "at the park"),
])
def test_first_conjunct_scope_stays_local(project, verb, ask, scope, rival):
    premise = f"Nora {verb} 5 books. Mira {verb} 3 pens {scope} and twice as many books as Nora. "
    def read(item, modifier=""):
        return solve(premise + f"How many {item} {ask}{modifier}?", project.registry)
    result = read("pens", " " + scope)
    assert result.value == 3
    pens, = [q for q in result.store.by_kind(Quantity) if q.measure == "pen"]
    assert pens.provenance.scope
    rel, = result.store.by_kind(Relation)
    assert rel.provenance.scope is rel.provenance.standard_scope is None
    assert not read("pens", " " + rival).answer.committed
    assert not read("books", " " + scope).answer.committed
    assert read("books").value == 10


@pytest.mark.parametrize("continuation,second", [
    ("as many books", "books"), ("as many", "pens"), ("this many", "pens"), ("that many", "pens"),
])
def test_each_elliptical_event_has_its_own_day(project, continuation, second):
    story = f"Bira sold 3 pens on Monday and twice {continuation} on Tuesday. "
    def read(item, when):
        return solve(story + f"How many {item} did Bira sell {when}?", project.registry)
    assert read("pens", "on Monday").value == 3
    assert read(second, "on Tuesday").value == 6
    assert not read(second, "on Friday").answer.committed
    if second == "pens":
        assert read(second, "in total").value == 9
    else:
        assert not read("pens", "on Tuesday").answer.committed


@pytest.mark.parametrize("verb,first,second,bad", [
    ("sold", "eggs", "books", "teachers"),
    ("taught", "courses", "students", "avenues"),
    ("ate", "apples", "cookies", "pencils"),
    ("knitted", "hats", "sweaters", "donuts"),
    ("sewed", "shirts", "blouses", "birds"),
    ("brewed", "cups", "pots", "books"),
    ("crafted", "toys", "bracelets", "workers"),
    ("donated", "books", "shirts", "teachers"),
    ("contributed", "dollars", "cents", "trains"),
    ("spent", "dollars", "euros", "workers"),
    ("spent", "hours", "minutes", "workers"),
])
def test_one_verb_frame_applies_to_every_object(project, verb, first, second, bad):
    start = f"Bira {verb} 3 {first} and twice as many {second}"
    for rule, end in [(FULL, " as Cato."), (ELIDED_STANDARD, ".")]:
        assert rule in matches(project, start + end)
        for noun in (first, second):
            assert rule not in matches(project, start.replace(noun, bad) + end)
    assert FULL not in matches(project, start + f" as Cato {verb} {bad}.")


@pytest.mark.parametrize("text", [
    "The company donated 3 books and twice as many shirts as the school.",
    "The machine knitted 3 hats and twice as many sweaters as the robot.",
    "The dog ate 3 apples and twice as many cookies as the cat.",
    "The box has 3 pens and twice as many pencils as the bag.",
    "Bira sold 3 pens and twice as many books as their friend Cato.",
    "Bira sold 3 pens and twice as many books as my friend Cato.",
])
def test_reader_accepts_other_licensed_roles(project, text):
    assert FULL in matches(project, text)


@pytest.mark.parametrize("text", [
    "Eron sold 3 eggs and twice as many teachers as the hamster.",
    "The teacher wins 80 birds throughout her year and twice as many teachers as her violinist Eron.",
    "The bee knitted 3 hats and twice as many sweaters as the teacher.",
    "The nurse knitted 3 hats and twice as many sweaters as the bee.",
    "Bira sold 3 pens and twice as many books as its friend Cato.",
    "Bira sold 3 pens and twice as many books as her baker Cato.",
    "Bira sold 3 pens throughout her year and twice as many books as Cato.",
])
def test_rejected_readings_cannot_fall_back_to_ellipsis(project, text):
    assert not ({FULL, ELIDED_ITEM, ELIDED_STANDARD} & matches(project, text))
    assert not solve(text, project.registry).store.by_kind(Relation)


@pytest.mark.parametrize("ask", ["How many did Eron sell?", "How many will Eron sell?"])
def test_rejected_sale_cannot_supply_an_elided_total(project, ask):
    story = "Eron sold 3 eggs and twice as many teachers as the hamster. "
    assert not solve(story + ask, project.registry).answer.committed


@pytest.mark.parametrize("rule_id", [FULL, ELIDED_STANDARD, ELIDED_ITEM, ANAPHOR])
def test_each_profile_can_generate_without_retrying_another_family(project, rule_id):
    registry = project.registry
    rule = next(r for r in registry.rules if r.id == rule_id)
    assert rule.generation_profiles
    for profile in rule.generation_profiles:
        variant = rule.model_copy(update={"generation_profiles": [profile]})
        rules = tuple(variant if r is rule else r for r in registry.rules)
        single = replace(project, registry=replace(registry, rules=rules))
        for seed in (17, 29):
            c = generate_candidate(single, rule_id=rule_id, seed=seed, generation_mode="strict")
            assert c.target_status == "matched" and c.clean_reading
            assert not c.grammar_deficiencies and not c.collisions
            assert registry.word_in_category(c.target_bindings["verb"], profile.slots["verb"])
            if rule_id in (FULL, ELIDED_STANDARD):
                assert not {"pp_prep", "appos_det", "standard_tail_verb"} & c.target_bindings.keys()
                assert c.target_bindings["item1"].split()[-1] != c.target_bindings["item2"]
            else:
                other = "pp2_obj" if rule_id == ELIDED_ITEM else "contrast"
                assert c.target_bindings["pp_obj"] != c.target_bindings[other]


def test_generation_locks_can_request_a_real_alternative_but_not_a_bad_theme(project):
    locks = dict(who="Bira", verb="sold", item1="80 pens", k="twice", item2="books",
                 std="Cato", pp_prep="on", pp_obj="Monday")
    def generate(**changes):
        return generate_candidate(project, rule_id=FULL, seed=17, locked_bindings={**locks, **changes})
    assert generate().clean_reading
    with pytest.raises(GenerationError):
        generate(item2="teachers")


@pytest.mark.parametrize("text", [
    "Dena receives 30 years in the garden and twice as many on the tree.",
    "Cato has 90 cards in her garden and thrice as many on the tree.",
])
def test_ellipsis_does_not_bypass_the_declared_tree_attachment(project, text):
    assert ELIDED_ITEM not in matches(project, text)


@pytest.mark.parametrize("head", ["wheel", "door"])
def test_component_positions_survive_as_distinct_sites(project, head):
    story = f"The cart has 4 bolts on the front {head} and twice as many bolts on the back {head}. "
    result = solve(story + "How many bolts does the cart have?", project.registry)
    assert result.value == 12
    assert {(q.provenance.scope.site.qualifiers, q.value) for q in result.store.by_kind(Quantity)} == {
        (("front",), 4), (("back",), 8),
    }
    assert not solve(story + "How many bolts does the cart have at the park?", project.registry).answer.committed


def test_contrasted_periods_support_an_activity_total(project):
    story = "Bira found 8 coins during the day and twice this many at night. "
    result = solve(story + "How many coins did Bira find in total?", project.registry)
    assert result.value == 24
    assert {(q.time, q.value) for q in result.store.by_kind(Quantity)} == {("day", 8), ("night", 16)}
    assert not solve(story + "How many coins did Bira find on Monday?", project.registry).answer.committed


@pytest.mark.parametrize("first,second,combined", [
    ("in the library", "at the park", 9),
    ("on Monday", "on Tuesday", None),
])
def test_repeated_item_holding_selects_one_explicit_segment(project, first, second, combined):
    story = f"Bira has 3 pens {first} and twice as many {second}. "
    for scope, expected in ((first, 3), (second, 6)):
        result = solve(story + f"How many pens does Bira have {scope}?", project.registry)
        assert result.value == expected
        assert sorted(d.outcome for d in result.log.event_scope.decisions) == ["excluded", "included"]
    assert not solve(story + "How many pens does Bira have on Friday?", project.registry).answer.committed
    # Separate sites partition a holding. Dates are observations of that
    # holding, so adding them would silently count the same pens twice.
    total = solve(story + "How many pens does Bira have in total?", project.registry)
    if combined is None:
        assert not total.answer.committed
    else:
        assert total.value == combined


def test_restricted_or_wrong_tense_evidence_does_not_supply_a_current_total(project):
    story = "Bira has 3 pencils and twice as many pens as Cato. How many pens does Bira have?"
    assert solve("Cato has 2 pens. " + story, project.registry).value == 4
    assert not solve("Cato had 2 pens. " + story, project.registry).answer.committed
    restricted = "Bira sold 3 pens on Monday and twice as many books after lunch. "
    assert not solve(restricted + "How many books did Bira sell?", project.registry).answer.committed


def test_comparison_tense_does_not_rewrite_an_independent_class_reference(project):
    text = "Bira sold twice as many red cards as Aven. Aven sold 6 cards. How many red cards did Bira sell?"
    assert solve(text, project.registry).value == 12
    text = "Bira sold 4 books and twice as many cards as Aven. How many cards did Bira sell?"
    assert solve("Aven sold 6 cards. " + text, project.registry).value == 12
    assert not solve("Aven sells 6 cards. " + text, project.registry).answer.committed


def test_every_combined_member_must_support_the_same_perspective(project):
    text = ("Nora had 5 books. Cato has 2 books. "
            "Mira has 3 pens and twice as many books as Nora and Cato combined. "
            "How many books does Mira have?")
    assert not solve(text, project.registry).answer.committed


def test_component_modifier_does_not_steal_adverb_readings(project):
    result = solve("Bira came back. How many pens does Bira have?", project.registry)
    word, = [u for u in result.premises[0].units if u.surface == "back"]
    assert word.sense() == "adverb"
