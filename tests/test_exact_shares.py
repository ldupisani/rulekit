"""A rational share belongs to its own group and survives the proof."""
import json
from fractions import Fraction

import pytest

from rulekit.kernel.engine import solve
from rulekit.kernel.evaluate import ArithmeticLog, evaluate
from rulekit.kernel.quantity_account import IncompleteAccount, whole_count
from rulekit.numeric import exact_value


@pytest.mark.parametrize("share", [
    "six tenths", "three fifths", "three-fifths", "6/10", "60%", "60 percent",
])
def test_equivalent_shares(registry, share):
    result = solve(f"Nora denied {share} of the 15 students from Ashton. "
                   "What fraction of the students did Nora deny?", registry)
    assert result.answer.exact_value == "3/5"
    assert json.loads(json.dumps(result.value)) == 0.6
    assert result.log.entries[-1].result.ratio == Fraction(3, 5)
    split = solve(f"There are 60 workers in a warehouse. {share.capitalize()} are absent. "
                  "One third of the workers who are present are in the office. "
                  "The rest are in the garden. How many workers are in the garden?", registry)
    assert split.value == 16
    assert {"3/5", "1/3", "24", "8"} <= {exact_value(e.result) for e in split.log.entries}


def test_fraction_math_and_near_integer():
    log = ArithmeticLog()
    third = evaluate("1 / 3", log=log)
    assert evaluate("x + x + x", {"x": third}).ratio == 1
    assert evaluate("x ** 2", {"x": third}).ratio == Fraction(1, 9)
    assert exact_value(evaluate("sin(x)", {"x": third})) is None
    assert exact_value(log.entries[0].result) == "1/3"
    with pytest.raises(IncompleteAccount):
        whole_count(evaluate("1 - 1 / 1000000000000"), "partial")


def test_exact_fraction_scope(registry):
    premise = "Nora denied one third of the 15 students from Ashton. "
    result = solve(premise + "What fraction of the students did Nora deny?", registry)
    assert result.answer.exact_value == "1/3"
    assert solve(premise + "What fraction of the students did Mira deny?", registry).value is None


def test_fraction_survives_a_mixture_change(registry):
    result = solve(
        "Nora has 2 kilograms of brine. The brine contains 20% salt by mass. "
        "Nora adds 1 kilogram of pure water to the brine. What percentage of the brine is salt?",
        registry,
    )
    assert result.answer.exact_value == "40/3"
    assert result.value == pytest.approx(13.3333333333)


def test_rational_bounds_do_not_round_into_the_whole():
    from rulekit.numeric import magnitude

    just_above = evaluate("1 + 1 / 10000000000000000000")
    assert float(just_above) == 1.0
    assert magnitude(just_above) > 1
    assert not just_above.is_integer()
    assert evaluate("x // 1", {"x": just_above}).ratio == Fraction(1)
