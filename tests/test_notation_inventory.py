"""Exercise the reader surface even for expansions without a generation plan."""

from collections import Counter
from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.kernel.engine import solve
from rulekit.kernel.operands import _tokens, parse


@pytest.fixture(scope="module")
def reg():
    return load_project(Path("projects/curated")).registry


# Atom witnesses exercise syntax only. Semantic and scope tests use complete stories.
ATOMS = dict(
    num="5",
    unsigned="5",
    integer="3",
    ordinal="21st",
    symbol="A",
    label="XYZ",
    pair="3:4",
    date="2024-07-18",
    quoted='"rain"',
    indexed="Z_6",
    partialIndex="u_zz",
    name="Nora",
    span="x",
    set="{1,2}",
    series="1,2,3",
    formula="H2O",
    scalar="2",
    species="ethane",
    relation="PV = nRT",
)


def _surface(reg, token, variant):
    grammar = reg.notation
    if "=" in token and token != "=":
        return ""
    if token in grammar.roles:
        return grammar.roles[token].words[0]
    kind = token.split(":")[-1]
    if kind.startswith("~"):
        return grammar.surfaces[kind][variant]
    if kind.startswith("@"):
        return grammar.gate_examples.get(kind, reg.category_members[kind[1:]][0])
    if ":" not in token:
        return token.split("|")[variant]
    if kind in grammar.terms:
        words = list(grammar.terms[kind])[variant]
        return " ".join(min(grammar.symbols.get((kind, words), [words])))
    return ATOMS[kind]


def test_all_expansions_have_witnesses(reg):
    grammar = reg.notation
    coverage = Counter()
    for p, audit in zip(grammar.productions(), grammar.audit(), strict=True):
        coverage[audit["planned"]] += 1
        index = {"*": [p]}
        for variant in (0, -1):
            parts = [_surface(reg, token, variant) for token in p.sequence]
            text = " ".join(filter(None, parts))
            result = parse(index, _tokens(text), text, reg, context=True)
            assert result and result.kind == p.key, (p.rule_id, p.pattern, text)
            assert result.start == 0 and result.end == len(text)
            if p.dependent:
                assert parse(index, _tokens(text), text, reg) is None
            # Replace a closed language constituent. An open expression can
            # otherwise absorb the mutation, so exercise closed spans here.
            if "span" not in p.slots.values():
                for i, c in enumerate(audit["components"]):
                    if c["kind"] in {"grammar", "category", "number", "term"}:
                        parts[i] = "⊥"
                        bad = " ".join(filter(None, parts))
                        assert not parse(index, _tokens(bad), bad, reg, context=True), bad
                        break
    assert coverage[True] and coverage[False]


@pytest.mark.parametrize(
    "declaration,host,kind,want",
    [
        ("A recipe for 4 servings needs 2 cups of flour", "how much for 10 servings", "recipe", 5),
        ("You run 6 km in 30 minutes", "what is the pace per kilometer", "run", 5),
        ("6 apples cost $9", "how much do 4 apples cost", "lot", 6),
        (
            "There is a 20 percent chance of rain",
            "what is the chance it does not rain",
            "probability",
            80,
        ),
        (
            "I save $50 per month at 0 percent annual interest for 2 years",
            "how much will I have",
            "deposit",
            1200,
        ),
        (
            "The dominant allele frequency is 0.3",
            "what are the Hardy-Weinberg genotype frequencies",
            "prevalence",
            "AA = 9/100, Aa = 21/50, aa = 49/100",
        ),
    ],
)
def test_evidence_has_one_owner_in_either_order(reg, declaration, host, kind, want):
    for text in (
        f"If {declaration}, {host}?",
        f"{host} if {declaration}?",
        f"{declaration}. {host}?",
    ):
        result = solve(text, reg, retain_ask=True)
        assert result.value == want, (text, result.answer.reason)
        (fact,) = [f for f in result.facts() if getattr(f, "kind", None) == kind]
        assert text[fact.start : fact.end] == declaration
        assert fact.provenance.assumption == (not text.startswith(declaration + "."))
        if kind in {"deposit", "prevalence"}:
            expected = ["end-month", "initial-zero"] if kind == "deposit" else ["biallelic"]
            assert [a.id for a in result.answer.assumptions] == expected
    assert not solve(host + "?", reg).answer.committed


def test_coordinated_conditions_are_distinct_and_do_not_escape(reg):
    parts = ["set A has 8 elements", "set B has 7", "3 are in both"]
    host = "how many are in A union B"
    claim = f"{parts[0]}, {parts[1]}, and {parts[2]}"
    for text in (f"If {claim}, {host}?", f"{host} if {claim}?"):
        result = solve(text, reg, retain_ask=True)
        assert result.value == 12
        clauses = result.question_frame.clauses
        assert [text[c.start : c.end] for c in clauses] == parts
        assert all(c.status == "hypothetical" for c in clauses)
        assert [f.kind for f in result.facts()] == ["classCount", "classCount", "overlap"]
    assert (
        solve(
            "Set A has 8 elements. Set B has 7 elements. There are 3 elements in both sets. "
            "How many elements are only in set A?",
            reg,
        ).value
        == 5
    )
    for invalid in (
        claim.replace("set B", "set A"),
        claim.replace("set B", "set C"),
        claim.replace("3 are", "10 are"),
        claim.replace("8 elements", "8"),
        claim.replace("and ", ""),
        claim.replace("set B has 7, ", ""),
    ):
        assert not solve(f"If {invalid}, {host}?", reg).answer.committed
    assert not solve(host + "?", reg).answer.committed


@pytest.mark.parametrize(
    "text,want",
    [
        ("You run 6 km in 30 minutes. What is your average speed?", 12),
        (
            "I save $50 per month at 6 percent annual interest for 2 years. "
            "How much will I contribute in total?",
            1200,
        ),
        (
            "I bought stocks for $43 and sold them for $59. How much did I pay for the stocks?",
            43,
        ),
        (
            "If a recipe for 4 servings needs 2 cups of flour, how much sugar is needed for 10 servings?",
            None,
        ),
        (
            "A recipe for 4 servings needs 2 cups of flour. A recipe for 6 servings needs 3 cups of sugar. "
            "How much for 10 servings?",
            None,
        ),
        ("If 6 apples cost $7, how much do 4 oranges cost?", None),
        ("If there is a 20 percent chance of rain, what is the chance it does not snow?", None),
        ("The dominant allele frequency is 0.3. What are the genotype frequencies?", None),
        ("What is the 21st percentile of 1,2,3,4,5?", 2),
        ("What is the 11st percentile of 1,2,3,4,5?", None),
        ("What is the 11th percentile of 1,2,3,4,5?", 1),
        (
            'The message is "If I save $20, what then?". How many times does "If" occur in the message?',
            1,
        ),
    ],
)
def test_scope_and_lexical_boundaries(reg, text, want):
    assert solve(text, reg).value == want


def test_explore_links_indirect_tables_and_exact_surfaces(reg):
    grammar = reg.notation
    assert all(
        row["operation_terms"] == ["weekdayLabel"] for row in grammar.audit("ask/calculation-civil")
    )
    assert any(
        ("consumer", "named_weekday") in set(grammar.category_roles(p))
        for p in grammar.productions()
        if p.rule_id == "ask/calculation-civil"
    )
    forms = [
        form
        for row in grammar.audit("calculation/run")
        for c in row["components"]
        if c["kind"] == "category"
        for form in c["forms"]
    ]
    assert {f["surface"] for f in forms} >= {"run", "km", "minutes"}
    assert all(c["source"] == "category" for c in forms)


def test_same_surface_can_name_an_asset_or_an_action(reg):
    result = solve("The chef shares 9 oz of lamb evenly amongst 3 servers.", reg)
    assert any(
        f.provenance.source == "arithmetic/equal-resource-transfer-mass" for f in result.facts()
    )
    result = solve(
        "I bought shares for $20 and sold them for $30. "
        "How much did I pay for the shares?",
        reg,
    )
    assert result.value == 20
    assert [f.provenance.source for f in result.facts()] == ["calculation/trade"]


def test_typesetting_does_not_license_lexical_aliases(reg):
    from rulekit.kernel.operands import statement

    assert not statement(r"The $\mathrm{list}$ contains 1,2,3.", reg)
    assert not statement(r"You run 6 $\mathrm{km}$ in 30 $\mathrm{minutes}$.", reg)
    assert not statement("You runs 6 km in 30 minutes.", reg)
    assert not statement("The list contain 1,2,3.", reg)
    assert not statement("Set B has 7.", reg)
    assert not statement("3 are in both.", reg)
    assert not statement("A fair coin is flipped double.", reg)
    assert statement("A fair coin is flipped twice.", reg)
