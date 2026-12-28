"""Phase 2 polysemy & primary-POS repair tests for Top-5000 English words."""

from __future__ import annotations

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def curated_reg():
    return load_project(ROOT / "projects/curated").registry


@pytest.mark.parametrize(
    "text",
    [
        "The known answer is clear.",
        "The displayed sign was supported.",
        "The work is done.",
        "Nora bought 3 spoiled apples.",
        "Ciro bought a refillable bottle.",
        "The twins visited the stable.",
        "The uniform is clean.",
        "The queen and prince saw the weapon.",
        "Ciro packed soap, a hammer, a pillow, and beer.",
        "Students respect teachers.",
    ],
)
def test_repaired_declaratives_parse_without_unknowns_or_deficiencies(curated_reg, text):
    res = solve(text, curated_reg)
    unknowns = [
        u.surface for r in res.document.readings for u in r.units
        if not u.senses() and u.surface not in {",", ".", "?", "!", ";", ":"}
    ]
    assert unknowns == [], (text, unknowns)
    assert not res.deficiencies(), (text, [str(d) for d in res.deficiencies()])


def test_bit_dual_noun_and_verb_senses(curated_reg):
    r_noun = solve("Ciro used 8 bits.", curated_reg)
    assert not r_noun.deficiencies(), [str(d) for d in r_noun.deficiencies()]
    r_verb = solve("The dog bit Ciro.", curated_reg)
    assert not r_verb.deficiencies(), [str(d) for d in r_verb.deficiencies()]


def test_repaired_verbs_and_nouns_disambiguate_cleanly(curated_reg):
    for text in [
        "Nora quilted 4 blankets.",
        "Ciro tithed 10 dollars.",
        "Nora brushed 4 coats.",
        "Ciro rescued 3 dogs.",
        "Nora phoned Ciro.",
        "The plane landed.",
    ]:
        res = solve(text, curated_reg)
        unknowns = [
            u.surface for r in res.document.readings for u in r.units
            if not u.senses() and u.surface not in {",", ".", "?", "!", ";", ":"}
        ]
        assert unknowns == [], (text, unknowns)
