"""Standalone questions must still preserve the roles of each observation."""
import pytest

from rulekit.kernel.engine import solve


@pytest.mark.parametrize("opening", [
    "Mira gave 5 books to Nora.", "Mira gave Nora 5 books.",
])
def test_recipient_scopes_event_and_accounting(registry, opening):
    question = " How many books did Mira give to Tova?"
    assert not solve(opening + question, registry).answer.committed
    scene = opening + " Mira gave 2 books to Tova."
    scoped = solve(scene + question, registry)
    assert scoped.value == 2
    resolution = next(o for o in scoped.log.journal.observations if o.source == "ask/reference-person")
    assert resolution.outcome == "bound" and resolution.winner == "tova"
    assert len(resolution.candidates) == 2
    assert solve(scene + " How many books did Mira give Nora?", registry).value == 5
    assert solve(scene + " How many books did Mira give?", registry).value == 7
    assert not solve(scene + " How many books did Mira give to Tova yesterday?", registry).answer.committed


def test_recipient_is_a_participant(registry):
    text = "Nora sold 4 pens to the student. How many pens did Nora sell to the student?"
    assert solve(text, registry).value == 4
    assert not solve(text.replace("the student?", "the teacher?"), registry).answer.committed


def test_unresolved_receipt_source_never_returns_the_total(registry):
    story = "Mira gave Nora 5 books. Lee gave Nora 4 books. "
    assert solve(story + "How many books did Nora receive?", registry).value == 9
    for source in ("Dana", "Nora", "Mira and Dana"):
        question = f"How many books did Nora receive from {source}?"
        assert not solve(story + question, registry).answer.committed
    assert not solve("Nora received 8 books. How many books did Nora receive from Mira?", registry).answer.committed


@pytest.mark.parametrize("story", [
    "Mira gave Nora 5 books. Nora received 4 books.",  # the second receipt could be from Mira
    "Mira gave Nora 5 books. Nora got 4 books.",
    "Mira gave Nora 5 pens. Lee gave Nora 4 books.",
    "Mira gave Dana 5 books. Lee gave Nora 4 books.",
    "Mira lost 5 books. Nora received 5 books.",  # matching values cannot link distinct predicates
])
def test_receipt_requires_grounded_source_on_the_requested_event(registry, story):
    assert not solve(story + " How many books did Nora receive from Mira?", registry).answer.committed


def test_source_selects_all_and_only_incoming_occurrences(registry):
    scene = ("Mira gave Nora 5 books. Mira gave Nora 5 books. Mira sold 3 books to Nora. "
             "Lee gave Nora 4 books. Mira gave Dana 2 books. Nora gave Mira 6 books. Mira gave Nora 7 pens. ")
    received = solve(scene + "How many books did Nora get from Mira?", registry)
    assert received.value == 13
    resolution = next(o for o in received.log.journal.observations if o.source == "ask/reference-person")
    assert resolution.winner == "mira" and len(resolution.candidates) == 2
    assert sorted((d.outcome, d.row.quantity.value) for d in received.log.event_scope.decisions) == [
        ("excluded", 4), ("included", 3), ("included", 5), ("included", 5),
    ]
    assert solve(scene + "How many books did Nora receive?", registry).value == 17
    assert solve(scene + "How many books did Mira give to Nora?", registry).value == 10
    assert solve(scene + "How many books did Mira sell to Nora?", registry).value == 3
    assert not solve(scene + "How many books did Nora receive from Mira yesterday?", registry).answer.committed
    assert not solve(scene + "How many red books did Nora receive from Mira?", registry).answer.committed


def test_inbound_source_is_local_to_one_transfer(registry):
    scene = "Nora received 4 books from Mira. Nora received 4 books from Lee. "
    assert solve(scene + "How many books did Nora receive from Lee?", registry).value == 4
    assert not solve(scene + "How many books did Nora receive from Dana?", registry).answer.committed


@pytest.mark.parametrize("clause", ["{} gave Nora {} books.", "Nora received {1} books from {0}."])
def test_source_keeps_the_participant_identity(registry, clause):
    question = " How many books did Nora receive from "
    scene = clause.format("Mira's teacher", 5) + " " + clause.format("Lee's teacher", 4)
    assert solve(scene + question + "Mira's teacher?", registry).value == 5
    assert not solve(scene + question + "the teacher?", registry).answer.committed
    anonymous = clause.format("a teacher", 5)
    anonymous = anonymous[0].upper() + anonymous[1:]
    assert not solve(f"{anonymous} {anonymous}" + question + "the teacher?", registry).answer.committed


@pytest.mark.parametrize("story,item,who,amounts", [
    ("Mira gave Nora 5 books. Lee gave Nora 4 books.", "books", "Nora", {"Mira": 5, "Lee": 4}),
    ("Dana gave 7 pencils to Lee. Nora gave 2 pencils to Lee.", "pencils", "Lee", {"Dana": 7, "Nora": 2}),
    ("Nora received 5 books from Mira. Nora received 4 books from Lee.", "books", "Nora", {"Mira": 5, "Lee": 4}),
])
def test_source_restricts_receipt_occurrences(registry, story, item, who, amounts):
    text = f"{story} How many {item} did {who} receive"
    assert solve(text + "?", registry).value == sum(amounts.values())
    for source, amount in amounts.items():
        result = solve(f"{text} from {source}?", registry, retain_ask=True)
        assert result.matched_ask(registry)[0].id == "ask/transfer-count-from-source"
        assert result.value == amount, result.answer.reason
        assert [d.row.quantity.value for d in result.log.event_scope.decisions if d.outcome == "included"] == [amount]
        assert not solve(f"{text} from {source}?", registry.without_ask("ask/transfer-count-from-source")).answer.committed


@pytest.mark.parametrize("count,price", [(3, 2), (4, 2), (3, 5)])
def test_unit_quote_does_not_scale_with_lot(registry, count, price):
    p = f"Nora buys {count} books for ${price} each. "
    assert solve(p + "How much does a book cost?", registry).value == price
    assert solve(p + "How much do the books cost?", registry).value == count * price


@pytest.mark.parametrize("clause,question,amount", [
    ("The senior receives 1 milliliter of sugar.", "How many milliliters of sugar did the senior receive?", 1),
    ("The senior receives 3 kilograms of flour.", "How many kilograms of flour did the senior receive?", 3),
    ("Nora received 6 meters of silk.", "How many meters of silk did Nora receive?", 6),
    ("Nora orders 2 kilograms of metal for $4 per kilogram.", "How many kilograms of metal did Nora order?", 2),
    ("Mira bought 2 liters of milk.", "How many liters of milk did Mira buy?", 2),
    ("Mira received 4 liters of water.", "How many milliliters of water did Mira receive?", 4000),
    ("The tank held 20 liters of water.", "How many liters of water did the tank hold?", 20),
    ("Mira poured 5 liters of water into the tank.", "How many liters of water did Mira pour into the tank?", 5),
])
def test_stated_measure_preserves_evidence(registry, clause, question, amount):
    result = solve(f"{clause} {question}", registry)
    assert result.value == amount
    fact, = result.answer.proof.steps[0].evidence
    assert fact.provenance.attribution.predicate
    assert fact in result.store.facts


@pytest.mark.parametrize("requested", [
    "liters of water did Mira receive", "grams of milk did Mira receive",
    "liters of milk did Nora receive", "liters of milk did Mira buy",
    "liters of milk did Mira receive yesterday",
])
def test_wrong_measure_scope(registry, requested):
    assert not solve(f"Mira received 3 liters of milk. How many {requested}?", registry).answer.committed


def test_measurement_requires_a_unique_event(registry):
    p = "Mira received 3 liters of milk. "
    q = "How many liters of milk did Mira receive?"
    assert solve(p + "Nora received 2 liters of milk. " + q, registry).value == 3
    assert not solve(p + p + q, registry).answer.committed
    assert not solve(p + "Mira received 2 liters of milk. " + q, registry).answer.committed


@pytest.mark.parametrize("premise,ask,value", [
    ("Nora needs 20 books.", "How many books does Nora need?", 20),
    ("Nora requires 8 pens.", "How many pens does Nora require?", 8),
    ("Lena wants to collect 30 stamps.", "How many stamps does Lena want to collect?", 30),
    ("Tess needs 8 grams of sugar.", "How many grams of sugar does Tess need?", 8),
    ("Mira requires 5 cups of water and twice as many cups of flour as cups of water.",
     "How many cups of water does Mira require?", 5),
    ("Mira has a budget of $100.", "What is Mira's budget?", 100),
    ("With a budget of $180, Mira shopped online.", "What was Mira's budget?", 180),
    ("Nora started with 90 marbles.", "How many marbles did Nora have originally?", 90),
])
def test_read_target_without_reconstructing_it(registry, premise, ask, value):
    assert solve(premise + " " + ask, registry).value == value


@pytest.mark.parametrize("text", [
    "Nora needs 20 books. How many books does Nora have?",
    "Nora needs 20 books. How many more books does Nora need?",
    "Lena wants to collect 30 stamps. How many stamps did Lena collect?",
    "Lena wants to collect 30 stamps. How many stamps does Lena want to buy?",
    "Tess needs 8 grams of sugar. How many grams of salt does Tess need?",
    "Mira has a budget of $100. What is Nora's budget?",
    "Mira has a budget of $100 per month. What is Mira's budget?",
])
def test_target_boundary(registry, text):
    assert not solve(text, registry).answer.committed


@pytest.mark.parametrize("text,expected", [
    ("Mira has 5 more apples than Nora. How many more apples does Mira have than Nora?", 5),
    ("Mira buys 5 more apples than Nora. How many fewer apples does Nora buy than Mira?", 5),
    ("Mira has twice as many apples as Nora. How many times as many apples does Mira have as Nora?", 2),
    ("Nora is 4 years older than Mira. How many years older is Nora than Mira?", 4),
    ("Mira and Nora have apples in the ratio 3:2. What is the ratio of Nora's apples to Mira's apples?", "2:3"),
    ("The ratio of Dena's albums to Mary's albums was 3:2. What was the ratio of Dena's albums to Mary's albums?", "3:2"),
    ("Sam ate 1/4 of the eggs. What fraction of the eggs did Sam eat?", 0.25),
    ("Sam ate 1/4 of the eggs. What percentage of the eggs did Sam eat?", 25),
    ("Nora downloaded 300 files and deleted 60% of them. What percentage of the files did Nora delete?", 60),
    ("Alloy in the tray has 12% tin contents by weight. What percentage of the alloy is tin?", 12),
    ("25% of the stars are visible and the rest are hidden. What percent of the stars are visible?", 25),
    ("Nora practices 45 minutes a day. How many minutes does Nora practice per day?", 45),
    ("Nora practices the piano for 10 minutes a day and the guitar for twice as long. How many minutes a day does Nora practice the piano?", 10),
    ("Nora gets a 20% discount. What percentage discount does Nora get?", 20),
])
def test_stated_relationship(registry, text, expected):
    assert solve(text, registry).value == expected


@pytest.mark.parametrize("text", [
    "Mira has 5 more apples than Nora. How many more apples does Nora have than Mira?",
    "Mira has 5 more apples than Nora. How many apples does Mira have?",
    "Mira and Nora have apples in the ratio 3:2. What is the ratio of Nora's books to Mira's books?",
    "Sam ate 1/4 of the eggs. How many eggs did Sam eat?",
    "Sam ate 1/4 of the eggs. What fraction of the eggs did Mira eat?",
    "Nora practices 45 minutes a day. How many minutes does Nora practice per week?",
    "Nora gets a 20% discount. What percentage discount does Mira get?",
    "25% of the stars are visible and the rest are hidden. What percent of the coins are visible?",
    "Alloy in the tray has 12% tin contents by weight. What percentage of the alloy is tin by volume?",
])
def test_no_implied_total_or_changed_relation(registry, text):
    assert not solve(text, registry).answer.committed


@pytest.mark.parametrize("text,value", [
    ("Mira bought a hat for $30. How much did Mira pay for the hat?", 30),
    ("Mira bought a hat for $30. Mira bought a book for $7. How much did Mira pay for the hat?", 30),
    ("Mira bought a hat for $13. How much did Mira pay for the shoes?", None),
    ("Mira bought a hat for $30. How much did Nora pay for the hat?", None),
    ("There are 8 red apples. How many red apples are there?", 8),
    ("There are 8 apples. How many red apples are there?", None),
    ("There are 8 apples. 3 of them are red. How many red apples are there?", 3),
    ("There are 14 marbles. How many marbles are there in total?", 14),
    ("Mira has 14 marbles. How many marbles are there in total?", None),
    ("Mira has 14 marbles. There are 14 marbles. How many marbles are there in total?", None),
])
def test_strict_ask_needs_matching_evidence(registry, text, value):
    result = solve(text, registry)
    assert result.value == value
    assert result.answer.committed == (value is not None)


@pytest.mark.parametrize("scene,question,answer", [
    ("Mira gave Nora 5 books.", "Who received the books?", "Nora"),
    ("Mira gave Nora 5 books.", "Who gave the books?", "Mira"),
    ("Mira gave 5 books to Nora. Mira gave 4 books to Mary.", "Who received the books?", None),
    ("Mira gave 5 books to Nora.", "How many books did Mira give for Mary?", None),
    ("Mira shared money between Aven and Bira.", "Who shared the money?", "Mira"),
    ("The owner met Aven. The owner met John.", "Who did the owner meet?", None),
    ("The owner met Aven. The teacher met Mary.", "Who did the teacher meet?", "mary"),
    ("Nora walked to and from school twice a week.", "How often does Nora walk to work?", None),
    ("Nora rode her bike to and from school twice a week.", "How often does Nora walk to school?", None),
    ("Nora was a teacher for 8 years.", "How many years was Nora a clerk?", None),
    ("Nora practices for 45 minutes.", "How long does Mira practice?", None),
    ("The clerk bakes for 80 days longer than the buyer.",
     "How many days shorter does the clerk bake than the buyer?", None),
    ("The tank is 2 feet long, 3 feet wide, and 4 feet high.", "How many inches wide is the tank?", 36),
    ("Mira is 20 inches tall.", "How wide is Mira?", None),
    ("My school is 8 kilometers away.", "How many kilometers away is your school?", None),
    ("Dena's batches arrived at dusk.", "When did Aven's batches arrive?", None),
    ("Dena's batches arrived.", "When did Dena's batches arrive?", None),
    ("Cato's first name was Cato.", "What was Cato's last name?", None),
    ("Two teachers and two students.", "How many buyers were in the group?", None),
    ("Ezra bought 2 bags of books for $3 per bag.", "How many bags of pens did Ezra buy?", None),
    ("The first piece was one-fifth the size of the second piece.",
     "What fraction of the first piece is the second piece?", None),
    ("There is a discount of 20% on additional books if you buy more than 6.",
     "What is the discount on additional pens?", None),
])
def test_explicit_circumstances(registry, scene, question, answer):
    result = solve(f"{scene} {question}", registry)
    assert result.value == answer
    assert result.answer.committed == (answer is not None)


@pytest.mark.parametrize("question,answer", [
    ("Why did the customers give Lee a tip?", "the extra work"),
    ("Why did the customers give Mira a tip?", None),
    ("Why did the teachers give Lee a tip?", None),
    ("How much did each customer give Lee?", 10),
    ("How much did each customer give Mira?", None),
])
def test_explanation_stays_with_its_transfer(registry, question, answer):
    scene = "Three customers each gave Lee a $10 tip because of the extra work. "
    assert solve(scene + question, registry).value == answer


def test_explicit_axis_and_projected_measure_have_distinct_support(registry):
    premise = "Mira is 20 inches tall. "
    assert solve(premise + "How many inches tall is Mira?", registry).value == 20
    assert not solve(premise + "How many inches wide is Mira?", registry).answer.committed
    relation = "Nora is 4 inches taller than Mira. "
    assert solve(premise + relation + "How many inches tall is Nora?", registry).value == 24


@pytest.mark.parametrize("text", [
    "Sam ate 1/4 of the eggs. What fraction of the red eggs did Sam eat?",
    "Mira has 8 red apples. How many red apples are there?",
    "Mira has 8 red apples. Nora has 5 green apples. How many red apples are there?",
    "Mira gave Nora 5 red books. Who received the blue books?",
])
def test_explicit_scope_cannot_be_dropped_or_invented(registry, text):
    assert not solve(text, registry).answer.committed


def test_stated_amount_and_projection_keep_their_own_operands(registry):
    text = "Mira received 4 liters of water. Mira used 1 liter of water. "
    assert solve(text + "How many liters of water did Mira receive?", registry).value == 4
    assert solve(text + "How many liters of water did Mira use?", registry).value == 1
    output = "Nora writes a 3-page letter to 4 friends twice a week. "
    assert solve(output + "How many pages does Nora write a year?", registry).value == 1248
