"""Lint must catch, statically, the conflicts difg could only find by
running the full benchmark diff."""

from pathlib import Path

import pytest

from rulekit.data.packs import load_pack, load_packs
from rulekit.data.registry import compile_registry
from rulekit.lint.blast_radius import blast_radius
from rulekit.lint.overlap import lint_overlaps, rules_overlap

REPO = Path(__file__).resolve().parent.parent

BASE_LEX = """format: rulekit/lexicon@1
entries:
  has: {senses: [verb], verb: {lemma: have}}
  than: {senses: [particle]}
  dog: {senses: [noun], plural: dogs}
  cat: {senses: [noun], plural: cats}
  apple: {senses: [noun], plural: apples}
"""

BASE_CATS = """format: rulekit/categories@1
categories:
  animal: {parent: noun}
  pet: {parent: animal}
members:
  animal: [dog, cat]
  pet: [dog]
"""

RULE_TMPL = """format: rulekit/rules@1
rules:
  - id: {rid}
    phase: read
    match:
      sentence:
        - {{slot: who, type: name}}
        - {{slot: verb, type: verb}}
        - {{slot: item, {gate}}}
    emits:
      - {{fact: quantity, entity: "{{who}}", measure: "{{item}}", value: 1.0}}
"""


def _mk(tmp_path, *docs):
    root = tmp_path / "p"
    root.mkdir()
    (root / "pack.yaml").write_text("format: rulekit/pack@1\nname: p\n")
    for i, doc in enumerate(docs):
        (root / f"doc{i}.yaml").write_text(doc)
    return compile_registry([load_pack(root)])


def test_equal_specificity_overlap_is_an_error(tmp_path):
    reg = _mk(
        tmp_path, BASE_LEX, BASE_CATS,
        RULE_TMPL.format(rid="r/a", gate="cat: animal"),
        RULE_TMPL.format(rid="r/b", gate="cat: animal"),
    )
    findings = lint_overlaps(reg)
    errors = [f for f in findings if f.level == "error"]
    assert errors and errors[0].code == "overlap-tie"
    assert "Witness" in errors[0].message


def test_narrower_gate_shadows_with_warning(tmp_path):
    reg = _mk(
        tmp_path, BASE_LEX, BASE_CATS,
        RULE_TMPL.format(rid="r/broad", gate="cat: animal"),
        RULE_TMPL.format(rid="r/narrow", gate="cat: pet"),
    )
    findings = lint_overlaps(reg)
    warnings = [f for f in findings if f.level == "warning"]
    # pet ⊂ animal: overlap exists but the narrow rule shadows — a warning,
    # never a silent ordering dependency
    assert warnings and "r/narrow" in warnings[0].message
    assert not [f for f in findings if f.level == "error"]


def test_disjoint_gates_do_not_overlap(tmp_path):
    reg = _mk(
        tmp_path, BASE_LEX, BASE_CATS,
        RULE_TMPL.format(rid="r/animal", gate="cat: animal"),
        RULE_TMPL.format(rid="r/number", gate="type: number"),
    )
    assert lint_overlaps(reg) == []


def test_conditional_surface_gate_requires_a_proven_trigger(registry):
    rules = {r.id: r for r in registry.rules}
    ordinary = rules["arithmetic/acquired-batch-classification"]
    continuing = rules["arithmetic/reported-continuing-classification"]
    assert rules_overlap(ordinary, continuing, registry) is None
    assert rules_overlap(continuing, ordinary, registry) is None

    # Removing either the condition or the guarantee that triggers it
    # leaves a possible shared reading. Agreement alone is insufficient.
    def without_gate(rule, slot):
        where = [
            pred for pred in rule.where
            if not pred.bound_requires_category or pred.bound_requires_category.slot != slot
        ]
        return rule.model_copy(update={"where": where})

    assert rules_overlap(without_gate(ordinary, "copula"), continuing, registry)
    assert rules_overlap(ordinary, without_gate(continuing, "realize"), registry)


def test_slot_category_exclusion_makes_literal_sibling_disjoint(tmp_path):
    lexicon = BASE_LEX + "  there: {senses: [existential]}\n"
    broad = """format: rulekit/rules@1
rules:
  - id: r/scoped
    phase: read
    match:
      sentence:
        - {slot: subject, type: word}
        - {slot: verb, type: verb}
    where:
      - slot_not_category: {slot: subject, cat: existential}
    emits:
      - {fact: atom, entity: "{subject}", pred: "{verb}"}
"""
    existential = """format: rulekit/rules@1
rules:
  - id: r/existential
    phase: read
    match:
      sentence:
        - {lit: there}
        - {slot: verb, type: verb}
    emits:
      - {fact: atom, entity: world, pred: "{verb}"}
"""
    reg = _mk(tmp_path, lexicon, broad, existential)

    assert lint_overlaps(reg) == []


def test_counted_qualifier_requires_a_noun_rooted_category(tmp_path):
    from rulekit.data.registry import CompileError

    categories = """format: rulekit/categories@1
categories:
  action: {parent: verb}
members:
  action: [has]
"""
    rule = """format: rulekit/rules@1
rules:
  - id: r/impossible-counted-verb
    phase: read
    match:
      sentence:
        - {slot: action, cat: action, counted: true}
    emits:
      - {fact: atom, entity: sample, pred: "{action}"}
"""

    with pytest.raises(CompileError, match="non-noun category 'action'"):
        _mk(tmp_path, BASE_LEX, categories, rule)


def test_counted_category_cannot_overlap_a_single_word_literal(tmp_path):
    counted = """format: rulekit/rules@1
rules:
  - id: r/counted-animal
    phase: read
    match:
      sentence:
        - {slot: item, cat: animal, counted: true}
    emits:
      - {fact: atom, entity: sample, pred: "{item}"}
"""
    literal = """format: rulekit/rules@1
rules:
  - id: r/literal-dog
    phase: read
    match:
      sentence:
        - {lit: dog}
    emits:
      - {fact: atom, entity: sample, pred: dog}
"""
    reg = _mk(tmp_path, BASE_LEX, BASE_CATS, counted, literal)

    assert lint_overlaps(reg) == []


@pytest.mark.parametrize('first, second, overlaps', [
    ('cat: animal, counted: true', 'cat: animal, uncounted: true', False),
    ('type: counted', 'cat: animal, uncounted: true', False),
    ('cat: animal, qualified: true, attributive_counted: true', 'cat: animal, uncounted: true', False),
    ('cat: animal, counted: true', 'cat: animal, qualified: true, attributive_counted: true', False),
    ('type: counted', 'cat: animal, qualified: true, attributive_counted: true', False),
    ('cat: animal, counted: true', 'cat: animal', True),
    ('cat: animal, uncounted: true', 'cat: animal', True),
    ('cat: animal, qualified: true, attributive_counted: true', 'cat: animal', True),
    ('cat: animal, counted: true', 'cat: animal, counted: true', True),
    ('cat: animal, qualified: true, attributive_counted: true', 'cat: animal, qualified: true, attributive_counted: true', True),
    ('type: ratio', 'type: fraction', True),
    ('type: multiplier', 'type: ratio', True),
    ('type: ratio', 'type: number', False),
])
def test_numeric_nominal_structures_keep_their_runtime_disjointness(tmp_path, first, second, overlaps):
    reg = _mk(tmp_path, BASE_LEX, BASE_CATS,
              RULE_TMPL.format(rid='r/first', gate=first),
              RULE_TMPL.format(rid='r/second', gate=second))
    assert bool(lint_overlaps(reg)) == overlaps


def test_possessed_qualifier_requires_a_noun_rooted_category(tmp_path):
    from rulekit.data.registry import CompileError

    categories = """format: rulekit/categories@1
categories:
  action: {parent: verb}
members:
  action: [has]
"""
    rule = """format: rulekit/rules@1
rules:
  - id: r/impossible-possessed-verb
    phase: read
    match:
      sentence:
        - {slot: action, cat: action, possessed: true}
    emits:
      - {fact: atom, entity: sample, pred: "{action}"}
"""

    with pytest.raises(CompileError, match="non-noun category 'action'"):
        _mk(tmp_path, BASE_LEX, categories, rule)


def test_possessed_category_cannot_overlap_a_single_word_literal(tmp_path):
    possessed = """format: rulekit/rules@1
rules:
  - id: r/possessed-animal
    phase: read
    match:
      sentence:
        - {slot: item, cat: animal, possessed: true}
    emits:
      - {fact: atom, entity: sample, pred: "{item.owner}"}
"""
    literal = """format: rulekit/rules@1
rules:
  - id: r/literal-dog
    phase: read
    match:
      sentence:
        - {lit: dog}
    emits:
      - {fact: atom, entity: sample, pred: dog}
"""
    reg = _mk(tmp_path, BASE_LEX, BASE_CATS, possessed, literal)

    assert lint_overlaps(reg) == []


def test_opposed_number_qualifiers_are_statically_disjoint(tmp_path):
    singular = """format: rulekit/rules@1
rules:
  - id: r/singular-owned-animal
    phase: read
    match:
      sentence:
        - {slot: item, cat: animal, possessed: true, number: singular}
    emits:
      - {fact: atom, entity: sample, pred: "{item.owner}"}
"""
    plural = """format: rulekit/rules@1
rules:
  - id: r/plural-owned-animal
    phase: read
    match:
      sentence:
        - {slot: item, cat: animal, possessed: true, number: plural}
    emits:
      - {fact: atom, entity: sample, pred: "{item.owner}"}
"""
    reg = _mk(tmp_path, BASE_LEX, BASE_CATS, singular, plural)

    assert lint_overlaps(reg) == []


def test_pet_scenario_blast_radius(tmp_path):
    """The difg pet disaster, reproduced: registering a category must make
    every rule its members can newly reach ENUMERABLE before running."""
    reg = _mk(
        tmp_path, BASE_LEX, BASE_CATS,
        RULE_TMPL.format(rid="r/category-sum", gate="cat: animal"),
    )
    report = blast_radius(reg, "pet")
    # the pet member 'dog' satisfies the broader animal gate — the report
    # names the rule that a pet-membership change can newly activate
    assert "r/category-sum" in report.gating_rules
    assert report.member_words == ["dog", "dogs"]
    report_animal = blast_radius(reg, "animal")
    assert "r/category-sum" in report_animal.gating_rules


def test_real_packs_lint_clean():
    packs = [REPO / "packs/core-english", REPO / "packs/arithmetic"]
    if (REPO / "packs/difg-mined").exists():
        packs.append(REPO / "packs/difg-mined")
    reg = compile_registry(load_packs(packs))
    errors = [f for f in lint_overlaps(reg) if f.level == "error"]
    assert errors == []


# --- literal-token hygiene -------------------------------------------------
# Synthetic packs only. These checks exist because a token that can never match
# is invisible: the dev gate reports a clean 0 SOLVED (the same argument
# AskRule._anchor_is_first makes for failing at load).

LIT_LEX = """format: rulekit/lexicon@1
entries:
  the: {senses: [article]}
  a: {senses: [article]}
  an: {senses: [article]}
  sine: {senses: [noun]}
  sin: {senses: [noun]}
  some: {senses: [quantifier]}
  dog: {senses: [noun], plural: dogs}
"""


def _lit_ask(tokens):
    return (
        "format: rulekit/rules@1\nasks:\n"
        "  - id: ask/probe\n    match:\n      question:\n" + tokens +
        "    resolves: {consumer: c}\n"
    )


def _codes(reg):
    from rulekit.lint.checks import lint_checks
    return {f.code for f in lint_checks(reg)}


def test_a_bare_skippable_literal_cannot_even_be_LOADED(tmp_path):
    # see test_a_dead_literal_fails_at_LOAD below — the registry refuses it, so
    # there is no lint finding to make and no registry for lint to run on
    from rulekit.data.registry import CompileError

    with pytest.raises(CompileError):
        _mk(tmp_path, LIT_LEX, _lit_ask("        - {lit: the}\n"))


def test_consume_skipped_makes_it_live(tmp_path):
    reg = _mk(tmp_path, LIT_LEX,
              _lit_ask("        - {lit: the, consume_skipped: true}\n"))
    assert "dead-literal" not in _codes(reg)


def test_an_unlexicalised_word_is_not_dead(tmp_path):
    # a pack may legitimately match a surface form the lexicon does not know;
    # it simply has no sense to BE skippable
    reg = _mk(tmp_path, LIT_LEX, _lit_ask("        - {lit: blicket}\n"))
    assert "dead-literal" not in _codes(reg)





def test_a_partly_dead_alternation_loads_but_warns(tmp_path):
    # 'some' keeps the token live, so the registry builds — but 'the' can never
    # fire, silently narrowing the alternation. That is the case only lint can
    # catch, which is why this finding survives the load-time promotion.
    live = _mk(tmp_path, LIT_LEX, _lit_ask("        - {lit: [the, some]}\n"))
    assert "partially-dead-alternation" in _codes(live)


def test_an_alternation_with_EVERY_option_dead_is_refused_at_load(tmp_path):
    from rulekit.data.registry import CompileError

    with pytest.raises(CompileError):
        _mk(tmp_path, LIT_LEX, _lit_ask("        - {lit: [the, a]}\n"))


def test_a_same_sense_alternation_suggests_a_category(tmp_path):
    # 'sine'/'sin' are both nouns, so a category WOULD fit — the warning makes
    # the author state why it does not (here: `op` is per-word, and a category
    # cannot carry a per-member payload)
    reg = _mk(tmp_path, LIT_LEX, _lit_ask("        - {lit: [sine, sin]}\n"))
    assert "alternation-should-be-category" in _codes(reg)


def test_an_article_alternation_is_skeleton_not_a_missing_category(tmp_path):
    # a/an share the `article` sense, but that is ALLOMORPHY, not a class worth
    # naming — skippable senses are exempt or every a/an merge would nag
    reg = _mk(tmp_path, LIT_LEX,
              _lit_ask("        - {lit: [a, an], consume_skipped: true}\n"))
    assert "alternation-should-be-category" not in _codes(reg)


def test_a_dead_literal_fails_at_LOAD(tmp_path):
    # The lint check reports it; the registry REFUSES it. Same argument as
    # AskRule._anchor_is_first: a token that can never match makes a dead rule,
    # and a dev gate reports a dead rule as a clean 0 SOLVED — so the failure
    # has to happen where it cannot be read past.
    from rulekit.data.registry import CompileError

    with pytest.raises(CompileError) as exc:
        _mk(tmp_path, LIT_LEX, _lit_ask("        - {lit: the}\n"))
    assert "can never match" in str(exc.value)


def test_load_time_refusal_recurses_into_opt(tmp_path):
    from rulekit.data.registry import CompileError

    with pytest.raises(CompileError):
        _mk(tmp_path, LIT_LEX, _lit_ask(
            "        - opt:\n"
            "            - opt:\n"
            "                - {lit: the}\n"
            "        - {lit: dog}\n"))


def test_load_time_refusal_spares_a_live_or_claimed_literal(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    # consume_skipped makes it live...
    _mk(tmp_path / "a", LIT_LEX,
        _lit_ask("        - {lit: the, consume_skipped: true}\n"))
    # ...and an alternation is only dead if EVERY option is
    _mk(tmp_path / "b", LIT_LEX, _lit_ask("        - {lit: [the, some]}\n"))


# --- the nonstate_verb blind spot ------------------------------------------
# `_TYPE_SENSES` had no `nonstate_verb` entry, so the type fell through to
# None = "matches anything" and every copular `{lit: is}` rule was reported
# as colliding with a `nonstate_verb` slot — a collision patterns._slot_ok
# makes impossible ('is' is state-category on its fold, 'be' on its lemma).
# All 8 projects/scratch lint errors were this one false positive.

NSV_LEX = """format: rulekit/lexicon@1
entries:
  is: {senses: [verb], verb: {lemma: be}}
  was: {senses: [verb], verb: {lemma: be}}
  be: {senses: [verb]}
  eats: {senses: [verb], verb: {lemma: eat}}
  dog: {senses: [noun], plural: dogs}
  cat: {senses: [noun], plural: cats}
"""

NSV_CATS = """format: rulekit/categories@1
categories:
  animal: {parent: noun}
  state: {parent: verb}
members:
  animal: [dog, cat]
  state: [be, was]
"""

NSV_RULE_TMPL = """format: rulekit/rules@1
rules:
  - id: {rid}
    phase: read
    match:
      sentence:
        - {{slot: who, type: name}}
        - {mid}
        - {{slot: item, cat: animal}}
    emits:
      - {{fact: quantity, entity: "{{who}}", measure: "{{item}}", value: 1.0}}
"""


def _nsv_overlaps(tmp_path, lit_mid):
    reg = _mk(
        tmp_path, NSV_LEX, NSV_CATS,
        NSV_RULE_TMPL.format(rid="r/verbal", mid="{slot: v, type: nonstate_verb}"),
        NSV_RULE_TMPL.format(rid="r/literal", mid=lit_mid),
    )
    return lint_overlaps(reg)


def test_a_copular_lit_cannot_collide_with_a_nonstate_verb_slot(tmp_path):
    # the lemma path: 'is' is not a state MEMBER (only 'be' is) — the check
    # must look the lemma up, exactly as patterns._slot_ok does
    assert _nsv_overlaps(tmp_path, "{lit: is}") == []


def test_a_state_surface_lit_cannot_collide_either(tmp_path):
    # the fold path: 'was' is a state member directly
    assert _nsv_overlaps(tmp_path, "{lit: was}") == []


def test_an_event_verb_lit_still_collides(tmp_path):
    # BOTH directions, or the fix could clear the errors by never reporting
    # nonstate_verb at all: 'eats' really can fill the slot, so the overlap
    # is real and must survive
    findings = _nsv_overlaps(tmp_path, "{lit: eats}")
    assert findings, "the real overlap disappeared with the false one"
    assert any("r/verbal" in f.message and "r/literal" in f.message for f in findings)


# --- the bare_plural blind spot (same class, next type over) -----------------
# Found the day Stage 9d added a bare_plural rule: `{lit: all}` was reported
# as colliding with a slot only a plural NOUN can bind.

BP_LEX = """format: rulekit/lexicon@1
entries:
  all: {senses: [quantifier]}
  are: {senses: [verb], verb: {lemma: be}}
  dog: {senses: [noun], plural: dogs}
  dogs: {senses: [noun]}
  pet: {senses: [noun], plural: pets}
"""

BP_RULE_TMPL = """format: rulekit/rules@1
rules:
  - id: {rid}
    phase: read
    match:
      sentence:
        - {mid}
        - {{lit: are}}
        - {{slot: pred, type: noun}}
    emits:
      - {{fact: quantity, entity: "x", measure: "{{pred}}", value: 1.0}}
"""


def _bp_overlaps(tmp_path, lit_mid):
    reg = _mk(
        tmp_path, BP_LEX,
        BP_RULE_TMPL.format(rid="r/generic", mid="{slot: cls, type: bare_plural}"),
        BP_RULE_TMPL.format(rid="r/literal", mid=lit_mid),
    )
    return lint_overlaps(reg)


def test_a_quantifier_lit_cannot_collide_with_a_bare_plural_slot(tmp_path):
    assert _bp_overlaps(tmp_path, "{lit: all}") == []


def test_a_plural_noun_lit_still_collides_with_a_bare_plural_slot(tmp_path):
    findings = _bp_overlaps(tmp_path, "{lit: dogs}")
    assert findings, "the real overlap disappeared with the false one"


@pytest.mark.parametrize("gate", ["qualified: true", "possessed: true", "type: qualified", "type: possessed"])
def test_bare_and_described_slots_are_disjoint(tmp_path, gate):
    reg = _mk(tmp_path, BASE_LEX, BASE_CATS,
              RULE_TMPL.format(rid="r/bare", gate="cat: animal, bare: true"),
              RULE_TMPL.format(rid="r/described", gate=(gate if gate.startswith("type:") else "cat: animal, " + gate)))
    assert lint_overlaps(reg) == []


@pytest.mark.parametrize("other,overlaps", [
    ("size", False), ("hue", True), ("dark_hue", True), ("warm_hue", True),
])
def test_qualified_slots_intersect_only_with_compatible_modifiers(tmp_path, other, overlaps):
    lexicon = BASE_LEX + "  red: {senses: [adjective]}\n  big: {senses: [adjective]}\n"
    categories = """format: rulekit/categories@1
categories:
  animal: {parent: noun}
  hue: {parent: adjective}
  dark_hue: {parent: hue}
  warm_hue: {parent: adjective}
  size: {parent: adjective}
members:
  animal: [dog, cat]
  dark_hue: [red]
  warm_hue: [red]
  size: [big]
"""
    reg = _mk(tmp_path, lexicon, categories,
              RULE_TMPL.format(rid="r/first", gate="cat: animal, counted: true, qualified: true, qualifier_cat: hue"),
              RULE_TMPL.format(rid="r/second", gate=f"cat: animal, counted: true, qualified: true, qualifier_cat: {other}"))
    assert bool(lint_overlaps(reg)) == overlaps


def test_entity_slot_and_conjunction_literal_do_not_overlap(tmp_path):
    lex = """format: rulekit/lexicon@1
entries:
  paid: {senses: [verb]}
  and: {senses: [conjunction]}
  dollar: {senses: [noun], plural: dollars}
"""
    r1 = """format: rulekit/rules@1
rules:
  - id: r/named-pay
    match:
      sentence:
        - {slot: who, type: entity}
        - {slot: v, type: verb, finite_form: true}
        - {slot: amt, type: counted}
    emits: [{fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{v}"}]
"""
    r2 = """format: rulekit/rules@1
rules:
  - id: r/coord-pay
    match:
      sentence:
        - {lit: and}
        - {slot: v, type: verb, finite_form: true}
        - {slot: amt, type: counted}
    emits: [{fact: quantity, entity: "", measure: "{amt}", value: amt, verb: "{v}"}]
"""
    reg = _mk(tmp_path, lex, r1, r2)
    assert lint_overlaps(reg) == []


def test_present_participle_and_finite_verb_do_not_overlap(tmp_path):
    lex = """format: rulekit/lexicon@1
entries:
  mow: {senses: [verb]}
  mows: {senses: [verb]}
  mowing: {senses: [verb]}
  lawn: {senses: [noun], plural: lawns}
"""
    cats = """format: rulekit/categories@1
categories:
  act: {parent: verb}
members:
  act: [mow, mows, mowing]
"""
    r1 = """format: rulekit/rules@1
rules:
  - id: r/finite
    match:
      sentence:
        - {slot: v, cat: act, finite_form: true}
        - {slot: item, type: noun}
    emits: [{fact: quantity, entity: "", measure: "{item}", value: 1, verb: "{v}"}]
"""
    r2 = """format: rulekit/rules@1
rules:
  - id: r/participle
    match:
      sentence:
        - {slot: v, cat: act, present_participle: true}
        - {slot: item, type: noun}
    emits: [{fact: quantity, entity: "", measure: "{item}", value: 1, verb: "{v}"}]
"""
    reg = _mk(tmp_path, lex, cats, r1, r2)
    assert lint_overlaps(reg) == []


def test_lint_checks_unknown_and_internal_consumers_and_unknown_batch_kind(tmp_path):
    from rulekit.lint.checks import lint_checks

    lex = """format: rulekit/lexicon@1
entries:
  how: {senses: [interrogative]}
  many: {senses: [quantifier]}
  apple: {senses: [noun], plural: apples}
  has: {senses: [verb]}
"""
    rules = """format: rulekit/rules@1
rules:
  - id: r/bad-batch
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, type: verb}
        - {slot: amt, type: counted}
    emits:
      - fact: batch_evidence
        kind: completely-unheard-of-subkind-xyz
        entity: "{who}"
        measure: "{amt}"
        value: amt
        position: 0
asks:
  - id: ask/bad-consumer
    match:
      question:
        - {lit: how}
        - {lit: many}
        - {slot: item, type: plural}
    resolves: {consumer: nonexistent-consumer-xyz, measure: "{item}"}
  - id: ask/internal-consumer
    match:
      question:
        - {lit: how}
        - {slot: item, type: noun}
    resolves: {consumer: recipient-stock-reconstruction, measure: "{item}"}
"""
    reg = _mk(tmp_path, lex, rules)
    findings = lint_checks(reg)
    codes = {(f.level, f.code) for f in findings}
    assert ("error", "unknown-consumer") in codes
    assert ("error", "internal-consumer-ask") in codes
    assert ("error", "batch-evidence-unknown-kind") in codes
    assert ("info", "consumer-fan-in") in codes


def test_lint_ambiguity_checks_catch_and_spare_patterns(tmp_path):
    from rulekit.lint.checks import lint_checks

    lex = """format: rulekit/lexicon@1
entries:
  drive: {senses: [verb]}
  drives: {senses: [verb], verb: {lemma: drive, number: singular}}
  driving: {senses: [verb], verb: {lemma: drive, finite: false}}
  has: {senses: [verb], verb: {lemma: have, number: singular}}
  have: {senses: [verb], verb: {lemma: have, number: plural}}
  apple: {senses: [noun], plural: apples}
  week: {senses: [noun], plural: weeks}
  than: {senses: [particle]}
  per: {senses: [preposition]}
"""
    cats = """format: rulekit/categories@1
categories:
  move: {parent: verb}
  have_v: {parent: verb}
  fruit: {parent: noun}
  period_u: {parent: noun}
members:
  move: [drive, drives, driving]
  have_v: [has, have]
  fruit: [apple]
  period_u: [week]
"""
    rules = """format: rulekit/rules@1
rules:
  - id: r/violating
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: act, cat: move}
        - {slot: amt, cat: fruit, counted: true}
        - {lit: than}
        - {slot: standard, type: name}
        - opt:
            - {lit: per}
            - {slot: period, cat: period_u}
    generation_where:
      - number_compatible: [who, act]
    emits:
      - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{act}"}
  - id: r/bare-verb
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: v, type: verb, finite_form: true}
        - {slot: amt, cat: fruit, counted: true}
    emits:
      - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{v}"}
  - id: r/clean
    match:
      sentence:
        - {slot: who, type: name}
        - {slot: act, cat: move, finite_form: true}
        - {slot: amt, cat: fruit, counted: true}
        - {lit: than}
        - {slot: standard, type: name}
    where:
      - distinct: [who, standard]
    emits:
      - {fact: quantity, entity: "{who}", measure: "{amt}", value: amt, verb: "{act}", container: "{standard}"}
"""
    reg = _mk(tmp_path, lex, cats, rules)
    findings = lint_checks(reg)
    by_rule = {}
    for f in findings:
        for rid in ("r/violating", "r/bare-verb", "r/clean"):
            if rid in f.message:
                by_rule.setdefault(rid, set()).add(f.code)

    assert "generation-where-drift" in by_rule["r/violating"]
    assert "nonfinite-main-verb" in by_rule["r/violating"]
    assert "silent-dropped-slot" in by_rule["r/violating"]
    assert "missing-symmetric-distinct" in by_rule["r/violating"]
    assert "unguarded-bare-verb" in by_rule["r/bare-verb"]
    assert by_rule.get("r/clean", set()) == set()


def test_generation_preferences_require_clean_reader_evidence_for_each_filter():
    from rulekit.data.project import load_project
    from rulekit.data.schemas import WherePredicate
    from rulekit.lint.checks import _generation_drift

    reg = load_project(REPO / "projects" / "curated").registry
    rule = next(r for r in reg.rules if r.id == "arithmetic/affine-count-before-multiplicative-standard")
    mixed = "The basket has 2 more apples than twice as many as Nora."
    books = "The box has 2 more books than twice as many as the basket."

    def findings(*examples):
        probe = rule.model_copy(update={"generation_where_examples": list(examples)})
        return _generation_drift(probe, reg)

    assert not findings(mixed, books)
    assert findings(mixed)  # The choice of contents still needs evidence.
    assert findings(mixed, books, "Mira bought 6 meters of wood.")  # Different rule.
    assert findings(mixed, books, "The box has 2 more apples than twice as many as the basket.")
    assert findings(mixed, books, "The basket have 2 more apples than twice as many as Nora.")

    # An example cannot excuse a structural condition missing from the reader.
    structural = rule.model_copy(update={
        "generation_where": [*rule.generation_where, WherePredicate(number_compatible=["verb", "item"])],
        "generation_where_examples": [mixed, books],
    })
    assert any(f.code == "generation-where-drift" for f in _generation_drift(structural, reg))


def test_parallel_activity_and_order_tenses_are_only_a_generation_preference():
    from rulekit.data.project import load_project
    from rulekit.lint.checks import _excluded_preferences

    reg = load_project(REPO / "projects" / "curated").registry
    rule = next(r for r in reg.rules if r.id == "arithmetic/activity-itemized-account-population")
    assert reg.word_in_category("arrived", "past_tense_clause_verb")
    assert not _excluded_preferences(rule, reg, "3 students arrived and ordered the following:")
    assert _excluded_preferences(rule, reg, "3 students work at the store and ordered the following:") == {1}


def test_preference_evidence_requires_context_and_its_declared_facts():
    from rulekit.data.project import load_project
    from rulekit.lint.checks import _excluded_preferences

    reg = load_project(REPO / "projects" / "curated").registry
    rule = next(r for r in reg.rules if r.id == "arithmetic/anchored-relation-elided-standard")
    target = "Mary has 5 more books in the library."
    assert _excluded_preferences(rule, reg, "Nora has 7 books in the library. " + target) == {4}
    # Neither an isolated target nor an unrelated quantity establishes a
    # comparison in the library. A matching target alone used to pass.
    assert not _excluded_preferences(rule, reg, target)
    assert not _excluded_preferences(rule, reg, "Nora has 7 books. " + target)
    assert not _excluded_preferences(rule, reg, "Nora has 7 books in the park. " + target)


def test_generation_prefers_a_decrease_only_when_both_amounts_are_present():
    from rulekit.data.project import load_project
    from rulekit.data.schemas import WherePredicate
    from rulekit.lint.checks import _excluded_preferences

    reg = load_project(REPO / "projects" / "curated").registry
    rule = next(r for r in reg.rules if r.id == "arithmetic/cash-carried-and-returned")
    gain = "Mira brought 3 dollars with her and left with 5 dollars."
    assert _excluded_preferences(rule, reg, gain) == {3}
    assert not _excluded_preferences(rule, reg, "Mira brought 8 dollars with her and left with 5 dollars.")
    invalid = rule.model_copy(update={"generation_where": [WherePredicate(less_than=["who", "end"])]})
    assert not _excluded_preferences(invalid, reg, gain)


def test_preference_evidence_requires_an_admitted_fact(monkeypatch):
    from rulekit.data.project import load_project
    from rulekit.lint import checks

    reg = load_project(REPO / "projects" / "curated").registry
    rule = next(r for r in reg.rules if r.id == "arithmetic/located-quantity-event-context")
    text = "The dog caught balls in the park."
    result = checks.solve(text, reg)
    assert checks._excluded_preferences(rule, reg, text)
    monkeypatch.setattr(checks, "solve", lambda *args, **kwargs: result)
    # Simulate a retained match trace whose fact did not survive admission.
    fact = result.store.facts.pop()
    assert not checks._excluded_preferences(rule, reg, text)
    result.store.facts.append(fact)
    result.store.quarantined.append(fact)
    assert not checks._excluded_preferences(rule, reg, text)


def test_standalone_preference_evidence_requires_a_link_to_the_prior_sentence():
    from rulekit.data.project import load_project
    from rulekit.lint.checks import _excluded_preferences

    reg = load_project(REPO / "projects" / "curated").registry
    rule = next(r for r in reg.rules if r.id == "arithmetic/occupation-tenure")
    prior = "Nora has a team. "
    owned = "Her team member was a contestant for 8 hours."
    definite = "The team member was a contestant for 8 hours."

    # The antecedent can justify omitting the owner only. The separate
    # preference for a different subject needs its own standalone example.
    assert _excluded_preferences(rule, reg, prior + owned) == {1}
    assert _excluded_preferences(rule, reg, definite) == {2}
    assert not _excluded_preferences(rule, reg, prior + definite)
    assert not _excluded_preferences(rule, reg, owned)
    assert not _excluded_preferences(rule, reg, prior + owned + " " + definite)


def test_ontology_lint_checks_catch_redundant_includes_duplicates_wrappers_and_verb_drift(tmp_path):
    from rulekit.lint.checks import lint_checks

    lex = """format: rulekit/lexicon@1
entries:
  box: {senses: [noun], plural: boxes}
  jar: {senses: [noun], plural: jars}
  in: {senses: [preposition]}
  walk: {senses: [verb]}
  walks: {senses: [verb], verb: {lemma: walk, number: singular}}
  walked: {senses: [verb], verb: {lemma: walk}}
  walking: {senses: [verb], verb: {lemma: walk, finite: false}}
"""
    cats = """format: rulekit/categories@1
categories:
  vessel: {parent: noun, includes: [small_vessel]}
  small_vessel: {parent: vessel}
  twin_a: {parent: noun}
  twin_b: {parent: noun}
  in_role_a: {parent: preposition}
  in_role_b: {parent: preposition}
  motion_v: {parent: verb}
  past_only_v: {parent: verb, surface_only: true}
  drifted_v: {parent: verb}
  isolated_leaf: {parent: noun}
members:
  small_vessel: [box]
  twin_a: [box, jar]
  twin_b: [box, jar]
  in_role_a: [in]
  in_role_b: [in]
  motion_v: [walk]
  past_only_v: [walked]
  drifted_v: [walked]
  isolated_leaf: [jar]
"""
    reg = _mk(tmp_path, lex, cats)
    # Finite/bare verb lemma inheritance: walks & walked inherit from walk; walking (-ing) does not.
    assert reg.word_in_category("walks", "motion_v")
    assert reg.word_in_category("walked", "motion_v")
    assert not reg.word_in_category("walking", "motion_v")
    assert reg.category_membership_path("walks", "motion_v") == ("walk", "motion_v")
    assert set(reg.cat_members_deep("motion_v")) == {"walk", "walks", "walked"}
    # surface_only prevents inheritance and suppresses verb-inflection-asymmetry.
    assert reg.word_in_category("walked", "past_only_v")
    assert not reg.word_in_category("walk", "past_only_v")
    assert not reg.word_in_category("walks", "past_only_v")

    findings = lint_checks(reg)
    by_code = {}
    for f in findings:
        by_code.setdefault(f.code, []).append(f)

    assert any(f.level == "warning" and "vessel" in f.message for f in by_code.get("category-redundant-include", ()))
    assert any("twin_a" in f.message and "twin_b" in f.message for f in by_code.get("category-duplicate-extension", ()))
    assert any("'in'" in f.message for f in by_code.get("category-single-word-literal-wrapper", ()))
    assert any(
        f.level == "warning" and "drifted_v" in f.message and "walk" in f.message
        for f in by_code.get("verb-inflection-asymmetry", ())
    )
    assert not any("motion_v" in f.message for f in by_code.get("verb-inflection-asymmetry", ()))
    assert not any("past_only_v" in f.message for f in by_code.get("verb-inflection-asymmetry", ()))
    assert any("isolated_leaf" in f.message for f in by_code.get("category-unused", ()))


@pytest.mark.parametrize("op,valid", [("sin", True), ("cos", False)])
def test_operator_pair_is_checked_against_its_payload(tmp_path, op, valid):
    ask = _lit_ask("        - {lit: [sine, sin], operator_spelling: sine}\n")
    reg = _mk(tmp_path, LIT_LEX, ask.replace("consumer: c", f"consumer: c, op: {op}"))
    assert ("literal-operator-mismatch" in _codes(reg)) is not valid
    assert "alternation-should-be-category" not in _codes(reg)


@pytest.mark.parametrize("members,valid", [("am, was", True), ("am", False), ("am, was, were", False)])
def test_grammar_choice_must_pin_the_whole_surface_category(tmp_path, members, valid):
    lex = """format: rulekit/lexicon@1
entries:
  am: {senses: [verb]}
  was: {senses: [verb]}
  were: {senses: [verb]}
"""
    cats = f"""format: rulekit/categories@1
categories:
  closed: {{parent: verb, surface_only: true}}
members:
  closed: [{members}]
"""
    reg = _mk(tmp_path, lex, cats, _lit_ask("        - {lit: [am, was], cat: closed}\n"))
    assert ("literal-category-mismatch" in _codes(reg)) is not valid
    assert "alternation-should-be-category" not in _codes(reg)
    assert "ask/probe" in blast_radius(reg, "closed").gating_rules


def test_taxonomy_symmetry_lint_checks_catch_synthetic_drift_and_stay_clean_on_packs(tmp_path):
    from rulekit.data.packs import load_packs
    from rulekit.data.registry import compile_registry
    from rulekit.lint.checks import lint_checks

    lex = """format: rulekit/lexicon@1
entries:
  meter: {senses: [noun], plural: meters}
  millimeter: {senses: [noun], plural: millimeters}
  height: {senses: [noun]}
  did: {senses: [auxiliary]}
  does: {senses: [auxiliary]}
"""
    cats = """format: rulekit/categories@1
categories:
  measure_unit: {parent: noun}
  length_measure: {parent: noun, dimension: true}
  length_unit: {parent: noun}
  union_unit: {parent: noun, includes: [length_unit]}
  aux_a: {parent: auxiliary}
  aux_b: {parent: auxiliary}
members:
  measure_unit: [meter]
  length_measure: [meter, height]
  length_unit: [meter, millimeter]
  union_unit: [meter]
  aux_a: [did, does]
  aux_b: [did, does]
"""
    conv = """format: rulekit/conversions@1
conversions:
  - {from: millimeter, to: meter, factor: 0.001}
"""
    reg = _mk(tmp_path, lex, cats, conv)
    by_code: dict[str, list] = {}
    for f in lint_checks(reg):
        by_code.setdefault(f.code, []).append(f)

    assert any(
        f.level == "error" and "millimeter" in f.message
        for f in by_code.get("conversion-unit-missing-from-measure-unit", ())
    )
    assert any(
        f.level == "warning" and "length_unit" in f.message and "length_measure" in f.message
        for f in by_code.get("detached-unit-measure-pair", ())
    )
    assert any(
        f.level == "warning" and "union_unit" in f.message and "meter" in f.message
        for f in by_code.get("redundant-included-category-member", ())
    )
    assert any(
        f.level == "warning" and "aux_a" in f.message and "aux_b" in f.message
        for f in by_code.get("duplicate-closed-class-category", ())
    )

    # All four taxonomy symmetry checks must report zero findings across the real packs.
    real_reg = compile_registry(load_packs([
        REPO / "packs" / "core-english",
        REPO / "packs" / "difg-mined",
        REPO / "packs" / "arithmetic",
        REPO / "packs" / "logic",
        REPO / "packs" / "physics",
        REPO / "packs" / "chemistry",
    ]))
    guarded = {
        "conversion-unit-missing-from-measure-unit",
        "detached-unit-measure-pair",
        "redundant-included-category-member",
        "duplicate-closed-class-category",
    }
    real_hits = [f for f in lint_checks(real_reg) if f.code in guarded]
    assert real_hits == [], real_hits
