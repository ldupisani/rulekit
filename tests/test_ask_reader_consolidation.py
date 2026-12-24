"""Counterfactual controls for consolidated curated ask readers."""

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


PURCHASES = "Mira bought a hat for $30. Mira bought a book for $7. Mira bought a coat for $9. "


@pytest.mark.parametrize("target,value", [
    ("", 46), (" for the hat", 30), (" for her hat", 30), (" for just the hat", 30),
    (" for the hat in total", 30), (" for the hat altogether", 30),
    (" for the hat and the book combined", 37), (" for the hat and and the book", None),
    (" for the book in combined", None), (" for only the book", 7),
    (" for the hat and the book", 37), (" for the book and the coat", 16),
    (" for the coat, the book, and the hat", 46), (" for the hat and the pen", None),
    (" for the red hat", None), (" for Nora's hat", None), (" for the hat or the book", None),
    (" for the hat and the hat", None), (" for the hat in Rome", None),
])
def test_only_selected_payments(project, target, value):
    text = PURCHASES + f"How much did Mira pay{target}?"
    r = solve(text, project.registry, retain_ask=True)
    assert r.value == value, r.answer
    if target:
        assert not solve(text, project.registry.without_ask("ask/how-much-pay-for-item")).answer.committed
        if value is not None:
            assert not r.deficiencies()
            assert r.matched_ask(project.registry)[0].id == "ask/how-much-pay-for-item"
            assert r.answer.proof
            if value == 37:
                hat, book, total, other = r.answer.proof.steps
                assert [hat.evidence[0].item, book.evidence[0].item] == ["hat", "book"]
                assert total.rule == "inference/sum-selected-payments"
                assert other.rule == "scope/other-purchased-items"
                assert [e.item for e in other.evidence] == ["coat"]


def test_separate_buyer_cannot_supply_a_missing_payment(project):
    text = "Leo bought a book for $8. Nora bought a pen for $5. How much did Leo spend on the book and the pen?"
    assert not solve(text, project.registry).answer.committed


@pytest.mark.parametrize("aux", ["does", "did", "will", "would", "can", "could", "should", "do"])
def test_each_payer_requires_an_equal_division(project, aux):
    bill = "Four friends buy 4 pencils that cost $2 each and 2 books that cost $4 each. "
    q = f"How much {aux} each of them pay?"
    r = solve(bill + "They divide the bill equally. " + q, project.registry, retain_ask=True)
    if aux in {"does", "did", "will", "would"}:
        assert r.value == 4 and not r.deficiencies()
        assert r.matched_ask(project.registry)[0].id == "ask/stated-equal-bill-group"
    else:
        assert not r.answer.committed
    assert not solve(bill + q, project.registry).answer.committed


@pytest.mark.parametrize("phrase,value", [
    ("is my", 10), ("is Mary's", 8), ("is their Mary's", None),
    ("is your", None), ("is Leo's", None), ("was my", None),
])
def test_exact_age_reference(project, phrase, value):
    text = f"My child is 10 years old. Mary's child is 8 years old. How old {phrase} child?"
    r = solve(text, project.registry, retain_ask=True)
    assert r.value == value
    if value is not None:
        assert r.matched_ask(project.registry)[0].id == "ask/how-old-is-explicitly-possessed"


@pytest.mark.parametrize("past,verb", [("deleted", "delete"), ("discarded", "discard"), ("rejected", "reject")])
def test_share_is_specific_to_the_action(project, past, verb):
    prefix = f"Nora downloaded 300 files and {past} 60% of them. What percentage of the files did "
    r = solve(prefix + f"Nora {verb}?", project.registry, retain_ask=True)
    assert r.value == 60 and not r.deficiencies()
    assert r.matched_ask(project.registry)[0].id == "ask/stated-event-percentage"
    assert not solve(prefix + f"Mira {verb}?", project.registry).answer.committed


@pytest.mark.parametrize("names,value", [
    ("Leo and Mira", 5), ("Mira, Tom, and Leo", 13), ("Leo and Leo", None),
    ("Mira or Leo", None), ("Mira and and Leo", None), ("Mira and Sue", None),
])
def test_exact_named_roster(project, names, value):
    text = "Mira has 2 apples. Tom has 8 apples. Leo has 3 apples. "
    r = solve(text + f"How many apples do {names} have in total?", project.registry, retain_ask=True)
    assert r.value == value
    if value is not None:
        ask, query, _ = r.matched_ask(project.registry)
        assert ask.id == "ask/how-many-combined-named-list"
        assert query["holders"] == (["leo", "mira"] if value == 5 else ["mira", "tom", "leo"])


def test_explicit_whole_purchase_target_is_distinct_from_a_subset(project):
    text = PURCHASES + "How much did Mira pay for everything"
    result = solve(text + "?", project.registry, retain_ask=True)
    assert result.value == 46 and not result.deficiencies()
    assert result.matched_ask(project.registry)[1]["evidence_payment_target"] == "everything"
    assert not solve(text + " except the hat?", project.registry).answer.committed
    assert solve("Lena buys 6 books at $4 each. How much did Lena spend on everything?",
                 project.registry).value == 24


@pytest.mark.parametrize("clause,reader", [
    ("they have in total", "how-many-combined"),
    ("they have in all", "how-many-combined-in-all"),
    ("all of them have in total", "how-many-all-combined"),
])
def test_explicit_group_preserves_qualifiers_and_needs_a_roster(project, clause, reader):
    question = f"How many red apples do {clause}?"
    facts = "Mira has 3 red apples. Leo has 4 red apples. Mira has 2 green apples. "
    result = solve(facts + question, project.registry, retain_ask=True)
    ask, query, _ = result.matched_ask(project.registry)
    assert ask.id == f"ask/{reader}"
    assert query["measure_qualifier"] == "red" and query["holders"] == ["mira", "leo"]
    assert result.value == 7 and not result.deficiencies()
    for prefix in ("", facts + "Mira sees Zoe. "):
        missing = solve(prefix + question, project.registry, retain_ask=True)
        assert not missing.answer.committed
        assert not missing.matched_ask(project.registry)[1].get("holders")


@pytest.mark.parametrize("target,value", [
    ("hats altogether", 15), ("the books in total", 24), ("her hats", 15),
    ("the hats and the books combined", 39), ("the red hats", None), ("the pens", None),
])
def test_targeted_unit_prices_stay_on_their_purchases(project, target, value):
    text = "Mira buys 3 hats at $5 each. Mira buys 4 books at $6 each. "
    result = solve(text + f"How much did Mira spend on {target}?", project.registry)
    assert result.value == value, result.answer
    if value is not None:
        assert result.answer.proof.steps[0].rule == "inference/priced-purchase"
        assert not result.deficiencies()
        if value != 39:
            outside = result.answer.proof.steps[-1]
            assert outside.rule == "scope/other-purchased-items"
            other, = outside.evidence
            assert other.item == ("book" if value == 15 else "hat")
            assert result.log.excluded_expenditure_keys == {other.key()}
            assert other.key() not in result.log.consumed_expenditure_keys


@pytest.mark.parametrize("aux,expected", [
    ("does", 15), ("will", 15), ("would", 15), ("can", None), ("should", None),
])
def test_priced_item_and_general_spending_share_the_auxiliary_boundary(project, aux, expected):
    text = f"Mira buys 3 hats at $5 each. How much {aux} Mira spend on hats altogether?"
    result = solve(text, project.registry)
    assert result.value == expected
    assert not solve(text, project.registry.without_ask("ask/how-much-pay-for-item")).answer.committed


@pytest.mark.parametrize("target,expected", [("bread", 7), ("fuel", 10), ("milk", None)])
def test_bare_mass_noun_identifies_a_payment(project, target, expected):
    text = f"Mira paid $7 for bread. Mira paid $10 for fuel. How much did Mira pay for {target}?"
    assert solve(text, project.registry).value == expected


@pytest.mark.parametrize("target,expected", [
    ("2 hats", 14), ("2 hats in total", 14), ("2 hats in all", 14),
    ("2 hats and the book", None), ("2 hats and 3 books", None), ("2 red hats", None),
    ("2 hats from Leo", None), ("2 hats if she buys a book", None),
])
def test_question_count_cannot_mask_a_second_target(project, target, expected):
    text = f"A hat costs $7. How much did Mira pay for {target}?"
    assert solve(text, project.registry).value == expected


@pytest.mark.parametrize("reader,form", [
    ("how-much-pay-for-item", "default"), ("how-much-pay-for-item", "possessed"),
    ("how-much-pay-for-item", "coordinated"), ("how-much-pay-for-quantity", "default"),
    ("how-much-bare-entity", "default"), ("stated-equal-bill-group", "default"),
    ("how-old-is-explicitly-possessed", "default"), ("stated-event-percentage", "default"),
    ("how-many-combined-named-list", "default"), ("how-many-combined", "default"),
    ("how-many-combined-in-all", "default"), ("how-many-all-combined", "default"),
])
def test_answerable_forms_use_their_declared_reader_and_actual_evidence(project, reader, form):
    from rulekit.generation import generate_ask_scenario
    target = "ask/" + reader
    example = generate_ask_scenario(
        project, ask_id=target, ask_form=form, scenario_mode="answerable", seed=17,
    )
    result = solve(example.text, project.registry, retain_ask=True, reference_year=example.reference_year)
    ask, query, _ = result.matched_ask(project.registry)
    assert (ask.id, ask.question_form) == (target, form)
    assert result.answer.committed and not result.deficiencies()
    assert query == example.query and result.value == example.answer["value"]
    assert not solve(example.question, project.registry).answer.committed


@pytest.mark.parametrize("subject", [
    "they have in total", "they have in all", "all of them have in total",
])
def test_competing_rosters_require_a_choice_bound_to_the_document(project, subject):
    text = f"Mira has 3 books. Leo has 4 books. The club has 6 books. How many books do {subject}?"
    pending = solve(text, project.registry, retain_ask=True)
    assert not pending.answer.committed and pending.answer.clarification
    assert not pending.matched_ask(project.registry)[1].get("holders")
    people, whole = pending.answer.clarification.options
    for option, value in ((people, 7), (whole, 13)):
        selected = solve(text, project.registry, interpretation=option.id)
        assert selected.value == value and selected.answer.clarification.selected == option.id
        changed = solve(text.replace("Leo", "John"), project.registry, interpretation=option.id)
        assert not changed.answer.committed
