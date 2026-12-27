"""Generic temporal-perspective helpers.

Surface forms remain pack data. The kernel only knows the structural category
names that classify a bound form as present, past, or future.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..data.registry import Registry

if TYPE_CHECKING:
    from .facts import FactStore
    from .model import Fact, Provenance


PRESENT = "present"
PAST = "past"
FUTURE = "future"
TIMELESS = "timeless"


def normalize_perspective(raw: object, reg: Registry) -> str | None:
    """Normalize a declared perspective or category-governed surface form."""

    if raw is None:
        return None
    value = str(raw).strip().casefold()
    if value in {PRESENT, PAST, FUTURE}:
        return value
    if reg.word_in_category(value, "present_copula"):
        return PRESENT
    if reg.word_in_category(value, "past_copula"):
        return PAST
    if reg.word_in_category(value, "future_modal"):
        return FUTURE
    return None


def perspectives_match(
    required: object, evidence: object, reg: Registry
) -> bool:
    """True only when both declarations resolve to the same perspective."""

    wanted = normalize_perspective(required, reg)
    actual = normalize_perspective(evidence, reg)
    return wanted is not None and actual is not None and wanted == actual


def asserted_in_perspective(fact: Fact, store: FactStore, required: object, reg: Registry) -> bool:
    """An identical assertion can be independently supported at two times.

    A deduplicated source supports only its exact surviving fact. Neither
    an assumption nor an unknown tense establishes an asserted state.
    """
    def supports(source: Provenance) -> bool:
        return not source.assumption and perspectives_match(
            required, source.temporal_perspective, reg
        )

    return supports(fact.provenance) or any(
        event.retained == fact.provenance
        and event.key == fact.key()
        and event.value == fact.value_part()
        and supports(event.deduped)
        for event in store.agreement_ambiguities
    )


def logic_perspective(raw: object, reg: Registry, *, singular: bool = False) -> str | None:
    """Date an embedded assertion from its finite head, never its wrapper."""
    declared = normalize_perspective(raw, reg)
    if declared is not None or raw is None:
        return declared
    head = str(raw).strip().casefold().split(" ", 1)[0]
    entry = reg.lexicon.get(head)
    if not entry or "verb" not in entry.senses:
        return None
    if entry.verb and entry.verb.finite is False:
        return None
    if reg.word_in_category(head, "invariant_past_verb"):
        # The bare spelling alone cannot date a plural subject's action.
        return PAST if singular else None
    lemma = reg.verb_lemmas.get(head, head)
    if reg.word_in_category(head, "past_tense_clause_verb") or (
        head != lemma and head.endswith("ed")
    ):
        return PAST
    if head.endswith("ing") and head != lemma:
        return None
    if head == lemma or head.endswith("s") or (entry.verb and entry.verb.number):
        return PRESENT
    # Irregular finite inflections map to a different base and have
    # neither present agreement nor participial syntax in this position.
    return PAST


def supported_by_auxiliary(fact: Fact, auxiliary: object, reg: Registry) -> bool:
    """A finite event needs matching factual do-support, never a modal."""
    tense = logic_perspective(fact.provenance.temporal_perspective, reg)
    support = {PAST: "past_factual_auxiliary", PRESENT: "present_do_support"}.get(tense)
    return bool(support and auxiliary and not fact.provenance.modal
                and reg.word_in_category(str(auxiliary).casefold(), support))


def factual_perspective(surface, reg):
    """A factual auxiliary or copula dates recall. A modal cannot establish it."""
    form = str(surface or "").casefold()
    if reg.word_in_category(form, "present_do_support"):
        return PRESENT
    if reg.word_in_category(form, "past_factual_auxiliary"):
        return PAST
    return normalize_perspective(form, reg)


def _fact_subject_is_singular(ctx, fact) -> bool:
    """True when the fact's entity subject is an unambiguously singular
    referent (proper name or singular common noun), licensing invariant-past
    verbs like 'Tom read' as past rather than plural present."""
    if getattr(fact, "entity_number", None) == "plural":
        return False
    ref = getattr(fact, "entity_ref", None)
    if ref is None:
        return False
    source = fact.provenance
    for reading in ctx.premises:
        if reading.sentence_index != source.sentence:
            continue
        for u in reading.units:
            if u.sense() == "name" and u.features.get("fold") == ref.head:
                return True
            if u.sense() == "noun" and u.features.get("lemma") == ref.head:
                return u.features.get("number") != "plural"
    return False


def finite_source_agrees(ctx, fact, requested):
    """Match direct recall to a dated assertion or its unique source predicate.

    Folded statements can lack an explicit perspective. Recover only the
    predicate that emitted the fact, never an adjacent clause or sentence.
    """
    source = fact.provenance
    wanted = factual_perspective(requested, ctx.reg)
    if source.modal or wanted not in (PRESENT, PAST):
        return False
    singular = _fact_subject_is_singular(ctx, fact)
    if source.temporal_perspective:
        raw = source.temporal_perspective
        return (
            factual_perspective(raw, ctx.reg)
            or logic_perspective(raw, ctx.reg, singular=singular)
        ) == wanted
    from .learn import _lemma

    if source.sentence < 0 and source.source == "synth/container-contents":
        from .model import Quantity

        holders = [
            q for q in ctx.store.by_kind(Quantity)
            if q.entity == fact.entity
            and q.verb == fact.verb
            and q.provenance.sentence >= 0
            and q.provenance.source != "synth/container-contents"
        ]
        return bool(holders) and all(
            finite_source_agrees(ctx, holder, requested) for holder in holders
        )

    verb = getattr(fact, "verb", None)
    heads = [unit for reading in ctx.premises if reading.sentence_index == source.sentence
             for unit in reading.units if unit.sense() == "verb" and (not verb or _lemma(unit) == verb)
             and (not source.attribution or source.attribution.position == unit.span[0])]
    return len(heads) == 1 and logic_perspective(heads[0].surface, ctx.reg, singular=singular) == wanted
