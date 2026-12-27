"""Phase 0 precision gates for Top-4000 English words and usages."""

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_candidate
from rulekit.kernel.engine import solve

CURATED = Path("projects/curated")


@pytest.fixture(scope="module")
def curated():
    return load_project(CURATED)


@pytest.mark.parametrize(
    "text",
    [
        "Given that Tom has 5 apples, Mary has 8 apples. How many apples does Mary have?",
        "Given Tom has 5 apples, Mary has 8 apples. How many apples does Mary have?",
        "Given rain, Tom buys 5 apples. How many apples does Tom have?",
        "Granted that Tom has 5 apples, Mary has 8 apples. How many apples does Mary have?",
        "Granted Tom has 5 apples, Mary has 8 apples. How many apples does Mary have?",
        "Failing that, Tom buys 5 apples. How many apples does Tom have?",
        "Pending that, Tom buys 5 apples. How many apples does Tom have?",
        "Saving delays, Tom buys 5 apples. How many apples does Tom have?",
        "Assuming rain, Tom buys 5 apples. How many apples does Tom have?",
        "Provided rain, Tom buys 5 apples. How many apples does Tom have?",
    ],
)
def test_participial_prepositional_and_bare_np_conditionals_decline(curated, text):
    res = solve(text, curated.registry)
    assert not res.answer.committed, (text, res.answer)


def test_passive_given_and_progressive_saving_preserve_verbal_senses(curated):
    res = solve(
        "The book was given to Tom. Tom has 5 apples. How many apples does Tom have?",
        curated.registry,
    )
    assert res.answer.committed and res.answer.value == 5.0

    res2 = solve(
        "Tom is saving 5 dollars. How many dollars is Tom saving?",
        curated.registry,
    )
    # Must not misclassify progressive 'saving' as an exclusion preposition.
    assert all(
        u.sense() == "verb"
        for r in res2.premises
        for u in r.units
        if u.surface.lower() == "saving"
    )


@pytest.mark.parametrize(
    "text",
    [
        "Tom has 10 books, excluding 3 novels. How many books does Tom have?",
        "Tom has 10 books, barring 3 novels. How many books does Tom have?",
        "Tom has 10 books, excepting 3 novels. How many books does Tom have?",
        "Tom has 10 books, saving 3 novels. How many books does Tom have?",
    ],
)
def test_exclusion_scope_markers_decline_unqualified_total(curated, text):
    res = solve(text, curated.registry)
    assert not res.answer.committed, (text, res.answer)


@pytest.mark.parametrize(
    "text,expected",
    [
        (
            "Tom had 100 dollars. The bank deducted 15 dollars from Tom. How many dollars does Tom have?",
            85.0,
        ),
        (
            "Tom had 100 dollars. The bank deducts 15 dollars from Tom. How many dollars does Tom have?",
            85.0,
        ),
        (
            "Tom had 100 dollars. Mary withdrew 15 dollars from Tom. How many dollars does Tom have?",
            85.0,
        ),
        (
            "Tom had 100 dollars. The city levied 15 dollars on Tom. How many dollars does Tom have?",
            85.0,
        ),
        (
            "Tom had 100 dollars. The government levied 25 dollars on Tom. How many dollars does Tom have?",
            75.0,
        ),
    ],
)
def test_source_debits_and_levies_reduce_balance(curated, text, expected):
    res = solve(text, curated.registry)
    assert res.answer.committed and res.answer.value == expected, (text, res.answer)


@pytest.mark.parametrize(
    "text",
    [
        "Tom had 10 coins. Mary claimed 3 coins from Tom. How many coins does Tom have?",
        "Tom had 10 coins. Mary claimed 3 coins from him. How many coins does Tom have?",
        "Mary delegates Tom to buy 5 books. How many books does Tom have?",
        "The clerks delegate Tom to buy 5 books. How many books does Tom have?",
        "Mary counters that Tom has 6 apples. How many apples does Tom have?",
        "The clerks counter that Tom has 6 apples. How many apples does Tom have?",
        "Tom has 10 apples. His apples lessen. How many apples does Tom have?",
        "The tank holds 10 liters of gas. The tank emits gas. How many liters of gas does the tank hold?",
    ],
)
def test_contested_claims_attitude_control_and_uncounted_mutations_decline(curated, text):
    res = solve(text, curated.registry)
    assert not res.answer.committed, (text, res.answer)


def test_delegate_and_counter_keep_noun_senses(curated):
    res = solve("Tom met 3 delegates. How many delegates did Tom meet?", curated.registry)
    assert res.answer.committed and res.answer.value == 3.0

    res2 = solve(
        "Tom built 3 counters. How many counters did Tom build?",
        curated.registry,
    )
    assert res2.answer.committed and res2.answer.value == 3.0

    res3 = solve("There are 4 apples on the counter.", curated.registry)
    assert all(
        u.sense() == "noun"
        for r in res3.premises
        for u in r.units
        if u.surface.lower() == "counter"
    )


def test_clean_generation_for_monetary_levy_on_payer(curated):
    for seed in (1, 3, 7):
        gen = generate_candidate(curated, rule_id="arithmetic/monetary-levy-on-payer", seed=seed)
        assert gen.target_status == "matched", (seed, gen)
