"""Existential witnesses propagate through exact universal predicates."""


from scratch_support import scratch_registry
from rulekit.kernel.engine import solve


def _value(text: str) -> str | None:
    return solve(text, scratch_registry()).value


def test_positive_predicate_chain_composes() -> None:
    assert _value(
        "Some creatures are trees. Trees are plants. "
        "Is it true that some creatures are plants?"
    ) == "yes"


def test_negative_universal_consequence_composes() -> None:
    assert _value(
        "Some creatures are trees. Trees are not machines. "
        "Is it true that some creatures are not machines?"
    ) == "yes"


def test_chain_does_not_run_backward() -> None:
    assert _value(
        "Some creatures are plants. Trees are plants. "
        "Is it true that some creatures are trees?"
    ) == "undetermined"


def test_negative_existential_predicate_does_not_supply_antecedent() -> None:
    assert _value(
        "Some creatures are not trees. Trees are plants. "
        "Is it true that some creatures are plants?"
    ) == "undetermined"


def test_chain_preserves_the_original_witness_class() -> None:
    assert _value(
        "Some creatures are trees. Trees are plants. "
        "Is it true that some animals are plants?"
    ) == "undetermined"
