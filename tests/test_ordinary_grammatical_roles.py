"""Scope and surface contrasts for closed grammatical positions."""

from collections import Counter

import pytest

from rulekit.data.grammatical_roles import resolve_roles
from rulekit.data.project import load_project
from rulekit.data.schemas import MatchToken
from rulekit.kernel.engine import solve
from rulekit.kernel.model import PATTERN
from rulekit.validation.grammatical_roles import audit_roles


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


@pytest.fixture(scope="module")
def reg(project):
    return project.registry


def references(reading):
    return [
        (unit.surface.casefold(), ob.target)
        for unit in reading.units
        for ob in unit.obligations()
        if ob.need == "refers"
    ]


def test_closed_positions_have_declared_roles_and_sources(project):
    report = list(audit_roles(project.registry, project.source_index))
    positions = [(row, pos) for row in report for pos in row["positions"]]
    assert not [(r["rule"], p) for r, p in positions if p["unclassified"]]
    ordinary = [(r["rule"], p) for r, p in positions if p.get("role")]
    assert all(p["source"] and p["source"]["line"] > 0 for _, p in ordinary)
    assert {p["function"] for _, p in ordinary} >= {
        "binder",
        "expletive",
        "article",
        "operator",
        "rate",
        "anaphor",
        "determiner",
    }
    grouped = next(
        p
        for rule, p in ordinary
        if rule == "ask/measure-cost-area" and p["role"] == "expletive_pronoun"
    )
    assert grouped["optional"] and not grouped["independently_optional"]
    assert grouped["capture"] == "pronoun" and "refers" in grouped["satisfies"]
    operation = next(
        p
        for rule, p in ordinary
        if rule == "ask/geometry-named-length" and p["role"] == "operation_article"
    )
    assert operation["independently_optional"]
    assert any(
        p["fragments"] == ["hypothesis"] and p["function"] == "connector"
        for row, p in positions
        if row["reader"] == "notation"
    )


@pytest.mark.parametrize(
    "fields,reason",
    [
        ({"role": "unknown"}, "unknown grammatical role"),
        ({"role": "definite_article", "lit": "a"}, "outside"),
        ({"role": "expletive_pronoun"}, "structural pronoun"),
        ({"role": "variable_object", "slot": "x", "capture_role": "pronoun"}, "local variable"),
        ({"role": "contracted_copula"}, "explicit capture"),
    ],
)
def test_malformed_roles_fail_even_inside_an_optional(reg, fields, reason):
    rule = reg.rules[0].model_copy(update={"match": {"sentence": [MatchToken(opt=[fields])]}})
    with pytest.raises(ValueError, match=reason):
        resolve_roles(rule, reg.grammatical_roles)


@pytest.mark.parametrize(
    "work,task,want",
    [
        ("writes 10 pages per hour", "write 30 pages", 3),
        ("prints 12 pages per hour", "print 2 books of 30 pages each", 5),
    ],
)
def test_expletive_waits_for_the_person(reg, work, task, want):
    result = solve(f"Mira {work}. How long will it take her to {task}?", reg, tracing=True)
    assert result.value == want
    refs = dict(references(result.question))
    assert refs["it"] is PATTERN
    assert refs["her"].surface == "Mira"


@pytest.mark.parametrize(
    "verb,site,unit,price",
    [
        ("tile", "floor", "square meter", 504),
        ("fence", "yard", "meter", 256),
    ],
)
def test_optional_cost_clause(reg, verb, site, unit, price):
    for clause in ("does it cost ", ""):
        r = solve(f"How much {clause}to {verb} a 9 by 7 meter {site} at $8 per {unit}?", reg)
        assert r.value == price
        assert references(r.question) == ([("it", PATTERN)] if clause else [])


def test_debt_and_payer_are_different_referents(reg):
    r = solve(
        "Mira owes $90. She paid $16 of it on Monday and $7 of it on Tuesday. "
        "How much does Mira owe?",
        reg,
        tracing=True,
    )
    assert r.value == 67
    assert Counter((s, u.surface) for s, u in references(r.premises[1])) == {
        ("she", "Mira"): 1,
        ("it", "$90"): 2,
    }


def test_limit_controls_deadline_and_draw_controls_payment(reg):
    r = solve(
        "Mira has a credit of $120. It must be paid in full before her next shopping trip. "
        "That week she spent the full credit limit and paid $18 of it on Tuesday. "
        "How much credit will Mira need to pay before her next shopping trip?",
        reg,
    )
    assert r.value == 102
    assert dict(references(r.premises[1]))["it"].surface == "credit"
    assert dict(references(r.premises[1]))["her"].surface == "Mira"
    assert dict(references(r.premises[2]))["it"].surface == "full credit limit"


@pytest.mark.parametrize(
    "prior",
    [
        "",
        "Nora owes $90. ",
        "Mira owes $90. Nora owes $72. ",
        "Mira owes $90. Mira owes $90. ",
        "Mira has a credit limit of $90. ",
    ],
)
def test_no_person_fallback_or_implied_draw(reg, prior):
    r = solve(prior + "Mira paid $16 of it. How much does Mira owe?", reg)
    assert not r.answer.committed
    assert dict(references(r.premises[-1]))["it"] is None


@pytest.mark.parametrize(
    "period,want",
    [
        ("an eight-hour day", 96),
        ("an 8-hour day", 96),
        ("an 11-hour day", 132),
        ("a four-hour day", 48),
        ("an eleven-hour day", 132),
        ("8 hours", 96),
        ("an eight-day month", None),
    ],
)
def test_hourly_rate_and_explicit_enclosing_period(reg, period, want):
    r = solve(
        f"Omar studies 12 minutes an hour. How many minutes does Omar study in {period}?", reg
    )
    assert r.value == want


@pytest.mark.parametrize("article", ["the ", ""])
def test_calculation_article_omission_keeps_host_reference(reg, article):
    r = solve(f"What is {article}perimeter of a rhombus if it has a side of 6 meters?", reg)
    assert r.value == 24
    assert dict(references(r.premises[0]))["it"].surface == "rhombus"
    assert solve(f"What is {article}quotient of 48 and 6?", reg).value == 8


@pytest.mark.parametrize("count,want", [("two", 11), ("three", None)])
def test_group_marker_does_not_supply_a_missing_holder(reg, count, want):
    r = solve(
        f"Mira has 4 books. Nora has 7 books. How many books do the {count} of them have in total?",
        reg,
    )
    assert r.value == want


@pytest.mark.parametrize("determiner", ["an", "this", "the the", "those"])
def test_omission_cannot_erase_an_explicit_competitor(reg, determiner):
    r = solve(f"What is {determiner} area of a square with a side of 5 meters?", reg)
    assert not r.answer.committed


def test_generic_addressee_and_object_are_local_variables(reg):
    r = solve(
        "If you are a teacher, then you are a worker. If a box is red then it is large. "
        "Is it true that Mira is a worker?",
        reg,
    )
    assert r.value == "undetermined"
    for premise in r.premises:
        bound = [
            u.features["local_binder"] for u in premise.units if u.features.get("local_binder")
        ]
        assert len(bound) == 2 and bound[0] == bound[1]
        assert all(t is PATTERN for _, t in references(premise))
    assert references(r.question) == [("it", PATTERN)]


def test_impersonal_construction_does_not_choose_a_competing_person(reg):
    r = solve(
        "Mira writes 10 pages per hour. Nora writes 15 pages per hour. "
        "How long will it take her to write 30 pages?",
        reg,
    )
    assert not r.answer.committed
    assert dict(references(r.question))["her"] is None


def test_closed_roles_cannot_relabel_a_different_part_of_speech(reg):
    from types import SimpleNamespace

    from rulekit.data.grammatical_roles import collect_roles
    from rulekit.data.schemas import CategoriesDoc

    doc = CategoriesDoc(
        format="rulekit/categories@1",
        grammatical_roles={"subject": {"kind": "expletive", "categories": ["definite_article"]}},
    )
    with pytest.raises(ValueError, match="unlicensed grammatical form"):
        collect_roles([SimpleNamespace(categories=[doc])], reg.category_members, reg.lexicon)


def test_audit_reports_an_unrecognized_question_without_stopping(project, monkeypatch):
    from types import SimpleNamespace

    from rulekit.validation import generation_coverage

    sample = SimpleNamespace(text="Mira owns a desk.", interpretation=None, reference_year=None)
    monkeypatch.setattr(
        generation_coverage, "generate_ask_scenario", lambda *args, **kwargs: sample
    )
    item = SimpleNamespace(
        id="ask/lookup",
        supported_modes=("ask_only",),
        supported=True,
        blockers=(),
        contextual_forms=(),
        evidence_strategy=None,
    )
    row = generation_coverage.inspect_target(project, None, item, seeds=(3,))
    assert row["status"] == "missing question"
    assert row["reasons"] and row["seed"] == 3 and row["samples"] == 1
