"""An elliptical sum or inventory needs its own bound participants and question."""
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import ValidationError

from rulekit.data.project import load_project
from rulekit.data.schemas import GenerationContextDef
from rulekit.generation import generate_candidate, retest_candidate
from rulekit.generation.ask_generation import _try_solve_text
from rulekit.kernel.engine import solve
from rulekit.kernel.model import GroupTotal, Quantity
from rulekit.kernel.patterns import match_ask
from rulekit.validation.generation_coverage import SEEDS


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/curated"))


def without(project, source):
    reg = project.registry
    return replace(reg, rules=tuple(r for r in reg.rules if r.id != source))


def comparison(total):
    return f"Dena has 4 more books than Fia. {total} How many books does Dena have?"


@pytest.mark.parametrize("subject,holder,activity", [
    ("The library has", "library", "have"),
    ("The students have", "student", "have"),
    ("The store sold", "store", "sell"),
    ("Iris has", "iris", "have"),
])
def test_explicit_subject_cannot_disappear_into_an_anonymous_total(project, subject, holder, activity):
    result = solve(comparison(f"{subject} 12 books in total."), project.registry)
    total, = result.store.by_kind(GroupTotal)
    assert (total.scope, total.verb, total.restricted) == (holder, activity, True)
    assert not result.store.by_kind(Quantity) and not result.answer.committed
    assert any(o.source == "sum-constraint-participants" and o.reason == "filtered-out"
               for o in result.log.journal.observations)


@pytest.mark.parametrize("phrase", [
    "Dena and Iris have 12 books in total.",
    "Dena and Fia sold 12 books together.",
    "Dena and Fia had 12 books in total.",
    "Dena and Fia have 12 books together yesterday.",
    "Dena and Fia have 12 red books together.",
    "There are 12 red books in total.",
    "There were 12 books in total.",
    "There are 12 books altogether in Paris.",
    "There are 12 books in total yesterday.",
    "Dena and Fia have 12 books all total.",
    "Dena and Fia have 12 books in combined.",
    "Iris has 2 more books than John. 12 books altogether.",
    "They picked 12 books altogether.",
])
def test_total_cannot_override_a_rival_or_change_activity_period_or_lot(project, phrase):
    result = solve(comparison(phrase), project.registry)
    assert not result.answer.committed
    assert not any(q.provenance.source == "synth/sum-constraint" for q in result.store.by_kind(Quantity))


@pytest.mark.parametrize("subject,source", [
    ("Dena and Fia have ", "named-joint-holder-count"),
    ("There are ", "existential-premise-total"),
    ("", "group-total-trailing"),
])
@pytest.mark.parametrize("marker", ["in total", "all together", "altogether"])
def test_complete_totals_win_over_the_tail_and_preserve_the_same_split(project, subject, source, marker):
    text = comparison(f"{subject}12 books {marker}.")
    result = solve(text, project.registry)
    assert result.value == 8 and not result.deficiencies()
    total, = result.store.by_kind(GroupTotal)
    assert total.provenance.source == "arithmetic/" + source
    assert sorted(q.value for q in result.store.by_kind(Quantity)) == [4, 8]
    assert any(o.source == "sum-constraint-participants" and o.outcome == "bound"
               for o in result.log.journal.observations)
    if not subject:
        assert not solve(text, without(project, total.provenance.source)).answer.committed


def test_pronominal_total_needs_its_prior_pair_and_activity(project):
    text = ("Mira picked twice as many apples as Leo. They picked 12 apples total. "
            "How many apples did Leo pick?")
    result = solve(text, project.registry)
    assert result.value == 4 and not result.deficiencies()
    total, = result.store.by_kind(GroupTotal)
    assert total.members == ("mira", "leo") and total.verb == "pick"
    for change in ["They picked 12 apples total.", "They bought 12 apples total."]:
        assert not solve(change + " How many apples did Leo pick?", project.registry).answer.committed
    assert not solve(text.replace("They picked", "They sold"), project.registry).answer.committed


def test_an_assumed_sum_never_produces_asserted_shares(project):
    result = solve("Mira is 4 years older than Leo. If the sum of their ages is 40, "
                   "how old is Mira?", project.registry)
    assert result.value == 22
    shares = result.store.by_kind(Quantity)
    assert len(shares) == 2 and all(q.provenance.assumption for q in shares)


@pytest.mark.parametrize("separator", [", ", ". "])
@pytest.mark.parametrize("items,ask,answer,located", [
    ("2 cats and 3 dogs", "what percent of the animals are cats?", 40, False),
    ("12 roses, 18 tulips, and 30 daisies", "what percent of the flowers are not roses?", 80, False),
    ("12 roses and 18 tulips in a garden", "how many more tulips than roses does the garden have?", 6, True),
    ("3 cats, 5 dogs and 12 birds in a park", "how many more dogs than cats does the park have?", 2, True),
])
def test_inventory_introduction_is_owned_by_one_question(project, separator, items, ask, answer, located):
    text = "With " + items + separator + ask
    result = solve(text, project.registry)
    assert result.value == answer and not result.deficiencies()
    premise, = result.assumptions
    assert premise.text == "With " + items + "."
    assert result.question.text == ask
    source = "arithmetic/with-inventory-" + ("located" if located else "bare")
    assert all(q.provenance.assumption and q.provenance.source == source for q in result.store.facts)
    assert result.store.facts and not solve(text, without(project, source)).answer.committed


@pytest.mark.parametrize("text", [
    "With 12 roses and 18 tulips, how many more tulips than roses does Fia have?",
    "With 12 roses and 18 tulips in a garden, how many more tulips than roses does the park have?",
    "With 12 roses and 18 tulips in the small garden, how many more tulips than roses does the large garden have?",
    "With 12 roses and 18 tulips in a garden, how many more tulips than roses did the garden have yesterday?",
    "With 12 roses and 18 tulips in a garden. Mira has 2 books. How many more tulips than roses does the garden have?",
    "In a drawer there are 9 ribbons and 5 buttons. How many more ribbons than buttons does the box have?",
    "There are 10 lilies. With 2 roses and 3 tulips, what percent of the flowers are roses?",
    "With 2 cats or 3 dogs, what percent of the animals are cats?",
    "With 2 cats, 3 cats and 5 dogs, what percent of the animals are dogs?",
    "With 2 cats in a garden and 3 dogs in a park, what percent of the animals are dogs?",
    "With 2 cats and 3 dogs, Fia ran, what percent of the animals are cats?",
    "With 2 cats and 3 dogs, what percent of the animals are cats at the park?",
    "Fia works with 2 cats and 3 dogs, what percent of the animals are cats?",
])
def test_neither_proximity_nor_a_single_available_holder_licenses_a_different_scope(project, text):
    assert not solve(text, project.registry).answer.committed


def test_local_comparison_cannot_borrow_a_different_inventory(project):
    story = ("There are 6 roses and 10 tulips in a park. With 2 roses and 3 tulips in a garden, "
             "how many more tulips than roses does the garden have?")
    assert solve(story, project.registry).value == 1
    assert not solve(story.replace("the garden", "the park"), project.registry).answer.committed


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("name", ["with-inventory-bare", "with-inventory-located", "group-total-trailing"])
def test_contextual_generation_needs_the_surviving_source_and_pinned_bindings(project, name, seed):
    rule_id = "arithmetic/" + name
    c = generate_candidate(project, rule_id=rule_id, seed=seed)
    assert c.clean_reading and c.target_status == "matched"
    assert c == generate_candidate(project, rule_id=rule_id, seed=seed)
    pins = dict(rule_id=rule_id, seed=c.seed, requested_bindings=c.requested_bindings,
                target_units=c.target_units, context_before=c.context_before)
    again = retest_candidate(project, sentence=c.sentence, **pins)
    assert again.target_status == "matched" and again.facts == c.facts
    if name == "group-total-trailing":
        assert len(c.context_before) == 1
        text = c.to_json()["text"]
        result = solve(text, project.registry)
        shares = result.store.by_kind(Quantity)
        assert len(shares) == 2 and all(q.value > 0 and q.value == int(q.value) for q in shares)
        assert not solve(text, without(project, rule_id)).store.by_kind(Quantity)
        pins["context_before"] = ()
        assert retest_candidate(project, sentence=c.sentence, **pins).target_status == "absent"
        return
    assert c.sentence.endswith("?") and all(f["scope"]["assumption"] for f in c.facts)
    assert _try_solve_text(project, [c.to_json()], "How many flowers are there?") is None
    result = solve(c.sentence, project.registry)
    assert result.answer.committed
    ask = match_ask(result.question, project.registry, store=result.store)
    assert ask[0].id == next(r for r in project.registry.rules if r.id == rule_id).generation_context.question.rule_id
    assert not solve(c.sentence, without(project, rule_id)).answer.committed
    assert retest_candidate(project, sentence=result.assumptions[0].text, **pins).target_status == "absent"
    changed = (c.sentence.replace("the garden", "the park") if name.endswith("located")
               else c.sentence.replace("are ", "are not "))
    assert retest_candidate(project, sentence=changed, **pins).target_status == "absent"


def test_question_context_rejects_conflicting_bindings_and_extra_hosts():
    spec = {"rule_id": "ask/count", "measures": {"a": "largest"}}
    with pytest.raises(ValidationError, match="exactly one binding"):
        GenerationContextDef(question={**spec, "bindings": {"a": "items"}})
    with pytest.raises(ValidationError, match="one local premise"):
        GenerationContextDef(question=spec, before=[{"sentence": [{"lit": "then"}]}])
