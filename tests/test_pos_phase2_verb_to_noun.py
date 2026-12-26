"""Phase 2 tests: verb->+noun polysemy, monetary heads, and verbal/nominal disambiguation."""
from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import analyze, solve

CURATED = Path("projects/curated")


@pytest.fixture(scope="module")
def curated_reg():
    return load_project(CURATED).registry


@pytest.mark.parametrize(
    "sentence,surface,expected_sense",
    [
        # Nominal vs verbal readings across Phase 2 verb->+noun words
        ("Tom runs.", "runs", "verb"),
        ("Tom runs 5 miles.", "runs", "verb"),
        ("Tom went on 3 runs.", "runs", "noun"),
        ("She walks and runs.", "walks", "verb"),
        ("She walks and runs.", "runs", "verb"),
        ("Mary took 2 long walks.", "walks", "noun"),
        ("Tom got a 50 dollar raise.", "raise", "noun"),
        ("Tom raised 50 dollars.", "raised", "verb"),
        ("Tom paid a 10 dollar charge.", "charge", "noun"),
        ("The store charges 10 dollars.", "charges", "verb"),
        ("Mary received a 25 dollar boost.", "boost", "noun"),
        ("Lina received a 15 dollar cut.", "cut", "noun"),
        ("Tom cut 3 ropes.", "cut", "verb"),
        ("The cake was cut into 8 slices.", "cut", "verb"),
        ("Tom won 4 awards.", "awards", "noun"),
        ("The judge awards 4 prizes.", "awards", "verb"),
        ("Mary placed 3 orders.", "orders", "noun"),
        ("Mary orders 3 pizzas.", "orders", "verb"),
        ("Tom made 2 purchases.", "purchases", "noun"),
        ("Tom purchases 2 hats.", "purchases", "verb"),
        ("Ana finished 6 downloads.", "downloads", "noun"),
        ("The file, 40 megabytes in size, downloads at 5 megabytes per second.", "downloads", "verb"),
        ("Tom accepted the offer.", "offer", "noun"),
        ("They offer 5 tickets.", "offer", "verb"),
        ("Lina watched a play.", "play", "noun"),
        ("The children play soccer.", "play", "verb"),
        ("Omar enjoyed 3 rides.", "rides", "noun"),
        ("Omar walks to town and rides his bike.", "walks", "verb"),
        ("Omar walks to town and rides his bike.", "rides", "verb"),
        ("Lina had 5 wins.", "wins", "noun"),
        ("Lina wins 5 games.", "wins", "verb"),
        ("Tom cast 2 votes.", "votes", "noun"),
        ("Mary votes every year.", "votes", "verb"),
        ("The team made a trade.", "trade", "noun"),
        ("They trade 4 cards.", "trade", "verb"),
        ("Tom had 3 guesses.", "guesses", "noun"),
        ("Mary made 4 requests.", "requests", "noun"),
        ("Lina kept her promise.", "promise", "noun"),
        ("Omar took a quick look.", "look", "noun"),
        ("Lina needs more sleep.", "sleep", "noun"),
        ("The children sleep in beds.", "sleep", "verb"),
        ("Tom took medical leave.", "leave", "noun"),
        ("The tree lost 12 leaves.", "leaves", "noun"),
        ("Tom leaves at noon.", "leaves", "verb"),
        ("The shop sells fresh produce.", "produce", "noun"),
        ("They produce 20 toys.", "produce", "verb"),
        # General disambiguation shapes hardened in Phase 2
        ("6 of the goats stay in their own cage and the remaining goats go into a display cage.", "stay", "verb"),
        ("How many miles did Lina and Omar run in total?", "run", "verb"),
        ("They have to run over the final two days.", "run", "verb"),
        ("Lina had to download files to use for research.", "download", "verb"),
        ("Lina had to download files to use for research.", "use", "verb"),
        ("Omar booked rooms for 12 guests to stay at during the trip.", "stay", "verb"),
        ("Lina manages to hit 1/3 of the targets.", "hit", "verb"),
        ("He paints pictures and sells them at the market.", "paints", "verb"),
        ("He paints pictures and sells them at the market.", "pictures", "noun"),
        ("Lina brought 4 jars, each of which holds 3 cups.", "holds", "verb"),
        ("Omar watched his kids play and practice.", "play", "verb"),
    ],
)
def test_phase2_verb_to_noun_disambiguation(
    curated_reg, sentence: str, surface: str, expected_sense: str
) -> None:
    reading = analyze(sentence, curated_reg)
    defs = reading.deficiencies()
    assert not any("no information" in d.lower() or "ambiguous" in d.lower() for d in defs), (
        f"Unexpected deficiencies for {sentence!r}: {defs}"
    )
    matched = [u for u in reading.units if surface.lower() in u.surface.lower().split()]
    assert matched, f"Surface {surface!r} not found in {[u.surface for u in reading.units]}"
    if any(u.sense() == expected_sense for u in matched):
        return
    pytest.fail(
        f"Expected {surface!r} -> {expected_sense!r} in {sentence!r}, got "
        f"{[(u.surface, u.sense(), u.senses()) for u in matched]}"
    )


def test_phase2_leaves_plural_owned_by_leaf(curated_reg) -> None:
    """Mass noun 'leave' must not hijack 'leaves' away from 'leaf'."""
    assert curated_reg.plural_to_singular.get("leaves") == "leaf"
    res = solve("Tom had 12 leaves. He gave 4 leaves to Mary. How many leaves does Tom have left?", curated_reg)
    assert res.answer.committed and res.answer.value == pytest.approx(8.0)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Tom had 5 books. Mary had 3 books. How many books did Tom and Mary have together?", 8.0),
        ("Lina ran 4 miles. Omar ran 6 miles. How many miles did Lina and Omar run together?", 10.0),
        ("Tom bought 5 hats. Mary bought 3 hats. How many hats did Tom and Mary buy together?", 8.0),
    ],
)
def test_phase2_end_to_end_arithmetic(curated_reg, text: str, expected: float) -> None:
    res = solve(text, curated_reg)
    assert res.answer.committed, f"Expected {expected}, got decline: {res.answer}"
    assert res.answer.value == pytest.approx(expected), f"Expected {expected}, got {res.answer}"
