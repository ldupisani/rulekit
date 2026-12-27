"""Phase 4 tests: systematic unit/currency conversions, multiplicative state
mutations, double/triple comparatives, pairs, periodic adverbs, 4-part ordinals,
split equally among, container-count composition, and motion/purchase edges."""

from pathlib import Path
import pytest

from rulekit.data.project import load_project
from rulekit.generation import generate_candidate
from rulekit.kernel.engine import solve

CURATED = Path("projects/curated")


@pytest.fixture(scope="module")
def curated():
    return load_project(CURATED)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # 4.1 Systematic unit & currency conversions
        ("Tom has 3 feet of rope. How many inches of rope does Tom have?", 36.0),
        ("Tom has 2 pounds of sugar. How many ounces of sugar does Tom have?", 32.0),
        ("Tom has 2 kilograms of flour. How many grams of flour does Tom have?", 2000.0),
        ("Tom ran 2 kilometers. How many meters did Tom run?", 2000.0),
        ("Tom has 200 cents. How many dollars does Tom have?", 2.0),
        ("Tom has 2 dollars. How many cents does Tom have?", 200.0),
        # 4.2 Multiplicative state mutations & double/triple comparatives
        ("Tom had 5 stamps. He doubled his stamps. How many stamps does Tom have?", 10.0),
        ("Tom had 5 stamps. He tripled his stamps. How many stamps does Tom have?", 15.0),
        ("Tom had 10 stamps. He halved his stamps. How many stamps does Tom have?", 5.0),
        ("Tom has 5 apples. Mary has double as many apples as Tom. How many apples does Mary have?", 10.0),
        ("Tom has 5 apples. Mary has triple as many apples as Tom. How many apples does Mary have?", 15.0),
        # 4.3 Pairs, periodic adverbs, 4-part ordinals, split, container contains, verb edges
        ("Tom bought 3 pairs of shoes. How many shoes did Tom buy?", 6.0),
        ("Tom has 4 pairs of socks. How many socks does Tom have?", 8.0),
        ("Tom reads 3 pages daily for 7 days. How many pages does Tom read?", 21.0),
        ("Tom reads 3 pages weekly for 4 weeks. How many pages does Tom read?", 12.0),
        ("Tom read 2 pages on the first day, 3 on the second, 4 on the third, and 6 on the fourth. How many pages did Tom read?", 15.0),
        ("Tom split 15 candies equally among 3 children. How many candies did each child get?", 5.0),
        ("Each box contains 6 apples. Tom has 4 boxes. How many apples does Tom have?", 24.0),
        ("Tom slept for 8 hours. How many hours did Tom sleep?", 8.0),
        ("Tom slept for 8 hours. How many minutes did Tom sleep?", 480.0),
        ("The plane flew 300 miles. How many miles did the plane fly?", 300.0),
        ("The bus drove 50 miles. How many miles did the bus drive?", 50.0),
        ("Tom purchased 4 apples and 5 pears. How many items did Tom purchase?", 9.0),
    ],
)
def test_phase4_arithmetic_and_conversions(curated, text: str, expected: float) -> None:
    res = solve(text, curated.registry)
    assert res.answer.committed, f"declined ({res.answer.reason}) for: {text}"
    assert res.answer.value == pytest.approx(expected), f"got {res.answer.value} for: {text}"


@pytest.mark.parametrize(
    "text",
    [
        # Unconvertible unit pairs must decline
        ("Tom has 3 feet of rope. How many ounces of rope does Tom have?"),
        # Substance mismatch must decline
        ("Tom has 2 pounds of sugar. How many ounces of flour does Tom have?"),
        # Missing base holding on multiplicative scale must decline
        ("Tom doubled his stamps. How many stamps does Tom have?"),
        # Mismatched periodic frequency adverb and duration span must decline
        ("Tom reads 3 pages daily for 4 weeks. How many pages does Tom read?"),
        # Separate premises must NOT trigger coordinated superordinate `item`
        ("Tom purchased 4 apples. Tom purchased 5 pears. How many items did Tom purchase?"),
    ],
)
def test_phase4_decline_boundaries(curated, text: str) -> None:
    res = solve(text, curated.registry)
    assert not res.answer.committed, f"expected decline, got {res.answer} for: {text}"


@pytest.mark.parametrize(
    "rule_id",
    [
        "arithmetic/periodic-adverb-rate-over-duration",
        "arithmetic/four-ordinal-period-event-counts",
        "arithmetic/possessed-measure-scale-mutation",
        "arithmetic/double-triple-as-many",
        "arithmetic/equal-resource-transfer-count",
    ],
)
def test_phase4_new_rules_generate_cleanly(curated, rule_id: str) -> None:
    cand = generate_candidate(curated, rule_id=rule_id, seed=19)
    assert cand.sentence
    assert cand.target_rule == rule_id


def test_phase4_single_entity_defensive_guards(curated) -> None:
    """Directly probe defensive standalone-removal and multiplicative-scale guards."""
    from rulekit.kernel.consumers import ConsumerContext, dispatch_consumer
    from rulekit.kernel.evaluate import ArithmeticLog
    from rulekit.kernel.facts import FactStore
    from rulekit.kernel.model import ActivityAccountEvidence, BatchEvidence, Provenance, Quantity

    reg = curated.registry
    dummy_res = solve("Tom has 5 apples. How many apples does Tom have?", reg)
    q_reading = dummy_res.question
    ask_rule = dummy_res.matched_ask(reg)[0]

    def _run(facts, query):
        ctx = ConsumerContext(
            store=FactStore(facts=facts),
            reg=reg,
            query=query,
            question=q_reading,
            premises=dummy_res.premises,
            log=ArithmeticLog(),
            match=None,
            ask=ask_rule,
        )
        return dispatch_consumer("single-entity", ctx)

    # 1. Standalone removal entity/measure mismatch
    r1 = _run(
        [
            Quantity(Provenance("test", 0), "tom", "apple", 10.0, "have"),
            ActivityAccountEvidence(Provenance("test", 1), kind="activity-account-removal", entity="mary", measure="apple", value=3.0, verb="remove", position=1),
        ],
        {"entity": "tom", "measure": "apple", "verb": "have"},
    )
    assert not r1.committed and "standalone removal does not match queried" in r1.reason

    # 2. Standalone removal exceeds available holding
    r2 = _run(
        [
            Quantity(Provenance("test", 0), "tom", "apple", 2.0, "have"),
            ActivityAccountEvidence(Provenance("test", 1), kind="activity-account-removal", entity="tom", measure="apple", value=5.0, verb="remove", position=1),
        ],
        {"entity": "tom", "measure": "apple", "verb": "have"},
    )
    assert not r2.committed and "standalone removal exceeds available holding" in r2.reason

    # 3. Multiplicative scale missing prior opening / multiple scales
    r3 = _run(
        [
            BatchEvidence(Provenance("test", 1), kind="multiplicative-holding-scale", entity="tom", measure="stamp", value=0.0, verb="double", position=1),
        ],
        {"entity": "tom", "measure": "stamp", "verb": "have"},
    )
    assert not r3.committed and "multiplicative holding scale requires one" in r3.reason

    # 4. Multiplicative scale unknown verb (no scale_factor attr)
    r4 = _run(
        [
            Quantity(Provenance("test", 0), "tom", "stamp", 5.0, "have"),
            BatchEvidence(Provenance("test", 1), kind="multiplicative-holding-scale", entity="tom", measure="stamp", value=0.0, verb="unknown_verb", position=1),
        ],
        {"entity": "tom", "measure": "stamp", "verb": "have"},
    )
    assert not r4.committed and "no scale factor declared for" in r4.reason

    # 5. Multiplicative scale negative opening holding
    r5 = _run(
        [
            Quantity(Provenance("test", 0), "tom", "stamp", -5.0, "have"),
            BatchEvidence(Provenance("test", 1), kind="multiplicative-holding-scale", entity="tom", measure="stamp", value=0.0, verb="double", position=1),
        ],
        {"entity": "tom", "measure": "stamp", "verb": "have"},
    )
    assert not r5.committed and "cannot rescale a negative holding" in r5.reason
