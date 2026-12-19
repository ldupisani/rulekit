"""Invented affine, indexed and monetary compositions with explicit scope boundaries."""

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.affine_graph import AffineGraph, AffineError
from rulekit.kernel.engine import solve
from rulekit.kernel.evaluate import ArithmeticLog
from rulekit.kernel.model import BatchEvidence
from rulekit.kernel.patterns import run_rules


@pytest.fixture(scope="module")
def reg():
    return load_project(Path("projects/curated")).registry


def number(reg, text, value):
    result = solve(text, reg)
    assert result.answer.committed, result.answer
    assert result.value == pytest.approx(value)
    assert not result.deficiencies()
    return result


def test_affine_graph_keeps_free_origins_symbolic():
    graph = AffineGraph([], [("a", "b", 1, 3), ("b", "c", 1, 5)], ArithmeticLog())
    assert graph.linear([("a", 1), ("c", -1)]) == 8
    with pytest.raises(AffineError, match="unknown amount"):
        graph.value("a")


def test_affine_graph_solves_inverse_edges_and_rejects_inconsistent_cycles():
    graph = AffineGraph([("a", 17)], [("a", "b", 2, 1)], ArithmeticLog())
    assert graph.value("b") == 8
    with pytest.raises(AffineError):
        AffineGraph([("a", 17), ("b", 9)], [("a", "b", 2, 1)], ArithmeticLog())
    with pytest.raises(AffineError):
        AffineGraph([], [("a", "b", 1, 1), ("b", "a", 1, 1)], ArithmeticLog())


def test_disconnected_comparisons_cannot_supply_a_difference():
    graph = AffineGraph([], [("a", "b", 1, 3), ("c", "d", 1, 3)], ArithmeticLog())
    with pytest.raises(AffineError):
        graph.linear([("a", 1), ("c", -1)])


@pytest.mark.parametrize("activity", ["working", "teaching"])
@pytest.mark.parametrize("direction,value", [("less", 21), ("more", 27)])
def test_relative_activity_experience(reg, activity, direction, value):
    number(
        reg,
        f"Nora spends 12 years {activity}. Her partner has been {activity} for 3 years {direction}. "
        "What is their combined time?",
        value,
    )


@pytest.mark.parametrize("comparison", ["taught", "was a teacher"])
@pytest.mark.parametrize("ask", [
    "How long is their total experience?",
    "What is their total teaching experience?",
    "How many months of teaching experience do they have combined?",
])
def test_teaching_experience_reuses_verbal_and_occupational_evidence(reg, comparison, ask):
    number(reg, f"Nora spent 14 months teaching. Her partner {comparison} for 4 months less. {ask}", 24)


@pytest.mark.parametrize("premises,ask,expected", [
    ("Nora was a baker for 3 years. Iris baked for 6 months less than Nora.",
     "How many months of baking experience do they have in total?", 66),
    ("Nora painted for 12 months. Her partner was a painter for 3 more months.",
     "How many months of painting experience do they have together?", 27),
    ("Nora taught for 8 years. Iris taught for 3 fewer years than Nora.",
     "What is their combined teaching experience?", 13),
    ("Nora studied for 9 hours. Her partner has been studying for 2 fewer hours.",
     "How much experience do they have altogether?", 16),
    ("Nora studied for 45 minutes. Her partner studied for 15 minutes longer.",
     "How many hours of experience do they have combined?", 1.75),
    ("Nora was a carpenter for 6 years. Iris was a carpenter for 2 years shorter than Nora.",
     "How much experience do they have together?", 10),
    ("Nora baked for 8 months. Iris was a baker for 2 years.",
     "How many months of baking experience do they have combined?", 32),
    ("Nora spent 6 years working. Her partner worked for 6 years less.",
     "What is their combined time?", 6),
])
def test_combined_experience_compares_people_activities_and_requested_units(reg, premises, ask, expected):
    number(reg, f"{premises} {ask}", expected)


@pytest.mark.parametrize("comparison,ask", [
    ("Her partner was a painter for 2 months less.", "What is their combined time?"),
    ("Her partner baked for 2 months less.", "What is their combined teaching experience?"),
    ("Her partner baked for 2 months less.", "How many months of painting experience do they have together?"),
    ("Her partner baked for 2 months less.", "How many months of red baking experience do they have together?"),
    ("Iris baked for 2 months less than Theo.", "What is their combined time?"),
    ("Iris baked for 2 months less.", "What is their combined time?"),
    ("Nora baked for 3 months.", "How much baking experience do they have together?"),
    ("Her partner baked for 2 months less.", "How much experience does she have?"),
    ("Her partner baked for 2 months less.", "How many days of baking experience do they have combined?"),
    ("Her partner baked for 2 months less. Iris baked for 2 months.", "How long is their total experience?"),
])
def test_combined_experience_requires_matching_scope_and_an_identified_pair(reg, comparison, ask):
    assert not solve(f"Nora baked for 10 months. {comparison} {ask}", reg).answer.committed


def test_relative_activity_cannot_borrow_an_unrelated_activity(reg):
    assert not solve(
        "Nora spends 12 years teaching. Her partner has been working for 3 years less. "
        "What is their combined time?",
        reg,
    ).answer.committed
    assert not solve(
        "Nora spends 2 years teaching. Her partner has been teaching for 3 years less. "
        "What is their combined time?",
        reg,
    ).answer.committed


@pytest.mark.parametrize(
    "text,value",
    [
        (
            "Nora is 3 months older than Iris. Iris is 4 months older than Theo. "
            "How much older in months is Nora than Theo?",
            7,
        ),
        (
            "Nora is 3 years older than Iris. Iris is 4 months older than Theo. "
            "How much older in months is Nora than Theo?",
            40,
        ),
        (
            "Nora is 3 months older than Iris. Iris is 4 months older than Theo. "
            "How much younger in months is Theo than Nora?",
            7,
        ),
    ],
)
def test_unanchored_age_differences(reg, text, value):
    number(reg, text, value)


@pytest.mark.parametrize(
    "text",
    [
        "Nora is 3 months older than Iris. Theo is 4 months older than Ava. How much older in months is Nora than Theo?",
        "Nora is 3 months older than Iris. Iris is 3 months older than Nora. How much older in months is Nora than Iris?",
        "Nora is 3 months older than Iris. How old is Nora?",
    ],
)
def test_age_difference_requires_connected_consistent_evidence(reg, text):
    assert not solve(text, reg).answer.committed


AGE_REPORT = (
    "Three friends are comparing their ages based on their heights. "
    "They verified that Nora is 4 years older than Iris while Iris is 3 years older than Tess. "
    "How much older in years is Nora than Tess?"
)


@pytest.mark.parametrize("report", ["realized", "found", "verify", "verified", "confirmed", "noticed", "learned"])
def test_reported_age_chain_preserves_direction(reg, report):
    text = AGE_REPORT.replace("verified", report)
    number(reg, text, 7)
    number(reg, text.replace("3 years older", "3 years younger"), 1)


@pytest.mark.parametrize("old,new", [
    ("verified", "verifies"),
    ("verified", "guessed"),
    ("verified", "did not verify"),
    ("verified", "might verify"),
    ("Nora is", "Nora are"),
    ("Iris is", "Iris are"),
    ("while Iris", "while Mira"),
    ("Three friends", "Four friends"),
])
def test_reported_age_chain_requires_agreement_and_connected_facts(reg, old, new):
    assert not solve(AGE_REPORT.replace(old, new), reg).answer.committed


def indexed():
    return (
        "The contest was split into two rounds. "
        "Nora skipped 2 fewer times than Iris in the first round. "
        "Nora skipped 4 more times than Iris in the last round. "
        "If Iris skipped 10 times in each round, what is the average number of skips per round completed by Nora?"
    )


@pytest.mark.parametrize("intro", [
    "",
    "Nora and Iris had a skipping contest. ",
    "Iris and Nora had a contest at the park. ",
])
def test_scoped_round_comparisons_and_frequency(reg, intro):
    number(reg, intro + indexed(), 11)


@pytest.mark.parametrize("marker", ["in", "during", "for", "over", "throughout"])
def test_indexed_comparison_does_not_also_assert_an_unscoped_difference(reg, marker):
    text = indexed().replace("in the", f"{marker} the")
    result = number(reg, text, 11)
    comparisons = [r for r in result.store.by_kind(BatchEvidence) if r.kind == "indexed-relation"]
    assert {(r.marker, r.attribute) for r in comparisons} == {("round", "first"), ("round", "last")}
    for reading in result.premises[1:3]:
        matches = {hit.match.rule.id for hit in run_rules(reading, reg, "read")}
        assert "arithmetic/indexed-additive-performance-comparison" in matches
        assert "arithmetic/anchored-relation" not in matches
    assert not solve(text.replace("last round", "first round"), reg).answer.committed


@pytest.mark.parametrize("marker", ["before", "after"])
def test_adjacent_times_do_not_establish_performance_within_a_round(reg, marker):
    assert not solve(indexed().replace("in the", f"{marker} the"), reg).answer.committed


@pytest.mark.parametrize("scope", [
    "over the first round", "after the last session", "before the first round",
    "during the session", "in March", "on Monday", "at the park", "in the library",
])
def test_unscoped_comparison_cannot_drop_a_trailing_time_or_place(reg, scope):
    text = "Nora sold 6 books. Mira sold 4 more books than Nora. How many books did Mira sell?"
    number(reg, text, 10)
    scoped = solve(text.replace("than Nora.", f"than Nora {scope}."), reg)
    assert not scoped.answer.committed
    assert "arithmetic/anchored-relation" not in {
        hit.match.rule.id for hit in run_rules(scoped.premises[1], reg, "read")
    }


def test_frequency_baseline_during_every_round(reg):
    text = indexed().replace("10 times in each round", "10 times during every round")
    number(reg, text, 11)
    assert not solve(text.replace("during every round", "over both rounds"), reg).answer.committed


@pytest.mark.parametrize("partition,fraction,baseline", [
    ("The contest had two rounds.", "half as many laps", "in each round"),
    ("The contest consisted of two rounds.", "half the number of laps", "in each round"),
    ("The contest lasts two rounds.", "half the quantity of laps", "during each round"),
    ("The contest lasted for two rounds.", "half as many laps", "in every round"),
    ("There were two rounds in the contest.", "half the amount of laps", "during every round"),
])
def test_equivalent_period_counts_and_fractional_comparisons(reg, partition, fraction, baseline):
    text = (f"Iris and Nora had a swimming contest. {partition} "
            "Iris completed 2 more laps than Nora in the first round. "
            f"Nora completed {fraction} as Iris during the last round. "
            f"If Iris completed 12 laps {baseline}, how many laps did Nora average per round?")
    number(reg, text, 8)


def session_performances():
    return ("The test consists of two sessions. Nora completed 3 fewer situps than Iris in the first session. "
            "Nora completed one third as many situps as Iris in the last session. "
            "If Iris completed 15 situps during each session, how many situps did Nora average per session?")


def test_compared_counts_in_test_sessions(reg):
    number(reg, session_performances(), 8.5)


def test_counted_periods_define_the_range_once(reg):
    result = number(reg, session_performances().replace("consists of", "has"), 8.5)
    opening = [f for f in result.facts() if f.provenance.sentence == 0]
    assert [f.provenance.source for f in opening] == ["arithmetic/indexed-activity-has-periods"]


@pytest.mark.parametrize("phrase,replacement", [
    ("consists of two sessions", "has three sessions"),
    ("consists of", "has at most"),
    ("consists of", "may have"),
    ("consists of", "have"),
    ("The test consists of", "The session has"),
    ("consists of two sessions", "consists of three sessions"),
    ("consists of two sessions", "lasted for two hours"),
    ("consists of two sessions", "lasted until the second session"),
    ("The test consists of two sessions", "There was two sessions in the test"),
    ("The test consists of two sessions", "There were at least two sessions in the test"),
    ("The test consists of two sessions", "The test consisted for two sessions"),
    ("in the last session", "in the first session"),
    ("as many situps", "as many laps"),
    ("as many situps", "as many situp"),
    ("as Iris in the last", "as Theo in the last"),
    ("during each session", "after each session"),
    ("during each session", "during the sessions"),
    ("15 situps", "14 situps"),
])
def test_indexed_paraphrases_still_require_exact_comparable_counts(reg, phrase, replacement):
    text = session_performances()
    assert phrase in text
    assert not solve(text.replace(phrase, replacement), reg).answer.committed


@pytest.mark.parametrize("intro", [
    "Nora and Theo had a skipping contest.",
    "Nora and Iris had a test.",
    "Nora and Iris had no skipping contest.",
    "Nora and Iris had a contest at.",
])
def test_indexed_participant_intro_requires_a_matching_asserted_event(reg, intro):
    assert not solve(f"{intro} {indexed()}", reg).answer.committed


@pytest.mark.parametrize(
    "old,new",
    [
        ("two rounds", "three rounds"),
        ("last round", "first round"),
        ("2 fewer", "20 fewer"),
        ("Iris in the last", "Ava in the last"),
        ("in each round", "in the first round"),
    ],
)
def test_indexed_comparison_boundaries(reg, old, new):
    assert not solve(indexed().replace(old, new), reg).answer.committed


def extra():
    return (
        "Nora purchased 20 boxes of books. "
        "Nora bought 2 additional boxes for every 3 boxes Iris bought. "
        "If Iris purchased 30 boxes of books, how many boxes of books did Nora bring home?"
    )


def test_additional_ratio_preserves_initial_purchase(reg):
    number(reg, extra(), 40)


@pytest.mark.parametrize("initial", [
    "Nora bought 8 boxes of books at the store before meeting her friend Iris, who was also buying books.",
    "Nora bought 8 boxes of books at the store before meeting Iris. Iris also purchased books.",
    "Nora bought 8 boxes of books at the store. She met her friend Iris, who was buying books.",
    "Nora bought 8 boxes of books at the store. Nora met Iris. Iris was also buying books.",
])
def test_purchase_encounter_and_second_buyers_product_compose(reg, initial):
    from rulekit.kernel.model import Before, Predication, Quantity, VerbalRelation

    result = number(reg, initial + " Nora bought 2 extra boxes for every 3 boxes Iris bought. "
                    "Iris purchased 12 boxes. How many boxes of books did Nora bring home from the store?", 16)
    opening, = [q for q in result.store.by_kind(Quantity) if q.entity == "nora"]
    assert (opening.provenance.source, opening.value, opening.content_ref.head) == ("fold", 8, "book")
    site, = [p for p in result.store.by_kind(VerbalRelation) if p.role == "spatial-location"]
    predicate = next(u for u in result.premises[0].units if u.span[0] == opening.event_position[1])
    assert (site.obj, site.event) == ("store", f"s0:u{predicate.uid}")
    meeting, target = sorted(result.store.by_kind(Predication), key=lambda f: f.subject, reverse=True)
    assert (meeting.subject, meeting.verb, meeting.dobj) == ("nora", "meet", "iris")
    assert (target.subject, target.dobj, target.dobj_unquantified) == ("iris", "book", True)
    assert [assumption.id for assumption in result.answer.assumptions] == ["additional-containers-same-content"]
    order = result.store.by_kind(Before)
    if "before" in initial:
        reading = result.premises[0]
        bought, met = [next(u for u in reading.units if u.span[0] == fact.event_position[1])
                       for fact in (opening, meeting)]
        assert [(edge.earlier, edge.later) for edge in order] == [(f"s0:u{bought.uid}", f"s0:u{met.uid}")]
        attachment, = [r.match for r in result.document.rule_results[0] if meeting in r.facts]
        assert met.uid in attachment.consumed
        assert bought.uid not in attachment.consumed
        assert attachment.slots["actor"].uid not in attachment.consumed
    else:
        assert not order


@pytest.mark.parametrize("host", ["Nora painted 4 hats", "Nora shelved 8 books"])
def test_encounter_attaches_to_other_activities_without_consuming_their_counts(reg, host):
    from rulekit.kernel.model import Before, Predication, Quantity

    result = solve(host + " before meeting Iris, who was buying pens. How many boxes of pens did Nora buy?", reg)
    count, = result.store.by_kind(Quantity)
    assert count.entity == "nora" and count.provenance.source == "fold"
    assert [(p.subject, p.dobj) for p in result.store.by_kind(Predication) if p.verb == "meet"] == [("nora", "iris")]
    assert len(result.store.by_kind(Before)) == 1
    assert not result.answer.committed


def test_other_buyers_product_is_independent_of_the_opening(reg):
    initial = "Nora bought 8 boxes of books before meeting Iris, who was also buying hats. "
    number(reg, initial + "How many boxes of books did Nora purchase?", 8)
    assert not solve(initial + "How many boxes of hats did Iris buy?", reg).answer.committed
    assert not solve(initial + "Nora bought 2 additional boxes for every 3 boxes Iris bought. "
                     "Iris bought 12 boxes. How many boxes of books did Nora buy?", reg).answer.committed


@pytest.mark.parametrize("opening", [
    "Nora purchased 8 bags of flour before meeting Iris, who was also buying flour.",
    "Nora purchased 8 bags of flour. Iris was buying flour.",
])
def test_a_product_in_a_shopping_collection_retains_its_identity(reg, opening):
    number(reg, opening + " Nora bought 2 extra bags for every 3 bags Iris bought. Iris bought 12 bags. "
           "How many bags of flour did Nora buy?", 16)


@pytest.mark.parametrize("tail", ["before.", "before meeting her friend.", "before meeting Iris or Beth.",
                                 "before meeting Iris and Beth, who was buying hats."])
def test_incomplete_or_ambiguous_attachment_preserves_opening_only(reg, tail):
    from rulekit.kernel.model import Before, Predication, Quantity

    result = solve(f"Nora bought 8 boxes of books {tail} How many boxes of books did Nora buy?", reg)
    count, = result.store.by_kind(Quantity)
    assert (count.entity, count.value, count.content_ref.head) == ("nora", 8, "book")
    assert not result.store.by_kind(Before)
    assert not any(p.verb == "meet" or p.dobj_unquantified for p in result.store.by_kind(Predication))
    assert not result.answer.committed


@pytest.mark.parametrize("sentence", [
    "Nora and Iris bought 8 boxes of books before meeting Theo.",
    "Nora did not buy 8 boxes of books before meeting Iris.",
    "Nora met Iris. She met Beth.",
])
def test_unresolved_controllers_do_not_create_an_order(reg, sentence):
    from rulekit.kernel.model import Before, Predication

    result = solve(sentence + " How many boxes of books did Nora buy?", reg)
    assert not result.store.by_kind(Before)
    assert not any(p.subject in {"book", "box"} or p.dobj == "beth"
                   for p in result.store.by_kind(Predication))
    assert not result.answer.committed


def test_incompatible_site_cannot_close_the_purchase(reg):
    text = ("Nora bought 8 boxes of books at the store before meeting Iris. "
            "Nora bought 2 extra boxes for every 3 boxes Iris bought. Iris bought 12 boxes. "
            "How many boxes of books did Nora bring home from the library?")
    assert not solve(text, reg).answer.committed


@pytest.mark.parametrize(
    "old,new",
    [
        ("3 boxes Iris", "0 boxes Iris"),
        ("30 boxes of books", "30 boxes of hats"),
        ("additional boxes", "boxes"),
        ("30 boxes of books", "2 boxes of books"),
    ],
)
def test_incremental_purchase_boundaries(reg, old, new):
    assert not solve(extra().replace(old, new), reg).answer.committed


@pytest.mark.parametrize("premises,ask,expected,implicit_product", [
    ("Nora bought 8 boxes of books before meeting her friend Iris, who was also buying books. "
     "Nora bought 2 extra boxes for every 3 boxes Iris bought. If Iris bought 12 boxes,",
     "how many boxes of books did Nora purchase?", 16, True),
    ("Nora bought 8 boxes of books. Iris also bought books. "
     "Nora bought 2 additional boxes for every 3 boxes Iris purchased. If Iris purchased 12 boxes,",
     "how many boxes of books did Nora buy?", 16, True),
    ("Iris purchased 12 bags of rice. Nora purchased 6 bags of rice. "
     "Nora later bought 3 additional bags for every 2 bags Iris bought.",
     "How many bags of rice did Nora buy altogether?", 24, True),
    ("Nora bought 8 boxes of books. Iris purchased 12 boxes. "
     "Nora then bought 2 additional boxes of books for every 3 boxes Iris bought.",
     "How many boxes of books did Nora purchase in total?", 16, False),
    ("Nora bought 8 boxes of books. Iris purchased 12 boxes of hats. "
     "Nora bought 2 additional boxes of books for every 3 boxes of hats Iris bought.",
     "How many boxes of books did Nora buy?", 16, False),
    ("Nora bought 8 boxes of books. Iris bought 12 boxes of hats. "
     "Nora bought 2 additional boxes of books for every 3 boxes of hats Iris bought.",
     "How many additional boxes of books did Nora purchase?", 8, False),
    ("Nora bought 6 bags of rice. Iris bought 10 bags. "
     "Nora bought 3 additional bags for every 2 bags Iris bought.",
     "How many extra bags of rice did Nora buy in total?", 15, True),
    ("Nora purchased 5 bags of rice. Nora bought 7 bags of rice. Iris bought 9 bags of rice.",
     "How many bags of rice did Nora purchase in total?", 12, False),
    ("Nora bought 4 boxes of books. Nora bought 6 boxes of hats.",
     "How many boxes of books did Nora buy?", 4, False),
])
def test_purchased_container_totals_track_actor_container_and_contents(reg, premises, ask, expected, implicit_product):
    result = number(reg, f"{premises} {ask}", expected)
    assert [a.id for a in result.answer.assumptions] == (
        ["additional-containers-same-content"] if implicit_product else []
    )


@pytest.mark.parametrize("opening,standard,ratio,ask", [
    ("Nora bought 8 boxes of books.", "Iris bought 12 boxes of hats.",
     "2 additional boxes for every 3 boxes of hats", "How many boxes of books did Nora buy?"),
    ("Nora bought 8 boxes of books.", "Iris bought 12 boxes of hats.",
     "2 additional boxes of books for every 3 boxes of books", "How many boxes of books did Nora buy?"),
    ("Nora bought 8 boxes of books.", "Iris bought 12 bags of books.",
     "2 additional boxes for every 3 boxes", "How many boxes of books did Nora buy?"),
    ("Nora bought 8 boxes of books.", "Iris bought 12 boxes.",
     "2 additional boxes of hats for every 3 boxes", "How many boxes of books did Nora buy?"),
    ("Nora bought 8 boxes of books.", "Iris bought 12 boxes. Iris also bought books.",
     "2 additional boxes for every 3 boxes", "How many boxes of books did Nora buy?"),
    ("Nora bought 8 boxes of books.", "Iris also bought hats. Iris bought 12 boxes.",
     "2 additional boxes for every 3 boxes", "How many boxes of books did Nora buy?"),
    ("", "Iris bought 12 boxes.",
     "2 additional boxes of books for every 3 boxes", "How many boxes of books did Nora buy?"),
    ("Nora bought 8 boxes of books.", "Iris bought 12 boxes.",
     "2 additional boxes for every 3 boxes", "How many boxes of books did Theo buy?"),
    ("Nora bought 8 boxes of books.", "Iris bought 12 boxes.",
     "2 additional boxes for every 3 boxes", "How many boxes of books did Nora bring home from the store?"),
])
def test_ambiguous_additional_purchases(reg, opening, standard, ratio, ask):
    text = f"{opening} {standard} Nora bought {ratio} Iris bought. {ask}".strip()
    assert not solve(text, reg).answer.committed


@pytest.mark.parametrize("text", [
    "Iris bought 8 bags of rice. Iris bought 3 bags. How many bags of rice did Iris buy?",
    "Iris bought 8 bags of rice. How many additional bags of rice did Iris buy?",
])
def test_purchase_total_requires_the_requested_contents_and_scope(reg, text):
    assert not solve(text, reg).answer.committed


def pool():
    return (
        "Nora has 20 red books and 30 blue books. "
        "Her friend Iris has one-half times as many red books as she has and twice the number of blue books. "
        "If they combine all the books together and share them equally between themselves, "
        "calculate the number of books each gets."
    )


def test_qualified_stock_pool(reg):
    number(reg, pool(), 60)


@pytest.mark.parametrize("rule, verb", [
    ("pooled-stock-shared-within-group", "split"),
    ("equal-sharing-of-combined-stock", "divide"),
    ("equal-sharing-of-all-stock", "divided"),
])
def test_qualified_pool_generation_preserves_explicit_division(rule, verb):
    from rulekit.generation import generate_candidate

    result = generate_candidate(load_project("projects/curated"), rule_id=f"arithmetic/{rule}",
                                locked_bindings={"share": verb}, seed=44, generation_mode="strict")
    assert result.target_status == "matched" and result.clean_reading
    assert not result.deficiencies


@pytest.mark.parametrize(
    "old,new",
    [
        ("one-half times", "1/2 times"),
        ("Her friend Iris", "Her classmate Iris"),
        ("share them equally", "split them equally"),
        ("share them equally", "divide them evenly"),
        ("combine all the books together and share", "combined all the books together and divided"),
        ("combine all the books together and share", "combined all the books together and split"),
    ],
)
def test_qualified_pool_paraphrases(reg, old, new):
    number(reg, pool().replace(old, new), 60)


def test_explicit_standard_and_multiplier_pool(reg):
    number(
        reg,
        pool().replace("Her friend Iris", "Iris").replace("as she has", "as Nora has"),
        60,
    )
    number(reg, pool().replace("one-half times", "twice"), 75)


def test_possessive_comparison_standard_requires_compatible_reference_forms(reg):
    assert not solve(pool().replace("as she has", "as he has"), reg).answer.committed


@pytest.mark.parametrize(
    "old,new",
    [
        ("blue books as", "green books as"),
        ("twice the number of blue", "twice the number of red"),
        ("30 blue books", "31 blue books"),
        ("books each gets", "hats each gets"),
        ("share them equally", "share them"),
        ("share them equally", "divide them"),
        ("share them equally", "split them unevenly"),
        ("share them equally", "divides them evenly"),
        ("share them equally", "divided them evenly"),
        ("combine all the books together and share", "combined all the books together and divide"),
        ("share them equally between themselves", "divide them evenly between their friends"),
    ],
)
def test_qualified_pool_scope_boundaries(reg, old, new):
    text = pool().replace(old, new)
    if text == pool():
        # The first comparison's item must still have an observed base.
        text = text.replace("as many red books", "as many green books")
    assert not solve(text, reg).answer.committed


def tariff():
    return (
        "Nora earns $300 if she works for 30 hours a week and gets an extra $18 for every hour of overtime. "
        "If she worked 40 hours last week, calculate her total income."
    )


@pytest.mark.parametrize("hours,value", [(30, 300), (40, 480), (45, 570)])
def test_fixed_block_and_excess_compensation(reg, hours, value):
    number(reg, tariff().replace("40 hours last", f"{hours} hours last"), value)


def test_contractor_block_quote_uses_the_same_tariff(reg):
    number(reg, tariff().replace("earns", "charges"), 480)


@pytest.mark.parametrize(
    "old,new",
    [
        ("40 hours last", "29 hours last"),
        ("30 hours a week", "30 hours a day"),
        ("$18", "£18"),
        ("she worked", "Iris worked"),
    ],
)
def test_fixed_block_boundaries(reg, old, new):
    assert not solve(tariff().replace(old, new), reg).answer.committed


@pytest.mark.parametrize("premium", [
    "receives $18",
    "gets $18 extra",
    "gets another $18",
    "a bonus of $18",
    "an incentive payment of $18",
    "receives a bonus of $18",
])
@pytest.mark.parametrize("block", [
    "if she works for 30 hours a week and",
    "for 30 hours of work per week, and",
])
def test_fixed_block_premium_phrasings(reg, block, premium):
    text = (f"Nora earns $300 {block} {premium} for every hour of overtime work. "
            "If she worked 40 hours during the last week, calculate her total income.")
    number(reg, text, 480)


@pytest.mark.parametrize("receipt", [
    "She gets an additional £18",
    "Nora receives £18 extra",
    "She earns an incentive payment of £18",
])
def test_separately_stated_contractor_premium(reg, receipt):
    from rulekit.kernel.model import EarningRate, RateThreshold

    text = (f"Nora charges £300 for 30 hours of work per month. {receipt} for every hour of overtime. "
            "If she worked 35 hours last month, calculate her total income.")
    result = number(reg, text, 390)
    rate, = result.store.by_kind(EarningRate)
    block, = result.store.by_kind(RateThreshold)
    assert rate.entity_ref.head == block.entity == "nora"
    assert rate.basis == "excess" and rate.source == "overtime"
    assert rate.provenance.sentence != block.provenance.sentence


def test_overtime_unit_conversion_applies_only_to_excess(reg):
    text = tariff().replace("and gets an extra $18 for every hour",
                            ". Nora receives $1 for every minute")
    number(reg, text, 900)


def test_doubled_determiner_reports_the_correction(reg):
    text = tariff().replace("an extra $18", "an another $18")
    result = solve(text, reg)
    assert not result.answer.committed
    assert "Remove 'an' before 'another'" in result.answer.reason
    assert result.deficiencies() == [result.answer.reason]
    number(reg, text.replace("an another", "another"), 480)


@pytest.mark.parametrize("quote", [
    "Iris receives $18 for every hour of overtime.",
    "She receives an extra $18.",
    "She receives $18 for every hour of work.",
    "She receives $18 for every hour of overtime. She receives $12 for every hour of overtime.",
])
def test_separate_premium_requires_one_compatible_tier_quote(reg, quote):
    text = (f"Nora earns $300 if she works for 30 hours a week. {quote} "
            "If Nora worked 40 hours last week, calculate her total income.")
    assert not solve(text, reg).answer.committed


def purchase():
    return (
        "Nora goes to the store to buy a soda. The soda costs $.50 an ounce. "
        "She brought $5 with her and left with $1. How many ounces of soda did she buy?"
    )


@pytest.mark.parametrize("old,new", [("$.50", "$0.50"), ("$.50", "$.50"), ("$", "£")])
def test_inverse_measured_purchase(reg, old, new):
    number(reg, purchase().replace(old, new), 8)


@pytest.mark.parametrize(
    "old,new",
    [
        ("$1.", "$6."),
        ("$.50", "$0"),
        ("ounces of soda", "feet of soda"),
        ("$1.", "£1."),
        ("left with", "gave Iris"),
        ("left with", "leaves with"),
    ],
)
def test_measured_purchase_boundaries(reg, old, new):
    assert not solve(purchase().replace(old, new), reg).answer.committed


def valuation():
    return (
        "Nora's box weighs 100 pounds. It increased its weight to 2 times its starting weight. "
        "She is able to sell the box for $4 per pound. How much more is it worth?"
    )


def test_measurement_based_asset_value(reg):
    number(reg, valuation(), 400)


def test_living_asset_uses_the_same_measurement_valuation(reg):
    number(reg, valuation().replace("box", "cow"), 400)


def test_decimal_without_leading_zero_has_generic_numeric_value(reg):
    from rulekit.kernel.numbers import annotate_numbers
    from rulekit.kernel.tokenize import tokenize

    reading = tokenize(".75 -.5 1,234.50")
    annotate_numbers(reading, reg)
    assert [u.features.get("value") for u in reading.units] == [0.75, -0.5, 1234.50]


def test_directed_age_comparison_does_not_accept_self_reference(reg):
    assert not solve(
        "Nora is 3 months older than Iris. How much older in months is Nora than Nora?",
        reg,
    ).answer.committed


@pytest.mark.parametrize(
    "old,new",
    [
        ("100 pounds.", "100 pounds. Iris has a cow."),
        ("the box for", "the cow for"),
        ("per pound", "per liter"),
        ("2 times", "half"),
    ],
)
def test_asset_reference_and_measure_boundaries(reg, old, new):
    assert not solve(valuation().replace(old, new), reg).answer.committed


@pytest.mark.parametrize("period", ["year", "month"])
def test_relative_adjacent_period_total(reg, period):
    number(
        reg,
        f"Nora sold 22 books last {period}. She sold three times that many the {period} before. "
        f"How many books has Nora sold in the last two {period}s?",
        88,
    )


@pytest.mark.parametrize(
    "old,new",
    [
        ("last two years", "last three years"),
        ("the year before", "the month before"),
        ("She sold", "Iris sold"),
    ],
)
def test_relative_period_boundaries(reg, old, new):
    text = (
        "Nora sold 22 books last year. She sold three times that many the year before. "
        "How many books has Nora sold in the last two years?"
    )
    assert not solve(text.replace(old, new), reg).answer.committed


def available():
    return (
        "Oren booked a room in a hotel. The hotel has 6 floors with 5 identical rooms on each floor. "
        "Because of rain, the last floor is unavailable for the guests. "
        "Considering there are no other guests, in how many different rooms could Oren be checked in?"
    )


def test_uniform_grouped_availability(reg):
    number(reg, available(), 25)


@pytest.mark.parametrize(
    "old,new",
    [
        ("no other guests", "3 other guests"),
        ("last floor", "tenth floor"),
        ("on each floor", "in total"),
    ],
)
def test_grouped_availability_boundaries(reg, old, new):
    assert not solve(available().replace(old, new), reg).answer.committed


def test_availability_does_not_invent_a_qualified_subset(reg):
    assert not solve(
        available().replace("different rooms", "red rooms"), reg
    ).answer.committed


@pytest.mark.parametrize(
    "excluded,copula,value", [("last row", "is", 32), ("2 rows", "are", 24)]
)
def test_grouped_availability_also_counts_seating(reg, excluded, copula, value):
    number(
        reg,
        f"The theater has 5 rows with 8 seats on each row. The {excluded} {copula} unavailable. "
        "There are no other customers. How many seats are available?",
        value,
    )


def test_partial_group_class_cannot_supply_all_capacity(reg):
    assert not solve(
        "The theater has 5 rows with 8 red seats on each row. The last row is unavailable. "
        "There are no other customers. How many seats are available?",
        reg,
    ).answer.committed


@pytest.mark.parametrize("intro", ["", "Nora and Iris had a swimming contest. "])
def test_indexed_comparisons_also_count_completed_laps(reg, intro):
    number(
        reg,
        f"{intro}The contest was split into two rounds. Nora completed 2 fewer laps than Iris in the first round. "
        "Nora completed 4 more laps than Iris in the last round. "
        "If Iris completed 10 laps in each round, what is the average number of laps per round completed by Nora?",
        11,
    )


def test_compatible_adjectives_keep_declared_noun_senses(reg):
    from rulekit.kernel.engine import analyze

    reading = analyze("Iris has as many red books as Nora.", reg)
    books = next(u for u in reading.units if u.features.get("qualifier") == "red")
    assert books.sense() == "noun"
    assert books.features["lemma"] == "book"
    assert books.features["number"] == "plural"
    booking = analyze("Nora books a room.", reg)
    predicate = next(u for u in booking.units if u.features.get("lemma") == "book")
    assert predicate.sense() == "verb"
    assert predicate.features["number"] == "singular"


def test_distributive_unit_quotes_reuse_purchase_accounting(reg):
    number(
        reg,
        "Nora buys 3 films, 2 books and 5 CDs. "
        "Each film cost $4, each book cost $6 and each CD cost $2. "
        "How much money did Nora spend?",
        34,
    )


def test_quantified_homographs_remain_nouns_in_comparisons(reg):
    number(
        reg,
        "Nora has 18 books. Iris has 6 fewer books than Nora. How many books does Iris have?",
        12,
    )
    number(
        reg,
        "Nora wrote five times as many books as Iris. If Nora wrote 30 books, "
        "how many books did they write altogether?",
        36,
    )


@pytest.mark.parametrize(
    "old,new", [("pounds", "liters"), ("after gaining", "after losing")]
)
def test_mass_valuation_requires_the_declared_dimension_and_direction(reg, old, new):
    text = valuation().replace("worth?", "worth after gaining the weight?")
    if old == "pounds":
        text = text.replace("per pound", "per liter")
    assert not solve(text.replace(old, new), reg).answer.committed


def test_affine_cycles_can_determine_an_origin_without_an_observed_value():
    graph = AffineGraph([], [("a", "b", 2, 0), ("b", "a", 1, -3)], ArithmeticLog())
    assert graph.value("a") == 6
    assert graph.value("b") == 3


def test_span_verb_refusals_follow_selected_senses_and_keep_unresolved_verbs_blocked(
    reg,
):
    from rulekit.data.schemas import MatchToken
    from rulekit.kernel.engine import analyze
    from rulekit.kernel.patterns import match_sequence
    from rulekit.kernel.senses import annotate_senses
    from rulekit.kernel.tokenize import tokenize

    pattern = [
        MatchToken(slot="phrase", span=True, span_blocks=["verb"], at_start=True)
    ]
    assert match_sequence(analyze("red books.", reg), pattern, reg) is not None
    assert (
        match_sequence(
            analyze("Nora books a room.", reg),
            [MatchToken(lit="nora", at_start=True), *pattern],
            reg,
        )
        is None
    )
    unresolved = tokenize("books")
    annotate_senses(unresolved, reg)
    assert match_sequence(unresolved, pattern, reg) is None


def test_adpositions_keep_nominal_objects_and_distinguish_infinitives(reg):
    from rulekit.kernel.engine import analyze

    nominal = analyze("Iris spent $9 on books.", reg)
    assert next(u for u in nominal.units if u.surface == "books").sense() == "noun"
    verbal = analyze("Iris wants to book a room.", reg)
    assert next(u for u in verbal.units if u.surface == "book").sense() == "verb"


@pytest.mark.parametrize("marker", ["combined", "total"])
def test_duration_totals_use_the_existing_prenominal_aggregate_category(reg, marker):
    number(
        reg,
        f"Nora spends 12 years working. Her partner has been working for 3 years less. "
        f"What is their {marker} time?",
        21,
    )


@pytest.mark.parametrize(
    "question",
    [
        "How many books did Nora sell over the last two months?",
        "How many books did Nora sell altogether?",
        "How many books has Nora sold in total?",
    ],
)
def test_adjacent_period_totals_support_explicit_windows_and_ordinary_aggregates(
    reg, question
):
    number(
        reg,
        "Nora sold 22 books last month. She sold three times that many the month before. "
        + question,
        88,
    )


def test_a_future_window_cannot_borrow_past_reporting_periods(reg):
    assert not solve(
        "Nora sold 22 books last month. She sold three times that many the month before. "
        "How many books has Nora sold in the next two months?",
        reg,
    ).answer.committed


def test_generator_uses_the_source_constructions_selected_lexical_sense(reg):
    from rulekit.generation.sample import _binding_key

    assert _binding_key("meeting", reg, "verb") == ("meet",)
    assert _binding_key("meeting", reg, "noun") == ("meeting",)


@pytest.mark.parametrize("amount,unit", [(40, "page"), (2, "pound")])
def test_a_declared_measured_modifier_keeps_its_holder_nominal(reg, amount, unit):
    from rulekit.kernel.engine import analyze

    reading = analyze(f"Nora has a {amount}-{unit} book.", reg)
    holder = next(u for u in reading.units if u.features.get("lemma") == "book")
    assert holder.sense() == "noun"
    assert holder.features["value_kind"] == "attributive_count"
    assert holder.features["qualifier"] == unit
    assert holder.features["value"] == amount


def test_an_unlicensed_measure_does_not_describe_a_holder(reg):
    from rulekit.kernel.engine import analyze

    reading = analyze("Nora has a 2-rabbit book.", reg)
    assert not any(
        u.features.get("value_kind") == "attributive_count" for u in reading.units
    )


@pytest.mark.parametrize("owner,value", [("hotel", 25), ("warehouse", None)])
def test_capacity_exclusions_preserve_their_site_owner(reg, owner, value):
    text = available().replace("the last floor", f"the {owner}'s last floor")
    if value is None:
        assert not solve(text, reg).answer.committed
    else:
        number(reg, text, value)


@pytest.mark.parametrize(
    "text,head,licensed",
    [
        ("for every book", "book", True),
        ("half of each costs $3", "costs", False),
        ("after all book a room", "book", False),
    ],
)
def test_quantifier_objects_do_not_swallow_possible_finite_predicates(
    reg, text, head, licensed
):
    from rulekit.kernel.tokenize import tokenize
    from rulekit.kernel.numbers import annotate_numbers
    from rulekit.kernel.senses import annotate_senses
    from rulekit.kernel.obligations import _adposition_licenses_noun

    reading = tokenize(text)
    annotate_numbers(reading, reg)
    annotate_senses(reading, reg)
    unit = next(u for u in reading.units if u.surface == head)
    assert _adposition_licenses_noun(reading, unit, reg) is licensed


@pytest.mark.parametrize(("old", "new"), [
    ("a room in a hotel", "a hotel room"),
    ("5 identical rooms on each floor", "5 rooms on each floor that are all identical"),
    ("Considering there are no other guests", "If there are no other guests"),
    ("no other guests,", "no other guests in the hotel,"),
    ("for the guests", "for bookings"),
])
def test_reservation_and_vacancy_surfaces(reg, old, new):
    number(reg, available().replace(old, new), 25)


@pytest.mark.parametrize(("old", "new"), [
    ("a room in a hotel", "an office room"),
    ("a room in a hotel", "a red hotel room"),
    ("no other guests,", "no other guests in the office,"),
    ("that are all identical", "that are all unavailable"),
])
def test_availability_rejects_mismatched_sites_and_descriptions(reg, old, new):
    text = available().replace("5 identical rooms on each floor", "5 rooms on each floor that are all identical")
    assert not solve(text.replace(old, new), reg).answer.committed

def test_office_desk_reservation_uses_the_same_capacity_rules(reg):
    text = ("Nora booked an office desk. The office has 4 floors with 8 desks on each floor. "
            "The last floor is unavailable for bookings. There are no other workers. "
            "How many desks are available?")
    number(reg, text, 24)
