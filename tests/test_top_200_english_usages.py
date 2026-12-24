"""Comprehensive end-to-end Top-200 English usage & safety boundary regression suite.

Covers all 6 phases of the Top-200 English audit remediation:
  - Phase 0: Precision gates (deontic/prospective/nonactual verbs, source-ablative
    transfer, approximate/uncertain modifiers, attitude complements, pronoun partitives)
  - Phase 1: Complete top-200 lexicon & inflection coverage
  - Phase 2: Do-support/modal negation, additive 'more', intra-sentence clause anaphora,
    and interior-locative PLACE filtering
  - Phase 3: Everyday arithmetic constructions & ask shapes
  - Phase 4: Safe content-word polysemy & single-sensed closed-class constructions
  - Phase 5: 1st/2nd-person origo discourse, attributed-claim consumer, passive voice,
    WH-questions (Who/Where/Why/How long did it take), direct yes/no logic asks, and
    coordinated copular disjunctive syllogism.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import analyze, solve


@pytest.fixture(scope="module")
def curated():
    return load_project(Path("projects/curated"))


@pytest.fixture(scope="module")
def folio():
    return load_project(Path("projects/folio"))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Phase 0 — source-ablative transfer & partitive pronoun
        ("Tom had 10 apples. Mary took 3 apples from Tom. How many apples does Tom have?", 7.0),
        ("Tom had 10 apples. Mary took 3 apples from Tom. How many apples does Mary have?", 3.0),
        ("Tom had 8 books. Mary borrowed 3 books from Tom. How many books does Tom have?", 5.0),
        ("Tom had 12 apples. He ate half of them. How many apples does Tom have left?", 6.0),
        # Phase 2 — grammar & intra-sentence discourse
        ("Tom had 4 apples. He got 5 more apples. How many apples does Tom have?", 9.0),
        ("Tom bought 10 apples, but he lost 3 apples. How many apples does Tom have?", 7.0),
        ("Tom lost 3 apples, so he bought 5 more apples. How many apples did Tom buy?", 5.0),
        ("Mary works in Rome. On Monday she sold 5 cakes. How many cakes did Mary sell?", 5.0),
        # Phase 3 — everyday arithmetic & ask shapes
        ("Mary had 4 apples. The boy gave Mary 3 apples. How many apples does Mary have?", 7.0),
        ("Tom has no apples. How many apples does Tom have?", 0.0),
        ("Tom does not have any apples. How many apples does Tom have?", 0.0),
        ("Tom and Mary both have 5 books. How many books do they have altogether?", 10.0),
        ("Tom has the same number of books as Mary. Mary has 6 books. How many books does Tom have?", 6.0),
        ("Tom has 4 bags with 5 apples each. How many apples does Tom have?", 20.0),
        ("Tom put 6 peaches in the jar. How many peaches are in the jar?", 6.0),
        ("Tom had 10 apples. He still has 4 apples. How many apples did Tom lose?", 6.0),
        ("Tom had 10 apples. He gave 6 away and kept the rest. How many apples did Tom keep?", 4.0),
        ("Mary had 10 marbles. 4 are red and the other marbles are blue. How many blue marbles does Mary have?", 6.0),
        ("Tom played 4 games on Monday and 5 games on Tuesday. How many games did Tom play?", 9.0),
        ("Tom works 8 hours a day for 5 days. How many hours does Tom work?", 40.0),
        ("Mary divided 12 apples evenly between 3 children. How many apples did each child get?", 4.0),
        ("Tom cut a 12-meter rope into 4 equal pieces. How long is each piece?", 3.0),
        ("Tom had 10 points. His score increased by 5 points. How many points does Tom have?", 15.0),
        ("The yard is 4 meters by 6 meters. What is the area of the yard?", 24.0),
        ("Tom scored 10, 20, and 30 points. What is the mean?", 20.0),
        ("Mary had 8 cups of flour. She used 3 cups of flour. How many cups of flour does Mary have left?", 5.0),
        ("There are 4 boxes. Each box can hold 6 toys. How many toys can the boxes hold?", 24.0),
        ("Mary has 10 apples. 3 of those are red. How many red apples does Mary have?", 3.0),
        ("Mary has 4 apples and 6 oranges. How many apples and oranges does Mary have?", 10.0),
        ("Mary has 4 toy cars and 6 toy soldiers. How many toys does Mary have?", 10.0),
        # Phase 4 — safe polysemy & closed-class constructions
        ("Tom keeps 4 books of his own. How many books does Tom keep?", 4.0),
        ("Tom did 5 chores. How many chores did Tom do?", 5.0),
        ("Mary does 3 puzzles. How many puzzles does Mary do?", 3.0),
        ("Tom had 10 cookies. He ate all the cookies but 3. How many cookies did Tom eat?", 7.0),
        ("Tom had 10 cookies. He ate all the cookies but 3. How many cookies does Tom have left?", 3.0),
        ("What is the mean of 4, 8, and 12?", 8.0),
        # Phase 5.1 — 1st/2nd-person origo-anchored discourse
        ("I have 5 apples. Mary gave me 3 apples. How many apples do I have?", 8.0),
        ("We have 6 books. Tom gave us 2 books. How many books do we have?", 8.0),
        ("You have 4 pens. Mary gave you 3 pens. How many pens do you have?", 7.0),
        # Phase 5.2 — attributed-claim consumer
        ("Mary said that Tom has 6 apples. According to Mary, how many apples does Tom have?", 6.0),
        ("Mary said that she has 6 apples. According to Mary, how many apples does Mary have?", 6.0),
        ("Tom told Mary that Sue has 5 apples. According to Tom, how many apples does Sue have?", 5.0),
        ("Mary reported that Tom has 5 apples. According to Mary, how many apples does Tom have?", 5.0),
        # Phase 5.3 — passive voice, WH questions, expletive "It took"
        ("The city museum was built by Mary. Who built the city museum?", "Mary"),
        ("Mary built the city museum. Who built the city museum?", "Mary"),
        ("Mary was born in Rome. Where was Mary born?", "Rome"),
        ("Mary lives in Rome. Where does Mary live?", "Rome"),
        ("Mary is a doctor who works in Rome. Where does Mary work?", "Rome"),
        ("Tom stayed home because it rained. Why did Tom stay home?", "it rained"),
        ("It took Tom 3 hours to paint the fence. How long did it take Tom to paint the fence?", 3.0),
        # Phase 5.4 — direct yes/no logic asks & coordinated copular disjunctive syllogism
        ("Mary lives in Rome. Does Mary live in Rome?", "yes"),
        ("Mary is a doctor who works in Rome. Does Mary work in Rome?", "yes"),
        ("Tom never eats meat. Does Tom eat meat?", "no"),
        ("All dogs are mammals. Every mammal is an animal. Is every dog an animal?", "yes"),
        ("All dogs are mammals. Every mammal is an animal. Are all dogs animals?", "yes"),
        ("All workers are writers or teachers. Tom is a worker and Tom is not a writer. Is Tom a teacher?", "yes"),
    ],
)
def test_top_200_supported_usages_commit_accurately(curated, text: str, expected):
    res = solve(text, curated.registry)
    assert res.answer.committed, (text, res.answer.reason, res.deficiencies())
    if isinstance(expected, float):
        assert res.answer.value == pytest.approx(expected), (text, res.answer)
    else:
        assert res.answer.value == expected, (text, res.answer)


@pytest.mark.parametrize(
    "text",
    [
        # Phase 0 — nonactual, approximate, and unattributed attitude claims must decline
        "Tom should buy 5 apples. How many apples did Tom buy?",
        "Tom might buy 5 apples. How many apples did Tom buy?",
        "Tom must buy 5 apples. How many apples did Tom buy?",
        "Tom is going to buy 5 apples. How many apples did Tom buy?",
        "Tom tried to buy 5 apples. How many apples did Tom buy?",
        "Tom had to buy 5 apples. How many apples did Tom buy?",
        "Tom has about 10 apples. How many apples does Tom have?",
        "Tom has over 10 apples. How many apples does Tom have?",
        "Tom has around 10 apples. How many apples does Tom have?",
        "Mary said that Tom has 6 apples. How many apples does Tom have?",
        "Mary thinks that Tom has 6 apples. How many apples does Tom have?",
        "Mary reported that Tom has 5 apples. How many apples does Tom have?",
        # Phase 2 — ambiguous two-person pronouns and negated counts must decline
        "Tom did not buy 5 books. How many books did Tom buy?",
        "Tom saw Bob, but he bought 5 apples. How many apples did Tom buy?",
        "Mary visited Sue. On Monday she sold 5 cakes. How many cakes did Mary sell?",
        # Phase 4 — imprecise quantifiers must decline
        "Tom has a lot of apples. How many apples does Tom have?",
        "Tom drank a little milk. How much milk did Tom drink?",
        # Phase 5 — shifted-speaker reported 1st-person, wrong attributed speaker, open-world logic
        "Mary said that I have 5 apples. How many apples do I have?",
        'Mary said "I have 5 apples." How many apples do I have?',
        "Tom told Mary that Sue has 5 apples. According to Mary, how many apples does Sue have?",
        "Tom told Mary that he has 5 apples. According to Tom, how many apples does Tom have?",
        "Mary lives in Paris. Does Mary live in Rome?",
    ],
)
def test_top_200_precision_and_ambiguity_boundaries_decline(curated, text: str):
    res = solve(text, curated.registry)
    assert not res.answer.committed, (text, res.answer)


def test_top_200_words_all_known_in_curated_lexicon(curated):
    reg = curated.registry
    previously_missing = (
        "me", "look", "our", "even", "us", "here", "really", "yes",
        "problem", "great", "include", "world", "system", "hear",
        "seem", "eye", "form", "mammal",
    )
    unknown = [w for w in previously_missing if w not in reg.lexicon]
    assert unknown == []
    # Sanity check that clean sentences with new inflections have zero unknown words.
    for s in (
        "Mary told Tom something great here.",
        "They became really good friends and looked around the world.",
        "The system includes our new form.",
    ):
        r = analyze(s, reg)
        assert not r.unknown_words(), (s, r.unknown_words())


def test_folio_firewall_stays_isolated_from_broad_logic_asks(folio):
    # Broad logic asks added in packs/logic/ must NOT be loaded in projects/folio.
    for text in (
        "Mary lives in Rome. Does Mary live in Rome?",
        "All dogs are mammals. Every mammal is an animal. Is every dog an animal?",
        "The city museum was built by Mary. Who built the city museum?",
    ):
        res = solve(text, folio.registry)
        assert not res.answer.committed, (text, res.answer)


def test_defensive_consumer_guards_direct_probes(curated):
    from rulekit.kernel.consumers import ConsumerContext, dispatch_consumer
    from rulekit.kernel.evaluate import ArithmeticLog
    from rulekit.kernel.facts import FactStore
    from rulekit.kernel.model import Atom, Provenance, Reading

    reg = curated.registry
    empty_q = analyze("", reg)

    # 1. single-entity coordinated pair guard: identical measures must decline
    ctx1 = ConsumerContext(
        query={"entity": "mary", "measure": "apples", "second_measure": "apples"},
        store=FactStore(), reg=reg, premises=(), question=empty_q,
        log=ArithmeticLog(), match=None, ask=None,
    )
    a1 = dispatch_consumer("single-entity", ctx1)
    assert not a1.committed and "distinct measures" in a1.reason

    # 2. single-entity exact_unit_substance guards: rival unit and unresolvable total
    from rulekit.kernel.model import Quantity

    rival_store = FactStore()
    rival_store.admit(Quantity(Provenance(source="t", sentence=0), entity="mary", measure="cup", value=2.0, verb="have", measure_qualifier="flour"))
    rival_store.admit(Quantity(Provenance(source="t", sentence=1), entity="mary", measure="gram", value=50.0, verb="have", measure_qualifier="flour"))
    ctx2 = ConsumerContext(
        query={"entity": "mary", "measure": "cup", "measure_qualifier": "flour", "measure_substance": "flour", "exact_unit_substance": "true"},
        store=rival_store, reg=reg, premises=(), question=empty_q,
        log=ArithmeticLog(), match=None, ask=None,
    )
    a2 = dispatch_consumer("single-entity", ctx2)
    assert not a2.committed and "exact unit" in a2.reason

    unsign_store = FactStore()
    unsign_store.admit(Quantity(Provenance(source="t", sentence=0), entity="mary", measure="cup", value=2.0, verb="have", measure_qualifier="flour"))
    unsign_store.admit(Quantity(Provenance(source="t", sentence=1), entity="mary", measure="cup", value=5.0, verb="see", occurrence=0, measure_qualifier="flour"))
    ctx3 = ConsumerContext(
        query={"entity": "mary", "measure": "cup", "verb": "have", "measure_qualifier": "flour", "measure_substance": "flour", "exact_unit_substance": "true"},
        store=unsign_store, reg=reg, premises=(), question=empty_q,
        log=ArithmeticLog(), match=None, ask=None,
    )
    a3 = dispatch_consumer("single-entity", ctx3)
    assert not a3.committed and "no resolvable total" in a3.reason

    # 3. wh-query unsupported wh_kind guard
    ctx4 = ConsumerContext(
        query={"wh_kind": "unknown_kind", "entity": "mary", "verb": "live"},
        store=FactStore(), reg=reg, premises=(), question=empty_q,
        log=ArithmeticLog(), match=None, ask=None,
    )
    a4 = dispatch_consumer("wh-query", ctx4)
    assert not a4.committed and "unsupported wh_kind" in a4.reason

    # 4. wh-query conflicting store guard
    bad_store = FactStore()
    bad_store.admit(Atom(Provenance(source="t", sentence=0), entity="mary", pred="tall", polarity=True))
    bad_store.admit(Atom(Provenance(source="t", sentence=1), entity="mary", pred="tall", polarity=False))
    ctx5 = ConsumerContext(
        query={"wh_kind": "where_verbal", "entity": "mary", "verb": "live"},
        store=bad_store, reg=reg, premises=(), question=empty_q,
        log=ArithmeticLog(), match=None, ask=None,
    )
    a5 = dispatch_consumer("wh-query", ctx5)
    assert not a5.committed and "conflicting facts" in a5.reason


def test_origo_subject_never_binds_third_person_possessive(curated):
    reg = curated.registry
    # 1st-person subject 'I' must not bind 3rd-person possessive 'his'/'her'
    # and must never crash when accessing .span on synthetic origo units.
    for text in (
        "Tom had a notebook. When I opened his notebook, I found 4 stamps. How many stamps did Tom have?",
        "If I give my sister 3 coins I will have double her coins. How many coins do I have?",
    ):
        res = solve(text, reg)
        assert not res.answer.committed, (text, res.answer)


def test_conjoined_pronoun_or_name_with_possessive_subject_does_not_misfold(curated):
    reg = curated.registry
    # Coordinated subjects ("He and his sister", "Lena and her brother",
    # "He and Tom") must never attribute a collective count solely to the
    # second conjunct.
    for text in (
        "Sam earned 10 tokens. He and his sister together have a total of 25 tokens. How many tokens does Sam's sister have?",
        "Lena and her brother have 12 coins. How many coins does Lena's brother have?",
        "Sam bought 4 pens. He and Maya have 10 pens. How many pens does Maya have?",
    ):
        res = solve(text, reg)
        assert not res.answer.committed, (text, res.answer)

    # Contrast: an earlier clause's direct object before "and his sister"
    # must NOT block the second clause's subject from binding cleanly.
    res = solve(
        "Tom arrived. The bus passed Tom and his sister has 5 apples. How many apples does Tom's sister have?",
        reg,
    )
    assert res.answer.committed and res.answer.value == 5.0, res.answer


