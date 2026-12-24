"""Independent controls for stated allocations and scoped spending classifications."""

from dataclasses import replace

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve
from rulekit.kernel.model import Expenditure


@pytest.fixture(scope="module")
def reg():
    return load_project("projects/curated").registry


WARDROBE = "Mira buys a hat for $20 and two shirts for $6 each. "
OUTING = "Mira buys two concert tickets for $9 each. Mira buys a coat for $25. "
ALLOCATION = "Mira has a budget of $200. Mira spends 25% on entertainment, 10% on food, and the rest on books. "
ASK = "ask/budget-purpose-amount"


@pytest.mark.parametrize("story,question,amount", [
    (ALLOCATION, "How much does Mira spend on entertainment total?", 50),
    (ALLOCATION, "How much money does Mira spend in total on books?", 130),
    ("Nora spent $15 on entertainment. ", "How much did Nora spend on entertainment?", 15),
    ("Nora paid $81 for tuition. ", "How much did she pay for tuition in total?", 81),
    ("Nora spent $8 on food. Nora spent $14 on rent. ", "How much did Nora spend on rent?", 14),
])
def test_named_expense_and_allocated_share_need_no_convention(reg, story, question, amount):
    r = solve(story + question, reg, retain_ask=True)
    assert r.value == amount, r.answer
    assert not r.deficiencies() and not r.answer.assumptions
    assert r.matched_ask(reg)[0].id == ASK


@pytest.mark.parametrize("story,question,amount", [
    (WARDROBE, "How much did she spend on clothing?", 32),
    (OUTING, "How much money did Mira spend on entertainment total?", 18),
    (OUTING, "How much did Mira spend in total on clothing?", 25),
    ("Leo buys three bus tickets for $4 each. ", "How much did Leo spend on transport?", 12),
    ("Leo buys a video game for $23. ", "How much did Leo spend on entertainment?", 23),
    ("Nora buys 4 apples at $2 each. ", "How much did Nora spend on food in total?", 8),
])
def test_restrict_before_summing(reg, story, question, amount):
    r = solve(story + question, reg, retain_ask=True)
    assert r.value == amount, r.answer
    assert not r.deficiencies() and r.answer.assumptions and r.answer.proof
    assert r.matched_ask(reg)[0].id == ASK
    assert not solve(story + question, reg.without_ask(ASK)).answer.committed


@pytest.mark.parametrize("story,target", [
    (WARDROBE, "entertainment total"), (WARDROBE, "food"), (OUTING, "entertainment yesterday"),
    (OUTING, "entertainment in Rome"), (OUTING, "entertainment in combined"),
    (OUTING, "entertainment and clothing"), (OUTING, "entertainment except the tickets"),
    (OUTING, "entertainment for Leo"), (OUTING, "entertainment in total in total"),
    ("Mira buys a bus ticket for $11. ", "entertainment"),
    ("Mira buys a ticket for $12. ", "entertainment"),
    ("Mira buys a game for $12. ", "entertainment"),
    ("Mira buys a computer for $120. ", "entertainment"),
    ("Mira buys a hat for $20. Mira buys a ticket for $7. ", "clothing"),
    ("Mira buys a hat for $20. Mira buys a coat. ", "clothing"),
    ("Mira buys a hat for $20. Mira paid $7 for the hat. ", "clothing"),
    ("Mira buys a hat for $20. Mira spends $37 on clothing. ", "clothing"),
    ("Mira spent $20 on rent. ", "tuition"),
    ("Nora buys a coat for $25. ", "clothing"),
])
def test_no_fallback_to_an_unrestricted_or_partial_total(reg, story, target):
    assert not solve(story + f"How much did Mira spend on {target}?", reg).answer.committed


def test_line_evidence_and_confirmation_are_local(reg):
    ordinary = replace(reg, assumption_reading="ordinary")
    text = WARDROBE + "How much did Mira spend on clothing?"
    pending = solve(text, ordinary)
    assert not pending.answer.committed and pending.answer.clarification
    choice, = pending.answer.clarification.options
    confirmed = solve(text, ordinary, interpretation=choice.id)
    assert confirmed.value == 32
    rows = confirmed.store.by_kind(Expenditure)
    assert confirmed.log.consumed_expenditure_keys == {e.key() for e in rows}
    sources = [s for a in confirmed.answer.assumptions for s in a.scope.sources]
    assert {(s.item, s.position) for s in sources} == {(e.item, e.position) for e in rows}
    assert len({s.position for s in sources}) == 2
    assert not solve(text.replace("$20", "$27"), ordinary, interpretation=choice.id).answer.committed
    assert not solve(text.replace("Mira", "Nora"), ordinary, interpretation=choice.id).answer.committed


def test_only_selected_buyer_and_class_supply_costs(reg):
    story = OUTING + "Daniel buys a concert ticket for $12. "
    r = solve(story + "How much did Mira spend on entertainment?", reg)
    assert r.value == 18, r.answer
    rows = r.store.by_kind(Expenditure)
    included = {e.key() for e in rows if e.entity == "mira" and e.item == "ticket"}
    assert r.log.consumed_expenditure_keys == included
    assert r.log.excluded_expenditure_keys == {e.key() for e in rows} - included
    assert all(s.participant == "mira" for a in r.answer.assumptions for s in a.scope.sources)
    assert solve(story + "How much did Daniel spend on entertainment?", reg).value == 12


@pytest.mark.parametrize("target,value", [("the shirts", 12), ("the hat", 20)])
def test_disjoint_fixed_and_unit_prices(reg, target, value):
    r = solve(WARDROBE + f"How much did Mira spend on {target}?", reg)
    assert r.value == value
    assert len(r.log.excluded_expenditure_keys) == 1
    assert not r.log.excluded_expenditure_keys & r.log.consumed_expenditure_keys


@pytest.mark.parametrize("question,amount", [("entertainment", 18), ("transport", 16)])
def test_identical_heads_keep_separate_admissions(reg, question, amount):
    story = "Nora buys two concert tickets for $9 each and two bus tickets for $8 each. "
    result = solve(story + f"How much did she spend on {question}?", reg)
    assert result.value == amount, result.answer
    assumption, = result.answer.assumptions
    assert [s.details for s in assumption.scope.sources] == [
        ("concert ticket", "entertainment"), ("bus ticket", "transport")]
    assert [s.amount for s in assumption.scope.sources] == [18, 16]
    selected, other = result.answer.proof.steps[:2]
    assert dict(selected.conclusion.fields)["included"] == (question == "entertainment")
    assert dict(other.conclusion.fields)["included"] == (question == "transport")
    assert len(result.log.excluded_expenditure_keys) == len(result.log.consumed_expenditure_keys) == 1


@pytest.mark.parametrize("story,amount", [
    ("Mira bought a coat for $24. Mira paid $24 for the coat.", 24),
    ("Mira bought a coat for $24. Mira paid $23 for the coat.", None),
    ("Mira buys one hat for $25.", 25),
    ("Mira bought a coat for 7 euros.", 7),
    ("Mira bought a coat for 7 euros. Mira bought a hat for $25.", None),
    ("Mira buys a coat for $24 on Monday. Mira buys a hat for $15.", None),
    ("Mira bought a coat for $24 at the mall. Mira buys a hat for $15.", None),
    ("Mira buys a coat for $24 for entertainment.", None),
    ("Mira buys a coat for $24. Mira shares the cost with Leo.", None),
    ("Mira buys a coat for $24. Mira paid $24.", None),
    ("Mira buys a coat for $24. Mira did not buy a shirt for $5.", None),
])
def test_cost_requires_a_reconciled_transaction(reg, story, amount):
    r = solve(story + " How much did Mira spend on clothing?", reg)
    assert r.value == amount, r.answer
    if amount is not None:
        assert r.log.consumed_expenditure_keys == {e.key() for e in r.store.by_kind(Expenditure)}


def test_heading_conflict_and_explicit_evidence(reg):
    # Simulate an extension that also assigns apparel to another budget.
    frame = next(f for f in reg.expenditure_classes if f.purpose == "clothing")
    ambiguous = replace(reg, expenditure_classes=(*reg.expenditure_classes,
                                                  frame.model_copy(update={"purpose": "entertainment"})))
    question = "How much did Mira spend on clothing?"
    r = solve(WARDROBE + question, ambiguous)
    assert not r.answer.committed and r.answer.clarification and not r.answer.clarification.options
    text = "Mira spent $24 on clothing. " + question
    explicit = solve(text, ambiguous)
    assert explicit.value == 24 and not explicit.answer.assumptions
    assert not solve(text, reg.without_ask(ASK)).answer.committed


@pytest.mark.parametrize("story", [ALLOCATION, "Mira spent $18 on food. "])
@pytest.mark.parametrize("question", [
    "How much will Mira spend on food?",
    "How much can Mira spend on food?",
    "How much euros did Mira spend on food?",
    "How much did Mira spend on food tomorrow?",
])
def test_observed_amount_cannot_change_denomination_or_time(reg, story, question):
    assert not solve(story + question, reg).answer.committed


def test_repeated_payment_needs_an_independent_occurrence(reg):
    text = "Nora paid $10 for rent. Nora spent $10 on rent. How much did Nora spend on rent?"
    unresolved = solve(text, reg)
    assert not unresolved.answer.committed and unresolved.answer.clarification
    assert solve(text.replace("Nora spent", "Nora also spent"), reg).value == 20
    observed = solve("Nora spent $10 on rent. How much did she spend on rent?", reg)
    assert observed.value == 10 and not observed.answer.assumptions
    assert observed.answer.proof.steps[0].rule == "inference/stated-value"
