"""The value of one resulting coin holding, including its revalued subset."""

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


ASK = "ask/owned-exchanged-money-value"
EXCHANGE = "Nora exchanged 8 quarters for nickels. "
PRICE = "25% of the nickels are silver nickels worth $2 each. "
QUESTION = "What is the value of her money now?"
DOCUMENT = EXCHANGE + PRICE + QUESTION


@pytest.fixture(scope="module")
def curated():
    return load_project("projects/curated")


@pytest.fixture(scope="module")
def without(curated):
    return curated.registry.without_ask(ASK)


@pytest.mark.parametrize("owner", ["Nora's", "her", "his", "their"])
@pytest.mark.parametrize("funds", ["money", "cash"])
@pytest.mark.parametrize("total", ["total ", ""])
@pytest.mark.parametrize("when", [" now", ""])
def test_owned_valuation_matrix(curated, without, owner, funds, total, when):
    question = f"What is the {total}value of {owner} {funds}{when}?"
    text = EXCHANGE + PRICE + question
    r = solve(text, curated.registry, retain_ask=True)
    assert r.value == 10 * 2 + 30 * .05 and not r.deficiencies()
    ask, query, _ = r.matched_ask(curated.registry)
    assert ask.id == ASK and query["entity"] == "nora"
    assert query["funds"] == funds and query.get("when", "") == when.strip()
    assert not solve(text, without).answer.committed
    assert not solve(question, curated.registry).answer.committed


# Preserve the nine previously generated variations, independently priced.
@pytest.mark.parametrize("actor, owner, count, percent, price", [
    ("John", "his", 16, 50, 3), ("John", "his", 4, 50, 4),
    ("Dena", "her", 4, 50, 4), ("John", "his", 16, 50, 2),
    ("Dena", "her", 8, 25, 3), ("John", "his", 4, 25, 2),
    ("John", "his", 8, 25, 3), ("John", "his", 8, 50, 2),
    ("Dena", "her", 12, 50, 4),
])
def test_previous_pronominal_scenarios(curated, without, actor, owner, count, percent, price):
    text = (f"{actor} exchanged {count} quarters for nickels. "
            f"{percent}% of the nickels are silver nickels worth ${price} each. "
            f"What is the total value of {owner} money?")
    special = count * 5 * percent // 100
    assert solve(text, curated.registry).value == special * price + (count * 5 - special) * .05
    assert not solve(text, without).answer.committed


@pytest.mark.parametrize("text", [
    QUESTION, EXCHANGE + QUESTION, PRICE + QUESTION,
    DOCUMENT.replace("her money", "my money"),
    DOCUMENT.replace("her money", "Iris's money"),
    DOCUMENT.replace("her money", "the money"),
    DOCUMENT.replace("her money", "its money"),
    DOCUMENT.replace("her money", "her earnings"),
    DOCUMENT.replace("her money", "Nora's balance"),
    DOCUMENT.replace("her money", "her silver money"),
    DOCUMENT.replace("her money", "her other money"),
    DOCUMENT.replace("her money", "Nora's remaining money"),
    DOCUMENT.replace("her money", "her money A"),
    DOCUMENT.replace("is the", "are the"),
    DOCUMENT.replace("is the", "was the"),
    DOCUMENT.replace("now?", "today?"),
    DOCUMENT.replace("now?", "yesterday?"),
    DOCUMENT.replace("now?", "tomorrow?"),
    DOCUMENT.replace("now?", "before the exchange?"),
    "Nora has 2 dollars. " + DOCUMENT,
    EXCHANGE.replace("Nora", "Iris") + DOCUMENT,
    EXCHANGE + PRICE + "Iris has 2 dollars. " + QUESTION,
    PRICE + EXCHANGE + QUESTION,
])
def test_unlicensed_valuation(curated, without, text):
    for reg in (curated.registry, without):
        assert not solve(text, reg).answer.committed


@pytest.mark.parametrize("actor, owner, expected", [
    ("The teacher", "the teacher's", 21.5),
    ("The teachers", "the teacher's", None),
    ("The teachers", "her", None),
    ("The woman", "his", None),
    ("The woman", "her", 21.5),
    ("The man", "her", None),
    ("The man", "his", 21.5),
])
def test_owner_agreement(curated, actor, owner, expected):
    text = DOCUMENT.replace("Nora", actor).replace("her money", f"{owner} money")
    assert solve(text, curated.registry).value == expected


OPENING = "Nora had 8 quarters. "
PLAN = "Nora wanted to exchange them for nickels and so she went to the bank. "
RETURN = ("After getting back from the bank, she found that one fourth of the nickels "
          "were silver nickels worth $2 each. ")
PLANNED = OPENING + PLAN + RETURN + QUESTION


@pytest.mark.parametrize("old, expected", [("quarters", 21.50), ("dimes", 8.60)])
def test_identical_plan_clause_can_have_a_logic_reading(curated, registry, without, old, expected):
    from rulekit.kernel.model import Atom

    text = PLANNED.replace("quarters", old)
    result = solve(text, curated.registry)
    assert result.value == pytest.approx(expected) and not result.deficiencies()
    ((batch, description),) = result.store.batch_descriptions
    assert batch.kind == "coin-exchange-plan"
    assert isinstance(description, Atom) and description in result.facts()
    assert description.provenance.sentence == batch.provenance.sentence == 1
    assert solve(text, registry).value == pytest.approx(expected)
    assert not solve(text, without).answer.committed


@pytest.mark.parametrize("text", [
    OPENING + PLAN + PRICE + QUESTION,
    OPENING + RETURN + QUESTION,
    PLAN + RETURN + QUESTION,
    PLAN + OPENING + RETURN + QUESTION,
    OPENING + RETURN + PLAN + QUESTION,
    PLANNED.replace("she found", "Iris found"),
    PLANNED.replace("she went", "Iris went"),
    PLANNED.replace("her money", "his money"),
    PLANNED.replace("8 quarters", "8 silver quarters"),
    PLANNED.replace("for nickels", "for silver nickels"),
    PLANNED.replace("for nickels", "for dimes"),
    PLANNED.replace("the nickels", "the dimes"),
    PLANNED.replace("silver nickels", "Iris's silver nickels"),
    PLANNED.replace("wanted", "did not want"),
    OPENING + PLAN + "Nora visits the store. " + RETURN + QUESTION,
    OPENING + PLAN + "Nora does not visit the bank. " + RETURN + QUESTION,
    OPENING + PLAN + "Nora had 2 dollars. " + RETURN + QUESTION,
    EXCHANGE + PLANNED,
])
def test_intention_and_extra_claims_do_not_prove_completion(curated, without, text):
    for reg in (curated.registry, without):
        assert not solve(text, reg).answer.committed


def test_description_requires_both_admitted_objects(curated):
    from dataclasses import replace
    from rulekit.kernel.composition_evidence import batch_evidence_with_descriptions

    store = solve(PLANNED, curated.registry).store
    ((plan, description),) = store.batch_descriptions
    assert batch_evidence_with_descriptions(store, [plan]) == [plan, description]
    for stale in (plan, description):
        changed = replace(store, facts=[replace(f) if f is stale else f for f in store.facts])
        assert batch_evidence_with_descriptions(changed, [plan]) == [plan]


def test_generated_owner_is_verified_and_preserved(curated):
    from rulekit.generation import generate_ask_scenario

    for phrase, actor in [("her money", "dena"), ("John's money", "john")]:
        sample = generate_ask_scenario(
            curated, ask_id=ASK, scenario_mode="answerable", locked_bindings={"money": phrase},
            seed=17, reference_year=2026,
        )
        assert sample.target_bindings["money"] == phrase and phrase in sample.question
        assert sample.query["entity"] == actor and sample.query["when"] == "now"
        assert sample.minimal and sample.premises[0]["target_bindings"]["who"].casefold() == actor


def test_possessive_verification_rejects_head_only_and_wrong_antecedents(curated):
    from rulekit.generation import GenerationError
    from rulekit.generation.scenario import _bound_surfaces, _check_owner_links

    for text, other in [(DOCUMENT, "his money"), (DOCUMENT.replace("her", "Nora's"), "Iris's money")]:
        result = solve(text, curated.registry, retain_ask=True)
        ask, _, match = result.matched_ask(curated.registry)
        for changed in ("money", other):
            with pytest.raises(GenerationError, match="possessed phrase"):
                _bound_surfaces(curated, {"money": changed}, match, result.question)
        different = solve(DOCUMENT.replace("Nora", "Iris"), curated.registry)
        with pytest.raises(GenerationError, match="owner"):
            _check_owner_links(ask.generation.scenario, match, result.question,
                               [{"who": different.premises[0].units[0]}])


def test_possessed_premise_surfaces_also_keep_the_named_owner(curated):
    from rulekit.generation import GenerationError
    from rulekit.generation.scenario import _bound_surfaces

    r = solve("Mary's project had three parts. How many parts did Mary's project have?",
              curated.registry)
    match = next(h.match for h in r.document.rule_results[0]
                 if h.match.rule.id == "arithmetic/process-parts-possession")
    assert _bound_surfaces(curated, {"whole": "Mary's project"}, match,
                           r.premises[0])["whole"] == "Mary's project"
    with pytest.raises(GenerationError, match="possessed phrase"):
        _bound_surfaces(curated, {"whole": "Iris's project"}, match, r.premises[0])
