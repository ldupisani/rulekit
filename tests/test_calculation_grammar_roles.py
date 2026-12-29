"""Synthetic contrasts for local grammatical roles and their referents."""

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_ask_scenario
from rulekit.kernel.engine import solve
from rulekit.kernel.operands import statement
from rulekit.validation.grammatical_roles import audit_roles


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/curated"))


@pytest.fixture(scope="module")
def reg(project):
    return project.registry


SCHEDULE = "$37 per month at 0 percent annual interest for 3 years"


@pytest.mark.parametrize(
    "subject,verb,target,actor",
    [
        ("I", "save", "I", "speaker"),
        ("You", "save", "you", "addressee"),
        ("Mary", "saves", "Mary", "name:mary"),
        ("Nora", "saves", "she", "name:nora"),
        ("Elias", "saves", "he", "name:elias"),
        ("The teacher", "saves", "the teacher", "role:teacher"),
        ("The chef", "saves", "she", "role:chef"),
    ],
)
def test_actor_is_evidence_in_both_orders(reg, subject, verb, target, actor):
    premise = f"{subject} {verb} {SCHEDULE}"
    question = f"How much will {target} have"
    for text in [
        f"{premise}. {question}?",
        f"If {premise}, {question}?",
        f"{question} if {premise}?",
    ]:
        result = solve(text, reg, tracing=True, retain_ask=True)
        assert result.value == 1332
        assert result.matched_ask(reg)[1]["actor"] == actor
        (deposit,) = result.facts()
        assert dict(deposit.fields)["actor"] == actor
        assert text[deposit.start : deposit.end] == premise
        assert deposit.provenance.assumption == ("." not in text)
        assert any(o.dimension == "person" for o in result.log.journal.observations)
        assert solve(text, reg, tracing=False).value == result.value


@pytest.mark.parametrize(
    "clause",
    [
        "Mary save",
        "I saves",
        "You saves",
        "Me save",
        "Him saves",
        "The teacher save",
        "An engineer saves",
        "The mugs save",
        "Our saves",
        "They saves",
        r"$\mathrm{Mary}$ saves",
        "Mary and Nora save",
    ],
)
def test_personal_subject_needs_a_licensed_form(reg, clause):
    assert statement(f"{clause} {SCHEDULE}.", reg) is None


@pytest.mark.parametrize(
    "subject,target",
    [
        ("I save", "Mary"),
        ("You save", "I"),
        ("Mary saves", "you"),
        ("Mary saves", "Nora"),
        ("The teacher saves", "the chef"),
        ("They save", "they"),
        ("She saves", "she"),
        ("We save", "we"),
    ],
)
def test_person_scope_never_invents_an_owner_or_distribution(reg, subject, target):
    text = f"{subject} {SCHEDULE}. How much will {target} have?"
    assert not solve(text, reg).answer.committed


def test_joint_savings_are_not_individual_balances(reg):
    premise = f"We save {SCHEDULE} together."
    assert solve(f"{premise} How much will we have?", reg).value == 1332
    for who in ("I", "you", "they"):
        assert not solve(f"{premise} How much will {who} have?", reg).answer.committed


def test_ownership_and_competition(reg):
    second = "Nora saves $31 per month at 0 percent annual interest for 3 years"
    first = f"Mary saves {SCHEDULE}"
    for prefix in (f"{first}. {second}.", f"{second}. {first}."):
        for actor, want in (("Mary", 1332), ("Nora", 1116), ("she", None)):
            result = solve(f"{prefix} How much will {actor} have?", reg, tracing=True)
            assert result.value == want
            if want:
                assert all(
                    dict(f.fields)["actor"] == "name:" + actor.casefold()
                    for step in result.answer.proof.steps
                    for f in step.evidence
                )
    assert not solve(f"{first}. If {second}, how much will Mary have?", reg).answer.committed
    assert not solve(f"{first}. {first}. How much will Mary have?", reg).answer.committed
    assert not solve(f"{first}. {second}. How much will she have?", reg).answer.committed


def test_prior_reference_forms_are_constraints(reg):
    given = f"Mira starts with $16. She saves {SCHEDULE}."
    assert solve(given + " How much will she have?", reg).value == 1348
    assert not solve(given + " How much will he have?", reg).answer.committed
    assert not solve(f"She saves {SCHEDULE}. How much will Mira have?", reg).answer.committed


def test_only_the_host_can_control_a_lone_local_subject(reg):
    for text in (
        f"How much will Mira have if she saves {SCHEDULE}?",
        f"If she saves {SCHEDULE}, how much will Mira have?",
    ):
        for tracing in (True, False):
            result = solve(text, reg, tracing=tracing)
            assert result.value == 1332
            (deposit,) = result.facts()
            assert dict(deposit.fields)["actor"] == "name:mira"
            assert deposit.provenance.assumption
        assert not solve("Nora starts with $80. " + text, reg).answer.committed
    assert solve("What is Mira's average speed if she runs 9 km in 45 minutes?", reg).value == 12
    assert not solve(
        "She runs 9 km in 45 minutes. What is Mira's average speed?", reg
    ).answer.committed


@pytest.mark.parametrize(
    "runner,whose",
    [
        ("You run", "your"),
        ("I run", "my"),
        ("Mary runs", "her"),
        ("Mary runs", "Mary's"),
        ("Mira runs", "Mira’s"),
        ("The chef runs", "the chef's"),
    ],
)
def test_possessor_of_a_measurement(reg, runner, whose):
    result = solve(f"{runner} 9 km in 45 minutes. What is {whose} average speed?", reg)
    assert result.value == 12


def test_reference_competition_and_case(reg):
    given = "Rosa runs 8 km in 32 minutes. Nora runs 6 km in 30 minutes."
    assert solve(given + " What is Nora's average speed?", reg).value == 12
    for form in ("her", "Nora", "my", "I", "its"):
        assert not solve(f"{given} What is {form} average speed?", reg).answer.committed
    trade = "Nora bought shares for $84 and sold them for $126."
    assert solve(trade + " How much did she pay for the shares?", reg).value == 84
    assert not solve(trade + " How much did I pay for the shares?", reg).answer.committed


@pytest.mark.parametrize(
    "actor,claim,ask",
    [
        ("name:nora", "Nora runs", "Nora's"),
        ("speaker", "I run", "my"),
        ("role:teacher", "The teacher runs", "the teacher's"),
    ],
)
def test_realization_matches_the_locked_participant(project, actor, claim, ask):
    form = next(
        plan.form
        for plan in project.registry.notation.generation["pace"]
        if plan.question.fields["action"] == "speed"
    )
    sample = generate_ask_scenario(
        project,
        ask_id="ask/calculation-pace",
        ask_form=form,
        seed=8,
        scenario_mode="answerable",
        locked_bindings={"actor": actor},
    )
    assert sample.text.startswith(claim + " ")
    assert ask + " average speed" in sample.question
    assert sample.query["actor"] == actor


@pytest.mark.parametrize(
    "article,model", [("an", "ideal"), ("a", "perfect"), ("a", "ideal"), ("an", "perfect")]
)
def test_article_variation_does_not_choose_a_physical_model(reg, article, model):
    text = f"3 mol of {article} {model} gas occupies 7 L at 280 K. What is the pressure of the gas?"
    assert solve(text, reg).value == pytest.approx(3 * 8.31446261815324 * 280 / 0.007)


def test_discovery_and_controlled_omission(reg):
    two = (
        "Rectangle ABC has a length of 4 meters and a width of 7 meters. "
        "Rectangle DEF has a length of 9 meters and a width of 5 meters. "
    )
    for query, want in [
        ("Find area of rectangle ABC.", 28),
        ("What is the area of rectangle DEF?", 45),
        ("What is area of the rectangle?", None),
        ("What is the area of it?", None),
        ("Find the area of rectangle XYZ.", None),
    ]:
        assert solve(two + query, reg).value == want
    result = solve(two + "Find area of rectangle ABC.", reg, tracing=True)
    assert {u.features.get("omitted_article") for u in result.question.units} >= {
        "description",
        "definite",
    }
    assert any(o.dimension == "discourse" for o in result.log.journal.observations)


def test_figure_identity_stays_with_the_controlled_subject(reg):
    sides = "a length of 4 meters and a width of 7 meters"
    for text in (
        f"What is the area of rectangle ABC if it has {sides}?",
        f"If it has {sides}, find area of rectangle ABC.",
    ):
        result = solve(text, reg)
        assert result.value == 28
        (fact,) = result.facts()
        assert dict(fact.fields)["figure"] == "ABC"
        assert fact.provenance.assumption
    assert not solve(f"A rectangle has {sides}. Find area of rectangle ABC.", reg).answer.committed
    assert not solve(
        f"Find area of rectangle ABC if rectangle DEF has {sides}.", reg
    ).answer.committed


def test_ellipsis_respects_definiteness_and_number(reg):
    single = "The list contains 7, 9, 11."
    plural = "The numbers are 7, 9, 11."
    for subject, allowed, wrong in [(single, "its", "their"), (plural, "their", "its")]:
        assert solve(f"{subject} What is {allowed} mean?", reg).value == 9
        assert not solve(f"{subject} What is {wrong} mean?", reg).answer.committed
    sample = solve(single + " What is mean of the list?", reg)
    assert sample.value == 9
    assert any(u.features.get("definiteness") == "definite" for u in sample.question.units)
    for prompt in ("What is the mean of list?", "What is the mean of a list?"):
        assert not solve(single + " " + prompt, reg).answer.committed


def test_reference_inventory_includes_ordinary_readers_and_expanded_positions(reg):
    rows = list(audit_roles(reg))
    assert {r["rule"] for r in rows} == {r.id for r in (*reg.rules, *reg.ask_forms)}
    assert any(
        p["optional"] and p["literals"]
        for r in rows
        if r["reader"] == "ordinary"
        for p in r["positions"]
    )
    assert any(r["omissions"] for r in rows if r["rule"] == "ask/calculation-geometry")
    assert any(
        "subject" in p["roles"]
        for r in rows
        if r["rule"] == "calculation/deposit"
        for p in r["positions"]
    )


def test_explore_confirms_only_the_agreeing_inflection(project):
    from rulekit.generation.rule_explorer import ExploreIndex, ExploreUseInput

    index = ExploreIndex(project)
    rule = "calculation/deposit"
    for form in ("saved", "saving", "me"):
        assert index.selected_use(rule, "sentence", [0], form, "category") is None
    _, _, hit = index.selected_use(rule, "sentence", [0], "saves", "category")
    assert hit["membership"]["inflected_from"] == "save"
    assert not hit["membership"]["direct"]
    assert not project.registry.word_in_category("saves", hit["category"])
    for who, confirmed in (("Nora", True), ("I", False)):
        result = index.check_use(
            ExploreUseInput(
                fingerprint=index.fingerprint,
                rule_id=rule,
                scope="sentence",
                path=[0],
                route="category",
                word="saves",
                senses=hit["lexical_senses"],
                text=f"{who} saves {SCHEDULE}.",
            )
        )
        assert (result["status"] == "confirmed") is confirmed


@pytest.mark.parametrize(
    "word,expected",
    [
        ("hour", "an"),
        ("university", "a"),
        ("8%", "an"),
        ("8-hour", "an"),
        ("11-hour", "an"),
        ("4-hour", "a"),
        ("20%", "a"),
        ("perfect", "a"),
        ("ideal", "an"),
    ],
)
def test_article_realization_uses_the_spoken_onset(reg, word, expected):
    from rulekit.generation.fillers import indefinite_article_for_surface

    assert indefinite_article_for_surface(word, reg) == expected


def test_ordinary_definiteness_still_controls_unit_projection(reg):
    tail = " Nora buys 6 mugs. How much does Nora spend?"
    assert solve("A mug costs $7." + tail, reg).value == 42
    for rate in ("The mug costs $7.", "Mugs cost $7."):
        assert not solve(rate + tail, reg).answer.committed


def test_compile_rejects_bypasses_of_closed_roles(reg):
    from rulekit.data.notation import compile_notation
    from rulekit.data.schemas import AskRule, NotationDoc, PatternRule

    ask = AskRule(
        id="ask/lookup",
        match={"question": [{"slot": "lookup", "span": True, "syntax": ["+ x:symbol"]}]},
        resolves={"consumer": "calculation", "operation": "lookup"},
    )
    for pattern, error in [
        ("the x:num", "expected grammatical role"),
        ("it x:num", "expected grammatical role"),
        ("^marker.unregistered x:num", "unlicensed grammatical marker"),
        ("^marker.definite_article x:num", "unlicensed grammatical marker"),
        ("^subject.unknown x:num", "unknown participant"),
        ("^indefinite? x:num", "unlicensed article omission"),
        ("^definite? x:num", "unlicensed article omission"),
        ("^definite", "article without"),
        ("^reference.source x:num", "unlicensed definite reference"),
        ("^present.saving_base x:num", "adjacent subject"),
        ("x:num actor=unbound", "conflicting participant"),
    ]:
        rule = PatternRule(
            id="test/source",
            match={"sentence": [{"slot": "source", "span": True, "syntax": [pattern]}]},
            consumes=["source"],
            emits=[{"fact": "declaration", "kind": "source"}],
        )
        doc = NotationDoc(
            format="rulekit/notation@1",
            sources={"lookup": ["source"]},
            skeleton={"article": ["the"], "pronoun": ["it"]},
            article_omissions={"definite": ["y:num"]},
        )
        with pytest.raises(ValueError, match=error):
            compile_notation(
                [doc],
                [rule],
                [ask],
                reg.category_members,
                reg.category_members,
                lexicon=reg.lexicon,
                grammatical_roles=reg.grammatical_roles,
            )
