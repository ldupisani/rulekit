"""Attribution controls for comparisons, intervals and distinct question roles."""
from dataclasses import replace

import pytest

from rulekit.kernel.engine import solve
from rulekit.kernel.patterns import match_ask


@pytest.mark.parametrize("premise,question,value,source,alternate", [
    ("Nora bought 5 more books than Ezra bought.", "How many more books did Nora buy than Ezra?",
     5, "comparison-repeated-predicate-difference", "anchored-relation"),
    ("Lena bought three times as many books as Ezra bought.",
     "How many times as many books did Lena buy as Ezra?", 3,
     "comparison-repeated-predicate-multiple", "times-as-many"),
    ("Anna owns 5 red marbles and 7 blue marbles of different shades.",
     "How many blue marbles does Anna own?", 7, "owned-color-inventory", "fold"),
    ("Rob works 8 hours.", "How long does Rob work?", 8, "scoped-account-projection-span", "fold"),
])
def test_valid_alternates_do_not_prove_unique_coverage(registry, premise, question, value, source, alternate):
    text = f"{premise} {question}"
    result = solve(text, registry)
    assert result.value == value
    reader = "arithmetic/" + source
    assert any(row.provenance.source == reader for step in result.answer.proof.steps for row in step.evidence)
    reduced = replace(registry, rules=tuple(r for r in registry.rules if r.id != reader))
    control = solve(text, reduced)
    assert control.value == value
    assert any(row.provenance.source.split("/")[-1] == alternate for row in control.store.facts)


@pytest.mark.parametrize("stem,question,ask,value,reader", [
    ("Nora bought 5 more books than Ezra", "How many more books did Nora buy than Ezra?",
     "ask/how-many-more", 5, "arithmetic/anchored-relation"),
    ("Nora collected twice as many books as Ezra", "How many times as many books did Nora collect as Ezra?",
     "ask/stated-count-factor", 2, "arithmetic/times-as-many"),
])
def test_canonical_auxiliary_reader_is_required(registry, stem, question, ask, value, reader):
    text = f"{stem} did. {question}"
    result = solve(text, registry)
    assert result.value == value and not result.answer.assumptions
    assert match_ask(result.question, registry, store=result.store)[0].id == ask
    assert any(row.provenance.source == reader and not row.provenance.assumption
               for step in result.answer.proof.steps for row in step.evidence)
    reduced = replace(registry, rules=tuple(r for r in registry.rules if r.id != reader))
    assert not solve(text, reduced).answer.committed
    for reg in (registry, reduced):
        for ending in ("can", "does", "did not"):
            assert not solve(f"{stem} {ending}. {question}", reg).answer.committed


@pytest.mark.parametrize("ending", ["buys", "sold", "does", "can", "did not"])
@pytest.mark.parametrize("comparison,question", [
    ("5 more books than", "How many more books did Nora buy than Ezra?"),
    ("twice as many books as", "How many times as many books did Nora buy as Ezra?"),
])
def test_no_inheritance_across_a_different_predication(registry, comparison, question, ending):
    text = f"Nora bought {comparison} Ezra {ending}. {question}"
    assert not solve(text, registry).answer.committed


@pytest.mark.parametrize("subject,amount,source", [
    ("one team", 4, "one-contrasted-cohort-membership"),
    ("the other team", 6, "counterpart-cohort-membership"),
])
def test_contrasted_groups_use_the_corresponding_clause(registry, subject, amount, source):
    result = solve("One team has 4 players and the other team has 6 players. "
                   f"How many players does {subject} have?", registry)
    assert result.value == amount
    assert result.answer.proof.steps[0].evidence[0].provenance.source == "arithmetic/" + source


@pytest.mark.parametrize("agent,amount,source", [
    ("one filter", 25, "first-removal-share"),
    ("another filter", 30, "additional-removal-share"),
])
def test_contrasted_removals_keep_the_original_population(registry, agent, amount, source):
    result = solve("One filter removes 25% of the particles, and another filter removes 30% of the particles. "
                   f"What percentage of the particles does {agent} remove?", registry)
    assert result.value == amount
    assert result.answer.proof.steps[0].evidence[0].provenance.source == "arithmetic/" + source


@pytest.mark.parametrize("factor,source", [
    ("twice", "owned-scaled-area-difference-in-squared-units"),
    ("3 times", "owned-scaled-area-difference"),
])
def test_scaled_area_keeps_both_owners_and_the_scale(registry, factor, source):
    premise = "Nora's garden is 30 square meters bigger than twice Iris's garden. "
    question = "How many square meters larger is Nora's garden than twice Iris's garden?"
    premise = premise.replace("twice", factor)
    question = question.replace("twice", factor)
    result = solve(premise + question, registry)
    assert result.value == 30
    assert (result.answer.proof.steps[0].evidence[0].provenance.source
            == "arithmetic/" + source)
    for old, new in [("Nora", "Iris"), ("Iris", "Mira"), (factor, "4 times"), ("meters", "feet")]:
        assert not solve(premise + question.replace(old, new), registry).answer.committed


@pytest.mark.parametrize("premise,question,expected", [
    ("Nora has 4 cars in her box. She has 2 more soldiers than cars.",
     "How many toys does Nora have in her box?", 10),
    ("Nora has 4 cars in her box. She has 2 more soldiers than cars.",
     "How many toys does Nora have in her garden?", None),
    ("Mira has 8 red marbles in her garden. Mira has 3 more blue marbles than red marbles.",
     "How many marbles does Mira have in all in her garden?", 19),
    ("Mira has 8 red marbles in her garden. Mira has 3 more blue marbles than red marbles. "
     "Mira has 6 green marbles.", "How many marbles does Mira have in her garden?", None),
    ("Mira brought 8 cards to share at the park. Bira brought 3 more cards than Mira.",
     "How many cards altogether did Mira and Bira bring to share at the park?", 19),
    ("Mira brought 8 cards to share at the park. Bira brought 3 more cards than Mira.",
     "How many cards altogether did Mira and Bira bring to share at the workshop?", None),
    ("Mira brought 8 cards to share at the park. Bira brought 3 more cards than Mira.",
     "How many cards altogether did Mira and Bira bring at the park?", None),
    ("Nora has 8 red marbles in her garden. Nora has 4 blue marbles at the workshop.",
     "How many marbles does Nora have in her garden?", None),
    ("Nora bought 12 white marbles and twice as many red marbles as blue marbles. Nora bought 7 blue marbles.",
     "How many marbles did Nora buy altogether?", 33),
    ("For each kilogram of wood Mira produces 3 liters.",
     "How many liters does Mira produce for each kilogram of wood?", 3),
    ("In all, Tova had cleaned 8 rooms by the end of last month.",
     "How many rooms had Tova cleaned by the end of last month?", 8),
    ("Nora inspected for 10 minutes during the previous week. Nora inspected for 8 minutes during the previous month.",
     "How many minutes did Nora inspect during the previous week?", 10),
    ("Nora wrote for 10 minutes, took a break, and wrote 3 minutes longer.",
     "How many minutes did Nora write before the break?", 10),
    ("Mira can bike at 12 mph. Nora can bike at 8 mph.", "How fast can Mira bike?", 12),
    ("Mira can bike at 12 mph. Mira can bike at 8 mph.", "How fast can Mira bike?", None),
])
def test_stated_scope_and_independent_analogues(registry, premise, question, expected):
    result = solve(f"{premise} {question}", registry)
    assert result.answer.committed == (expected is not None), result.answer
    assert result.value == expected, result.answer


def test_calibration_restriction_survives_missing_evidence(registry):
    result = solve("Mira produces 3 liters. How many liters does Mira produce for each kilogram of wood?", registry)
    assert not result.answer.committed
    chosen = match_ask(result.question, registry, store=result.store)
    assert chosen[0].id == "ask/stated-calibrated-output"


@pytest.mark.parametrize("group", ["students", "of her students"])
def test_people_are_explicit_and_item_counts_are_assumptions(registry, group):
    premise = (f"Mira sold stickers to 32 {group} in March, and then she sold "
               "one fourth as many stickers in April. ")
    people = "How many students did Mira sell stickers to in March?"
    stated = solve(premise + people, registry)
    assert stated.value == 32 and not stated.answer.assumptions
    assert stated.answer.proof.steps[0].evidence[0].provenance.attribution.recipient_count == 32
    for period, value in [(" in March", 32), (" in April", 8), ("", 40)]:
        items = solve(premise + f"How many stickers did Mira sell{period}?", registry)
        assert items.value == value
        assert [(a.id, a.sentences) for a in items.answer.assumptions] == [("one-item-per-recipient", (0,))]
    fractional = premise.replace("32", "31")
    assert solve(fractional + people, registry).value == 31
    assert not solve(fractional + "How many stickers did Mira sell?", registry).answer.committed
    # The later amount would be integral, but its antecedent is impossible.
    invalid = premise.replace("32", "4.5").replace("one fourth", "two thirds")
    assert not solve(invalid + people, registry).answer.committed
    assert not solve(invalid + "How many stickers did Mira sell in April?", registry).answer.committed


def test_scheduled_routes_remain_local_to_the_stated_interval(registry):
    from rulekit.server.field import field_evidence

    city = "During 3 days, there were 6 bike trips through the city. "
    park = "During 3 days, there were 10 bike trips through the park. "
    question = "How many bike trips were there through the city during 3 days?"
    selected = solve(city + park + question, registry)
    assert selected.answer.value == 6
    routes = [r for r in field_evidence(selected, registry)["loci"] if r["role"] == "scheduled-route"]
    assert [(r["relation"], r["object"]) for r in routes] == [("through", "city"), ("through", "park")]
    assert solve(city + park + question.replace("city", "park"), registry).answer.value == 10
    assert solve(city + park + question.replace(" through the city", ""), registry).answer.kind == "decline"
    assert solve(park + question, registry).answer.kind == "decline"
    assert solve(city + question.replace("3 days", "1 day"), registry).answer.kind == "decline"
    assert solve(city + city.replace("6", "7") + question, registry).answer.kind == "decline"


@pytest.mark.parametrize("activity,source", [
    ("wants to determine", "population-rate-inquiry"),
    ("is calculating", "population-rate-assessment-progressive"),
    ("calculates", "population-rate-assessment-finite"),
])
@pytest.mark.parametrize("amount", ["allowance", "daily salary"])
def test_population_statistic_uses_explicit_aggregate(registry, activity, source, amount):
    result = solve(f"A teacher {activity} the average {amount} of farm workers.", registry)
    assert [r.provenance.source for r in result.store.facts] == ["arithmetic/" + source]
