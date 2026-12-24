"""Group-scoped ratio adoption retains ownership and explicit populations."""
from pathlib import Path
import pytest
from rulekit.data.project import load_project
from rulekit.kernel.engine import solve
from rulekit.kernel.model import SpecificationEvidence

@pytest.fixture(scope='module')
def reg():
    return load_project(Path('projects/curated')).registry


def plan(group='family', adoption='everyone'):
    return (f'Mira is making coffee for her {group}. '
            'She knows her mom drinks a 10-ounce cup of coffee and uses 2 ounces of coffee. '
            f'She will use this same ratio for {adoption}. '
            f'Her {group} has 5 people and each of them wants a 6-ounce cup of coffee. '
            'How many ounces of coffee does she need?')


@pytest.mark.parametrize('group', ['family', 'household', 'team'])
@pytest.mark.parametrize('adoption', ['everyone', 'her {group}', "Mira's {group}"])
def test_owned_group_and_reference_variants(reg, group, adoption):
    result=solve(plan(group,adoption.format(group=group)),reg)
    assert result.answer.value==pytest.approx(6),result.answer
    assert not result.deficiencies(),result.deficiencies()
    scoped=[r for r in result.store.by_kind(SpecificationEvidence) if r.kind in ('context','target')]
    assert len(scoped)==2
    assert all(r.scope_ref.owner.head=='mira' for r in scoped)


@pytest.mark.parametrize('group', ['family', 'household', 'team'])
def test_named_owner_and_unowned_group(reg, group):
    for text in (plan(group).replace('her '+group,"Mira's "+group).replace('Her '+group,"Mira's "+group),
                 plan(group).replace('her '+group,'the '+group).replace('Her '+group,'The '+group)):
        result=solve(text,reg)
        assert result.answer.value==pytest.approx(6),result.answer
        assert not result.deficiencies(),result.deficiencies()


@pytest.mark.parametrize('edit', [
    lambda q:q.replace('Her family has',"Nora's family has"),
    lambda q:q.replace('Her family has','Her team has'),
    lambda q:q.replace('Her family has','The family has'),
    lambda q:q.replace('for everyone',"for Nora's family"),
    lambda q:q.replace('same ratio','different ratio'),
    lambda q:q.replace('5 people','5 machines'),
    lambda q:q.replace('5 people','5.5 people'),
    lambda q:q.replace('Her family has 5 people','Her family has 5 people and 3 children'),
    lambda q:q.replace('a 6-ounce cup of coffee','a 6-ounce cup of tea'),
    lambda q:q.replace('She will use this same ratio for everyone. ',''),
    lambda q:q.replace('Mira is making coffee for her family. ',''),
    lambda q:q.replace('Her family has','Her large family has'),
])
def test_scope_and_universal_reference_boundaries(reg, edit):
    assert solve(edit(plan()),reg).answer.kind=='decline'


def test_universal_population_reference_is_not_food_specific(reg):
    text=('Mira is making clay for her team. '
          'An 8-kilogram box of clay requires 1 kilogram of water. '
          'She uses the same ratio for everyone. '
          'Her team has 12 workers and each of them needs a 6-kilogram box of clay. '
          'How many kilograms of water does Mira need?')
    result=solve(text,reg)
    assert result.answer.value==9,result.answer
    assert not result.deficiencies(),result.deficiencies()


@pytest.mark.parametrize("spec, ingredients, yield_, target, answer", [
    ("recipe", "4 lemons", "1 liter of lemonade", "2 liters of lemonade", 8),
    ("procedure", "3 bottles", "2 liters of water", "8 liters of water", 12),
    ("rule", "9 snacks", "40 litres of vinegar", "80 litres of vinegar", 18),
])
def test_measured_output_needs_the_same_explicit_specification(reg, spec, ingredients, yield_, target, answer):
    item = ingredients.split()[-1]
    question = f"How many {item} does Nora need?"
    for link in ("for every", "per"):
        text = f"The {spec} uses {ingredients} {link} {yield_}. "
        result = solve(text + question, reg)
        assert not result.answer.committed
        reference, = result.store.by_kind(SpecificationEvidence)
        assert reference.kind == "reference" and reference.scope == spec
        application = f"Nora follows that {spec} to make {target}. "
        assert solve(text + application + question, reg).value == answer
        assert not solve(text + application.replace(spec, "plan") + question, reg).answer.committed


def test_measured_output_profiles_link_products_and_quantities():
    from rulekit.generation import generate_candidate
    project = load_project("projects/curated")
    for link in ("every", "per"):
        kinds = set()
        for seed in (17, 29, 43, 61, 89):
            candidate = generate_candidate(project, seed=seed, generation_mode="strict",
                rule_id=f"arithmetic/specification-ratio-counted-{link}-measured-output")
            assert candidate.clean_reading and candidate.target_status == "matched"
            fact, = solve(candidate.sentence, project.registry).store.by_kind(SpecificationEvidence)
            kinds.add(fact.input_item)
            if fact.input_item == "lemon":
                assert 3 <= fact.value <= 5 and fact.output_value == 1
                assert fact.output_item == "lemonade"
            else:
                assert (fact.input_item, fact.value, fact.output_item, fact.output_value) == ("bottle", 4, "water", 2)
        assert kinds == {"lemon", "bottle"}
