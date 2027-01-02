"""Multiple licensed projections of the same synthetic premise evidence."""
from dataclasses import replace
from pathlib import Path

import pytest

from rulekit import load_project, solve


@pytest.fixture(scope="module")
def reg():
    return load_project(Path(__file__).resolve().parents[1] / "projects/curated").registry


def check(reg, premise, cases):
    for question, expected in cases.items():
        answer = solve(f"{premise} {question}", reg).answer
        assert answer.committed == (expected is not None), (question, answer)
        if expected is not None:
            assert answer.value == (pytest.approx(expected) if isinstance(expected, (int, float))
                                    else expected), (question, answer)


def test_purchased_capacity(reg):
    story = "Clara bought 4 crates that can hold 10 books each."
    group = "How many books can the crates hold?"
    check(reg, story, {
        group: 40, "How many books can each crate hold?": 10,
        "How many books must Clara pack to fill all the crates she bought?": 40,
        "How many books are in the crates?": None, "How many coins can each crate hold?": None,
    })
    check(reg, story + " She also bought another 2 identical crates.", {group: 60})
    check(reg, story + " She also bought another 2 crates.", {
        "How many crates did Clara buy?": 6, group: None,
        "How many books can each crate hold?": None,
        "How many books must Clara pack to fill all the crates she bought?": None,
    })
    check(reg, story + " Mira bought 2 crates that can hold 10 books each.", {group: None})
    check(reg, "Nora bought 3 boxes that can hold 8 coins each.",
          {"How many coins can the boxes hold?": 24})


def test_prices_and_lots(reg):
    unit = "How much does each hat cost?"
    check(reg, "Each hat costs 12 dollars.", {
        unit: 12, "What is the cost of 3 hats?": 36, "How much would Nora pay for 3 hats?": 36,
        "How much does each kite cost?": None,
    })
    check(reg, "Each hat costs 12 dollars. Each hat costs 14 dollars.", {unit: None})
    check(reg, "Each kite costs 5 dollars.", {"What is the cost of 4 kites?": 20})
    check(reg, "Aven bought 6 hats, all at the same price.", {
        "How many hats did Aven buy?": 6, "How many hats did Nora buy?": None,
        "How many hats will Aven buy?": None, unit: None,
    })
    check(reg, "Clara bought 4 crates that can hold 10 books each.", {
        "How many crates did Clara buy?": 4, "How many books did Clara buy?": None,
    })


def test_selected_order_line(reg):
    first = "Nora orders 2 kilograms of metal for $4 per kilogram."
    second = "She also orders three times that much clay at $2 per kilogram."
    check(reg, first, {"How much does a kilogram of metal cost?": 4})
    check(reg, first + " " + second, {
        "How many kilograms of clay did Nora order?": 6,
        "How many kilograms of metal did Nora order?": 2,
        "How much did the clay cost?": 12, "How much did the metal cost?": 8,
        "How much does a kilogram of clay cost?": 2, "How much did everything cost altogether?": 20,
        "How much does a liter of metal cost?": None,
        "How many kilograms of clay did Mira order?": None,
    })
    check(reg, first + " " + second.replace("She", "Mira"),
          {"How many kilograms of clay did Mira order?": None})


@pytest.mark.parametrize("question, evidence, excluded, calculations", [
    ("How much did the clay cost?", ("clay", "metal"), (), [6, 12]),
    ("How many kilograms of clay did Nora order?", ("clay", "metal"), (), [6]),
    ("How much does a kilogram of clay cost?", ("clay",), ("metal",), []),
    ("How many kilograms of metal did Nora order?", ("metal",), ("clay",), []),
])
def test_line_proof_distinguishes_operands_from_unrelated_quotes(reg, question, evidence, excluded, calculations):
    order = ("Nora orders 2 kilograms of metal for $4 per kilogram. "
             "She also orders three times that much clay at $2 per kilogram.")
    result = solve(f"{order} {question}", reg)
    rows = {row.container: row for row in result.facts()}
    assert result.answer.proof.steps[-1].evidence == tuple(rows[name] for name in evidence)
    assert result.log.consumed_batch_keys == {rows[name].key() for name in evidence}
    assert result.log.excluded_measurement_keys == {rows[name].key() for name in excluded}
    assert [e.result for e in result.log.entries
            if e.source in {"relative-measured-item", "expenditure-unit-price"}] == calculations


def test_elapsed_tasks(reg):
    question = "How many chairs did Omar build?"
    check(reg, "It took Omar 5 hours to build 20 chairs.", {
        question: 20, "How many chairs did Omar build per hour?": 4,
        "How many chairs did Omar build per hour on average?": 4,
        "How long did it take Omar to build 20 chairs?": 5,
        "How many chairs did Omar sell?": None,
    })
    check(reg, "It takes Omar 5 hours to build 20 chairs.", {question: None})
    check(reg, "It took Omar 5 hours to build 20 red chairs.", {question: None})
    check(reg, "Omar builds 20 chairs every 5 hours.", {
        question: None, "How many chairs did Omar build per hour on average?": None,
    })
    check(reg, "It took Mira 4 minutes to wash 12 windows.", {
        "How many windows did Mira wash?": 12, "How many windows did Mira wash per minute?": 3,
        "How many windows did Mira wash per minute on average?": 3,
    })


def test_schedules_and_capability(reg):
    check(reg, "Mira works for $10 an hour and 15 hours a week.", {
        "How many hours does Mira work a week?": 15,
        "How much does Mira earn in 1 week?": 150, "How much does Mira earn in 4 weeks?": 600,
        "How much does Mira earn per hour?": 10,
        "How much does Mira earn in 1 day?": None,
        "How many hours does Mira work a day?": None,
    })
    check(reg, "Mira can bike at 12 mph.", {
        "How many miles can Mira bike in 2 hours?": 24,
        "How many miles can Mira bike in 30 minutes?": 6,
        "How many miles did Mira bike in 2 hours?": None,
        "How many miles can Nora bike in 2 hours?": None,
    })


def test_payment_projections(reg):
    debt = "Aven owed 30 dollars. Aven paid 12 dollars of it on Tuesday and paid 6 dollars of it on Friday."
    total = "How much did Aven pay in total?"
    date = "When did Aven pay 6 dollars?"
    check(reg, debt, {
        total: 18, date: "friday", "How much does Aven still owe?": 12,
        "How much did Aven pay on Tuesday?": 12, "When did Aven pay 9 dollars?": None,
    })
    check(reg, debt.replace("12 dollars", "6 dollars"), {total: 12, date: None})
    limit = "Mira has a credit limit of $120."
    check(reg, limit, {"What is Mira's credit limit?": 120, "How much does Mira still owe?": None})
    check(reg, limit + " Mira used the full credit limit. Mira repaid $18 and $27.",
          {"What is Mira's credit limit?": 120, "What is Nora's credit limit?": None})


def test_distributed_transfer_and_goal(reg):
    check(reg, "Three customers each gave Lee a $10 tip because of the extra work.", {
        "How many customers gave Lee a tip?": 3, "How much did Lee receive in total?": 30,
        "How much did each customer give Lee?": 10, "How much did Nora receive in total?": None,
        "How many customers gave Lee a bonus?": None,
    })
    check(reg, "Nora needs 20 books. Nora has 8 books.", {
        "How many books does Nora still need?": 12, "How many books does Nora need?": 20,
    })


def test_population_projections(reg):
    check(reg, "Nora has 48 books in Batch 4. 25% of her Batch 4 books received a rating below C.", {
        "How many books does Nora have in Batch 4?": 48,
        "How many books does Nora have in Batch 5?": None,
        "What percentage of her books received a rating of C and above?": 75,
        "What percentage of her books received a rating above C?": None,
    })
    check(reg, "One third of apricots were oversized, and one fifth of oversized apricots were yellow.", {
        "What percentage of the oversized apricots were yellow?": 20,
        "What fraction of the apricots were oversized and yellow?": 1 / 15,
        "What percentage of the yellow apricots were oversized?": None,
    })
    check(reg, "Mira and Nora have apples in the ratio 3:2.", {
        "What fraction of their apples does Mira have?": 0.6,
        "What fraction of their apples does Nora have?": 0.4,
        "What fraction of their apples does Clara have?": None,
    })
    check(reg, "Nora has 5 kilograms of alloy that is 12% tin by mass.", {
        "How many kilograms of alloy does Nora have?": 5, "How many liters of alloy does Nora have?": None,
    })


def test_class_properties(reg):
    check(reg, "All chemists are technicians. All technicians have 2 samples. Mira is a chemist. "
          "Each sample contains 18.015 grams of H2O.", {
              "How many samples does Mira have?": 2,
              "How many samples does each technician have?": 2,
              "How many grams of H2O does each sample contain?": 18.015,
              "How many grams of H2O does Mira have?": 36.03,
              "How many moles of H2O does Mira have?": 2,
              "How many grams of CO2 does each sample contain?": None,
              "How many samples does Nora have?": None,
          })
    check(reg, "All teachers have 16 books.", {
        "How many books does each teacher have?": 16, "How many books does each artist have?": None,
    })
    check(reg, "All teachers have 16 books. Mira is a teacher.",
          {"How many books does each teacher have?": 16})
    check(reg, "Mira is a teacher. Mira has 16 books.",
          {"How many books does each teacher have?": None})
    check(reg, "All pilots have 2 samples. Each sample contains 18.015 grams of H2O.", {
        "How many grams of H2O does each sample contain?": 18.015,
        "How many grams of H2O does Mira have?": None,
    })
    check(reg, "All pilot countries are participants. Each participant receives one kit for every million "
          "people it had in 2020. France is a pilot country.", {
              "How many kits does France receive for every million people?": 1,
              "How many kits does France receive for every 2 million people?": None,
          })


def test_roles_and_occurrences(reg):
    check(reg, "Mira is a teacher at the school in Chicago.", {
        "Where is Mira a teacher?": "school in chicago", "Where is Mira a doctor?": None,
    })
    check(reg, "Mira and Leo collected shells together in Rome yesterday and took home 20 shells total "
          "in Paris today.", {
              "Where did Mira and Leo take the shells home?": "paris",
              "Where did Mira and Leo collect shells yesterday?": "rome",
          })
    check(reg, "All artists inspect parks on Saturdays. Mira is an artist.", {
        "Does Mira inspect parks on Saturdays?": "yes", "Does Mira inspect parks on Mondays?": None,
    })


def test_matching_scope_and_corroboration(reg):
    unit = "How much does each hat cost?"
    check(reg, "Each hat costs 12 dollars. Each hat costs 12 dollars.", {unit: 12})
    check(reg, "Each hat costs 12 dollars. Each kite costs 15 dollars.", {unit: 12})
    check(reg, "Each hat costs 12 dollars. The price doubled.", {unit: None})
    check(reg, "Mira works for $10 an hour and 15 hours a week.",
          {"How many hours does Mira work per week?": 15, "How much did Mira earn in 1 week?": None})
    check(reg, "Mira worked for $10 an hour and 15 hours a week.",
          {"How many hours does Mira work per week?": None, "How much does Mira earn in 1 week?": None})
    check(reg, "Mira had a credit limit of $120.",
          {"What is Mira's credit limit?": None, "What was Mira's credit limit?": 120})
    check(reg, "Nora had 48 books in Batch 4.", {"How many books does Nora have in Batch 4?": None})
    check(reg, "Mira is a teacher at the school in Chicago. Mira is a teacher at the school in Rome.",
          {"Where is Mira a teacher?": None})


def test_unit_quotes_and_uniform_bills(reg):
    count = "How much do 5 kites cost?"
    for quote in ("A kite costs $9.", "A kite costs 9 dollars each.", "Each kite costs 9 dollars."):
        check(reg, quote, {count: 45, "How much does each kite cost?": 9})
    check(reg, "Each kite costs 9 dollars. Each kite costs 7 dollars.", {count: None})
    check(reg, "A kite costs $9.", {"How much do 5 hats cost?": None})
    lot = "Nora bought 7 kites, all at the same price."
    unit = "How much did each kite cost?"
    check(reg, lot, {unit: None})
    check(reg, lot + " The total cost of Nora's items is $63.", {unit: 9})
    check(reg, lot + " The total cost of Mira's items is $63.", {unit: None})


def test_actual_contents_and_capacity(reg):
    trays = "Clara bought 5 trays that hold 6 cupcakes each."
    check(reg, trays, {
        "How many cupcakes can each tray hold?": 6, "How many cupcakes can the trays hold?": 30,
        "How many cupcakes are in the trays?": None,
    })
    lot = "Clara bought 4 crates that can hold 10 books each."
    count = "How many books are in the crates?"
    check(reg, lot + " Each crate contains 7 books.", {count: 28})
    check(reg, lot + " The crates contain 23 books.", {count: 23})
    check(reg, lot + " Each crate contains 11 books.", {count: None})
    check(reg, lot + " Each crate contains 7 pencils.", {count: None})


def test_payment_participants(reg):
    check(reg, "Four customers each gave Dana a $9 tip because of the extra work.", {
        "Who received the tips?": "Dana", "Who received the bonuses?": None,
        "How much did the customers give Dana in total?": 36,
        "How much did the customers give Lee in total?": None,
    })
    check(reg, "6 of the daughters each gave the librarian an $18 bonus due to the holiday.", {
        "How many daughters gave the librarian a bonus?": 6,
        "How much did the daughters give the librarian in total?": 108,
        "How many daughters gave the doctor a bonus?": None,
    })


def test_credit_ceiling_draw_and_repayments(reg):
    limit = "Dana has a credit limit of $150."
    draw, owed = "How much credit did Dana use?", "How much does Dana still owe?"
    check(reg, limit, {draw: None, owed: None})
    for action, amount in [("the full credit limit", 150), ("$85 of the credit limit", 85)]:
        story = f"{limit} Dana used {action}. Dana repaid $14 and $11."
        check(reg, story, {draw: amount, owed: amount - 25, "How much did Dana repay in total?": 25,
                           "What is Dana's credit limit?": 150, "How much credit did Lee use?": None})
    check(reg, limit + " Dana spent the full credit limit.", {
        draw: None, "How much credit did Dana spend?": 150,
    })
    check(reg, limit + " Dana uses the full credit limit.", {draw: None})
    for invalid in ("Dana used $180 of the credit limit.", "Lee used $70 of the credit limit.",
                    "Dana used $70 of the credit limit. Dana repaid $80.",
                    "Dana used $70 of the credit limit. Dana used the full credit limit."):
        check(reg, f"{limit} {invalid}", {draw: None, owed: None})


def test_parent_share_requires_the_correct_denominator(reg):
    story = "One third of apricots were oversized, and one fifth of oversized apricots were yellow."
    overall = "What fraction of the apricots were yellow?"
    check(reg, story, {"What fraction of the apricots were oversized?": 1 / 3, overall: None})
    check(reg, "One fourth of apricots were yellow.", {overall: 1 / 4})
    check(reg, story + " One fourth of apricots were yellow.", {overall: 1 / 4})
    check(reg, story + " One hundredth of apricots were yellow.", {overall: None})
    check(reg, "One fourth of the apples were red.", {"What fraction of the apples were red?": 1 / 4})


def test_located_roles_and_activities(reg):
    story = "Mira is a teacher at the school in Chicago."
    who = "Who is a teacher at the school in Chicago?"
    check(reg, story, {
        who: "mira", "What is Mira's role at the school?": "teacher",
        "Is Mira a teacher at the school in Chicago?": "yes",
        "Is Mira a teacher at the school in Paris?": None,
        "Who was a teacher at the school in Chicago?": None, "Where does Mira teach?": None,
    })
    check(reg, story + " Lee is a teacher at the school in Chicago.", {who: None})
    check(reg, "Dana and Lee teach at the university.", {
        "Who teaches at the university?": "dana and lee", "Does Lee teach at the university?": "yes",
        "Does Dana teach at the university?": "yes", "Does Mira teach at the university?": None,
        "Who taught at the university?": None,
    })


def test_class_and_reference_scope(reg):
    story = "All teachers have 14 books. All head teachers have 4 more books. Dana is a head teacher."
    check(reg, story, {
        "How many more books does a head teacher have than a teacher?": 4,
        "How many fewer books does a head teacher have than a teacher?": None,
        "How many more books does a head teacher have than a doctor?": None,
    })
    policy = ("All pilot countries are participants. Each participant receives one kit for every million "
              "people it had in 2020. Canada is a pilot country.")
    check(reg, policy, {"How many people did Canada have in 2020?": 38_000_000,
                        "How many people did Canada have in 2010?": None,
                        "How many people did France have in 2020?": None,
                        "What is the population of Canada in 2020?": 38_000_000})


def test_combined_and_proportional_holdings(reg):
    teams = "How many players do both teams have in total?"
    check(reg, "One team has 9 players and the other team has 7 players.", {teams: 16})
    check(reg, "One team has 9 players.", {teams: None})
    check(reg, "Dana has 4 more ribbons than candles and has 6 candles.", {
        "How many ribbons and candles does Dana have in total?": 16,
        "How many candles and ribbons does Dana have in total?": 16,
        "How many candles and pencils does Dana have in total?": None,
    })
    for story in ("Nora has 4 books and 3 pencils.", "Nora has 4 books. Nora has 3 pencils."):
        check(reg, story, {"How many books and pencils does Nora have in total?": 7})
    ratio = "Dana and Lee have apples in the ratio 3:2."
    shares = {"How many apples does Dana have?": 30, "How many apples does Lee have?": 20}
    check(reg, ratio + " Dana and Lee have 50 apples in total.", shares)
    for extra in ("", " Dana and Mira have 50 apples in total.", " Dana and Lee have 51 apples in total."):
        check(reg, ratio + extra, dict.fromkeys(shares))


def test_scheduled_projection_preserves_context(reg):
    schedule = "Dana works for $12 an hour and 10 hours a week."
    plan = (" It's been 3 weeks since she began working. She saved all her money because she wants to "
            "purchase a desk for $160.")
    check(reg, schedule + plan, {"How much does Dana earn in 1 week?": 120,
                                 "How much does Lee earn in 1 week?": None,
                                 "How much does Dana earn in 1 day?": None})


@pytest.mark.parametrize("story,question,value,assumption", [
    ("Priya bakes 12 muffins in 6 minutes.", "How many muffins does Priya bake?", 12, "described-activity-interval"),
    ("Priya bakes 12 muffins in 6 minutes.", "How many minutes does Priya bake?", 6, "described-activity-interval"),
    ("Lee works for $12 an hour and 10 hours a week.", "How much does Lee earn in 1 hour?", 12, "paid-working-time"),
    ("Dana wrote for 20 minutes, took a break, and wrote 4 minutes longer.",
     "How many minutes did Dana write after the break?", 4, "additional-activity-duration"),
    ("Dana wrote for 20 minutes, took a break, and wrote 4 minutes longer.",
     "How many minutes did Dana write in total?", 24, "additional-activity-duration"),
    ("A plan uses 4 pages per 2 books. Lee uses this plan to make 10 books.",
     "How many books does Lee make?", 10, "planned-output"),
])
def test_assumptions_are_scoped_and_confirmable(reg, story, question, value, assumption):
    text = f"{story} {question}"
    answer = solve(text, reg).answer
    assert answer.committed and answer.value == value, answer
    assert [a.id for a in answer.assumptions] == [assumption]
    assert answer.assumptions[0].scope and answer.proof
    ordinary = replace(reg, assumption_reading="ordinary")
    pending = solve(text, ordinary).answer
    assert not pending.committed and pending.clarification
    confirmation = pending.clarification.options[0].id
    assert solve(text, ordinary, interpretation=confirmation).value == value


def test_intervals_plans_and_dates(reg):
    check(reg, "Priya bakes 12 muffins in 6 minutes.", {
        "How many muffins does Priya bake per minute?": 2,
        "How many muffins does Priya bake per hour?": None,
        "How many muffins did Priya bake?": None,
    })
    check(reg, "Dena writes 18 pages in 6 minutes.", {
        "How many pages does Dena write per minute?": 3, "How many pages does Dena write?": 18,
    })
    check(reg, "Dena writes 18 pages every 6 minutes.", {"How many pages does Dena write?": None})
    check(reg, "A train travels 180 meters in 9 seconds.",
          {"How many meters does the train travel per second?": 20})
    check(reg, "A plan uses 4 pages per 2 books. Dana uses this plan to make 10 books.", {
        "How many pages does the plan use per 2 books?": 4,
        "How many pages does the plan use per 3 books?": None,
        "How many books did Dana make?": None,
    })
    age = "Dana was 13 years old in 2018. How old is Dana now?"
    assert not solve(age, reg).answer.committed
    assert solve(age, reg, reference_year=2026).value == 21


def test_material_quotes_do_not_establish_spending(reg):
    quote = "Lee orders 3 kilograms of clay for $6 per kilogram."
    rate = "How much did Lee pay per kilogram of clay?"
    amount = "How much did Lee spend on clay?"
    check(reg, quote, {rate: None, amount: None})
    check(reg, "Lee paid $21 for 3 kilograms of clay.", {
        rate: 7, amount: 21, "How much did Lee pay per kilogram of metal?": None,
        "How much did Lee pay per gram of clay?": None,
    })
    check(reg, "Lee paid $7 per kilogram of clay.", {rate: 7, amount: None})
    check(reg, quote + " Lee paid $21 for 3 kilograms of clay.", {rate: 7, amount: 21})


def test_recipient_counts_are_not_item_quantities(reg):
    sale = "Dana sold pencils to 14 students in June."
    audience = "How many students did Dana sell pencils to in June?"
    check(reg, sale, {audience: 14, "How many students did Dana sell pencils to in July?": None,
                      "How many pencils did Dana sell in June?": None})
    check(reg, "Dana sold 21 pencils to 7 students in June.", {audience: 7})
    check(reg, "Dana sold pencils to 14 students in June. Dana sold pencils to 8 students in June.",
          {audience: None})
    check(reg, sale + " Dana sold pencils to 9 students in July.", {
        audience: 14, "How many students did Dana sell pencils to in July?": 9,
    })


def test_collection_total_requires_confirmed_retention(reg):
    text = ("Dana and Lee collected shells together in Rome yesterday and took home 16 shells total "
            "in Paris today. How many shells did Dana and Lee collect in total?")
    answer = solve(text, reg).answer
    assert not answer.committed and answer.clarification
    scope = answer.clarification.premise_id
    assert solve(text, reg, premise_readings={scope: "complete"}).value == 16
    for reading in ("partial", "unresolved"):
        assert not solve(text, reg, premise_readings={scope: reading}).answer.committed
