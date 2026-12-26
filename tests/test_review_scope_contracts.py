"""A numeric answer needs the role, participants and perspective the ask names."""
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation.ask_generation import generate_ask_scenario, _search_validated_premise_scenario
from rulekit.generation.sample import generate_candidate, retest_candidate
from rulekit.kernel.engine import solve
from rulekit.kernel.model import BatchEvidence, GroupTotal, Price


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/curated"))


@pytest.mark.parametrize("text, expected", [
    ("Mira has 0 books. According to John, how many books does Mira have?", None),
    ("Mira has 4 pens. According to John how many pens does Mira have?", None),
    ("Mira has 4 pens. According to the teacher, how many pens does Mira have?", None),
    ("Mira has 4 pens. According to John, how many pens will Mira have?", None),
    ("John told Nora that Mira has 5 pens. According to Nora, how many pens does Mira have?", None),
    ("John told Nora that Mira has 5 pens. According to John, how many pens did Mira have?", None),
    ("John told Nora that Mira has 5 pens. According to John, how many pens does Mira own?", None),
    ("John told Nora that Mira has 5 pens. According to John, how many pens does Mira have in Rome?", None),
    ("John reported to Nora that Mira had 5 pens. According to John, how many pens did Mira have?", 5),
    ("Nora said that Tom has 6 books. John said that Tom has 3 books. "
     "According to Nora, how many books does Tom have?", 6),
    ("John said that Tom has 6 books. John said that Tom has 3 books. "
     "According to John, how many books does Tom have?", None),
    ("John denied that Tom has 6 books. According to John, how many books does Tom have?", None),
    ("Mira removed 3 books. How long did it take Mira to remove the book?", None),
    ("It took Mira 3 hours to clean the room. How long did it take Mira to clean the room?", 3),
    ("It took Mira 3 hours to clean the room. How long did it take Nora to clean the room?", None),
    ("It took Mira 3 hours to clean the room. How long did it take Mira to paint the room?", None),
    ("It took Mira 3 hours to clean the room. How long did it take Mira to clean the house?", None),
    ("It took Mira 3 hours to clean the room. How long does it take Mira to clean the room?", None),
    ("It took Mira 3 hours to clean the room. How long did it take Mira to clean the room today?", None),
    ("It took Mira 3 hours to clean the room. How long do it take Mira to clean the room?", None),
])
def test_restricted_recall(project, text, expected):
    result = solve(text, project.registry)
    assert result.value == expected, result.answer
    if expected is not None:
        row, = result.answer.proof.steps[0].evidence
        assert isinstance(row, BatchEvidence)
        assert row.value == expected


@pytest.mark.parametrize("premises, expected", [
    ("Mira has 3 books.", None),
    ("Mira is 3 years old.", None),
    ("The box can hold 4 books.", None),
    ("The boxes can hold 14 books.", 14),
    ("The boxes could hold 14 books.", None),
    ("The boxes hold 14 books.", None),
    ("Each box can hold 4 books.", None),
    ("There are 3 boxes. Each box can hold 4 books.", 12),
    ("There are 3 boxes. Each box holds 4 books.", None),
    ("There are 3 barrels. Each box can hold 4 books.", None),
    ("There are 3 boxes. Each bag can hold 4 books.", None),
    ("There are 3 boxes. Each box can hold 4 pens.", None),
    ("There are 3 boxes in Rome. Each box can hold 4 books.", None),
    ("There were 3 boxes. Each box can hold 4 books.", None),
    ("There are 3 boxes. Each box can hold 4 books. Each box can hold 5 books.", None),
])
def test_capacity_scope(project, premises, expected):
    result = solve(premises + " How many books can the boxes hold?", project.registry)
    assert result.value == expected, result.answer
    if expected == 12:
        stock, rate = result.answer.proof.steps[0].evidence
        assert (stock.measure, stock.value, rate.entity, rate.value) == ("box", 3, "box", 4)
        total, = result.store.by_kind(GroupTotal)
        assert total.scope == "box" and total.restricted and total.provenance.modal
        assert not solve(premises + " How many books are there?", project.registry).answer.committed


@pytest.mark.parametrize("text, expected", [
    ("The box can hold 15 toys. How many toys can the box hold?", 15),
    ("The box can hold 15 toys. How many more toys can the box hold?", None),
    ("The boxes can hold 15 toys. The boxes hold 4 toys. How many more toys can the boxes hold?", None),
])
def test_individual_and_residual_capacity(project, text, expected):
    assert solve(text, project.registry).value == expected


@pytest.mark.parametrize("transfer, expected, clarify", [
    ("shared them evenly among", 6, False),
    ("divided them equally between", 6, False),
    ("distributed them evenly to", 6, False),
    ("divided them evenly to", None, False),
    ("shared them evenly with", None, True),
    ("divided them equally with", None, True),
])
def test_sharing_membership(project, transfer, expected, clarify):
    text = f"Mira has 12 apples. Mira {transfer} 2 visitors. How many apples did each visitor receive?"
    result = solve(text, project.registry)
    assert result.value == expected, result.answer
    assert bool(result.answer.clarification) == clarify
    if clarify:
        row, = result.store.by_kind(BatchEvidence)
        assert (row.entity, row.marker, row.container) == ("mira", "with", "visitor")
        options = result.answer.clarification.options
        assert {o.id for o in options} == {"recipients-only", "include-distributor"}
        for choice, amount in (("recipients-only", 6), ("include-distributor", 4)):
            confirmed = solve(text, project.registry, interpretation=choice)
            assert confirmed.value == amount and confirmed.answer.clarification.selected == choice
            assert confirmed.store.by_kind(BatchEvidence) == result.store.by_kind(BatchEvidence)
        assert not solve(text, project.registry, interpretation="unknown").answer.committed


def test_discrete_shares_cannot_decide_participation(project):
    text = "Tom had 10 pens. Tom shared them equally with 2 friends. How many pens did each friend receive?"
    assert solve(text, project.registry).answer.clarification
    assert solve(text, project.registry, interpretation="recipients-only").value == 5
    included = solve(text, project.registry, interpretation="include-distributor")
    assert not included.answer.committed and included.answer.clarification.selected == "include-distributor"
    assert solve(text, project.registry).value is None
    explicit = text.replace("with", "among")
    assert solve(explicit, project.registry, interpretation="include-distributor").value == 5


@pytest.mark.parametrize("transaction, expected", [
    ("bought a coat for 20 euros and sold it for 60 euros", 40),
    ("purchased a coat for 60 dollars and sold it for 20 dollars", -40),
    ("bought a coat for 20 balances and sold it for 60 balances", None),
    ("bought a coat for 20 cents and sold it for 60 dollars", None),
    ("bought a coat for 20 dollars and sold it for 60 euros", None),
    ("bought a coat for 20 dollars and sold a hat for 60 dollars", None),
    ("buys a coat for 20 dollars and sold it for 60 dollars", None),
    ("ordered a coat for 20 dollars and sold it for 60 dollars", None),
])
def test_one_resale(project, transaction, expected):
    result = solve(f"Mira {transaction}. What was Mira's profit?", project.registry)
    assert result.value == expected, result.answer


def test_valuation_and_partitive_licences(project):
    reg = project.registry
    for subject in ("charcuterie", "sugar"):
        assert not solve(f"Each {subject} is worth 4 dollars.", reg).store.by_kind(Price)
    assert solve("Each magazine is worth 4 euros.", reg).store.by_kind(Price)
    for unit in ("album", "binder", "folder"):
        assert not reg.partitive_applies_to(unit, "pie")
        assert not reg.partitive_applies_to(unit, "apple")
        assert reg.partitive_applies_to(unit, "photo")
    assert reg.partitive_applies_to("box", "pie")
    assert reg.partitive_applies_to("bag", "marble")


@pytest.mark.parametrize("rule, bad, good", [
    ("negated-any-holding", "The teacher did never have any pens.", "The teacher did not have any pens."),
    ("coordinated-timed-event-counts", "Tom played 3 games on Monday and 4 games on weekend.",
     "Tom played 3 games on Monday and 4 games on Friday."),
    ("attributed-speech-claim-to-listener", "Mira reported John that Tom had 3 books.",
     "Mira reported to John that Tom had 3 books."),
    ("attributed-speech-claim-to-listener", "Mira suggested John that Tom had 3 books.",
     "Mira told John that Tom had 3 books."),
    ("same-number-as", "Mira owns the same number of processes as Tom.",
     "Mira owns the same number of bikes as Tom."),
    *[("cut-length-into-equal-pieces", f"Mira {v} a 12-meter rope into 3 equal pieces.",
       f"Mira {v}s a 12-meter rope into 3 equal pieces.") for v in ("partition", "slice")],
])
def test_reading_boundaries(project, rule, bad, good):
    def matches(text):
        result = solve(text, project.registry)
        return any(f.provenance.source == "arithmetic/" + rule for f in result.store.facts)

    assert matches(good)
    assert not matches(bad)


def test_completed_origin_and_causal_complement(project):
    reg = project.registry
    assert solve("Mira was born in Rome. Where was Mira born?", reg).value == "Rome"
    assert solve("Mira was born in Rome. Where is Mira born?", reg).value is None
    assert solve("Tom stayed home because it rained. Why did Tom stay home?", reg).value == "it rained"
    assert solve("Tom stayed home because it rained. Why did Mary stay home?", reg).value is None


@pytest.mark.parametrize("rule, seed", [
    ("why-did", 8400), ("where-copular-participle", 8305),
    ("how-many-unit-of-substance-entity", 8153), ("how-many-distance-common-noun", 8134),
    ("how-many-coordinated-pair-entity", 8096), ("how-many-containers-can-hold", 8077),
    ("how-long-did-it-take", 8039), ("according-to-how-many-entity", 8001),
])
def test_reviewed_questions(project, rule, seed):
    for n in (seed, 17, 29):
        case = generate_ask_scenario(project, ask_id="ask/" + rule, seed=n, scenario_mode="ask_only")
        result = solve(case.text, project.registry, retain_ask=True)
        assert result.matched_ask(project.registry)[0].id == case.target_ask
        assert not result.answer.committed and not result.deficiencies(), case.question
        bindings = case.target_bindings
        if rule == "why-did":
            assert project.registry.word_in_category(bindings["v"], "motion")
        elif rule == "where-copular-participle":
            assert bindings["be"] == "was"
        elif rule == "how-many-distance-common-noun":
            assert f" the {bindings['who']} " in case.question
        elif rule == "how-many-unit-of-substance-entity":
            assert project.registry.partitive_applies_to(bindings["item"], bindings["substance"])
        elif rule == "how-many-coordinated-pair-entity":
            assert bindings["item"] != bindings["second_item"]
            assert all(project.registry.word_in_category(bindings[k], "ownable_quantity_object")
                       for k in ("item", "second_item"))


@pytest.mark.parametrize("rule, seed", [
    ("shared-pronoun-equally-among", 7477), ("same-number-as", 7460),
    ("negated-any-holding", 7307), ("each-item-is-worth", 7239),
    ("cut-length-into-equal-pieces", 7205), ("coordinated-timed-event-counts", 7137),
    ("buy-and-sell-same-item", 7103), ("attributed-speech-claim-to-listener", 7035),
    ("distributive-container-capacity", 12), ("definite-container-capacity", 12),
    ("expletive-it-took-duration", 12), ("attributed-possession-claim", 12),
])
def test_reviewed_premises(project, rule, seed):
    for n in (seed, 17, 29):
        c = generate_candidate(project, rule_id="arithmetic/" + rule, seed=n)
        assert c.target_status == "matched" and c.clean_reading and not c.deficiencies, c.sentence
        b = c.target_bindings
        if rule == "shared-pronoun-equally-among":
            assert b["obj"] == "them" and b["prep"] in {"among", "between"}
        elif rule == "coordinated-timed-event-counts":
            assert b["time1"] != b["time2"]
            assert all(project.registry.word_in_category(b[k].lower(), "named_weekday")
                       for k in ("time1", "time2"))
        elif rule == "cut-length-into-equal-pieces":
            assert project.registry.word_in_category(b["whole"].split()[-1], "cuttable_strand")
        elif rule == "buy-and-sell-same-item":
            assert b["buy"] in {"bought", "purchased"} and b["sell"] == "sold"
        elif rule == "each-item-is-worth":
            assert b["item"] in project.registry.singular_to_plural


@pytest.mark.parametrize("rule, field", [
    ("how-many-containers-can-hold", "item"),
    ("how-many-each-container-can-hold", "item"),
    ("according-to-how-many-entity", "item"),
    ("how-long-did-it-take", "dur"),
])
def test_minimal_answer_is_derived_from_the_right_operand(project, rule, field):
    for seed in (17, 43):
        c = generate_ask_scenario(project, ask_id="ask/" + rule, seed=seed, scenario_mode="answerable")
        # Read the generated numerals, independent of the solver's answer or proof.
        expected = int(c.premises[-1]["target_bindings"][field].split()[0])
        if rule == "how-many-containers-can-hold":
            expected *= int(c.premises[0]["target_bindings"]["population"].split()[0])
        assert c.answer["value"] == expected
        for removed in c.premises:
            text = " ".join([p["sentence"] for p in c.premises if p is not removed] + [c.question])
            assert not solve(text, project.registry).answer.committed


def test_validated_search_prefers_declared_sources_before_bounding(project):
    def witness(rule, text):
        c = retest_candidate(project, rule_id="arithmetic/" + rule, sentence=text, seed=7)
        assert c.clean_reading
        return {**c.to_json(), "validated_review_id": c.id}

    ask = next(a for a in project.registry.asks if a.id == "ask/how-long-did-it-take")
    other = witness("attributed-possession-claim", "Mary said that Tom has 5 books.")
    duration = witness("expletive-it-took-duration", "It took John 3 hours to build the fence.")
    # The claim also offers an actor, a predicate and a container. They
    # cannot supply a duration, regardless of their position in the ledger.
    *_, result, text, checks = _search_validated_premise_scenario(
        project, ask, seed=8039, locked_bindings={}, max_attempts=16, max_search_attempts=1,
        reviewed_surfaces={}, premise_pool=[other, duration],
    )
    assert checks == 1 and result.value == 3 and text.startswith(duration["sentence"])
