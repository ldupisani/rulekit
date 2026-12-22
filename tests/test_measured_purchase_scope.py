"""One bounded purchase, independent observations and answer-local attribution."""

from dataclasses import replace

import pytest

from rulekit.data.project import compile_project_registry, load_project
from rulekit.generation import generate_candidate
from rulekit.kernel.engine import solve
from rulekit.kernel.model import BatchEvidence, Expenditure
from rulekit.server.api import TraceBody, trace_project


@pytest.fixture(scope="module")
def project():
    return load_project("projects/curated")


ATTRIBUTION = "single-purchase-cash-difference"
CASH = "She brought $12 with her and leaves with $4."


def flour(cash=CASH):
    return ("Nora goes to the store to buy flour. The flour costs $2 per pound. "
            f"{cash} How many pounds of flour did Nora buy?")


def between(event):
    return flour(f"She brought $12 with her. {event} Nora leaves with $4.")


@pytest.mark.parametrize("start,end,basis", [
    ("brought", "leaves", "prior-preparation"),
    ("brought", "left", "past"),
    ("brings", "leaves", "narrative-present"),
    ("brings", "left", None),
])
@pytest.mark.parametrize("link", [" and ", ". She "])
def test_clause_boundaries_do_not_select_time(project, start, end, basis, link):
    text = flour(f"She {start} $12 with her{link}{end} with $4.")
    result = solve(text, project.registry)
    opening, closing = result.store.by_kind(BatchEvidence)
    assert (opening.provenance.temporal_perspective, closing.provenance.temporal_perspective) == (start, end)
    assert opening.source_position < closing.source_position
    assert solve(text, project.registry, tracing=False).value == result.value
    if not basis:
        assert not result.answer.committed and not result.answer.assumptions
        assert result.log.purchase_scope is None
        return
    assert result.value == 4 and not result.deficiencies()
    assumption, = result.answer.assumptions
    assert assumption.id == ATTRIBUTION
    assert assumption.scope.basis == basis
    assert assumption.scope.actor == "nora" and assumption.scope.site == "store"
    assert assumption.sentences == tuple(range(len(result.premises)))
    assert not result.assumptions
    assert not any(f.provenance.assumption for f in result.store.facts)


def test_ordinary_policy_requires_confirmation_and_changes_review_identity(project):
    ordinary = compile_project_registry(project.doc.model_copy(update={"purchase_reading": "ordinary"}), project.packs)
    assert ordinary.fingerprint != project.registry.fingerprint
    for choice in (None, "other"):
        result = solve(flour(), ordinary, interpretation=choice)
        assert not result.answer.committed and not result.answer.assumptions
        assert not any(e.source == "inverse-measured-purchase" for e in result.log.entries)
        assert [o.id for o in result.answer.clarification.options] == [ATTRIBUTION]
    answer = solve(flour(), ordinary, interpretation=ATTRIBUTION).answer
    assert answer.value == 4 and answer.clarification.selected == ATTRIBUTION
    assert answer.assumptions[0].scope.item == "flour"
    assert dict(answer.proof.steps[-2].conclusion.fields)["origin"] == "confirmed"


@pytest.mark.parametrize("link", [" and ", ". She "])
def test_bare_carriage_and_compatible_denominations(project, link):
    result = solve(flour(f"She brought $12{link}leaves with 400 cents."), project.registry)
    assert result.value == 4
    assert result.answer.assumptions[0].scope.closing == 4
    for cash in (f"She brought £12{link}leaves with 400 cents.",
                 f"She brought $12{link}leaves with $14."):
        assert not solve(flour(cash), project.registry).answer.committed
    assert not solve(flour("She has $12. She leaves with $4."), project.registry).answer.committed


@pytest.mark.parametrize("text,amount", [
    ("Mira brought $12. How much money did Mira bring?", 12),
    ("Mira brings $12 with her. How many dollars does Mira bring?", 12),
    ("Mira spent $3 of her own money. How much did Mira spend?", 3),
    ("Mira spent 50 cents on a snack during the visit. How many dollars did Mira spend?", 0.5),
    ("Mira paid $7 for a notebook during the trip. How much money did Mira pay?", 7),
    ("Mira brought $12. How much money does Mira have?", None),
    ("Mira brought $12. How much money will Mira bring?", None),
    ("Mira brought $12. How much money did Leo bring?", None),
    ("Mira brought $12. How many books did Mira bring?", None),
    ("Mira spent $3 of her own money. How much money did Mira bring?", None),
    ("Mira spent $3 of her own money. How much money did Mira spend yesterday?", None),
])
def test_cash_readers_preserve_direct_event_recall(project, text, amount):
    result = solve(text, project.registry)
    assert result.value == amount and not result.answer.assumptions
    if amount is not None:
        assert result.answer.proof.steps[0].evidence == tuple(result.store.facts)
        assert not result.deficiencies()


@pytest.mark.parametrize("text,form,expected", [
    ("Nora wants to visit the store.", "visit", "verb"),
    ("Nora spent $2 on a snack during the visit.", "visit", "noun"),
    ("All glarps print the report.", "print", "verb"),
    ("Every plinx loads the truck.", "loads", "verb"),
    ("All glarps prints the report.", "prints", "noun"),
    ("Every plinx load the truck.", "load", "noun"),
])
def test_count_homographs_respect_the_local_grammar(project, text, form, expected):
    result = solve(text, project.registry)
    unit, = (u for u in result.premises[0].units if u.surface == form)
    assert unit.sense() == expected


def test_stated_attribution_needs_no_default(project):
    text = ("Mira goes to buy a ribbon. The ribbon costs $2 per yard. "
            "She brought $12 with her and left with $4. She spent all the difference on the ribbon. "
            "How many yards of ribbon did Mira buy?")
    result = solve(text, replace(project.registry, purchase_reading="ordinary"))
    assert result.value == 4 and not result.answer.assumptions and not result.deficiencies()
    assert result.log.purchase_scope.site is None
    step = result.answer.proof.steps[-2]
    assert dict(step.conclusion.fields)["origin"] == "stated"
    assert step.evidence[0].provenance.sentence == 3
    for bad in ("on a snack", "on the flour"):
        assert not solve(text.replace("on the ribbon", bad), project.registry).answer.committed


@pytest.mark.parametrize("event,value", [
    ("She spent $2 on a snack.", 3),
    ("She paid $2 for a sandwich.", 3),
    ("She also spent 100 cents on a snack.", 3.5),
    ("She also spent $2 on a sandwich during the visit.", 3),
    ("She paid $2 for a sandwich during the visit.", 3),
    ("She spent $2 on a snack. She paid $2 for a sandwich.", 2),
    ("Leo spent $2 on a snack.", 4),
    ("Her brother spent $2 of his own money.", 4),
])
def test_expenses_are_accounted_once_and_only_for_this_buyer(project, event, value):
    result = solve(between(event), project.registry)
    assert result.value == value and not result.deficiencies()
    assert result.log.consumed_expenditure_keys == {e.key() for e in result.store.by_kind(Expenditure)}
    assumption, = result.answer.assumptions
    assert (3 in assumption.sentences) == (value != 4)
    assert (assumption.scope.expenses[0].deduction is None) == (value == 4)
    assert len(result.answer.proof.steps) == 3 + len(assumption.scope.expenses)


@pytest.mark.parametrize("text", [
    between("She bought a snack."),
    between("She paid a fee."),
    between("She received some money."),
    between("She received $2."),
    between("She spent $2 of her own money."),
    between("She spent $2 on flour."),
    between("She spent £2 on a snack."),
    between("She spent $8 on a snack."),
    between("She spent $9 on a snack."),
    between("She spent $2 on a snack yesterday."),
    between("She spent $2 on a snack. She spent all the difference on flour."),
    between("Her brother spent $2 of her own money."),
    flour(CASH + " She spent $2 on a snack."),
    flour(CASH + " She left with $4."),
    flour("She brought $12 with her. Mira leaves with $4."),
    flour("She brought $12 with her yesterday and leaves with $4 today."),
    flour("She usually brings $12 with her and leaves with $4."),
    flour("She brought $12 with her and will leave with $4."),
    flour("She brought $12 with her and leaves with $12."),
    flour().replace("goes", "went"),
    flour().replace("goes", "usually goes"),
    flour().replace("did Nora", "does Nora"),
    flour().replace("did Nora", "will Nora"),
    flour().replace("did Nora", "did he"),
    flour().replace("of flour", "of sugar"),
    flour().replace("The flour", "Nora goes to buy flour. The flour"),
    between("She spend $2 on a snack."),
])
def test_confirmation_cannot_override_bad_or_unexplained_evidence(project, text):
    for choice in (None, ATTRIBUTION):
        answer = solve(text, project.registry, interpretation=choice).answer
        assert not answer.committed and not answer.assumptions
        assert answer.proof is None


@pytest.mark.parametrize("action", ["spent $2 on", "paid $2 for"])
def test_designer_links_sources_and_shows_why_a_payment_counts(project, action):
    text = flour(CASH + f" She also {action} a snack during the trip.")
    trace = trace_project(project, TraceBody(text=text))
    assert trace["answer"]["value"] == 3
    scope = trace["answer"]["assumptions"][0]["scope"]
    assert scope["expenses"][0]["deduction"] == 2
    field = trace["deixis"]["field"]
    assert field["place"]["loci"][0]["object"] == "store"
    assert [(p["role"], p["sentence"]) for p in field["time"]["periods"]] == [
        ("purchase-purpose", 0), ("purchase-quote", 1), ("purchase-cash-opening", 2),
        ("purchase-cash-closing", 2), ("purchase-expense", 3),
    ]
    assert field["time"]["selections"][0]["sentence"] == 4
    change, expense, allocation, measure = trace["semantic"]["proof"]["steps"]
    assert change["conclusion"]["fields"]["decrease"] == 8
    assert expense["conclusion"]["fields"]["included"]
    assert allocation["conclusion"]["fields"] == {
        "origin": "assumed", "item": "flour", "amount": 6, "currency": "dollar",
    }
    assert measure["conclusion"]["fields"]["value"] == 3
    assert len(change["evidence"]) == 2 and len(measure["evidence"]) == 1


def test_designer_keeps_cash_evidence_on_unresolved_purchase(project):
    trace = trace_project(project, TraceBody(text=between("She also bought a snack.")))
    assert not trace["answer"]["committed"] and trace["answer"]["clarification"]
    time = trace["deixis"]["field"]["time"]
    assert not time["selections"]
    assert [p["value"] for p in time["periods"] if p["role"].startswith("purchase-cash-")] == [12, 4]


@pytest.mark.parametrize("rule", [
    "carried-cash", "departing-cash", "cash-carried-and-returned", "cash-carried-and-returned-without-pronoun",
    "spending-own-funds", "spending-during-outing", "spent-whole-difference",
])
def test_purchase_grammar_generates_cleanly(project, rule):
    for seed in (17, 29, 43):
        c = generate_candidate(project, rule_id="arithmetic/" + rule, seed=seed, generation_mode="strict")
        assert c.target_status == "matched" and c.clean_reading and not c.deficiencies, c.sentence
        if rule.startswith("cash-carried-and-returned"):
            opening, closing = solve(c.sentence, project.registry).store.by_kind(BatchEvidence)
            assert opening.measure == closing.measure and opening.value > closing.value


@pytest.mark.parametrize("rule", ["spending-during-outing", "spent-whole-difference"])
def test_purchase_generation_profiles_preserve_unusual_goods(project, rule):
    def sample(seed, **locks):
        c = generate_candidate(project, rule_id="arithmetic/" + rule, seed=seed,
                               generation_mode="strict", locked_bindings=locks)
        assert c.clean_reading and not c.deficiencies, c.sentence
        event, = solve(c.sentence, project.registry).store.by_kind(BatchEvidence)
        return event.container or event.measure

    items = [sample(seed) for seed in (0, 1, 2, 3)]
    for category in ("food", "tangible_commercial_product"):
        assert any(project.registry.word_in_category(item, category) for item in items)
    assert sample(17, item="the ribbon") == "ribbon"
