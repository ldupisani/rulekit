"""Phase 1 tests: noun->+verb polysemy, compound-NP disambiguation, and precision guards."""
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
        # Nominal vs verbal readings across core Phase 1 noun->+verb words
        ("The room seats 20 people.", "seats", "verb"),
        ("The hall has 20 seats.", "seats", "noun"),
        ("The hall houses 12 horses.", "houses", "verb"),
        ("The street has 12 houses.", "houses", "noun"),
        ("Tom watered 6 plants.", "watered", "verb"),
        ("Tom drank 2 cups of water.", "water", "noun"),
        ("Mary boxed 12 cookies.", "boxed", "verb"),
        ("Tom opened the jewelry box.", "box", "noun"),
        ("The jewelry box is red.", "box", "noun"),
        ("Mary went to the candy store.", "store", "noun"),
        ("Tom shopped at the home goods store.", "store", "noun"),
        ("They store 10 crates there.", "store", "verb"),
        ("Tom bagged 8 lemons.", "bagged", "verb"),
        ("Mary carried a paper bag.", "bag", "noun"),
        ("Tom packaged 15 gifts.", "packaged", "verb"),
        ("Mary piled 10 bricks.", "piled", "verb"),
        ("Tom timed the race.", "timed", "verb"),
        ("Mary numbered 5 pages.", "numbered", "verb"),
        ("Tom named the puppy.", "named", "verb"),
        ("Mary listed 4 items.", "listed", "verb"),
        ("Tom graded 12 essays.", "graded", "verb"),
        ("Mary scheduled 3 meetings.", "scheduled", "verb"),
        ("Tom priced the lamp at 35 dollars.", "priced", "verb"),
        ("The store discounted the coat by 10 dollars.", "discounted", "verb"),
        ("Tom loaned 20 dollars to Mary.", "loaned", "verb"),
        ("Tom gifted 5 books to Ana.", "gifted", "verb"),
        ("Tom pocketed 15 dollars.", "pocketed", "verb"),
        ("Mary lit 4 candles.", "lit", "verb"),
        ("The light is bright.", "light", "noun"),
        ("The box is light.", "light", "adjective"),
        ("Tom strung 8 beads.", "strung", "verb"),
        ("Mary rang the bell.", "rang", "verb"),
        ("Tom sped down the road.", "sped", "verb"),
        ("The dog sprang over the fence.", "sprang", "verb"),
        ("Tom ironed 3 shirts.", "ironed", "verb"),
        ("Mary backed the plan.", "backed", "verb"),
        ("Tom topped the cake with sugar.", "topped", "verb"),
        ("The bell sounds loud.", "sounds", "verb"),
        ("Tom heard a loud sound.", "sound", "noun"),
        ("The argument is sound.", "sound", "adjective"),
        ("They base the fee on weight.", "base", "verb"),
        ("Tom starred in 2 films.", "starred", "verb"),
        ("A bright star appeared above the hill.", "star", "noun"),
        ("Star walked to school.", "Star", "name"),
        ("Nora's garden has 5 roses.", "garden", "noun"),
        ("Nora gardens every weekend.", "gardens", "verb"),
        ("Tom camped by the river.", "camped", "verb"),
        ("Mary filmed 3 movies.", "filmed", "verb"),
        ("Tom mapped the island.", "mapped", "verb"),
        ("Mary charted the progress.", "charted", "verb"),
        ("Tom witnessed the event.", "witnessed", "verb"),
        ("Mary smiled quietly.", "smiled", "verb"),
        ("Tom waved at Ana.", "waved", "verb"),
        ("The company staffed 5 offices.", "staffed", "verb"),
        ("Tom painted the table.", "table", "noun"),
        ("Tom saw the cat jump.", "jump", "verb"),
        # General disambiguation shapes for newly polysemous nouns/verbs
        ("Lina received a 15% discount on the coat.", "discount", "noun"),
        ("Omar has 30% more crates than Lina.", "crates", "noun"),
        ("The soup is 25% salt.", "salt", "noun"),
        ("Lina has 14 copper bands.", "bands", "noun"),
        ("Omar has 4 fewer copper bands than Lina.", "bands", "noun"),
        ("How many copper bands does Lina have?", "bands", "noun"),
        ("The steel bars cost $8 each.", "bars", "noun"),
        ("Omar sold twice the number of steel bars that Lina sold.", "bars", "noun"),
        ("Lina baked cookies for peanut butter muffins.", "butter", "noun"),
        ("Omar kept 120 pumpkin seeds in a jar.", "seeds", "noun"),
        ("Lina wants some salt to season her soup.", "salt", "noun"),
        ("Lina wants some salt to season her soup.", "season", "verb"),
        ("The engine needs some oil before noon.", "oil", "noun"),
        ("A fox spends its time chasing mice.", "time", "noun"),
        ("How much will her balance be after two weeks?", "balance", "noun"),
        ("A club whose number of players was 12 won the prize.", "number", "noun"),
        ("Omar earns $15 an hour cleaning rooms.", "rooms", "noun"),
        ("The lamp emits light at 450 nm.", "light", "noun"),
        ("Lina can sell water for $3 per liter.", "water", "noun"),
        ("Energy is transferred as heat to a metal block.", "heat", "noun"),
        ("Lina plans to buy new pairs of boots.", "pairs", "noun"),
        ("Omar bought soup for $4, butter for $5, and tea for $3.", "butter", "noun"),
        ("Lina ordered ground pork from the butcher.", "ground", "noun"),
    ],
)
def test_phase1_noun_to_verb_disambiguation(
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


@pytest.mark.parametrize(
    "text,expected",
    [
        # Newly verbalized transfer_out & acquire verbs
        ("Tom had 100 dollars. Tom loaned 20 dollars to Mary. How many dollars does Tom have left?", 80.0),
        ("Mary had 10 dollars. Tom loaned 20 dollars to Mary. How many dollars does Mary have?", 30.0),
        ("Tom had 12 books. Tom gifted 5 books to Ana. How many books does Tom have left?", 7.0),
        ("Tom had 25 dollars. Tom pocketed 15 dollars. How many dollars does Tom have?", 40.0),
        # Newly verbalized holding-preserving actions never double-count holdings
        ("Tom had 12 cookies. Tom boxed 5 cookies. How many cookies does Tom have?", 12.0),
        ("Tom had 10 apples. Tom bagged 4 apples. How many apples does Tom have?", 10.0),
        ("Tom had 8 gifts. Tom packaged 3 gifts. How many gifts does Tom have?", 8.0),
        ("Tom had 10 books. Tom listed 4 books. How many books does Tom have?", 10.0),
        ("Tom had 6 plants. Tom watered 6 plants. How many plants does Tom have?", 6.0),
        ("Tom had 9 shirts. Tom ironed 4 shirts. How many shirts does Tom have?", 9.0),
    ],
)
def test_phase1_semantic_arithmetic(curated_reg, text: str, expected: float) -> None:
    res = solve(text, curated_reg)
    assert res.answer.committed, f"Expected {expected}, got decline: {res.answer}"
    assert res.answer.value == pytest.approx(expected), f"Expected {expected}, got {res.answer}"


@pytest.mark.parametrize(
    "text",
    [
        # Attitude / non-actual / control verbs newly verbalized from nouns must decline
        ("Tom questioned whether Mary has 5 apples. How many apples does Mary have?"),
        ("Tom projected that Mary has 8 books. How many books does Mary have?"),
        ("Tom sensed that Mary has 6 coins. How many coins does Mary have?"),
        ("Tom risked buying 5 hats. How many hats did Tom buy?"),
        ("Tom scheduled buying 4 shirts. How many shirts did Tom buy?"),
        ("Tom forced Mary to buy 3 coats. How many coats did Mary buy?"),
        ("Tom pressured Mary to sell 5 cups. How many cups did Mary sell?"),
        # Uncounted quantity mutations must decline rather than commit stale balances
        ("Tom had 50 dollars. Tom's balance scaled. How many dollars does Tom have?"),
        ("Tom had 50 dollars. Tom discounted his balance. How many dollars does Tom have?"),
        ("Tom had 50 dollars. Tom limited his balance. How many dollars does Tom have?"),
        # Existing multiplier 'times' untouched
        ("Mary has 3 times as many apples as Tom. How many apples does Mary have?"),
    ],
)
def test_phase1_precision_decline_boundaries(curated_reg, text: str) -> None:
    res = solve(text, curated_reg)
    assert not res.answer.committed, f"Unexpected commit {res.answer} for: {text}"
