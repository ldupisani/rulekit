"""An overt count survives a failed frame. Its inferred consequences do not."""
import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_candidate
from rulekit.kernel.engine import solve
from rulekit.kernel.model import BatchEvidence, Quantity


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


@pytest.mark.parametrize("past,base,item", [
    ("planted", "plant", "books"),
    ("wrote", "write", "roses"),
    ("downloaded", "download", "kittens"),
    ("ate", "eat", "books"),
])
def test_reported_count_retains_scope_but_cannot_change_a_holding(project, past, base, item):
    reg = project.registry
    premise = f"Mira {past} 4 {item}. "
    ask = f"How many {item} did Mira {base}?"
    result = solve(premise + ask, reg)
    assert result.value == 4
    row, = result.store.by_kind(Quantity)
    assert row.provenance.outside_event_frames
    assert result.answer.proof and "reported count" in result.answer.reason
    assert not solve(premise + ask.replace("Mira", "Cato"), reg).answer.committed
    assert not solve(premise + ask.replace(base + "?", "buy?"), reg).answer.committed
    assert not solve(premise + ask.replace("?", " yesterday?"), reg).answer.committed
    assert not solve(premise + ask.replace("?", " at the market?"), reg).answer.committed
    holding = f"How many {item} does Mira have?"
    assert not solve(premise + holding, reg).answer.committed
    assert not solve(f"Mira had 7 {item}. " + premise + holding, reg).answer.committed


@pytest.mark.parametrize("text,expected", [
    ("Mira had 7 cookies. Mira ate 4 cookies. How many cookies does Mira have?", 3),
    ("Mira downloaded 4 files. How many files does Mira have?", 4),
    ("Mira planted 4 roses. How many roses did Mira plant?", 4),
    ("Mira wrote 4 books. How many books did Mira write?", 4),
    ("Mira planted 3 books. Cato planted 4 roses. How many roses did Cato plant?", 4),
    ("Mira downloaded 4 files. How many kittens did Mira download?", None),
    ("The cat downloaded 4 files. How many files does the cat have?", None),
    ("The teacher downloaded 4 files. How many files does the teacher have?", 4),
    ("Mira bought 3 boxes of marbles. Each box has 5 marbles. How many marbles did Mira buy?", 15),
])
def test_matching_roles_stay_usable(project, text, expected):
    result = solve(text, project.registry)
    assert result.value == expected, result.answer
    if expected and "Cato" not in text:
        assert not any(q.provenance.outside_event_frames for q in result.store.by_kind(Quantity))


@pytest.mark.parametrize("count", [19, 21])
def test_negative_classification_requires_an_eligible_actor_even_for_a_divisible_count(project, count):
    # The review's original quantity need not be divisible to report the fraction.
    text = (f"The elephant downloaded {count} more tutorials but found that "
            "one seventh of those were not helpful.")
    assert not list(solve(text, project.registry).store.by_kind(BatchEvidence))
    result = solve(text.replace("elephant", "teacher"), project.registry)
    fact, = result.store.by_kind(BatchEvidence)
    assert fact.provenance.source == "arithmetic/acquired-batch-more-classify-negative"
    assert (fact.value, fact.sign, fact.fraction) == (count, -1, 1 / 7)


@pytest.mark.parametrize("prefix", ["", "Mira had 5 kittens. ", "Cato has 3 kittens. "])
@pytest.mark.parametrize("ask", ["does Mira have", "did Mira download"])
def test_reported_counts_synthesize_neither_contents_nor_a_group_total(project, prefix, ask):
    result = solve(prefix + "Mira downloaded 4 kittens. Each kitten has 4 legs. "
                   f"How many legs {ask}?", project.registry)
    assert not result.answer.committed
    assert not any(f.provenance.source in {"synth/container-contents", "synth/distributive-container-total"}
                   for f in result.store.facts)


@pytest.mark.parametrize("items", ["4 files and 3 kittens", "3 kittens and 4 files"])
def test_an_unsupported_conjunct_does_not_contaminate_its_sibling(project, items):
    premise = f"Mira downloaded {items}. "
    assert solve(premise + "How many files does Mira have?", project.registry).value == 4
    assert not solve(premise + "How many kittens does Mira have?", project.registry).answer.committed


STORY = ("The book has 4 chapters. Iris read 3 chapters of the book. "
         "Iris read 8 pages of the final chapter of the book. "
         "Each chapter in the book had 20 pages. How many pages did Iris read in total?")


@pytest.mark.parametrize("text,expected", [
    (STORY, 68),
    (STORY.replace("final", "last").replace("chapter", "section").replace("book", "report"), 68),
    ("The series has 3 episodes. Nora watched 2 episodes of the series. "
     "Nora watched 5 minutes of the last episode of the series. "
     "Each episode lasts 10 minutes. How many minutes did Nora watch in total?", 25),
    ("Iris read 3 chapters of a book. The book has 4 chapters. " + STORY.split(". ", 2)[2], 68),
])
def test_terminal_section_needs_an_independent_endpoint(project, text, expected):
    result = solve(text, project.registry)
    assert result.value == expected, result.answer
    assert not result.deficiencies()
    assert any(o.source == "terminal-section-position" and o.outcome == "bound"
               for o in result.log.journal.observations)
    assert solve(text, project.registry, tracing=False).value == expected


@pytest.mark.parametrize("text", [
    STORY.split(". ", 1)[1],
    STORY.replace("4 chapters", "5 chapters"),
    STORY.replace("4 chapters", "4 sections"),
    STORY.replace("The book", "The report"),
    STORY.replace("The book", "Each book"),
    STORY.replace("of the book", "of a book", 1),
    STORY.replace("chapter of the book", "chapter of another book"),
    STORY.replace("the final", "another final"),
    STORY.replace("has 4 chapters.", "had 4 chapters yesterday."),
    STORY.replace("has 4 chapters.", "has 4 chapters in the library."),
    STORY.replace("has 4 chapters.", "might have 4 chapters."),
    STORY.replace("has 4 chapters.", "had 4 chapters. The book now has 6 chapters."),
    STORY.replace("in total?", "in total yesterday?"),
    STORY.replace("Iris read 8", "Nora read 8"),
    STORY.replace("8 pages", "8 words"),
    STORY.replace("8 pages", "20 pages"),
    STORY.replace("final", "remaining"),
    STORY.replace("final", "previous"),
    STORY.replace("final", "most recent"),
    STORY.replace("the final", "a final"),
    "The book has 6 chapters. " + STORY,
    "The report has 4 sections. " + STORY,
    STORY.replace("Each chapter", "Iris read 2 more chapters of the book. Each chapter"),
])
def test_unresolved_section_reference_does_not_supply_an_index(project, text):
    assert not solve(text, project.registry).answer.committed


def test_section_language_keeps_remainder_and_recency_distinct(project):
    for qualifier in ("last", "final"):
        assert project.registry.attribute_compatibility_pairs(qualifier, "chapter")
    for qualifier in ("remaining", "previous"):
        result = solve(STORY.replace("final", qualifier), project.registry)
        assert not any(q.kind == "partial-section" for q in result.store.by_kind(BatchEvidence))


@pytest.mark.parametrize("seed", [17, 29, 43])
def test_terminal_position_is_a_marker_until_scoped(project, seed):
    rule = "arithmetic/partial-terminal-section"
    candidate = generate_candidate(project, rule_id=rule, seed=seed, generation_mode="strict")
    assert candidate.target_status == "matched" and candidate.clean_reading and not candidate.deficiencies
    partial, = solve(candidate.sentence, project.registry).store.by_kind(BatchEvidence)
    assert partial.marker in {"last", "final"}
