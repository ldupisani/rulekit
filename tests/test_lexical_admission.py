"""Core words support local readings without licensing unrelated inferences."""
from pathlib import Path

import pytest

from rulekit.data.packs import LoadedPack
from rulekit.data.project import load_project
from rulekit.data.registry import CompileError, compile_registry
from rulekit.data.schemas import LexiconEntry, PackDoc, QuarantineDoc
from rulekit.kernel.engine import analyze, solve
from rulekit.kernel.model import Quantity


@pytest.fixture(scope="module")
def reg():
    return load_project(Path("projects/curated")).registry


@pytest.mark.parametrize("word", ["scarf", "scarves", "scarfs"])
def test_quarantine_checks_direct_entries_and_every_declared_plural_across_packs(word):
    def pack(name):
        return LoadedPack(name=name, root=Path(name), fingerprint=name,
                          manifest=PackDoc(format="rulekit/pack@1", name=name))

    core, extension = pack("core"), pack("extension")
    core.quarantine.append(QuarantineDoc(
        format="rulekit/quarantine@1", words={word: {"reason": "pending sense review"}},
    ))
    assert word in compile_registry([core]).quarantine
    extension.lexicon["scarf"] = LexiconEntry(senses=["noun"], plural=["scarves", "scarfs"])
    for packs in ([core, extension], [extension, core]):
        with pytest.raises(CompileError, match="quarantined word"):
            compile_registry(packs)


@pytest.mark.parametrize("lemma,plural,family", [
    ("banknote", "banknotes", "cashtoken"), ("blouse", "blouses", "clothing"),
    ("commute", "commutes", "journey"), ("companion", "companions", "potential_person_role"),
    ("condo", "condos", "building"), ("coupon", "coupons", "discount"),
    ("crew", "crews", "persongroup"), ("deer", "deer", "quadruped"),
    ("donkey", "donkeys", "quadruped"), ("euro", "euros", "currency_unit"),
    ("fare", "fares", "charge"), ("fly", "flies", "insect"),
    ("fortnight", "fortnights", "time_unit"), ("fox", "foxes", "animal"),
    ("fruit", "fruits", "fruit"), ("garment", "garments", "clothing"),
    ("goose", "geese", "bird"), ("gorilla", "gorillas", "animal"),
    ("hamster", "hamsters", "pet"), ("household", "households", "persongroup"),
    ("lamb", "lambs", "quadruped"), ("mansion", "mansions", "building"),
    ("motorcycle", "motorcycles", "two_wheeled_vehicle"), ("owl", "owls", "bird"),
    ("resident", "residents", "person"), ("sheep", "sheep", "quadruped"),
    ("skyscraper", "skyscrapers", "building"), ("spouse", "spouses", "person"),
    ("teammate", "teammates", "person"), ("tiger", "tigers", "quadruped"),
    ("voucher", "vouchers", "discount"), ("wolf", "wolves", "quadruped"),
    ("zebra", "zebras", "quadruped"),
])
def test_count_forms_share_membership_without_automatic_pronoun_eligibility(reg, lemma, plural, family):
    assert reg.plural_to_singular[plural] == lemma
    for form in (lemma, plural):
        assert reg.word_in_category(form, family)
        assert not reg.word_in_category(form, "animate")
        assert form not in reg.quarantine


@pytest.mark.parametrize("noun", ["deer", "sheep"])
@pytest.mark.parametrize("count,number", [(1, "singular"), (4, "plural")])
def test_invariant_number_uses_the_local_cardinal(reg, noun, count, number):
    text = f"Mira has {count} {noun}."
    unit, = [u for u in analyze(text, reg).units if u.features.get("lemma") == noun]
    assert unit.features["number"] == number
    assert solve(f"{text} How many {noun} does Mira have?", reg).value == count


@pytest.mark.parametrize("noun,attribute,expected", [
    ("sheep", "legs", 4), ("lamb", "legs", 4), ("wolf", "legs", 4),
    ("goose", "legs", 2), ("owl", "legs", 2), ("motorcycle", "wheels", 2),
])
def test_shared_anatomy_and_vehicle_attributes_survive_admission(reg, noun, attribute, expected):
    assert reg.attribute_value(noun, attribute) == expected


@pytest.mark.parametrize("action,base,obj", [
    ("attached", "attach", "buttons"), ("brewed", "brew", "cups"),
    ("cooked", "cook", "meals"), ("crafted", "craft", "toys"),
    ("donated", "donate", "blouses"), ("drew", "draw", "cats"),
    ("gathered", "gather", "apples"), ("grabbed", "grab", "books"),
    ("hiked", "hike", "miles"), ("knitted", "knit", "sweaters"),
    ("pinned", "pin", "notes"), ("rowed", "row", "miles"),
    ("sailed", "sail", "miles"), ("sewed", "sew", "garments"),
    ("sprinted", "sprint", "meters"), ("stuck", "stick", "stickers"),
])
def test_event_recall_preserves_actor_and_lemma(reg, action, base, obj):
    premise = f"Mira {action} 3 {obj}."
    assert reg.word_in_category(action, "past_tense_clause_verb")
    assert not reg.word_in_category(base, "past_tense_clause_verb")
    result = solve(f"{premise} How many {obj} did Mira {base}?", reg)
    assert result.value == 3, result.answer
    event, = result.store.by_kind(Quantity)
    assert (event.entity, event.verb) == ("mira", base)
    assert not solve(f"{premise} How many {obj} did Nora {base}?", reg).answer.committed


@pytest.mark.parametrize("form,base,object_phrase", [
    ("flies", "fly", "miles"), ("pins", "pin", "notes"), ("rows", "row", "miles"),
    ("sails", "sail", "miles"), ("crafts", "craft", "toys"),
    ("sticks", "stick", "stickers on a book"), ("sprints", "sprint", "meters"),
    ("hikes", "hike", "miles"),
])
def test_noun_and_verb_agreement_are_independent(reg, form, base, object_phrase):
    for text, sense, number in [
        (f"Mira has 4 {form}.", "noun", "plural"),
        (f"Mira {form} 4 {object_phrase}.", "verb", "singular"),
    ]:
        unit, = [u for u in analyze(text, reg).units if u.features.get("lemma") == base]
        assert (unit.sense(), unit.features["number"]) == (sense, number)


@pytest.mark.parametrize("form,base,category", [
    ("attaches", "attach", "attach"), ("brews", "brew", "produce"),
    ("contributes", "contribute", "contribute"), ("donates", "donate", "lose"),
    ("draws", "draw", "quantity_ask_verb"), ("gathers", "gather", "acquire"),
    ("grabs", "grab", "quantity_ask_verb"), ("knits", "knit", "produce"),
])
def test_finite_inflections_inherit_the_verb_role(reg, form, base, category):
    assert reg.verb_lemmas[form] == base
    assert reg.lexicon[form].number_for_sense("verb") == "singular"
    assert reg.word_in_category(form, category)
    assert not reg.word_in_category(form, "past_tense_clause_verb")


def test_ambiguous_surface_categories_are_sense_scoped(reg):
    assert reg.word_in_category("bat", "animal", sub_sense="animal")
    assert not reg.word_in_category("bat", "animal", sub_sense="equipment")
    assert not reg.word_in_category("bucks", "currency", sub_sense="animal")
    assert not reg.word_in_category("notes", "cashtoken", sub_sense="message")
    assert not reg.word_in_category("lambs", "food_material")
    assert reg.word_in_category("costlier", "higher")
    assert not reg.word_in_category("costlier", "count_quantity_delta")
    assert reg.lexicon["pant"].senses == ["verb"]
    assert reg.lexicon["pants"].number == "plural"
    assert not reg.word_in_category("pant", "clothing")


@pytest.mark.parametrize("standard", ["pins", "sticks", "watches", "flies"])
def test_plural_comparison_standard_preserves_the_counted_anchor(reg, standard):
    premise = f"Mira has 4 more books than {standard} and has 5 {standard}."
    result = solve(f"{premise} How many books does Mira have?", reg)
    assert result.value == 9, result.answer
    assert {(q.entity, q.measure, q.value) for q in result.store.by_kind(Quantity)} == {
        ("mira", reg.plural_to_singular[standard], 5), ("mira", "book", 9),
    }


def test_comparison_with_a_second_subject_preserves_the_predicate(reg):
    reading = analyze("Mira has 4 more books than Nora pins to the board.", reg)
    predicate, = [u for u in reading.units if u.surface == "pins"]
    assert predicate.sense() == "verb"


@pytest.mark.parametrize("phrase", ["in rows", "near plants"])
def test_governed_noun_is_independent_of_a_later_predicate_tie(reg, phrase):
    reading = analyze(
        f"24 benches with a capacity of 3 people each were arranged {phrase} in preparation "
        "for a board meeting of a school, whose number of members was the same as the benches' capacity.",
        reg,
    )
    head, = [u for u in reading.units if u.surface == phrase.split()[-1]]
    assert head.sense() == "noun" and not head.features.get("ambiguous")
    meeting, = [u for u in reading.units if u.surface == "meeting"]
    assert meeting.features.get("ambiguous")


def test_occupancy_still_requires_the_event_and_stated_share(reg):
    plan = ("24 benches with a capacity of 3 people each were placed in rows for a board meeting "
            "of a school, whose number of members was the same as the benches' capacity. ")
    occupancy = "One quarter of the benches were not occupied, and the rest each had two people. "
    ask = "How many members attended the meeting?"
    answer = solve(plan + occupancy + ask, reg).answer
    assert answer.value == 36, answer
    assert [a.id for a in answer.assumptions] == ["occupied-places-belong-to-group"]
    assert not solve(plan + ask, reg).answer.committed


@pytest.mark.parametrize("text,value", [
    ("Mira has 4 more books than pins and has 5 hats. How many books does Mira have?", None),
    ("Mira hiked 3 miles farther than Nora. Nora hiked 4 miles. How many miles did Mira hike?", 7),
    ("Drew drew 4 flowers. How many flowers did Drew draw?", 4),
    ("Mira drew 5 cats. How many cats does Mira have?", None),
    ("Mira grabbed 3 books. How many books does Mira own?", None),
    ("Mira donated 2 books on Monday. How many books did Mira donate on Monday?", 2),
    ("Mira donated 2 books on Monday. How many books did Mira donate on Tuesday?", None),
    ("Mira has 7 blouses. Mira donates 3 blouses. How many blouses does Mira have left?", 4),
    ("Mira has 7 blouses. Mira will donate 3 blouses. How many blouses does Mira have now?", None),
    ("Mira has 7 blouses. Mira will donate 3 blouses. How many blouses will Mira have left?", 4),
    ("Mira has 7 blouses. Mira might donate 3 blouses. How many blouses will Mira have left?", None),
    ("Mira has 7 books. Mira can donate 3 books. How many books will Mira have left?", None),
    ("Mira will gather 3 apples. How many apples did Mira gather?", None),
    ("Mira has 5 apples. How many fruits does Mira have?", None),
    ("Mira has 5 kilograms of lamb. How many lambs does Mira have?", None),
    ("How many weeks are in 3 fortnights?", 6),
    ("How many days are in 2 fortnights?", 28),
    ("How many days are in 3 terms?", None),
])
def test_inventory_and_event_scope(reg, text, value):
    answer = solve(text, reg).answer
    assert answer.committed == (value is not None) and answer.value == value, answer


@pytest.mark.parametrize("obj,value", [("geese", 12), ("lambs", 12), ("bats", None), ("bucks", None)])
def test_animal_total_cannot_choose_an_ambiguous_subtype(reg, obj, value):
    result = solve(f"A zoo has 3 {obj} and three times as many bears. "
                   "How many total animals did they have?", reg)
    assert result.value == value
    assert result.answer.committed == (value is not None)


@pytest.mark.parametrize("word", ["notes", "banknotes", "vouchers", "bucks"])
def test_token_count_is_not_a_face_value(reg, word):
    text = f"Mira has 7 {word}."
    assert solve(f"{text} How many {word} does Mira have?", reg).value == 7
    assert not solve(f"{text} How much money does Mira have?", reg).answer.committed


@pytest.mark.parametrize("transaction,expected", [
    ("Mira spends 3 bucks.", 4), ("Nora spends 3 bucks.", None),
    ("Mira spent 3 bucks yesterday.", None), ("Mira will spend 3 bucks.", None),
    ("Mira spends 3 dollars.", None),
])
def test_only_the_same_balance_can_clarify_a_monetary_homonym(reg, transaction, expected):
    result = solve(f"Mira has 7 bucks. {transaction} How much money does Mira have left?", reg)
    assert result.value == expected
    assert result.answer.committed == (expected is not None)
    opening, = [q for q in result.store.by_kind(Quantity) if q.is_state]
    assert opening.measure_sub_sense is None


def test_euros_preserve_the_actual_denomination(reg):
    assert solve("Mira has €8. She spent 3 euros. How much money does Mira have left?", reg).value == 5
    for text in (
        "Mira has €8. She spent $3. How much money does Mira have left?",
        "Mira has 7 euros. How many dollars does Mira have?",
        "How many euros are in 3 dollars?",
    ):
        assert not solve(text, reg).answer.committed
