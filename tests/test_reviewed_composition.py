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
GOALS = (GOAL, GOAL.removesuffix("-must"), GOAL.removesuffix("-must") + "-need")
RATE = "ask/elected-adjusted-hourly-rate"
SHARE = "ask/nested-equal-distribution"
BALANCE = "ask/projected-installment-balance"
SAVINGS = "ask/projected-savings-purchase-balance"
PAYMENTS = (
    BALANCE, BALANCE + "-what", "ask/projected-payment-balance-after-periods-amount",
    "ask/projected-payment-balance-after-periods-what",
)
TARGETS = (RATE, *GOALS, SHARE, SHARE + "-pronoun", *PAYMENTS, SAVINGS)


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
    assert len(forms) == 15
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
            elif form.id in GOALS:
                assert "Wednesday" in ex.question and "Nora" in ex.question
                expected = 20 + (20 - 9)
            elif form.id == SAVINGS:
                assert "Mira" in ex.question and "she" in ex.question
                expected = 10 * 15 - 100
            elif form.id in PAYMENTS:
                assert "Paige" in items[0]
                if form.question_form == "named-owner":
                    assert "Paige's" in ex.question
                months, = [n for n in range(1, 5) if f"{n} month" in ex.question]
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
    assert (trials, cuts) == (45, 93)


def test_default_form_replay_never_licenses_a_sibling(isolated):
    from rulekit.generation.ask_verification import verified_composition_review
    from rulekit.generation.reviews import ask_review_signature, review_replay

    record(isolated, "planned-priced-purchase-for-price", "Lena planned to buy a desk for $300.")
    record(isolated, "installment-payment-policy-if",
           "A store accepts payment of $30 per month if a 10% down payment is made.")
    contract = AskVerification(
        kind="projection", premise_rule="arithmetic/installment-payment-policy-if", evidence="proof",
        source="300 less a tenth and three payments of 30", expected=180, expected_exact="180",
        expected_assumptions=["closed-finance-charges"],
    )
    default = generate(isolated, BALANCE, locked_bindings={"elapsed": "3 months"})
    assert default.ask_form == "default"
    draft = verified_composition_review(isolated, replace(default, ask_form=None), contract)
    original = draft.model_dump(mode="json")
    explicit = draft.model_dump(mode="json")
    explicit["ask_scenario"]["ask_form"] = "default"
    assert ask_review_signature(original) == ask_review_signature(explicit)
    assert review_replay(isolated, original)["status"] == "current"
    rounded = draft.model_dump(mode="json")
    del rounded["ask_scenario"]["answer"]["exact_value"]
    rounded["ask_scenario"]["verification"]["expected_exact"] = None
    assert "independent exact value" in review_replay(isolated, rounded)["detail"]
    named = generate(isolated, BALANCE, "named-owner", locked_bindings={"elapsed": "3 months"})
    with pytest.raises(ValueError, match="no longer replays"):
        verified_composition_review(isolated, replace(named, ask_form=None), contract)
    pinned = verified_composition_review(isolated, named, contract).model_dump(mode="json")
    assert ask_review_signature(pinned) != ask_review_signature(original)
    pinned["ask_scenario"]["ask_form"] = None
    assert review_replay(isolated, pinned)["status"] == "regressed"
    explicit["ask_scenario"]["answer"]["proof"][-1]["sources"] = [0]
    assert review_replay(isolated, explicit)["status"] == "regressed"


@pytest.mark.parametrize("issue", ["awaiting_proof", "incomplete", "changed"])
def test_exhaustive_projection_audit_requires_the_reviewed_trace(isolated, issue):
    from rulekit.generation.ask_verification import verified_composition_review
    from rulekit.generation.composition_audit import audit_summary

    record(isolated, "collected-nested-population", "8 children collected 3 boxes of apples.")
    record(isolated, "nested-content-subset",
           "3 boxes each had 4 bags, with each bag having 6 apples.")
    example = generate_ask_scenario(isolated, ask_id=SHARE, seed=17, scenario_mode="validated_premises")
    draft = verified_composition_review(isolated, example, AskVerification(
        kind="synthetic", expected=9, expected_exact="9", expected_assumptions=[],
        source="Three boxes of four bags of six apples shared eight ways."))
    draft.verdict = "valid"
    append_review(isolated, draft)

    def document(expected):
        rows = composition_coverage(isolated, SHARE, seeds=(17,), exhaustive=True)
        assert audit_summary(rows)["proof_statuses"] == {expected: 1}
        doc, = [d for row in rows for g in row["verification"]["groups"]
                for d in g["documents"] if d["text"] == example.text]
        return doc

    complete = document("complete")
    assert complete["proof_status"] == "complete"
    assert complete["proof_steps"][-1]["facts"][1]["kind"] == "nested-total"
    answer = draft.ask_scenario.answer
    if issue == "awaiting_proof":
        del answer["proof"]
    elif issue == "incomplete":
        answer["proof"][-1]["facts"].pop(1)
    else:
        answer["proof"][-2]["conclusion"]["status"] = "asserted"
    append_review(isolated, draft)
    stale = document(issue)
    assert stale["status"] == "unresolved" and stale["proof_status"] == issue


def test_reviewed_join_varies_suppliers_and_preserves_locks(isolated):
    people = {"Lena": (15, 6, "Saturday", "Sunday", "laps"),
              "Nora": (12, 8, "Sunday", "Monday", "pages")}
    links = {}
    for name, (goal, done, day, _, item) in people.items():
        links[name] = [
            record(isolated, "owned-performance-goal", f"{name}'s daily goal is {goal} {item}."),
            record(isolated, "rear-completed-performance", f"{name} did {done} {item} on {day}."),
        ]
    for target in GOALS:
        seen = set()
        for seed in range(6):
            case = generate(isolated, target, seed=seed)
            assert generate(isolated, target, seed=seed).text == case.text
            name, = [person for person in people if person in case.question]
            goal, done, _, day, item = people[name]
            assert day in case.question and item in case.question
            assert case.answer["value"] == goal + (goal - done)
            assert not case.answer["assumptions"]
            assert [p["validated_review_id"] for p in case.premises] == links[name]
            seen.add(name)
        assert seen == set(people)
        fixed = generate(isolated, target, locked_bindings={"who": "Nora"})
        assert fixed.answer["value"] == 16 and "Monday" in fixed.question
    report, = composition_coverage(isolated, GOAL, seeds=range(6))
    assert report["distinct_source_sets"] == 2
    assert report["distinct_documents"] == len({t["text"] for t in report["trials"]})


def test_reviewed_event_moves_with_its_predicate_and_keeps_its_day(isolated):
    from rulekit.generation.reviews import occurrence_facts
    from rulekit.generation.sample import _fact_json

    story = "On Sunday, Fia was able to do 3 laps."
    record(isolated, "owned-performance-goal", "Fia's daily goal is 8 laps.")
    record(isolated, "fronted-limited-performance", story)
    sample = generate(isolated, GOAL)
    assert sample.answer["value"] == 13 and "Monday" in sample.question
    result = solve(sample.text, isolated.registry)
    facts = [_fact_json(f, isolated) for f in result.facts() if f.provenance.sentence == 1]
    relation, = [f for f in facts if f["type"] == "VerbalRelation"]
    before = relation["fields"]["event"]
    moved, = occurrence_facts([relation], result.premises[1], source=1, destination=0)
    assert moved["fields"]["event"] == before.replace("s1:", "s0:")
    assert moved["fields"]["obj"] == "sunday"
    assert relation["fields"]["event"] == before
    for event in ("s1:u999", "s0:u4"):
        altered = dict(relation, fields=dict(relation["fields"], event=event))
        with pytest.raises(ValueError):
            occurrence_facts([altered], result.premises[1], source=1, destination=0)


def test_rejected_join_cannot_consume_the_next_attempts_evidence(isolated, monkeypatch):
    from rulekit.generation import reviews

    record(isolated, "planned-priced-purchase-for-price", "Lena planned to buy a desk for $300.")
    for payment in (15, 30):
        record(isolated, "installment-payment-policy-if",
               f"A store accepts payment of ${payment} per month if a 10% down payment is made.")
    first = generate(isolated, BALANCE)
    match = reviews._reviewed_facts_match
    failures = []

    def reject_first_policy(actual, expected):
        if not failures and actual and actual[0]["sentence"] == 1:
            failures.append(actual)
            return False
        return match(actual, expected)

    monkeypatch.setattr(reviews, "_reviewed_facts_match", reject_first_policy)
    second = generate(isolated, BALANCE)
    assert failures and second.search_attempts == 2
    assert first.question == second.question
    assert first.premises[0]["validated_review_id"] == second.premises[0]["validated_review_id"]
    assert first.premises[1]["validated_review_id"] != second.premises[1]["validated_review_id"]
    assert {first.answer["value"], second.answer["value"]} == {180, 225}


def test_deictic_variants_retain_their_own_scope(curated):
    for who, container, amount in (("Mira", "basket", 6), ("Dena", "box", 9)):
        story = f"{who} put {amount} notebooks in the {container}. "
        question = f"How many notebooks did {who} put in the {container}?"
        assert solve(story + question, curated.registry).value == amount
        for changed in (question.replace(who, "Nora"), question.replace(container, "bowl"),
                        question.replace("?", " yesterday?")):
            assert not solve(story + changed, curated.registry).answer.committed


def test_diversity_gate_detects_losses_hidden_by_another_form():
    from rulekit.validation.generation_coverage import diversity_regressions

    def row(form, count):
        return dict(
            ask=GOAL, form=form, readiness="verified", diversity_status="varied_evidence",
            awaiting_sources=False, distinct_documents=count, distinct_bindings=count,
            trials=[dict(seed=s, text=f"{form} {i % count}", sources=[str(i % count)],
                         answered=True, verified_review=f"approval-{form}-{i % count}")
                    for i, s in enumerate(SEEDS)],
        )

    target = dict(seeds=list(SEEDS), minimum=dict(distinct_documents=5), max_single_document_forms=0,
                  axes=["distinct_bindings"], forms={GOAL: {"first": [3], "second": [2]}})
    rows = [row("first", 3), row("second", 2)]
    assert not list(diversity_regressions(rows, target))
    errors = list(diversity_regressions([row("first", 2), row("second", 3)], target))
    assert len(errors) == 1 and "first distinct_bindings" in errors[0]
    rows[0]["trials"][2]["verified_review"] = None
    assert "lacks a verified trial" in next(diversity_regressions(rows, target))
    assert any("disappeared" in message for message in diversity_regressions(rows[1:], target))

    shared = [dict(row("value", n), operation=op, generation_path=f"{op}.declared")
              for n, op in [(3, "value"), (2, "term")]]
    target.update(minimum={}, forms={GOAL: {"value": [3]}},
                  paths={GOAL: {"value": {"term.declared": [2]}}})
    assert not list(diversity_regressions(shared, target))
    assert "term.declared disappeared" in next(diversity_regressions(shared[:1], target))
    assert "value disappeared" in next(diversity_regressions(shared[1:], target))


def test_diversity_counts_resolved_roles_and_preserves_event_links():
    from types import SimpleNamespace
    from rulekit.generation.diversity import Diversity, axes

    def sample(word, offset, owner="Fia", time="Sunday", place="garden", second=False):
        event = f"s0:u{offset}"
        other = f"s0:u{offset + 1}"
        facts = [
            {"type": "VerbalRelation", "fields": {"event": event, "subject": "Fia", "place": place}},
            {"type": "VerbalRelation", "fields": {"event": other, "subject": "Nora", "place": place}},
            {"type": "EventTime", "fields": {"event": other if second else event, "day": time}},
        ]
        role = {"owner": dict(surface=word, units=[offset], references=[owner])}
        return SimpleNamespace(
            premises=[dict(facts=facts, validated_review_id="source", target_rule="relation")],
            query={}, consumer="consumer", text=word, question=word, answer={},
            question_frame={"clauses": [dict(status="hypothetical", bindings=role)]},
        )

    tracker = Diversity()
    tracker.inputs = {}
    tracker.record(sample("her", 1))
    tracker.record(sample("Fia's", 2))
    report = dict(eligible_sources=[["source"]], truncated=False, trials=[{"readiness": "answerable"}] * 2)
    tracker.report(report)
    assert report["distinct_documents"] == 2
    assert report["diversity_status"] == "wording_only"
    original = axes(sample("her", 1))
    for axis, changes in (
        ("participants", dict(owner="Nora")), ("places", dict(place="shop")),
        ("times", dict(time="Monday")), ("bindings", dict(second=True)),
    ):
        changed = axes(sample("her", 1, **changes))
        assert changed[axis] != original[axis]
        assert changed["combined_inputs"] != original["combined_inputs"]


def test_composition_index_pins_every_coordinate_and_requires_current_controls(isolated):
    from rulekit.generation.ask_verification import verified_composition_review
    from rulekit.generation.composition import composition_verifier

    links = [
        record(isolated, "planned-priced-purchase-for-price", "Lena planned to buy a desk for $300."),
        record(isolated, "installment-payment-policy-if",
               "A store accepts payment of $30 per month if a 10% down payment is made."),
    ]
    case = generate(isolated, BALANCE, locked_bindings={"elapsed": "1 month"})
    draft = verified_composition_review(isolated, case, AskVerification(
        kind="synthetic", source="300 less 30 down and one payment of 30",
        expected=240, expected_exact="240", expected_assumptions=["closed-finance-charges"]))
    approved = append_review(isolated, draft.model_copy(update={"verdict": "valid"}))
    index = composition_verifier(isolated)
    assert index(BALANCE, None, case.text, links, year=2026)["verified_review"] == approved["id"]
    for form, suppliers, context in [
        ("named-owner", links, {}), ("default", links[::-1], {}),
        ("default", links, {"interpretation": "alternative"}), ("default", links, {"year": 2027}),
    ]:
        assert index(BALANCE, form, case.text, suppliers, **{"year": 2026, **context})["verified_review"] is None
    assert index.inspect(BALANCE, None, case.text.replace("1 month", "2 months"),
                         links, year=2026)[0] == "unexplored_inputs"
    assert index.inspect(BALANCE, None, case.text, links)[0] == "awaiting_verification"
    broken = draft.model_copy(deep=True, update={"verdict": "valid"})
    for step in broken.ask_scenario.answer["proof"]:
        step["sources"] = [i for i in step["sources"] if i != 0]
    append_review(isolated, broken)
    latest = composition_verifier(isolated)
    assert latest.inspect(BALANCE, None, case.text, links, year=2026)[0] == "unresolved"
    assert latest.inspect(BALANCE, None, case.text.replace("1 month", "2 months"),
                          links, year=2026)[0] == "awaiting_verification"


@pytest.mark.parametrize("ask", PAYMENTS)
@pytest.mark.parametrize("form", ["default", "named-owner"])
def test_installment_horizon_is_a_complete_local_period(isolated, ask, form):
    record(isolated, "planned-priced-purchase-for-price", "The classmate planned to buy the cutlery for $60.")
    record(isolated, "installment-payment-policy-if",
           "A store accepts payment of $30 per month if a 10% down payment is made.")
    case = generate(isolated, ask, form, locked_bindings={"elapsed": "1 month"})
    assert case.answer["value"] == 60 - 6 - 30
    assert [a["id"] for a in case.answer["assumptions"]] == ["closed-finance-charges"]
    clause, = case.question_frame["clauses"]
    assert (clause["text"], clause["kind"], clause["role"]) == ("1 month", "payment-horizon", "input")
    for n in (2, 3, 4):
        with pytest.raises(GenerationError):
            generate(isolated, ask, form, locked_bindings={"elapsed": f"{n} months"})
        result = solve(case.text.replace("1 month", f"{n} months"), isolated.registry, retain_ask=True)
        assert result.matched_ask(isolated.registry)[0].id == ask
        assert not result.answer.committed and "exceed" in result.answer.reason
    assert solve(case.text.replace("$60", "$100").replace("1 month", "3 months"), isolated.registry).value == 0


def test_exhaustive_inputs_distinguish_approval_unseen_and_decline(isolated):
    from rulekit.generation.ask_verification import verified_composition_review
    from rulekit.generation.composition_audit import DeclineControl, audit_failures, audit_summary

    ids = [record(isolated, "planned-priced-purchase-for-price", "Lena planned to buy a desk for $60."),
           record(isolated, "installment-payment-policy-if",
                  "A shop accepts payment of $25 per month if a 15% down payment is made.")]
    case = generate_ask_scenario(isolated, ask_id=BALANCE, ask_form="named-owner", seed=17,
                                 scenario_mode="validated_premises", locked_bindings={"elapsed": "1 month"})
    draft = verified_composition_review(isolated, case, AskVerification(
        kind="synthetic", expected=26, expected_exact="26", expected_assumptions=["closed-finance-charges"],
        source="60 less 9 down and one payment of 25"))
    append_review(isolated, draft.model_copy(update={"verdict": "valid"}))
    decline = DeclineControl(
        ask=BALANCE, form="named-owner", sources=ids, text=case.text.replace("1 month", "3 months"),
        query=dict(consumer="installment-balance", entity="lena", elapsed="3.0", period="month"),
        local=[dict(reader=BALANCE, kind="payment-horizon", role="input", status="specified", text="3 months")],
        reason="the stated payments exceed the purchase balance", unresolved=[],
        basis="Three payments of 25 exceed the remaining 51.")
    path = isolated.root / "generation" / "composition-declines.jsonl"
    path.write_text(decline.model_dump_json() + "\n")
    assert decline.replay(isolated.registry) is None
    for change in (dict(text=case.text), dict(form="default"), dict(local=[]),
                   dict(reason="another reason"), dict(query=case.query), dict(unresolved=["her"])):
        assert decline.model_copy(update=change).replay(isolated.registry)
    rows = composition_coverage(isolated, BALANCE, seeds=(17,), exhaustive=True)
    named, = [row for row in rows if row["form"] == "named-owner"]
    group, = named["verification"]["groups"]
    assert group["sources"] == tuple(ids)
    assert [doc["status"] for doc in group["documents"]] == [
        "verified", "unexplored_inputs", "verified_decline", "unresolved"]
    assert group["status"] == "unresolved"
    assert audit_summary(rows)["by_document"]["verified"] == 1
    assert audit_summary(rows)["proof_statuses"] == {"complete": 1, "verified_decline": 1}
    assert list(audit_failures(rows))
    assert all("verification" not in row for row in composition_coverage(isolated, BALANCE))
    path.write_text(decline.model_copy(update={"sources": ids[::-1]}).model_dump_json())
    with pytest.raises(ValueError, match="lost their exact suppliers"):
        composition_coverage(isolated, BALANCE, exhaustive=True)


def test_question_draw_prefers_an_unused_duration_over_possessive_variation(isolated):
    from rulekit.generation.diversity import replay_trial

    record(isolated, "planned-priced-purchase-for-price", "Lena planned to buy a desk for $300.")
    record(isolated, "installment-payment-policy-if",
           "A store accepts payment of $30 per month if a 10% down payment is made.")
    report, = [row for row in composition_coverage(isolated, BALANCE, seeds=SEEDS)
               if row["form"] == "default"]
    cases = [replay_trial(isolated, report, trial) for trial in report["trials"]]
    assert len({case.query["elapsed"] for case in cases}) == len(SEEDS)
    assert report["distinct_answers"] == len(SEEDS)


def test_exhaustive_enumeration_reaches_beyond_preview(isolated, monkeypatch):
    from rulekit.generation import composition

    record(isolated, "owned-performance-goal", "Lena's daily goal is 15 laps.")
    record(isolated, "rear-completed-performance", "Lena did 6 laps on Saturday.")
    joins = composition._joined_reviews

    def many(*args):
        fields, rows = next(joins(*args))
        for index in range(66):
            yield fields, [rows[0], dict(rows[1], validated_review_id=str(index))]

    monkeypatch.setattr(composition, "_joined_reviews", many)
    preview, = composition_coverage(isolated, GOAL)
    assert preview["truncated"] and preview["combinations"] == 64
    full, = composition_coverage(isolated, GOAL, exhaustive=True)
    assert not full["truncated"] and full["combinations"] == 66
    assert len(full["verification"]["groups"]) == 66
    assert {g["sources"][-1] for g in full["verification"]["groups"]} == set(map(str, range(66)))


@pytest.mark.parametrize("buyer", ["sibling", "supplier"])
def test_reviewed_possessive_requires_actual_personal_binding(isolated, buyer):
    record(isolated, "planned-priced-purchase-for-price", f"The {buyer} planned to buy a desk for $300.")
    record(isolated, "installment-payment-policy-if",
           "A store accepts payment of $30 per month if a 10% down payment is made.")
    locks = {"elapsed": "1 month"}
    explicit = generate(isolated, BALANCE, form="named-owner", locked_bindings=locks)
    assert explicit.answer["value"] == 240
    if buyer == "sibling":
        case = generate(isolated, BALANCE, locked_bindings=locks)
        assert case.query == explicit.query
        assert case.answer["value"] == explicit.answer["value"]
    else:
        with pytest.raises(GenerationError, match="unlicensed-person-role"):
            generate(isolated, BALANCE, locked_bindings=locks)
        # A sampling failure must stay visible in the finite audit.
        rows = composition_coverage(isolated, BALANCE, seeds=(17,), exhaustive=True)
        default, = (row for row in rows if row["form"] == "default")
        documents = default["verification"]["groups"][0]["documents"]
        assert len(documents) == 8
        assert all("unlicensed-person-role" in doc["reason"] for doc in documents)
        assert {doc["status"] for doc in documents} == {"unresolved"}
