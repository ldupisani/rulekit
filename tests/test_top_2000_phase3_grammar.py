"""Phase 3 tests: Top-2000 polarity, preservation, transfers, exchanges & grammar."""
from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario, generate_candidate
from rulekit.kernel.engine import analyze, solve

CURATED = Path("projects/curated")


@pytest.fixture(scope="module")
def curated_proj():
    return load_project(CURATED)


@pytest.fixture(scope="module")
def curated_reg(curated_proj):
    return curated_proj.registry


@pytest.mark.parametrize(
    "text,expected",
    [
        # Loss / destruction verbs
        ("Tom had 10 apples. He discarded 3 apples. How many apples does Tom have?", 7.0),
        ("Tom had 10 emails. He deleted 3 emails. How many emails does Tom have?", 7.0),
        ("Tom had 10 cups of milk. He spilled 3 cups of milk. How many cups of milk did Tom have?", 7.0),
        ("Tom had 100 dollars. He withdrew 30 dollars. How many dollars does Tom have?", 70.0),
        ("Tom had 100 dollars. He deducted 15 dollars. How many dollars does Tom have?", 85.0),
        # Acquisition & production verbs
        ("Tom had 10 coins. He acquired 4 coins. How many coins does Tom have?", 14.0),
        ("Tom had 10 rings. He inherited 4 rings. How many rings does Tom have?", 14.0),
        ("Tom had 10 chairs. He assembled 4 chairs. How many chairs does Tom have?", 14.0),
        ("Tom had 10 pages. He printed 4 pages. How many pages does Tom have?", 14.0),
        ("Tom had 10 bikes. He manufactured 4 bikes. How many bikes does Tom have?", 14.0),
        ("Tom had 10 shirts. He sewed 4 shirts. How many shirts does Tom have?", 14.0),
        ("Tom had 10 apples. He harvested 4 apples. How many apples does Tom have?", 14.0),
        ("Tom possesses 12 books. How many books does Tom have?", 12.0),
        # Culinary creation (non-raw)
        ("Tom had 10 donuts. He fried 3 donuts. How many donuts does Tom have?", 13.0),
        # Holding-preserving actions (neither + nor -)
        ("Tom had 10 cakes. He decorated 3 cakes. How many cakes does Tom have?", 10.0),
        ("Tom had 10 boxes. He inspected 3 boxes. How many boxes does Tom have?", 10.0),
        ("Tom had 10 cakes. He sliced 3 cakes. How many cakes does Tom have?", 10.0),
        ("Tom had 10 boxes. He loaded 3 boxes. How many boxes does Tom have?", 10.0),
        ("Tom had 10 paintings. He displayed 3 paintings. How many paintings does Tom have?", 10.0),
        ("Tom had 10 gifts. He wrapped 3 gifts. How many gifts does Tom have?", 10.0),
        ("Tom had 10 shirts. He folded 3 shirts. How many shirts does Tom have?", 10.0),
        ("Tom had 10 pies. He froze 3 pies. How many pies does Tom have?", 10.0),
        ("Tom had 10 coins. He hid 3 coins. How many coins does Tom have?", 10.0),
        ("Tom had 10 boxes. He stored 3 boxes. How many boxes does Tom have?", 10.0),
        ("Tom had 10 books. He organized 3 books. How many books does Tom have?", 10.0),
        ("Tom had 10 articles. He edited 3 articles. How many articles does Tom have?", 10.0),
        # Outbound transfers
        ("Tom had 100 dollars. Tom contributed 40 dollars to Mary. How many dollars does Tom have left?", 60.0),
        ("Tom had 10 boxes. Tom shipped 4 boxes to Mary. How many boxes does Tom have left?", 6.0),
        ("Tom had 10 letters. Tom mailed 4 letters to Mary. How many letters does Tom have left?", 6.0),
        ("Tom had 100 dollars. Tom repaid Mary 40 dollars. How many dollars does Tom have left?", 60.0),
        ("Tom had 100 dollars. Tom refunded Mary 25 dollars. How many dollars does Tom have left?", 75.0),
        ("Tom had 100 dollars. Tom reimbursed Mary 20 dollars. How many dollars does Tom have left?", 80.0),
        ("Tom had 10 medals. Tom awarded 3 medals to Mary. How many medals does Mary have?", 3.0),
        ("Tom had 10 tickets. Tom granted 5 tickets to Mary. How many tickets does Mary have?", 5.0),
        ("Tom had 100 dollars. Tom tipped Mary 10 dollars. How many dollars does Tom have left?", 90.0),
        # Inbound source-debit transfer
        ("Mary had 10 books. Tom retrieved 3 books from Mary. How many books does Mary have left?", 7.0),
        # Bilateral exchange
        ("Tom had 10 apples and 5 oranges. He swapped 3 apples for 2 oranges. How many apples does Tom have?", 7.0),
        ("Tom had 10 apples and 5 oranges. He swapped 3 apples for 2 oranges. How many oranges does Tom have?", 7.0),
        # Remaining-holding retention
        ("Tom had 10 apples. He gave 4 away and kept the rest. How many apples did Tom retain?", 6.0),
        ("Tom had 10 apples. He retained 6 apples. How many apples did Tom retain?", 6.0),
        # Contrastive conjunction & fronted PP
        ("Tom has 5 apples, whilst Mary has 9 apples. How many apples does Mary have?", 9.0),
        ("Alongside Tom, Mary has 7 apples. How many apples does Mary have?", 7.0),
        # Standalone possessive pronoun ask
        ("Mary has 8 apples. How many apples are hers?", 8.0),
        # Coordinated weekday content-consumption counts
        ("Tom read 5 books on Monday and 6 books on Friday. How many books did Tom read?", 11.0),
        ("Mira watched 2 movies on Monday and 3 movies on Thursday. How many movies did Mira watch?", 5.0),
    ],
)
def test_phase3_polarity_transfers_and_grammar(curated_reg, text: str, expected: float) -> None:
    res = solve(text, curated_reg)
    assert res.answer.committed, f"Expected {expected}, got decline: {res.answer} (defs={res.deficiencies()})"
    assert res.answer.value == pytest.approx(expected), f"Expected {expected}, got {res.answer}"


@pytest.mark.parametrize(
    "text",
    [
        # Raw ingredient culinary preparation must decline (not +3!)
        "Tom had 10 eggs. He fried 3 eggs. How many eggs does Tom have left?",
        # Ambiguous duplication & non-loss damage must decline
        "Tom had 10 keys. He copied 3 keys. How many keys does Tom have?",
        "Tom had 10 toys. He damaged 3 toys. How many toys does Tom have?",
        # Ambiguous third-person possessive ask with two entities must decline
        "Tom has 5 apples. Mary has 8 apples. How many apples are hers?",
        # Ambiguous standalone retention without remaining/partition phrasing declines
        "Tom had 10 apples. He retained 6 apples. How many apples does Tom have?",
        # Bare deposit without explicit account destination stays neutral (cash vs bank ambiguity)
        "Tom had 100 dollars. He deposited 30 dollars. How many dollars does Tom have?",
        # Non-weekday ('weekend') must not match coordinated-timed-content-counts
        "Tom read 5 books on Monday and 6 books on weekend. How many books did Tom read?",
    ],
)
def test_phase3_decline_boundaries(curated_reg, text: str) -> None:
    res = solve(text, curated_reg)
    assert not res.answer.committed, f"Unexpected commit {res.answer} for: {text}"


@pytest.mark.parametrize(
    "sentence",
    [
        "The red bike is mine and the blue bike is yours.",
        "The big house is ours and the small cabin is theirs.",
        "Tom bought whichever book is cheap.",
    ],
)
def test_phase3_clean_pronoun_declaratives(curated_reg, sentence: str) -> None:
    res = solve(sentence, curated_reg)
    assert not res.deficiencies(), f"Unexpected deficiencies for {sentence!r}: {res.deficiencies()}"


def test_phase3_new_rules_clean_generation(curated_proj) -> None:
    for seed in (1, 17, 29):
        cand = generate_candidate(curated_proj, rule_id="arithmetic/coordinated-timed-content-counts", seed=seed)
        assert cand.target_status == "matched" and cand.clean_reading and not cand.deficiencies, cand
        scen = generate_ask_scenario(
            curated_proj,
            ask_id="ask/how-many-are-possessive-pronoun",
            seed=seed,
            scenario_mode="answerable",
        )
        assert scen.answer["kind"] == "number" and scen.answer["value"] is not None, scen
