"""Identity, comparison bases and equal shares in two-holder inventories."""
import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve


@pytest.fixture(scope="module")
def registry():
    return load_project("projects/curated").registry


@pytest.mark.parametrize("comparison", [
    "Her friend Iris has three fourths as many green books and twice the number of red books.",
    "Her friend Iris has 3/4 times as many green books as Nora and twice the number of red books.",
    "Iris has three fourths as many green books and twice as many red books.",
])
@pytest.mark.parametrize(("ending", "expected"), [
    ("How many books do they have together?", 26),
    ("How many books are there in total?", 26),
    ("If they share all of the books combined equally between themselves, how many books will they each get?", 13),
    ("If they combine and share all of their books equally between themselves, calculate the number of books each gets.", 13),
    ("If they combine and divide all of their books evenly between themselves, calculate the number of books each gets.", 13),
    ("If they split all of the books combined equally between themselves, how many books will they each get?", 13),
    ("If they combined and split all their books equally between themselves, how many books will they each get?", 13),
    ("If they divided all their books evenly between themselves, how many books will they each get?", 13),
])
def test_relative_stocks_total_and_equal_shares(registry, comparison, ending, expected):
    result = solve(f"Nora has 8 green books and 4 red books. {comparison} {ending}", registry)
    assert result.value == expected, result.answer.reason
    assert not result.deficiencies()


@pytest.mark.parametrize("separator", [". ", " and ", ", and "])
@pytest.mark.parametrize("modifier", ["", "green "])
def test_two_named_comparison_endpoints(registry, separator, modifier):
    text = (f"Nora has 12 {modifier}buttons{separator}Iris has three times as many {modifier}beads "
            f"as Nora has {modifier}buttons. How many {modifier}beads does Iris have?")
    result = solve(text, registry)
    assert result.value == 36, result.answer.reason
    assert not result.answer.assumptions


@pytest.mark.parametrize(("opening", "ask", "expected"), [
    ("12 red pens and no blue pens", "How many pens does Nora have?", 12),
    ("12 red pens and 4 blue pens", "How many red pens do they have together?", 36),
    ("12 red pens and 4 blue pens", "How many red pens does Nora have?", 12),
])
def test_qualified_stocks_keep_owner_and_subtype(registry, opening, ask, expected):
    result = solve(f"Nora has {opening}. Iris has twice as many red pens. {ask}", registry)
    assert result.value == expected, result.answer.reason


@pytest.mark.parametrize(("target", "question", "expected", "assumption"), [
    ("blue pens", "red pens do they have in total", 12, "stated-inventory-only"),
    ("blue pens", "pens does Nora have", 12, None),
    ("red books", "red pens do they have together", 12, "stated-inventory-only"),
    ("red books", "books does Iris have", 24, "sole-preceding-stock"),
])
def test_one_implicit_comparison_base(registry, target, question, expected, assumption):
    result = solve(f"Nora has 12 red pens. Iris has twice as many {target}. How many {question}?", registry)
    assert result.value == expected, result.answer.reason
    assert [a.id for a in result.answer.assumptions] == ([assumption] if assumption else [])


@pytest.mark.parametrize(("base", "target", "ask"), [
    ("12 red pens and 4 blue pens", "green books", "books does Iris have"),
    ("12 red pens", "green books as Nora has blue pens", "books does Iris have"),
    ("12 red pens", "green books as Beth has red pens", "books does Iris have"),
    ("12 red pens", "red pens", "pens does Nell have"),
    ("12 pens", "red pens as Nora has pens", "red pens do they have together"),
    ("12 small pens", "blue pens", "blue pens do they have together"),
    ("12 red pens and 4 small pens", "red pens", "pens does Nora have"),
])
def test_missing_mismatched_or_ambiguous_stock(registry, base, target, ask):
    assert not solve(f"Nora has {base}. Iris has twice as many {target}. How many {ask}?", registry).answer.committed

def test_combined_color_cannot_absorb_an_unclassified_holding(registry):
    text = "Nora has 12 red pens. Iris has 6 pens. How many red pens do Nora and Iris have together?"
    assert not solve(text, registry).answer.committed
