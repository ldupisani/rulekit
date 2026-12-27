"""Phase 2 tests: primary-POS mis-typing repairs and scoped polysemy."""

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve

CURATED = Path("projects/curated")


@pytest.fixture(scope="module")
def curated():
    return load_project(CURATED)


@pytest.mark.parametrize(
    "sentence,target,expected_sense",
    [
        ("Tom visited an isolated town.", "isolated", "adjective"),
        ("Mary watched the moving train.", "moving", "adjective"),
        ("Tom made a compelling argument.", "compelling", "adjective"),
        ("Mary designed a daring plan.", "daring", "adjective"),
        ("The store sold a musical box.", "musical", "adjective"),
        ("Tom proposed a novel method.", "novel", "adjective"),
        ("The train entered an underground tunnel.", "underground", "adjective"),
        ("Tom bought an alien toy.", "alien", "adjective"),
        ("Tom met an amateur painter.", "amateur", "adjective"),
        ("The amateur won 3 medals.", "amateur", "noun"),
        ("Tom received a warning.", "warning", "noun"),
        ("Mary is warning Tom.", "warning", "verb"),
        ("The setting was calm.", "setting", "noun"),
        ("Tom is setting the table.", "setting", "verb"),
        ("The store sold 2 meters of satin.", "satin", "noun"),
        ("Mary wore a satin dress.", "satin", "adjective"),
        ("The store sold 2 meters of velvet.", "velvet", "noun"),
        ("Mary wore a velvet coat.", "velvet", "adjective"),
        ("The country banned 3 imports.", "imports", "noun"),
        ("The store imports 5 boxes.", "imports", "verb"),
        ("Tom framed 4 pictures.", "framed", "verb"),
        ("Tom indexed 5 books.", "indexed", "verb"),
        ("Tom filtered 6 liters.", "filtered", "verb"),
        ("Tom clipped 4 coupons.", "clipped", "verb"),
        ("Tom scooped 3 cups.", "scooped", "verb"),
        ("Tom flipped 5 coins.", "flipped", "verb"),
        ("Tom exhibited 4 paintings.", "exhibited", "verb"),
        ("Tom stripped 3 wires.", "stripped", "verb"),
        ("Tom debited 5 dollars.", "debited", "verb"),
        ("Tom fostered 2 dogs.", "fostered", "verb"),
        ("Tom paced 4 miles.", "paced", "verb"),
        ("Tom hid his failing.", "failing", "noun"),
    ],
)
def test_phase2_repaired_words_resolve_expected_pos(curated, sentence, target, expected_sense):
    res = solve(sentence, curated.registry)
    matched = [
        u.sense()
        for r in res.premises
        for u in r.units
        if target in u.surface.lower().split()
    ]
    assert matched, (sentence, [(u.surface, u.sense(), u.senses()) for r in res.premises for u in r.units])
    # Condensed compounds (e.g. "isolated town", "moving train") absorb the
    # adjective into the noun unit's `attributes` list rather than leaving it standalone.
    if expected_sense == "adjective" and all(s == "noun" for s in matched):
        attrs = [
            a
            for r in res.premises
            for u in r.units
            for a in u.features.get("attributes", ())
        ]
        assert target in attrs, (sentence, attrs)
    else:
        assert expected_sense in matched, (sentence, matched)


def test_phase2_dual_pos_keeps_failing_conditional_safe(curated):
    res = solve("Failing that, Tom buys 5 apples. How many apples does Tom have?", curated.registry)
    assert not res.answer.committed, res.answer


def test_phase2_repaired_verbs_answer_exact_action_queries(curated):
    for verb, item in [
        ("framed", "pictures"),
        ("indexed", "books"),
        ("filtered", "bottles"),
        ("clipped", "coupons"),
        ("exhibited", "paintings"),
    ]:
        singular = item[:-1]
        base = verb[:-1] if verb in ("framed",) else (verb[:-3] if verb == "clipped" else verb[:-2])
        text = f"Tom {verb} 4 {item}. How many {item} did Tom {base}?"
        res = solve(text, curated.registry)
        assert res.answer.committed and res.answer.value == 4.0, (text, res.answer)
