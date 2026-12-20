"""A slot's eligible partners are local to this branch and this domain."""
import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_candidate


@pytest.mark.parametrize("heads,contents", [
    ([], ["milk"]),
    (["bottles", "cups"], []),
    (["grams", "liters", "yards"], ["sugar", "water", "paper", "fabric"]),
    (["jar", "bottle", "plate", "platter"], ["coffee", "gummy worms", "apples"]),
    (["minute", "coin"], ["water", "ink"]),
])
def test_open_partitives_match_the_exact_search(registry, heads, contents):
    def categories(words, measure):
        return {c for word in words for c in registry.partitive_categories(word, measure=measure)}

    for head in heads:
        assert bool(categories([head], True) & categories(contents, False)) == any(
            registry.partitive_applies_to(head, word) for word in contents
        )
    for substance in contents:
        assert bool(categories([substance], False) & categories(heads, True)) == any(
            registry.partitive_applies_to(word, substance) for word in heads
        )


def test_forward_search_does_not_scan_the_cartesian_product(monkeypatch):
    project = load_project("projects/curated")
    cls = type(project.registry)
    exact = cls.partitive_applies_to
    calls = 0

    def check(*args, **kwargs):
        nonlocal calls
        calls += 1
        return exact(*args, **kwargs)

    monkeypatch.setattr(cls, "partitive_applies_to", check)
    candidate = generate_candidate(project, rule_id="arithmetic/existential-premise-bare", seed=0)
    assert candidate.target_status == "matched" and candidate.clean_reading
    assert "tail_content" in candidate.requested_bindings
    assert calls < 10 * len(project.registry.lexicon)
