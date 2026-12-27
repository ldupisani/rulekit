"""Explicit construction links are independent of pronoun-form compatibility."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from rulekit.data.packs import LoadedPack
from rulekit.data.project import load_project
from rulekit.data.registry import CompileError, compile_registry
from rulekit.data.schemas import LexiconEntry, PackDoc, PatternRule, RulesDoc
from rulekit.kernel.model import Obligation, PATTERN, Unit, Word
from rulekit.kernel.reference_bindings import anaphoric_forms_agree, project_references
from rulekit.kernel.reference_identity import reference_from_unit


@pytest.fixture(scope="module")
def reg():
    return load_project("projects/curated").registry


def unit(uid, surface, sense, **features):
    return Unit(uid, (Word(surface, uid),), {
        "senses": [sense], "lemma": surface.casefold(), "number": "singular", **features,
    })


@pytest.mark.parametrize("forms,number,expected", [
    (["her", "she"], "singular", True),
    (["his", "he", "him"], "singular", True),
    (["their", "they"], "singular", True),
    (["their", "they"], "plural", True),
    (["its", "it"], "singular", True),
    (["her", "she"], "plural", False),
    (["his", "they"], "singular", False),
    (["her", "he"], "singular", False),
    (["missing", "missing"], "singular", False),
    (["she", "missing"], "singular", False),
    (["my", "she"], "singular", False),
    ([], "singular", False),
])
def test_form_agreement_is_positive_lexical_evidence(reg, forms, number, expected):
    assert anaphoric_forms_agree(forms, number, reg) is expected


def test_projection_is_pure_and_preserves_real_target_and_owned_identity(reg):
    target = unit(0, "Aven", "name")
    poss = unit(1, "her", "pronoun", obligations=[Obligation("pronoun", "refers")])
    noun = unit(2, "nickname", "noun", owner="her", owner_resolved=False, owner_ref_uid=1)
    outcome = unit(3, "she", "pronoun", obligations=[Obligation("pronoun", "refers")])
    slots = {"who": target, "poss": poss, "attribute": noun, "outcome": outcome}
    projected = project_references({"poss": "who", "outcome": "who"}, slots, reg)
    assert projected is not None
    assert projected["outcome"].obligations()[0].target is target
    assert reference_from_unit(projected["attribute"]).owner == reference_from_unit(target)
    assert not poss.obligations()[0].met
    assert not outcome.obligations()[0].met
    assert noun.features["owner"] == "her"


@pytest.mark.parametrize("target_kind", ["different", "group", "sentinel"])
def test_explicit_links_do_not_overwrite_conflicting_prior_references(reg, target_kind):
    target, other = unit(0, "Aven", "name"), unit(1, "Bira", "name")
    prior = {"different": other, "group": (target, other), "sentinel": PATTERN}[target_kind]
    source = unit(2, "she", "pronoun", obligations=[Obligation("pronoun", "refers", prior)])
    assert project_references({"source": "target"}, {"source": source, "target": target}, reg) is None
    assert source.obligations()[0].target is prior


def test_explicit_name_must_be_same_identity_and_missing_forms_fail(reg):
    target, other = unit(0, "Aven", "name"), unit(1, "Bira", "name")
    assert project_references({"source": "target"}, {"source": other, "target": target}, reg) is None
    assert project_references({"source": "target"}, {"target": target}, reg) is None
    assert project_references({"source": "target"}, {"source": target, "target": target}, reg)


def test_resolved_pronoun_anchor_keeps_form_agreement_separate_from_referent_number(reg):
    name = unit(0, "Aven", "name")
    target = unit(1, "they", "pronoun", number="plural",
                  obligations=[Obligation("pronoun", "refers", name)])
    source = unit(2, "their", "pronoun", obligations=[Obligation("pronoun", "refers")])
    projected = project_references({"source": "target"}, {"source": source, "target": target}, reg)
    assert projected is not None
    assert reference_from_unit(projected["source"]) == reference_from_unit(name)
    incompatible = unit(3, "his", "pronoun", obligations=[Obligation("pronoun", "refers")])
    assert project_references({"source": "target"}, {"source": incompatible, "target": target}, reg) is None


@pytest.mark.parametrize("references", [{"x": "x"}, {"x": "y", "y": "x"}, {"x": ""}])
def test_reference_schema_rejects_cycles_or_empty_bindings(references):
    with pytest.raises(ValidationError, match="direct target slots"):
        PatternRule(id="test", match={"sentence": []}, references=references)


def test_reference_binding_cannot_discard_its_target_with_satisfaction():
    with pytest.raises(ValidationError, match="sentinel"):
        PatternRule(id="test", match={"sentence": []}, references={"x": "y"}, satisfies={"x": ["refers"]})


@pytest.mark.parametrize("entry", [
    {"senses": ["noun"], "anaphoric_form": {"paradigm": "p", "referent_numbers": ["singular"]}},
    {"senses": ["pronoun"], "anaphoric_form": {"paradigm": "", "referent_numbers": ["singular"]}},
    {"senses": ["pronoun"], "anaphoric_form": {"paradigm": "p", "referent_numbers": []}},
    {"senses": ["pronoun"], "anaphoric_form": {"paradigm": "p", "referent_numbers": ["singular", "singular"]}},
])
def test_invalid_pronoun_metadata_fails_schema(entry):
    with pytest.raises(ValidationError):
        LexiconEntry.model_validate(entry)


@pytest.mark.parametrize("source,target", [
    ({"slot": "source", "type": "number"}, {"slot": "target", "type": "name"}),
    ({"slot": "source", "type": "pronoun"}, {"slot": "target", "type": "number"}),
    ({"slot": "wrong", "type": "pronoun"}, {"slot": "target", "type": "name"}),
])
def test_invalid_reference_slots_fail_compilation(source, target):
    rules = RulesDoc.model_validate({"format": "rulekit/rules@1", "rules": [{
        "id": "test/reference", "match": {"sentence": [source, target]},
        "references": {"source": "target"},
    }]})
    pack = LoadedPack("test", Path("."), PackDoc(format="rulekit/pack@1", name="test"), rules=[rules])
    with pytest.raises(CompileError, match="reference"):
        compile_registry([pack])


@pytest.mark.parametrize("referential", [False, True])
def test_pronoun_reference_target_requires_explicit_antecedent_contract(referential, tmp_path):
    rules = RulesDoc.model_validate(
        {
            "format": "rulekit/rules@1",
            "rules": [
                {
                    "id": "test/pronoun-target",
                    "match": {
                        "sentence": [
                            {"slot": "source", "type": "pronoun"},
                            {
                                "slot": "target",
                                "type": "pronoun",
                                "referential": referential,
                            },
                        ]
                    },
                    "references": {"source": "target"},
                }
            ],
        }
    )
    pack = LoadedPack(
        "test", tmp_path, PackDoc(format="rulekit/pack@1", name="test"), rules=[rules]
    )
    if referential:
        compile_registry([pack])
    else:
        with pytest.raises(CompileError, match="not nominal"):
            compile_registry([pack])


def test_unresolved_pronoun_target_cannot_license_a_reference(reg):
    target = unit(0, "her", "pronoun", obligations=[Obligation("pronoun", "refers")])
    source = unit(1, "she", "pronoun", obligations=[Obligation("pronoun", "refers")])
    assert (
        project_references(
            {"source": "target"}, {"source": source, "target": target}, reg
        )
        is None
    )


def test_explicit_link_refines_only_the_exact_local_owner_placeholder(reg):
    from rulekit.kernel.reference_identity import ReferenceIdentity

    target = unit(0, "Aven", "name")
    poss = unit(1, "her", "pronoun", obligations=[Obligation("pronoun", "refers")])
    local = ReferenceIdentity("her", utterance_anchor=(3, poss.uid))
    noun = unit(2, "nickname", "noun", owner="her", owner_resolved=True,
                owner_ref_uid=poss.uid, owner_reference=local.to_dict())
    slots = {"who": target, "poss": poss, "attribute": noun}
    projected = project_references({"poss": "who"}, slots, reg, sentence_index=3)
    assert projected is not None
    assert reference_from_unit(projected["attribute"]).owner == reference_from_unit(target)
    assert project_references({"poss": "who"}, slots, reg, sentence_index=4) is None


def test_only_an_omitted_reference_source_drops_its_link(reg):
    from rulekit.kernel.reference_bindings import construction_references

    rule = next(r for r in reg.rules if r.id == "arithmetic/remaining-relative-receipt")
    links = construction_references(rule, {"recipient": object(), "subject": object()})
    assert links == {"recipient": "owner", "subject": "owner"}
    assert construction_references(rule, {}) == links
    assert construction_references(rule, {"seen": object()}) == rule.references
    assert project_references(links, {}, reg) is None


@pytest.mark.parametrize("predicate,matched", [
    ("gave her", True),
    ("saw her and gave her", True),
    ("saw him and gave her", False),
])
def test_optional_and_required_pronouns_share_one_recipient(reg, predicate, matched):
    from rulekit.kernel.engine import solve

    result = solve(
        f"A friend {predicate} twice the amount Nora had after she lost them. "
        "How many pencils does Nora end up with?", reg,
    )
    readings = result.document.rule_results[0]
    assert any(row.match.rule.id == "arithmetic/remaining-relative-receipt"
               for row in readings) == matched
    if matched:
        recipient = next(u for u in result.premises[0].units if u.surface == "her")
        assert reference_from_unit(recipient).head == "nora"


def test_distinct_slot_names_cannot_hide_a_shared_identity_from_form_agreement(reg):
    slots = {"agent": unit(0, "Aven", "name"), "other": unit(1, "Aven", "name"),
             "who": unit(2, "he", "pronoun", obligations=[Obligation("pronoun", "refers")]),
             "recipient": unit(3, "her", "pronoun", obligations=[Obligation("pronoun", "refers")])}
    links = {"who": "agent", "recipient": "other"}
    assert project_references(links, slots, reg) is None
    assert project_references(links, {**slots, "other": unit(1, "Bira", "name")}, reg)
