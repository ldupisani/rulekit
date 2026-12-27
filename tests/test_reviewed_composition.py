"""Reviewed premises, compatible assignments and verified answers are distinct gates."""
from dataclasses import replace
from pathlib import Path
from shutil import copy2

import pytest

from rulekit.data.project import load_project
from rulekit.generation import GenerationError, generate_ask_scenario
from rulekit.generation.ask_verification import AskVerification, verified_ask_review
from rulekit.generation.composition import composition_coverage, extract_premises
from rulekit.generation.reviews import append_review, read_reviews, resolve_review, validated_premise_candidates
from rulekit.generation.sample import promote_reading_candidate
from rulekit.generation.workbench import build_review_record_from_candidate
from rulekit.kernel.engine import solve
from rulekit.validation.generation_coverage import SEEDS

ROOT = Path("projects/curated")
GOAL = "ask/minimum-goal-with-carried-shortfall-must"
RATE = "ask/elected-adjusted-hourly-rate"
SHARE = "ask/nested-equal-distribution"
BALANCE = "ask/projected-installment-balance"
SAVINGS = "ask/projected-savings-purchase-balance"
PAYMENTS = (
    BALANCE, BALANCE + "-what", "ask/projected-payment-balance-after-periods-amount",
    "ask/projected-payment-balance-after-periods-what",
)
TARGETS = (RATE, GOAL, SHARE, SHARE + "-pronoun", *PAYMENTS, SAVINGS)


@pytest.fixture(scope="module")
def curated():
    return load_project(ROOT)


@pytest.fixture
def isolated(curated, tmp_path):
    copy2(ROOT / "generation.yaml", tmp_path / "generation.yaml")
    return replace(curated, root=tmp_path)


def record(project, name, sentence, *, naturalness=None):
    draft = promote_reading_candidate(project, rule_id="arithmetic/" + name, sentence=sentence)
    assert draft.clean_reading and draft.target_status == "matched"
    review = build_review_record_from_candidate(draft.to_json(), verdict="valid", naturalness=naturalness)
    return append_review(project, review)["id"]


def generate(project, ask, form="default", seed=17, **options):
    return generate_ask_scenario(project, ask_id=ask, ask_form=form, scenario_mode="validated_premises",
                                 seed=seed, reference_year=2026, **options)


def test_independent_promotion_and_source_recheck(isolated):
    story = ("Mira works for $10 an hour and 15 hours a week. It's been a week since she began working. "
             "She saved all her money because she wants to purchase a desk for $100. ")
    ask = "How much money will she have left after she purchases the desk?"
    check = AskVerification(kind="synthetic", expected=50, source="one week of earnings less desk", declines=[ask])
    source = verified_ask_review(isolated, SAVINGS, story + ask, ask, check)
    saved = append_review(isolated, source.model_copy(update={"verdict": "valid"}))
    drafts = extract_premises(isolated, saved["id"])
    assert len(read_reviews(isolated)) == 1
    wage, tenure, intention = drafts
    assert "candidate" not in tenure and "candidate" not in intention
    draft = wage["candidate"]
    assert "verdict" not in draft and draft["extracted_from"]["review_id"] == saved["id"]
    review = build_review_record_from_candidate(draft, verdict="valid")
    with pytest.raises(ValueError):
        append_review(isolated, review.model_copy(update={"sentence": "Mira has $100."}))
    origin = append_review(isolated, review)["premise_evidence"]["extracted_from"]
    assert origin["sentence_index"] == 0
    resolve_review(isolated, saved["id"], "Preserve the previous judgment.")
    with pytest.raises(KeyError):
        append_review(isolated, review)


def test_matching_fields_alone_cannot_license_overpayment(isolated):
    record(isolated, "planned-priced-purchase-for-price", "The classmate planned to buy the cutlery for $60.")
    policy = "A shop accepts payment of $25 per month if a 15% down payment is made."
    record(isolated, "installment-payment-policy-if", policy)
    ex = generate(isolated, BALANCE, "named-owner", locked_bindings={"elapsed": "2 months"})
    assert "the classmate's balance" in ex.question
    assert ex.answer["value"] == 1
    with pytest.raises(GenerationError, match="exceed"):
        generate(isolated, BALANCE, "named-owner", locked_bindings={"elapsed": "3 months"})


def test_alternative_reader_retains_its_own_identity_and_uses_actual_weekday(isolated):
    record(isolated, "owned-performance-goal", "Lena's daily goal is 15 laps.")
    source = record(isolated, "rear-completed-performance", "Lena did 6 laps on Saturday.")
    ex = generate(isolated, GOAL)
    assert "Sunday" in ex.question and "laps" in ex.question and "Lena" in ex.question
    assert ex.answer["value"] == 24
    assert ex.premises[1]["validated_review_id"] == source
    assert ex.premises[1]["target_rule"] == "arithmetic/rear-completed-performance"
    with pytest.raises(GenerationError, match="locked"):
        generate(isolated, GOAL, locked_bindings={"who": "Alex"})
    resolve_review(isolated, source, "Close the issue and preserve this judgment.")
    report, = composition_coverage(isolated, GOAL)
    assert report["steps"][1]["reusable"]
    assert report["combinations"] == 1 and report["trials"][0]["answered"]


def test_explicit_replacement_beats_preferred_history(isolated):
    name = "fronted-completed-performance"
    old = record(isolated, name, "On Tuesday, Nora did 9 situps.", naturalness="preferred")
    fresh = record(isolated, name, "On Tuesday, Mira did 8 situps.")
    resolve_review(isolated, old, "Use the replacement.", replacement_review_id=fresh)
    for options in ({}, dict(preserve_bindings_for=frozenset({"arithmetic/" + name}), only_named_sources=True)):
        rows = validated_premise_candidates(isolated, **options)
        assert [row["validated_review_id"] for row in rows] == [fresh]


def test_evidence_pool_only_supplies_the_proposed_scope(isolated):
    quote = "Paige planned to buy a laptop for $400. "
    policy = "A shop accepts payment of $25 per month if a 15% down payment is made. "
    question = "How much will her balance be after paying for 3 months?"
    extra = "If Paige wants to pay an extra $10 for the deposit, "
    assert solve(quote + policy + question, isolated.registry).value == 265
    assert solve(quote + policy + extra + question, isolated.registry).value == 255
    source = verified_ask_review(isolated, BALANCE, quote + policy + extra + question, question,
                                 AskVerification(kind="synthetic", expected=255, source="extra deposit"))
    saved = append_review(isolated, source.model_copy(update={"verdict": "valid"}))
    drafts = extract_premises(isolated, saved["id"])
    assert [d["sentence"] for d in drafts if "candidate" in d] == [quote.strip(), policy.strip()]
    assert not composition_coverage(isolated, BALANCE)[0]["combinations"]


def test_compositions_have_independent_answers_and_no_fallback(isolated):
    # Use a private review set. Adding another valid example in Designer must
    # never change the expected arithmetic or pronoun choices in this test.
    story = ("Nora earns $48 a day and works for 6 hours. Nora has the option of working hard to make "
             "a bonus of an additional $12 a day, but the work results in a 2-hour longer workday. ")
    question = "How much does Nora earn per hour if she decides to earn the bonus?"
    source = verified_ask_review(isolated, RATE, story + question, question,
                                 AskVerification(kind="synthetic", expected=7.5, source="60 over 8 hours"))
    saved = append_review(isolated, source.model_copy(update={"verdict": "valid"}))
    for row in extract_premises(isolated, saved["id"]):
        append_review(isolated, build_review_record_from_candidate(row["candidate"], verdict="valid"))
    for name, sentence in (
        ("owned-performance-goal", "Nora's workout goal is 20 situps."),
        ("fronted-completed-performance", "On Tuesday, Nora did 9 situps."),
        ("collected-nested-population", "8 children collected 3 boxes of apples."),
        ("nested-content-subset", "3 boxes each had 4 bags, with each bag having 6 apples."),
        ("planned-priced-purchase-for-price", "Paige planned to buy a laptop for $400."),
        ("installment-payment-policy-if", "A shop accepts payment of $25 per month if a 15% down payment is made."),
        ("work-pay-and-schedule", "Mira works for $10 an hour and 15 hours a week."),
        ("elapsed-activity-tenure", "It's been a week since Mira began working."),
        ("all-savings-priced-intention", "Mira saved all her money because she wants to purchase a desk for $100."),
    ):
        record(isolated, name, sentence)
    report, = composition_coverage(isolated, RATE)
    assert report["combinations"] == 1
    assert report["trials"][0]["answered"] and report["trials"][0]["verified_review"] is None
    trials = cuts = 0
    forms = [a for a in isolated.registry.ask_forms if a.id in TARGETS]
    assert len(forms) == 13
    for form in forms:
        reduced = isolated.registry.without_ask(form.id)
        for seed in SEEDS:
            ex = generate(isolated, form.id, form.question_form, seed)
            assert ex.minimal and all(row["validated_review_id"] for row in ex.premises)
            assert ex.question_status == dict(reader=form.id, answered=True, unresolved_references=[])
            items = [row["sentence"] for row in ex.premises]
            if form.id == RATE:
                assert "Nora" in ex.question and "she" in ex.question
                expected = (48 + 12) / (6 + 2)
            elif form.id == GOAL:
                assert "Wednesday" in ex.question and "Nora" in ex.question
                expected = 20 + (20 - 9)
            elif form.id == SAVINGS:
                assert "Mira" in ex.question and "she" in ex.question
                expected = 10 * 15 - 100
            elif form.id in PAYMENTS:
                assert "Paige" in items[0]
                if form.question_form == "named-owner":
                    assert "Paige's" in ex.question
                months, = [n for n in (2, 3, 4) if f"{n} months" in ex.question]
                expected = 400 - 60 - 25 * months
            else:
                clause, = ex.question_frame["clauses"]
                assert clause["bindings"]["group"]["references"] == ["8 children"]
                assert clause["bindings"]["self"]["references"] == ["8 children"]
                expected = 3 * 4 * 6 / 8
            assert ex.answer["value"] == expected
            assert not solve(ex.question, isolated.registry, tracing=False).answer.committed
            assert not solve(ex.text, reduced, tracing=False).answer.committed
            trials += 1
            for i in range(len(items)):
                shorter = " ".join(items[:i] + items[i+1:] + [ex.question])
                assert not solve(shorter, isolated.registry, tracing=False).answer.committed
                cuts += 1
    assert (trials, cuts) == (39, 81)
