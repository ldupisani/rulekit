"""Scope, provenance and occurrence checks for the newly hosted constructions."""

from dataclasses import replace
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.data.schemas import PatternRule
from rulekit.generation import generate_candidate, retest_candidate
from rulekit.generation.reviews import replay_premise_review
from rulekit.generation.workbench import build_review_record_from_candidate
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/curated"))


def sample(project, name, seed=17):
    c = generate_candidate(project, rule_id="arithmetic/" + name, seed=seed)
    assert c.target_status == "matched" and c.target_units
    assert c.clean_reading and not c.collisions and not c.deficiencies
    record = build_review_record_from_candidate(c.to_json(), verdict="valid").model_dump()
    assert replay_premise_review(project, record)["status"] == "current"
    return c


def fields(c, kind):
    return [f["fields"] for f in c.facts if f["type"] == kind]


@pytest.mark.parametrize("form", ["relative", "marked", "participial", "sale-offer"])
@pytest.mark.parametrize("basis", ["item-unit", "item-total", "serving-unit", "serving-total", "serving-single"])
def test_list_host_preserves_member_occurrences_and_price_basis(project, form, basis):
    c = sample(project, f"itemized-{form}-price-{basis}")
    first, last = sorted(fields(c, "Expenditure"), key=lambda f: f["position"])
    assert first["position"] < last["position"]
    assert first["basis"] == last["basis"] == "quote"
    assert first["measure"] == last["measure"]
    assert not first["entity"] and not last["entity"]
    assert last["lot_quantity"] == int(c.target_bindings["count"].split()[0])
    if form == "relative":
        assert c.target_bindings["cost"] == ("costs" if last["lot_quantity"] == 1 else "cost")
    price = int(c.target_bindings["price"].split()[0])
    if basis.endswith("-unit"):
        assert last["unit_price"] == price and "value" not in last
        subtotal = price * last["lot_quantity"]
    else:
        assert last["value"] == price and "unit_price" not in last
        subtotal = price
    group, = fields(c, "BatchEvidence")
    question = " How much does each friend pay?"
    assert solve(c.sentence + question, project.registry).value is None
    total = first["unit_price"] * first["lot_quantity"] + subtotal
    answer = solve(c.sentence + " They divide the bill equally." + question, project.registry)
    assert answer.value == pytest.approx(total / group["value"])


def test_list_replay_cannot_borrow_a_different_entry(project):
    c = sample(project, "itemized-relative-price-item-unit")
    matches = [m for m in c.actual_matches if m.rule_id == c.target_rule]
    assert len(matches) == 2
    first, last = sorted(matches, key=lambda m: min(m.consumed))
    assert c.target_units == last.consumed
    for text, units in [
        (c.sentence, first.consumed),
        (c.sentence.split(": ", 1)[1], ()),
        (c.sentence.replace("; and", "; 2 books that cost 3 dollars each; and"), ()),
        (c.sentence.replace("dollars", "euros", 1), ()),
    ]:
        retest = retest_candidate(project, rule_id=c.target_rule, seed=c.seed,
                                  sentence=text, target_units=units)
        assert retest.target_status == "absent"


@pytest.mark.parametrize("name", [
    "account-coordinated-payment", "account-coordinated-payment-amount",
    "account-coordinated-repayment", "account-coordinated-repayment-amount",
])
def test_distinct_dated_payments_stay_on_the_declared_account(project, name):
    c = sample(project, name)
    debt, first, last = fields(c, "AccountEntry")
    assert first["time"] and last["time"] and first["time"] != last["time"]
    assert debt["measure"] == first["measure"] == last["measure"]
    debtor = c.context_before[0].split()[0]
    story = c.to_json()["text"] + f" How much does {debtor} still owe?"
    assert solve(story, project.registry).value == debt["value"] - first["value"] - last["value"] > 0


def test_credit_deadline_is_neither_a_draw_nor_a_repayment(project):
    grant, deadline = fields(sample(project, "account-relative-full-settlement"), "AccountEntry")
    assert grant["kind"] == "limit"
    assert deadline["kind"] == "settlement" and deadline["attachment"] == "relative"


@pytest.mark.parametrize("variant,remaining", [
    ("named-", .25), ("elided-", .25), ("", .25), ("remainder-", .375), ("residual-", .375),
])
def test_material_pool_is_local_to_the_user_and_stage(project, variant, remaining):
    c = sample(project, f"fractional-resource-{variant}use-continuation")
    stock, = fields(c, "RegionEvidence")
    first, second = sorted(fields(c, "BatchEvidence"), key=lambda f: f["position"])
    assert first["marker"] == "opening"
    assert second["marker"] == ("opening" if remaining == .25 else "remainder")
    question = " How many kilograms of flour are left?"
    story = c.to_json()["text"] + question
    assert solve(story, project.registry).value == remaining * stock["value"]
    foreign = c.context_before[0] + " " + c.sentence.replace(c.sentence.split()[0], "Iris") + question
    assert solve(foreign, project.registry).value is None


def test_budget_remainder_requires_one_eligible_allocation(project):
    c = sample(project, "budget-purpose-remainder")
    budget, = fields(c, "ResourceAllocation")
    share, remainder = fields(c, "BatchEvidence")
    name = c.sentence.split()[0]
    end = c.sentence + f" How much money does {name} spend on {remainder['measure']}?"
    opening, = c.context_before
    assert solve(opening + " " + end, project.registry).value == pytest.approx(
        budget["value"] * (1 - share["value"])
    )
    for wrong in [opening.replace(name, "Iris"), opening + f" {name} has a budget of 200 dollars."]:
        assert solve(wrong + " " + end, project.registry).value is None


@pytest.mark.parametrize("name", ["fronted-resource-budget", "resource-budget-opening"])
def test_allocation_has_one_participant_and_no_charge(project, name):
    c = sample(project, name)
    allocation, = fields(c, "ResourceAllocation")
    balance, = fields(c, "ResourceBalance")
    assert balance["value"] == allocation["value"]
    assert balance["entity"] == c.sentence.split(" shopped")[0].split()[-1].casefold()
    assert not fields(c, "Expenditure")


@pytest.mark.parametrize("role", ["", "-with-role"])
def test_borrowed_participant_and_event_do_not_consume_host_units(project, role):
    c = sample(project, "before-named-encounter" + role)
    quantity, = fields(c, "Quantity")
    encounter, = fields(c, "Predication")
    order, = fields(c, "Before")
    assert encounter["subject"] == quantity["entity"] != encounter["dobj"]
    assert order["earlier"] != order["later"]
    borrowed = [p for p in c.premises if p.slot in {"actor", "governing"}]
    assert len(borrowed) == 2 and all(p.binding and not p.consumed for p in borrowed)


def test_site_requires_the_fold_on_the_same_event(project):
    c = sample(project, "purchase-site")
    relation, = fields(c, "VerbalRelation")
    quantity, = fields(c, "Quantity")
    assert relation["entity"] == quantity["entity"]
    assert relation["role"] == "spatial-location" and relation["event"]
    assert relation["obj"] == c.target_bindings["site"]
    assert all(f["source"] != c.target_rule for f in c.facts)
    # A direct match alone cannot certify an unrelated or absent event.
    rule = next(r for r in project.registry.rules if r.id == c.target_rule)
    data = rule.model_dump(exclude_defaults=True)
    data["generation_context"]["host"]["attachment_role"] = "allocation-context"
    changed = PatternRule.model_validate(data)
    reg = replace(project.registry, rules=tuple(
        changed if r.id == rule.id else r for r in project.registry.rules
    ), fingerprint="mismatched-attachment")
    other = retest_candidate(replace(project, registry=reg), rule_id=c.target_rule,
                             sentence=c.sentence, seed=c.seed)
    assert other.target_status == "absent"


def test_relative_clause_keeps_its_own_buyer_and_unknown_quantity(project):
    c = sample(project, "relative-purchase-target")
    purchase, = fields(c, "Expenditure")
    assert purchase["entity"] == c.target_bindings["who"].casefold()
    assert purchase["entity"] != c.sentence.split()[0].casefold()
    assert "quantity" not in purchase and "value" not in purchase


def test_survey_owner_and_population_are_distinct(project):
    c = sample(project, "population-rate-attribution")
    by_kind = {f["kind"]: f for f in fields(c, "BatchEvidence")}
    inquiry = by_kind["population-rate-inquiry"]
    assert inquiry["entity"] == by_kind["population-rate-attribution"]["entity"]
    assert inquiry["container"] == by_kind["population-rate-share"]["entity"] != inquiry["entity"]
    primary, rest = fields(sample(project, "population-average-rate-rest"), "BatchEvidence")
    assert primary["marker"] == rest["marker"]
    assert primary["measure"] == rest["measure"]


def test_counted_possession_measures_the_recipients(project):
    c = sample(project, "material-container-service-capacity")
    capacity, = fields(c, "BatchEvidence")
    assert capacity["marker"] == "capacity" and capacity["measure"] == "person"
    assert capacity["container"] == "bottle" and capacity["attribute"] == "meal"
    assert f"{int(capacity['value'])} people's meals" in c.sentence


@pytest.mark.parametrize("name", ["group-total-trailing", "with-inventory-bare", "with-inventory-located"])
def test_fragments_require_a_real_governing_context(project, name):
    candidate = sample(project, name)
    assert candidate.context_before or candidate.sentence.endswith("?")
    assert candidate.target_status == "matched"
    assert candidate.clean_reading


@pytest.mark.parametrize("suffix", ["", "-total"])
def test_second_group_purchase_has_its_own_basis(project, suffix):
    c = sample(project, "coordinated-relative-price-item" + suffix)
    first, last = sorted(fields(c, "Expenditure"), key=lambda f: f["position"])
    assert first["unit_price"] > 0
    assert ("value" in last) == bool(suffix)
    assert ("unit_price" in last) != bool(suffix)
    assert solve(c.sentence + " How much does each friend pay?", project.registry).value is None


@pytest.mark.parametrize("noun", ["item", "pair"])
def test_price_continuation_retains_buyer_and_pair_basis(project, noun):
    c = sample(project, f"relative-priced-{noun}-continuation")
    buyer = c.sentence.split()[0]
    prices = fields(c, "Expenditure")
    assert len(prices) == 2
    ask = f" How much should Mira budget to spend twice as much as {buyer} spent?"
    result = solve(c.sentence + ask, project.registry)
    assert result.value == 2 * sum(f["value"] for f in prices)
    assert solve(c.sentence + ask.replace(buyer, "Iris"), project.registry).value is None


def test_nested_population_and_remaining_containers(project):
    c = sample(project, "nested-content-generic-remainder")
    entries = fields(c, "BatchEvidence")
    whole, = [e for e in entries if e["kind"] == "nested-total"]
    parts = [e for e in entries if e["kind"] == "nested-subset"]
    first, rest = sorted(parts, key=lambda e: e["position"])
    assert 0 < first["value"] < whole["value"]
    assert rest["marker"] == "remainder"
    assert rest["entity"] == first["entity"] == whole["entity"]
    assert rest["measure"] == first["measure"] == whole["measure"]
    assert rest["container"] == first["container"]


def test_work_plan_does_not_create_earned_income(project):
    c = sample(project, "single-work-activity")
    plan, = [f for f in fields(c, "BatchEvidence") if f["kind"] == "inactive-saving-plan"]
    expense, = fields(c, "Rate")
    assert expense["entity"] == plan["entity"]
    assert plan["measure"] == expense["per"]
    assert len(fields(c, "ServiceScope")) == 1
    assert not fields(c, "Quantity")


def test_day_label_and_amount_are_separate(project):
    c = sample(project, "indexed-completion-amount-label")
    progress, = fields(c, "BatchEvidence")
    assert progress["value"] == int(c.target_bindings["amount"].split()[0])
    assert progress["measure"] == "page"
    assert int(progress["marker"]) in {2, 3, 4}
    assert progress["attribute"] == "day"


@pytest.mark.parametrize("name", [
    "before-named-encounter", "purchase-site", "relative-purchase-target",
])
def test_unlinked_borrowed_role_is_rejected(project, name):
    rule = next(r for r in project.registry.rules if r.id == "arithmetic/" + name)
    data = rule.model_dump(exclude_defaults=True)
    del data["generation_context"]["target_surface_links"]
    with pytest.raises(ValueError, match="borrowed role"):
        PatternRule.model_validate(data)
