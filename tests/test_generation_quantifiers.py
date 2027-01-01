"""Category-generic quantifier realization."""

from pathlib import Path

import pytest

from rulekit.data.project import load_project
from rulekit.generation import (
    GenerationError,
    generate_candidate,
)
from rulekit.generation.sample import _flat_sentence, _leaf_tokens


ROOT = Path(__file__).resolve().parents[1]
CURATED = ROOT / "projects" / "curated"

EXPECTED_OCCURRENCES = {
    **{"arithmetic/collection-" + suffix: ((2,), "total") for suffix in (
        "anaphoric-exclusion", "anaphoric-total", "exclusion", "owned-exclusion",
        "total", "total-transfer", "explicit-total", "owned-total", "elided-exclusion",
    )},
    "arithmetic/collection-bound": ((3,), "marker"),
        "chemistry/uniform-formula-content": ((0,), 'distribution'),
        "logic-arithmetic/paired-leg-lengths": ((0,), 'distribution'),
        "logic-arithmetic/uniform-contained-count": ((0,), 'distribution'),
        "logic-arithmetic/uniform-object-mass": ((0,), 'distribution'),
        "logic/coordinated-activity": ((1, 0), 'each'),
        "logic/ground-copular-conj-subjects": ((4, 0), 'coverage'),
        "reference/dated-population-allocation": ((0,), 'distribution'),
    "arithmetic/collection-mixed-result": ((17,), "subset"),
    "arithmetic/retained-entire-collection": ((2,), "all"),
    "arithmetic/retained-every-member": ((2,), "each"),
    "arithmetic/retained-proper-subset": ((3,), "subset"),
    "arithmetic/retained-with-exclusion": ((2,), "all"),
    "arithmetic/named-distributed-count": ((1,), "each"),
    "arithmetic/named-distributed-count-trailing": ((3,), "each"),
    "arithmetic/population-output-demand": ((5,), "each"),
    "arithmetic/population-output-demand-owned-scope": ((5,), "each"),
    "arithmetic/unavailable-capacity-groups-counted": ((0, 1, 0), "both"),
    "arithmetic/joint-membership-share": ((3,), "both"),
    "arithmetic/named-joint-membership-share": ((3, 0), "both"),
    "arithmetic/fractional-session-distributive": ((6,), "each"),
    "arithmetic/measured-shipment-total": ((0,), "all"),
    "arithmetic/whole-population-intersection": ((7,), "both"),
    "arithmetic/cohort-discount": ((5, 1), "per_item"),
    "arithmetic/group-per-person-purchase": ((1,), "each"),
    "arithmetic/measured-cohort-discount": ((9, 1), "per_item"),
    "arithmetic/purchase-by-each-person": ((0,), "each"),
    "arithmetic/unit-price-with-cohort-discount": ((10, 1), "per_item"),
    "arithmetic/unit-price-with-measured-cohort-discount": ((14, 1), "per_item"),
    "arithmetic/equal-account-division-among-payers": ((5, 0), "all_marker"),
    "arithmetic/individual-package-contents": ((0,), "each"),
    "arithmetic/individual-package-size": ((0,), "each"),
    "arithmetic/individual-periodic-supply": ((0,), "each"),
    "arithmetic/reused-individual-supply": ((5,), "frequency"),
    "arithmetic/measured-packaged-purchase": ((8,), "each"),
    "arithmetic/periodic-complimentary-item": ((0,), "every"),
    "arithmetic/seller-periodic-complimentary-item": ((5,), "every"),
    "arithmetic/uniform-group-member-count": ((0,), "each"),
    "arithmetic/uniform-section-duration": ((0,), "each"),
    "arithmetic/uniform-section-extent": ((0,), "each"),
    "arithmetic/distributive-cohort-membership": ((0,), "each"),
    "arithmetic/equal-division-within-group": ((0,), "each"),
    "arithmetic/itemized-payer-groups-with-members": ((3,), "each"),
    "arithmetic/members-in-each-cohort": ((4,), "each"),
    "arithmetic/postpositive-cohort-membership": ((3,), "each"),
    "arithmetic/all-savings-priced-intention": ((3,), "all"),
    "arithmetic/event-capacity-matching-membership": ((6,), "each"),
    "arithmetic/event-seating-capacity": ((6,), "each"),
    "arithmetic/per-unit-capacity-from-contained-fittings": ((10,), "each"),
    "arithmetic/per-unit-capacity-from-contained-fittings-singular": ((9,), "each"),
    "arithmetic/recipient-plan-with-grouped-and-single-cohorts": ((8,), "each"),
    "arithmetic/recipient-plan-with-per-cohort-count": ((9,), "each"),
    "arithmetic/unoccupied-fraction-and-remainder-use": ((9,), "each"),
    "arithmetic/all-item-requirement-with-counted-exception": ((0,), "quantifier"),
    "arithmetic/explicit-color-overlap-count": ((2,), "both"),
    "arithmetic/nested-subset-observed-count": ((2, 0), "both"),
    "arithmetic/nested-subset-observed-elided-count": ((2, 0), "both"),
    "arithmetic/per-item-class-requirement-with-counted-exception": ((0,), "quantifier"),
    "arithmetic/per-item-class-requirement-with-elided-exception": ((0,), "quantifier"),
    "arithmetic/per-item-class-requirement-with-named-exception": ((0,), "quantifier"),
    "arithmetic/collection-shopping-purpose": ((5, 0), 'some'),
    "arithmetic/complete-period-collection-deposit": ((2,), 'all'),
    "arithmetic/distributed-relative-use": ((1,), 'each'),
    "arithmetic/one-document-per-listed-recipient": ((4,), 'each'),
    "arithmetic/periodic-capability-increment": ((0,), 'each'),
    "arithmetic/uncounted-contained-population": ((2,), 'some'),
    "arithmetic/classification-counts-with-shared-members": ((14,), "both"),
    "arithmetic/quoted-sale-price-each": ((6,), "each"),
    'arithmetic/counted-partition-price': ((7,), 'each'),
    'arithmetic/material-container-recipient-capacity': ((0,), 'each'),
    'arithmetic/material-container-service-capacity': ((0,), 'each'),
    'arithmetic/maximum-day-postposed-count': ((4,), 'most'),
    'arithmetic/nested-content-generic-remainder': ((5, 0), 'per_outer'),
    'arithmetic/nested-content-remainder': ((5, 0), 'per_outer'),
    'arithmetic/nested-content-subset': ((5, 0), 'per_outer'),
    'arithmetic/nested-material-container-content': ((0,), 'each'),
    'arithmetic/nested-supply-exact-service-plan': ((8,), 'each'),
    'arithmetic/packaged-classified-content': ((0,), 'each'),
    'arithmetic/paired-day-count': ((9,), 'each'),
    'arithmetic/per-component-and-remaining-resource-requirement': ((7,), 'each'),
    'arithmetic/per-component-resource-requirement': ((7,), 'each'),
    'arithmetic/remaining-partition-relative-unit-price': ((2,), 'each'),
    "arithmetic/average-each-initial-period": ((3,), "each"),
    "arithmetic/partitive-distributed-supplemental-receipt": ((4,), "each"),
    "arithmetic/shared-completion-deadline-single-period": ((1, 0), "each"),
    "arithmetic/supplement-from-all-service-clients": ((4,), "each"),
    "arithmetic/supplement-per-completed-service": ((1,), "each"),
    "arithmetic/generic-unit-quote-collection": ((3,), "each"),
    'arithmetic/coin-subset-valuation': ((7,), 'each'),
    'arithmetic/periodic-rate-every-unit': ((4,), 'freq'),
    'arithmetic/relative-measured-item-quote': ((5,), 'much'),
    'arithmetic/returned-exchange-subset-valuation': ((16,), 'each'),
    'arithmetic/additional-per-container-acquisition': ((6,), 'every'),
    'arithmetic/fronted-additional-per-container-acquisition': ((7,), 'every'),
    'arithmetic/additional-ratio-acquisition': ((6,), 'every'),
    'arithmetic/fronted-additional-ratio-acquisition': ((7,), 'every'),
    'arithmetic/distributive-container-capacity': ((0,), 'each'),
    'arithmetic/stated-distributive-venue-capacity': ((0,), 'each'),
    'arithmetic/distributive-object-unit-price': ((0,), 'each'),
    'arithmetic/fixed-block-with-excess-rate': ((15,), 'every'),
    'arithmetic/fixed-block-with-named-supplement': ((17,), 'every'),
    'arithmetic/fixed-block-with-stated-excess-rate': ((16,), 'every'),
    'arithmetic/fixed-work-duration-with-excess-rate': ((14,), 'every'),
    'arithmetic/fixed-work-duration-with-named-supplement': ((16,), 'every'),
    'arithmetic/fixed-work-duration-with-stated-excess-rate': ((15,), 'every'),
    'arithmetic/named-excess-payment-rate': ((6,), 'every'),
    'arithmetic/qualified-excess-rate': ((4,), 'every'),
    'arithmetic/stated-excess-rate': ((5,), 'every'),
    'arithmetic/pooled-stock-shared-within-group': ((2,), 'all'),
    'arithmetic/uniform-grouped-capacity': ((8, 2, 0), 'all'),
    'arithmetic/equal-sharing-of-combined-stock': ((4,), 'all'),
    'arithmetic/equal-sharing-of-all-stock': ((2,), 'all'),
    'arithmetic/uniform-indexed-performance': ((4,), 'each'),
    'arithmetic/uniform-repetition-frequency': ((4,), 'each'),
    "arithmetic/declared-package-unit-quote": ((6, 0), "each"),
    "arithmetic/explicit-per-recipient-unit-count": ((0,), "each"),
    "arithmetic/partitioned-stock-served-to-mixed-roster": ((16,), "all"),
    "arithmetic/collected-components-each": ((5,), "each0"),
    "arithmetic/collected-components-each-each": ((10,), "each1"),
    "arithmetic/collected-components-each-single": ((5,), "each0"),
    "arithmetic/collected-components-single-each": ((9,), "each1"),
    "arithmetic/completed-service-with-supplement": ((6,), "each"),
    "arithmetic/distributed-supplemental-receipt": ((1,), "each"),
    "arithmetic/named-individual-completion-deadline": ((1,), "each"),
    "arithmetic/shared-completion-deadline": ((1, 0), "each"),
    "arithmetic/coordinated-relative-activity-extent": ((12,), "much"),
    "arithmetic/coordinated-relative-activity-extent-as-much": ((12,), "much"),
    "arithmetic/distributive-event-duration": ((0,), "each"),
    "arithmetic/distributive-scheduled-event-count": ((1,), "each"),
    "arithmetic/measured-holder-subset-finite": ((6,), "each"),
    "arithmetic/measured-holder-subset-progressive": ((7,), "each"),
    "arithmetic/per-event-preparation-duration": ((5,), "event_frequency"),
    "arithmetic/holder-prefix-0": ((0,), "each"),
    "arithmetic/holder-prefix-1": ((2,), "each"),
    "arithmetic/holder-prefix-2": ((4,), "each"),
    "arithmetic/holder-prefix-combined-0-bare": ((4,), "each"),
    "arithmetic/holder-prefix-combined-0-located": ((6,), "each"),
    "arithmetic/holder-prefix-combined-1-bare": ((6,), "each"),
    "arithmetic/holder-prefix-combined-1-located": ((8,), "each"),
    "arithmetic/holder-prefix-combined-2-bare": ((8,), "each"),
    "arithmetic/holder-prefix-combined-2-located": ((10,), "each"),
    "arithmetic/periodic-collection-duty": ((0,), "every"),
    "arithmetic/recipient-content-passive-each": ((4,), "each"),
    "arithmetic/recipient-content-singular-each": ((0,), "each"),
    "arithmetic/distributive-package-price-quote": ((1,), "each"),
    "arithmetic/recipient-content-each": ((4,), "each"),
    "arithmetic/uniform-container-stock": ((10,), "each"),
    "arithmetic/uniform-service-tariff": ((4,), "each"),
    "arithmetic/named-group-shopping-intention": ((1, 0), "both"),
    "arithmetic/named-group-item-shopping-intention": ((1, 0), "both"),
    "arithmetic/named-group-new-item-shopping-intention": ((1, 0), "both"),
    "arithmetic/named-group-collection-shopping-intention": ((1, 0), "both"),
    "arithmetic/named-group-new-collection-shopping-intention": ((1, 0), "both"),
    "arithmetic/conditional-all-units-discount-policy": ((6,), "totality"),
    "arithmetic/conditional-percent-all-units-discount-policy": ((6,), "totality"),
    "arithmetic/postpositive-unit-price": ((3,), "each"),
    "arithmetic/itemized-participial-price-serving-unit": ((7,), "each"),
    "arithmetic/itemized-participial-price-item-unit": ((5,), "each"),
    "arithmetic/itemized-marked-price-serving-unit": ((8,), "each"),
    "arithmetic/itemized-marked-price-item-unit": ((6,), "each"),
    "arithmetic/itemized-sale-offer-price-serving-unit": ((8,), "each"),
    "arithmetic/itemized-sale-offer-price-item-unit": ((6,), "each"),
    "arithmetic/coordinated-relative-price-item": ((5,), "each"),
    "arithmetic/group-purchase-priced-item": ((6,), "each"),
    "arithmetic/itemized-relative-price-item-unit": ((6,), "each"),
    "arithmetic/itemized-relative-price-serving-unit": ((8,), "each"),
    "arithmetic/supplement-for-counted-services": ((7,), "each"),
    "arithmetic/holder-prefix-subtotal-trailing": ((4, 0), "total_quantifier"),
    "arithmetic/collection-nominal-attribute": ((0,), "subset"),
    "arithmetic/collection-two-nominal-attributes": ((6,), "subset2"),
    "arithmetic/collection-three-nominal-attributes": ((10,), "subset3"),
    "arithmetic/container-all-available-fit-observation": ((0,), "totality"),
    "arithmetic/container-package-contents-totality-transfer": ((5,), "totality"),
    "arithmetic/container-package-groups-totality-transfer": ((2,), "totality"),
    "arithmetic/container-totality-transfer": ((3,), "totality"),
    "arithmetic/totality-activity-event": ((3,), "totality"),
    "arithmetic/existential-premise-distributive": ((4,), "q"),
    "arithmetic/existential-premise-total": ((3, 0), "q"),
    "arithmetic/joint-holder-resource-count": ((3, 0), "q"),
    "arithmetic/named-joint-holder-count": ((5, 0), "q"),
    "arithmetic/group-total-trailing": ((1, 0), "q"),
    "arithmetic/group-total-trailing-in-all": ((3,), "q"),
    "arithmetic/discount-of-flat-per-unit": ((3,), "per_unit"),
    "arithmetic/periodic-output-per-unit": ((4,), "freq"),
    "arithmetic/periodic-rate-every-span": ((4,), "freq"),
    "arithmetic/per-member-period-rate": ((0,), "each"),
    "arithmetic/two-per-member-period-rates": ((7,), "each2"),
    "arithmetic/three-per-member-period-rates": ((14,), "each3"),
    "arithmetic/passive-per-member-period-rate": ((4,), "each"),
    "arithmetic/per-member-daily-rates": ((0,), "each"),
    "arithmetic/per-member-fronted-period-rates": ((2,), "each"),
    "arithmetic/postposed-member-period-rate": ((1,), "each"),
    "arithmetic/three-per-member-daily-rates": ((12,), "each3"),
    "arithmetic/three-per-member-fronted-period-rates": ((12,), "each3"),
    "arithmetic/three-per-member-shared-period-rates": ((10,), "each3"),
    "arithmetic/two-per-member-daily-rates": ((6,), "each2"),
    "arithmetic/two-per-member-fronted-period-rates": ((7,), "each2"),
    "arithmetic/two-per-member-shared-period-rates": ((5,), "each2"),
    "arithmetic/all-except-but-count": ((2,), "all"),
    "arithmetic/counted-containers-with-each": ((5,), "each"),
    "arithmetic/joint-pair-both-holding": ((3,), "both"),
    "arithmetic/zero-quantity-holding": ((2,), "zero"),
    "arithmetic/periodic-rate-over-duration": ((3,), "each"),
    "arithmetic/periodic-course-enrollment-rate": ((3,), "each"),
    "arithmetic/periodic-income-resource-receipt": ((4,), "each"),
    "arithmetic/each-item-is-worth": ((0,), "each"),
    "arithmetic/collection-tier-count-canonical": ((7, 0), "each"),
    "arithmetic/collection-tier-count-fronted": ((8, 0), "each"),
    "arithmetic/collection-tier-remainder-percent-canonical": ((8, 0), "each"),
    "arithmetic/collection-tier-remainder-percent-fronted": ((8, 0), "each"),
    "arithmetic/collection-tier-residual-cost": ((4, 0), "each"),
    "arithmetic/collection-tier-residual-had-price": ((7, 0), "each"),
    "arithmetic/compound-duration-activity": ((6, 0), "vague"),
    "arithmetic/container-capacity-purchase-finite": ((6,), "each"),
    "arithmetic/container-capacity-purchase-modal": ((7,), "each"),
    "arithmetic/per-agent-periodic-capture-1": ((0,), "each"),
    "arithmetic/per-agent-periodic-capture-2": ((0,), "each"),
    "arithmetic/per-item-duration": ((1,), "every"),
    "arithmetic/periodic-multi-item-loss-2": ((0,), "every"),
    "arithmetic/periodic-multi-item-loss-3": ((0,), "every"),
    "arithmetic/periodic-single-item-loss": ((0,), "every"),
    "arithmetic/scale-remainder-to-target": ((8,), "each"),
    "arithmetic/scaled-work-unit-cost": ((4,), "much"),
    "arithmetic/single-duration-activity": ((6, 0), "vague"),
    "arithmetic/unknown-removal-per-part": ((5,), "each"),
    "arithmetic/weekday-base-unit-price": ((3, 0), "each"),
    "arithmetic/annual-two-occasion-gift-schedule": ((13,), "ev2"),
    "arithmetic/buy-count-from-each-container": ((4,), "each_tok"),
    "arithmetic/consume-all-in-duration": ((4,), "all_tok"),
    "arithmetic/count-containers-have-each": ((3,), "each_tok"),
    "arithmetic/couple-children-count": ((5, 1), "each"),
    "arithmetic/each-account-fraction-of-reference": ((0,), "each_tok"),
    "arithmetic/each-object-older-by-fraction-of-last": ((0,), "each_tok"),
    "arithmetic/end-of-duration-leftover-ingredient": ((7,), "some"),
    "arithmetic/existential-containers-that-each-contain": ((4,), "each_tok"),
    "arithmetic/fraction-containers-have-each": ((5,), "each_tok"),
    "arithmetic/ordinal-container-items-cost-each": ((6,), "each_tok"),
    "arithmetic/paid-fraction-to-recipient": ((4,), "much"),
    "arithmetic/paid-multiplier-to-recipient": ((5,), "much"),
    "arithmetic/partitive-and-unit-priced-order": ((12,), "each_tok"),
    "arithmetic/per-day-fractional-addon-duration": ((11,), "each"),
    "arithmetic/per-day-workout-duration": ((3,), "each"),
    "arithmetic/planned-item-each-cost": ((7,), "each_tok"),
    "arithmetic/planned-sets-of-reps": ((7, 0), "each_tok"),
    "arithmetic/relative-full-container-capacity": ((9,), "both_q"),
    "arithmetic/repeated-annual-gift-years": ((12,), "ev"),
    "arithmetic/rest-containers-have-each": ((3,), "each_tok"),
    "arithmetic/sell-all-pieces-assumption": ((6,), "all_q"),
    "arithmetic/subset-on-sale-unit-price": ((6,), "each_tok"),
    "arithmetic/unit-ingredient-requirement": ((0,), "each"),
    "arithmetic/unit-production-duration": ((5,), "each"),
    "arithmetic/unit-service-charge-rate": ((0,), "each"),
    "arithmetic/use-item-for-every-course": ((4,), "each_tok"),
    "arithmetic/weekly-practice-and-vacation-schedule": ((15,), "each"),
}
EXPECTED_FILLERS = {
    "abundant",
    "ample",
    "copious",
    "countless",
    "fewest",
    "innumerable",
    "least",
    "most",
    "myriad",
    "numerous",
    "plentiful",
    "plenty",
    "all",
    "both",
    "decuple",
    "double",
    "each",
    "every",
    "much",
    "no",
    "nonuple",
    "numberless",
    "octuple",
    "quadruple",
    "quintuple",
    "septuple",
    "sextuple",
    "some",
    "several",
    "triple",
    "umpteen",
    "uncounted",
    "unnumbered",
    "untold",
}
EXPECTED_DISTRIBUTIVE_FILLERS = {"each", "every"}


def _write_invented_project(root: Path) -> None:
    pack = root / "pack"
    pack.mkdir()
    (root / "project.yaml").write_text(
        """\
format: rulekit/project@1
name: invented-quantifier-generation
packs: [./pack]
"""
    )
    (pack / "pack.yaml").write_text(
        """\
format: rulekit/pack@1
name: invented-quantifier
version: 0.1.0
"""
    )
    (pack / "lexicon.yaml").write_text(
        """\
format: rulekit/lexicon@1
entries:
  zorch: {senses: [quantifier]}
"""
    )
    (pack / "rules.yaml").write_text(
        """\
format: rulekit/rules@1
rules:
  - id: invented/quantifier
    phase: read
    match:
      sentence:
        - {lit: signal}
        - {slot: determiner, cat: quantifier}
    emits:
      - fact: atom
        entity: sample
        pred: "{determiner}"
"""
    )


def test_quantifier_category_class_inventory() -> None:
    project = load_project(CURATED)
    occurrences = {
        rule.id: (path, token.slot)
        for rule in project.registry.rules
        for path, token, _ in _leaf_tokens(_flat_sentence(rule) or [])
        if (
            token.cat is not None
            and project.registry.root_sense(token.cat) == "quantifier"
        )
    }
    fillers = {
        surface
        for surface, entry in project.registry.lexicon.items()
        if (
            "quantifier" in entry.senses
            and project.registry.word_in_category(surface, "quantifier")
        )
    }

    assert occurrences == EXPECTED_OCCURRENCES
    assert project.registry.cat_ancestors("quantifier") == ["quantifier"]
    assert fillers == EXPECTED_FILLERS
    assert {
        project.source_index.lexicon[word].path.resolve()
        for word in fillers
    } == {(ROOT / "packs/core-english/lexicon/core.yaml").resolve()}


def test_quantifiers_rule_availability(curated_availability) -> None:
    assert curated_availability[
        "arithmetic/existential-premise-distributive"
    ].supported
    assert curated_availability["arithmetic/periodic-rate-every-span"].supported
    assert all(
        "unsupported sense 'quantifier'" not in blocker
        for item in curated_availability.values()
        for blocker in item.blockers
    )


@pytest.mark.parametrize("quantifier", sorted(EXPECTED_DISTRIBUTIVE_FILLERS))
def test_every_distributive_quantifier_is_exposed_for_human_review(
    quantifier: str,
) -> None:
    candidate = generate_candidate(
        load_project(CURATED),
        rule_id="arithmetic/existential-premise-distributive",
        seed=0,
        locked_bindings={"q": quantifier},
    )
    premise = next(row for row in candidate.premises if row.slot == "q")

    assert candidate.generator_version == "g7-structural-context"
    assert candidate.target_status == "matched"
    assert premise.binding == quantifier
    assert premise.status == "passed"
    assert premise.category_path == (
        quantifier,
        "distributive_quantifier",
        "quantifier",
    )
    assert {"rule-token", "lexicon"} <= {
        source["kind"] for source in premise.sources
    }


@pytest.fixture(scope="module")
def distributive_bindings():
    candidate = generate_candidate(
        load_project(CURATED),
        rule_id="arithmetic/existential-premise-distributive",
        seed=0,
        locked_bindings={"q": "each"},
    )
    assert candidate.target_status == "matched"
    return candidate.requested_bindings


@pytest.mark.parametrize(
    "quantifier", sorted(EXPECTED_FILLERS - EXPECTED_DISTRIBUTIVE_FILLERS)
)
def test_non_distributive_quantifiers_cannot_fill_the_container_slot(
    quantifier: str, distributive_bindings,
) -> None:
    # Change only the required quantifier in a known-good sentence.
    with pytest.raises(GenerationError, match=r"constraints left no filler for q\b"):
        generate_candidate(
            load_project(CURATED),
            rule_id="arithmetic/existential-premise-distributive",
            seed=0,
            locked_bindings={**distributive_bindings, "q": quantifier},
            max_attempts=1,
        )


def test_exploration_exposes_quantifiers_only_on_compatible_rules(curated_fillers) -> None:
    # `several` previously appeared only as subject of leading totals,
    # `fewest` appears only in superlative asks rather than premise rules, and
    # `plenty` is a lexical quantifier without a premise-rule generator slot.
    # A lexical entry alone does not license a generator placement.
    unplaced = {"abundant", "ample", "copious", "countless", "fewest", "innumerable", "myriad", "numerous", "plentiful", "plenty", "umpteen"}
    assert EXPECTED_FILLERS - set(curated_fillers) == unplaced
    for quantifier in EXPECTED_FILLERS - unplaced:
        placements = {
            (placement["rule_id"], placement["slot"])
            for placement in curated_fillers[quantifier]["placements"]
            if placement["slot"] in {"q", "freq"}
        }
        expected = set()
        if quantifier in EXPECTED_DISTRIBUTIVE_FILLERS:
            expected.add(
                ("arithmetic/existential-premise-distributive", "q")
            )
            if quantifier == "every":
                expected.add(
                    ("arithmetic/periodic-rate-every-span", "freq")
                )
                expected.add(
                    ("arithmetic/periodic-rate-every-unit", "freq")
                )
                expected.add(
                    ("arithmetic/periodic-output-per-unit", "freq")
                )
        if quantifier == "all":
            expected.update((rule, "q") for rule in (
                "arithmetic/group-total-trailing-in-all", "arithmetic/group-total-trailing",
                "arithmetic/existential-premise-total", "arithmetic/named-joint-holder-count",
                "arithmetic/joint-holder-resource-count",
            ))
        assert placements == expected


def test_quantifier_realization_is_category_generic(tmp_path: Path) -> None:
    _write_invented_project(tmp_path)
    candidate = generate_candidate(
        load_project(tmp_path),
        rule_id="invented/quantifier",
        seed=0,
    )
    premise = next(
        row for row in candidate.premises if row.slot == "determiner"
    )

    assert candidate.sentence == "Signal zorch."
    assert candidate.target_status == "matched"
    assert premise.category_path == ("zorch", "quantifier")
    assert {"rule-token", "lexicon"} <= {
        source["kind"] for source in premise.sources
    }
