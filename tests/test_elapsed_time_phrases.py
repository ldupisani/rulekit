"""Relative-time adjuncts retain their evidence independently of event quantities."""
from copy import deepcopy
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation.reviews import _reviewed_facts_match
from rulekit.generation.sample import generate_candidate
from rulekit.server.api import TraceBody, trace_project


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/curated"))


SHIPMENT = (
    "Nora ordered flour in two-pound packages from three suppliers. "
    "The first supplier delivered 3 packages. "
    "{delay} 4 packages arrived from the second supplier. "
    "All the flour delivered by the three suppliers weighed 20 pounds. "
    "How many packages did the third supplier deliver?"
)
CREW = (
    "Mira and Alex are loading a van with a capacity of 150 boxes at 10 boxes per minute per worker. "
    "{delay} 1 other worker joins them at the same rate. How many minutes did loading the van take?"
)
FORMS = [
    ("3 minutes later", "exact", 3),
    ("After three minutes", "exact", 3),
    ("About 3 minutes later", "approximate", 3),
    ("After about three minutes", "approximate", 3),
    ("A couple of minutes later", "approximate", None),
    ("A few minutes later", "approximate", None),
    ("After a few minutes", "approximate", None),
    ("Some minutes later", "approximate", None),
    ("Several minutes later", "approximate", None),
    ("After several minutes", "approximate", None),
    ("Within three minutes", "upper-bound", 3),
    ("Later", "unspecified", None),
]


def timed_facts(trace):
    return [fact for fact in trace["facts"] if fact.get("attribution", {}).get("elapsed_time")]


@pytest.mark.parametrize(("phrase", "precision", "amount"), FORMS)
@pytest.mark.parametrize("context", [SHIPMENT, CREW], ids=["shipment", "crew"])
def test_designer_timing_and_answer(project, phrase, precision, amount, context):
    trace = trace_project(project, TraceBody(text=context.format(delay=phrase + ",")))
    fact, = timed_facts(trace)
    timing = fact["attribution"]["elapsed_time"]
    assert timing["phrase"] == phrase
    assert timing["precision"] == precision
    assert timing["amount"] == amount
    assert timing["unit"] == (None if precision == "unspecified" else "minute")
    assert timing["span"] == [0, len(phrase.split()) - 1]
    assert fact["attribution"]["predicate"] == ("arrive" if context == SHIPMENT else "join")
    assert timing["candidates"] == [timing["anchor"]]
    assert timing["anchor"][0] == fact["sentence"] - 1
    prior = next(row for row in trace["facts"] if row["sentence"] == timing["anchor"][0]
                 and row.get("attribution", {}).get("position") == timing["anchor"][1])
    assert prior["attribution"]["predicate"] == ("deliver" if context == SHIPMENT else "load")
    expected = 3 if context == SHIPMENT else 6 if precision == "exact" else None
    assert trace["answer"]["value"] == expected
    if expected is None:
        assert "exact elapsed duration" in trace["answer"]["reason"]
    else:
        assert not trace["gaps"]


def test_crew_delay_converts_units_without_a_comma(project):
    trace = trace_project(project, TraceBody(text=CREW.format(delay="180 seconds later")))
    assert trace["answer"]["value"] == 6
    delay = timed_facts(trace)[0]["attribution"]["elapsed_time"]
    assert (delay["unit"], delay["amount"]) == ("seconds", 180)


def test_multiple_prior_deliveries_leave_reference_open_and_quantity_answerable(project):
    text = (SHIPMENT.format(delay="Two hours later,").replace("three suppliers", "four suppliers")
            .replace("the third supplier deliver?", "the fourth supplier deliver?")
            .replace("Two hours later,", "The third supplier delivered 1 package. Two hours later,"))
    trace = trace_project(project, TraceBody(text=text))
    timing = timed_facts(trace)[0]["attribution"]["elapsed_time"]
    assert trace["answer"]["value"] == 2
    assert timing["amount"] == 2 and timing["anchor"] is None
    assert [sentence for sentence, _ in timing["candidates"]] == [1, 2]


def test_competing_process_starts_leave_crew_duration_unresolved(project):
    other, change = CREW.format(delay="3 minutes later,").split(". ", 1)
    text = f"{other}. {other.replace('Mira and Alex', 'Nora and Bill').replace('van', 'truck')}. {change}"
    trace = trace_project(project, TraceBody(text=text))
    timing = timed_facts(trace)[0]["attribution"]["elapsed_time"]
    assert timing["anchor"] is None and len(timing["candidates"]) == 2
    assert trace["answer"]["value"] is None
    assert "one identifiable starting event" in trace["answer"]["reason"]


@pytest.mark.parametrize("delay", ["For three minutes,", "Three minutes earlier,", "Several of minutes later,",
                                  "A few minute later,", "Several boxes later,", "Nearly some minutes later,"])
def test_other_or_malformed_modifiers_never_license_a_crew_interval(project, delay):
    trace = trace_project(project, TraceBody(text=CREW.format(delay=delay)))
    assert not timed_facts(trace)
    assert trace["answer"]["value"] is None


def test_timed_supplier_as_subject_and_same_numeric_mention_twice(project):
    text = SHIPMENT.format(delay="4 hours later").replace(
        "4 packages arrived from the second supplier", "the second supplier delivered 4 packages")
    trace = trace_project(project, TraceBody(text=text))
    fact, = timed_facts(trace)
    assert trace["answer"]["value"] == 3
    assert fact["fields"]["value"] == 4
    assert fact["attribution"]["elapsed_time"]["amount"] == 4
    assert fact["attribution"]["predicate"] == "deliver"


def test_review_replay_checks_the_recorded_precision_and_anchor(project):
    trace = trace_project(project, TraceBody(text=SHIPMENT.format(delay="About 4 hours later,")))
    fact, = timed_facts(trace)
    assert _reviewed_facts_match([fact], [fact])
    for key, changed in [("precision", "exact"), ("anchor", None)]:
        altered = deepcopy(fact)
        altered["attribution"]["elapsed_time"][key] = changed
        assert not _reviewed_facts_match([altered], [fact])


@pytest.mark.parametrize("rule", ["indexed-shipment-arrival", "elapsed-crew-expansion"])
@pytest.mark.parametrize(("phrase", "precision"), [
    ("after 3 minutes", "exact"), ("two hours later", "exact"), ("a few hours later", "approximate"),
    ("several hours later", "approximate"), ("after some hours", "approximate"),
    ("later", "unspecified"), ("within 3 minutes", "upper-bound"),
    ("some seconds later", "approximate"),
])
def test_designer_generates_and_rereads_requested_delay(project, rule, phrase, precision):
    candidate = generate_candidate(project, rule_id="arithmetic/" + rule, seed=28,
                                   locked_bindings={"delay": phrase})
    assert candidate.target_status == "matched"
    assert candidate.target_bindings["delay"].casefold() == phrase
    fact, = [fact for fact in candidate.facts if fact.get("attribution", {}).get("elapsed_time")]
    timing = fact["attribution"]["elapsed_time"]
    assert timing["precision"] == precision and timing["phrase"].casefold() == phrase
    assert timing["anchor"] is None


TRANSFER = (
    "Nora purchased a box of hats. {delay} Nora gave {objects}. "
    "If Nora had 4 hats remaining, how many hats did Nora purchase?"
)
CASH = (
    "Nora sells books for 8 dollars per book. Today, Nora sells 5 books and is given "
    "an extra 6 dollars from a customer. {delay} Nora deposits 2 dollars {source}into her bank account. "
    "How many dollars does Nora have left?"
)
TRANSACTION_DELAYS = [
    ("Then", "unspecified", None, None),
    ("A few hours later", "approximate", "hour", None),
    ("After two hours", "exact", "hour", 2),
]


@pytest.mark.parametrize("objects", ["2 to Iris", "2 hats to Iris", "Iris 2 hats"])
@pytest.mark.parametrize(("phrase", "precision", "unit", "amount"), TRANSACTION_DELAYS)
def test_fronted_transfer_preserves_time_and_both_sides(project, objects, phrase, precision, unit, amount):
    text = TRANSFER.format(delay=phrase, objects=objects)
    trace = trace_project(project, TraceBody(text=text))
    assert trace["answer"]["value"] == 6 and not trace["gaps"]
    facts = timed_facts(trace)
    if "hats" in objects:
        assert {(f["fields"]["entity"], f["fields"]["verb"]) for f in facts} == {
            ("nora", "give"), ("iris", "receive"),
        }
    else:
        assert [f["fields"]["kind"] for f in facts] == ["recipient-amount"]
    for fact in facts:
        event = fact["attribution"]
        assert fact["fields"]["value"] == 2
        assert (event["predicate"], event["actor"]["head"]) == ("give", "nora")
        timing = event["elapsed_time"]
        assert timing["phrase"] == phrase and timing["span"] == [0, len(phrase.split()) - 1]
        assert (timing["precision"], timing["unit"], timing["amount"]) == (precision, unit, amount)
        assert timing["candidates"] == [timing["anchor"]] == [[0, 1]]


@pytest.mark.parametrize("source", ["from today's profits ", "of her profits ", ""])
@pytest.mark.parametrize(("phrase", "precision", "unit", "amount"), TRANSACTION_DELAYS)
def test_cash_delay_preserves_competing_anchors_and_deposit_source(project, source, phrase, precision, unit, amount):
    text = CASH.format(delay=phrase + ",", source=source)
    trace = trace_project(project, TraceBody(text=text))
    assert trace["answer"]["value"] == 44 and not trace["gaps"]
    deposit, = timed_facts(trace)
    event = deposit["attribution"]
    assert (event["predicate"], event["actor"]["head"]) == ("deposit", "nora")
    timing = event["elapsed_time"]
    assert timing["phrase"] == phrase and timing["span"] == [0, len(phrase.split()) - 1]
    assert (timing["precision"], timing["unit"], timing["amount"]) == (precision, unit, amount)
    assert timing["anchor"] is None
    prior = [f["attribution"] for f in trace["facts"] if f["sentence"] == 1]
    assert [e["predicate"] for e in prior] == ["sell", "give"]
    assert timing["candidates"] == [[1, e["position"]] for e in prior]
    assert deposit["fields"].get("marker", "") == ("today" if source.startswith("from") else "")
    assert [a["id"] for a in trace["answer"]["assumptions"]] == ([] if source else ["deposit-from-stated-proceeds"])


@pytest.mark.parametrize(("phrase", "precision", "unit", "amount"), TRANSACTION_DELAYS)
def test_price_quote_is_not_an_event_anchor_for_a_timed_sale(project, phrase, precision, unit, amount):
    text = CASH.format(delay="Later on,", source="of her profits ").replace("Today,", phrase)
    trace = trace_project(project, TraceBody(text=text))
    assert trace["answer"]["value"] == 44 and not trace["gaps"]
    sale, deposit = timed_facts(trace)
    timing = sale["attribution"]["elapsed_time"]
    assert timing["phrase"] == phrase and timing["candidates"] == [] and timing["anchor"] is None
    assert (timing["precision"], timing["unit"], timing["amount"]) == (precision, unit, amount)
    assert sale["fields"]["kind"] == "cash-sale" and not sale["fields"]["marker"]
    assert deposit["attribution"]["elapsed_time"]["phrase"] == "Later on"


def test_coordinated_relative_transfer_retains_other_predicates_as_candidates(project):
    text = ("Nora purchased a box of hats. Nora gave 3 to Iris, and after two hours Nora gave "
            "twice as many as Nora had given Iris to Alex. A few hours later, Nora gave 1 less than "
            "three times as many to Theo as Nora had given to Alex. "
            "If Nora had 2 hats remaining, how many hats did Nora purchase?")
    trace = trace_project(project, TraceBody(text=text))
    assert trace["answer"]["value"] == 28 and not trace["gaps"]
    relative, affine = timed_facts(trace)
    timing = relative["attribution"]["elapsed_time"]
    assert timing["span"] == [7, 9] and timing["amount"] == 2 and timing["anchor"] is None
    assert timing["candidates"] == [[0, 1], [1, 1]]
    timing = affine["attribution"]["elapsed_time"]
    assert timing["precision"] == "approximate" and timing["anchor"] is None
    assert timing["candidates"] == [[0, 1], [1, 1], [1, relative["attribution"]["position"]]]


def test_coordinated_counted_transfers_keep_each_receipt_and_one_anchor_per_event(project):
    text = ("Nora purchased a box of hats. Nora gave Iris 3 hats, and after two hours Nora gave Alex 4 hats. "
            "If Nora had 2 hats remaining, how many hats did Nora purchase?")
    trace = trace_project(project, TraceBody(text=text))
    assert trace["answer"]["value"] == 9 and not trace["gaps"]
    giver, receiver = timed_facts(trace)
    assert giver["attribution"] == receiver["attribution"]
    assert giver["attribution"]["elapsed_time"]["candidates"] == [[0, 1], [1, 1]]


@pytest.mark.parametrize("modifier", ["Before two hours later,", "For two hours,", "Nearly a few hours later,"])
def test_partial_or_wrong_direction_modifier_cannot_supply_transaction_evidence(project, modifier):
    for text in (TRANSFER.format(delay=modifier, objects="2 to Iris"),
                 TRANSFER.format(delay=modifier, objects="2 hats to Iris"),
                 CASH.format(delay=modifier, source="of her profits ")):
        trace = trace_project(project, TraceBody(text=text))
        assert not timed_facts(trace)
        assert trace["answer"]["value"] is None


@pytest.mark.parametrize("rule", ["transfer-prepositional", "stated-recipient-transfer",
                                  "deposit-without-stated-source", "sale-with-supplemental-receipt"])
@pytest.mark.parametrize(("phrase", "precision", "unit", "amount"), TRANSACTION_DELAYS)
def test_designer_round_trips_transaction_modifiers(project, rule, phrase, precision, unit, amount):
    candidate = generate_candidate(project, rule_id="arithmetic/" + rule, seed=28,
                                   locked_bindings={"delay": phrase.casefold()})
    assert candidate.target_status == "matched"
    assert candidate.target_bindings["delay"].casefold() == phrase.casefold()
    events = [f["attribution"] for f in candidate.facts if f.get("attribution", {}).get("elapsed_time")]
    assert events
    for event in events:
        timing = event["elapsed_time"]
        assert timing["phrase"].casefold() == phrase.casefold()
        assert (timing["precision"], timing["unit"], timing["amount"]) == (precision, unit, amount)
        assert timing["anchor"] is None and timing["candidates"] == []


def test_undated_holding_supplies_stock_without_anchoring_the_transfer(project):
    text = "Nora has 16 coins. After two hours, Nora gave 3 coins to Iris. How many coins does Nora have?"
    trace = trace_project(project, TraceBody(text=text))
    assert trace["answer"]["value"] == 13 and not trace["gaps"]
    events = timed_facts(trace)
    assert len(events) == 2
    for fact in events:
        timing = fact["attribution"]["elapsed_time"]
        assert timing["amount"] == 2 and timing["anchor"] is None and timing["candidates"] == []


@pytest.mark.parametrize("condition", ["If Alex won", "Unless Alex won"])
def test_conditional_then_cannot_date_a_transfer(project, condition):
    text = TRANSFER.format(delay=f"{condition}, then", objects="2 to Iris")
    trace = trace_project(project, TraceBody(text=text))
    assert not timed_facts(trace) and trace["answer"]["value"] is None


@pytest.mark.parametrize(("clause", "phrase", "precision", "amount", "predicate"), [
    ("Nora then bought", "then", "unspecified", None, "buy"),
    ("A few hours later, Nora purchased", "A few hours later", "approximate", None, "purchase"),
    ("Nora, a few hours later, bought", "a few hours later", "approximate", None, "buy"),
    ("After two hours Nora bought", "After two hours", "exact", 2, "buy"),
    ("A few hours later, Nora received", "A few hours later", "approximate", None, "receive"),
])
def test_each_counted_item_keeps_the_one_transaction(project, clause, phrase, precision, amount, predicate):
    text = (f"Nora bought 3 books and 1 hat. {clause} 2 books, 4 pens, and 6 hats. "
            "How many books does Nora have?")
    trace = trace_project(project, TraceBody(text=text))
    assert trace["answer"]["value"] == 5 and not trace["gaps"]
    rows = timed_facts(trace)
    assert [(r["fields"]["measure"], r["fields"]["value"]) for r in rows] == [
        ("book", 2), ("pen", 4), ("hat", 6)]
    event = rows[0]["attribution"]
    assert all(r["sentence"] == 1 and r["attribution"] == event for r in rows)
    assert event["actor"]["head"] == "nora" and event["predicate"] == predicate
    timing = event["elapsed_time"]
    assert (timing["phrase"], timing["precision"], timing["amount"]) == (phrase, precision, amount)
    assert timing["unit"] == (None if precision == "unspecified" else "hour")
    assert timing["candidates"] == [timing["anchor"]] == [[0, 1]]


def test_item_prices_and_counts_describe_the_same_purchase(project):
    trace = trace_project(project, TraceBody(text=(
        "A few hours later, Nora bought 2 books at $5 each and 4 pens at $7 each. "
        "How much did Nora pay?")))
    assert trace["answer"]["value"] == 38 and not trace["gaps"]
    facts = timed_facts(trace)
    assert [(r["fields"]["item"], r["fields"]["unit_price"]) for r in facts if r["type"] == "Expenditure"] == [
        ("book", 5), ("pen", 7)]
    assert [r["fields"]["value"] for r in facts if r["type"] == "Price"] == [5, 7]
    assert [r["fields"]["value"] for r in facts if r["type"] == "Quantity"] == [2, 4]
    assert all(r["attribution"] == facts[0]["attribution"] for r in facts)
    assert facts[0]["attribution"]["elapsed_time"]["candidates"] == []


@pytest.mark.parametrize(("clause", "phrase", "precision"), [
    ("Nora then bought", "then", "unspecified"),
    ("A few hours later, Nora bought", "A few hours later", "approximate"),
    ("After two hours, Nora bought", "After two hours", "exact"),
])
def test_incremental_purchase_retains_the_competing_purchase_events(project, clause, phrase, precision):
    text = ("Nora purchased 8 boxes of books. Iris purchased 12 boxes. "
            f"{clause} 2 additional boxes of books for every 3 boxes Iris bought. "
            "How many boxes of books did Nora purchase?")
    trace = trace_project(project, TraceBody(text=text))
    assert trace["answer"]["value"] == 16 and not trace["gaps"]
    row, = timed_facts(trace)
    assert row["fields"]["kind"] == "incremental-ratio" and row["attribution"]["actor"]["head"] == "nora"
    timing = row["attribution"]["elapsed_time"]
    assert timing["phrase"] == phrase and timing["precision"] == precision
    assert timing["candidates"] == [[0, 1], [1, 1]] and timing["anchor"] is None


def test_incremental_calculation_accounts_for_timed_folded_container_purchase(project):
    text = ("Iris purchased 12 boxes. After two hours, Nora purchased 8 boxes of books. "
            "Nora then bought 2 additional boxes of books for every 3 boxes Iris bought. "
            "How many boxes of books did Nora purchase?")
    trace = trace_project(project, TraceBody(text=text))
    assert trace["answer"]["value"] == 16 and not trace["gaps"]
    opening, ratio = timed_facts(trace)
    assert opening["attribution"]["elapsed_time"]["anchor"] == [0, 1]
    assert ratio["attribution"]["elapsed_time"]["anchor"] is None


STOCK_LIST = (
    "Nora sorts hats from a box. Half the hats on the bottom section of the box were yellow hats. "
    "{observed} 2 red hats and 3 blue hats from the top section of the box. "
    "{remainder} the remaining hats from the bottom of the box, including 4 green hats and 2 black hats. "
    "How many hats did Nora have on the box at the start?"
)


@pytest.mark.parametrize(("observed", "remainder", "precision", "amount"), [
    ("Nora then sorted", "A few hours later, Nora sorted", "approximate", None),
    ("A few hours later, Nora sorted", "Nora then sorted", "unspecified", None),
    ("Nora sorted", "After two hours, Nora sorted", "exact", 2),
])
def test_section_inventory_retains_one_movement_per_list(project, observed, remainder, precision, amount):
    trace = trace_project(project, TraceBody(text=STOCK_LIST.format(observed=observed, remainder=remainder)))
    assert trace["answer"]["value"] == 17 and not trace["gaps"]
    first, second = ([r for r in trace["facts"] if r["fields"].get("kind") == kind]
                     for kind in ("section-observed", "section-remainder"))
    assert [r["fields"]["value"] for r in first] == [2, 3]
    assert [r["fields"]["value"] for r in second] == [4, 2]
    for rows in (first, second):
        event = rows[0]["attribution"]
        assert event == rows[1]["attribution"]
        assert (event["predicate"], event["actor"]["head"]) == ("sort", "nora")
    timing = second[0]["attribution"]["elapsed_time"]
    assert (timing["precision"], timing["amount"]) == (precision, amount)
    assert timing["candidates"] == [timing["anchor"]] == [[2, first[0]["attribution"]["position"]]]
    if observed != "Nora sorted":
        assert first[0]["attribution"]["elapsed_time"]["candidates"] == []


def test_two_prior_purchases_stay_ambiguous_even_with_multiple_items(project):
    trace = trace_project(project, TraceBody(text=(
        "Nora bought 1 hat and 2 pens. Iris bought 3 hats and 4 pens. "
        "Then Nora bought 2 hats and 1 pen. How many hats does Nora have?")))
    assert trace["answer"]["value"] == 3
    first, second = timed_facts(trace)
    assert first["attribution"] == second["attribution"]
    timing = first["attribution"]["elapsed_time"]
    assert timing["anchor"] is None and timing["candidates"] == [[0, 1], [1, 1]]


def test_timing_stops_at_a_new_buyer_and_preserves_repeated_items(project):
    text = ("After two hours, Nora bought 2 books and 2 books, and Iris bought 4 pens. "
            "How many books did Nora buy?")
    trace = trace_project(project, TraceBody(text=text))
    assert trace["answer"]["value"] == 4
    first, second = timed_facts(trace)
    assert first["attribution"] == second["attribution"]
    assert first["fields"]["measure"] == second["fields"]["measure"] == "book"
    assert first["fields"]["value"] == second["fields"]["value"] == first["attribution"]["elapsed_time"]["amount"] == 2
    pen, = [row for row in trace["facts"] if row["fields"].get("measure") == "pen"]
    assert pen["fields"]["entity"] == "iris" and "elapsed_time" not in pen.get("attribution", {})


def test_invalid_modifier_does_not_date_any_item(project):
    for clause in ("For two hours, Nora bought", "Nearly a few hours later, Nora sorted"):
        trace = trace_project(project, TraceBody(text=(
            f"{clause} 2 books and 4 pens. How many books does Nora have?")))
        assert not timed_facts(trace)


@pytest.mark.parametrize(("clause", "verb"), [
    ("Nora then shelved", "shelve"), ("A few hours later, Nora removed", "remove"), ("Nora sorted", "sort"),
])
def test_counted_inventory_actions_keep_each_item_and_its_event(project, clause, verb):
    story = f"Nora bought 2 pens. {clause} 3 books, 4 pens, and 1 hat."
    trace = trace_project(project, TraceBody(text=f"{story} How many pens did Nora {verb}?"))
    assert trace["answer"]["value"] == 4 and not trace["gaps"]
    rows = [r for r in trace["facts"] if r["sentence"] == 1]
    assert [r["fields"]["value"] for r in rows] == [3, 4, 1]
    event = rows[0]["attribution"]
    assert all(r["attribution"] == event for r in rows)
    assert (event["actor"]["head"], event["predicate"]) == ("nora", verb)
    if clause == "Nora sorted":
        assert "elapsed_time" not in event
    else:
        assert event["elapsed_time"]["anchor"] == [0, 1]
    held = trace_project(project, TraceBody(text=f"{story} How many books does Nora have?"))
    assert held["answer"]["value"] is None


@pytest.mark.parametrize(("predicate", "infinitive"), [("bought", "buy"), ("shelved", "shelve")])
def test_alternative_items_are_not_asserted_as_a_timed_list(project, predicate, infinitive):
    for item in ("books", "pens"):
        trace = trace_project(project, TraceBody(text=(
            f"Nora then {predicate} 2 books or 4 pens. How many {item} did Nora {infinitive}?")))
        assert trace["answer"]["value"] is None and not timed_facts(trace)


def test_inventory_list_requires_a_conjunction_in_designer(project):
    from rulekit.generation.sample import promote_reading_candidate

    rule = "arithmetic/fronted-counted-stock-movement"
    for connector, expected in [("and", "matched"), ("or", "unmatched")]:
        candidate = promote_reading_candidate(project, rule_id=rule, sentence=(
            f"A few hours later, Nora shelved 2 books {connector} 4 pens."))
        if expected == "matched":
            assert candidate.target_status == expected
            assert len(candidate.facts) == 2
            first, second = (f["attribution"] for f in candidate.facts)
            assert first == second and first["elapsed_time"]["precision"] == "approximate"
        else:
            assert candidate.target_status != "matched"
            assert all(f["source"] != rule for f in candidate.facts)
