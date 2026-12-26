"""Constitution rule 3: never a benchmark string in `tests/`.

WHY IT MATTERS. A test written from a corpus item passes for the same reason
the corpus item passes, so it stops being an independent SPECIFICATION and
becomes a second copy of the bench. This repo's own record is blunt about the
consequence — "the corpora are a SAMPLE; the tests are the SPECIFICATION", and
twice a change passed all six corpora and was still wrong, caught only by a
unit test encoding a contract no corpus phrases. A test that borrows corpus
prose cannot be that test.

The check needs the gitignored data, so it SKIPS in CI and runs locally where
the corpora exist — the same shape as the existing data-backed gate tests.

⚠ THE ALLOWLIST IS A DEBT LEDGER, NOT AN EXEMPTION. It records sentences that
were already in `tests/` when this check landed, so the check starts GREEN and
catches NEW ones (a check that starts red is not a check). Most are incidental
collisions on generic question shapes — "How many apples does he have?" is
what any synthetic test of that ask would write — but some are real borrowings
and should be replaced when their file is next touched. Do not add to it.
"""

from hashlib import sha256
import re
from pathlib import Path

import pytest

from rulekit.validation.corpora import raw_questions

ROOT = Path(__file__).resolve().parents[1]

# Sentences already present when this check landed. Shrink this, never grow it.
_PRE_EXISTING = {
    # generic question shapes — any synthetic test of the same ask writes these
    "How many apples does he have?",
    "How many apples does Bob have?",
    "How much money does he have left?",
    "How much money does she have left?",
    "How much money do they have altogether?",
    "How much money do the three of them have altogether?",
    "How many marbles are there altogether?",
    "How many pens are there in all?",
    "How many books were on the shelves?",
    "How many models can she buy now?",
    "How many total toys does he buy?",
    "How many points did they score in total?",
    "How many stickers does Victor have in total?",
    "How many pairs of shoes do they have in all?",
    "How much did she pay for everything?",
    "How much will each of them earn if they divided their total earning?",
    "How many pieces of litter did they pick up altogether?",
    "How many more marbles did John have than Ben then?",
    # real borrowings, pre-dating this check — replace when the file is touched
    "Ben had 18 marbles and John had 17 marbles.",
    "Ben gave half of his marbles to John.",
    "Jar B has 12 more marbles than jar A.",
    "Jar C has twice as many marbles as jar B.",
    "John works at the Emmet Building.",
    "Is it true that Jim is a Knicks player?",
    "Is it true that No plants are mushrooms?",
    "Is it true that Oxford Circus is designed by a British architect?",
    "Sūduva Marijampolė is a soccer team.",
    "What is the force on a mass of 10 kg accelerating at 3 m/s^2?",
    "What is 2 to the power of 10?",
    "Convert 100 centimeters to inches",
}


def _corpus_sentences(inputs):
    # Read all declared splits even if their wording repeats across sources.
    out = {}
    for entry in inputs:
        for question in raw_questions(entry):
            for sent in re.split(r"(?<=[.?])\s+", question):
                sent = sent.strip()
                if len(sent) > 28:
                    out.setdefault(sent, entry.label)
    return out


def _find_borrowings(inputs, sources):
    corpus = _corpus_sentences(inputs)
    # Searching every corpus sentence through every source file made this
    # single guard one third of the suite. Keep the exact substring contract,
    # but use three necessary fixed-width anchors to discard nearly every
    # impossible match first. A real match necessarily contains every anchor,
    # so this cannot hide a corpus borrowing; the final check below is still
    # the original exact substring test.
    anchor_width = 16
    candidates = corpus.keys() - _PRE_EXISTING

    def anchors(sentence):
        middle = (len(sentence) - anchor_width) // 2
        return {
            sentence[:anchor_width],
            sentence[middle:middle + anchor_width],
            sentence[-anchor_width:],
        }

    needed = {
        anchor
        for sentence in candidates
        for anchor in anchors(sentence)
    }
    present = set()
    for source in sources.values():
        for offset in range(len(source) - anchor_width + 1):
            anchor = source[offset:offset + anchor_width]
            if anchor in needed:
                present.add(anchor)

    found = set()
    for sent in candidates:
        if not anchors(sent) <= present:
            continue
        for path, source in sources.items():
            if sent in source:
                found.add((str(path), corpus[sent]))
    return sorted(found)


def _sources():
    return {p.relative_to(ROOT): p.read_text() for p in (ROOT / "tests").rglob("*.py")}


def test_no_new_corpus_sentence_appears_in_tests(corpus_inputs):
    # Never include protected wording in the report, even on failure.
    found = _find_borrowings(corpus_inputs, _sources())
    if found:
        pytest.fail("Corpus wording in tests (constitution rule 3)\n" + "\n".join(
            f"  {path} <- {label}" for path, label in found
        ), pytrace=False)


def test_the_allowlist_has_no_dead_entries():
    sources = _sources()
    sources.pop(Path(__file__).resolve().relative_to(ROOT))
    text = "\n".join(sources.values())
    stale = sum(s not in text for s in _PRE_EXISTING)
    assert stale == 0, "Delete retired entries and update the debt fingerprint"


def test_existing_wording_debt_has_not_been_extended_or_swapped():
    # Change the fingerprint only alongside reviewed deletions.
    digest = sha256("\n".join(sorted(_PRE_EXISTING)).encode()).hexdigest()
    assert digest == "a6b7da40c3a2feddd47b1fb91392e02f40d0bd6c157423d97fd1a84a84a1fee0"


def test_wording_guard_checks_unscorable_rows_and_reports_only_source_locations(tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq

    from rulekit.data.schemas import DatasetDef
    from rulekit.validation.corpora import CorpusInput

    sentence = "An amber kite hangs above the observatory."
    entry = CorpusInput("invented", "test", tmp_path / "sample.parquet", DatasetDef(parquet="sample.parquet"))
    pq.write_table(pa.table({"question": ["Brief. " + sentence], "answer": ["unscorable"]}), entry.path)
    assert _find_borrowings([entry], {"one.py": sentence, "two.py": "Brief."}) == [
        ("one.py", "invented/test")
    ]
    assert not _find_borrowings([entry], {"one.py": sentence.replace("amber", "ochre")})
    with pytest.raises(FileNotFoundError):
        _find_borrowings([entry, CorpusInput("other", "train", tmp_path / "absent", entry.spec)], {})
