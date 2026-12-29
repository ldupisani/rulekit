"""Phase 0 precision gates for the Top-6000 English expansion.

SYNTHETIC ONLY (constitution rule 3): invented everyday sentences covering all
8 architectural live P0 failure families identified in the Top-6000 audit:
1. stated-axis dimension mutation guard (intransitive & transitive)
2. income_resource_noun monetary-head evaporation & currency-qualifier backstop
3. systemic non-actual gerund governors (keeping factive regret/hate factive)
4. systemic clausal-attitude / reporting that-clauses (keeping confirm factive)
5. structural from-<Owner> source-debit guard on acquire / extraction verbs
6. definite & existential defect/spoilage holding invalidation (respecting negation)
7. intransitive destruction / loss verbs invalidating holdings
8. uncategorized subordinator 'insofar' + sentence-initial subordinators + 'sans'/'nigh'
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def curated_reg():
    return load_project(ROOT / "projects" / "curated").registry


@pytest.mark.parametrize(
    "text",
    [
        # 1. stated-axis dimension mutations (intransitive & transitive)
        "The rope is 10 meters long. The rope shrank. How long is the rope?",
        "The rope is 10 meters long. The rope grew. How long is the rope?",
        "The rope is 10 meters long. The rope expanded. How long is the rope?",
        "The rope is 10 meters long. The rope contracted. How long is the rope?",
        "The rope is 10 meters long. The rope lengthened. How long is the rope?",
        "The rope is 10 meters long. The rope shortened. How long is the rope?",
        "The rope is 10 meters long. The rope stretched. How long is the rope?",
        "The rope is 10 meters long. The rope elongated. How long is the rope?",
        "The rope is 10 meters long. The rope extended. How long is the rope?",
        "The rope is 10 meters long. The rope doubled. How long is the rope?",
        "The rope is 10 meters long. The rope halved. How long is the rope?",
        "The road is 10 meters wide. The road widened. How wide is the road?",
        "The road is 10 meters wide. The road broadened. How wide is the road?",
        "The rope is 10 meters long. Tom lengthened the rope. How long is the rope?",
        "The rope is 10 meters long. Tom shortened the rope. How long is the rope?",
        # 3. Non-actual gerund governors
        "Tom considered buying 5 books. How many books did Tom buy?",
        "Tom imagined buying 5 books. How many books did Tom buy?",
        "Tom pictured buying 5 books. How many books did Tom buy?",
        "Tom fancied buying 5 books. How many books did Tom buy?",
        "Tom planned buying 5 books. How many books did Tom buy?",
        "Tom attempted buying 5 books. How many books did Tom buy?",
        "Tom tried buying 5 books. How many books did Tom buy?",
        "Tom suggested buying 5 books. How many books did Tom buy?",
        "Tom advised buying 5 books. How many books did Tom buy?",
        "Tom forbade buying 5 books. How many books did Tom buy?",
        "Tom banned buying 5 books. How many books did Tom buy?",
        "Tom prohibited buying 5 books. How many books did Tom buy?",
        "Tom barred buying 5 books. How many books did Tom buy?",
        "Tom blocked buying 5 books. How many books did Tom buy?",
        "Tom canceled buying 5 books. How many books did Tom buy?",
        "Tom missed buying 5 books. How many books did Tom buy?",
        "Tom forwent buying 5 books. How many books did Tom buy?",
        "Tom pondered buying 5 books. How many books did Tom buy?",
        "Tom protested buying 5 books. How many books did Tom buy?",
        "Tom is protesting buying 5 books. How many books did Tom buy?",
        "Mary curbed buying 5 books. How many books did Mary buy?",
        "The town disallowed selling 5 tickets. How many tickets did the town sell?",
        "Tom shunned buying 5 books. How many books did Tom buy?",
        "Tom waived paying 20 dollars. How many dollars did Tom pay?",
        "Tom discouraged buying 5 books. How many books did Tom buy?",
        "Tom opposed buying 5 books. How many books did Tom buy?",
        "Tom rejected buying 5 books. How many books did Tom buy?",
        "Tom denied buying 5 books. How many books did Tom buy?",
        "Tom prevented buying 5 books. How many books did Tom buy?",
        "Tom restricted buying 5 books. How many books did Tom buy?",
        "Tom limited buying 5 books. How many books did Tom buy?",
        "Tom hindered buying 5 books. How many books did Tom buy?",
        "Tom thwarted buying 5 books. How many books did Tom buy?",
        # 4. Clausal-attitude & reported speech that-clauses
        "Mary hoped that Tom has 6 apples. How many apples does Tom have?",
        "Mary wished that Tom has 6 apples. How many apples does Tom have?",
        "Mary vowed that Tom has 6 apples. How many apples does Tom have?",
        "Mary threatened that Tom has 6 apples. How many apples does Tom have?",
        "Mary anticipated that Tom has 6 apples. How many apples does Tom have?",
        "Mary proposed that Tom has 6 apples. How many apples does Tom have?",
        "Mary fabricated that Tom paid 20 dollars. How many dollars did Tom pay?",
        "Mary warned that Tom lost 4 coins. How many coins did Tom lose?",
        "Mary agreed that Tom has 6 apples. How many apples does Tom have?",
        "Mary agrees that Tom has 6 apples. How many apples does Tom have?",
        "Mary mentioned that Tom has 6 apples. How many apples does Tom have?",
        "Mary stated that Tom has 6 apples. How many apples does Tom have?",
        "Mary maintained that Tom has 6 apples. How many apples does Tom have?",
        "Mary admitted that Tom has 6 apples. How many apples does Tom have?",
        "Mary acknowledged that Tom has 6 apples. How many apples does Tom have?",
        "Mary remembered that Tom has 6 apples. How many apples does Tom have?",
        # 5. Uncounted / unlinked source-debit ('from Tom')
        "Tom had 10 trucks. The army procured 3 trucks from Tom. How many trucks does Tom have?",
        "Tom had 10 trucks. The army fetched 3 trucks from Tom. How many trucks does Tom have?",
        "Tom had 10 trucks. The army salvaged 3 trucks from Tom. How many trucks does Tom have?",
        "Tom had 10 trucks. The army reclaimed 3 trucks from Tom. How many trucks does Tom have?",
        "Tom had 10 trucks. The army pulled 3 trucks from Tom. How many trucks does Tom have?",
        # 6. Definite & existential defect/spoilage holding invalidation
        "Tom had 10 plates. Some plates are broken. How many plates does Tom have?",
        "Tom had 10 plates. Some plates are damaged. How many plates does Tom have?",
        "Tom had 10 plates. Some plates are worn. How many plates does Tom have?",
        "Tom had 10 plates. Some plates are shattered. How many plates does Tom have?",
        "Tom had 10 plates. Some plates are ruined. How many plates does Tom have?",
        "Tom had 10 plates. Some plates are scratched. How many plates does Tom have?",
        "Tom had 10 plates. Some plates are stained. How many plates does Tom have?",
        "Tom had 10 plates. Some plates are corroded. How many plates does Tom have?",
        "Tom had 10 plates. Some plates are wilted. How many plates does Tom have?",
        "Tom had 10 plates. Some plates are rusty. How many plates does Tom have?",
        "Tom had 10 plates. The plates are broken. How many plates does Tom have?",
        "Tom had 10 plates. The plates are damaged. How many plates does Tom have?",
        "Tom had 10 plates. The plates are rotten. How many plates does Tom have?",
        "Tom had 10 plates. The plates are defective. How many plates does Tom have?",
        "Tom had 10 plates. The plates are expired. How many plates does Tom have?",
        "Tom had 10 plates. The plates are cracked. How many plates does Tom have?",
        # 7. Intransitive destruction & loss verbs
        "Tom had 10 cookies. Some cookies crumbled. How many cookies does Tom have?",
        "Tom had 10 pills. Some pills dissolved. How many pills does Tom have?",
        "Tom had 10 glasses. Some glasses shattered. How many glasses does Tom have?",
        "Tom had 10 flowers. Some flowers withered. How many flowers does Tom have?",
        "Tom had 10 cookies. Some cookies melted. How many cookies does Tom have?",
        "Tom had 10 cookies. Some cookies rotted. How many cookies does Tom have?",
        "Tom had 10 cookies. Some cookies spoiled. How many cookies does Tom have?",
        "Tom had 10 cookies. Some cookies broke. How many cookies does Tom have?",
        "Tom had 10 cookies. Some cookies burned. How many cookies does Tom have?",
        "Tom had 10 cookies. Some cookies disappeared. How many cookies does Tom have?",
        "Tom had 10 cookies. Some cookies perished. How many cookies does Tom have?",
        # 8. Subordinators, 'sans' & 'nigh'
        "Insofar as Tom has 5 apples, Mary has 8 apples. How many apples does Mary have?",
        "Mary has 8 apples, insofar as Tom has 5 apples. How many apples does Mary have?",
        "Forasmuch as Tom has 5 apples, Mary has 8 apples. How many apples does Mary have?",
        "Insomuch as Tom has 5 apples, Mary has 8 apples. How many apples does Mary have?",
        "Whensoever Tom visits, Mary buys 5 apples. How many apples did Mary buy?",
        "Wheresoever Tom goes, Mary buys 5 apples. How many apples did Mary buy?",
        "Howsoever Tom tries, Mary buys 5 apples. How many apples did Mary buy?",
        "Tom has 10 books sans 3 novels. How many books does Tom have?",
        "Tom has nigh 10 apples. How many apples does Tom have?",
        # Family #2 structural backstop: unhandled plural currency-qualified head declines (never stale 100.0)
        "Tom had 100 dollars. Tom received a 20 dollar winnings. How many dollars does Tom have?",
    ],
)
def test_top_6000_p0_precision_declines(curated_reg, text: str) -> None:
    res = solve(text, curated_reg)
    assert not res.answer.committed, (
        f"Expected decline for {text!r}, got {res.answer.kind}={res.answer.value} "
        f"({res.answer.reason})"
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Family #2: income_resource_noun monetary heads credit/debit properly (never stale 100.0)
        ("Tom had 100 dollars. Tom received a 20 dollar allowance. How many dollars does Tom have?", 120.0),
        ("Tom had 100 dollars. Tom received a 20 dollar honorarium. How many dollars does Tom have?", 120.0),
        ("Tom had 100 dollars. Tom received a 20 dollar income. How many dollars does Tom have?", 120.0),
        ("Tom had 100 dollars. Tom received a 20 dollar pay. How many dollars does Tom have?", 120.0),
        ("Tom had 100 dollars. Tom received a 20 dollar retainer. How many dollars does Tom have?", 120.0),
        ("Tom had 100 dollars. Tom received a 20 dollar salary. How many dollars does Tom have?", 120.0),
        ("Tom had 100 dollars. Tom received a 20 dollar stipend. How many dollars does Tom have?", 120.0),
        ("Tom had 100 dollars. Tom paid a 20 dollar retainer. How many dollars does Tom have?", 80.0),
        # Approved factive policies: factive gerunds (regret/hate) & factive observation (confirm)
        ("Tom regretted buying 5 books. How many books did Tom buy?", 5.0),
        ("Tom hated buying 5 books. How many books did Tom buy?", 5.0),
        ("Mary confirmed that Tom has 6 apples. How many apples does Tom have?", 6.0),
        # Negated defect / negated axis mutation does NOT invalidate holding or length
        ("Tom had 10 plates. The plates are not rotten. How many plates does Tom have?", 10.0),
        ("The rope is 10 meters long. The rope did not shrink. How long is the rope?", 10.0),
        # Asset seizure with organization actor ('army' added to organization in Top-7000)
        ("Tom had 10 trucks. The army requisitioned 3 trucks from Tom. How many trucks does Tom have?", 7.0),
    ],
)
def test_top_6000_p0_positive_controls(curated_reg, text: str, expected: float) -> None:
    res = solve(text, curated_reg)
    assert res.answer.committed, f"Expected {expected} for {text!r}, got decline: {res.answer.reason}"
    assert res.answer.value == pytest.approx(expected), f"Expected {expected}, got {res.answer.value}"
