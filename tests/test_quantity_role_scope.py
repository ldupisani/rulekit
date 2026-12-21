"""A counted phrase must retain its role through reading and commitment."""
import pytest

from rulekit.kernel.engine import solve
from rulekit.kernel.model import Expenditure, Quantity


@pytest.mark.parametrize("statement,question,expected", [
    ("Mary sold 3 bags of sugar per house in her subdivision. There were 4 houses in her subdivision.",
     "How many bags did Mary sell in total?", 12),
    ("Mira received 5 pieces of candy per shop in the neighborhood. There were 6 shops in the neighborhood.",
     "How many pieces did Mira receive?", 30),
    ("Mary sold 3 bags of sugar.", "How many bags did Mary sell in total?", 3),
    ("Mary sold 3 bags of sugar per house in her subdivision.", "How many bags did Mary sell?", None),
    ("Mary sold 3 bags of sugar per house in her subdivision. There were 4 shops in her subdivision.",
     "How many bags did Mary sell?", None),
    ("Mary sold 3 bags of sugar per house in her subdivision. There were 4 houses in his subdivision.",
     "How many bags did Mary sell?", None),
    ("Mary sold 3 bags of sugar per house in her subdivision. There were 4 houses in her subdivision.",
     "How many bags did Mary buy?", None),
    ("Mary sold 3 bags of sugar per house in her subdivision. There were 4 houses in her subdivision.",
     "How many bags did John sell?", None),
    ("Mira paid 6 cents for the initial payment.", "How many cents did Mira pay?", 6),
    ("Mira sold 35 minutes.", "How many minutes did Mira sell?", 35),
    ("Mira had 8 feet.", "How many feet did Mira have?", 8),
    ("Mira had 8 cups of juice.", "How many cups did Mira have?", 8),
])
def test_scoped_event_totals(registry, statement, question, expected):
    result = solve(f"{statement} {question}", registry)
    assert result.value == expected, (result.answer, result.store.facts)


@pytest.mark.parametrize("text", [
    "Mary started 3 pieces of peach per house in her subdivision. How many pieces did Mary start?",
    "Mira sold for 35 minutes. How many minutes did Mira sell?",
    "Mira consumed for 2 hours. How many hours did Mira consume?",
    "Mira paid an 6 additional cents for the initial payment. How many cents did Mira pay in total?",
    "Mira had 8 ft of pancakes. Mira had 2 feet of pencils. How many feet did Mira have?",
    "Mira had 8 gallons of books. How many gallons did Mira have?",
    "Mira had 8 grams of letters. How many grams did Mira have?",
    "Mira had 8 cups of books. How many cups did Mira have?",
])
def test_unlicensed_roles_cannot_fall_back_to_unqualified_events(registry, text):
    result = solve(text, registry)
    assert not result.answer.committed
    assert not result.store.by_kind(Quantity)
    assert not result.store.by_kind(Expenditure)


@pytest.mark.parametrize("count,second,expected", [
    (10, "half", None), (14, "half", 2), (14, "one third", None), (21, "one third", 4),
])
@pytest.mark.parametrize("inline", [False, True])
def test_staged_allocation_requires_whole_subgroups(registry, count, second, expected, inline):
    from rulekit.kernel.model import PartitionQuantity

    if inline:
        statement = (
            f"In a university with {count} students, five sevenths enrolled in science courses, "
            f"{second} of the remaining enrolled in business courses, and the rest enrolled in humanities courses."
        )
    else:
        statement = (
            f"A university has {count} students. Five sevenths enrolled in science courses, "
            f"{second} of the remaining enrolled in business courses. The rest enrolled in humanities courses."
        )
    result = solve(statement + " How many students enrolled in humanities courses?", registry)
    assert result.value == expected, result.answer
    groups = result.store.by_kind(PartitionQuantity)
    assert len(groups) == (0 if expected is None else 3)
    if groups:
        assert sum(g.value for g in groups) == count


def test_complement_cannot_allocate_fractional_members(registry):
    result = solve(
        "A university has 7 students. Half enrolled in science courses. "
        "The rest enrolled in business courses. How many students enrolled in business courses?",
        registry,
    )
    assert not result.answer.committed


@pytest.mark.parametrize("modal", ["should", "may", "must", "could", "might"])
def test_possible_capacity_cannot_become_observed_inventory(registry, modal):
    result = solve(
        f"Every box has 5 beds, which may fit 9 guests each, and a desk, which {modal} fit 2 guests.",
        registry,
    )
    assert not result.store.by_kind(Quantity)
    assert not any(getattr(f, "kind", "") == "capacity-reservation-fittings" for f in result.store.facts)


@pytest.mark.parametrize("change,expected", [
    ("income", 133), ("salary", None),
])
def test_group_average_attributes_belong_to_one_account(registry, change, expected):
    result = solve(
        "Half of 14 workers receive an average of $13 in income each year "
        f"while the rest receive an average of $6 in {change} each year. "
        "What is the total amount of money those 14 workers get per year?",
        registry,
    )
    assert result.value == expected, result.answer


def test_detached_rate_suffix_is_not_a_standalone_complement(registry):
    result = solve(
        "Half of 14 workers receive an average of $13 each year. "
        "While the rest gets an average of $6 each year. "
        "What is the total amount of money those 14 workers get per year?",
        registry,
    )
    assert not result.answer.committed


@pytest.mark.parametrize("ending", ["much", "many"])
@pytest.mark.parametrize("verb,ok", [
    ("transport", False), ("transports", True), ("transported", True), ("transporting", False),
])
def test_transport_agreement_is_lexical(registry, ending, verb, ok):
    result = solve(f"The worker {verb} twice this {ending}.", registry)
    rule = "arithmetic/anaphoric-multiplier-standard-" + ending
    assert any(f.provenance.source == rule for f in result.store.facts) == ok


@pytest.mark.parametrize("activity,resource,requirement,accepted", [
    ("produced", "clay", "needed", True),
    ("made", "clay", "needed", True),
    ("drank", "tea", "needed", True),
    ("ate", "sugar", "needed", True),
    ("drank", "clay", "needed", False),
    ("produces", "clay", "needed", False),
    ("made", "clay", "needs", False),
    ("making", "clay", "needed", False),
    ("eaten", "sugar", "needed", False),
])
def test_observed_ratio_requires_compatible_finite_clauses(
    registry, activity, resource, requirement, accepted
):
    text = (f"Mira knew the worker {activity} a 10-gram cup of {resource} "
            f"and {requirement} 2 grams of sugar.")
    result = solve(text, registry)
    assert any(f.provenance.source == "arithmetic/observed-input-output-ratio"
               for f in result.store.facts) == accepted


@pytest.mark.parametrize("rule,control,edits", [
    ("observed-input-output-ratio",
     "Mira knows the worker makes a 10-gram cup of clay and needs 2 grams of clay.",
     [("knows", "know"), ("a 10-gram", "10-gram")]),
    ("retained-count-and-remaining-movement",
     "6 of the goats stay in their own cage, and the remaining goats go into a display cage.",
     [("of the", "of"), ("the remaining", "remaining")]),
])
def test_references_and_agreement_hold_independently(registry, rule, control, edits):
    def matches(text):
        return any(f.provenance.source == "arithmetic/" + rule for f in solve(text, registry).store.facts)

    assert matches(control)
    for old, new in edits:
        assert not matches(control.replace(old, new))


@pytest.mark.parametrize("place,identified", [("the tower", True), ("tower", False), ("tube", False)])
def test_an_unidentified_purpose_does_not_erase_the_rectangle(registry, place, identified):
    result = solve(f"Mira cuts a 4-foot by 3-foot rectangle of paper for {place}.", registry)
    hit, = result.document.rule_results[0]
    assert hit.match.rule.id == "arithmetic/cut-measured-region"
    assert ("place" in hit.match.slots) == identified


@pytest.mark.parametrize("verb,base,measure,substance", [
    ("drank", "drink", "cups", "juice"),
    ("sold", "sell", "boxes", "chocolate"),
])
@pytest.mark.parametrize("span,expected", [
    (" in 1 day", 10), (" in 3 days", 26), (" in 2 weeks", None), ("", None),
])
def test_partitive_rate_is_local_to_the_comparison_span(registry, verb, base, measure, substance,
                                                       span, expected):
    from rulekit.kernel.model import Rate

    result = solve(
        f"Mira {verb} 4 {measure} of {substance} per day. "
        f"John {verb} 2 more than twice the number of {measure} Mira {verb}{span}. "
        f"How many {measure} did John {base}?", registry,
    )
    rate, = result.store.by_kind(Rate)
    assert rate.content_ref.head == substance and rate.per == "day"
    assert not any(q.entity == "mira" for q in result.store.by_kind(Quantity))
    assert result.value == expected, result.answer


@pytest.mark.parametrize("hypothesis,expected", [
    ("Mira sells 4 boxes of chocolate per day", 26),
    ("Mira sells 4 boxes of chocolate per month", None),
    ("Dena sells 4 boxes of chocolate per day", None),
    ("Mira buys 4 boxes of chocolate per day", None),
    ("Mira sells 4 boxes of chocolate per day and 5 boxes of candy per day", None),
])
def test_conditional_rate_cannot_escape_its_question(registry, hypothesis, expected):
    from rulekit.kernel.model import Rate

    premise = "John sells 2 more than twice the number of boxes Mira sells in 3 days."
    result = solve(f"{premise} If {hypothesis}, how many boxes does John sell?", registry)
    assert result.value == expected, (result.answer, result.store.facts)
    if expected is not None:
        rate, = result.store.by_kind(Rate)
        derived, = result.store.by_kind(Quantity)
        assert rate.provenance.assumption and derived.provenance.assumption
        assert not solve(premise + " How many boxes does John sell?", registry).answer.committed


@pytest.mark.parametrize("duration,basis,expected", [
    ("1 day", "day", 10), ("1 day", "month", None), ("3 days", "day", None),
])
@pytest.mark.parametrize("verb,action,item,content", [
    ("sells", "sell", "boxes", "chocolate"),
    ("drinks", "drink", "cups", "juice"),
])
def test_single_period_projection_requires_the_asked_basis(registry, duration, basis, expected,
                                                          verb, action, item, content):
    result = solve(
        f"John {verb} 2 more than twice the number of {item} Mira {verb} in {duration}. "
        f"If Mira {verb} 4 {item} of {content} per day, how many {item} does John {action} per {basis}?",
        registry,
    )
    assert result.value == expected, result.answer
    if expected is not None:
        assert result.answer.proof


@pytest.mark.parametrize("modifier,content,expected", [
    ("juice", "juice", 10), ("juice", "water", None), ("water", "juice", None),
])
def test_compared_material_cannot_change_across_a_rate(registry, modifier, content, expected):
    result = solve(
        f"John drinks 2 more than twice the number of {modifier} cups Mira drinks in 1 day. "
        f"If Mira drinks 4 cups of {content} per day, how many cups does John drink per day?",
        registry,
    )
    assert result.value == expected, result.answer
