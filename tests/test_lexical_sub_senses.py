"""Tests for first-class lexical sub-senses (same-POS homonym disambiguation)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from rulekit.data.packs import load_pack
from rulekit.data.project import load_project
from rulekit.data.registry import CompileError, compile_registry
from rulekit.data.schemas import LexiconEntry, SubSenseDef
from rulekit.generation.rule_explorer import ExploreIndex
from rulekit.kernel.engine import analyze, solve

ROOT = Path(__file__).resolve().parents[1]
CURATED = ROOT / "projects" / "curated"
GSM8K = ROOT / "projects" / "gsm8k"


@pytest.fixture(scope="module")
def curated_project():
    return load_project(CURATED)


@pytest.fixture(scope="module")
def curated_reg(curated_project):
    return curated_project.registry


@pytest.fixture(scope="module")
def gsm8k_reg():
    return load_project(GSM8K).registry


def _write_pack(root: Path, *, lexicon_yaml: str, categories_yaml: str) -> Path:
    pack = root / "pack"
    (pack / "lexicon").mkdir(parents=True)
    (pack / "categories").mkdir(parents=True)
    (pack / "pack.yaml").write_text(
        "format: rulekit/pack@1\nname: demo\nversion: 0.1.0\ndescription: demo\n"
    )
    (pack / "lexicon" / "core.yaml").write_text(
        "format: rulekit/lexicon@1\nentries:\n" + lexicon_yaml
    )
    (pack / "categories" / "core.yaml").write_text(
        "format: rulekit/categories@1\n" + categories_yaml
    )
    return pack


def test_sub_sense_schema_validation():
    entry = LexiconEntry(
        senses=["noun"],
        plural="bars",
        sub_senses={
            "metal": SubSenseDef(base_sense="noun", countability="count"),
            "venue": SubSenseDef(base_sense="noun", countability="count"),
        },
    )
    assert set(entry.sub_senses) == {"metal", "venue"}

    with pytest.raises(ValidationError, match="lowercase identifier"):
        LexiconEntry(
            senses=["noun"],
            sub_senses={"Bad-Name": SubSenseDef(base_sense="noun")},
        )

    with pytest.raises(ValidationError, match="undeclared base sense"):
        LexiconEntry(
            senses=["noun"],
            sub_senses={"action": SubSenseDef(base_sense="verb")},
        )


def test_compile_validates_qualified_members_and_disjoint_sub_senses(tmp_path: Path):
    lex = (
        "  bark:\n"
        "    senses: [noun]\n"
        "    plural: barks\n"
        "    sub_senses:\n"
        "      tree: {base_sense: noun, countability: mass}\n"
        "      sound: {base_sense: noun, countability: count}\n"
    )
    # Disjoint categories with distinct sub-senses compile cleanly.
    ok_pack = _write_pack(
        tmp_path / "ok",
        lexicon_yaml=lex,
        categories_yaml=(
            "categories:\n"
            "  botanical_material: {parent: noun, disjoint_with: [acoustic_event]}\n"
            "  acoustic_event: {parent: noun}\n"
            "members:\n"
            "  botanical_material: [bark#tree]\n"
            "  acoustic_event: [bark#sound]\n"
        ),
    )
    reg = compile_registry([load_pack(ok_pack)])
    assert reg.word_in_category("bark", "botanical_material", sub_sense="tree")
    assert not reg.word_in_category("bark", "acoustic_event", sub_sense="tree")
    assert reg.word_in_category("bark", "acoustic_event", sub_sense="sound")
    assert not reg.word_in_category("bark", "botanical_material", sub_sense="sound")
    # Mass-only sub-sense does not propagate onto distinct plural surface.
    assert reg.word_sub_senses["barks"] == ("sound",)
    assert reg.word_in_category("barks", "acoustic_event")
    assert not reg.word_in_category("barks", "botanical_material")
    assert "barks" not in reg.cat_members_deep("botanical_material")
    assert "barks" in reg.cat_members_deep("acoustic_event")

    # Unknown sub-sense name fails compilation.
    bad_sub = _write_pack(
        tmp_path / "bad_sub",
        lexicon_yaml=lex,
        categories_yaml=(
            "categories:\n"
            "  botanical_material: {parent: noun}\n"
            "members:\n"
            "  botanical_material: [bark#missing]\n"
        ),
    )
    with pytest.raises(CompileError, match="undeclared sub-sense"):
        compile_registry([load_pack(bad_sub)])

    # Same sub-sense in disjoint categories fails compilation.
    bad_overlap = _write_pack(
        tmp_path / "bad_overlap",
        lexicon_yaml=lex,
        categories_yaml=(
            "categories:\n"
            "  botanical_material: {parent: noun, disjoint_with: [acoustic_event]}\n"
            "  acoustic_event: {parent: noun}\n"
            "members:\n"
            "  botanical_material: [bark#tree]\n"
            "  acoustic_event: [bark#tree]\n"
        ),
    )
    with pytest.raises(CompileError, match="disjoint categories"):
        compile_registry([load_pack(bad_overlap)])

    # Unqualified overlap across disjoint categories fails compilation.
    bad_unqualified = _write_pack(
        tmp_path / "bad_unqualified",
        lexicon_yaml=lex,
        categories_yaml=(
            "categories:\n"
            "  botanical_material: {parent: noun, disjoint_with: [acoustic_event]}\n"
            "  acoustic_event: {parent: noun}\n"
            "members:\n"
            "  botanical_material: [bark]\n"
            "  acoustic_event: [bark#sound]\n"
        ),
    )
    with pytest.raises(CompileError, match="disjoint categories"):
        compile_registry([load_pack(bad_unqualified)])


def test_core_english_pound_and_animal_food_sub_senses(curated_reg):
    assert curated_reg.word_sub_senses["pound"] == ("currency", "mass")
    assert curated_reg.word_sub_senses["pounds"] == ("currency", "mass")
    assert curated_reg.word_in_category("pound", "currency", sub_sense="currency")
    assert not curated_reg.word_in_category("pound", "mass_unit", sub_sense="currency")
    assert curated_reg.word_in_category("pound", "mass_unit", sub_sense="mass")
    assert not curated_reg.word_in_category("pound", "currency", sub_sense="mass")
    # Shared unqualified categories remain available to both sub-senses.
    assert curated_reg.word_in_category("pound", "measure_unit", sub_sense="currency")
    assert curated_reg.word_in_category("pound", "measure_unit", sub_sense="mass")

    # Plural chickens inherits only #animal (not mass-only #food).
    assert curated_reg.word_sub_senses["chicken"] == ("animal", "food")
    assert curated_reg.word_sub_senses["chickens"] == ("animal",)
    assert curated_reg.word_in_category("chickens", "living_agent")
    assert not curated_reg.word_in_category("chickens", "edible_quantity_object")
    assert "chickens" not in curated_reg.cat_members_deep("culinary_animal_food")
    assert "chickens" in curated_reg.cat_members_deep("animal")

    # Invariant plurals preserve "plural" in count sub-senses while excluding mass-only sub-senses.
    assert curated_reg.word_in_category("fish", "plural", sub_sense="animal")
    assert curated_reg.word_in_category("fish", "plural", sub_sense="food")
    assert curated_reg.word_in_category("salmon", "plural", sub_sense="animal")
    assert not curated_reg.word_in_category("salmon", "plural", sub_sense="food")

    # Explicit-only digital_transfer_process activates cleanly when named in bounded-process-rates.
    frames = curated_reg.selectional_frames(
        "downloads",
        ("digital_transfer_process", "fluid_transfer_process", "motion_process"),
    )
    assert any(cat == "digital_transfer_process" for cat, _ in frames)


def test_reader_disambiguates_sub_senses_by_syntax_partitive_and_verb(curated_reg):
    def find_unit(sentence: str, lemma: str):
        reading = analyze(sentence, curated_reg)
        matches = [u for u in reading.units if u.features.get("lemma") == lemma]
        assert matches, (sentence, [(u.surface, u.features.get("lemma")) for u in reading.units])
        return matches[0], reading

    # Spend/pay verb selects pound#currency.
    u, reading = find_unit("Sam paid 3 pounds.", "pound")
    assert u.sub_sense() == "currency"
    assert any(d.kind == "select-sub-sense" for d in reading.decisions)

    # Partitive weight complement selects pound#mass.
    u, _ = find_unit("Sam bought 3 pounds of flour.", "pound")
    assert u.sub_sense() == "mass"

    # Weight verb selects pound#mass.
    u, _ = find_unit("Tom weighs 2 pounds.", "pound")
    assert u.sub_sense() == "mass"

    # Bare possession leaves pound unresolved across currency/mass.
    u, _ = find_unit("Sam has 3 pounds.", "pound")
    assert u.sub_sense() is None
    assert u.sub_senses() == ["currency", "mass"]

    # Bare singular mass noun selects chicken#food.
    u, _ = find_unit("Aven ate chicken.", "chicken")
    assert u.sub_sense() == "food"

    # Counted plural selects chicken#animal.
    u, _ = find_unit("There are 3 chickens in the barn.", "chicken")
    assert u.sub_sense() == "animal"

    # Eating subject selects chicken#animal while eating object selects rabbit#food.
    u, _ = find_unit("The chicken eats the burger.", "chicken")
    assert u.sub_sense() == "animal"
    u, _ = find_unit("Aven ate the rabbit.", "rabbit")
    assert u.sub_sense() == "food"

    # Partitive "2 pounds of chicken" disambiguates BOTH nouns simultaneously.
    reading = analyze("Aven bought 2 pounds of chicken.", curated_reg)
    by_lemma = {u.features.get("lemma"): u for u in reading.units}
    assert by_lemma["pound"].sub_sense() == "mass"
    assert by_lemma["chicken"].sub_sense() == "food"


def test_cross_domain_disambiguation_and_decline_boundaries(gsm8k_reg):
    # Mass pound no longer pollutes currency resolution alongside dollars.
    res = solve(
        "Tom has 3 dollars. Tom weighs 2 pounds. How much money does Tom have?",
        gsm8k_reg,
    )
    assert res.answer.kind == "number", res.answer
    assert res.answer.value == 3.0

    # Disambiguated currency pound answers a money ask.
    res = solve(
        "Sam spent 3 pounds. How much money did Sam spend?",
        gsm8k_reg,
    )
    assert res.answer.kind == "number", res.answer
    assert res.answer.value == 3.0

    # Unresolved bare "Sam has 3 pounds." declines a money ask rather than guessing.
    res = solve("Sam has 3 pounds. How much money does Sam have?", gsm8k_reg)
    assert not res.answer.committed, res.answer

    # Currency pound refuses mass conversion to ounces; unresolved bare pound
    # also refuses cross-domain conversion; disambiguated mass pound converts.
    from rulekit.kernel.dimensions import conversion_factor
    assert conversion_factor(gsm8k_reg, "pound", "ounce", from_sub_sense="currency") is None
    assert conversion_factor(gsm8k_reg, "pound", "ounce", from_sub_sense=None, strict_sub_sense=True) is None
    assert conversion_factor(gsm8k_reg, "pound", "ounce", from_sub_sense="mass") == 16.0

    # Physical mass stock still converts cleanly from pounds to ounces.
    res = solve(
        "Nora bought 3 pounds of flour. She used half of it for bread. How many ounces of flour are left?",
        gsm8k_reg,
    )
    assert res.answer.kind == "number", res.answer
    assert res.answer.value == 24.0

    res = solve("Sam paid 3 pounds. How many ounces did Sam pay?", gsm8k_reg)
    assert not res.answer.committed, res.answer

    # Mass pound disambiguated by partitive or weigh verb carries measure_sub_sense='mass'
    # and converts cleanly via _entity_total_convertible; currency or bare pound does not.
    from rulekit.kernel.evaluate import ArithmeticLog
    from rulekit.kernel.facts import FactStore
    from rulekit.kernel.model import Provenance, Quantity
    from rulekit.kernel.totals import _entity_total_convertible

    prov = Provenance(source="test", sentence=0)
    mass_store = FactStore([Quantity(prov, "tom", "pound", 2.0, measure_sub_sense="mass")])
    curr_store = FactStore([Quantity(prov, "tom", "pound", 2.0, measure_sub_sense="currency")])
    amb_store = FactStore([Quantity(prov, "tom", "pound", 2.0, measure_sub_sense=None)])
    assert _entity_total_convertible(mass_store, gsm8k_reg, "tom", "ounce", ArithmeticLog()) == 32.0
    assert _entity_total_convertible(curr_store, gsm8k_reg, "tom", "ounce", ArithmeticLog()) is None
    assert _entity_total_convertible(amb_store, gsm8k_reg, "tom", "ounce", ArithmeticLog()) is None

    # Direct unit conversion ask still resolves.
    res = solve("How many ounces are in 3 pounds?", gsm8k_reg)
    assert res.answer.kind == "number", res.answer
    assert res.answer.value == 48.0

    # Golden-master ambiguity between dollars and unresolved pounds still declines.
    res = solve(
        "Tom has 3 dollars. Tom has 2 pounds. How much money does Tom have?",
        gsm8k_reg,
    )
    assert not res.answer.committed, res.answer
    assert "ambiguous" in res.answer.reason


def test_explore_and_graph_separate_lexical_sub_senses(curated_project):
    explorer = ExploreIndex(curated_project)

    pound_word = explorer.word("pound", include_forms=False, kind="all", offset=0, limit=50)
    assert pound_word["forms"][0]["senses"] == {
        "noun#currency": "pound",
        "noun#mass": "pound",
    }
    by_cat = {m["category"]: m for m in pound_word["forms"][0]["memberships"]}
    assert by_cat["currency"]["sub_senses"] == ["currency"]
    assert by_cat["mass_unit"]["sub_senses"] == ["mass"]
    assert by_cat["measure_unit"]["sub_senses"] == ["currency", "mass"]

    chickens_word = explorer.word("chickens", include_forms=False, kind="all", offset=0, limit=50)
    assert chickens_word["forms"][0]["senses"] == {"noun#animal": "chicken"}
    chickens_cats = {m["category"] for m in chickens_word["forms"][0]["memberships"]}
    assert "animal" in chickens_cats
    assert "culinary_animal_food" not in chickens_cats

    pound_graph = explorer.graph("word", "pound", depth=1, word_view="focused")
    word_node = next(n for n in pound_graph["nodes"] if n["id"] == "word:pound")
    assert word_node["meta"]["senses"] == {"noun#currency": "pound", "noun#mass": "pound"}
    edges_by_target = {
        e["target_id"]: e
        for e in pound_graph["edges"]
        if e["source_id"] == "word:pound" and e["family"] == "membership"
    }
    assert "cat:currency" in edges_by_target
    assert "#currency" in edges_by_target["cat:currency"]["label"]
    # The focused graph shows the narrowest membership on each branch.
    # The inherited mass unit and its sense are checked above.
    assert "#mass" in edges_by_target["cat:package_mass_unit"]["label"]
    assert by_cat["package_mass_unit"]["sub_senses"] == ["mass"]

    currency_graph = explorer.graph("category", "currency", depth=1)
    pound_edge = next(
        e for e in currency_graph["edges"]
        if e["source_id"] == "word:pound" and e["target_id"] == "cat:currency"
    )
    assert "#currency" in pound_edge["label"]
