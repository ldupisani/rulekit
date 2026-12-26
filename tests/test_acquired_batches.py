"""Invented acquisitions with batch-local selection, classification and disposal."""
from pathlib import Path
import pytest
from rulekit.data.project import load_project
from rulekit.kernel.engine import solve
from rulekit.kernel.model import BatchEvidence

@pytest.fixture(scope="module")
def reg():
    return load_project(Path("projects/curated")).registry

FIRST = [
    "After downloading 300 files, Nora deleted 60% of them because they were not helpful.",
    "Nora downloaded 300 files and deleted 3/5 of them because they were irrelevant.",
    "Nora downloaded 300 files. She deleted 60% of them because they were useless.",
]
SECOND = [
    "She downloaded 200 more files but again realized that 3/4 of them were irrelevant.",
    "She downloaded 200 files and realized that 75% of them were not useful.",
    "She downloaded 200 more files. She realized that three fourths of them were unrelated.",
]
ASKS = [
    "How many valuable files was Nora left with after deleting the unrelated files she downloaded in the second round?",
    "How many useful files does Nora have left after deleting the irrelevant files?",
    "How many relevant files remain after deleting the unhelpful files?",
    "How many files remain after deleting the irrelevant files?",
]
@pytest.mark.parametrize("first",FIRST)
@pytest.mark.parametrize("second",SECOND)
@pytest.mark.parametrize("ask",ASKS)
def test_batch_local_complements_and_question_completion(reg,first,second,ask):
    result=solve(f"{first} {second} {ask}",reg)
    assert result.answer.value == 170, result.answer
    assert result.answer.proof
    assert len(result.store.by_kind(BatchEvidence)) >= 2

@pytest.mark.parametrize("acquire",["downloaded","collected","received"])
@pytest.mark.parametrize("item",["files","documents","images","photos","photographs"])
@pytest.mark.parametrize("dispose",["deleted","discarded","rejected"])
def test_reusable_acquisitions_and_disposals(reg,acquire,item,dispose):
    result=solve(f"Nora {acquire} 300 {item} and {dispose} 60% of them. "
                 f"She {acquire} 200 more {item} and {dispose} three fourths of them. "
                 f"How many {item} does Nora have left?",reg)
    assert result.answer.value == 170, result.answer

@pytest.mark.parametrize("ask,expected",[
    ("How many files remain?",320),
    ("How many useful files remain?",170),
    ("How many irrelevant files remain?",150),
    ("How many useful files remain after deleting the helpful files?",120),
    ("How many files remain after deleting the helpful files?",270),
])
def test_classification_is_not_removal(reg,ask,expected):
    result=solve(f"{FIRST[1]} {SECOND[0]} {ask}",reg)
    assert result.answer.value == expected, result.answer

@pytest.mark.parametrize("ask,expected",[
    ("How many files did Nora delete?",330),
    ("How many irrelevant files did Nora delete?",330),
    ("How many helpful files did Nora delete?",0),
    ("How many useful files remain?",170),
])
def test_disposed_and_retained_quality(reg,ask,expected):
    result=solve(f"{FIRST[1]} She downloaded 200 files and deleted 75% of them because they were unrelated. {ask}",reg)
    assert result.answer.value == expected, result.answer


@pytest.mark.parametrize("report, question, expected", [
    ("were useful", "How many files were useful?", 8),
    ("were useful", "How many of the files were not useful?", 16),
    ("were useful", "How many files are useful?", None),
    ("were not useful", "How many files were useful?", 16),
    ("were not useful", "How many files were not useful?", 8),
    ("were irrelevant", "How many of the files were relevant?", 16),
    ("are irrelevant", "How many of the files are irrelevant?", 8),
])
def test_reported_file_classification(reg, report, question, expected):
    result = solve(f"Nora downloaded 24 files. She realized that one third of them {report}. "
                   f"{question}", reg)
    assert result.value == expected, result.answer
    if expected is not None:
        assert result.answer.proof and not result.deficiencies()


@pytest.mark.parametrize("premises", [
    "Nora downloaded 25 files. She realized that one third of them were useful.",
    "Nora downloaded 24 files. Tova realized that one third of them were useful.",
    "Nora downloaded 24 files. She deleted one third of them because they were useful.",
    "Nora downloaded 24 files. She realized that half of them were useful. She deleted 4 files.",
    "Nora downloaded 24 files. She realized that half of them were useful. "
    "She realized that one third of them were useful.",
])
def test_classification_questions_need_one_whole_and_one_report(reg, premises):
    result = solve(premises + " How many files were useful?", reg)
    assert not result.answer.committed, result.answer


@pytest.mark.parametrize("change",[
    {"first":"Nora downloaded 301 files and deleted 60% of them."},
    {"first":"Nora downloaded 300 files and deleted 160% of them."},
    {"first":"Nora downloaded 300 files and did not delete 60% of them."},
    {"first":"Nora downloaded 300 files and tried to delete 60% of them."},
    {"first":"Nora will download 300 files and delete 60% of them."},
    {"first":"Nora downloaded 300 files and deleted 60% of them. She lost 5 files."},
    {"first":"Nora downloaded 300 red files and deleted 60% of them."},
    {"second":"Tova downloaded 200 files and realized that 75% of them were irrelevant."},
    {"second":"She downloaded 200 documents and realized that 75% of them were irrelevant."},
    {"second":"She downloaded 200 files."},
    {"second":"She downloaded 200 files and realized that 75% of all files were irrelevant."},
    {"ask":"How many files remain after deleting the irrelevant documents?"},
    {"ask":"How many files was Tova left with after deleting the irrelevant files?"},
    {"ask":"How many files remain after deleting the irrelevant files she downloaded in the third round?"},
    {"ask":"How many files remain after deleting the irrelevant files she downloaded in the first round?"},
    {"ask":"How many files remain after deleting the irrelevant files she collected in the second round?"},
    {"ask":"How many files remain after deleting the irrelevant files Tova downloaded in the second round?"},
    {"ask":"How many files remain tomorrow?"},
])
def test_scope_and_incomplete_evidence_decline(reg,change):
    parts = dict(first=FIRST[1], second=SECOND[0], ask=ASKS[0])
    parts.update(change)
    result=solve(" ".join(parts.values()),reg)
    assert not result.answer.committed, result.answer


def test_three_equal_sized_batches_keep_distinct_identity(reg):
    result=solve("Nora collected 120 documents and discarded half of them. "
                 "She collected 120 documents and discarded one third of them. "
                 "She collected 120 documents and discarded one fourth of them. "
                 "How many documents remain?",reg)
    assert result.answer.value == 230, result.answer

@pytest.mark.parametrize("rule",[
    "arithmetic/acquired-batch-counted-discard", "arithmetic/acquired-batch-counted-discard-reason",
    "arithmetic/acquired-batch-counted-discard-negative-reason", "arithmetic/acquired-batch-counted-classify",
    "arithmetic/acquired-batch-more-classify-negative", "arithmetic/after-acquisition-discard-negative-reason",
    "arithmetic/acquired-batch-counted", "arithmetic/acquired-batch-more",
])
@pytest.mark.parametrize("seed",[0,1,2])
def test_premises_generate_and_round_trip(rule,seed):
    from rulekit.generation import generate_candidate
    result=generate_candidate(load_project(Path("projects/curated")),rule_id=rule,seed=seed)
    assert result.target_status == "matched",result

@pytest.mark.parametrize("text",[
    "Nora downloaded 100 of Tova's files and deleted half of them. How many files remain?",
    "Nora downloaded 100 files and deleted half of them. How many red files does Nora have left?",
    "Nora downloaded 100 files and deleted half of them. How many files does Tova have left?",
    "Nora downloaded 100 files and deleted half of them. How many files did Nora discard?",
    "Nora downloaded 100 files and deleted half of them. How many useful files did Nora delete?",
    "Nora downloaded 100 files. She lost 20 files. She deleted half of them. How many files remain?",
    "Nora downloaded 100 files and deleted half of them. She deleted half of them. How many files remain?",
    "Nora downloaded 100 files and deleted half of them. She downloaded 60 files and deleted half of the remaining files. How many files remain?",
])
def test_no_silent_scope_or_event_substitution(reg,text):
    result=solve(text,reg)
    assert not result.answer.committed,result.answer

@pytest.mark.parametrize("fraction",["25%","one fourth","1/4"])
def test_positive_classification_and_explicit_last_round(reg,fraction):
    result=solve(f"Nora received 80 images and realized that {fraction} of them were useful. "
                 "She received 80 images and realized that half of them were helpful. "
                 "How many images remain after discarding the unrelated images she received in the last batch?",reg)
    assert result.answer.value == 120,result.answer

@pytest.mark.parametrize("fraction,expected",[("0%",100),("100%",0)])
def test_fraction_endpoints(reg,fraction,expected):
    result=solve(f"Nora collected 100 files and discarded {fraction} of them. How many files remain?",reg)
    assert result.answer.value == expected,result.answer
    assert not result.deficiencies()


@pytest.mark.parametrize("share,remaining", [("0/5", 20), ("1/1", 0), ("3/5", 8)])
def test_discard_shares_include_both_endpoints(reg, share, remaining):
    text = f"Nora collected 20 apples and discarded {share} of them. How many apples remain?"
    result = solve(text, reg)
    assert result.value == remaining
    assert not result.deficiencies()


@pytest.mark.parametrize("share", ["-5%", "101%", "5/4"])
def test_discard_must_stay_within_the_acquired_batch(reg, share):
    text = f"Nora collected 20 apples and discarded {share} of them. How many apples remain?"
    assert not solve(text, reg).answer.committed


@pytest.mark.parametrize("reason", ["not useless", "not irrelevant", "not rotten"])
def test_negated_discard_reason_needs_an_explicit_positive_quality(reg, reason):
    text = f"Mira collected 20 files and discarded half of them because they were {reason}."
    assert not any(
        fact.kind == "acquired-discard" for fact in solve(text, reg).store.by_kind(BatchEvidence)
    )


@pytest.mark.parametrize("text,expected",[
    ("Nora collected 100 apples. How many apples does Nora have?",100),
    ("Nora downloaded 100 files. How many files does Nora have left?",100),
    ("Nora downloaded 100 files. She received 60 files. She deleted half of them. How many files remain?",130),
    ("Nora downloaded 100 files and deleted half of them. How many files did Nora download?",100),
])
def test_acquisition_without_disposal_and_acquired_total(reg,text,expected):
    result=solve(text,reg)
    assert result.answer.value == expected,result.answer

@pytest.mark.parametrize("text",[
    "Nora's brother downloaded 100 files and deleted half of them. How many files remain?",
    "Nora downloaded Tova's 100 files and deleted half of them. How many files remain?",
    "Nora downloaded 100 files and deleted half of them because they were irrelevant. How many of Tova's useful files remain?",
])
def test_ownership_identity_cannot_be_erased(reg,text):
    result=solve(text,reg)
    assert not result.answer.committed,result.answer


def test_unnumbered_removal_cannot_choose_between_classified_batches(reg):
    result=solve("Nora downloaded 100 files and realized that half of them were irrelevant. "
                 "She downloaded 200 files and realized that half of them were irrelevant. "
                 "How many files remain after deleting the irrelevant files?",reg)
    assert not result.answer.committed,result.answer


@pytest.mark.parametrize(
    "verb",
    ["realized", "found", "discovered", "noticed", "saw", "observed", "determined", "learned", "confirmed", "verified"],
)
def test_factive_observation_verbs_classify_batch_shares(reg, verb):
    text = (
        f"Nora downloaded 200 files and {verb} that 75% of them were irrelevant. "
        "How many useful files remain after deleting the irrelevant files?"
    )
    result = solve(text, reg)
    assert result.answer.value == 50, (verb, result.answer)


@pytest.mark.parametrize("verb", ["classified", "categorized", "identified", "designated"])
def test_batch_classification_verbs_categorize_shares_predicatively(reg, verb):
    for second in (
        f"She downloaded 200 more files and {verb} 3/4 of them as irrelevant.",
        f"She downloaded 200 more files. She {verb} three fourths of them as unrelated.",
    ):
        result = solve(f"{FIRST[1]} {second} {ASKS[0]}", reg)
        assert result.answer.value == 170, (verb, second, result.answer)


@pytest.mark.parametrize("verb", ["thought", "believed", "assumed", "guessed"])
def test_non_factive_belief_verbs_do_not_classify_batch_shares(reg, verb):
    text = (
        f"Nora downloaded 200 files and {verb} that 75% of them were irrelevant. "
        "How many useful files remain after deleting the irrelevant files?"
    )
    result = solve(text, reg)
    assert not result.answer.committed, (verb, result.answer)


@pytest.mark.parametrize(
    "rule",
    [
        "arithmetic/acquired-batch-counted-categorize",
        "arithmetic/acquired-batch-more-categorize",
        "arithmetic/acquired-batch-categorization",
        "arithmetic/acquired-batch-classification",
        "arithmetic/reported-continuing-classification",
        "arithmetic/acquired-batch-classification-negative",
    ],
)
@pytest.mark.parametrize("seed", [11, 22, 44])
def test_classification_and_categorization_rules_generate_cleanly(rule, seed):
    from rulekit.generation import generate_candidate

    cand = generate_candidate(
        load_project(Path("projects/curated")),
        rule_id=rule,
        seed=seed,
        generation_mode="strict",
    )
    assert cand.target_status == "matched", (rule, seed, cand.sentence)
    assert cand.clean_reading and not cand.deficiencies, (rule, seed, cand.deficiencies, cand.sentence)
    if "classification" in rule:
        assert len(cand.context_before) == 1
        stock, report = [f["fields"] for f in cand.facts]
        assert stock["entity"] == report["entity"]
        assert stock["measure"] == report["measure"]
        assert stock["value"] >= 2
        count = stock["value"] * report["fraction"]
        assert count == pytest.approx(round(count))

