"""Phase 3 tests: fronted PP adjuncts, discourse connectives, free relatives,
outbound transfers, destructive losses, remove routing, holding preservation,
and bilateral item exchanges."""

from pathlib import Path
import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_candidate
from rulekit.kernel.engine import solve

CURATED = Path("projects/curated")


@pytest.fixture(scope="module")
def curated():
    return load_project(CURATED)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # 3.1 Fronted prepositional adjunct subject exclusion & discourse adverbs
        ("Unlike Tom, Mary has 7 apples. How many apples does Mary have?", 7.0),
        ("Meanwhile, Mary bought 6 apples. How many apples did Mary buy?", 6.0),
        ("Therefore, Tom has 5 apples. How many apples does Tom have?", 5.0),
        ("Moreover, Mary bought 6 apples. How many apples did Mary buy?", 6.0),
        ("Nevertheless, Tom bought 4 apples. How many apples did Tom buy?", 4.0),
        # 3.2 Contrastive whereas
        ("Tom has 5 apples, whereas Mary has 9 apples. How many apples does Mary have?", 9.0),
        # 3.3 Outbound transfers (prepositional + ditransitive)
        ("Tom had 10 books. Tom lent 4 books to Mary. How many books does Tom have?", 6.0),
        ("Tom had 10 books. Tom lent Mary 4 books. How many books does Mary have?", 4.0),
        ("Tom had 10 boxes. Tom delivered 4 boxes to Mary. How many boxes does Tom have?", 6.0),
        ("Tom had 10 dollars. Tom transferred 4 dollars to Mary. How many dollars does Tom have?", 6.0),
        ("Tom had 10 hats. Tom supplied 3 hats to Mary. How many hats does Tom have?", 7.0),
        # 3.3 Destructive losses & remove routing
        ("Tom had 10 toys. He destroyed 3 toys. How many toys does Tom have left?", 7.0),
        ("Tom had 10 dollars. He wasted 3 dollars. How many dollars does Tom have left?", 7.0),
        ("Tom had 10 letters. He burned 3 letters. How many letters does Tom have left?", 7.0),
        ("Tom had 10 apples. He removed 3 apples. How many apples does Tom have left?", 7.0),
        ("Tom had 10 apples. He removed 3 apples. How many apples did Tom remove?", 3.0),
        # 3.3 Non-destructive holding preservation
        ("Tom had 10 chairs. He repaired 3 chairs. How many chairs does Tom have?", 10.0),
        ("Tom had 10 bikes. He fixed 2 bikes. How many bikes does Tom have?", 10.0),
        ("Tom had 10 boxes. He weighed 4 boxes. How many boxes does Tom have?", 10.0),
        ("Tom had 10 ropes. He measured 3 ropes. How many ropes does Tom have?", 10.0),
        ("Tom had 10 cards. He sorted 4 cards. How many cards does Tom have?", 10.0),
        ("Tom had 10 letters. He signed 3 letters. How many letters does Tom have?", 10.0),
        ("Tom had 10 books. He packed 4 books. How many books does Tom have?", 10.0),
        ("Tom had 10 boxes. He lifted 2 boxes. How many boxes does Tom have?", 10.0),
        # 3.3 Bilateral item exchange
        ("Tom had 10 apples. He traded 3 apples for 2 oranges. How many apples does Tom have?", 7.0),
        ("Tom had 10 apples. He traded 3 apples for 2 oranges. How many oranges does Tom have?", 2.0),
        ("Mary had 8 pens. She exchanged 3 pens for 5 books. How many pens does Mary have?", 5.0),
        ("Mary had 8 pens. She exchanged 3 pens for 5 books. How many books does Mary have?", 5.0),
    ],
)
def test_phase3_grammar_and_transfers(curated, text: str, expected: float) -> None:
    res = solve(text, curated.registry)
    assert res.answer.committed, f"declined ({res.answer.reason}) for: {text}"
    assert res.answer.value == pytest.approx(expected), f"got {res.answer.value} for: {text}"


def test_phase3_fronted_pp_and_free_relatives_parse_cleanly(curated) -> None:
    for sent, expected_subj in [
        ("Unlike Tom, Mary has 7 apples.", "Mary"),
        ("Besides Tom, Mary visited the park.", "Mary"),
    ]:
        res = solve(sent, curated.registry)
        rd = res.premises[0]
        verbs = [u for u in rd.units if u.sense() == "verb"]
        assert len(verbs) == 1
        subj_obs = [ob for ob in verbs[0].obligations() if ob.need == "subject"]
        assert len(subj_obs) == 1 and subj_obs[0].met
        assert subj_obs[0].target.surface == expected_subj

    res_whatever = solve("Tom bought whatever book is cheap.", curated.registry)
    rd_w = res_whatever.premises[0]
    ambig_w = [u.surface for u in rd_w.units if len(u.senses()) > 1]
    assert ambig_w == []
    book_unit = next(u for u in rd_w.units if u.surface.casefold() == "book")
    assert book_unit.sense() == "noun"
    whatever_unit = next(u for u in rd_w.units if u.surface.casefold() == "whatever")
    assert all(ob.optional or ob.met for ob in whatever_unit.obligations())

    res_whoever = solve("Whoever wins gets a prize.", curated.registry)
    rd_wh = res_whoever.premises[0]
    whoever_unit = next(u for u in rd_wh.units if u.surface.casefold() == "whoever")
    assert all(ob.optional or ob.met for ob in whoever_unit.obligations())


def test_bilateral_item_exchange_generates_cleanly(curated) -> None:
    cand = generate_candidate(curated, rule_id="arithmetic/bilateral-item-exchange", seed=17)
    assert cand.sentence
    assert cand.target_rule == "arithmetic/bilateral-item-exchange"
