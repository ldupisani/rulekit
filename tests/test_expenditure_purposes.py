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
    assert "[expense-competing]" in r.answer.reason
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


@pytest.mark.parametrize("story,issue", [
    ("Mira bought a ticket for $7.", "missing"),
    ("Mira bought a toy ticket for $7.", "modifier"),
    ("Mira bought a coat.", "evidence"),
    ("Mira bought a coat for $7. Mira spent $20 on clothing.", "overlap"),
    ("Mira bought a coat for $7. Mira paid $8 for the coat.", "settlement"),
    ("Mira bought a coat for $7. Mira bought a hat for 2 euros.", "scope"),
])
def test_designer_reports_expense_boundary(reg, story, issue):
    result = solve(story + " How much did Mira spend on clothing?", reg)
    assert not result.answer.committed
    assert f"[expense-{issue}]" in result.answer.reason


@pytest.mark.parametrize("other", [
    "bought a hat.", "bought a hat for $12 on Monday.", "bought a hat for $12 at the store.",
    "spent $8 on a movie ticket.", "bought a hat for 7 euros.",
])
def test_separate_participant_does_not_need_a_closed_ledger(reg, other):
    story = "Mira bought a coat for $25. Nora " + other
    question = " How much did Mira spend on clothing?"
    result = solve(story + question, reg)
    assert result.value == 25, result.answer
    step = next(s for s in result.answer.proof.steps if s.rule == "scope/other-buyers")
    assert all(f.provenance.sentence == 1 for f in step.evidence)
    assert all(s.participant == "mira" for a in result.answer.assumptions for s in a.scope.sources)
    if not other.startswith("spent"):
        assert not solve(story.replace("Nora", "Mira") + question, reg).answer.committed


@pytest.mark.parametrize("story,heading,amount", [
    ("Mira bought a train ticket for $6.", "transport", 6),
    ("Mira paid $6 for a train ticket.", "transport", 6),
    ("Mira spent $6 on a train ticket.", "transport", 6),
    ("Mira spent $14 on two concert tickets.", "entertainment", 14),
    ("Mira bought a train ticket for $6. Mira paid $6 for the train ticket.", "transport", 6),
    ("Mira bought a bottle of soda for $4.", "food", 4),
    ("Mira bought 3 bottles of soda for $4.", "food", 4),
    ("Mira bought 3 bottles of soda for $4 each.", "food", 12),
    ("Mira spent $4 on 3 bottles of soda.", "food", 4),
    ("Mira bought a sandwich for $8. Mira paid $4 for a bottle of soda.", "food", 12),
    ("Mira bought 3 apples for $4.", "food", 4),
    ("Mira paid $6 for Nora's train ticket.", "transport", None),
    ("Mira bought a train ticket for $6. Mira paid $6 for two train tickets.", "transport", None),
    ("Mira bought a bottle of soda for $4. Mira paid $4 for the soda.", "food", None),
    ("Mira bought a bottle of soda for $4. Mira paid $4 for the bottle.", "food", None),
    ("Mira bought a bottle of soda for $4 on Monday.", "food", None),
])
def test_event_target_and_lot_operands(reg, story, heading, amount):
    result = solve(story + f" How much did Mira spend on {heading}?", reg)
    assert result.value == amount, result.answer
    if amount is not None:
        assert result.answer.assumptions and result.answer.proof and not result.deficiencies()
        assert result.log.consumed_expenditure_keys == {e.key() for e in result.store.by_kind(Expenditure)}


@pytest.mark.parametrize("item,heading", [
    ("toy apple", "food"), ("toy cake", "food"), ("photo album", "entertainment"),
    ("school video", "entertainment"), ("toy mango", "food"),
])
@pytest.mark.parametrize("frame", ["bought a {} for $8", "paid $8 for a {}"])
def test_changed_or_unknown_sense_never_inherits_a_bare_heading(reg, item, heading, frame):
    r = solve(f"Mira {frame.format(item)}. How much did Mira spend on {heading}?", reg)
    assert not r.answer.committed
    assert not r.answer.assumptions


@pytest.mark.parametrize("item,heading", [("red apple", "food"), ("blue shirt", "clothing")])
def test_explicit_modifier_preserves_the_product_reading(reg, item, heading):
    r = solve(f"Mira paid $8 for a {item}. How much did Mira spend on {heading}?", reg)
    assert r.value == 8
    assert r.answer.assumptions[0].scope.sources[0].details == (item, heading)


@pytest.mark.parametrize("story,heading,amount", [
    ("Mira bought a sandwich for $8. Mira bought a mango for $2.", "food", 10),
    ("Mira paid $3 for a peach.", "food", 3),
    ("Mira paid $3 for lemonade.", "food", 3),
    ("Mira bought a bottle of milk for $4.", "food", 4),
    ("Mira bought 3 pounds of rice for $4 each.", "food", 12),
    ("Mira bought a pair of shoes for $60.", "clothing", 60),
    ("Mira bought a new jacket for $20.", "clothing", 20),
    ("Mira paid $25 for a pair of socks.", "clothing", 25),
    ("Mira paid $4 for a subway ticket.", "transport", 4),
    ("Mira bought a plane ticket for $40.", "transport", 40),
    ("Mira paid $12 for a taxi fare.", "transport", 12),
    ("Mira bought a music video for $4.", "entertainment", 4),
    ("Mira bought a theater ticket for $7.", "entertainment", 7),
    ("Mira paid $85 for a hotel room.", "accommodation", 85),
    ("Mira paid $100 for a house rental.", "rent", 100),
    ("Mira paid $100 for apartment rent.", "rent", 100),
    ("Mira paid $30 for tuition fees.", "tuition", 30),
    ("Mira paid $20 for a lesson.", "tuition", 20),
])
def test_spending_conventions_need_supported_product_or_service(reg, story, heading, amount):
    question = f" How much did Mira spend on {heading}?"
    r = solve(story + question, reg)
    assert r.value == amount, r.answer
    assert r.answer.assumptions and r.answer.proof
    assert not solve(story + question, reg.without_ask(ASK)).answer.committed


@pytest.mark.parametrize("item,heading", [
    ("a chicken", "food"), ("water", "food"), ("a car", "transport"),
    ("a computer", "entertainment"), ("a textbook", "tuition"), ("school fees", "tuition"),
    ("a room", "accommodation"), ("an apartment", "rent"), ("a ticket", "transport"),
])
def test_product_does_not_establish_an_intention(reg, item, heading):
    for story in (f"Mira bought {item} for $9.", f"Mira paid $9 for {item}."):
        assert not solve(story + f" How much did Mira spend on {heading}?", reg).answer.committed


def test_service_gate_does_not_transfer_to_ownership(reg):
    result = solve("Mira bought a hotel room for $90. How much did Mira spend on accommodation?", reg)
    assert not result.answer.committed


@pytest.mark.parametrize("product", ["pen", "blue pencil", "book"])
def test_exclusion_is_question_relative_and_proven(reg, product):
    story = f"Mira bought a banana for $2. Mira bought a {product} for $3."
    result = solve(story + " How much did Mira spend on food?", reg)
    assert result.value == 2
    step = next(s for s in result.answer.proof.steps if s.rule == "scope/purpose-exclusion")
    fields = dict(step.conclusion.fields)
    assert fields["purpose"] == "food" and fields["excluded_by"] and not fields["heading"]
    assert result.answer.assumptions[0].scope.sources[-1].details[1:3] == ("exclude", "food")
    assert len(result.log.excluded_expenditure_keys) == 1
    unknown = solve(story.replace("banana", "coat") + " How much did Mira spend on clothing?", reg)
    assert not unknown.answer.committed and unknown.answer.clarification
    assert not solve(f"Mira bought a {product} for $3. How much did Mira spend on food?", reg).answer.committed


def test_clarification_identifies_the_unresolved_line(reg):
    story = "Mira bought a hat for $7. Mira bought a ticket for $12."
    r = solve(story + " How much did Mira spend on clothing?", reg)
    assert not r.answer.committed
    assert all(word in r.answer.clarification.prompt for word in (
        "Mira", "ticket", "12 dollars", "clothing", "sentence 2"))
    assert not r.answer.clarification.options


def test_exclusion_cannot_override_a_conflicting_convention(reg):
    frame = next(f for f in reg.expenditure_classes if f.effect == "exclude" and f.item == "writing_implement")
    conflicting = replace(reg, expenditure_classes=(*reg.expenditure_classes,
                                                     frame.model_copy(update={"effect": "include"})))
    r = solve("Mira bought a sandwich for $8. Mira bought a pen for $2. How much did Mira spend on food?",
              conflicting)
    assert not r.answer.committed and "[expense-competing]" in r.answer.reason


def test_exclusion_confirmation_is_bound_to_the_whole_reading(reg):
    ordinary = replace(reg, assumption_reading="ordinary")
    text = "Mira bought a mango for $3. Mira bought a pen for $4. How much did Mira spend on food?"
    choice, = solve(text, ordinary).answer.clarification.options
    assert solve(text, ordinary, interpretation=choice.id).value == 3
    for old, new in [("pen", "pencil"), ("$4", "$5"), ("Mira", "Nora"), ("food", "clothing"),
                     ("$3.", "$3 on Monday."), ("$3.", "$3 at the cafe."), ("$3", "3 euros")]:
        assert not solve(text.replace(old, new), ordinary, interpretation=choice.id).answer.committed


@pytest.mark.parametrize("second", [12, 25])
@pytest.mark.parametrize("reverse", [False, True])
def test_identical_products_keep_their_buyers_and_prices(reg, second, reverse):
    lines = ["Mira bought a hat for $25.", f"Nora bought a hat for ${second}."]
    if reverse:
        lines.reverse()
    for buyer, cost in (("Mira", 25), ("Nora", second)):
        result = solve(" ".join(lines) + f" How much did {buyer} spend on clothing?", reg)
        assert result.value == cost and not result.store.collisions
        assert result.answer.assumptions[0].scope.sources[0].participant == buyer.lower()
        assert len(result.log.excluded_price_keys) == 1
    same = solve(" ".join(lines).replace("Nora", "Mira") + " How much did Mira spend on clothing?", reg)
    assert not same.answer.committed


@pytest.mark.parametrize("story", [
    "Mira bought a toy bottle of milk for $4.",
    "Mira paid $4 for a bottle of toy milk.",
    "Mira bought two apples for $5. Mira paid $5 for an apple.",
    "Mira bought a banana for $2. Nora bought a cake for $4 from their account.",
    "Mira bought a banana for $2. Nora bought a cake for $4 with Mira.",
    "Mira bought a banana for $2. She bought an apple.",
])
def test_unresolved_scope_is_not_an_independent_expense(reg, story):
    assert not solve(story + " How much did Mira spend on food?", reg).answer.committed
