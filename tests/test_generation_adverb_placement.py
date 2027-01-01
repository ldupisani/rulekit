"""Core adverb ownership and scoped adverb realization."""

from dataclasses import fields, replace
from pathlib import Path

from rulekit.data.project import compile_project_registry, load_project
from rulekit.generation import generate_candidate
from rulekit.generation.exploration import exploration_status
from rulekit.generation.sample import _flat_sentence, _leaf_tokens


ROOT = Path(__file__).resolve().parents[1]
CURATED = ROOT / "projects" / "curated"
GSM8K = ROOT / "projects" / "gsm8k"

MOVED_WORD = "currently"
TARGET_RULE = "arithmetic/anchored-relation-conjoined-anchor"


def _write_invented_project(root: Path) -> None:
    pack = root / "pack"
    pack.mkdir()
    (root / "project.yaml").write_text(
        """\
format: rulekit/project@1
name: invented-adverb-generation
packs: [./pack]
"""
    )
    (pack / "pack.yaml").write_text(
        """\
format: rulekit/pack@1
name: invented-adverb
version: 0.1.0
"""
    )
    (pack / "lexicon.yaml").write_text(
        """\
format: rulekit/lexicon@1
entries:
  zadverb: {senses: [adverb]}
"""
    )
    (pack / "rules.yaml").write_text(
        """\
format: rulekit/rules@1
rules:
  - id: invented/adverb
    phase: read
    match:
      sentence:
        - {lit: signal}
        - {slot: manner, cat: adverb}
    emits:
      - fact: atom
        entity: sample
        pred: "{manner}"
"""
    )


def test_direct_adverb_occurrence_and_core_ownership_are_complete() -> None:
    project = load_project(CURATED)
    core = next(pack for pack in project.packs if pack.name == "core-english")
    occurrences = {
        rule.id: (path, token.slot, optional_ancestors)
        for rule in project.registry.rules
        for path, token, optional_ancestors in _leaf_tokens(
            _flat_sentence(rule) or []
        )
        if (
            token.cat is not None
            and project.registry.root_sense(token.cat) == "adverb"
        )
    }

    assert occurrences == {
        "arithmetic/collection-selected-count": ((2,), "marker", ()),
        "arithmetic/bimonthly-adverb-accumulation-over-months": ((3,), 'freq', ()),
        "arithmetic/bimonthly-adverb-rate-over-months": ((3,), 'freq', ()),
        "arithmetic/biweekly-adverb-accumulation-over-weeks": ((3,), 'freq', ()),
        "arithmetic/biweekly-adverb-rate-over-weeks": ((3,), 'freq', ()),
        "arithmetic/multiyear-adverb-accumulation-over-years": ((3,), 'freq', ()),
        "arithmetic/multiyear-adverb-rate-over-years": ((3,), 'freq', ()),
        "arithmetic/named-distributed-count-apiece": ((3,), 'apiece', ()),
        "arithmetic/periodic-adverb-accumulation-rate": ((3,), 'freq', ()),
        "arithmetic/periodic-adverb-rate-over-duration": ((3,), 'freq', ()),
        "arithmetic/possessed-measure-fold-increase": ((3,), 'fold', ()),
        "arithmetic/quarterly-adverb-rate-over-years": ((3,), 'freq', ()),
        "arithmetic/semimonthly-adverb-accumulation-over-months": ((3,), 'freq', ()),
        "arithmetic/semimonthly-adverb-rate-over-months": ((3,), 'freq', ()),
        "arithmetic/semiweekly-adverb-accumulation-over-weeks": ((3,), 'freq', ()),
        "arithmetic/semiweekly-adverb-rate-over-weeks": ((3,), 'freq', ()),
        "arithmetic/subannual-adverb-accumulation-over-years": ((3,), 'freq', ()),
        "logic/activity-all-frequency": ((2,), 'freq', ()),
        "logic/activity-all-frequency-weekday": ((2,), 'freq', ()),
        "logic/activity-every-frequency": ((2,), 'freq', ()),
        "logic/activity-every-frequency-weekday": ((2,), 'freq', ()),
        "logic/activity-frequency": ((1,), 'freq', ()),
        "logic/activity-frequency-final": ((3,), 'freq', ()),
        "logic/activity-frequency-weekday": ((1,), 'freq', ()),
        "logic/activity-no-frequency": ((2,), 'freq', ()),
        "logic/activity-no-frequency-weekday": ((2,), 'freq', ()),
        "logic/activity-not-frequency": ((3,), 'freq', ()),
        "logic/activity-some-frequency": ((2,), 'freq', ()),
        "logic/activity-some-frequency-weekday": ((2,), 'freq', ()),
        "logic/coordinated-activity-adverb": ((1,), 'marker', ()),
        "logic/generic-copular": ((2,), 'cue', ()),
        "logic/generic-copular-past": ((2,), 'cue', ()),
        "logic/generic-denied-copular": ((3,), 'cue', ()),
        "logic/generic-denied-verbal": ((3,), 'cue', ()),
        "logic/generic-frequency": ((4,), 'freq', ()),
        "logic/generic-indefinite-verbal": ((2,), 'cue', ()),
        "logic/generic-location": ((2,), 'cue', ()),
        "logic/generic-negative-copular": ((2,), 'cue', ()),
        "logic/generic-negative-verbal": ((1,), 'cue', ()),
        "logic/generic-possession": ((1,), 'cue', ()),
        "logic/generic-recurring": ((1,), 'cue', ()),
        "logic/generic-verbal": ((1,), 'cue', ()),
        "logic/generic-verbal-past": ((1,), 'cue', ()),
        "logic/generic-weekday": ((1,), 'cue', ()),
        "logic/named-usual-property": ((2,), 'freq', ()),
        "logic/universal-usual-property": ((3,), 'freq', ()),
        "logic/unresolved-copular": ((2,), 'freq', ()),
        "logic/unresolved-verbal": ((1,), 'freq', ()),
        "arithmetic/collection-mixed-result": ((19,), "prior", ()),
        "arithmetic/retained-proper-subset": ((2,), "focus", ()),
        "arithmetic/measured-removal-2d-shared-unit": ((8, 0), "particle", ((8,),)),
        "arithmetic/bounded-capability-start": ((2, 0), "particle", ((2,),)),
        "arithmetic/named-equal-allocation": ((3,), "division", ()),
        "arithmetic/equal-sharing-of-combined-stock": ((8,), "equally", ()),
        "arithmetic/equal-sharing-of-all-stock": ((7,), "equally", ()),
        "arithmetic/arrival-of-indexed-delivery": ((0, 0), "marker", ((0,),)),
        "arithmetic/compared-personal-task-durations": ((18,), "quickly", ()),
        "arithmetic/periodic-directed-traversals": ((5,), "upward", ()),
        "arithmetic/distance-visibility-limit": ((10,), "distance", ()),
        "arithmetic/only-distance-visibility-limit": ((11,), "distance", ()),
        "arithmetic/reported-distance-visibility-limit": ((14,), "distance", ()),
        "arithmetic/reduced-personal-task-duration": ((7,), "quickly", ()),
        "arithmetic/relative-intersection-share": ((0, 0), "contrast", ((0,),)),
        "arithmetic/ordinary-and-reduced-price": ((4,), "normal", ()),
        "arithmetic/ordinary-purchase-lot-price": ((3,), "normal", ()),
        "arithmetic/whole-sections-completed": ((8,), "time", ()),
        "arithmetic/skipped-indexed-section-remainder": ((2,), "time", ()),
        "arithmetic/skipped-remainder-and-further-sections": ((2,), "time", ()),
        "arithmetic/additive-purchase-target": ((1,), "also", ()),
        "arithmetic/progressive-purchase-target": ((2, 0), "also", ((2,),)),
        "arithmetic/relative-purchase-target": ((4, 0), "also", ((4,),)),
        "arithmetic/equal-account-division-among-payers": ((3,), "equal", ()),
        "arithmetic/equal-division-within-group": ((5,), "equal", ()),
        "arithmetic/named-equal-account-division": ((4,), "equal", ()),
        "arithmetic/current-dimension-amount": ((2, 0), "now", ((2,),)),
        "arithmetic/member-rated-workforce-expansion": ((10, 1, 0), "also", ((10,), (10, 1))),
        "arithmetic/ordinal-relative-event-rate": ((5,), "extent", ()),
        "arithmetic/packaged-offer-with-seller-count": ((7, 0), "only", ((7,),)),
        "arithmetic/packaged-offer-with-seller-count-progressive": ((8, 0), "only", ((8,),)),
        "arithmetic/packaged-offer-with-stated-lot-count": ((7, 0), "only", ((7,),)),
        "arithmetic/packaged-offer-with-stated-lot-count-progressive": ((8, 0), "only", ((8,),)),
        "arithmetic/equal-population-arrival-with-return-share": ((9, 0), 'then', ((9,),)),
        "arithmetic/remaining-relative-receipt": ((0, 0), 'next', ((0,),)),
        "arithmetic/separately-required-documents": ((1, 0), 'also', ((1,),)),
        'arithmetic/qualitative-location-flow-context': ((2,), 'degree', ()),
        'arithmetic/required-account-correction': ((8,), 'quality', ()),
        'arithmetic/measured-item-quote': ((1, 0), 'also', ((1,),)),
        'arithmetic/relative-measured-item-quote': ((1, 0), 'also', ((1,),)),
        'arithmetic/removed-section-fraction': ((12, 0), 'quickly', ((12,),)),
'arithmetic/pooled-stock-shared-within-group': ((8,), 'equally', ()),
                           'arithmetic/sequenced-measured-age-comparison': ((0,), 'sequence', ()),
                           'arithmetic/container-content-scale': ((0, 0), 'sequence', ((0,),)),
                           'arithmetic/container-content-scale-by-number': ((0, 0), 'sequence', ((0,),)),
                           'arithmetic/container-content-scale-by-fraction': ((0, 0), 'sequence', ((0,),)),
                           'arithmetic/fractional-container-fill-with-departure': ((3,), 'fraction', ()),
                           'arithmetic/fractional-fill-of-named-container': ((4,), 'fraction', ()),
                           'arithmetic/temporary-departure-for-response': ((1,), 'sequence', ()),
                           'arithmetic/population-rate-assessment-finite': ((4, 0), 'frequency', ((4,),)),
                           'arithmetic/population-rate-assessment-progressive': ((5, 0), 'frequency', ((5,),)),
                           'arithmetic/population-rate-inquiry': ((7, 0), 'frequency', ((7,),)),
                           'arithmetic/acquired-batch-counted-classify': ((4, 0), 'again', ((4,),)),
                           'arithmetic/acquired-batch-counted-classify-negative': ((4, 0), 'again', ((4,),)),
                           'arithmetic/acquired-batch-counted-categorize': ((4, 0), 'again', ((4,),)),
                           'arithmetic/acquired-batch-counted-discard': ((4, 0), 'again', ((4,),)),
                           'arithmetic/acquired-batch-counted-discard-negative-reason': ((4, 0), 'again', ((4,),)),
                           'arithmetic/acquired-batch-counted-discard-reason': ((4, 0), 'again', ((4,),)),
                           'arithmetic/acquired-batch-more-classify': ((6, 0), 'again', ((6,),)),
                           'arithmetic/acquired-batch-more-classify-negative': ((6, 0), 'again', ((6,),)),
                           'arithmetic/acquired-batch-more-categorize': ((6, 0), 'again', ((6,),)),
                           'arithmetic/acquired-batch-more-discard': ((6, 0), 'again', ((6,),)),
                           'arithmetic/acquired-batch-more-discard-negative-reason': ((6, 0), 'again', ((6,),)),
                           'arithmetic/acquired-batch-more-discard-reason': ((6, 0), 'again', ((6,),)),
                           'arithmetic/additional-cycling-journey-distance': ((1, 0), 'addition', ((1,),)),
                           'arithmetic/affine-fraction-as-many': ((1, 0), 'addition', ((1,),)),
                           'arithmetic/affine-fraction-qualified-measures': ((1, 0), 'addition', ((1,),)),
                           'arithmetic/affine-times-as-many': ((1, 0), 'addition', ((1,),)),
                           'arithmetic/affine-times-as-many-qualified-measures': ((1, 0), 'addition', ((1,),)),
                           'arithmetic/allocation-retained-remainder': ((6,), 'equal', ()),
                           'arithmetic/anchored-relation': ((15, 1, 0), 'conjunction_adv', ((15,), (15, 1))),
                           'arithmetic/anchored-relation-conjoined-anchor': ((10, 0), 'trailing_adv', ((10,),)),
                           'arithmetic/as-many': ((1, 0), 'addition', ((1,),)),
                           'arithmetic/as-many-qualified-measures': ((1, 0), 'addition', ((1,),)),
                           'arithmetic/bounded-process-rates': ((21,), 'rest', ()),
                           'arithmetic/bounded-process-rates-compact': ((18,), 'rest', ()),
                           'arithmetic/comparison-repeated-predicate-fraction': ((2, 0), 'only', ((2,),)),
                           'arithmetic/comparison-repeated-predicate-fraction-auxiliary': ((2, 0), 'only', ((2,),)),
                           'arithmetic/container-remainder-after-fill-observation': ((2,), 'continuation', ()),
                           'arithmetic/equal-resource-transfer-count': ((3,), 'equal', ()),
                           'arithmetic/equal-resource-transfer-count-passive': ((3,), 'equal', ()),
                           'arithmetic/equal-resource-transfer-length': ((5,), 'equal', ()),
                           'arithmetic/equal-resource-transfer-length-passive': ((5,), 'equal', ()),
                           'arithmetic/equal-resource-transfer-mass': ((5,), 'equal', ()),
                           'arithmetic/equal-resource-transfer-mass-passive': ((5,), 'equal', ()),
                           'arithmetic/equal-resource-transfer-volume': ((5,), 'equal', ()),
                           'arithmetic/equal-resource-transfer-volume-passive': ((5,), 'equal', ()),
                           'arithmetic/explicit-equal-bill-division': ((4,), 'equal', ()),
                           'arithmetic/fraction-as-many': ((1, 0), 'addition', ((1,),)),
                           'arithmetic/fraction-of-comparative-count': ((1, 0), 'addition', ((1,),)),
                           'arithmetic/fraction-as-many-qualified-measures': ((1, 0), 'addition', ((1,),)),
                           'arithmetic/goal-progress-fraction-needed': ((2, 0), 'focus', ((2,),)),
                           'arithmetic/inactive-period-saving-plan': ((12, 0), 'up', ((12,),)),
                           'arithmetic/inactive-period-saving-plan-explicit-copula': ((12, 0), 'up', ((12,),)),
                           'arithmetic/income-increase-with-expense-copula': ((3, 0), 'recent', ((3,),)),
                           'arithmetic/income-increase-with-expense-share': ((3, 0), 'recent', ((3,),)),
                           'arithmetic/inventory-subtype-particle-withdrawal': ((3,), 'particle', ()),
                           'arithmetic/inventory-subtype-particle-withdrawal-and-proportion': ((3,), 'particle', ()),
                           'arithmetic/measured-content-add-quantity': ((1, 0), 'sequence', ((1,),)),
                           'arithmetic/measured-content-causative-multiply-total': ((9, 0), 'repetition', ((9,),)),
                           'arithmetic/measured-content-multiply-total': ((7, 0), 'repetition', ((7,),)),
                           'arithmetic/measured-content-resulting-total': ((1, 0), 'sequence', ((1,),)),
                           'arithmetic/measured-content-resulting-total-gapped': ((0, 0), 'sequence', ((0,),)),
                           'arithmetic/measured-content-resulting-total-preposed-goal': ((1, 0), 'sequence', ((1,),)),
                           'arithmetic/measurement-container-on-instrument': ((1, 0), 'sequence', ((1,),)),
                           'arithmetic/ordered-two-part-allocation': ((15,), 'order', ()),
                           'arithmetic/ordered-two-part-allocation-unqualified': ((13,), 'order', ()),
                           'arithmetic/owned-destination-distance': ((4,), 'away', ()),
                           'arithmetic/owned-workday-return-schedule': ((4,), 'directions', ()),
                           'arithmetic/partition-aggregate-share': ((2, 0), 'focus', ((2,),)),
                           'arithmetic/passive-share-of-demonstrative-earnings': ((0, 0), 'contrast', ((0,),)),
                           'arithmetic/passive-share-of-referenced-earnings': ((0, 0), 'contrast', ((0,),)),
                           'arithmetic/passive-share-of-stated-earnings': ((0, 0), 'contrast', ((0,),)),
                           'arithmetic/path-gap-and-exit-numeric-numeric': ((12,), 'immediate', ()),
                           'arithmetic/path-gap-and-exit-numeric-numeric-reference01': ((12,), 'immediate', ()),
                           'arithmetic/path-gap-and-exit-numeric-numeric-reference10': ((12,), 'immediate', ()),
                           'arithmetic/path-gap-and-exit-numeric-numeric-reference11': ((12,), 'immediate', ()),
                           'arithmetic/path-gap-and-exit-numeric-word': ((11,), 'immediate', ()),
                           'arithmetic/path-gap-and-exit-numeric-word-reference01': ((11,), 'immediate', ()),
                           'arithmetic/path-gap-and-exit-numeric-word-reference10': ((11,), 'immediate', ()),
                           'arithmetic/path-gap-and-exit-numeric-word-reference11': ((11,), 'immediate', ()),
                           'arithmetic/path-gap-and-exit-word-numeric': ((11,), 'immediate', ()),
                           'arithmetic/path-gap-and-exit-word-numeric-reference01': ((11,), 'immediate', ()),
                           'arithmetic/path-gap-and-exit-word-numeric-reference10': ((11,), 'immediate', ()),
                           'arithmetic/path-gap-and-exit-word-numeric-reference11': ((11,), 'immediate', ()),
                           'arithmetic/path-gap-and-exit-word-word': ((10,), 'immediate', ()),
                           'arithmetic/path-gap-and-exit-word-word-reference01': ((10,), 'immediate', ()),
                           'arithmetic/path-gap-and-exit-word-word-reference10': ((10,), 'immediate', ()),
                           'arithmetic/path-gap-and-exit-word-word-reference11': ((10,), 'immediate', ()),
                           'arithmetic/path-immediate-exit-numeric': ((4,), 'immediate', ()),
                           'arithmetic/path-immediate-exit-numeric-reference': ((4,), 'immediate', ()),
                           'arithmetic/path-immediate-exit-word': ((3,), 'immediate', ()),
                           'arithmetic/path-immediate-exit-word-reference': ((3,), 'immediate', ()),
                           'arithmetic/path-unknown-leg-numeric': ((6,), 'further', ()),
                           'arithmetic/path-unknown-leg-numeric-reference': ((6,), 'further', ()),
                           'arithmetic/path-unknown-leg-word': ((5,), 'further', ()),
                           'arithmetic/path-unknown-leg-word-reference': ((5,), 'further', ()),
                           'arithmetic/per-member-daily-rates': ((4,), 'frequency', ()),
                           'arithmetic/performed-activity-duration': ((4, 0), 'focus_after', ((4,),)),
                           'arithmetic/recipient-count-transfer-proportional-periods': ((11,), 'sequence', ()),
                           'arithmetic/recipient-counted-transfer-proportional-periods': ((8,), 'sequence', ()),
                           'arithmetic/remainder-period-saving-plan': ((4, 0), 'up', ((4,),)),
                           'arithmetic/resource-accumulation-window': ((3, 0), 'particle', ((3,),)),
                           'arithmetic/retained-and-shared-remainder': ((6,), 'equally', ()),
                           'arithmetic/three-per-member-daily-rates': ((16,), 'frequency3', ()),
                           'arithmetic/threshold-share-reported': ((2, 0), 'particle', ((2,),)),
                           'arithmetic/threshold-share-reported-numeric': ((2, 0), 'particle', ((2,),)),
                           'arithmetic/times-as-many': ((1, 0), 'addition', ((1,),)),
                           'arithmetic/times-as-many-qualified-measures': ((1, 0), 'addition', ((1,),)),
                           'arithmetic/two-per-member-daily-rates': ((10,), 'frequency2', ()),
                           'arithmetic/uniform-price-purchase-lot': ((1, 0), 'addition', ((1,),)),
                           'arithmetic/bare-transfer-away-and-kept-rest': ((3,), 'away', ()),
                           'arithmetic/remaining-holding-still': ((1,), 'still', ()),
                           'arithmetic/shared-pronoun-equally-among': ((3,), 'equal', ()),
                           'arithmetic/collection-partitive-remainder': ((17,), 'behind', ()),
                           'arithmetic/collection-with-remainder': ((17,), 'behind', ()),
                           'arithmetic/optional-extra-pay-and-work': ((5,), 'hard', ()),
                           'arithmetic/periodic-capability-increment': ((11,), 'before', ()),
                           'arithmetic/previous-period-relative-count': ((7,), 'before', ()),
                           'arithmetic/stated-compass-motion-single': ((3,), 'dir', ()),
                           'arithmetic/stated-compass-motion-two-legs': ((6,), 'dir2', ()),
                           'arithmetic/stated-overtime-duration': ((2,), 'mod', ()),
                           'arithmetic/stated-overtime-two-days': ((2,), 'mod', ()),
                           'arithmetic/additional-containers-purchase': ((1, 0), 'seq_adv', ((1,),)),
                           'arithmetic/additional-more-containers-purchase': ((1, 0), 'seq_adv', ((1,),)),
                           'arithmetic/loan-repayment-horizon-baseline': ((10,), 'part', ()),
                           'arithmetic/loan-repayment-horizon-revised': ((6,), 'part', ()),
                           'arithmetic/birth-interval-after-prior': ((6, 0), 'ex_a', ((6,),)),
                           'arithmetic/birth-years-ago': ((8,), 'ago_a', ()),
                           'arithmetic/end-of-period-multiplicative-gift': ((14, 0), 'alr', ((14,),)),
                           'arithmetic/full-capacity-minus-free-space': ((9, 0), 'cur_a', ((9,),)),
                           'arithmetic/partial-progress-done-count': ((0,), 'prog', ()),
                           'arithmetic/per-day-fractional-addon-duration': ((9, 0), 'up_p', ((9,),)),
                           'arithmetic/relative-activity-speed-ratio': ((5,), 'spd', ()),
                           'arithmetic/repeated-annual-gift-years': ((1, 0), 'alw', ((1,),)),
                           'arithmetic/split-length-into-sections': ((3, 0), 'up_p', ((3,),)),
                           'arithmetic/store-fraction-of-rest': ((1, 0), 'then_a', ((1,),)),
                           'arithmetic/turned-age-and-started-activity': ((1, 0), 'rec', ((1,),)),
                           'arithmetic/venue-allotted-duration': ((1, 0), 'only_adv', ((1,),)),
                           'arithmetic/weekly-practice-and-vacation-schedule': ((12,), 'off_p', ())}
    assert MOVED_WORD in core.lexicon
    assert set(project.registry.lexicon[MOVED_WORD].senses) == {"adverb"}
    assert project.registry.word_categories.get(MOVED_WORD, ()) == (
        "current_holding_anchor_adverb",
        "current_snapshot_adverb",
    )
    assert project.registry.word_categories.get("then", ()) == (
        "conditional_consequent_marker",
        "event_time_anaphor",
        "flexible_holding_anchor_adverb",
        "narration_sequence_adverb",
        "transaction_sequence_adverb",
    )
    assert project.registry.word_categories.get("finally", ()) == (
        "narration_sequence_adverb",
    )
    assert (
        project.source_index.lexicon[MOVED_WORD].path.resolve()
        == (ROOT / "packs/core-english/lexicon/core.yaml").resolve()
    )
    assert [
        word
        for word, entry in sorted(project.registry.lexicon.items())
        if "adverb" in entry.senses
    ] == sorted([
        "jointly", "typically", "generally", "habitually", "regularly", "rarely",
        "reversibly", "isothermally",
        "actively", "actually", "afterward", "all-around", "already", "always", "back", "continuously", "correctly", "downhill", "earlier", "exactly", "forever", "forth", "initially", "instead", "later", "normally", "otherwise", "quickly", "separately", "strictly", "incorrectly", "very",
        "usually", "o'clock", "again", "ago", "also", "away", "back and forth", "completely", MOVED_WORD, "daily", "down", "entirely", "equally", "evenly", "far", "finally", "fully", "further", "however", "immediately", "individually",
        "frequently", "halfway", "just", "namely", "next", "off", "often", "once again", "online", "only", "originally", "out", "outside", "recently", "respectively", "safely", "still", "then", "thereafter", "too", "up", "upstairs", "vertically", "yet",
        "even", "here", "home", "late", "really", "right", "well", "yes",
        "ahead", "almost", "certainly", "clearly", "else", "especially", "ever", "forward", "maybe", "nearly",
        "perhaps", "probably", "quite", "rather", "simply", "slowly", "sometimes", "soon",
        "anymore", "approximately", "barely", "carefully", "directly", "easily", "eventually", "furthermore",
        "hardly", "likely", "meanwhile", "merely", "monthly", "moreover", "mostly", "nearby", "nevertheless",
        "obviously", "partly", "possibly", "previously", "roughly", "seldom", "slightly", "suddenly",
        "therefore", "thus", "totally", "weekly", "yearly",
        "abroad", "accidentally", "accordingly", "accurately", "additionally", "allegedly", "alternatively",
        "annually", "anywhere", "apart", "apparently", "arguably", "aside", "badly", "basically", "briefly",
        "closely", "collectively", "consequently", "considerably", "consistently", "constantly",
        "deeply", "definitely", "deliberately", "downstairs", "dramatically", "effectively", "essentially",
        "everywhere", "evidently", "exclusively", "extremely", "fairly", "formerly", "fortunately", "freely",
        "gradually", "greatly", "heavily", "hence", "highly", "hopefully", "hourly", "ideally", "indoors",
        "instantly", "largely", "likewise", "literally", "mainly", "naturally", "nonetheless", "nowhere",
        "occasionally", "outdoors", "overall", "particularly", "personally", "potentially", "practically",
        "precisely", "presumably", "primarily", "properly", "quietly", "rapidly", "relatively", "repeatedly",
        "seemingly", "significantly", "similarly", "somewhat", "somewhere", "supposedly",
        "aboard", "about", "above", "across", "alone", "along", "alongside", "around", "before", "behind",
        "below", "beneath", "besides", "best", "better", "beyond", "by", "close", "deep", "early", "east",
        "extra", "fast", "first", "hard", "high", "in", "inside", "last", "long", "low", "near", "north",
        "notwithstanding", "on", "over", "overtime", "past", "pretty", "south", "straight", "sure",
        "through", "throughout", "under", "underneath", "west", "within", "wrong",
        "abruptly", "ambiguously", "astonishingly", "biweekly", "boldly", "calmly", "chiefly",
        "chronologically", "commonly", "comparatively", "concurrently", "continually", "conversely",
        "critically", "customarily", "diligently", "doubtless", "drastically", "explicitly",
        "extensively", "fourfold", "frankly", "gracefully", "henceforth", "honestly", "hypothetically",
        "implicitly", "incidentally", "indefinitely", "independently", "inevitably", "infinitely",
        "intentionally", "invariably", "lightly", "loosely", "manually", "marginally", "mentally",
        "minimally", "mutually", "neatly", "nominally", "openly", "ostensibly", "partially",
        "passively", "periodically", "permanently", "perpetually", "physically", "plausibly",
        "poorly", "predominantly", "principally", "profoundly", "proportionally", "publicly",
        "purportedly", "quarterly", "rationally", "reluctantly", "remotely", "routinely", "scarcely",
        "severely", "simultaneously", "sincerely", "softly", "solely", "sporadically", "substantially",
        "subtly", "systematically", "temporarily", "tenfold", "tentatively", "theoretically", "thereby",
        "threefold", "tremendously", "twofold", "ultimately", "vaguely", "verbally", "virtually",
        "visibly", "whatsoever", "widely",
        "adversely", "alternately", "assertively", "awfully", "backward", "biannually", "biennially",
        "casually", "clockwise", "coherently", "conceivably", "confidentially", "consecutively",
        "counterclockwise", "decidedly", "distinctly", "downward", "efficiently", "eightfold",
        "elsewhere", "figuratively", "fivefold", "formally", "forthwith", "fortnightly",
        "fundamentally", "harshly", "hereafter", "hereby", "herein", "hitherto", "hundredfold",
        "immensely", "indirectly", "indisputably", "infrequently", "intermittently", "inward",
        "lately", "logically", "luckily", "mechanically", "metaphorically", "narrowly", "nightly",
        "ninefold", "nowadays", "objectively", "ordinarily", "outward", "overhead", "overnight",
        "overseas", "painfully", "plainly", "positively", "presently", "promptly", "purely",
        "readily", "reciprocally", "remarkably", "reportedly", "selectively", "semiannually",
        "sevenfold", "shortly", "sideways", "silently", "sixfold", "steadily", "subsequently",
        "successively", "sufficiently", "surely", "technically", "therein", "thereof", "thereupon",
        "thoroughly", "thousandfold", "thru", "tightly", "underground", "underwater", "undoubtedly",
        "unquestionably", "upward", "upwards", "utterly", "vastly", "violently", "warmly", "wholly",
        "afresh", "anecdotally", "anew", "apiece", "astray", "asunder", "athwart", "awry",
        "belatedly", "bitterly", "blatantly", "bravely", "candidly", "carelessly", "ceaselessly",
        "chronically", "cleanly", "coincidentally", "competently", "concisely", "conclusively",
        "conditionally", "confidently", "constructively", "contingently", "conveniently",
        "convincingly", "courageously", "courteously", "covertly", "creatively", "credibly",
        "crucially", "cyclically", "decennially", "decisively", "deftly", "delicately",
        "demonstrably", "desperately", "diagonally", "discreetly", "disproportionately",
        "doubly", "doubtlessly", "elevenfold", "fifthly", "fiftyfold", "fourthly", "hither",
        "howbeit", "incessantly", "incontestably", "indubitably", "ironically", "irrefutably",
        "jokingly", "lastly", "millionfold", "optimally", "perennially", "persistently",
        "provisionally", "putatively", "randomly", "recurrently", "reputedly", "rhetorically",
        "sarcastically", "secondly", "semimonthly", "semiweekly", "serenely", "speculatively",
        "subjectively", "symbolically", "thence", "thirdly", "thither", "triennially",
        "twelvefold", "twentyfold", "undeniably", "uniformly", "whence", "whereinto", "whither",
        "acutely", "adequately", "aggressively", "allegorically", "angrily", "anxiously", "automatically",
        "avowedly", "awkwardly", "beautifully", "billionfold", "blindly", "brilliantly", "briskly", "broadly",
        "brutally", "cautiously", "centennially", "cheaply", "cheerfully", "clumsily", "coldly", "comfortably",
        "commercially", "consciously", "culturally", "curiously", "dangerously", "dearly", "debatably",
        "decently", "differently", "digitally", "dimly", "diurnally", "domestically", "dubiously", "eagerly",
        "eightyfold", "electronically", "emotionally", "endlessly", "erratically", "eternally", "excessively",
        "excitedly", "expertly", "facetiously", "feasibly", "fictitiously", "fitfully", "fortyfold",
        "horizontally", "howsoever", "hyperbolically", "imaginably", "implausibly", "improbably",
        "incontrovertibly", "interminably", "inversely", "irregularly", "linearly", "logarithmically",
        "manifestly", "nigh", "ninetyfold", "nocturnally", "notionally", "palpably", "patently",
        "perpendicularly", "playfully", "professedly", "proportionately", "quadrennially", "quadruply",
        "questionably", "quinquennially", "relentlessly", "satirically", "seasonally", "seventhly",
        "seventyfold", "singly", "sixthly", "sixtyfold", "symmetrically", "thirtyfold", "tirelessly",
        "triply", "unarguably", "unendingly", "uninterruptedly", "upfront", "whensoever",
        "absurdly", "affectionately", "afore", "apocryphally", "arbitrarily", "arithmetically",
        "bashfully", "bimonthly", "blandly", "callously", "capably", "capriciously", "colloquially",
        "cubically", "daintily", "daringly", "deceptively", "doubtfully", "earnestly", "ecstatically",
        "eighthly", "episodically", "erroneously", "exponentially", "faintly", "faithfully",
        "fallaciously", "falsely", "fifteenfold", "flippantly", "fractionally", "fraudulently",
        "gently", "geometrically", "gleefully", "hastily", "haughtily", "highest", "idiomatically",
        "idly", "impatiently", "imprecisely", "inaccurately", "inconclusively", "indeterminately",
        "jauntily", "jealously", "keenly", "kindly", "languidly", "lavishly", "lowest", "madly",
        "manically", "millennially", "misleadingly", "mistakenly", "mockingly", "monotonically",
        "multifold", "naively", "ninthly", "obediently", "orthogonally", "patiently", "poetically",
        "quadratically", "quaintly", "radially", "radiantly", "sadly", "semestrally", "sixteenfold",
        "skeptically", "spasmodically", "spuriously", "superficially", "tactfully", "tangentially",
        "teasingly", "tenthly", "trillionfold", "unabashedly", "uncertainly", "unpredictably",
        "unreliably", "vacantly", "verifiably", "warily", "whencesoever", "wherefrom", "whereso",
        "whereto", "whimsically", "whithersoever", "youthfully", "zealously",
        "abjectly", "adiabatically", "adrift", "afield", "afloat", "aground", "ajar", "amiss",
        "archetypally", "ashore", "askew", "asymmetrically", "asymptotically", "axially", "aye",
        "baldly", "belike", "betimes", "characteristically", "civilly", "concentrically",
        "conjecturally", "crosswise", "demurely", "downstream", "downwind", "edgewise", "eerily",
        "eighteenfold", "elementwise", "eleventhly", "erstwhile", "extempore", "feebly",
        "fifteenthly", "forsooth", "fourteenthly", "gamely", "haply", "heartily", "hereof",
        "hereto", "hereunder", "herewith", "illusorily", "incrementally", "inertly", "inshore",
        "isobarically", "isometrically", "jocularly", "knowingly", "laconically", "laterally",
        "lengthwise", "longitudinally", "meekly", "nay", "nimbly", "nineteenfold", "obliquely",
        "obtusely", "offshore", "pairwise", "perchance", "perforce", "piecewise", "presumptively",
        "prototypically", "quadrillionfold", "quintillionfold", "seriatim", "seventeenfold",
        "sixteenthly", "slantwise", "stepwise", "tenuously", "therefor", "therefrom", "thereon",
        "thereto", "therewith", "thirteenthly", "transversely", "twelfthly", "unawares",
        "unbeknownst", "underfoot", "uphill", "upstream", "upwind", "verbatim", "verily",
        "whereafter", "withal", "worst", "yea",
        "anisotropically", "anywise", "appreciably", "asynchronously", "axiomatically", "begrudgingly",
        "bluntly", "broadwise", "brusquely", "categorically", "clandestinely", "commensurately",
        "contrariwise", "counter", "cumulatively", "decillionfold", "deductively", "downwards",
        "dryly", "duly", "egregiously", "eighteenthly", "emphatically", "endwise", "erewhile",
        "fastidiously", "fervently", "flagrantly", "flatwise", "fourteenfold", "furtively", "glibly",
        "gravely", "grievously", "grudgingly", "harmonically", "hereabouts", "hereinafter",
        "hereinbefore", "heterogeneously", "heuristically", "homogeneously", "howso", "immeasurably",
        "inductively", "inordinately", "isochorically", "isotropically", "jestingly", "justly",
        "leastwise", "legibly", "longwise", "lucidly", "measurably", "meticulously", "negligibly",
        "nineteenthly", "nonillionfold", "nonlinearly", "octillionfold", "oftentimes",
        "ostentatiously", "overtly", "perfunctorily", "primly", "prohibitively", "promiscuously",
        "residually", "rigidly", "septillionfold", "sequentially", "serially", "seventeenthly",
        "severally", "sextillionfold", "stochastically", "synchronously", "tangibly", "tautly",
        "tersely", "thereabouts", "thereinto", "thereout", "thirteenfold", "truly", "twentiethly",
        "unfailingly", "unreservedly", "unstintingly", "unwittingly", "vehemently", "veritably",
        "vividly", "whenso", "whereunder", "whereunto", "whiles", "widdershins", "wittingly",
        "woefully", "wryly", "part-time",
    ])


def test_combined_pack_semantics_are_identical_to_legacy_ownership() -> None:
    project = load_project(GSM8K)
    core, arithmetic, physics, chemistry = project.packs
    legacy_core = replace(
        core,
        lexicon={
            word: entry
            for word, entry in core.lexicon.items()
            if word != MOVED_WORD
        },
        lexicon_sources={
            word: path
            for word, path in core.lexicon_sources.items()
            if word != MOVED_WORD
        },
    )
    legacy_arithmetic = replace(
        arithmetic,
        lexicon={
            **arithmetic.lexicon,
            MOVED_WORD: core.lexicon[MOVED_WORD],
        },
        lexicon_sources={
            **arithmetic.lexicon_sources,
            MOVED_WORD: core.lexicon_sources[MOVED_WORD],
        },
    )
    legacy = compile_project_registry(
        project.doc,
        [legacy_core, legacy_arithmetic, physics, chemistry]
    )
    compared_fields = {
        field.name
        for field in fields(project.registry)
        if field.name != "fingerprint"
    }

    assert {
        name
        for name in compared_fields
        if getattr(project.registry, name) != getattr(legacy, name)
    } == set()


def test_currently_generates_a_matcher_confirmed_anchor() -> None:
    candidate = generate_candidate(
        load_project(CURATED),
        rule_id=TARGET_RULE,
        seed=0,
        locked_bindings={"trailing_adv": MOVED_WORD},
    )
    premise = next(
        row for row in candidate.premises if row.slot == "trailing_adv"
    )

    assert candidate.generator_version == "g7-structural-context"
    assert candidate.target_status == "matched"
    assert premise.binding == MOVED_WORD
    assert premise.status == "passed"
    assert premise.category_path == (
        MOVED_WORD,
        "current_holding_anchor_adverb",
        "holding_anchor_adverb",
        "adverb",
    )
    assert {"rule-token", "lexicon"} <= {
        source["kind"] for source in premise.sources
    }


def test_optional_adverb_can_remain_omitted() -> None:
    project = load_project(CURATED)
    candidates = (
        generate_candidate(
            project,
            rule_id=TARGET_RULE,
            seed=seed,
        )
        for seed in range(16)
    )
    candidate = next(
        candidate
        for candidate in candidates
        if next(
            row
            for row in candidate.premises
            if row.slot == "trailing_adv"
        ).binding is None
    )
    premise = next(
        row for row in candidate.premises if row.slot == "trailing_adv"
    )
    branch = next(
        row
        for row in candidate.premises
        if row.slot_type == "optional" and row.index == premise.index - 1
    )

    assert candidate.target_status == "matched"
    assert (branch.binding, branch.status) == ("omitted", "passed")
    assert (premise.binding, premise.status) == (None, "unverified")


def test_combined_project_exposes_only_declared_holding_anchor_adverbs() -> None:
    project = load_project(GSM8K)
    adverbs = {
        word
        for word, entry in project.registry.lexicon.items()
        if "adverb" in entry.senses and not any(ch.isspace() for ch in word)
    }
    fillers = {
        item["identity"]: item
        for item in exploration_status(project)["fillers"]
    }

    assert len(adverbs) == 918
    assert project.registry.word_in_category("often", "frequency_interrogative_adverb")
    assert "evenly" in adverbs
    holding_anchor_adverbs = {
        word
        for word in adverbs
        if project.registry.word_in_category(word, "holding_anchor_adverb")
    }

    assert holding_anchor_adverbs == {
        "already",
        "also",
        "always",
        "currently",
        "initially",
        "later",
        "originally",
        "recently",
        "still",
        "then",
    }
    assert all(
        (TARGET_RULE, "trailing_adv")
        in {
            (placement["rule_id"], placement["slot"])
            for placement in fillers[word]["placements"]
        }
        for word in holding_anchor_adverbs
    )
    assert (TARGET_RULE, "trailing_adv") not in {
        (placement["rule_id"], placement["slot"])
        for placement in fillers["off"]["placements"]
    }


def test_adverb_realization_uses_loaded_project_vocabulary(
    tmp_path: Path,
) -> None:
    _write_invented_project(tmp_path)
    candidate = generate_candidate(
        load_project(tmp_path),
        rule_id="invented/adverb",
        seed=0,
    )
    premise = next(row for row in candidate.premises if row.slot == "manner")

    assert candidate.target_status == "matched"
    assert premise.binding == "zadverb"
    assert premise.category_path == ("zadverb", "adverb")
