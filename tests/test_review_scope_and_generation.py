"""Regression evidence for scoped quantities and generated premise quality."""

from dataclasses import replace

import pytest

from rulekit.data.project import load_project
from rulekit.data.schemas import VerbRolesCompatibilityPredicate
from rulekit.generation import generate_candidate
from rulekit.generation.reviews import read_review_history
from rulekit.kernel.engine import solve
from rulekit.kernel.model import EarningRate, PercentChange, Quantity, Rate


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


@pytest.fixture(scope="module")
def reg(project):
    return project.registry


def matched(reg, rule, text):
    return any(
        m.match.rule.id == "arithmetic/" + rule
        for results in solve(text, reg).document.rule_results.values()
        for m in results
    )


@pytest.mark.parametrize("verb", ["has", "received"])
@pytest.mark.parametrize("container", ["A box", "The box", "A large box"])
def test_container_and_participant_may_describe_the_same_items(reg, verb, container):
    text = f"Nora {verb} 3 books. {container} holds 9 books. How many books in total?"
    answer = solve(text, reg).answer
    assert not answer.committed and answer.clarification
    assert solve("Nora has 3 books. Iris has 9 books. How many books in total?", reg).value == 12


def test_moving_the_lot_does_not_duplicate_it(reg):
    text = ("Mira buys 1 large bag of 5 coins and 1 small bag of 3 coins. "
            "She puts the contents of both bags in the jar. ")
    assert solve(text + "How many coins are in the jar?", reg).value == 8
    assert not solve(text + "How many coins in total?", reg).answer.committed
    for change in ("Mira buys 1 large bag of 5 coins and 9 small bags of 3 coins. ",
                   "Mira buys 1 large bag of 5 coins and 1 small bag of 3 pencils. "):
        result = solve(change + "She puts the contents of both bags in the jar. "
                       "How many coins are in the jar?", reg)
        assert not result.answer.committed
        assert not any(q.entity == "jar" for q in result.store.by_kind(Quantity))


@pytest.mark.parametrize("verb", ["bought", "contributed", "sold"])
@pytest.mark.parametrize("amount", ["20%", "nine halves"])
def test_transaction_comparison_does_not_scale_holdings(reg, verb, amount):
    result = solve(f"Iris had $50. Iris {verb} {amount} more dollars. How much money does Iris have?", reg)
    assert not result.answer.committed
    assert not list(result.store.by_kind(PercentChange))


def test_balance_change_needs_matching_earlier_evidence(reg):
    text = "Mira had $20. Mira has 25% more dollars. How much money does Mira have?"
    assert solve(text, reg).value == 25
    assert not solve(text.replace("dollars", "pounds"), reg).answer.committed
    assert not solve(text.replace("Mira had", "Iris had"), reg).answer.committed
    assert not solve(text.replace("Mira had $20. Mira has 25% more dollars.",
                                  "Mira has 25% more dollars. Mira had $20."), reg).answer.committed


def test_scope_of_conditional_account_comparison(reg):
    text = "Mira had $20. Mira gets 25% more money. How much money does Mira have?"
    answer = solve(text, reg).answer
    assert answer.value == 25
    assumption, = answer.assumptions
    assert assumption.id == "change-relative-to-balance"
    assert assumption.sentences == (0, 1)
    ordinary = replace(reg, assumption_reading="ordinary")
    request = solve(text, ordinary).answer
    assert not request.committed and request.clarification
    key = request.clarification.options[0].id
    assert solve(text, ordinary, interpretation=key).value == 25
    assert not solve(text.replace("20", "40"), ordinary, interpretation=key).answer.committed


def test_percentage_deposit_belongs_to_the_same_account(reg):
    text = ("Mira has $40 in her wallet. If she puts 25% more money into her wallet, "
            "how much money will she have?")
    answer = solve(text, reg).answer
    assert answer.value == 50
    assumption, = answer.assumptions
    assert assumption.id == "change-relative-to-balance"
    assert [s.site for s in assumption.scope.sources] == ["wallet[mira]", "wallet[mira]"]
    for place in ("her purse", "a jar", "his wallet"):
        changed = text.replace("into her wallet", f"into {place}")
        assert not solve(changed, reg).answer.committed
    assert not solve(text.replace(" in her wallet", ""), reg).answer.committed


@pytest.mark.parametrize("comparison", [
    "puts 25% less money into her wallet",
    "gets 25% more money from her wallet",
    "adds 25% more money to her jar",
    "has 25% more money in her bag",
    "has 25% more money on Monday",
])
def test_percent_comparison_does_not_drop_a_conflicting_complement(reg, comparison):
    text = f"Mira had $40 in her wallet. Mira {comparison}. How much money does Mira have?"
    assert not solve(text, reg).answer.committed


def test_personal_group_scope_still_accepts_a_plural_reference(reg):
    assert matched(reg, "group-total-leading", "In total, they sold 24 books.")
    assert not matched(reg, "group-total-leading", "In total books cost 18 buttons.")


def test_condensed_comparison_preserves_the_action_and_standard(reg):
    text = "Otis invites 10 guests. Mira invites half more than Otis. How many guests does Mira invite?"
    assert solve(text, reg).value == 15
    assert solve(text.replace("half", "200%"), reg).value == 30
    for value in ("ten fifths", "10/5"):
        assert not solve(text.replace("half", value), reg).answer.committed
    assert not solve(text.replace("than Otis", "than Nora"), reg).answer.committed
    explicit = "Otis has 10 pens. Mira has 3/2 more pens than Otis. How many pens does Mira have?"
    assert solve(explicit, reg).value == 25


@pytest.mark.parametrize("period", ["per hour", "each hour", "every hour", "an hour"])
@pytest.mark.parametrize("minutes", [45, 60, 61, 90])
def test_single_participant_activity_cannot_exceed_its_window(reg, period, minutes):
    text = f"Nora practices {minutes} minutes {period}. How many minutes does Nora practice an hour?"
    result = solve(text, reg)
    assert result.value == (minutes if minutes <= 60 else None)
    if minutes > 60:
        assert not list(result.store.by_kind(Rate))


@pytest.mark.parametrize("slots", [["unknown"], ["item", "item"]])
def test_frame_ellipsis_must_be_declared_once_for_a_mapped_role(slots):
    with pytest.raises(ValueError, match="ellipsis"):
        VerbRolesCompatibilityPredicate(verb="act", roles={"theme": ["item"]}, allow_ellipsis=slots)


def test_service_ellipsis_stays_unresolved_until_scoped(reg):
    first = "Nora charges $5 to wash a window and $8 to wash"
    rates = list(solve(first + " a car.", reg).store.by_kind(EarningRate))
    assert [(r.per, r.value) for r in rates] == [("window", 5), ("car", 8)]
    omitted = list(solve(first + ".", reg).store.by_kind(EarningRate))
    assert len(omitted) == 2 and not omitted[1].per
    assert not matched(reg, "coordinated-service-tariffs", first.replace("to wash", "to mow") + " a car.")


@pytest.mark.parametrize("rule,valid,invalid", [
    ("practiced-skill-context", "The teacher is practicing her writing.", "The teacher is playing her writing."),
    ("counted-partition-price", "Of these 9 pens, 3 pens cost $2 each.", "Of these 9 pens, 10 pens cost $2 each."),
    ("measured-removal-2d-shared-unit", "The rectangle 5 by 8 cm was cut out.", "The rectangle 5 by 8 cm was removed out."),
    ("dated-measured-input", "On Tuesday, Nora used 8 liters of milk.", "On Tuesday, Nora used 8 yards of milk."),
    ("explicit-per-recipient-unit-count", "Each person needs 4 bags.", "Each person intended 4 bags."),
    ("distributive-scheduled-event-count", "They each have 9 games.", "They each own 9 games."),
    ("indexed-completion-amount-ordinal", "During the second week Nora read 10 pages.", "During second week Nora read 10 pages."),
    ("fixed-purchase-line", "The teacher buys a book for $8.", "The teacher buy a book for $8."),
    ("event-relative-increase-step", "Each following storm would cause half more houses to collapse.",
     "Each following storm would causes half more houses to collapse."),
    ("after-acquisition-discard-reason", "After downloading 12 files Nora deleted half of them because they were useless.",
     "After downloading 11 files Nora deleted half of them because they were useless."),
])
def test_neighbours(reg, rule, valid, invalid):
    assert matched(reg, rule, valid)
    assert not matched(reg, rule, invalid)


# Keep the historical verdicts independent of the current generation algorithm.
# Resolve IDs through the append-only history so the source text stays unique.
REVIEWED = (
    "rev-a5bb0a5c256f4f06",  # practiced-skill-context
    "rev-48d0cf6103e2434f",  # planned-coin-exchange
    "rev-026b51cb2d464571",  # percent-change-event-count
    "rev-a2c1a9dd65364c21",  # ordinary-purchase-lot-price
    "rev-a67f63883e2d4fb3",  # ordinal-relative-event-rate
    "rev-7e54393a0fa94583",  # named-holders-proportional-pool
    "rev-b60a63c32d484911",  # measured-removal-2d-shared-unit
    "rev-52413ece311f4754",  # measured-holder-subset-progressive
    "rev-e6506b0d72a149fe",  # measured-content-resulting-total
    "rev-752a740c19dd4533",  # indexed-completion-amount-ordinal
    "rev-75d66c1156c54de2",  # holder-prefix-0
    "rev-428293106e77403a",  # group-total-leading
    "rev-9e3b46ba8f8249fa",  # fractional-content-loss-with-cause-clause
    "rev-c552d30d88954c56",  # fraction-of-remnant
    "rev-26b6f77a63d54d00",  # fraction-delta-relation-elided
    "rev-8300958b6f364c76",  # formed-material-context
    "rev-a5edbbcc435845ef",  # fixed-purchase-line
    "rev-491c1e5894f44c21",  # explicit-per-recipient-unit-count
    "rev-e790a02638da419c",  # event-relative-increase-step
    "rev-18232de81adf4fd4",  # equal-population-arrival-with-return-share
    "rev-2ccb25ae00894955",  # distributive-scheduled-event-count
    "rev-b65eb6d5f72b4223",  # dated-measured-input
    "rev-50403d06fd2f4ccf",  # daily-portion
    "rev-d34292354c4f44dd",  # counted-partition-price
    "rev-9278c63ca1734407",  # coordinated-service-tariffs
    "rev-4dbc0e57428540fc",  # container-package-contents-totality-transfer
    "rev-f03e2cecf5654634",  # container-dimensions-relative-first-and-third
    "rev-027bef1bc4a145de",  # commercial-work-context
    "rev-314befc559984eb0",  # after-acquisition-discard-reason
    "rev-a27bcfdfd4524c90",  # activity-active-cadence
    "rev-8e9ac0e259db46b7",  # active-provision-of-item
    "rev-af587d84e41c44d0",  # acquired-batch-disposal-reason
    "rev-e7e6f3856e454cf1",  # ability-based-measured-sale-quote
)


@pytest.fixture(scope="module")
def history(project):
    return {r.get("resolves") or r["id"]: r for r in read_review_history(project, 10000)}


@pytest.mark.parametrize("identity", REVIEWED)
def test_saved_seed_produces_a_clean_replacement(project, history, identity):
    record = history[identity]
    candidate = generate_candidate(project, rule_id=record["target_rule"],
                                   generation_mode="strict", seed=record["seed"])
    assert candidate.target_status == "matched"
    assert candidate.clean_reading and not candidate.grammar_deficiencies
    assert candidate.to_json()["text"] != " ".join([
        *record.get("context_before", []), record["sentence"], *record.get("context_after", [])
    ])


def test_archived_contribution_cannot_scale_own_cash(reg, history):
    reviewed = history["rev-cf64cd4389934a1e"]
    assert reviewed["verdict"] == "valid"
    assert not list(solve(reviewed["sentence"], reg).store.by_kind(PercentChange))
    legitimate = history["rev-64a85681613c4785"]
    assert matched(reg, "fraction-delta-relation", legitimate["sentence"])
